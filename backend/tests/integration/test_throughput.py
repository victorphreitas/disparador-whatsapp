"""M1b/M1b.1: limitador global de ritmo por número (D21), coordenado no Postgres.

Mede separadamente, com relógio e espera reais:
- RESERVAS: vagas antecipadas do ritmo de cada campanha (relógio do banco);
- AUTORIZAÇÕES: vagas do número tomadas dentro da porta do sender (relógio do banco);
- CHAMADAS: o instante em que o provedor passa pela cerca e chama o HTTP (no mock, o ponto equivalente;
  relógio monotônico do processo).
Janelas de 1 s em QUALQUER posição (móveis, não alinhadas ao segundo). O sender usa o relógio falso só para a
janela de envio (quarta 15h em São Paulo). Provedor sempre o mock (ou a 360dialog com respx); qualquer HTTP
real falha o teste.
"""

import asyncio
import random
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from functools import partial
from typing import Any

import httpx
import pytest
import respx
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import COEXISTENCE_MAX_RATE, DEFAULT_NUMBER_RATE, Settings
from app.core.db import create_sessionmaker
from app.models import Campaign, CampaignRecipient, SendRateSlot, Template, User
from app.models.enums import (
    CampaignStatus,
    RecipientStatus,
    SendEndpoint,
    SuppressionReason,
    SuppressionSource,
    UserRole,
)
from app.providers import mock as mock_module
from app.providers import permits
from app.providers.d360 import D360Provider
from app.providers.mock import MockProvider
from app.providers.permits import CURRENT_PERMIT, SendPermit, not_sent
from app.providers.types import ErrorKind, SendResult, SendTemplateRequest
from app.services.contacts import add_suppression
from app.services.templates import sync_templates
from app.workers.sender import Sender
from app.workers.throughput import Reservation, SharedRateLimiter, Take, campaign_key
from tests.conftest import MakeUser, auth_headers
from tests.helpers import D360_PROD, build_settings
from tests.integration.test_worker import (
    NOW,
    Clock,
    KilledSender,
    ProcessDied,
    _Source,
    drain,
    make_campaign,
    recipients_by_phone,
    recover,
    rejected,
)
from tests.unit.providers.test_d360 import MESSAGES_URL, MM_URL, NOT_ONBOARDED, REQ, SUCCESS

LAG_MS = 25.0
EPS = 1e-6  # o Postgres guarda microssegundos

CURRENT_TO: ContextVar[str] = ContextVar("current_to", default="")


def phones(prefix: int, count: int) -> list[str]:
    return [f"55219{prefix:02d}{i:06d}" for i in range(1, count + 1)]


def limited(settings: Settings, limit: float) -> Settings:
    return settings.model_copy(update={"wa_number_rate_limit": limit, "send_rate_per_second": limit})


@pytest.fixture
def settings(test_settings: Settings) -> Settings:
    return test_settings.model_copy(
        update={
            "wa_provider": "mock",
            "mock_emit_webhooks": False,
            "wa_coexistence": True,
            "wa_number_rate_limit": COEXISTENCE_MAX_RATE,
            "send_rate_per_second": COEXISTENCE_MAX_RATE,
            "wa_rate_max_start_lag_ms": LAG_MS,
            "messaging_limit_24h": 10_000,
            "marketing_frequency_cap_days": 0,
            "worker_batch_size": 5,
            "send_window_days": ["mon", "tue", "wed", "thu", "fri", "sat"],
            "retry_base_seconds": 1,
            "max_send_attempts": 5,
        }
    )


@pytest.fixture
def sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_sessionmaker(engine)


@pytest.fixture
async def oferta(db_session: AsyncSession) -> Template:
    await sync_templates(db_session, _Source())
    await db_session.commit()
    return (await db_session.scalars(select(Template).where(Template.name == "oferta_produto"))).one()


@pytest.fixture
async def owner(make_user: MakeUser) -> User:
    return await make_user(UserRole.ANALYST)


@pytest.fixture(autouse=True)
def no_real_http() -> Iterator[respx.MockRouter]:
    """Qualquer HTTP real falha o teste."""
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        yield router


# ---------------- instrumentação ----------------


