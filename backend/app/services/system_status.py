"""Leitura do estado operacional global (M3, GET /system/status). Só lê; nada aqui escreve.

Tudo vem do banco e vale para o sistema inteiro: heartbeats de cada worker, fila, eventos, limite de 24h,
agenda do ritmo por número, contadores globais (130429, erros de template) e alertas. Idades usam o relógio do
banco, o mesmo dos heartbeats.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import COEXISTENCE_MAX_RATE, Settings
from app.models import CampaignRecipient, SendRateSlot, SystemStatus
from app.models.enums import QUEUE_STATUSES, RecipientStatus
from app.schemas.system import (
    AlertOut,
    MessagingLimitOut,
    NumberSlotOut,
    QueueOut,
    RateApiConfig,
    RateLimitHitsOut,
    RateOut,
    RealSendApiConfig,
    RealSendOut,
    RealSendWorkers,
    SystemStatusOut,
    TemplateFatalOut,
    WebhookOut,
    WorkerOut,
    WorkerRate,
    WorkerRealSend,
    WorkersOut,
    WorkerState,
)
from app.services.messaging_limit import used_last_24h
from app.webhooks.processor import events_summary
from app.webhooks.whatsapp import LAST_WEBHOOK
from app.workers.status import (
    ALERTS,
    MESSAGING_LIMIT,
    RATE_LIMIT_HITS_PREFIX,
    TEMPLATE_FATAL_PREFIX,
    WORKER_PREFIX,
    WORKER_SILENT_AFTER_SECONDS,
)


def _parse(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def _worker(key: str, value: dict[str, Any], now: datetime) -> WorkerOut:
    seen = _parse(value.get("at"))
    age = (now - seen).total_seconds() if seen else None
    state: WorkerState
    if value.get("stopped_at"):
        state = "stopped"
    elif age is not None and age <= WORKER_SILENT_AFTER_SECONDS:
        state = "active"
    else:
        state = "silent"
    rate = value.get("rate") if isinstance(value.get("rate"), dict) else {}
    real_send = value.get("real_send") if isinstance(value.get("real_send"), dict) else {}
    return WorkerOut(
        worker_id=str(value.get("worker_id") or key.removeprefix(WORKER_PREFIX)),
        host=value.get("host"),
        pid=value.get("pid"),
        version=value.get("version"),
        provider=value.get("provider"),
        event_processor=value.get("event_processor"),
        rate=WorkerRate.model_validate(rate),
        real_send=WorkerRealSend.model_validate(real_send),
        last_seen_at=seen,
        age_seconds=round(age, 1) if age is not None else None,
        state=state,
    )


def _real_send(settings: Settings, active: list[WorkerOut], ready: int) -> RealSendOut:
    """T11: a config da API e a EFETIVA dos workers ativos (heartbeat), sem confundir as duas."""
    allowed = sum(1 for w in active if w.real_send.allowed is True)
    blocked = sum(1 for w in active if w.real_send.allowed is False)
    unknown = len(active) - allowed - blocked
    held = ready if blocked and not allowed else 0
    warning: str | None = None
    if held:
        warning = (
            f"Envio real desabilitado (WA_REAL_SEND_ENABLED=false) em todos os workers ativos: {held} "
            "mensagem(ns) pronta(s) aguardando na fila, sem gastar tentativa."
        )
    elif allowed and (blocked or unknown):
        warning = (
            "Workers ativos com a trava de envio real diferente: confira WA_REAL_SEND_ENABLED em cada um."
        )
    elif blocked:
        warning = "Envio real desabilitado nos workers ativos (WA_REAL_SEND_ENABLED=false): nada sai."
    return RealSendOut(
        api_config=RealSendApiConfig(
            provider=settings.wa_provider,
            real_provider=settings.sends_real_messages,
            enabled=settings.wa_real_send_enabled is True,
            allowed=settings.real_send_allowed,
        ),
        workers=RealSendWorkers(
            active=len(active),
            allowed=allowed,
            blocked=blocked,
            unknown=unknown,
            consistent=unknown == 0 and not (allowed and blocked),
        ),
        held_ready=held,
        warning=warning,
    )


async def collect_status(session: AsyncSession, settings: Settings) -> SystemStatusOut:
    now: datetime = (await session.execute(text("SELECT clock_timestamp()"))).scalar_one()
    rows = (await session.execute(select(SystemStatus.key, SystemStatus.value))).all()
    by_key: dict[str, dict[str, Any]] = {key: value or {} for key, value in rows}

    workers = sorted(
        (_worker(key, value, now) for key, value in by_key.items() if key.startswith(WORKER_PREFIX)),
        key=lambda w: (w.state != "active", w.worker_id),
    )
    active = [w for w in workers if w.state == "active"]
    configs = {(w.rate.number_key, w.rate.per_second, w.rate.max_start_lag_ms) for w in active}

    webhook_at = _parse(by_key.get(LAST_WEBHOOK, {}).get("at"))

    cr = CampaignRecipient
    queued = cr.status.in_(QUEUE_STATUSES)
    sending = cr.status == RecipientStatus.SENDING
    queue = (
        await session.execute(
            select(
                func.count().filter(and_(queued, cr.next_attempt_at <= now)),
                func.count().filter(and_(queued, cr.next_attempt_at > now)),
                func.count().filter(and_(sending, cr.locked_at.is_(None))),
                func.count().filter(and_(sending, cr.locked_at.is_not(None))),
                func.count().filter(cr.status == RecipientStatus.UNKNOWN),
                func.min(cr.next_attempt_at).filter(and_(queued, cr.next_attempt_at <= now)),
            )
        )
    ).one()
    oldest_ready = queue[5]

    slots = (
        await session.scalars(
            select(SendRateSlot).where(SendRateSlot.key.like("number:%")).order_by(SendRateSlot.key)
        )
    ).all()
    hits = [
        RateLimitHitsOut(
            key=key.removeprefix(RATE_LIMIT_HITS_PREFIX),
            count=int(value.get("count") or 0),
            window_start=value.get("window_start"),
            last_at=value.get("last_at"),
            alerted=bool(value.get("alerted")),
        )
        for key, value in sorted(by_key.items())
        if key.startswith(RATE_LIMIT_HITS_PREFIX)
    ]
    template_fatal = [
        TemplateFatalOut(
            campaign_id=int(key.removeprefix(TEMPLATE_FATAL_PREFIX)),
            count=int(value.get("count") or 0),
            last_at=value.get("last_at"),
        )
        for key, value in sorted(by_key.items())
        if key.startswith(TEMPLATE_FATAL_PREFIX) and key.removeprefix(TEMPLATE_FATAL_PREFIX).isdigit()
    ]
    alerts = [AlertOut.model_validate(item) for item in reversed(by_key.get(ALERTS, {}).get("items", []))]

    rate = settings.number_rate_per_second
    lag_ms = settings.wa_rate_max_start_lag_ms
    return SystemStatusOut(
        as_of=now,
        workers=WorkersOut(
            active=len(active),
            silent_after_seconds=WORKER_SILENT_AFTER_SECONDS,
            rate_config_consistent=len(configs) <= 1,
            items=workers,
        ),
        webhook=WebhookOut(
            last_received_at=webhook_at,
            age_seconds=round((now - webhook_at).total_seconds(), 1) if webhook_at else None,
        ),
        queue=QueueOut(
            ready=queue[0],
            scheduled=queue[1],
            reserved=queue[2],
            authorized=queue[3],
            unknown=queue[4],
            oldest_ready_seconds=round((now - oldest_ready).total_seconds(), 1) if oldest_ready else None,
        ),
        events=await events_summary(session, now),
        messaging_limit=MessagingLimitOut(
            used_last_24h=await used_last_24h(session, now),
            limit=settings.messaging_limit_24h,
            last_worker_check=by_key.get(MESSAGING_LIMIT),
        ),
        rate=RateOut(
            api_config=RateApiConfig(
                number_key=settings.sender_number_key,
                per_second=rate,
                coexistence=settings.wa_coexistence,
                coexistence_max_per_second=COEXISTENCE_MAX_RATE,
                max_start_lag_ms=lag_ms,
                slot_interval_ms=round(settings.number_slot_interval * 1000, 3),
                max_effective_per_second=round(rate / (1 + lag_ms / 1000), 2),
            ),
            number_slots=[
                NumberSlotOut(
                    key=slot.key,
                    next_slot_at=slot.next_slot_at,
                    last_rate=slot.last_rate,
                    adaptive_rate=slot.adaptive_rate,
                    penalty_level=slot.penalty_level,
                    last_limited_at=slot.last_limited_at,
                    limited_since=slot.limited_since,
                )
                for slot in slots
            ],
            rate_limit_hits=hits,
        ),
        real_send=_real_send(settings, active, queue[0]),
        template_fatal=template_fatal,
        alerts=alerts,
    )
