"""Envio da fila (campaign_recipients). Regras 4, 6 e 7 do CLAUDE.md; reações do Apêndice 13.1.

Idempotência: UNIQUE (campanha, contato) + reivindicação com SKIP LOCKED + estado 'sending'. A chamada HTTP
nunca acontece com transação aberta: reivindicar, preparar e gravar o resultado são transações curtas
separadas.

Autorização do POST: 'sending' com locked_at nulo é só reserva (updated_at marca a reivindicação) e prova que
o POST não começou. locked_at é gravado pela porta, com a linha travada, e o POST só começa depois do commit:
uma linha com locked_at preenchido PODE ter saído, mesmo que a queda tenha sido antes do HTTP. Marcador e HTTP
não são atômicos, então toda falha nesse intervalo cai no lado seguro: 'unknown', que NUNCA é reenviado.
Enquanto locked_at estiver preenchido, nenhuma outra porta autoriza a linha e nada a devolve à fila; só o
resultado do próprio POST o limpa, quando o provedor recusa com prova. Por isso um lote antigo em memória
(reserva expirada e reivindicada por outro worker) não gera segundo POST nem desfaz uma autorização mais
recente, em qualquer ordem.

Porta final (_prepare): imediatamente antes de cada POST, numa transação curta, a campanha é lida com FOR
SHARE e a linha com FOR UPDATE; status da campanha, janela, provedor, consentimento (supressão e opt-in),
frequency cap, template (categoria, status e fingerprint) e limite de custo são conferidos de novo e locked_at
é gravado. Uma pausa
ou cancelamento (UPDATE em campaigns) ou é vista pela porta ou espera ela terminar: depois que a mudança é
observada nenhum POST novo começa; no máximo o POST que já passou pela porta termina e é gravado.

Frequency cap entre campanhas: a porta enxerga o que já foi aceito ou ficou 'unknown', mas não o POST de outra
campanha em andamento, e contar 'sending' ali faria duas linhas se bloquearem. Por isso a reivindicação, que é
serializada, não pega marketing de um contato que já tem marketing em 'sending' noutra campanha: a linha fica
na fila e passa pela porta depois que o resultado da outra for conhecido.

Ritmo (M1b/M1b.1, D21), no Postgres (workers/throughput.py), compartilhado por workers e processos:
- campanha: vaga reservada antes da porta (regra de produto);
- NÚMERO: vaga tomada DENTRO da porta, depois de todas as verificações e só se já estiver livre (autorização
  just-in-time). Sem vaga, a porta não autoriza nada, o worker espera fora da transação e refaz a porta. Com
  vaga, a cerca de providers/permits.py confere, logo antes do HTTP, que a autorização não atrasou além de
  WA_RATE_MAX_START_LAG_MS; atrasou, nada sai (RATE_DEFERRED) e a linha volta à fila sem gastar tentativa.
Campanhas simultâneas não somam ritmos acima do limite do número; retentativas e o fallback da 360dialog
também consomem vaga. Vários processos não duplicam envios (SKIP LOCKED + porta).

Contadores globais (M3, workers/status.py): erros de template seguidos por campanha e 130429 repetido por
número ficam no Postgres, somando todos os workers e processos. Nenhum contador de decisão fica em memória.

Recusa por ritmo (HTTP 429 / 130429, estabilização pós-campanha 8) é um desfecho próprio, separado de falha
definitiva e de resultado desconhecido:
- só quando o provedor RESPONDEU recusando (sem wamid): a linha volta à fila sem gastar tentativa
  (rate_limited_count + 1), com next_attempt_at depois do cooldown do número. Timeout, 5xx sem erro da API e
  2xx sem wamid continuam 'unknown' (regra 4), nunca reenviados;
- o número reduz o ritmo (adaptativo, send_rate_slots) e pausa pelo Retry-After ou por backoff exponencial com
  jitter; aceites seguidos sobem o ritmo de volta, nunca acima do autorizado;
- disjuntor: a campanha só pausa sozinha se o número recusar por WA_RATE_LIMIT_NO_PROGRESS_MINUTES sem nenhum
  aceite, ou se o Retry-After passar de 15 min. Com progresso, só um alerta por janela.

Prazo final (campaigns.send_deadline): depois dele a campanha não é reivindicada e a porta não autoriza POST;
o agendador encerra o que ficou na fila como 'expired'. Campanha parada (pausa, cancelamento, janela, prazo)
devolve o resto do lote de uma vez, sem esperar vaga de ritmo linha a linha.
"""

import asyncio
import random
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

from sqlalchemy import ColumnElement, Row, exists, or_, select, text, true, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.core.config import Settings
from app.core.errors import AppError
from app.core.logging import get_logger
from app.models import Campaign, CampaignRecipient, Contact, Conversation, Message, Template
from app.models.enums import (
    QUEUE_STATUSES,
    CampaignStatus,
    HeaderType,
    MessageDirection,
    MessageOrigin,
    MessageStatus,
    MessageType,
    OptInStatus,
    RecipientStatus,
    SendEndpoint,
    SuppressionReason,
    SuppressionSource,
    TemplateCategory,
)
from app.providers.base import WhatsAppProvider, retry_after_seconds
from app.providers.errors import ERROR_TABLE
from app.providers.permits import CURRENT_PERMIT, SendPermit
from app.providers.types import (
    ButtonParam,
    ErrorKind,
    HeaderParam,
    ProviderError,
    SendOutcome,
    SendResult,
    SendTemplateRequest,
)
from app.services.campaign_recipients import (
    FREQUENCY_CAP,
    frequency_cap_message,
    issue,
    recently_marketed,
)
from app.services.campaign_state import campaign_is_cancelled, transition
from app.services.campaigns import check_budget_for_send, check_templates_for_send
from app.services.contacts import add_suppression, find_suppression
from app.services.delivery_blocks import UNDELIVERABLE_CODE, block_delivery, is_delivery_blocked
from app.services.messaging_limit import next_slot_at, used_last_24h
from app.services.phone import mask_phone
from app.services.send_snapshot import build_send_snapshot
from app.services.suppression_candidates import has_pending_candidate
from app.services.templates import header_parameter_name, render_preview
from app.workers.status import (
    MESSAGING_LIMIT,
    add_alert,
    bump_template_fatal,
    clear_template_fatal,
    record_rate_limit_hit,
    set_status,
)
from app.workers.throughput import Penalty, SharedRateLimiter, campaign_key
from app.workers.window import is_open

logger = get_logger(__name__)

REAL_SEND_DISABLED_REASON = "envio real desabilitado (WA_REAL_SEND_ENABLED=false)"
OUT_OF_SCOPE_REASON = "campanha fora do escopo de envio (WA_SEND_CAMPAIGN_IDS)"
HALTED_REASON = "campanha pausada, cancelada, fora da janela ou do prazo"
RATE_LIMIT_HTTP_STATUS = 429
MAX_RATE_LIMIT_COOLDOWN_SECONDS = 900.0
RATE_LIMITED_TITLE = "Ritmo limitado pelo provedor (não enviada)"

