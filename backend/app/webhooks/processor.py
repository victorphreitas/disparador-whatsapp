"""Processador assíncrono de webhook_events (M2.1).

Roda no worker; desligado por padrão (EVENT_PROCESSOR_ENABLED).

Um envelope por transação:
1. reivindica UMA linha pendente com FOR UPDATE SKIP LOCKED (vários workers nunca pegam a mesma);
2. aplica todos os eventos lógicos dentro de um SAVEPOINT;
3. marca processed_at e faz commit — efeitos e marcação são atômicos.

Queda do worker no meio: a transação inteira é desfeita e a linha continua pendente (o lock some com a
conexão). Nada se perde: o evento já confirmado ao provedor (HTTP 200) está em webhook_events desde o commit
do receptor. Repetição é segura porque cada evento lógico tem event_key UNIQUE (wa_events): reprocessar um
envelope, ou receber o mesmo evento em outro envelope, não duplica efeito.

Falha ao aplicar: o SAVEPOINT é desfeito (nenhum efeito parcial), attempts+1 e next_attempt_at com backoff
exponencial (EVENT_RETRY_BASE_SECONDS · 2^(n-1), teto de 1 h). Na tentativa EVENT_MAX_ATTEMPTS a linha vai
para quarentena processing_failed. Envelope irreconhecível → quarentena invalid_format. No perfil
d360_production_direct o canal é conferido de novo (defesa em profundidade) → channel_mismatch.

Histórico (M8.2): mudanças `history` (Meta) e o envelope `{event:"history", data}` da 360dialog (F2) viram
chunks canônicos (services/history_canonical) e passam pela conferência de IDENTIDADE DO CANAL contra o canal
configurado antes de qualquer efeito, em qualquer perfil: canal divergente → channel_mismatch; canal não
declarado ou não configurado → invalid_format. Depois, um único caminho de projeção (services/history_apply).

Histórico separado do operacional: com EVENT_PROCESSOR_INCLUDE_HISTORY=false (padrão) o envelope de
histórico nem é reivindicado (history_envelope, em SQL) e fica pendente, intacto, até a importação
controlada; mensagens, status, echoes e sincronização de agenda seguem sendo processados na ordem de chegada.

Status sem mensagem conhecida (POST ainda em curso, ou webhook antes da gravação do wamid) fica 'unmatched'
e o re-casador tenta de novo a cada EVENT_REMATCH_SECONDS por EVENT_REMATCH_HOURS; depois vira 'orphan'.

Logs: só ids, contagens e códigos curtos. Nunca payload, telefone ou texto.
"""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, cast, delete, func, or_, select, true, update
from sqlalchemy.dialects.postgresql import JSONPATH
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, WebhookAuthProfile
from app.core.logging import get_logger
from app.models import WaEvent, WebhookEvent, WebhookRawBody
from app.models.enums import QuarantineReason, WaEventKind, WaEventResult
from app.services.app_contacts import apply_state_sync
from app.services.delivery_state import Projection, apply_status
from app.services.history_apply import HistoryChannelRefused, claim_event, ingest_webhook_history
from app.services.history_canonical import (
    CanonicalChunk,
    has_meta_history,
    is_partner_history,
    meta_history_chunks,
    partner_history_chunks,
)
from app.services.inbound import apply_echo, apply_inbound
from app.webhooks.channel import EXPECTED_OBJECT, channel_verdict
from app.webhooks.parser import (
    EchoInfo,
    InboundInfo,
    InvalidEnvelope,
    ParsedEvent,
    StateSyncInfo,
    StatusInfo,
    parse,
    parse_status_item,
)
from app.workers.status import set_status

logger = get_logger(__name__)

EVENTS_STATUS = "events"
MAX_BACKOFF = timedelta(hours=1)
# Ganchos de teste (falha injetada): "before_apply", "after_apply", "before_commit".
FaultHook = Callable[[str, int], Awaitable[None]]


class Quarantine(Exception):
    def __init__(self, reason: QuarantineReason, detail: str) -> None:
        super().__init__(reason.value)
        self.reason = reason
        self.detail = detail[:64]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def retry_backoff(settings: Settings, attempts: int) -> timedelta:
    delay = timedelta(seconds=settings.event_retry_base_seconds * 2 ** max(attempts - 1, 0))
    return min(delay, MAX_BACKOFF)


def pending_filter(now: datetime) -> Any:
    return and_(
        WebhookEvent.processed_at.is_(None),
        WebhookEvent.quarantined_at.is_(None),
        or_(WebhookEvent.next_attempt_at.is_(None), WebhookEvent.next_attempt_at <= now),
    )