@dataclass
class Trace:
    reservations: list[Reservation] = field(default_factory=list)
    takes: list[Take] = field(default_factory=list)
    calls: list[tuple[float, float | None, str]] = field(default_factory=list)  # (instante, atraso, destino)
    lag_aborts: int = 0

    def taken(self, key: str) -> list[float]:
        return sorted(t.taken_at.timestamp() for t in self.takes if t.key == key and t.taken_at is not None)

    def reserved(self, key: str) -> list[float]:
        return sorted(r.slot_at.timestamp() for r in self.reservations if r.key == key)

    def call_times(self) -> list[float]:
        return [at for at, _lag, _to in self.calls]

    def destinations(self) -> list[str]:
        return [to for _at, _lag, to in self.calls]


@pytest.fixture
def trace(monkeypatch: pytest.MonkeyPatch) -> Trace:
    """Registra cada chamada no ponto da cerca (o mesmo para mock, Meta e 360dialog)."""
    recorded = Trace()
    original = permits.permit_post

    async def recording() -> bool:
        permit = CURRENT_PERMIT.get()
        granted = permit.granted_at if permit is not None else None
        ok = await original()
        if ok:
            now = time.monotonic()
            recorded.calls.append((now, now - granted if granted is not None else None, CURRENT_TO.get()))
        elif granted is not None:
            recorded.lag_aborts += 1
        return ok

    monkeypatch.setattr(mock_module, "permit_post", recording)
    monkeypatch.setattr("app.providers.base.permit_post", recording)
    return recorded


class TracingLimiter(SharedRateLimiter):
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        trace: Trace,
        *,
        before_take: Callable[[], float] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(sessionmaker, **kwargs)
        self._trace = trace
        self._before_take = before_take

    async def reserve(self, key: str, rate: float) -> Reservation:
        reservation = await super().reserve(key, rate)
        self._trace.reservations.append(reservation)
        return reservation

    async def try_take(
        self, session: AsyncSession, key: str, interval: float, rate: float, *, lag_factor: float = 1.0
    ) -> Take:
        if self._before_take is not None:
            await asyncio.sleep(self._before_take())  # atraso entre a validação da porta e a autorização
        take = await super().try_take(session, key, interval, rate, lag_factor=lag_factor)
        if take.taken:
            self._trace.takes.append(take)
        return take


class TracingProvider(MockProvider):
    """Mock com atraso opcional DEPOIS da autorização (antes da chamada) e resposta forçada opcional."""

    def __init__(
        self,
        settings: Settings,
        *,
        delay: Callable[[], float] | None = None,
        force: Callable[[SendTemplateRequest], SendResult | None] | None = None,
        die_before_call: bool = False,
    ) -> None:
        super().__init__(settings)
        self._delay = delay
        self._force = force
        self._die = die_before_call

    async def send_template(self, req: SendTemplateRequest) -> SendResult:
        CURRENT_TO.set(req.to or "")
        if self._die:
            raise ProcessDied  # SIGKILL depois do commit da autorização, antes do HTTP
        if self._delay is not None:
            await asyncio.sleep(self._delay())
        forced = self._force(req) if self._force is not None else None
        if forced is None:
            return await super().send_template(req)
        if not await mock_module.permit_post():  # resposta forçada também passa pela cerca
            return not_sent(SendEndpoint.MOCK)
        return forced


def sender(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    trace: Trace,
    *,
    clock: Clock | None = None,
    provider: MockProvider | None = None,
    limiter: SharedRateLimiter | None = None,
    stop: asyncio.Event | None = None,
    cls: type[Sender] = Sender,
) -> Sender:
    stop = stop or asyncio.Event()
    return cls(
        sessionmaker,
        provider or TracingProvider(settings),
        settings,
        clock=clock or Clock(),
        jitter=lambda: 0.0,
        stop=stop,
        limiter=limiter or TracingLimiter(sessionmaker, trace, stop=stop),
    )


def min_gap(values: list[float]) -> float:
    ordered = sorted(values)
    return min((b - a for a, b in zip(ordered, ordered[1:], strict=False)), default=float("inf"))