# Advisory lock da reivindicação: dois workers não leem o mesmo "available" ao mesmo tempo.
CLAIM_LOCK_KEY = 8_000_801
TEMPLATE_FATAL_PAUSE_AFTER = 3
ALERT_ON_FIRST = {132015, 132016}  # template pausado/desativado pela Meta por qualidade
RATE_LIMIT_CODE = 130429  # a Meta limitou o ritmo do número
# Limites de ritmo da Meta com código: throughput do número (130429) e de chamadas da conta/app (80007, 4).
RATE_LIMIT_CODES = frozenset({RATE_LIMIT_CODE, 80007, 4})
# Recusas por ritmo nesta quantidade, numa janela, geram UM alerta (no sistema todo). A pausa é do disjuntor.
RATE_LIMIT_ALERT_HITS = 3
RATE_LIMIT_ALERT_WINDOW = timedelta(minutes=5)
JITTER_MAX_SECONDS = 10.0
_MEDIA = {HeaderType.IMAGE: "image", HeaderType.VIDEO: "video", HeaderType.DOCUMENT: "document"}


def _utcnow() -> datetime:
    return datetime.now(UTC)


def retry_delay(settings: Settings, attempts: int, code: int | None, jitter: float) -> timedelta:
    """RETRY_BASE_SECONDS × 2^(tentativas−1) × fator do código (131056 = 4) + jitter."""
    rule = ERROR_TABLE.get(code) if code is not None else None
    factor = rule.backoff_factor if rule is not None else 1.0
    seconds = settings.retry_base_seconds * 2 ** max(attempts - 1, 0) * factor + jitter
    return timedelta(seconds=seconds)


@dataclass(frozen=True)
class Claimed:
    id: int
    campaign_id: int
    attempts: int
    deferred_count: int
    rate: float  # envios/s da campanha, já limitado por SEND_RATE_PER_SECOND


@dataclass
class _Prepared:
    request: SendTemplateRequest
    phone: str
    template_name: str
    # Lidos sob a trava da porta: a cópia em Claimed pode ser de uma reserva antiga.
    attempts: int
    deferred_count: int
    # Snapshot DESTA tentativa (D13): vai para a mensagem aceita, nunca o de outra tentativa.
    snapshot: dict[str, Any]
    # time.monotonic() logo antes do UPDATE que tomou a vaga do número: a cerca conta a partir daqui.
    slot_requested_at: float


@dataclass(frozen=True)
class _Halt:
    """A campanha parou (pausa, cancelamento, janela, prazo): a linha já voltou à fila; o resto do lote também
    volta, de uma vez."""


@dataclass(frozen=True)
class _Wait:
    """A porta passou, mas a vaga do número ainda não está livre: nada foi autorizado."""

    seconds: float
    requested_at: float = 0.0  # time.monotonic() logo antes do UPDATE que não conseguiu a vaga


# Desfecho da porta quando a linha não deve ser enviada: ação executada depois que a transação fecha.
_Skip = Callable[[], Awaitable[None]]


def is_rate_limited(result: SendResult) -> bool:
    """O provedor limitou o ritmo: HTTP 429 (360dialog/gateway) ou um código de limite da Meta (130429,
    80007, 4). Não diz se a requisição foi recusada: o chamador confere o desfecho (sem wamid)."""
    code = result.error.code if result.error else None
    return result.http_status == RATE_LIMIT_HTTP_STATUS or code in RATE_LIMIT_CODES


def rate_limit_cooldown(settings: Settings, result: SendResult, level: int = 1, jitter: float = 1.0) -> float:
    """Pausa do número depois de uma recusa por ritmo, em segundos.

    Com Retry-After (segundos ou data HTTP): o tempo pedido pelo provedor, no mínimo 1 s e até 15 min (acima
    disso o disjuntor pausa a campanha). Sem ele: WA_RATE_LIMIT_COOLDOWN_SECONDS × 2^(level − 1), até 15 min,
    multiplicado por 0,5 + 0,5 × jitter (jitter em [0, 1]): workers e campanhas não acordam juntos.
    """
    retry_after = retry_after_seconds(result.diagnostics)
    if retry_after is not None:
        return min(max(retry_after, 1.0), MAX_RATE_LIMIT_COOLDOWN_SECONDS)
    base = settings.wa_rate_limit_cooldown_seconds
    if base <= 0:  # só em teste (model_copy sem validação): o Settings exige pelo menos 1 s
        return 0.0
    exponent: int = min(max(level - 1, 0), 20)
    raw = min(base * float(2**exponent), MAX_RATE_LIMIT_COOLDOWN_SECONDS)
    return raw * (0.5 + 0.5 * min(max(jitter, 0.0), 1.0))


def retry_after_exceeds_cap(result: SendResult) -> bool:
    """O provedor pediu mais de 15 min: o worker não fica preso; a campanha pausa (disjuntor)."""
    retry_after = retry_after_seconds(result.diagnostics)
    return retry_after is not None and retry_after > MAX_RATE_LIMIT_COOLDOWN_SECONDS


def _rate_label(rate: float) -> str:
    return f"{rate:.4g}".replace(".", ",")


def campaign_live(campaign: Campaign, now: datetime, settings: Settings) -> bool:
    """A campanha pode autorizar POST agora? Em andamento, dentro da janela e antes do prazo final."""
    if campaign.status is not CampaignStatus.RUNNING:
        return False
    if campaign.send_deadline is not None and now >= campaign.send_deadline:
        return False
    return is_open(now, settings, campaign.send_window_start, campaign.send_window_end)


def _no_marketing_in_flight() -> ColumnElement[bool]:
    """Falso para marketing de um contato que já tem marketing em 'sending' em outra campanha."""
    in_flight = aliased(CampaignRecipient)
    in_flight_template = aliased(Template)
    return or_(
        Template.category != TemplateCategory.MARKETING,
        ~exists().where(
            in_flight.contact_id == CampaignRecipient.contact_id,
            in_flight.campaign_id != CampaignRecipient.campaign_id,
            in_flight.status == RecipientStatus.SENDING,
            in_flight_template.id == in_flight.template_id,
            in_flight_template.category == TemplateCategory.MARKETING,
        ),
    )


def _one_marketing_per_contact(rows: Sequence[Row[int, int | None, TemplateCategory]]) -> list[int]:
    """Duas campanhas podem cair no mesmo lote: fica a primeira, a outra espera o resultado dela na fila."""
    ids: list[int] = []
    seen: set[int | None] = set()
    for recipient_id, contact_id, category in rows:
        if category is TemplateCategory.MARKETING:
            if contact_id in seen:
                continue
            seen.add(contact_id)
        ids.append(recipient_id)
    return ids