_HISTORY_CHANGE = '$.entry[*].changes[*] ? (@.field == "history")'


def history_envelope() -> Any:
    """Envelope de histórico, em SQL: as mesmas regras de has_meta_history e is_partner_history.

    Um envelope da Meta nunca mistura `history` com outros fields (cada webhook traz um só); se misturasse,
    ficaria do lado do histórico, que é o lado que espera.
    """
    payload = WebhookEvent.payload
    meta = and_(
        payload["object"].astext == EXPECTED_OBJECT,
        func.jsonb_path_exists(payload, cast(_HISTORY_CHANGE, JSONPATH)),
    )
    partner = and_(
        ~payload.has_key("object"),
        payload["event"].astext == "history",
        func.jsonb_typeof(payload["data"]["history"]) == "array",
    )
    return or_(meta, partner)


class EventProcessor:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        settings: Settings,
        *,
        clock: Callable[[], datetime] = _utcnow,
        fault: FaultHook | None = None,
        include_history: bool | None = None,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._settings = settings
        self._clock = clock
        self._fault = fault
        # Sem histórico (EVENT_PROCESSOR_INCLUDE_HISTORY=false): o envelope de histórico nem é reivindicado
        # e fica pendente, intacto. O resto da fila não espera por ele (ordem por id, entre os operacionais).
        self._include_history = (
            settings.event_processor_include_history if include_history is None else include_history
        )

    async def run_once(self) -> int:
        """Processa até EVENT_BATCH_SIZE envelopes (um por transação). Devolve quantos tirou da fila."""
        done = 0
        while done < self._settings.event_batch_size and await self.process_one():
            done += 1
        return done

    async def tick(self) -> int:
        """Um ciclo do laço do worker: fila, re-casamento, retenção dos bytes e resumo operacional."""
        done = await self.run_once()
        await self.rematch_once()
        await self.purge_raw_bodies()
        await self.publish_summary()
        return done

    async def _hook(self, stage: str, event_id: int) -> None:
        if self._fault is not None:
            await self._fault(stage, event_id)

    async def process_one(self, *, only_id: int | None = None) -> bool:
        """Um envelope pendente; only_id restringe a este evento (processamento restrito)."""
        now = self._clock()
        async with self._sessionmaker() as session, session.begin():
            row = await session.scalar(
                select(WebhookEvent)
                .where(
                    pending_filter(now),
                    WebhookEvent.id == only_id if only_id is not None else true(),
                    true() if self._include_history else ~history_envelope(),
                )
                .order_by(WebhookEvent.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if row is None:
                return False
            event_id, attempts = row.id, row.attempts
            try:
                async with session.begin_nested():
                    await self._hook("before_apply", event_id)
                    counts = await self._apply(session, row, now)
                    await self._hook("after_apply", event_id)
            except Quarantine as exc:
                await self._quarantine(session, event_id, exc.reason, exc.detail, now)
                logger.warning(
                    "webhook_event_quarantined", event_id=event_id, reason=exc.reason, detail=exc.detail
                )
                return True
            except Exception as exc:
                await self._fail(session, event_id, attempts + 1, exc, now)
                return True
            await session.execute(
                update(WebhookEvent)
                .where(WebhookEvent.id == event_id)
                .values(processed_at=now, error=None, next_attempt_at=None)
            )
            await self._hook("before_commit", event_id)
        logger.info("webhook_event_processed", event_id=event_id, **counts)
        return True

    async def _quarantine(
        self,
        session: AsyncSession,
        event_id: int,
        reason: QuarantineReason,
        detail: str,
        now: datetime,
        **extra: Any,
    ) -> None:
        # UPDATE explícito: o rollback do SAVEPOINT pode ter expirado o objeto ORM.
        await session.execute(
            update(WebhookEvent)
            .where(WebhookEvent.id == event_id)
            .values(
                quarantined_at=now,
                quarantine_reason=reason,
                quarantine_detail=detail[:64],
                next_attempt_at=None,
                **extra,
            )
        )

    async def _fail(
        self, session: AsyncSession, event_id: int, attempts: int, exc: Exception, now: datetime
    ) -> None:
        # Só o tipo do erro: a mensagem de exceção do banco pode conter valores do payload.
        error = type(exc).__name__[:200]
        if attempts >= self._settings.event_max_attempts:
            await self._quarantine(
                session,
                event_id,
                QuarantineReason.PROCESSING_FAILED,
                error,
                now,
                attempts=attempts,
                error=error,
            )
            logger.error(
                "webhook_event_quarantined",
                event_id=event_id,
                reason=QuarantineReason.PROCESSING_FAILED,
                attempts=attempts,
                error=error,
            )
            return
        await session.execute(
            update(WebhookEvent)
            .where(WebhookEvent.id == event_id)
            .values(
                attempts=attempts, error=error, next_attempt_at=now + retry_backoff(self._settings, attempts)
            )
        )
        logger.warning("webhook_event_retry", event_id=event_id, attempts=attempts, error=error)

    async def _apply(self, session: AsyncSession, row: WebhookEvent, now: datetime) -> dict[str, int]:
        settings = self._settings
        direct = WebhookAuthProfile.D360_PRODUCTION_DIRECT
        current_is_direct = settings.webhook_auth_profile is direct
        # Linha aceita pelo perfil direct exige a checagem de canal sempre, mesmo que o perfil tenha mudado
        # (inclusive depois de reenfileirada): nenhum envelope do direct produz efeito sem canal verificado.
        if row.auth_profile == direct.value or current_is_direct:
            if not current_is_direct:
                raise Quarantine(QuarantineReason.CHANNEL_MISMATCH, "channel_unverifiable")
            verdict = channel_verdict(
                row.payload,
                phone_number_id=settings.d360_phone_number_id or "",
                waba_id=settings.d360_waba_id or "",
            )
            if verdict is not None:
                raise Quarantine(*verdict)
        history: list[CanonicalChunk] = []
        try:
            if is_partner_history(row.payload):
                events: list[ParsedEvent] = []
                history = partner_history_chunks(row.payload)
            else:
                events = parse(row.payload, include_history=False)
                if has_meta_history(row.payload):
                    history = meta_history_chunks(row.payload)
        except InvalidEnvelope as exc:
            raise Quarantine(QuarantineReason.INVALID_FORMAT, exc.code) from exc
        counts: dict[str, int] = {"events": len(events), "duplicates": 0}
        if history:
            # Antes de qualquer outro efeito: a recusa desfaz o SAVEPOINT inteiro.
            try:
                totals = await ingest_webhook_history(session, settings, row.id, history)
            except HistoryChannelRefused as exc:
                reason = (
                    QuarantineReason.CHANNEL_MISMATCH
                    if exc.problem.proven_mismatch
                    else QuarantineReason.INVALID_FORMAT
                )
                raise Quarantine(reason, exc.problem.code) from exc
            counts |= totals.as_log()
        for parsed in events:
            event = await self._claim_event(session, row.id, parsed)
            if event is None:
                counts["duplicates"] += 1
                continue
            projection = await self._project(session, event, parsed, now)
            event.result = projection.result
            event.detail = projection.detail[:64] if projection.detail else None
            event.campaign_recipient_id = projection.recipient_id
            if projection.result is WaEventResult.UNMATCHED:
                event.next_rematch_at = now + timedelta(seconds=settings.event_rematch_seconds)
            # A sessão não faz autoflush: o próximo evento do mesmo envelope precisa ver este aplicado.
            await session.flush()
            key = projection.result.value
            counts[key] = counts.get(key, 0) + 1
        return counts

    async def _claim_event(
        self, session: AsyncSession, webhook_event_id: int, parsed: ParsedEvent
    ) -> WaEvent | None:
        """Insere o evento lógico; None se a mesma event_key já foi aplicada (idempotência)."""
        return await claim_event(session, parsed, webhook_event_id=webhook_event_id)

    async def _project(
        self, session: AsyncSession, event: WaEvent, parsed: ParsedEvent, now: datetime
    ) -> Projection:
        info = parsed.info
        if parsed.kind is WaEventKind.STATUS and isinstance(info, StatusInfo):
            return await apply_status(session, self._settings, info, now, event.id)
        if parsed.kind is WaEventKind.INBOUND and isinstance(info, InboundInfo):
            return await apply_inbound(session, self._settings, event, info)
        if parsed.kind is WaEventKind.ECHO and isinstance(info, EchoInfo):
            return await apply_echo(session, self._settings, event, info)
        if parsed.kind is WaEventKind.STATE_SYNC and isinstance(info, StateSyncInfo):
            return await apply_state_sync(session, self._settings, event, info)
        if parsed.kind is WaEventKind.INVALID:
            return Projection(WaEventResult.INVALID, parsed.detail)
        # provider_error, template_status, unknown: só registro (sem pausar campanha).
        return Projection(WaEventResult.RECORDED, parsed.detail or parsed.kind.value)

    # ---------------- re-casamento de status ----------------

    async def rematch_once(self) -> int:
        now = self._clock()
        settings = self._settings
        give_up_before = now - timedelta(hours=settings.event_rematch_hours)
        touched = 0
        async with self._sessionmaker() as session, session.begin():
            events = list(
                await session.scalars(
                    select(WaEvent)
                    .where(
                        WaEvent.result == WaEventResult.UNMATCHED,
                        WaEvent.kind == WaEventKind.STATUS,
                        WaEvent.next_rematch_at <= now,
                    )
                    .order_by(WaEvent.next_rematch_at, WaEvent.id)
                    .limit(settings.event_batch_size)
                    .with_for_update(skip_locked=True)
                )
            )
            for event in events:
                touched += 1
                parsed = parse_status_item(event.data)
                projection: Projection | None = None
                if isinstance(parsed.info, StatusInfo):
                    try:
                        async with session.begin_nested():
                            projection = await apply_status(session, settings, parsed.info, now, event.id)
                    except Exception as exc:
                        logger.warning(
                            "wa_event_rematch_error", wa_event_id=event.id, error=type(exc).__name__
                        )
                event.rematch_attempts += 1
                if projection is not None and projection.result is not WaEventResult.UNMATCHED:
                    event.result = projection.result
                    event.detail = projection.detail[:64] if projection.detail else None
                    event.campaign_recipient_id = projection.recipient_id
                    event.next_rematch_at = None
                elif event.created_at <= give_up_before:
                    event.result = WaEventResult.ORPHAN
                    event.next_rematch_at = None
                else:
                    event.next_rematch_at = now + timedelta(seconds=settings.event_rematch_seconds)
        return touched

    # ---------------- retenção e resumo ----------------

    async def purge_raw_bodies(self) -> int:
        """Apaga bytes vencidos só de envelopes encerrados (processados ou descartados). Quarentena fica."""
        now = self._clock()
        async with self._sessionmaker() as session, session.begin():
            ids = (
                select(WebhookRawBody.webhook_event_id)
                .join(WebhookEvent, WebhookEvent.id == WebhookRawBody.webhook_event_id)
                .where(WebhookRawBody.expires_at <= now, WebhookEvent.processed_at.is_not(None))
                .limit(self._settings.event_batch_size)
                .scalar_subquery()
            )
            result = await session.execute(
                delete(WebhookRawBody).where(WebhookRawBody.webhook_event_id.in_(ids))
            )
            purged = int(getattr(result, "rowcount", 0) or 0)
        if purged:
            logger.info("webhook_raw_bodies_purged", count=purged)
        return purged

    async def publish_summary(self) -> dict[str, Any]:
        async with self._sessionmaker() as session, session.begin():
            summary = await events_summary(session, self._clock())
            await set_status(session, EVENTS_STATUS, summary)
        return summary


async def events_summary(session: AsyncSession, now: datetime) -> dict[str, Any]:
    open_rows = and_(WebhookEvent.processed_at.is_(None), WebhookEvent.quarantined_at.is_(None))
    pending = await session.scalar(select(func.count()).where(open_rows)) or 0
    oldest = await session.scalar(select(func.min(WebhookEvent.received_at)).where(open_rows))
    quarantined = (
        await session.scalar(
            select(func.count()).where(
                WebhookEvent.quarantined_at.is_not(None), WebhookEvent.dismissed_at.is_(None)
            )
        )
        or 0
    )
    unmatched = (
        await session.scalar(select(func.count()).where(WaEvent.result == WaEventResult.UNMATCHED)) or 0
    )
    orphan = await session.scalar(select(func.count()).where(WaEvent.result == WaEventResult.ORPHAN)) or 0
    history = await session.scalar(select(func.count()).where(open_rows, history_envelope())) or 0
    oldest_operational = await session.scalar(
        select(func.min(WebhookEvent.received_at)).where(open_rows, ~history_envelope())
    )
    return {
        "at": now.isoformat(),
        "pending": int(pending),
        # O histórico parado à espera da importação não é atraso do operacional: os dois aparecem separados.
        "pending_history": int(history),
        "pending_operational": int(pending) - int(history),
        "oldest_operational_seconds": (
            int((now - oldest_operational).total_seconds()) if oldest_operational else None
        ),
        "oldest_pending_seconds": int((now - oldest).total_seconds()) if oldest else None,
        "quarantined": int(quarantined),
        "unmatched": int(unmatched),
        "orphan": int(orphan),
    }