def max_in_window(values: list[float], window: float = 1.0) -> int:
    """Maior número de instantes em QUALQUER janela [t, t+window), t arbitrário (não alinhado ao segundo)."""
    ordered = sorted(values)
    best, start = 0, 0
    for end, value in enumerate(ordered):
        while value - ordered[start] >= window:
            start += 1
        best = max(best, end - start + 1)
    return best


def measure(trace: Trace, settings: Settings) -> dict[str, float]:
    """Confere autorizações e chamadas contra o limite e devolve a medição das três camadas."""
    limit = settings.number_rate_per_second
    taken = trace.taken(settings.sender_number_key)
    calls = trace.call_times()
    lags = [lag for _at, lag, _to in trace.calls if lag is not None]
    # Autorizações espaçadas por mais de (1 + cerca)/N: nunca N+1 numa janela de 1 s.
    assert min_gap(taken) >= settings.number_slot_interval - EPS
    assert max_in_window(taken) <= limit
    # Chamadas: todas dentro da cerca e, por consequência, nunca mais de N numa janela de 1 s qualquer.
    assert all(lag <= settings.wa_rate_max_start_lag_ms / 1000 for lag in lags)
    assert max_in_window(calls) <= limit
    elapsed = max(calls) - min(calls)
    return {
        "limit": limit,
        "reservations": len(trace.reservations),
        "authorizations": len(taken),
        "calls": len(calls),
        "lag_aborts": trace.lag_aborts,
        "mean_call_rate": round((len(calls) - 1) / elapsed, 2) if elapsed > 0 else 0.0,
        "max_reservations_any_1s": max_in_window([r.slot_at.timestamp() for r in trace.reservations]),
        "max_authorizations_any_1s": max_in_window(taken),
        "max_calls_any_1s": max_in_window(calls),
        "min_authorization_gap_ms": round(min_gap(taken) * 1000, 3),
        "min_call_gap_ms": round(min_gap(calls) * 1000, 3),
        "max_lag_ms": round(max(lags) * 1000, 2) if lags else 0.0,
    }


MEASUREMENTS: dict[str, dict[str, float]] = {}


@pytest.fixture(scope="module", autouse=True)
def report() -> Iterator[None]:
    yield
    for name, values in MEASUREMENTS.items():
        print(f"\n[M1b.1] {name}: {values}")


async def interleave(session: AsyncSession, campaign: Campaign) -> None:
    """Fila alternada entre campanhas: a i-ésima linha de cada campanha fica na mesma posição da fila."""
    ids = (
        await session.scalars(
            select(CampaignRecipient.id)
            .where(CampaignRecipient.campaign_id == campaign.id)
            .order_by(CampaignRecipient.id)
        )
    ).all()
    for position, recipient_id in enumerate(ids):
        await session.execute(
            update(CampaignRecipient)
            .where(CampaignRecipient.id == recipient_id)
            .values(next_attempt_at=NOW - timedelta(minutes=1) + timedelta(milliseconds=position))
        )
    await session.commit()


async def set_rate(session: AsyncSession, campaign: Campaign, rate: str) -> None:
    await session.execute(
        update(Campaign).where(Campaign.id == campaign.id).values(rate_per_second=Decimal(rate))
    )
    await session.commit()


async def _never() -> bool:
    return False


# ---------------- causa dos 21: reserva antecipada × autorização just-in-time ----------------


