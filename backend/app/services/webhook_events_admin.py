"""Investigação e recuperação da quarentena de webhooks (M2.6). Só admin; toda ação é auditada.

- reenfileirar: processing_failed e invalid_format voltam à fila zerados (depois de corrigir a causa). Isso
  não relaxa o canal: o processador confere o canal de novo para toda linha aceita pelo perfil direct
  (auth_profile) e a devolve à quarentena se ainda não for verificável. channel_mismatch (divergência
  comprovada ou channel_unverifiable) SÓ se o perfil atual for d360_production_direct e o envelope casar com o
  canal configurado AGORA. Em qualquer outro caso, 409: reprocessar nunca mistura canais.
- descartar: encerra a quarentena sem processar (dismissed_at + processed_at), com justificativa.
Repetir uma ação já feita não muda nada (idempotente). Nada aqui faz commit.
"""

from datetime import UTC, datetime

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, WebhookAuthProfile
from app.core.errors import AppError
from app.models import User, WaEvent, WebhookEvent, WebhookRawBody
from app.models.enums import QuarantineReason
from app.schemas.events import EventState, WaEventOut, WebhookEventDetail, WebhookEventOut
from app.services.audit import log_action
from app.services.history_canonical import has_meta_history, is_partner_history
from app.webhooks.channel import channel_problem


def _state_filter(state: EventState) -> tuple[ColumnElement[bool], ...]:
    if state is EventState.PENDING:
        return (WebhookEvent.processed_at.is_(None), WebhookEvent.quarantined_at.is_(None))
    if state is EventState.QUARANTINED:
        return (WebhookEvent.quarantined_at.is_not(None), WebhookEvent.dismissed_at.is_(None))
    return (WebhookEvent.dismissed_at.is_not(None),)


async def list_events(session: AsyncSession, state: EventState, limit: int) -> list[WebhookEventOut]:
    rows = await session.scalars(
        select(WebhookEvent).where(*_state_filter(state)).order_by(WebhookEvent.id).limit(limit)
    )
    return [_out(row) for row in rows]


def _out(event: WebhookEvent) -> WebhookEventOut:
    out = WebhookEventOut.model_validate(event)
    payload = event.payload if isinstance(event.payload, dict) else {}
    out.carries_history = has_meta_history(payload) or is_partner_history(payload)
    return out


def _channel_ok(settings: Settings, event: WebhookEvent) -> bool | None:
    if settings.webhook_auth_profile is not WebhookAuthProfile.D360_PRODUCTION_DIRECT:
        return None
    problem = channel_problem(
        event.payload,
        phone_number_id=settings.d360_phone_number_id or "",
        waba_id=settings.d360_waba_id or "",
    )
    return problem is None


async def _get(session: AsyncSession, event_id: int, *, lock: bool = False) -> WebhookEvent:
    event = await session.get(WebhookEvent, event_id, with_for_update=lock)
    if event is None:
        raise AppError("webhook_event_not_found", "Evento de webhook não encontrado.", status_code=404)
    return event


async def event_detail(
    session: AsyncSession, settings: Settings, event_id: int, user: User
) -> WebhookEventDetail:
    event = await _get(session, event_id)
    raw = (
        await session.execute(
            select(
                WebhookRawBody.expires_at,
                (func.encode(func.sha256(WebhookRawBody.body), "hex") == WebhookRawBody.sha256).label("ok"),
                WebhookRawBody.sha256,
            ).where(WebhookRawBody.webhook_event_id == event_id)
        )
    ).first()
    wa_events = await session.scalars(
        select(WaEvent).where(WaEvent.webhook_event_id == event_id).order_by(WaEvent.id)
    )
    await log_action(session, user, "webhook_event.view", "webhook_event", event_id)
    base = _out(event).model_dump()
    return WebhookEventDetail(
        **base,
        body_sha256=event.body_sha256,
        raw_present=raw is not None,
        raw_sha256_ok=(bool(raw.ok) and raw.sha256 == event.body_sha256) if raw is not None else None,
        raw_expires_at=raw.expires_at if raw is not None else None,
        channel_ok=_channel_ok(settings, event),
        wa_events=[WaEventOut.model_validate(item) for item in wa_events],
    )


def _require_quarantined(event: WebhookEvent) -> QuarantineReason:
    if event.dismissed_at is not None:
        raise AppError("webhook_event_dismissed", "Este evento já foi descartado.", status_code=409)
    if event.quarantine_reason is None:
        raise AppError(
            "webhook_event_not_quarantined", "Este evento não está em quarentena.", status_code=409
        )
    return event.quarantine_reason


async def requeue_event(
    session: AsyncSession, settings: Settings, event_id: int, user: User, reason: str
) -> tuple[WebhookEventOut, bool]:
    event = await _get(session, event_id, lock=True)
    if event.quarantined_at is None and event.processed_at is None and event.dismissed_at is None:
        return _out(event), False  # já está na fila
    quarantine = _require_quarantined(event)
    if quarantine is QuarantineReason.CHANNEL_MISMATCH and _channel_ok(settings, event) is not True:
        raise AppError(
            "channel_still_mismatched",
            "O envelope não pertence ao canal configurado agora; reprocessar misturaria canais.",
            status_code=409,
        )
    previous = {"reason": quarantine, "detail": event.quarantine_detail, "attempts": event.attempts}
    await session.execute(
        update(WebhookEvent)
        .where(WebhookEvent.id == event_id)
        .values(
            quarantined_at=None,
            quarantine_reason=None,
            quarantine_detail=None,
            attempts=0,
            error=None,
            next_attempt_at=None,
        )
    )
    await log_action(
        session,
        user,
        "webhook_event.requeue",
        "webhook_event",
        event_id,
        {"previous": previous, "justification": reason},
    )
    await session.refresh(event)
    return _out(event), True


async def dismiss_event(
    session: AsyncSession, event_id: int, user: User, reason: str
) -> tuple[WebhookEventOut, bool]:
    event = await _get(session, event_id, lock=True)
    if event.dismissed_at is not None:
        return _out(event), False
    quarantine = _require_quarantined(event)
    now = datetime.now(UTC)
    await session.execute(
        update(WebhookEvent).where(WebhookEvent.id == event_id).values(dismissed_at=now, processed_at=now)
    )
    await log_action(
        session,
        user,
        "webhook_event.dismiss",
        "webhook_event",
        event_id,
        {"reason": quarantine, "detail": event.quarantine_detail, "justification": reason},
    )
    await session.refresh(event)
    return _out(event), True