class Sender:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        provider: WhatsAppProvider,
        settings: Settings,
        *,
        clock: Callable[[], datetime] = _utcnow,
        jitter: Callable[[], float] = lambda: random.uniform(0, JITTER_MAX_SECONDS),
        cooldown_jitter: Callable[[], float] = random.random,
        stop: asyncio.Event | None = None,
        limiter: SharedRateLimiter | None = None,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._provider = provider
        self._settings = settings
        self._clock = clock
        self._jitter = jitter
        self._cooldown_jitter = cooldown_jitter
        self._stop = stop or asyncio.Event()
        self._limiter = limiter or SharedRateLimiter(sessionmaker, stop=self._stop)
        self._limit_blocked = False
        self._post_started = False  # o POST da linha corrente já começou?
        self._real_send_blocked_logged = False

    # ---------------- ganchos do executor restrito (scripts/restricted_campaign.py) ----------------
    # No worker normal são neutros. O executor descartável os sobrescreve para enviar só uma campanha, só para
    # números da allowlist e no máximo N POSTs, contados no Postgres na própria porta.

    def _campaign_scope(self) -> ColumnElement[bool]:
        """Filtro extra das campanhas que este processo pode reivindicar."""
        return true()

    def _configured_scope(self) -> ColumnElement[bool]:
        """WA_SEND_CAMPAIGN_IDS (go-live controlado): só estas campanhas são reivindicadas. Vazio = todas.

        Fica fora dos ganchos: nenhum executor derivado o desliga.
        """
        scope = self._settings.send_campaign_scope
        return true() if scope is None else Campaign.id.in_(sorted(scope))

    def _in_configured_scope(self, campaign_id: int) -> bool:
        scope = self._settings.send_campaign_scope
        return scope is None or campaign_id in scope

    def _recipient_scope(self) -> ColumnElement[bool]:
        """Filtro extra das linhas que este processo pode reivindicar."""
        return true()

    async def _scope_refusal(
        self,
        session: AsyncSession,
        row: Claimed,
        campaign: Campaign,
        recipient: CampaignRecipient,
        contact: Contact,
    ) -> "_Skip | None":
        """Recusa extra na porta, antes da vaga do número. None = segue."""
        return None

    async def _take_post_budget(self, session: AsyncSession, campaign: Campaign) -> bool:
        """Último passo da porta, na mesma transação do locked_at. False = não autoriza o POST."""
        return True

    def _real_send_open(self) -> bool:
        """T11: lido na hora (nunca guardado). Registra no log só a mudança de estado, não cada ciclo."""
        allowed = self._settings.real_send_allowed
        if not allowed and not self._real_send_blocked_logged:
            logger.warning("real_send_disabled", provider=self._provider.name)
        self._real_send_blocked_logged = not allowed
        return allowed

    # ---------------- ciclo ----------------

    async def run_once(self) -> int:
        """Um ciclo: reivindica um lote e processa linha a linha. Devolve quantas linhas foram processadas."""
        if self._stop.is_set():
            return 0
        if not self._real_send_open():
            # T11: com a trava fechada nada é reivindicado. A fila fica intacta (sem tentativa, sem 'sending')
            # e o worker só volta a olhar no próximo intervalo de polling: não gira a fila à toa.
            return 0
        claimed = await self.claim()
        processed = 0
        returned: set[int] = set()  # linhas devolvidas junto com uma campanha parada
        try:
            for row in claimed:
                if row.id in returned:
                    processed += 1
                    continue
                if self._stop.is_set():
                    await self._release_many(claimed[processed:], reason="encerramento")
                    break
                if not self._real_send_open():
                    await self._release_many(claimed[processed:], reason=REAL_SEND_DISABLED_REASON)
                    break
                self._post_started = False
                halted = await self._process(row)
                processed += 1
                if halted:
                    # Campanha parada: o resto do lote dela volta à fila de uma vez, sem vaga nem porta.
                    rest = [r for r in claimed[processed:] if r.campaign_id == row.campaign_id]
                    if rest:
                        await self._release_many(rest, reason=HALTED_REASON)
                        returned.update(r.id for r in rest)
        except BaseException:
            # Erro inesperado: o que não foi autorizado volta para a fila; a linha autorizada fica 'sending'
            # (o provedor pode ter aceitado) e o agendador a transforma em 'unknown'.
            first_unsent = processed + 1 if self._post_started else processed
            await self._release_many(claimed[first_unsent:], reason="erro no worker")
            raise
        return processed

    async def claim(self) -> list[Claimed]:
        now = self._clock()
        settings = self._settings
        async with self._sessionmaker() as session, session.begin():
            campaigns = list(
                await session.scalars(
                    select(Campaign).where(
                        Campaign.status == CampaignStatus.RUNNING,
                        or_(Campaign.send_deadline.is_(None), Campaign.send_deadline > now),
                        self._configured_scope(),
                        self._campaign_scope(),
                    )
                )
            )
            rates = {
                c.id: min(
                    float(c.rate_per_second or settings.send_rate_per_second), settings.send_rate_per_second
                )
                for c in campaigns
                if is_open(now, settings, c.send_window_start, c.send_window_end)
            }
            open_ids = list(rates)
            if not open_ids:
                return []
            await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": CLAIM_LOCK_KEY})
            used = await used_last_24h(session, now, include_in_flight=True)
            available = settings.messaging_limit_24h - used
            if available <= 0:
                await self._record_limit(session, now, used, blocked=True)
                return []
            if self._limit_blocked:
                await self._record_limit(session, now, used, blocked=False)

            candidates = (
                select(CampaignRecipient.id, CampaignRecipient.contact_id, Template.category)
                .join(Template, Template.id == CampaignRecipient.template_id)
                .where(
                    CampaignRecipient.campaign_id.in_(open_ids),
                    CampaignRecipient.status.in_(QUEUE_STATUSES),
                    CampaignRecipient.next_attempt_at <= now,
                    self._recipient_scope(),
                )
                .order_by(CampaignRecipient.next_attempt_at, CampaignRecipient.id)
                .limit(min(settings.worker_batch_size, available))
                .with_for_update(of=CampaignRecipient, skip_locked=True)
            )
            frequency_cap = settings.marketing_frequency_cap_days > 0
            if frequency_cap:
                candidates = candidates.where(_no_marketing_in_flight())
            found = (await session.execute(candidates)).all()
            ids = _one_marketing_per_contact(found) if frequency_cap else [r.id for r in found]
            result = await session.execute(
                update(CampaignRecipient)
                .where(CampaignRecipient.id.in_(ids))
                .values(
                    status=RecipientStatus.SENDING,
                    locked_at=None,  # reserva: só a porta autoriza o POST
                    updated_at=now,  # início da reserva, no relógio que recover_stale compara
                    attempts=CampaignRecipient.attempts + 1,
                )
                .returning(
                    CampaignRecipient.id,
                    CampaignRecipient.campaign_id,
                    CampaignRecipient.attempts,
                    CampaignRecipient.deferred_count,
                )
                .execution_options(synchronize_session=False)
            )
            rows = [
                Claimed(id=r[0], campaign_id=r[1], attempts=r[2], deferred_count=r[3], rate=rates[r[1]])
                for r in result.all()
            ]
        return sorted(rows, key=lambda r: r.id)

    async def _record_limit(self, session: AsyncSession, now: datetime, used: int, *, blocked: bool) -> None:
        next_at = await next_slot_at(session, now) if blocked else None
        await set_status(
            session,
            MESSAGING_LIMIT,
            {
                "blocked": blocked,
                "limit": self._settings.messaging_limit_24h,
                "used_last_24h": used,
                "next_available_at": next_at.isoformat() if next_at else None,
                "checked_at": now.isoformat(),
            },
        )
        if blocked and not self._limit_blocked:
            logger.warning("messaging_limit_reached", used=used, next_available_at=str(next_at))
        self._limit_blocked = blocked

    # ---------------- uma linha ----------------

    async def _process(self, row: Claimed) -> bool:
        """Uma linha do lote. True = a campanha dela parou (o chamador devolve o resto do lote de uma vez)."""
        # O ritmo vem antes da porta: depois da espera da vaga, tudo é conferido de novo e o POST sai já.
        # Nada fica autorizado (locked_at) durante a espera: uma queda aqui devolve a linha à fila.
        rate = await self._live_rate(row)
        if rate is None:
            # Campanha parada antes da vaga de ritmo: não gasta vaga nem espera; a porta nem é aberta.
            await self._release_many([row], reason=HALTED_REASON)
            return True
        if not await self._pace(row, rate) or self._stop.is_set():
            await self._release_many([row], reason="encerramento")
            return False
        while True:
            prepared = await self._prepare(row)
            if not isinstance(prepared, _Wait):
                break
            # Espera a vaga do número FORA da transação e refaz a porta inteira (pausa, janela, supressão...).
            if not await self._limiter.wait(prepared.seconds) or self._stop.is_set():
                await self._release_many([row], reason="encerramento")
                return False
        if isinstance(prepared, _Halt):
            return True
        if prepared is None:
            return False
        started = time.monotonic()
        self._post_started = True
        settings = self._settings
        permit = SendPermit(
            max_lag_seconds=settings.wa_rate_max_start_lag_ms / 1000,
            acquire=partial(
                self._limiter.authorize,
                settings.sender_number_key,
                settings.number_slot_interval,
                settings.number_rate_per_second,
                settings.wa_rate_max_start_lag_ms / 1000,
            ),
            granted_at=prepared.slot_requested_at,
        )
        token = CURRENT_PERMIT.set(permit)
        try:
            result = await self._provider.send_template(prepared.request)
        except Exception as exc:  # bug no provedor: pode ter saído → tratar como desconhecido, nunca reenviar
            logger.exception("provider_crashed", recipient_id=row.id)
            result = SendResult(
                outcome=SendOutcome.UNKNOWN,
                endpoint_used=self._fallback_endpoint(),
                error=ProviderError(
                    code=None,
                    title="Falha inesperada no envio",
                    message=str(exc)[:500],
                    kind=ErrorKind.OUTCOME_UNKNOWN,
                ),
            )
        finally:
            CURRENT_PERMIT.reset(token)
        latency_ms = int((time.monotonic() - started) * 1000)
        outcome = await self._record(row, prepared, result)
        code = result.error.code if result.error else None
        logger.info(
            "send_result",
            campaign_id=row.campaign_id,
            recipient_id=row.id,
            to=mask_phone(prepared.phone),
            result=outcome,
            code=code,
            http_status=result.http_status,
            latency_ms=latency_ms,
            **result.diagnostics,
        )
        return False

    def _fallback_endpoint(self) -> SendEndpoint:
        return SendEndpoint.MOCK if self._provider.name == "mock" else SendEndpoint.MESSAGES

    async def _live_rate(self, row: Claimed) -> float | None:
        """Ritmo atual da campanha, relido a cada linha (o ajuste do admin vale já no lote em curso), limitado
        por SEND_RATE_PER_SECOND. None = a campanha parou (pausa, cancelamento, janela ou prazo final).

        Leitura simples, sem trava: é só para não gastar vaga nem espera; a porta confere tudo de novo."""
        settings = self._settings
        async with self._sessionmaker() as session:
            campaign = await session.get(Campaign, row.campaign_id)
        if campaign is None or not campaign_live(campaign, self._clock(), settings):
            return None
        return min(
            float(campaign.rate_per_second or settings.send_rate_per_second), settings.send_rate_per_second
        )

    async def _pace(self, row: Claimed, rate: float) -> bool:
        """Vaga da campanha (a do número é tomada na porta). False = o worker foi parado durante a espera."""
        return await self._limiter.acquire(campaign_key(row.campaign_id), rate)

    async def _prepare(self, row: Claimed) -> _Prepared | _Wait | _Halt | None:
        """Porta final antes do POST. None = a linha não sai agora (já resolvida ou devolvida à fila);
        _Wait = tudo certo, mas a vaga do número ainda não está livre (nada autorizado); _Halt = a campanha
        parou e a linha já voltou à fila."""
        now = self._clock()
        started = time.monotonic()
        async with self._sessionmaker() as session, session.begin():
            verdict = await self._gate(session, row, now)
        if isinstance(verdict, _Wait):
            # Acorda adiantado o quanto a porta levou até o UPDATE da vaga: a próxima tentativa chega à vaga
            # perto do instante em que ela fica livre. Só afeta a vazão; o limite é a condição atômica do
            # banco.
            return _Wait(max(verdict.seconds - (verdict.requested_at - started), 0.0))
        if isinstance(verdict, _Prepared):
            return verdict
        if isinstance(verdict, _Halt):
            await self._release_many([row], reason=HALTED_REASON)
            return verdict
        if verdict is not None:
            await verdict()  # fora da transação da porta (que segura os locks da linha e da campanha)
        return None

    async def _gate(
        self, session: AsyncSession, row: Claimed, now: datetime
    ) -> _Prepared | _Wait | _Halt | _Skip | None:
        settings = self._settings
        # FOR SHARE: um UPDATE concorrente em campaigns (pausa/cancelamento pela API) espera esta transação
        # curta terminar, ou já terminou e o novo status é visto aqui.
        campaign = await session.get(Campaign, row.campaign_id, with_for_update={"read": True})
        recipient = await session.get(CampaignRecipient, row.id, with_for_update=True)
        if recipient is None or campaign is None:
            return None
        if recipient.status is not RecipientStatus.SENDING:
            # Ex.: a reserva expirou durante uma espera longa e a linha voltou à fila. Nunca enviar.
            logger.warning("recipient_changed_before_send", recipient_id=row.id, status=str(recipient.status))
            return None
        if recipient.locked_at is not None:
            # Lote antigo em memória: outro worker reivindicou a linha depois e já autorizou o POST.
            logger.warning("recipient_post_already_authorized", recipient_id=row.id)
            return None
        if not campaign_live(campaign, now, settings):
            # Pausa, cancelamento, janela fechada ou prazo final vencido: nenhum POST. A linha volta à fila
            # sem gastar tentativa (depois do prazo, o agendador a encerra como 'expired').
            return _Halt()
        if campaign.wa_provider != self._provider.name:
            # Campanha de simulação nunca sai pelo provedor real porque o WA_PROVIDER mudou, nem o contrário.
            mismatch = AppError(
                "provider_mismatch",
                f"Campanha do provedor {campaign.wa_provider}, mas o worker usa {self._provider.name}. "
                "Nada foi enviado: alinhe o WA_PROVIDER e retome, ou cancele a campanha.",
                status_code=409,
            )
            return partial(self._release_and_pause, row, mismatch)
        if not settings.real_send_allowed:
            # T11, conferido de novo na porta (que é refeita depois de cada espera de vaga): antes da vaga do
            # número e do locked_at. A linha volta à fila sem gastar tentativa.
            return partial(self._release_many, [row], reason=REAL_SEND_DISABLED_REASON)
        if not self._in_configured_scope(campaign.id):
            # Defesa em profundidade: um executor derivado pode reivindicar por outro filtro. Fora do escopo,
            # nenhum POST: a linha volta à fila sem gastar tentativa.
            return partial(self._release_many, [row], reason=OUT_OF_SCOPE_REASON)
        contact = (
            await session.get(Contact, recipient.contact_id, with_for_update={"read": True})
            if recipient.contact_id
            else None
        )
        template = (
            await session.get(Template, recipient.template_id, with_for_update={"read": True})
            if recipient.template_id
            else None
        )
        refuse = partial(self._finish, row, before_post=True)
        if contact is None or template is None:
            return partial(refuse, RecipientStatus.FAILED, title="Destinatário sem contato ou template")

        if await find_suppression(session, contact.phone_e164) is not None:
            return partial(refuse, RecipientStatus.SUPPRESSED, title="Número na lista de supressão")
        if contact.opt_in_status is not OptInStatus.OPTED_IN:
            return partial(refuse, RecipientStatus.SUPPRESSED, title="Contato sem opt-in no momento do envio")
        if is_delivery_blocked(contact, now):
            # 131026 recente: o número não recebe agora. Não é supressão: a linha é pulada, sem POST.
            assert contact.delivery_blocked_until is not None
            until = contact.delivery_blocked_until.astimezone(settings.tz).strftime("%d/%m/%Y")
            return partial(
                refuse,
                RecipientStatus.SKIPPED,
                code=contact.delivery_block_code,
                title=(
                    f"Número sem entrega recente (erro {contact.delivery_block_code}): bloqueado até {until}"
                ),
            )
        if template.category is TemplateCategory.MARKETING and await has_pending_candidate(
            session, contact.id
        ):
            # D17: opt-out encontrado no histórico bloqueia marketing até a conciliação por um analista.
            return partial(
                refuse, RecipientStatus.SUPPRESSED, title="Opt-out do histórico aguardando conciliação"
            )
        try:
            check_templates_for_send(campaign, {template.id: template})
        except AppError as exc:
            return partial(self._release_and_pause, row, exc)
        days = settings.marketing_frequency_cap_days
        if template.category is TemplateCategory.MARKETING and days > 0:
            recent = await recently_marketed(session, campaign.id, [contact], now - timedelta(days=days))
            if contact.id in recent:
                message = frequency_cap_message(days)
                return partial(
                    refuse,
                    RecipientStatus.SKIPPED,
                    title=message,
                    validation_issue=issue(FREQUENCY_CAP, message),
                )

        try:
            await check_budget_for_send(session, campaign, settings)
        except AppError as exc:
            return partial(self._release_and_pause, row, exc)

        try:
            request = self._build_request(recipient, contact, template)
        except ValueError as exc:
            return partial(
                refuse,
                RecipientStatus.FAILED,
                title="Requisição de envio inválida",
                detail=str(exc)[:1000],
            )
        scoped = await self._scope_refusal(session, row, campaign, recipient, contact)
        if scoped is not None:
            return scoped
        # Último passo da porta: a vaga do número, só se já estiver livre (o lock da linha vai até o commit).
        take = await self._limiter.try_take(
            session,
            settings.sender_number_key,
            settings.number_slot_interval,
            settings.number_rate_per_second,
            lag_factor=1 + settings.wa_rate_max_start_lag_ms / 1000,
        )
        if not take.taken:
            return _Wait(take.wait_seconds, take.requested_at)
        if not await self._take_post_budget(session, campaign):
            # Teto de POSTs do executor restrito esgotado: nada autorizado; volta à fila sem tentativa.
            return partial(self._release_many, [row], reason="teto de envios do executor restrito")
        snapshot = build_send_snapshot(recipient, campaign, template, request, now)
        recipient.send_snapshot = snapshot
        recipient.locked_at = now  # autoriza o POST: precisa estar no banco antes de o HTTP começar
        return _Prepared(
            slot_requested_at=take.requested_at,
            request=request,
            phone=contact.phone_e164,
            template_name=template.name,
            attempts=recipient.attempts,
            deferred_count=recipient.deferred_count,
            snapshot=snapshot,
        )

    async def _release_and_pause(self, row: Claimed, exc: AppError) -> None:
        # Nesta ordem: uma queda entre as duas deixa a linha na fila, e a porta repete a recusa. Na ordem
        # inversa, ela ficaria em 'sending' e viraria 'unknown' sem POST.
        await self._release_many([row], reason=exc.code)
        await self._pause(row.campaign_id, exc.message, code=None, reason_code=exc.code)

    def _build_request(
        self, recipient: CampaignRecipient, contact: Contact, template: Template
    ) -> SendTemplateRequest:
        header: HeaderParam | None = None
        value = recipient.header_media_url
        if template.header_type in _MEDIA and value:
            header = HeaderParam(type=_MEDIA[template.header_type], value=value)  # type: ignore[arg-type]
        elif template.header_type is HeaderType.TEXT and template.header_param_count and value:
            header = HeaderParam(type="text", value=value, parameter_name=header_parameter_name(template))
        buttons = [
            ButtonParam(index=int(b["index"]), payload=f"r{recipient.id}|b{b['index']}")
            for b in template.buttons
            if str(b.get("type", "")).upper() == "QUICK_REPLY"
        ]
        return SendTemplateRequest(
            to=contact.phone_e164,
            template_name=template.name,
            language=template.language,
            category=template.category,
            parameter_format=template.parameter_format,
            body_params=recipient.params,
            header=header,
            buttons=buttons,
            callback_data=f"r:{recipient.id}",
        )

    # ---------------- resultado ----------------

    async def _record(self, row: Claimed, prepared: _Prepared, result: SendResult) -> str:
        """Grava o resultado conforme o ErrorKind. Devolve o rótulo para o log."""
        error = result.error
        if result.outcome is SendOutcome.ACCEPTED:
            await self._mark_sent(row, prepared, result)
            await self._reward_number()
            return "sent"
        if result.outcome is SendOutcome.UNKNOWN or (error and error.kind is ErrorKind.OUTCOME_UNKNOWN):
            await self._finish(row, RecipientStatus.UNKNOWN, error=error, endpoint=result)
            return "unknown"

        kind = error.kind if error else ErrorKind.UNKNOWN
        code = error.code if error else None
        if kind is ErrorKind.RATE_DEFERRED:
            # O provedor prova que nenhum POST saiu (a cerca de ritmo estourou): volta à fila, sem tentativa.
            await self._release_many([row], reason="vaga de ritmo expirada antes do POST", error=error)
            return "rate_deferred"
        if kind is ErrorKind.SEND_DISABLED:
            # T11: a última verificação, no provedor, barrou o POST. Nada saiu: volta à fila, sem tentativa,
            # sem supressão e sem 'unknown'. O próximo ciclo nem reivindica (run_once).
            await self._release_many([row], reason=REAL_SEND_DISABLED_REASON, error=error)
            return "send_disabled"
        settings = self._settings
        now = self._clock()
        if kind is ErrorKind.RETRYABLE and is_rate_limited(result) and result.wamid is None:
            # Recusa explícita por ritmo: o provedor respondeu e não aceitou. Não é falha da linha nem
            # resultado desconhecido: volta à fila sem gastar tentativa, depois do cooldown do número.
            assert error is not None
            await self._finish(
                row,
                RecipientStatus.QUEUED,
                error=error.model_copy(update={"title": _rate_limited_title(result)}),
                endpoint=result,
                next_attempt_at=now + retry_delay(settings, 1, code, self._jitter()),
                refund_attempt=True,
                rate_limited=True,
            )
            await self._rate_limited(row, result)
            return "rate_limited"
        if kind is ErrorKind.RETRYABLE:
            if prepared.attempts >= settings.max_send_attempts:
                await self._finish(row, RecipientStatus.FAILED, error=error, endpoint=result)
                label = "failed_max_attempts"
            else:
                next_at = now + retry_delay(settings, prepared.attempts, code, self._jitter())
                await self._finish(
                    row, RecipientStatus.QUEUED, error=error, endpoint=result, next_attempt_at=next_at
                )
                label = "retry"
            return label
        if kind is ErrorKind.DEFER_24H:
            if prepared.deferred_count == 0:
                next_at = now + timedelta(hours=settings.defer_131049_hours)
                deadline = await self._deadline(row.campaign_id)
                if deadline is not None and next_at >= deadline:
                    # O reenvio cairia depois do prazo final: a mensagem estaria vencida. Encerra já.
                    await self._finish(row, RecipientStatus.EXPIRED, error=error, endpoint=result)
                    return "expired_deadline"
                await self._finish(
                    row,
                    RecipientStatus.DEFERRED,
                    error=error,
                    endpoint=result,
                    next_attempt_at=next_at,
                    defer=True,
                )
                return "deferred"
            await self._finish(row, RecipientStatus.FAILED, error=error, endpoint=result)
            return "failed_deferred_twice"
        if kind is ErrorKind.SUPPRESS_CONTACT:
            await self._finish(row, RecipientStatus.FAILED, error=error, endpoint=result, suppress=True)
            return "failed_suppressed"
        if kind is ErrorKind.BLOCK_DELIVERY:
            # 131026: falha técnica, não retirada de consentimento. Bloqueio temporário, sem supressão.
            await self._finish(row, RecipientStatus.FAILED, error=error, endpoint=result, block=True)
            return "failed_delivery_blocked"
        if kind is ErrorKind.TEMPLATE_FATAL:
            await self._finish(row, RecipientStatus.FAILED, error=error, endpoint=result)
            count = await self._bump_template_fatal(row.campaign_id, now)
            if code in ALERT_ON_FIRST:
                await self._alert(
                    row.campaign_id, f"Template {prepared.template_name}: {_describe(error)}", code
                )
            if count >= TEMPLATE_FATAL_PAUSE_AFTER:
                await self._pause(
                    row.campaign_id,
                    f"{count} erros de template seguidos ({_describe(error)}). Revise o template e retome.",
                    code=code,
                )
            return "failed_template"
        if kind is ErrorKind.ACCOUNT_FATAL:
            await self._release_many([row], reason="erro de conta", error=error)
            await self._pause(row.campaign_id, f"Erro de conta: {_describe(error)}", code=code)
            return "account_paused"
        if kind is ErrorKind.UNKNOWN:
            logger.warning(
                "unmapped_error_code", code=code, recipient_id=row.id, http_status=result.http_status
            )
        await self._finish(row, RecipientStatus.FAILED, error=error, endpoint=result)
        return "failed"

    async def _mark_sent(self, row: Claimed, prepared: _Prepared, result: SendResult) -> None:
        now = self._clock()
        async with self._sessionmaker() as session, session.begin():
            recipient = await session.get(CampaignRecipient, row.id, with_for_update=True)
            if recipient is None or recipient.status not in (
                RecipientStatus.SENDING,
                RecipientStatus.UNKNOWN,
            ):
                logger.warning("recipient_changed_during_send", recipient_id=row.id)
                return
            if recipient.status is RecipientStatus.UNKNOWN:
                # O agendador desistiu da linha durante um POST lento; o provedor confirmou: grava o envio.
                logger.warning("unknown_recipient_confirmed_sent", recipient_id=row.id)
            contact = await session.get(Contact, recipient.contact_id)
            template = await session.get(Template, recipient.template_id)
            assert contact is not None and template is not None
            recipient.status = RecipientStatus.SENT
            recipient.wamid = result.wamid
            recipient.wa_id = result.wa_id
            recipient.sent_at = now
            recipient.endpoint_used = result.endpoint_used
            recipient.locked_at = None
            recipient.last_error_code = recipient.last_error_title = recipient.last_error_detail = None
            if result.wa_id:
                contact.wa_id = result.wa_id
            if template.category is TemplateCategory.MARKETING:
                contact.last_marketing_sent_at = now
            # Envio aceito encerra a sequência de erros de template da campanha, em todos os workers.
            await clear_template_fatal(session, row.campaign_id)

            conversation_id = await self._conversation_id(session, contact.id, now)
            session.add(
                Message(
                    wamid=result.wamid,
                    conversation_id=conversation_id,
                    contact_id=contact.id,
                    campaign_recipient_id=recipient.id,
                    direction=MessageDirection.OUT,
                    origin=MessageOrigin.MOCK if self._provider.name == "mock" else MessageOrigin.API,
                    type=MessageType.TEMPLATE,
                    body=render_preview(template, recipient.params, recipient.header_media_url)["body"],
                    payload=prepared.request.model_dump(mode="json"),
                    send_snapshot=prepared.snapshot,
                    # Aceita pela API; sent/delivered/read chegam pelos webhooks (B10) e só avançam (regra 6).
                    status=MessageStatus.PENDING,
                    status_updated_at=now,
                    wa_timestamp=now,
                )
            )

    async def _conversation_id(self, session: AsyncSession, contact_id: int, now: datetime) -> int:
        stmt = insert(Conversation).values(contact_id=contact_id, last_message_at=now)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Conversation.contact_id],
                set_={"last_message_at": stmt.excluded.last_message_at},
            )
        )
        conversation_id = await session.scalar(
            select(Conversation.id).where(Conversation.contact_id == contact_id)
        )
        assert conversation_id is not None
        return conversation_id

    async def _finish(
        self,
        row: Claimed,
        status: RecipientStatus,
        *,
        error: ProviderError | None = None,
        endpoint: SendResult | None = None,
        title: str | None = None,
        detail: str | None = None,
        code: int | None = None,
        next_attempt_at: datetime | None = None,
        defer: bool = False,
        suppress: bool = False,
        block: bool = False,
        validation_issue: dict[str, str] | None = None,
        before_post: bool = False,
        refund_attempt: bool = False,
        rate_limited: bool = False,
    ) -> None:
        """Grava o desfecho de uma linha numa transação curta (só se ela ainda estiver 'sending').

        refund_attempt: o provedor recusou com prova (resposta, sem aceite) por motivo que não é da linha
        (ritmo): a tentativa gasta na reivindicação é devolvida. rate_limited: conta em rate_limited_count.

        before_post: desfecho decidido pela porta, sem POST. A transação da porta já fechou, então outro
        worker pode ter autorizado a linha nesse meio-tempo; esse desfecho não sobrescreve a autorização.
        """
        async with self._sessionmaker() as session, session.begin():
            recipient = await session.get(CampaignRecipient, row.id, with_for_update=True)
            if (
                recipient is None
                or recipient.status is not RecipientStatus.SENDING
                or (before_post and recipient.locked_at is not None)
            ):
                logger.warning("recipient_changed_during_send", recipient_id=row.id)
                return
            if status in QUEUE_STATUSES and await campaign_is_cancelled(session, row.campaign_id):
                status = RecipientStatus.CANCELLED  # nunca reenfileira em campanha cancelada
            recipient.status = status
            if refund_attempt:
                recipient.attempts = max(recipient.attempts - 1, 0)
            if rate_limited:
                recipient.rate_limited_count += 1
            if validation_issue is not None:
                recipient.validation_errors = [*recipient.validation_errors, validation_issue]
            recipient.locked_at = None
            if error is not None:
                recipient.last_error_code = error.code
                recipient.last_error_title = (error.title or error.message or "")[:1000] or None
                recipient.last_error_detail = (error.details or error.message or "")[:2000] or None
            else:
                recipient.last_error_code = code
                recipient.last_error_title = title
                recipient.last_error_detail = detail
            if endpoint is not None:
                recipient.endpoint_used = endpoint.endpoint_used
            if next_attempt_at is not None:
                recipient.next_attempt_at = next_attempt_at
            if defer:
                recipient.deferred_count += 1
            if status is RecipientStatus.FAILED:
                recipient.failed_at = self._clock()
            if block and recipient.contact_id is not None:
                contact = await session.get(Contact, recipient.contact_id, with_for_update=True)
                if contact is not None:
                    await block_delivery(
                        session,
                        contact,
                        code=error.code if error is not None and error.code else UNDELIVERABLE_CODE,
                        at=self._clock(),
                        days=self._settings.undeliverable_block_days,
                        origin="send_response",
                        recipient_id=recipient.id,
                    )
            if suppress and recipient.contact_id is not None:
                contact = await session.get(Contact, recipient.contact_id)
                if contact is not None:
                    # SUPPRESS_CONTACT é só o 131050 (o usuário parou o marketing desta empresa).
                    reason = SuppressionReason.MARKETING_OPT_OUT
                    await add_suppression(
                        session,
                        contact.phone_e164,
                        reason=reason,
                        source=SuppressionSource.WEBHOOK_ERROR,
                        note=f"Erro {error.code if error else '?'} no envio (recipient {recipient.id})",
                    )

    async def _release_many(
        self, rows: list[Claimed], *, reason: str, error: ProviderError | None = None
    ) -> None:
        """Devolve à fila, sem gastar tentativa, linhas que comprovadamente não saíram.

        Sem `error`, são reservas: linha com o POST autorizado fica de fora, mesmo que seja a cópia antiga de
        um lote que outro worker reivindicou. Com `error`, o chamador é o dono do POST e o provedor recusou
        com prova.
        """
        if not rows:
            return
        values: dict[str, Any] = {
            "status": RecipientStatus.QUEUED,
            "locked_at": None,
            "attempts": CampaignRecipient.attempts - 1,
        }
        if error is not None:
            values |= {
                "last_error_code": error.code,
                "last_error_title": error.title,
                "last_error_detail": error.details or error.message,
            }
        released = 0
        async with self._sessionmaker() as session, session.begin():
            for campaign_id in sorted({r.campaign_id for r in rows}):
                cancelled = await campaign_is_cancelled(session, campaign_id)
                result = await session.execute(
                    update(CampaignRecipient)
                    .where(
                        CampaignRecipient.id.in_([r.id for r in rows if r.campaign_id == campaign_id]),
                        CampaignRecipient.status == RecipientStatus.SENDING,
                        true() if error is not None else CampaignRecipient.locked_at.is_(None),
                    )
                    # Campanha cancelada: a linha não volta para a fila, vira 'cancelled' como as demais.
                    .values(**(values | {"status": RecipientStatus.CANCELLED} if cancelled else values))
                    .execution_options(synchronize_session=False)
                )
                released += int(getattr(result, "rowcount", 0) or 0)
        logger.info("recipients_released", count=released, reason=reason)

    async def _pause(
        self, campaign_id: int, reason: str, *, code: int | None, reason_code: str | None = None
    ) -> None:
        async with self._sessionmaker() as session, session.begin():
            campaign = await session.get(Campaign, campaign_id, with_for_update=True, populate_existing=True)
            if campaign is not None and campaign.status is CampaignStatus.RUNNING:
                await transition(
                    session,
                    campaign,
                    CampaignStatus.PAUSED,
                    user=None,
                    reason=reason[:500],
                    data={"reason_code": reason_code} if reason_code else None,
                )
            await add_alert(session, at=self._clock(), message=reason, campaign_id=campaign_id, code=code)
            await clear_template_fatal(session, campaign_id)  # retomada começa uma sequência nova
        logger.warning(
            "campaign_paused_by_worker",
            campaign_id=campaign_id,
            reason=reason,
            code=code,
            reason_code=reason_code,
        )

    async def _bump_template_fatal(self, campaign_id: int, now: datetime) -> int:
        """Sequência global de erros de template da campanha. Falhou o contador: 0 (não pausa por ele)."""
        try:
            async with self._sessionmaker() as session, session.begin():
                return await bump_template_fatal(session, campaign_id, now)
        except Exception as exc:
            logger.warning("template_fatal_count_failed", campaign_id=campaign_id, error=type(exc).__name__)
            return 0

    async def _deadline(self, campaign_id: int) -> datetime | None:
        async with self._sessionmaker() as session:
            deadline: datetime | None = await session.scalar(
                select(Campaign.send_deadline).where(Campaign.id == campaign_id)
            )
        return deadline

    async def _rate_limited(self, row: Claimed, result: SendResult) -> None:
        """HTTP 429/130429: reduz o ritmo e pausa o NÚMERO (todas as campanhas, todos os workers) e passa pelo
        disjuntor da campanha. A linha recusada já voltou à fila (sem gastar tentativa).

        Sem a pausa do número, o resto do lote seguiria batendo no limite, uma recusa por vaga.
        """
        settings = self._settings
        rate = settings.number_rate_per_second
        penalty: Penalty | None = None
        try:
            penalty = await self._limiter.penalize(
                settings.sender_number_key,
                rate=rate,
                floor=settings.wa_adaptive_min_rate,
                factor=settings.wa_adaptive_decrease_factor,
                cooldown=lambda level: rate_limit_cooldown(settings, result, level, self._cooldown_jitter()),
            )
            logger.warning(
                "rate_limit_cooldown",
                campaign_id=row.campaign_id,
                http_status=result.http_status,
                seconds=round(penalty.cooldown_seconds, 3),
                until=penalty.until.isoformat() if penalty.until else None,
                adaptive_rate=penalty.adaptive_rate,
                level=penalty.level,
                limited_seconds=round(penalty.limited_seconds, 1),
                **result.diagnostics,
            )
        except Exception as exc:  # sem a redução, o backoff da linha e o disjuntor abaixo ainda valem
            logger.warning(
                "rate_limit_cooldown_failed", campaign_id=row.campaign_id, error=type(exc).__name__
            )
        if penalty is not None and penalty.cooldown_seconds > 0:
            await self._requeue_after(row, self._clock() + timedelta(seconds=penalty.cooldown_seconds))
        try:
            await self._count_rate_limit_hit(row.campaign_id, result, penalty)
        except Exception as exc:  # o resultado do envio já foi gravado; só o alerta e a pausa se perdem
            logger.warning("rate_limit_count_failed", campaign_id=row.campaign_id, error=type(exc).__name__)

    async def _requeue_after(self, row: Claimed, until: datetime) -> None:
        """Best effort: a linha recusada só volta a ser reivindicada depois da pausa do número (+ jitter).

        `until` no relógio do sender (o mesmo de next_attempt_at); a pausa em si é a do Postgres."""
        at = until + timedelta(seconds=self._jitter())
        try:
            async with self._sessionmaker() as session, session.begin():
                await session.execute(
                    update(CampaignRecipient)
                    .where(
                        CampaignRecipient.id == row.id,
                        CampaignRecipient.status == RecipientStatus.QUEUED,
                        CampaignRecipient.next_attempt_at < at,
                    )
                    .values(next_attempt_at=at)
                    .execution_options(synchronize_session=False)
                )
        except Exception as exc:
            logger.warning("rate_limit_requeue_failed", recipient_id=row.id, error=type(exc).__name__)

    async def _reward_number(self) -> None:
        """Aceite: fecha a sequência de recusas do número e, com estabilidade, sobe o ritmo. Best effort."""
        settings = self._settings
        try:
            reward = await self._limiter.reward(
                settings.sender_number_key,
                rate=settings.number_rate_per_second,
                factor=settings.wa_adaptive_increase_factor,
                after=settings.wa_adaptive_increase_after,
                quiet_seconds=settings.wa_adaptive_increase_quiet_seconds,
            )
        except Exception as exc:
            logger.warning("rate_limit_reward_failed", error=type(exc).__name__)
            return
        if reward is not None and reward.raised:
            logger.info(
                "rate_limit_recovered",
                number_key=settings.sender_number_key,
                adaptive_rate=reward.adaptive_rate,
                authorized_rate=settings.number_rate_per_second,
            )

    async def _count_rate_limit_hit(
        self, campaign_id: int, result: SendResult | None = None, penalty: Penalty | None = None
    ) -> None:
        """Conta o 429/130429 do número e aplica o disjuntor. Contagem, alerta e pausa na mesma transação.

        Pausa a campanha só quando:
        - o número recusa há WA_RATE_LIMIT_NO_PROGRESS_MINUTES sem nenhum aceite (sem progresso seguro);
        - o Retry-After passa de 15 min (o worker não fica preso numa espera longa);
        - a redução de ritmo falhou (penalty None): volta à regra antiga, 3 recusas na janela.
        Com progresso, só um alerta por janela (a N-ésima recusa), sem pausa: o ritmo já se ajustou sozinho.
        """
        settings = self._settings
        label = _rate_limit_label(result)
        code = result.error.code if result is not None and result.error else None
        now = self._clock()
        minutes = int(RATE_LIMIT_ALERT_WINDOW.total_seconds() // 60)
        no_progress_seconds = settings.wa_rate_limit_no_progress_minutes * 60
        paused = False
        async with self._sessionmaker() as session, session.begin():
            hits = await record_rate_limit_hit(
                session,
                settings.sender_number_key,
                now,
                window=RATE_LIMIT_ALERT_WINDOW,
                threshold=RATE_LIMIT_ALERT_HITS,
            )
            rate = penalty.adaptive_rate if penalty is not None else settings.number_rate_per_second
            pause_message: str | None = None
            reason_code = "rate_limited"
            if result is not None and retry_after_exceeds_cap(result):
                pause_message = (
                    f"O provedor pediu uma pausa acima de 15 minutos ({label}). A campanha foi pausada: "
                    "retome depois do prazo indicado pelo provedor."
                )
                reason_code = "rate_limited_retry_after"
            elif penalty is not None and penalty.limited_seconds >= no_progress_seconds:
                pause_message = (
                    f"O provedor recusou por limite de ritmo ({label}) por "
                    f"{_minutes_label(penalty.limited_seconds)} sem nenhum envio aceito. Ritmo efetivo do "
                    f"número: {_rate_label(rate)} msg/s. A campanha foi pausada: confira o canal com o "
                    "provedor antes de retomar."
                )
                reason_code = "rate_limited_no_progress"
            elif penalty is None and hits is not None:
                pause_message = (
                    f"O provedor limitou o ritmo do número ({label}) {hits} vezes em {minutes} minutos e o "
                    "ajuste automático do ritmo falhou. A campanha foi pausada: reduza o ritmo se preciso e "
                    "retome."
                )
            if pause_message is not None:
                campaign = await session.get(
                    Campaign, campaign_id, with_for_update=True, populate_existing=True
                )
                if campaign is not None and campaign.status is CampaignStatus.RUNNING:
                    await transition(
                        session,
                        campaign,
                        CampaignStatus.PAUSED,
                        user=None,
                        reason=pause_message[:500],
                        data={"reason_code": reason_code},
                    )
                    paused = True
                # Retomar recomeça a contagem do período sem progresso.
                await self._limiter.clear_limited(session, settings.sender_number_key)
                await add_alert(session, at=now, message=pause_message, campaign_id=campaign_id, code=code)
            elif hits is not None:
                message = (
                    f"O provedor limitou o ritmo do número ({label}) {hits} vezes em {minutes} minutos. O "
                    f"ritmo efetivo foi reduzido automaticamente para {_rate_label(rate)} msg/s; a campanha "
                    "continua enquanto houver envios aceitos."
                )
                await add_alert(session, at=now, message=message, campaign_id=campaign_id, code=code)
        if paused or hits is not None:
            logger.warning(
                "rate_limit_repeated",
                hits=hits,
                number_key=settings.sender_number_key,
                campaign_id=campaign_id,
                paused=paused,
                adaptive_rate=penalty.adaptive_rate if penalty is not None else None,
            )

    async def _alert(self, campaign_id: int, message: str, code: int | None) -> None:
        async with self._sessionmaker() as session, session.begin():
            await add_alert(session, at=self._clock(), message=message, campaign_id=campaign_id, code=code)


def _rate_limit_label(result: SendResult | None) -> str:
    """'130429' quando a Meta deu o código; senão 'HTTP 429' (gateway/360dialog, sem código da API)."""
    code = result.error.code if result is not None and result.error else None
    if code is not None:
        return str(code)
    status = result.http_status if result is not None and result.http_status else RATE_LIMIT_HTTP_STATUS
    return f"HTTP {status}"


def _rate_limited_title(result: SendResult) -> str:
    return f"{_rate_limit_label(result)}: {RATE_LIMITED_TITLE}"


def _minutes_label(seconds: float) -> str:
    minutes = max(int(seconds // 60), 1)
    return "1 minuto" if minutes == 1 else f"{minutes} minutos"


def _describe(error: ProviderError | None) -> str:
    if error is None:
        return "erro desconhecido"
    meaning = ERROR_TABLE[error.code].meaning if error.code in ERROR_TABLE else (error.title or error.message)
    return f"{error.code}: {meaning}" if error.code is not None else str(meaning or "erro desconhecido")