async def test_reproduces_21_calls_with_anticipated_reservations(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """Algoritmo do M1b: vaga reservada ANTES da porta. Vagas exatas a 20/s, mas a 1ª chamada sai 40 ms
    depois da sua vaga e as seguintes sem atraso: 21 vagas cobrem 20 intervalos = 1,000 s, e as 21 chamadas
    cabem em 0,96 s."""
    limiter = SharedRateLimiter(sessionmaker)
    key = "number:mock:reproducao"
    calls: list[float] = []

    async def call_at(target: float) -> None:
        await asyncio.sleep(max(target - time.monotonic(), 0))
        calls.append(time.monotonic())

    tasks = []
    for index in range(21):
        reservation = await limiter.reserve(key, 20)
        lag = 0.040 if index == 0 else 0.0
        tasks.append(call_at(time.monotonic() + reservation.wait_seconds + lag))
    await asyncio.gather(*tasks)
    assert max_in_window(calls) == 21  # o defeito medido no M1b
    MEASUREMENTS["M1b (reserva antecipada), 20/s, 1ª atrasada 40 ms"] = {"max_calls_any_1s": 21}


@pytest.mark.parametrize("limit", [19.0, 20.0])
async def test_the_same_delay_with_jit_authorization_and_fence_stays_within_the_limit(
    limit: float, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    configured = limited(settings, limit)
    limiter = SharedRateLimiter(sessionmaker)
    key = f"number:mock:jit-{int(limit)}"
    max_lag = LAG_MS / 1000
    calls: list[float] = []
    aborts = 0

    async def worker(first_lag: float) -> None:
        nonlocal aborts
        lag = first_lag
        while True:
            async with sessionmaker() as session, session.begin():
                take = await limiter.try_take(
                    session, key, configured.number_slot_interval, configured.number_rate_per_second
                )
            if not take.taken:
                await limiter.wait(take.wait_seconds)
                continue
            await asyncio.sleep(lag)  # atraso artificial depois da autorização
            permit = SendPermit(max_lag_seconds=max_lag, acquire=_never, granted_at=take.requested_at)
            if await permit.use():
                calls.append(time.monotonic())
                return
            aborts += 1  # atrasou além da cerca: nada sai, pega outra vaga
            lag = 0.0

    await asyncio.gather(*(worker(0.040 if index == 0 else 0.0) for index in range(int(limit) + 6)))
    assert aborts >= 1
    assert max_in_window(calls) <= limit
    MEASUREMENTS[f"M1b.1 (just-in-time + cerca), {limit:g}/s, 1ª atrasada 40 ms"] = {
        "calls": len(calls),
        "lag_aborts": aborts,
        "max_calls_any_1s": max_in_window(calls),
    }


# ---------------- workers concorrentes, campanhas, limites e atrasos ----------------


@pytest.mark.parametrize(("limit", "workers"), [(19.0, 4), (20.0, 4), (20.0, 6)])
async def test_concurrent_workers_never_exceed_the_limit_in_any_window(
    limit: float,
    workers: int,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    trace: Trace,
    owner: User,
    oferta: Template,
) -> None:
    configured = limited(settings, limit)
    campaign = await make_campaign(db_session, owner, oferta, phones(12, 60))
    await asyncio.gather(*(drain(sender(sessionmaker, configured, trace)) for _ in range(workers)))

    MEASUREMENTS[f"{workers} workers, {limit:g}/s"] = measure(trace, configured)
    sent_to = Counter(trace.destinations())
    assert len(sent_to) == 60 and set(sent_to.values()) == {1}  # idempotência preservada
    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert {(row.status, row.attempts) for row in rows} == {(RecipientStatus.SENT, 1)}


async def test_two_simultaneous_campaigns_on_the_same_number(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    trace: Trace,
    owner: User,
    oferta: Template,
) -> None:
    first = await make_campaign(db_session, owner, oferta, phones(10, 30))
    second = await make_campaign(db_session, owner, oferta, phones(11, 30))
    for campaign in (first, second):
        await set_rate(db_session, campaign, "15")  # 15 + 15 = 30 msg/s pedidos; o número aguenta 20
        await interleave(db_session, campaign)
    await asyncio.gather(*(drain(sender(sessionmaker, settings, trace)) for _ in range(6)))

    MEASUREMENTS["2 campanhas a 15/s, 6 workers, 20/s"] = measured = measure(trace, settings)
    # Linha que estourou a cerca (CPU carregada) volta à fila e reserva outra vaga da campanha ao voltar.
    assert len(trace.reservations) == 60 + measured["lag_aborts"]
    ranges = []
    for campaign in (first, second):
        reserved = trace.reserved(campaign_key(campaign.id))
        assert len(reserved) >= 30 and min_gap(reserved) >= 1 / 15 - EPS  # o ritmo da campanha é global
        ranges.append((min(reserved), max(reserved)))
    assert ranges[0][0] < ranges[1][1] and ranges[1][0] < ranges[0][1]  # correram juntas
    assert measured["mean_call_rate"] > 15  # somadas, foram até o teto do número (e não além)
    assert measured["calls"] == 60


@pytest.mark.parametrize("where", ["entre-validacao-e-autorizacao", "depois-da-autorizacao"])
async def test_artificial_delays_never_break_the_limit(
    where: str,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    trace: Trace,
    owner: User,
    oferta: Template,
) -> None:
    """Atrasos aleatórios de 0 a 60 ms (mais que a cerca de 25 ms) em 4 workers."""
    campaign = await make_campaign(db_session, owner, oferta, phones(13, 40))
    rng = random.Random(20261106)

    def delay() -> float:
        return rng.uniform(0, 0.060)

    workers = []
    for _ in range(4):
        stop = asyncio.Event()
        if where == "entre-validacao-e-autorizacao":
            limiter = TracingLimiter(sessionmaker, trace, stop=stop, before_take=delay)
            workers.append(sender(sessionmaker, settings, trace, limiter=limiter, stop=stop))
        else:
            provider = TracingProvider(settings, delay=delay)
            workers.append(sender(sessionmaker, settings, trace, provider=provider, stop=stop))
    await asyncio.gather(*(drain(worker) for worker in workers))
    for _ in range(5):  # o que estourou a cerca voltou à fila: drena até acabar
        if not await drain(sender(sessionmaker, settings, trace)):
            break

    MEASUREMENTS[f"4 workers, atraso {where}"] = measured = measure(trace, settings)
    if where == "depois-da-autorizacao":
        assert measured["lag_aborts"] > 0  # houve atraso além da cerca e nada saiu atrasado
    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    # RATE_DEFERRED não gasta tentativa: cada linha saiu uma vez, com attempts 1.
    assert {(row.status, row.attempts) for row in rows} == {(RecipientStatus.SENT, 1)}
    assert set(Counter(trace.destinations()).values()) == {1}


async def test_mixed_worker_limits_during_a_staggered_restart(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    trace: Trace,
    owner: User,
    oferta: Template,
) -> None:
    """Reinício escalonado: 2 workers a 20/s e 2 a 10/s ao mesmo tempo nunca passam de 20 numa janela; um
    limite reduzido vale já na próxima autorização (sem limpar estado)."""
    await make_campaign(db_session, owner, oferta, phones(15, 40))
    slower = limited(settings, 10.0)
    workers = [sender(sessionmaker, settings, trace) for _ in range(2)]
    workers += [sender(sessionmaker, slower, trace) for _ in range(2)]
    await asyncio.gather(*(drain(worker) for worker in workers))
    MEASUREMENTS["4 workers, 2 a 20/s e 2 a 10/s"] = measure(trace, settings)

    await make_campaign(db_session, owner, oferta, phones(16, 6))
    reduced = limited(settings, 5.0)
    trace_reduced = Trace()
    await drain(sender(sessionmaker, reduced, trace_reduced))
    assert min_gap(trace_reduced.taken(settings.sender_number_key)) >= reduced.number_slot_interval - EPS


async def test_two_numbers_have_independent_limits(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    limiter = SharedRateLimiter(sessionmaker)
    fast, slow = limited(settings, 20.0), limited(settings, 5.0)
    first, second = "number:mock:5521900000001", "number:mock:5521900000002"
    calls: dict[str, list[float]] = {first: [], second: []}
    max_lag = LAG_MS / 1000

    async def worker(key: str, config: Settings, count: int) -> None:
        for _ in range(count):
            interval, rate = config.number_slot_interval, config.number_rate_per_second
            assert await limiter.authorize(key, interval, rate, max_lag)
            calls[key].append(time.monotonic())

    started = time.monotonic()
    await asyncio.gather(
        *(worker(first, fast, 10) for _ in range(2)), *(worker(second, slow, 3) for _ in range(2))
    )
    assert max_in_window(calls[first]) <= 20 and max_in_window(calls[second]) <= 5
    assert max(calls[first]) - min(calls[first]) < 1.4  # o rápido não ficou no ritmo do lento
    assert time.monotonic() - started < 2.5


# ---------------- interrupções e reinícios ----------------


async def test_worker_killed_after_authorization_never_resends_and_loses_the_slot(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    trace: Trace,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, phones(17, 3))
    provider = TracingProvider(settings, die_before_call=True)
    dead = sender(sessionmaker, settings, trace, provider=provider, cls=KilledSender)
    with pytest.raises(ProcessDied):
        await dead.run_once()
    assert trace.calls == []
    rows = list((await recipients_by_phone(db_session, campaign.id)).values())
    [authorized] = [row for row in rows if row.locked_at is not None]  # commit antes do HTTP: autorização
    [lost] = trace.taken(settings.sender_number_key)

    clock = Clock(NOW + timedelta(minutes=11))
    await recover(sessionmaker, settings, clock)
    await drain(sender(sessionmaker, settings, trace, clock=clock))
    by_id = {row.id: row for row in (await recipients_by_phone(db_session, campaign.id)).values()}
    assert by_id.pop(authorized.id).status is RecipientStatus.UNKNOWN  # nunca reenviado
    assert {(row.status, row.attempts) for row in by_id.values()} == {(RecipientStatus.SENT, 1)}
    taken = trace.taken(settings.sender_number_key)
    assert min(taken[1:]) >= lost + settings.number_slot_interval - EPS  # a vaga perdida não volta
    assert len(trace.calls) == 2


async def test_worker_stopped_while_waiting_for_a_slot_returns_the_row_without_authorizing(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    trace: Trace,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, phones(18, 3))
    slow_number = settings.model_copy(update={"wa_number_rate_limit": 5.0})  # campanha a 20/s espera o número
    stop = asyncio.Event()

    class StopsOnWait(TracingLimiter):
        async def wait(self, seconds: float) -> bool:
            stop.set()  # SIGTERM durante a espera da vaga do número
            return await super().wait(seconds)

    limiter = StopsOnWait(sessionmaker, trace, stop=stop)
    await sender(sessionmaker, slow_number, trace, stop=stop, limiter=limiter).run_once()
    rows = list((await recipients_by_phone(db_session, campaign.id)).values())
    assert len(trace.calls) == 1 and len(trace.takes) == 1
    assert sorted((row.status, row.attempts, row.locked_at is None) for row in rows) == sorted(
        [(RecipientStatus.SENT, 1, True)] + [(RecipientStatus.QUEUED, 0, True)] * 2
    )


async def test_restart_keeps_the_shared_schedule(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    trace: Trace,
    owner: User,
    oferta: Template,
) -> None:
    """Workers novos (processo reiniciado) herdam a agenda do banco: nenhuma rajada na volta."""
    await make_campaign(db_session, owner, oferta, phones(19, 5))
    await drain(sender(sessionmaker, settings, trace))
    before = trace.taken(settings.sender_number_key)[-1]
    await make_campaign(db_session, owner, oferta, phones(20, 5))
    await asyncio.gather(*(drain(sender(sessionmaker, settings, trace)) for _ in range(3)))
    after = [t for t in trace.taken(settings.sender_number_key) if t > before]
    assert len(after) == 5 and min(after) >= before + settings.number_slot_interval - EPS
    measure(trace, settings)


async def test_no_burst_after_idle_period(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    limiter = SharedRateLimiter(sessionmaker)
    key, interval, rate = "number:mock:ocioso", settings.number_slot_interval, settings.number_rate_per_second
    calls: list[float] = []
    assert await limiter.authorize(key, interval, rate, 1.0)
    await asyncio.sleep(1.2)  # parado bem mais que uma rajada
    for _ in range(3):
        assert await limiter.authorize(key, interval, rate, 1.0)
        calls.append(time.monotonic())
    assert min_gap(calls) >= interval - 0.002  # sem crédito acumulado


# ---------------- retentativas, pausa e regras da fila ----------------


async def test_retries_consume_authorizations(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    trace: Trace,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, phones(21, 10))
    seen: Counter[str] = Counter()

    def force(req: SendTemplateRequest) -> SendResult | None:
        seen[req.to or ""] += 1
        # 1ª tentativa: retentável (131056, par remetente-destinatário). O 130429 repetido pausa a campanha
        # (test_go_live_controls.py); aqui só importa que a retentativa também toma vaga do número.
        return rejected(131056) if seen[req.to or ""] == 1 else None

    clock = Clock()
    provider = TracingProvider(settings, force=force)
    worker = sender(sessionmaker, settings, trace, clock=clock, provider=provider)
    await drain(worker)
    clock.now += timedelta(minutes=5)  # passou o backoff
    await drain(worker)

    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert {(row.status, row.attempts) for row in rows} == {(RecipientStatus.SENT, 2)}
    assert len(trace.calls) == 20 == len(trace.taken(settings.sender_number_key))  # cada chamada, uma vaga
    MEASUREMENTS["10 envios + 10 retentativas"] = measure(trace, settings)


async def test_campaign_paused_while_waiting_for_a_slot_sends_nothing_more(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    trace: Trace,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, phones(22, 6))
    paused_at: list[float] = []

    class PausesOnWait(TracingLimiter):
        async def wait(self, seconds: float) -> bool:
            if not paused_at:
                async with sessionmaker() as session, session.begin():
                    await session.execute(
                        update(Campaign)
                        .where(Campaign.id == campaign.id)
                        .values(status=CampaignStatus.PAUSED)
                    )
                paused_at.append(time.monotonic())
            return await super().wait(seconds)

    config = settings.model_copy(update={"worker_batch_size": 6, "wa_number_rate_limit": 5.0})
    stop = asyncio.Event()
    limiter = PausesOnWait(sessionmaker, trace, stop=stop)
    await drain(sender(sessionmaker, config, trace, stop=stop, limiter=limiter))
    rows = list((await recipients_by_phone(db_session, campaign.id)).values())
    assert paused_at and all(at < paused_at[0] for at in trace.call_times())  # nada depois da pausa
    assert Counter(row.status for row in rows) == {RecipientStatus.SENT: 1, RecipientStatus.QUEUED: 5}
    queued = {(row.attempts, row.locked_at) for row in rows if row.status is RecipientStatus.QUEUED}
    assert queued == {(0, None)}
    assert len(trace.takes) == 1  # a pausa não gastou vaga do número


async def test_queue_order_and_rules_are_preserved(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    trace: Trace,
    owner: User,
    oferta: Template,
) -> None:
    numbers = phones(23, 8)
    campaign = await make_campaign(db_session, owner, oferta, numbers)
    await add_suppression(
        db_session, numbers[3], reason=SuppressionReason.OPT_OUT, source=SuppressionSource.KEYWORD
    )
    await db_session.commit()
    await drain(sender(sessionmaker, settings, trace))

    expected = [phone for phone in numbers if phone != numbers[3]]
    assert trace.destinations() == expected  # mesma ordem da fila (next_attempt_at, id)
    rows = await recipients_by_phone(db_session, campaign.id)
    assert rows[numbers[3]].status is RecipientStatus.SUPPRESSED
    # Recusado na porta ANTES da autorização: suprimido não gasta vaga do número.
    assert len(trace.taken(settings.sender_number_key)) == len(expected)
    measure(trace, settings)


async def test_d360_fallback_takes_a_second_slot(no_real_http: respx.MockRouter) -> None:
    """O fallback /marketing_messages → /messages é um 2º POST: passa pela cerca e pede outra vaga."""
    production = build_settings(**D360_PROD, d360_mm_fallback_error_codes=[NOT_ONBOARDED])
    no_real_http.post(MM_URL).respond(400, json={"error": {"code": NOT_ONBOARDED}})
    messages = no_real_http.post(MESSAGES_URL).respond(200, json=SUCCESS)
    extra: list[bool] = []

    async def acquire(ok: bool) -> bool:
        extra.append(ok)
        return ok

    async with httpx.AsyncClient() as client:
        for ok in (True, False):
            granted = time.monotonic()
            permit = SendPermit(max_lag_seconds=1.0, acquire=partial(acquire, ok), granted_at=granted)
            token = CURRENT_PERMIT.set(permit)
            try:
                result = await D360Provider(production, client).send_template(REQ)
            finally:
                CURRENT_PERMIT.reset(token)
            if ok:
                assert result.ok and permit.posts == 2
            else:  # sem 2ª vaga: o 2º POST não sai; nada foi enviado e a falta de vaga é temporária (M3)
                assert not result.ok and result.endpoint_used is SendEndpoint.MARKETING_MESSAGES
                assert result.error is not None and result.error.kind is ErrorKind.RATE_DEFERRED
                assert permit.posts == 1
    assert extra == [True, False] and messages.call_count == 1


# ---------------- configuração e API ----------------


@pytest.mark.parametrize("name", ["wa_number_rate_limit", "send_rate_per_second"])
def test_boot_refuses_more_than_20_per_second_in_coexistence(name: str) -> None:
    base = {"wa_coexistence": True, "wa_number_rate_limit": 20, "send_rate_per_second": 20}
    with pytest.raises(ValidationError, match=name.upper()):
        build_settings(**{**base, name: 20.5})
    assert build_settings(**base).number_rate_per_second == 20  # o teto é permitido
    assert build_settings(**{**base, name: 7.5}).number_rate_per_second == 7.5  # limites menores também
    free = build_settings(wa_coexistence=False, wa_number_rate_limit=50, send_rate_per_second=50)
    assert free.number_rate_per_second == 50


def test_coexistence_is_the_default_and_caps_even_without_validators() -> None:
    settings = build_settings()
    assert settings.wa_coexistence is True and settings.wa_number_rate_limit == DEFAULT_NUMBER_RATE == 19
    assert settings.number_rate_per_second == min(DEFAULT_NUMBER_RATE, settings.send_rate_per_second)
    forced = settings.model_copy(update={"wa_number_rate_limit": 80.0, "send_rate_per_second": 80.0})
    assert forced.number_rate_per_second == COEXISTENCE_MAX_RATE  # fail-closed


def test_slot_interval_leaves_room_for_the_fence() -> None:
    settings = build_settings(wa_number_rate_limit=20, send_rate_per_second=20, wa_rate_max_start_lag_ms=25)
    # (1 + 0,025)/20 = 51,25 ms: uma janela de 1 + cerca segundos comporta no máximo 20 autorizações.
    assert settings.number_slot_interval == pytest.approx(0.05125 + 2e-6)
    assert (1 + 0.025) / settings.number_slot_interval < 20
    with pytest.raises(ValidationError):
        build_settings(wa_rate_max_start_lag_ms=500)


async def test_api_refuses_campaign_rate_above_20_in_coexistence(
    app: FastAPI, client: AsyncClient, test_settings: Settings, make_user: MakeUser
) -> None:
    app.state.settings = test_settings.model_copy(update={"wa_coexistence": True})
    headers = auth_headers(await make_user(UserRole.ANALYST), test_settings)

    async def create(rate: str, key: str) -> Any:
        return await client.post(
            "/campaigns",
            json={"name": f"Ritmo {rate}", "rate_per_second": rate},
            headers={**headers, "Idempotency-Key": key},
        )

    refused = await create("20.01", "00000000-0000-4000-8000-000000000001")
    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "rate_above_coexistence_limit"
    assert "20 mensagens por segundo" in refused.json()["error"]["message"]
    accepted = await create("20", "00000000-0000-4000-8000-000000000002")
    assert accepted.status_code == 201
    campaign_id, version = accepted.json()["id"], accepted.json()["config_version"]
    patched = await client.patch(
        f"/campaigns/{campaign_id}",
        json={"rate_per_second": "35", "expected_config_version": version},
        headers=headers,
    )
    assert patched.status_code == 422 and patched.json()["error"]["code"] == "rate_above_coexistence_limit"
    lower = await client.patch(
        f"/campaigns/{campaign_id}",
        json={"rate_per_second": "5", "expected_config_version": version},
        headers=headers,
    )
    assert lower.status_code == 200 and Decimal(lower.json()["rate_per_second"]) == Decimal("5")


async def test_state_is_one_row_per_key_without_personal_data(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    trace: Trace,
    owner: User,
    oferta: Template,
) -> None:
    contacts = phones(24, 3)
    campaign = await make_campaign(db_session, owner, oferta, contacts)
    await drain(sender(sessionmaker, settings, trace))
    keys = set((await db_session.scalars(select(SendRateSlot.key))).all())
    assert keys == {settings.sender_number_key, campaign_key(campaign.id)}
    assert not any(phone in key for key in keys for phone in contacts)
