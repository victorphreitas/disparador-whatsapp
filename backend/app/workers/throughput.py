"""Limitador de ritmo compartilhado no Postgres (M1b, D21; precisão revista no M1b.1).

Uma linha de `send_rate_slots` por chave: o NÚMERO remetente (`number:<provedor>:<id>`, agregado de todas as
campanhas, workers e processos) e cada campanha (`campaign:<id>`). Relógio único: o do Postgres
(clock_timestamp); cada processo só mede diferenças no próprio relógio monotônico.

Dois modos:

1. Reserva antecipada (`reserve`/`acquire`), só para o ritmo de cada CAMPANHA (regra de produto, não da Meta):
   vaga = max(next_slot_at, agora); next_slot_at = vaga + 1/ritmo; espera fora de transação.

2. Autorização condicionada (`try_take`), para o NÚMERO (regra da Meta). Dentro da transação curta da porta do
   sender, DEPOIS de todas as verificações, um único UPDATE atômico toma a vaga só se ela já está livre:

       WITH agora AS (SELECT clock_timestamp() AS t)
       UPDATE ... SET next_slot_at = t + intervalo WHERE key = :k AND next_slot_at <= t

   Não deu: a transação termina sem autorizar nada, o worker espera FORA dela o tempo que falta e repete a
   porta inteira (nova verificação). Deu: a porta grava locked_at e faz commit; logo antes do HTTP, a cerca
   (providers/permits.py) confere que não passou mais de WA_RATE_MAX_START_LAG_MS desde o início da
   autorização; atrasou, o POST não sai.

Por que isso limita as CHAMADAS e não só as vagas: seja d o instante (relógio do banco) em que a vaga foi
tomada e s o instante local medido ANTES de enviar o UPDATE (s ≤ d). A chamada P acontece depois do commit
(P ≥ d) e a cerca exige P − s ≤ L, logo P ∈ [d, d + L]. As vagas tomadas ficam espaçadas por
I > (1 + L)/N (Settings.number_slot_interval). Numa janela de 1 s qualquer, as chamadas vêm de vagas num
intervalo aberto de 1 + L s, que comporta no máximo ⌈(1 + L)/I⌉ ≤ N vagas. Isso não depende de
escalonamento nem de latência: o que atrasa além de L não é enviado.

Ritmo adaptativo do NÚMERO (estabilização pós-campanha 8): depois de HTTP 429/130429, `penalize` reduz o
ritmo efetivo da chave (adaptive_rate = ritmo × fator, nunca abaixo do piso) e empurra a próxima vaga
(cooldown); cada aceite chama `reward`, que zera a sequência de recusas e, depois de N aceites seguidos sem
recusa recente, sobe o ritmo até o autorizado (adaptive_rate NULL = sem redução). `_TAKE` espaça as vagas pelo
MAIOR intervalo entre o autorizado e o adaptativo: o adaptativo só deixa o envio mais lento, nunca mais
rápido. Uma linha só, no relógio do Postgres, compartilhada pelos workers e mantida em reinícios.

Hipóteses: os relógios do Postgres e do processo andam no ritmo real (o NTP só ajusta frações de ms por
segundo) e "chamada" = invocação do cliente HTTP (ou do mock). O tempo até os bytes saírem na rede e chegarem
à Meta está fora do controle do código.

O lock da linha do número dura do UPDATE até o commit da porta (o UPDATE é o último comando dela): outro
worker espera esse commit e reavalia a condição; nada fica travado durante esperas ou HTTP. Vaga tomada e
não usada (porta recusou depois, worker caiu, cerca estourou) só se perde: errar é sempre enviar mais devagar.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Float, Integer, bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

_RESERVE = text(
    """
    INSERT INTO send_rate_slots AS s (key, next_slot_at, last_rate, updated_at)
    VALUES (:key, clock_timestamp() + make_interval(secs => :interval), :rate, clock_timestamp())
    ON CONFLICT (key) DO UPDATE SET
        next_slot_at = GREATEST(s.next_slot_at, clock_timestamp()) + make_interval(secs => :interval),
        last_rate = EXCLUDED.last_rate,
        updated_at = clock_timestamp()
    RETURNING s.next_slot_at - make_interval(secs => :interval) AS slot_at, clock_timestamp() AS now
    """
)
# Um único instante (t) para a condição e para a próxima vaga. Se o UPDATE esperar o lock de outro worker, a
# condição é reavaliada com o mesmo t na versão nova da linha: no pior caso falha e o worker tenta de novo.
_TAKE = text(
    """
    WITH agora AS (SELECT clock_timestamp() AS t)
    UPDATE send_rate_slots AS s
    SET next_slot_at = agora.t + make_interval(
            secs => GREATEST(:interval, COALESCE(:lag_factor / s.adaptive_rate + 0.000002, 0))
        ),
        last_rate = :rate,
        updated_at = agora.t
    FROM agora
    WHERE s.key = :key AND s.next_slot_at <= agora.t
    RETURNING agora.t AS taken_at
    """
).bindparams(bindparam("lag_factor", type_=Float))
_ENSURE = text(
    """
    INSERT INTO send_rate_slots (key, next_slot_at, last_rate, updated_at)
    VALUES (:key, '-infinity', :rate, clock_timestamp())
    ON CONFLICT (key) DO NOTHING
    """
)
# Pausa do número (HTTP 429/130429): empurra a próxima vaga para, no mínimo, agora + segundos. GREATEST nunca
# encurta uma pausa maior já gravada por outro worker.
_HOLD = text(
    """
    INSERT INTO send_rate_slots AS s (key, next_slot_at, last_rate, updated_at)
    VALUES (:key, clock_timestamp() + make_interval(secs => :seconds), :rate, clock_timestamp())
    ON CONFLICT (key) DO UPDATE SET
        next_slot_at = GREATEST(s.next_slot_at, clock_timestamp() + make_interval(secs => :seconds)),
        updated_at = clock_timestamp()
    RETURNING s.next_slot_at
    """
)
_REMAINING = text(
    "SELECT EXTRACT(EPOCH FROM (next_slot_at - clock_timestamp())) FROM send_rate_slots WHERE key = :key"
)
# Recusa por ritmo: reduz o ritmo efetivo (nunca abaixo do piso, nunca acima do autorizado), conta a recusa
# seguida e marca o início do período sem progresso. Devolve o estado novo para o cálculo do cooldown.
_PENALIZE = text(
    """
    INSERT INTO send_rate_slots AS s (
        key, next_slot_at, last_rate, updated_at, adaptive_rate, penalty_level, success_streak,
        last_limited_at, limited_since
    )
    VALUES (
        :key, '-infinity', :rate, clock_timestamp(), GREATEST(:floor, :rate * :factor), 1, 0,
        clock_timestamp(), clock_timestamp()
    )
    ON CONFLICT (key) DO UPDATE SET
        adaptive_rate = GREATEST(:floor, LEAST(:rate, COALESCE(s.adaptive_rate, :rate)) * :factor),
        penalty_level = s.penalty_level + 1,
        success_streak = 0,
        last_limited_at = clock_timestamp(),
        limited_since = COALESCE(s.limited_since, clock_timestamp()),
        updated_at = clock_timestamp()
    RETURNING s.adaptive_rate, s.penalty_level,
        EXTRACT(EPOCH FROM (clock_timestamp() - s.limited_since)) AS limited_seconds
    """
).bindparams(
    bindparam("rate", type_=Float), bindparam("floor", type_=Float), bindparam("factor", type_=Float)
)
# Aceite: zera a sequência de recusas e o período sem progresso; depois de `after` aceites seguidos e `quiet`
# segundos sem recusa, multiplica o ritmo adaptativo (no autorizado ou acima, volta a NULL). Sem redução nem
# recusa pendente, não escreve nada (o caminho comum não disputa a linha do número).
_REWARD = text(
    """
    WITH agora AS (SELECT clock_timestamp() AS t),
    cur AS (
        SELECT s.key,
            s.adaptive_rate IS NOT NULL
            AND s.success_streak + 1 >= :after
            AND (s.last_limited_at IS NULL OR s.last_limited_at <= agora.t - make_interval(secs => :quiet))
            AS up
        FROM send_rate_slots AS s, agora
        WHERE s.key = :key
          AND (s.adaptive_rate IS NOT NULL OR s.penalty_level > 0 OR s.limited_since IS NOT NULL)
        FOR UPDATE OF s
    )
    UPDATE send_rate_slots AS s SET
        adaptive_rate = CASE
            WHEN NOT cur.up THEN s.adaptive_rate
            WHEN s.adaptive_rate * :factor >= :rate THEN NULL
            ELSE s.adaptive_rate * :factor
        END,
        success_streak = CASE WHEN cur.up THEN 0 ELSE s.success_streak + 1 END,
        penalty_level = 0,
        limited_since = NULL,
        updated_at = agora.t
    FROM cur, agora
    WHERE s.key = cur.key
    RETURNING s.adaptive_rate, cur.up AS raised
    """
).bindparams(
    bindparam("rate", type_=Float),
    bindparam("factor", type_=Float),
    bindparam("after", type_=Integer),
    bindparam("quiet", type_=Float),
)
_CLEAR_LIMITED = text("UPDATE send_rate_slots SET limited_since = NULL WHERE key = :key")
_STATE = text(
    """
    SELECT adaptive_rate, penalty_level, success_streak, last_limited_at, limited_since, next_slot_at,
        clock_timestamp() AS now
    FROM send_rate_slots WHERE key = :key
    """
)


def campaign_key(campaign_id: int) -> str:
    return f"campaign:{campaign_id}"


@dataclass(frozen=True)
class Penalty:
    """Estado do número logo depois de uma recusa por ritmo."""

    adaptive_rate: float
    level: int  # recusas seguidas sem nenhum aceite (1 = primeira)
    limited_seconds: float  # há quanto tempo o número recusa sem nenhum aceite
    cooldown_seconds: float
    until: datetime | None  # próxima vaga do número (None = sem pausa)


@dataclass(frozen=True)
class Reward:
    adaptive_rate: float | None  # None = sem redução
    raised: bool


@dataclass(frozen=True)
class AdaptiveState:
    adaptive_rate: float | None
    penalty_level: int
    success_streak: int
    last_limited_at: datetime | None
    limited_since: datetime | None
    next_slot_at: datetime
    now: datetime


@dataclass(frozen=True)
class Reservation:
    key: str
    slot_at: datetime  # relógio do Postgres
    wait_seconds: float


@dataclass(frozen=True)
class Take:
    """Resultado de `try_take`: vaga tomada (taken_at) ou quanto falta para a próxima (wait_seconds)."""

    key: str
    requested_at: float  # time.monotonic() logo ANTES de enviar o UPDATE (início da autorização)
    taken_at: datetime | None = None  # relógio do Postgres
    wait_seconds: float = 0.0

    @property
    def taken(self) -> bool:
        return self.taken_at is not None


class SharedRateLimiter:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        *,
        stop: asyncio.Event | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._stop = stop or asyncio.Event()
        self._sleep = sleep or self._sleep_unless_stopped

    # ---------------- reserva antecipada (ritmo da campanha) ----------------

    async def reserve(self, key: str, rate: float) -> Reservation:
        """Reserva a próxima vaga da chave. Transação curta e própria: nunca fica aberta durante a espera."""
        if rate <= 0:
            raise ValueError("rate precisa ser positivo")
        async with self._sessionmaker() as session, session.begin():
            row = (await session.execute(_RESERVE, {"key": key, "interval": 1 / rate, "rate": rate})).one()
        wait = max((row.slot_at - row.now).total_seconds(), 0.0)
        return Reservation(key=key, slot_at=row.slot_at, wait_seconds=wait)

    async def acquire(self, key: str, rate: float) -> bool:
        """Reserva e espera a vaga. False se o worker foi parado durante a espera (a vaga só se perde)."""
        reservation = await self.reserve(key, rate)
        if reservation.wait_seconds > 0:
            await self._sleep(reservation.wait_seconds)
        return not self._stop.is_set()

    # ---------------- autorização condicionada (ritmo do número) ----------------

    async def try_take(
        self, session: AsyncSession, key: str, interval: float, rate: float, *, lag_factor: float = 1.0
    ) -> Take:
        """Toma a vaga AGORA, na transação de quem chama, ou diz quanto falta. Nunca espera aqui dentro.

        `lag_factor` = 1 + cerca (s): com ritmo adaptativo, a vaga seguinte fica a lag_factor/adaptive_rate,
        se isso for maior que `interval` (mesma conta de Settings.number_slot_interval).
        """
        params = {"key": key, "interval": interval, "rate": rate, "lag_factor": lag_factor}
        requested_at = time.monotonic()
        taken = (await session.execute(_TAKE, params)).scalar_one_or_none()
        if taken is None:
            remaining = await session.scalar(_REMAINING, {"key": key})
            if remaining is None:  # primeira vez desta chave
                await session.execute(_ENSURE, params)
                requested_at = time.monotonic()
                taken = (await session.execute(_TAKE, params)).scalar_one_or_none()
                remaining = 0.0
        if taken is not None:
            return Take(key=key, requested_at=requested_at, taken_at=taken)
        return Take(key=key, requested_at=requested_at, wait_seconds=max(float(remaining or 0), 0.0))

    async def hold(self, key: str, seconds: float, rate: float) -> datetime:
        """Nenhuma vaga desta chave antes de agora + seconds, em todos os workers. Transação curta própria.

        Quem já espera uma vaga refaz a porta quando acordar e encontra a vaga ocupada: espera de novo.
        """
        if seconds <= 0:
            raise ValueError("seconds precisa ser positivo")
        async with self._sessionmaker() as session, session.begin():
            until: datetime = (
                await session.execute(_HOLD, {"key": key, "seconds": seconds, "rate": rate})
            ).scalar_one()
        return until

    # ---------------- ritmo adaptativo (só a chave do número) ----------------

    async def penalize(
        self,
        key: str,
        *,
        rate: float,
        floor: float,
        factor: float,
        cooldown: Callable[[int], float],
    ) -> Penalty:
        """Recusa por ritmo: reduz o ritmo do número e, se `cooldown(nível)` > 0, empurra a próxima vaga.

        Numa transação curta própria: redução e pausa acontecem juntas, ou nenhuma.
        """
        floor = min(floor, rate)
        async with self._sessionmaker() as session, session.begin():
            row = (
                await session.execute(_PENALIZE, {"key": key, "rate": rate, "floor": floor, "factor": factor})
            ).one()
            seconds = max(float(cooldown(int(row.penalty_level))), 0.0)
            until: datetime | None = None
            if seconds > 0:
                until = (
                    await session.execute(_HOLD, {"key": key, "seconds": seconds, "rate": rate})
                ).scalar_one()
        return Penalty(
            adaptive_rate=float(row.adaptive_rate),
            level=int(row.penalty_level),
            limited_seconds=max(float(row.limited_seconds or 0), 0.0),
            cooldown_seconds=seconds,
            until=until,
        )

    async def reward(
        self, key: str, *, rate: float, factor: float, after: int, quiet_seconds: float
    ) -> Reward | None:
        """Aceite: encerra a sequência de recusas e talvez suba o ritmo. None = nada a ajustar."""
        async with self._sessionmaker() as session, session.begin():
            row = (
                await session.execute(
                    _REWARD,
                    {"key": key, "rate": rate, "factor": factor, "after": after, "quiet": quiet_seconds},
                )
            ).one_or_none()
        if row is None:
            return None
        return Reward(
            adaptive_rate=float(row.adaptive_rate) if row.adaptive_rate is not None else None,
            raised=bool(row.raised),
        )

    @staticmethod
    async def clear_limited(session: AsyncSession, key: str) -> None:
        """Recomeça a contagem do período sem progresso (depois da pausa pelo disjuntor)."""
        await session.execute(_CLEAR_LIMITED, {"key": key})

    @staticmethod
    async def state(session: AsyncSession, key: str) -> AdaptiveState | None:
        row = (await session.execute(_STATE, {"key": key})).one_or_none()
        if row is None:
            return None
        return AdaptiveState(
            adaptive_rate=float(row.adaptive_rate) if row.adaptive_rate is not None else None,
            penalty_level=int(row.penalty_level),
            success_streak=int(row.success_streak),
            last_limited_at=row.last_limited_at,
            limited_since=row.limited_since,
            next_slot_at=row.next_slot_at,
            now=row.now,
        )

    async def wait(self, seconds: float) -> bool:
        """Espera fora de transação. False se o worker foi parado."""
        if seconds > 0:
            await self._sleep(seconds)
        return not self._stop.is_set()

    async def authorize(self, key: str, interval: float, rate: float, max_lag: float) -> bool:
        """Vaga do número fora da porta (fallback, send_test): toma, confere a cerca e só então devolve True.

        Cada tentativa é uma transação curta própria; a espera fica fora dela. O chamador faz o HTTP logo em
        seguida, sem outro await no meio.
        """
        while not self._stop.is_set():
            async with self._sessionmaker() as session, session.begin():
                take = await self.try_take(session, key, interval, rate, lag_factor=1 + max_lag)
            if take.taken:
                if time.monotonic() - take.requested_at <= max_lag:
                    return True
                continue  # a vaga atrasou na própria transação: perde e tenta outra
            if not await self.wait(take.wait_seconds):
                return False
        return False

    async def _sleep_unless_stopped(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
        except TimeoutError:
            return
