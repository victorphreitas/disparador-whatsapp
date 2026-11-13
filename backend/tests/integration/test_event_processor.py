"""Processador de eventos (M2) no banco temporário. Envio só pelo MockProvider; nenhuma chamada externa.

Numeração dos casos obrigatórios do M2 nos comentários (#1 a #20).
"""

import asyncio
import hashlib
import json
from collections import Counter
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, WebhookAuthProfile
from app.core.db import create_sessionmaker, get_session
from app.core.errors import AppError
from app.main import create_app
from app.models import (
    AuditLog,
    Campaign,
    CampaignRecipient,
    Contact,
    Conversation,
    Message,
    Outcome,
    Suppression,
    SuppressionCandidate,
    SystemStatus,
    Template,
    User,
    WaEvent,
    WebhookEvent,
    WebhookRawBody,
)
from app.models.enums import (
    CampaignStatus,
    CandidateStatus,
    Correlation,
    MessageOrigin,
    MessageStatus,
    OptInStatus,
    OutcomeSource,
    OutcomeType,
    Provider,
    QuarantineReason,
    RecipientStatus,
    UserRole,
    WaEventResult,
)
from app.providers.mock import meta_envelope
from app.services.templates import template_fingerprint
from app.services.webhook_events_admin import requeue_event
from app.webhooks.processor import EventProcessor
from app.workers.sender import Sender
from tests.conftest import MakeUser, auth_headers
from tests.helpers import D360_DIRECT, DIRECT_PHONE_NUMBER_ID, DIRECT_WABA_ID, WEBHOOK_BASIC_PASS
from tests.integration.test_worker import (
    NOW,
    OFERTA_PARAMS,
    Clock,
    CountingProvider,
    _Source,
    drain,
    make_campaign,
    recipients_by_phone,
    unknown_result,
)

PHONE = "5521987000001"
LATER = NOW + timedelta(hours=1)


class Crash(BaseException):
    """Queda do processo: não é Exception, então nenhum except do processador a trata."""


# ---------------- fixtures ----------------


@pytest.fixture
def settings(test_settings: Settings) -> Settings:
    return test_settings.model_copy(
        update={
            "wa_provider": "mock",
            "mock_emit_webhooks": False,
            "send_rate_per_second": 10_000.0,
            "messaging_limit_24h": 10_000,
            "send_window_days": ["mon", "tue", "wed", "thu", "fri", "sat"],
            "marketing_frequency_cap_days": 0,
            "defer_131049_hours": 24,
            "event_processor_enabled": True,
            "event_max_attempts": 3,
            "event_retry_base_seconds": 15,
            "event_rematch_seconds": 60,
            "event_rematch_hours": 48,
            "attribution_window_days": 7,
        }
    )


@pytest.fixture
def sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_sessionmaker(engine)


@pytest.fixture
async def oferta(db_session: AsyncSession) -> Template:
    from app.services.templates import sync_templates

    await sync_templates(db_session, _Source())
    await db_session.commit()
    return (await db_session.scalars(select(Template).where(Template.name == "oferta_produto"))).one()


@pytest.fixture
async def owner(make_user: MakeUser) -> User:
    return await make_user(UserRole.ANALYST)


def processor(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    now: datetime = LATER,
    **kwargs: Any,
) -> EventProcessor:
    return EventProcessor(sessionmaker, settings, clock=Clock(now), **kwargs)


async def sent_campaign(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    template: Template,
    phones: list[str] | None = None,
    **kwargs: Any,
) -> tuple[Campaign, dict[str, CampaignRecipient]]:
    campaign = await make_campaign(db_session, owner, template, phones or [PHONE])
    provider = CountingProvider(settings, **kwargs)
    await drain(Sender(sessionmaker, provider, settings, clock=Clock()))
    return campaign, await loaded(db_session, campaign.id)


async def loaded(session: AsyncSession, campaign_id: int) -> dict[str, CampaignRecipient]:
    """Fotografia desanexada: o rollback de count() não expira (nem recarrega) estes objetos."""
    rows = await recipients_by_phone(session, campaign_id)
    for row in rows.values():
        session.expunge(row)
    return rows


# ---------------- envelopes sintéticos ----------------


def ts(at: datetime) -> str:
    return str(int(at.timestamp()))


def status_env(
    wamid: str | None,
    status: str,
    at: datetime,
    *,
    wa_id: str = PHONE,
    callback: str | None = None,
    code: int | None = None,
    pricing: bool = False,
) -> dict[str, Any]:
    item: dict[str, Any] = {"id": wamid, "status": status, "timestamp": ts(at), "recipient_id": wa_id}
    if callback:
        item["biz_opaque_callback_data"] = callback
    if code is not None:
        item["errors"] = [{"code": code, "title": f"erro {code}"}]
    if pricing:
        item["pricing"] = {"billable": True, "pricing_model": "PMP", "category": "marketing"}
    return meta_envelope({"statuses": [item]})


def reply_env(
    message_id: str,
    at: datetime,
    *,
    wa_id: str = PHONE,
    context: str | None = None,
    payload: str | None = None,
    button: str | None = None,
    body: str | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {"from": wa_id, "id": message_id, "timestamp": ts(at)}
    if context:
        message["context"] = {"from": "5521900000000", "id": context}
    if button is not None:
        message |= {"type": "button", "button": {"payload": payload, "text": button}}
    else:
        message |= {"type": "text", "text": {"body": body or "oi"}}
    contact = {"profile": {"name": "Contato Sintético"}, "wa_id": wa_id}
    return meta_envelope({"contacts": [contact], "messages": [message]})


def echo_env(message_id: str, at: datetime, to: str = PHONE) -> dict[str, Any]:
    envelope = meta_envelope(
        {
            "message_echoes": [
                {
                    "from": "5521900000000",
                    "to": to,
                    "id": message_id,
                    "timestamp": ts(at),
                    "type": "text",
                    "text": {"body": "Oi, separei para você."},
                }
            ]
        }
    )
    envelope["entry"][0]["changes"][0]["field"] = "smb_message_echoes"
    return envelope


def history_env(thread: str, messages: list[dict[str, Any]]) -> dict[str, Any]:
    envelope = meta_envelope({"history": [{"threads": [{"id": thread, "messages": messages}]}]})
    envelope["entry"][0]["changes"][0]["field"] = "history"
    return envelope


async def store(
    sessionmaker: async_sessionmaker[AsyncSession],
    payload: dict[str, Any],
    *,
    variant: int = 0,
    auth_profile: str | None = None,
) -> int:
    """Grava como o receptor grava (evento + bytes). `variant` muda os bytes sem mudar o JSON."""
    body = json.dumps(payload, indent=variant or None).encode()
    digest = hashlib.sha256(body).hexdigest()
    async with sessionmaker() as session, session.begin():
        event = WebhookEvent(
            body_sha256=digest, provider=Provider.MOCK, headers={}, payload=payload, auth_profile=auth_profile
        )
        session.add(event)
        await session.flush()
        session.add(
            WebhookRawBody(
                webhook_event_id=event.id, body=body, sha256=digest, expires_at=NOW + timedelta(days=30)
            )
        )
    return event.id


async def get(session: AsyncSession, model: Any, ident: Any) -> Any:
    row = await session.get(model, ident, populate_existing=True)
    assert row is not None
    return row


async def count(session: AsyncSession, model: Any, *where: Any) -> int:
    # READ COMMITTED: cada consulta vê o que os processadores commitaram (rollback expiraria objetos).
    return int(await session.scalar(select(func.count()).select_from(model).where(*where)) or 0)


async def run_all(proc: EventProcessor) -> int:
    total = 0
    while done := await proc.run_once():
        total += done
    return total


async def message_by_wamid(session: AsyncSession, wamid: str) -> Message:
    statement = select(Message).where(Message.wamid == wamid).execution_options(populate_existing=True)
    return (await session.scalars(statement)).one()


# ---------------- #1 duplicado ----------------


async def test_duplicate_webhook_has_no_duplicated_effect(  # 1
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    wamid = recipient.wamid
    assert wamid is not None
    reply = reply_env(
        "wamid.IN.1",
        NOW + timedelta(minutes=5),
        context=wamid,
        payload=f"r{recipient.id}|b0",
        button="Quero!",
    )
    delivered = status_env(wamid, "delivered", NOW + timedelta(minutes=1))
    for variant in (0, 1, 2):  # mesmo evento, bytes diferentes (reenvio do provedor)
        await store(sessionmaker, reply, variant=variant)
        await store(sessionmaker, delivered, variant=variant)
    assert await run_all(processor(sessionmaker, settings)) == 6

    assert await count(db_session, WaEvent) == 2
    assert await count(db_session, Message, Message.wamid == "wamid.IN.1") == 1
    assert await count(db_session, Outcome) == 1
    conversation = (await db_session.scalars(select(Conversation))).one()
    assert conversation.unread_count == 1
    assert await count(db_session, WebhookEvent, WebhookEvent.processed_at.is_(None)) == 0


# ---------------- #2 fora de ordem e matriz de estados ----------------


async def test_out_of_order_statuses_never_regress(  # 2
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    rid, wamid = recipients[PHONE].id, recipients[PHONE].wamid
    t0 = NOW + timedelta(minutes=1)
    for env in (
        status_env(wamid, "read", t0 + timedelta(minutes=3)),
        status_env(wamid, "delivered", t0 + timedelta(minutes=2)),
        status_env(wamid, "sent", t0, pricing=True),
        status_env(wamid, "failed", t0 + timedelta(minutes=4), code=131026),
    ):
        await store(sessionmaker, env)
    await run_all(processor(sessionmaker, settings))

    recipient = await get(db_session, CampaignRecipient, rid)
    assert recipient.status is RecipientStatus.READ
    assert recipient.delivered_at == t0 + timedelta(minutes=2)  # o horário real, mesmo chegando depois
    assert recipient.read_at == t0 + timedelta(minutes=3)
    assert recipient.failed_at is None and recipient.billable is True
    assert recipient.pricing_category == "marketing"
    assert await count(db_session, Suppression) == 0  # 131026 depois da entrega não suprime
    message = await message_by_wamid(db_session, wamid or "")
    assert message.status is MessageStatus.READ
    results = Counter((await db_session.scalars(select(WaEvent.result))).all())
    assert results == {WaEventResult.APPLIED: 1, WaEventResult.IGNORED_REGRESSION: 3}


async def test_sent_webhook_distinguishes_accepted_from_sent(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    wamid = recipients[PHONE].wamid or ""
    assert (await message_by_wamid(db_session, wamid)).status is MessageStatus.PENDING  # só aceito
    await store(sessionmaker, status_env(wamid, "sent", NOW + timedelta(seconds=5)))
    await run_all(processor(sessionmaker, settings))
    assert (await message_by_wamid(db_session, wamid)).status is MessageStatus.SENT


async def test_delivery_evidence_wins_over_failure_and_defer(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    phones = ["5521987000001", "5521987000002"]
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta, phones)
    first, second = recipients[phones[0]], recipients[phones[1]]
    await store(sessionmaker, status_env(first.wamid, "failed", NOW, wa_id=phones[0], code=131049))
    await store(sessionmaker, status_env(second.wamid, "failed", NOW, wa_id=phones[1], code=131000))
    await run_all(processor(sessionmaker, settings))
    assert (await get(db_session, CampaignRecipient, first.id)).status is RecipientStatus.DEFERRED
    assert (await get(db_session, CampaignRecipient, second.id)).status is RecipientStatus.FAILED

    later = NOW + timedelta(minutes=2)
    await store(sessionmaker, status_env(first.wamid, "delivered", later, wa_id=phones[0]))
    await store(sessionmaker, status_env(second.wamid, "read", later, wa_id=phones[1]))
    await run_all(processor(sessionmaker, settings))
    deferred = await get(db_session, CampaignRecipient, first.id)
    assert deferred.status is RecipientStatus.DELIVERED and deferred.next_attempt_at is None  # nunca reenvia
    failed = await get(db_session, CampaignRecipient, second.id)
    assert failed.status is RecipientStatus.READ and failed.delivered_at == later


async def test_131049_defers_once_and_never_reopens_terminal_campaign(  # D14
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    await db_session.execute(
        update(Campaign).where(Campaign.id == campaign.id).values(status=CampaignStatus.COMPLETED)
    )
    await db_session.commit()
    await store(sessionmaker, status_env(recipient.wamid, "failed", NOW, code=131049))
    await run_all(processor(sessionmaker, settings))

    row = await get(db_session, CampaignRecipient, recipient.id)
    assert row.status is RecipientStatus.FAILED and row.last_error_code == 131049
    assert row.deferred_count == 0  # D14: não reenfileira
    assert (await get(db_session, Campaign, campaign.id)).status is CampaignStatus.COMPLETED
    event = (await db_session.scalars(select(WaEvent))).one()
    assert event.detail == "failed_131049_campaign_terminal"


async def test_131050_failure_suppresses_the_contact(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    await store(sessionmaker, status_env(recipients[PHONE].wamid, "failed", NOW, code=131050))
    await store(sessionmaker, status_env(recipients[PHONE].wamid, "failed", NOW, code=131050), variant=1)
    await run_all(processor(sessionmaker, settings))
    suppression = (await db_session.scalars(select(Suppression))).one()
    assert suppression.phone_e164 == PHONE and suppression.reason == "marketing_opt_out"
    # Evidência: código, destinatário, wamid e evento ficam na nota da supressão.
    assert suppression.note is not None and "131050" in suppression.note
    assert f"recipient {recipients[PHONE].id}" in suppression.note
    assert (await db_session.scalars(select(WaEvent.detail))).all().count("failed_suppressed") == 1
    contact = await get(db_session, Contact, recipients[PHONE].contact_id)
    assert contact.delivery_blocked_until is None  # preferência do usuário, não bloqueio técnico


async def test_131026_failure_blocks_delivery_without_revoking_consent(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """131026 pelo webhook: sem supressão e sem mudar opt_in; bloqueio técnico auditado. Evento atrasado
    (anterior ao bloqueio) não libera; mensagem recebida depois do bloqueio libera."""
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    consent = (await get(db_session, Contact, recipient.contact_id)).opt_in_status
    await store(sessionmaker, status_env(recipient.wamid, "failed", LATER, code=131026))
    await run_all(processor(sessionmaker, settings))

    row = await get(db_session, CampaignRecipient, recipient.id)
    assert (row.status, row.last_error_code) == (RecipientStatus.FAILED, 131026)
    assert (await db_session.scalars(select(Suppression))).all() == []
    contact = await get(db_session, Contact, recipient.contact_id)
    assert contact.opt_in_status is consent
    assert contact.delivery_block_code == 131026 and contact.delivery_blocked_at == LATER
    assert contact.delivery_blocked_until == LATER + timedelta(days=settings.undeliverable_block_days)
    [event] = (await db_session.scalars(select(WaEvent))).all()
    assert event.detail == "failed_delivery_blocked"
    [audit] = (
        await db_session.scalars(select(AuditLog).where(AuditLog.action == "contact.delivery_block"))
    ).all()
    assert audit.data["consent_changed"] is False and audit.data["origin"] == "status_webhook"
    assert audit.data["wa_event_id"] == event.id

    # delivered atrasado, com horário anterior ao bloqueio: não prova que o número voltou a receber.
    await store(sessionmaker, status_env(recipient.wamid, "delivered", NOW))
    await run_all(processor(sessionmaker, settings))
    assert (await get(db_session, Contact, recipient.contact_id)).delivery_blocked_until is not None

    # O contato escreveu depois do bloqueio: o número recebe, o bloqueio cai (auditado).
    await store(sessionmaker, reply_env("wamid.IN-131026", LATER + timedelta(hours=1)))
    await run_all(processor(sessionmaker, settings))
    contact = await get(db_session, Contact, recipient.contact_id)
    assert contact.delivery_blocked_until is None and contact.opt_in_status is consent
    unblocks = (
        await db_session.scalars(select(AuditLog).where(AuditLog.action == "contact.delivery_unblock"))
    ).all()
    assert [item.data["evidence"] for item in unblocks] == ["inbound"]
    assert (await db_session.scalars(select(Suppression))).all() == []


# ---------------- #3 dois workers ----------------


async def test_two_processors_never_handle_the_same_event(  # 3
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    phones = [f"5521987{i:06d}" for i in range(1, 41)]
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta, phones)
    for phone, recipient in recipients.items():
        await store(sessionmaker, status_env(recipient.wamid, "delivered", NOW, wa_id=phone))

    in_progress: set[int] = set()
    applied: Counter[int] = Counter()
    overlaps: list[int] = []

    async def hook(stage: str, event_id: int) -> None:
        if stage == "before_apply":
            if event_id in in_progress:
                overlaps.append(event_id)
            in_progress.add(event_id)
            await asyncio.sleep(0.002)  # cede a vez: o outro processador concorre de verdade
        elif stage == "after_apply":
            applied[event_id] += 1
            in_progress.discard(event_id)

    other = create_sessionmaker(sessionmaker.kw["bind"])
    done = await asyncio.gather(
        run_all(processor(sessionmaker, settings, fault=hook)),
        run_all(processor(other, settings, fault=hook)),
    )
    assert sum(done) == 40 and all(done)
    assert overlaps == [] and set(applied.values()) == {1} and len(applied) == 40
    rows = await recipients_by_phone(db_session, (next(iter(recipients.values()))).campaign_id)
    assert {row.status for row in rows.values()} == {RecipientStatus.DELIVERED}
    assert await count(db_session, WaEvent) == 40


# ---------------- #4 a #7 falhas ----------------


async def _assert_untouched(db_session: AsyncSession, event_id: int, recipient_id: int) -> None:
    event = await get(db_session, WebhookEvent, event_id)
    assert event.processed_at is None and event.quarantined_at is None
    assert await count(db_session, WaEvent) == 0
    assert (await get(db_session, CampaignRecipient, recipient_id)).status is RecipientStatus.SENT


async def test_worker_crash_mid_processing_keeps_the_event(  # 4
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    event_id = await store(sessionmaker, status_env(recipient.wamid, "delivered", NOW))

    async def crash(stage: str, _event_id: int) -> None:
        if stage == "after_apply":
            raise Crash

    with pytest.raises(Crash):
        await processor(sessionmaker, settings, fault=crash).process_one()
    await _assert_untouched(db_session, event_id, recipient.id)
    assert (await get(db_session, WebhookEvent, event_id)).attempts == 0  # queda não gasta tentativa

    assert await run_all(processor(sessionmaker, settings)) == 1
    assert (await get(db_session, CampaignRecipient, recipient.id)).status is RecipientStatus.DELIVERED


async def test_failure_before_commit_rolls_back_everything(  # 5
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    event_id = await store(sessionmaker, status_env(recipient.wamid, "read", NOW))

    async def fail(stage: str, _event_id: int) -> None:
        if stage == "before_commit":
            raise ConnectionResetError("conexão caiu no commit")

    with pytest.raises(ConnectionResetError):
        await processor(sessionmaker, settings, fault=fail).process_one()
    await _assert_untouched(db_session, event_id, recipient.id)
    await run_all(processor(sessionmaker, settings))
    assert (await get(db_session, CampaignRecipient, recipient.id)).status is RecipientStatus.READ


async def test_reprocessing_after_effects_were_committed_is_harmless(  # 6
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    event_id = await store(
        sessionmaker,
        reply_env(
            "wamid.IN.6",
            NOW + timedelta(minutes=3),
            context=recipient.wamid,
            payload=f"r{recipient.id}|b2",
            button="Parar promoções",
        ),
    )
    await run_all(processor(sessionmaker, settings))
    before = {
        model.__name__: await count(db_session, model)
        for model in (WaEvent, Message, Outcome, Suppression, AuditLog)
    }

    # O envelope volta a ficar pendente (ex.: reenfileirado por engano) e é processado de novo.
    await db_session.execute(
        update(WebhookEvent).where(WebhookEvent.id == event_id).values(processed_at=None)
    )
    await db_session.commit()
    assert await run_all(processor(sessionmaker, settings)) == 1
    after = {
        model.__name__: await count(db_session, model)
        for model in (WaEvent, Message, Outcome, Suppression, AuditLog)
    }
    assert after == before
    conversation = (await db_session.scalars(select(Conversation))).one()
    assert conversation.unread_count == 1


async def test_retry_with_backoff_then_success_and_quarantine_after_max(  # 7
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    event_id = await store(sessionmaker, status_env(recipient.wamid, "delivered", NOW))
    failures = {"left": 1}

    async def flaky(stage: str, _event_id: int) -> None:
        if stage == "after_apply" and failures["left"]:
            failures["left"] -= 1
            raise RuntimeError("deadlock simulado")

    assert await processor(sessionmaker, settings, fault=flaky).process_one()
    event = await get(db_session, WebhookEvent, event_id)
    assert (event.attempts, event.error) == (1, "RuntimeError")
    assert event.next_attempt_at == LATER + timedelta(seconds=15)
    await _assert_untouched(db_session, event_id, recipient.id)  # SAVEPOINT desfeito: nada parcial
    assert not await processor(sessionmaker, settings, fault=flaky).process_one()  # ainda no backoff

    assert await processor(sessionmaker, settings, LATER + timedelta(seconds=16), fault=flaky).process_one()
    event = await get(db_session, WebhookEvent, event_id)
    assert event.processed_at is not None and event.error is None
    assert (await get(db_session, CampaignRecipient, recipient.id)).status is RecipientStatus.DELIVERED

    # Falha permanente: depois de EVENT_MAX_ATTEMPTS vai para quarentena processing_failed.
    broken = await store(sessionmaker, status_env(recipient.wamid, "read", NOW))

    async def always(stage: str, _event_id: int) -> None:
        if stage == "after_apply":
            raise RuntimeError("bug")

    now = LATER
    for _ in range(3):
        now += timedelta(hours=2)
        assert await processor(sessionmaker, settings, now, fault=always).process_one()
    event = await get(db_session, WebhookEvent, broken)
    assert event.quarantine_reason is QuarantineReason.PROCESSING_FAILED and event.attempts == 3
    assert event.processed_at is None
    assert not await processor(sessionmaker, settings, now + timedelta(days=1)).process_one()


# ---------------- #8 e #9 canal e formato ----------------


def direct(settings: Settings) -> Settings:
    values = {
        **D360_DIRECT,
        "webhook_basic_pass": SecretStr(WEBHOOK_BASIC_PASS),
        "d360_api_key": SecretStr("K"),
    }
    configured = settings.model_copy(update=values)
    assert configured.webhook_auth_profile is WebhookAuthProfile.D360_PRODUCTION_DIRECT
    return configured


def channel(
    envelope: dict[str, Any], phone: str = DIRECT_PHONE_NUMBER_ID, waba: str = DIRECT_WABA_ID
) -> dict[str, Any]:
    envelope["entry"][0]["id"] = waba
    envelope["entry"][0]["changes"][0]["value"]["metadata"]["phone_number_id"] = phone
    return envelope


async def test_wrong_channel_event_is_quarantined_without_effect(  # 8
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    good = await store(sessionmaker, channel(status_env(recipient.wamid, "delivered", NOW)))
    bad = await store(
        sessionmaker, channel(status_env(recipient.wamid, "read", NOW), phone="100000000000009")
    )
    await run_all(processor(sessionmaker, direct(settings)))

    event = await get(db_session, WebhookEvent, bad)
    assert event.quarantine_reason is QuarantineReason.CHANNEL_MISMATCH
    assert event.quarantine_detail == "phone_number_mismatch"
    assert (await get(db_session, WebhookEvent, good)).processed_at is not None
    assert (await get(db_session, CampaignRecipient, recipient.id)).status is RecipientStatus.DELIVERED


async def test_malformed_envelope_and_items(  # 9
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    garbage = await store(sessionmaker, {"x": 1})
    mixed = meta_envelope(
        {
            "statuses": [
                {"id": recipients[PHONE].wamid, "status": "lido", "timestamp": ts(NOW)},
                {
                    "id": recipients[PHONE].wamid,
                    "status": "delivered",
                    "timestamp": ts(NOW),
                    "recipient_id": PHONE,
                },
            ]
        }
    )
    partial = await store(sessionmaker, mixed)
    await run_all(processor(sessionmaker, settings))

    event = await get(db_session, WebhookEvent, garbage)
    assert (event.quarantine_reason, event.quarantine_detail) == (
        QuarantineReason.INVALID_FORMAT,
        "unexpected_object",
    )
    assert (await get(db_session, WebhookEvent, partial)).processed_at is not None
    results = sorted((await db_session.scalars(select(WaEvent.result))).all())
    assert results == [WaEventResult.APPLIED, WaEventResult.INVALID]
    assert (
        await get(db_session, CampaignRecipient, recipients[PHONE].id)
    ).status is RecipientStatus.DELIVERED


# ---------------- #9b formato inválido x canal divergente (perfil direct) ----------------

DIRECT_PROFILE = WebhookAuthProfile.D360_PRODUCTION_DIRECT.value


def without_metadata(envelope: dict[str, Any]) -> dict[str, Any]:
    del envelope["entry"][0]["changes"][0]["value"]["metadata"]
    return envelope


async def test_direct_malformed_envelope_is_invalid_format_and_never_skips_the_channel(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    """Formato que impede verificar o canal é invalid_format (reenfileirável), não channel_mismatch; e
    reenfileirar não pula a checagem: sem canal verificável, volta à quarentena sem efeito."""
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    configured = direct(settings)
    malformed = await store(
        sessionmaker,
        without_metadata(channel(status_env(recipient.wamid, "delivered", NOW))),
        auth_profile=DIRECT_PROFILE,
    )
    await run_all(processor(sessionmaker, configured))
    event = await get(db_session, WebhookEvent, malformed)
    assert (event.quarantine_reason, event.quarantine_detail) == (
        QuarantineReason.INVALID_FORMAT,
        "metadata_missing",
    )

    admin = await make_user(UserRole.ADMIN)
    async with sessionmaker() as session, session.begin():
        _, changed = await requeue_event(session, configured, malformed, admin, "Teste de reprocessamento")
    assert changed  # invalid_format nunca fica preso: sempre pode voltar à fila
    await run_all(processor(sessionmaker, configured))
    event = await get(db_session, WebhookEvent, malformed)
    assert event.quarantine_reason is QuarantineReason.INVALID_FORMAT and event.processed_at is None
    assert (await get(db_session, CampaignRecipient, recipient.id)).status is RecipientStatus.SENT
    assert await db_session.scalar(select(func.count()).select_from(WaEvent)) == 0


async def test_direct_row_is_never_processed_under_a_profile_that_cannot_verify_the_channel(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    """Linha aceita pelo direct, processada depois de o perfil mudar: channel_unverifiable, sem efeito; ao
    voltar ao direct com o canal coerente, o admin reenfileira e ela é aplicada (não fica presa)."""
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    accepted = await store(
        sessionmaker, channel(status_env(recipient.wamid, "delivered", NOW)), auth_profile=DIRECT_PROFILE
    )
    assert settings.webhook_auth_profile is not WebhookAuthProfile.D360_PRODUCTION_DIRECT
    await run_all(processor(sessionmaker, settings))
    event = await get(db_session, WebhookEvent, accepted)
    assert (event.quarantine_reason, event.quarantine_detail) == (
        QuarantineReason.CHANNEL_MISMATCH,
        "channel_unverifiable",
    )
    assert (await get(db_session, CampaignRecipient, recipient.id)).status is RecipientStatus.SENT

    admin = await make_user(UserRole.ADMIN)
    with pytest.raises(AppError) as refused:
        async with sessionmaker() as session, session.begin():
            await requeue_event(session, settings, accepted, admin, "Sem o canal configurado")
    assert refused.value.code == "channel_still_mismatched"
    async with sessionmaker() as session, session.begin():
        await requeue_event(session, direct(settings), accepted, admin, "Canal direct reconfigurado")
    await run_all(processor(sessionmaker, direct(settings)))
    assert (await get(db_session, WebhookEvent, accepted)).processed_at is not None
    assert (await get(db_session, CampaignRecipient, recipient.id)).status is RecipientStatus.DELIVERED


async def test_proven_mismatch_is_not_requeued_even_with_the_direct_profile(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    other = channel(status_env(recipient.wamid, "read", NOW), phone="100000000000009")
    other["entry"][0]["changes"].insert(0, {"field": "messages"})  # formato ruim não esconde a divergência
    wrong = await store(sessionmaker, other, auth_profile=DIRECT_PROFILE)
    await run_all(processor(sessionmaker, direct(settings)))
    event = await get(db_session, WebhookEvent, wrong)
    assert (event.quarantine_reason, event.quarantine_detail) == (
        QuarantineReason.CHANNEL_MISMATCH,
        "phone_number_mismatch",
    )
    admin = await make_user(UserRole.ADMIN)
    with pytest.raises(AppError):
        async with sessionmaker() as session, session.begin():
            await requeue_event(session, direct(settings), wrong, admin, "Tentativa indevida")
    assert (await get(db_session, CampaignRecipient, recipient.id)).status is RecipientStatus.SENT


# ---------------- #10 status sem mensagem conhecida ----------------


async def test_status_without_known_message_is_rematched_then_orphaned(  # 10
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, [PHONE])
    recipient = (await loaded(db_session, campaign.id))[PHONE]
    # POST em curso: o webhook chegou antes de o sender gravar o wamid.
    await db_session.execute(
        update(CampaignRecipient)
        .where(CampaignRecipient.id == recipient.id)
        .values(status=RecipientStatus.SENDING, locked_at=NOW)
    )
    await db_session.commit()
    await store(sessionmaker, status_env("wamid.LATE", "delivered", NOW, callback=f"r:{recipient.id}"))
    await store(sessionmaker, status_env("wamid.NOBODY", "delivered", NOW))
    await run_all(processor(sessionmaker, settings))
    details = {w: d for w, d in (await db_session.execute(select(WaEvent.wamid, WaEvent.detail))).all()}
    assert details == {"wamid.LATE": "callback_in_flight", "wamid.NOBODY": "wamid_unknown"}
    assert await count(db_session, WaEvent, WaEvent.result == WaEventResult.UNMATCHED) == 2

    await db_session.execute(
        update(CampaignRecipient)
        .where(CampaignRecipient.id == recipient.id)
        .values(status=RecipientStatus.SENT, wamid="wamid.LATE", locked_at=None, sent_at=NOW)
    )
    await db_session.commit()
    assert await processor(sessionmaker, settings, LATER + timedelta(minutes=2)).rematch_once() == 2
    assert (await get(db_session, CampaignRecipient, recipient.id)).status is RecipientStatus.DELIVERED
    late = (await db_session.scalars(select(WaEvent).where(WaEvent.wamid == "wamid.LATE"))).one()
    assert late.result is WaEventResult.APPLIED and late.rematch_attempts == 1

    far = datetime.now(UTC) + timedelta(hours=49)
    assert await processor(sessionmaker, settings, far).rematch_once() == 1
    nobody = (await db_session.scalars(select(WaEvent).where(WaEvent.wamid == "wamid.NOBODY"))).one()
    assert nobody.result is WaEventResult.ORPHAN and nobody.next_rematch_at is None


async def test_unknown_send_is_reconciled_by_the_callback(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(
        db_session, sessionmaker, settings, owner, oferta, respond=lambda _req: unknown_result()
    )
    recipient = recipients[PHONE]
    assert recipient.status is RecipientStatus.UNKNOWN and recipient.wamid is None
    snapshot = recipient.send_snapshot
    assert snapshot is not None
    other = await store(
        sessionmaker, status_env("wamid.X", "sent", NOW, wa_id="5521987999999", callback=f"r:{recipient.id}")
    )
    await store(sessionmaker, status_env("wamid.REC", "delivered", NOW, callback=f"r:{recipient.id}"))
    await run_all(processor(sessionmaker, settings))

    row = await get(db_session, CampaignRecipient, recipient.id)
    assert row.status is RecipientStatus.DELIVERED and row.wamid == "wamid.REC"
    message = await message_by_wamid(db_session, "wamid.REC")
    assert message.campaign_recipient_id == recipient.id and message.send_snapshot == snapshot
    conflict = (await db_session.scalars(select(WaEvent).where(WaEvent.webhook_event_id == other))).one()
    assert (conflict.result, conflict.detail) == (WaEventResult.CONFLICT, "callback_recipient_mismatch")


# ---------------- #11 a #13 correlação ----------------


async def test_reply_with_valid_context_is_strong(  # 11
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    at = NOW + timedelta(minutes=10)
    await store(
        sessionmaker,
        reply_env("wamid.IN.11", at, context=recipient.wamid, payload=f"r{recipient.id}|b0", button="Quero!"),
    )
    await run_all(processor(sessionmaker, settings))

    message = await message_by_wamid(db_session, "wamid.IN.11")
    assert message.correlation is Correlation.STRONG and message.campaign_recipient_id == recipient.id
    assert message.context_wamid == recipient.wamid and not message.needs_review
    row = await get(db_session, CampaignRecipient, recipient.id)
    assert row.replied_at == at and row.outcome is OutcomeType.INTEREST and row.outcome_at == at
    # Entrega inferida pela resposta: nunca vira entrega confirmada.
    assert row.delivery_inferred and row.delivery_inferred_at == at
    assert row.status is RecipientStatus.SENT and row.delivered_at is None
    outcome = (await db_session.scalars(select(Outcome))).one()
    assert (outcome.type, outcome.source, outcome.occurred_at) == (
        OutcomeType.INTEREST,
        OutcomeSource.BUTTON,
        at,
    )
    conversation = (await db_session.scalars(select(Conversation))).one()
    assert conversation.window_expires_at == at + timedelta(hours=24) and conversation.unread_count == 1


async def test_text_reply_quoting_the_campaign_is_strong_without_outcome(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    await store(sessionmaker, reply_env("wamid.IN.T", LATER, context=recipient.wamid, body="tem azul?"))
    await run_all(processor(sessionmaker, settings))
    row = await get(db_session, CampaignRecipient, recipient.id)
    assert row.replied_at == LATER and row.outcome is None
    assert await count(db_session, Outcome) == 0


async def test_reply_without_reliable_context(  # 12
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    await store(sessionmaker, reply_env("wamid.IN.I", LATER, body="Oi, ainda tem?"))
    await store(sessionmaker, reply_env("wamid.IN.W", NOW + timedelta(days=2), body="e agora?"))
    await store(sessionmaker, reply_env("wamid.IN.B", LATER, payload=f"r{recipient.id}|b0", button="Quero!"))
    await store(sessionmaker, reply_env("wamid.IN.FAR", NOW + timedelta(days=8), body="oi de novo"))
    await run_all(processor(sessionmaker, settings, now=NOW + timedelta(days=8)))

    # Sem citação, na janela curta (24 h) e única candidata: INFERIDA, nunca confirmada.
    inferred = await message_by_wamid(db_session, "wamid.IN.I")
    assert inferred.correlation is Correlation.INFERRED and inferred.candidate_recipient_id == recipient.id
    assert inferred.campaign_recipient_id is None and not inferred.needs_review
    # Fora da janela curta e dentro de ATTRIBUTION_WINDOW_DAYS: fraca ("possivelmente relacionada").
    weak = await message_by_wamid(db_session, "wamid.IN.W")
    assert weak.correlation is Correlation.WEAK and weak.candidate_recipient_id == recipient.id
    assert weak.campaign_recipient_id is None
    button = await message_by_wamid(db_session, "wamid.IN.B")
    assert button.correlation is Correlation.CONFLICT and button.needs_review
    assert button.review_reason == "button_without_context"
    far = await message_by_wamid(db_session, "wamid.IN.FAR")
    assert far.correlation is Correlation.NONE and far.candidate_recipient_id is None
    row = await get(db_session, CampaignRecipient, recipient.id)
    assert row.replied_at is None and row.outcome is None and not row.delivery_inferred
    assert await count(db_session, Outcome) == 0


@pytest.mark.parametrize(
    ("payload", "text_", "reason"),
    [
        ("r999999|b0", "Quero!", "payload_context_mismatch"),
        ("{rid}|b0", "Não, obrigado", "button_text_mismatch"),
        ("{rid}|b7", "Quero!", "payload_unknown_button"),
        ("outro-payload", "Quero!", "payload_not_in_snapshot"),
    ],
)
async def test_button_with_divergent_evidence_goes_to_review(  # 13
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    payload: str,
    text_: str,
    reason: str,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    await store(
        sessionmaker,
        reply_env(
            "wamid.IN.13",
            LATER,
            context=recipient.wamid,
            payload=payload.format(rid=f"r{recipient.id}"),
            button=text_,
        ),
    )
    await run_all(processor(sessionmaker, settings))
    message = await message_by_wamid(db_session, "wamid.IN.13")
    assert message.correlation is Correlation.CONFLICT and message.needs_review
    assert message.review_reason == reason and message.campaign_recipient_id is None
    event = (await db_session.scalars(select(WaEvent))).one()
    assert (event.result, event.detail) == (WaEventResult.NEEDS_REVIEW, reason)
    row = await get(db_session, CampaignRecipient, recipient.id)
    assert row.outcome is None and row.replied_at is None
    assert await count(db_session, Outcome) == 0


# ---------------- desfechos ----------------


async def test_last_click_by_event_time_wins_and_opt_out_is_absolute(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    phones = ["5521987000001", "5521987000002"]
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta, phones)
    first, second = recipients[phones[0]], recipients[phones[1]]

    def click(
        n: int, recipient: CampaignRecipient, phone: str, index: int, label: str, minutes: int
    ) -> dict[str, Any]:
        return reply_env(
            f"wamid.IN.C{n}",
            NOW + timedelta(minutes=minutes),
            wa_id=phone,
            context=recipient.wamid,
            payload=f"r{recipient.id}|b{index}",
            button=label,
        )

    # Chegam fora de ordem: o clique mais recente pelo horário do evento é "Não, obrigado".
    await store(sessionmaker, click(1, first, phones[0], 1, "Não, obrigado", 30))
    await store(sessionmaker, click(2, first, phones[0], 0, "Quero!", 10))
    # Opt-out antes de um "Quero!" posterior: o opt-out prevalece.
    await store(sessionmaker, click(3, second, phones[1], 2, "Parar promoções", 10))
    await store(sessionmaker, click(4, second, phones[1], 0, "Quero!", 40))
    await run_all(processor(sessionmaker, settings))

    a = await get(db_session, CampaignRecipient, first.id)
    assert (a.outcome, a.outcome_at) == (OutcomeType.REJECTION, NOW + timedelta(minutes=30))
    b = await get(db_session, CampaignRecipient, second.id)
    assert b.outcome is OutcomeType.OPT_OUT
    contact = (await db_session.scalars(select(Contact).where(Contact.phone_e164 == phones[1]))).one()
    assert contact.opt_in_status is OptInStatus.OPTED_OUT  # "Quero!" depois não reativa
    assert await count(db_session, Outcome) == 4


async def test_manual_outcome_is_never_overwritten(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    conversation = (
        await db_session.scalars(select(Conversation).where(Conversation.contact_id == recipient.contact_id))
    ).one()  # criada pelo envio
    db_session.add(
        Outcome(
            campaign_recipient_id=recipient.id,
            conversation_id=conversation.id,
            contact_id=recipient.contact_id,
            type=OutcomeType.SALE,
            source=OutcomeSource.MANUAL,
            created_by=owner.id,
        )
    )
    await db_session.execute(
        update(CampaignRecipient).where(CampaignRecipient.id == recipient.id).values(outcome=OutcomeType.SALE)
    )
    await db_session.commit()
    await store(
        sessionmaker,
        reply_env(
            "wamid.IN.M",
            LATER,
            context=recipient.wamid,
            payload=f"r{recipient.id}|b1",
            button="Não, obrigado",
        ),
    )
    await run_all(processor(sessionmaker, settings))
    assert (await get(db_session, CampaignRecipient, recipient.id)).outcome is OutcomeType.SALE
    assert await count(db_session, Outcome, Outcome.source == OutcomeSource.BUTTON) == 1


# ---------------- #14 e #15 opt-out ----------------


async def test_duplicate_opt_out_is_one_suppression(  # 14
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    await store(sessionmaker, reply_env("wamid.IN.S1", LATER, body="SAIR"))
    await store(sessionmaker, reply_env("wamid.IN.S2", LATER + timedelta(minutes=1), body="sair!"))
    await store(
        sessionmaker,
        reply_env(
            "wamid.IN.S3",
            LATER + timedelta(minutes=2),
            context=recipient.wamid,
            payload=f"r{recipient.id}|b2",
            button="Parar promoções",
        ),
    )
    await store(
        sessionmaker, reply_env("wamid.IN.S4", LATER + timedelta(minutes=3), body="Quero sair da lista")
    )
    await run_all(processor(sessionmaker, settings))

    assert await count(db_session, Suppression) == 1
    assert await count(db_session, AuditLog, AuditLog.action == "contact.opt_out") == 1
    contact = await get(db_session, Contact, recipient.contact_id)
    assert contact.opt_in_status is OptInStatus.OPTED_OUT
    assert (await get(db_session, CampaignRecipient, recipient.id)).outcome is OutcomeType.OPT_OUT
    # Nenhuma confirmação enviada: o único envio foi o da campanha.
    assert await count(db_session, Message, Message.direction == "out") == 1


async def test_button_mapped_as_interest_still_suppresses(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, [PHONE])
    await db_session.execute(
        update(Campaign).where(Campaign.id == campaign.id).values(button_outcomes={"2": "interest"})
    )
    await db_session.commit()
    await drain(Sender(sessionmaker, CountingProvider(settings), settings, clock=Clock()))
    recipient = (await loaded(db_session, campaign.id))[PHONE]
    await store(
        sessionmaker,
        reply_env(
            "wamid.IN.P",
            LATER,
            context=recipient.wamid,
            payload=f"r{recipient.id}|b2",
            button="Parar promoções",
        ),
    )
    await run_all(processor(sessionmaker, settings))
    assert await count(db_session, Suppression) == 1
    assert (await get(db_session, CampaignRecipient, recipient.id)).outcome is OutcomeType.OPT_OUT


async def queue_another(db_session: AsyncSession, owner: User, template: Template, contact_id: int) -> int:
    campaign = Campaign(
        name="Segunda",
        wa_provider=Provider.MOCK,
        created_by=owner.id,
        status=CampaignStatus.RUNNING,
        template_fingerprints={str(template.id): template_fingerprint(template)},
    )
    db_session.add(campaign)
    await db_session.flush()
    recipient = CampaignRecipient(
        campaign_id=campaign.id,
        contact_id=contact_id,
        template_id=template.id,
        params=OFERTA_PARAMS,
        status=RecipientStatus.QUEUED,
        next_attempt_at=NOW - timedelta(minutes=1),
    )
    db_session.add(recipient)
    await db_session.commit()
    return recipient.id


async def test_suppression_applies_before_the_next_send(  # 15
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    contact_id = recipients[PHONE].contact_id
    assert contact_id is not None
    await store(sessionmaker, reply_env("wamid.IN.15", LATER, body="PARAR"))
    await run_all(processor(sessionmaker, settings))
    queued = await queue_another(db_session, owner, oferta, contact_id)

    provider = CountingProvider(settings)
    await drain(Sender(sessionmaker, provider, settings, clock=Clock(LATER)))
    assert provider.calls == Counter()
    assert (await get(db_session, CampaignRecipient, queued)).status is RecipientStatus.SUPPRESSED


# ---------------- #16 histórico (D17) ----------------


def history_message(message_id: str, at: datetime, sender: str, body: str) -> dict[str, Any]:
    return {"from": sender, "id": message_id, "timestamp": ts(at), "type": "text", "text": {"body": body}}


async def test_history_never_changes_the_funnel(  # 16
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    await store(
        sessionmaker,
        history_env(
            PHONE,
            [
                history_message("wamid.H.1", LATER, PHONE, "Quero!"),
                history_message("wamid.H.2", LATER, "5521900000000", "Oba, separado"),
                history_message(
                    recipient.wamid or "", NOW, "5521900000000", "cópia do envio"
                ),  # já conhecida
            ],
        ),
    )
    await run_all(processor(sessionmaker, settings))

    row = await get(db_session, CampaignRecipient, recipient.id)
    assert row.replied_at is None and row.outcome is None and not row.delivery_inferred
    assert await count(db_session, Outcome) == 0
    assert await count(db_session, Message, Message.origin == MessageOrigin.HISTORY) == 2
    sent = await message_by_wamid(db_session, recipient.wamid or "")
    assert sent.origin is not MessageOrigin.HISTORY  # o envio da API não é sobrescrito
    conversation = (await db_session.scalars(select(Conversation))).one()
    assert conversation.window_expires_at is None and conversation.unread_count == 0
    assert (await get(db_session, Contact, recipient.contact_id)).last_inbound_at is None


async def test_history_opt_out_blocks_marketing_until_reconciled(  # 16 / D17
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    client: AsyncClient,
    test_settings: Settings,
    make_user: MakeUser,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    contact_id = recipients[PHONE].contact_id
    assert contact_id is not None
    said_at = NOW - timedelta(days=30)
    for variant in (0, 1):
        await store(
            sessionmaker,
            history_env(PHONE, [history_message("wamid.H.OUT", said_at, PHONE, "SAIR")]),
            variant=variant,
        )
    await run_all(processor(sessionmaker, settings))

    candidate = (await db_session.scalars(select(SuppressionCandidate))).one()
    assert candidate.status is CandidateStatus.PENDING and candidate.occurred_at == said_at
    contact = await get(db_session, Contact, contact_id)
    assert contact.opt_in_status is OptInStatus.OPTED_IN  # provisório: ainda não é opt-out
    assert await count(db_session, Suppression) == 0

    queued = await queue_another(db_session, owner, oferta, contact_id)
    provider = CountingProvider(settings)
    await drain(Sender(sessionmaker, provider, settings, clock=Clock(LATER)))
    assert provider.calls == Counter()
    blocked = await get(db_session, CampaignRecipient, queued)
    assert blocked.status is RecipientStatus.SUPPRESSED
    assert blocked.last_error_title == "Opt-out do histórico aguardando conciliação"

    analyst = await make_user(UserRole.ANALYST)
    operator = await make_user(UserRole.OPERATOR)
    url = f"/suppression-candidates/{candidate.id}"
    reason = {"reason": "Pedido de saída confirmado no histórico"}
    assert (
        await client.post(f"{url}/confirm", json=reason, headers=auth_headers(operator, test_settings))
    ).status_code == 403
    listed = await client.get("/suppression-candidates", headers=auth_headers(analyst, test_settings))
    assert [item["id"] for item in listed.json()] == [candidate.id]
    # Descartar exige consentimento posterior ao pedido de saída: o opt-in atual é de antes.
    await db_session.execute(
        update(Contact).where(Contact.id == contact_id).values(opt_in_at=said_at - timedelta(days=1))
    )
    await db_session.commit()
    refused = await client.post(f"{url}/dismiss", json=reason, headers=auth_headers(analyst, test_settings))
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "no_later_consent"

    confirmed = await client.post(f"{url}/confirm", json=reason, headers=auth_headers(analyst, test_settings))
    assert confirmed.status_code == 200 and confirmed.json()["status"] == "confirmed"
    again = await client.post(f"{url}/confirm", json=reason, headers=auth_headers(analyst, test_settings))
    assert again.status_code == 200
    assert await count(db_session, Suppression) == 1
    assert (await get(db_session, Contact, contact_id)).opt_in_status is OptInStatus.OPTED_OUT
    actions = (await db_session.scalars(select(AuditLog.action).order_by(AuditLog.id))).all()
    assert actions.count("suppression_candidate.confirm") == 1
    assert "suppression_candidate.create" in actions


async def test_history_candidate_dismissed_only_with_later_consent(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    client: AsyncClient,
    test_settings: Settings,
    make_user: MakeUser,
) -> None:
    said_at = NOW - timedelta(days=30)
    await store(sessionmaker, history_env(PHONE, [history_message("wamid.H.D", said_at, PHONE, "stop")]))
    await run_all(processor(sessionmaker, settings))
    candidate = (await db_session.scalars(select(SuppressionCandidate))).one()
    contact = await get(db_session, Contact, candidate.contact_id)
    assert contact.opt_in_status is OptInStatus.UNKNOWN  # criado pelo histórico, sem consentimento
    await db_session.execute(
        update(Contact)
        .where(Contact.id == contact.id)
        .values(opt_in_status=OptInStatus.OPTED_IN, opt_in_at=said_at + timedelta(days=5))
    )
    await db_session.commit()
    analyst = await make_user(UserRole.ANALYST)
    short = await client.post(
        f"/suppression-candidates/{candidate.id}/dismiss",
        json={"reason": "ok"},
        headers=auth_headers(analyst, test_settings),
    )
    assert short.status_code == 422
    dismissed = await client.post(
        f"/suppression-candidates/{candidate.id}/dismiss",
        json={"reason": "Novo opt-in registrado na loja depois do pedido"},
        headers=auth_headers(analyst, test_settings),
    )
    assert dismissed.status_code == 200 and dismissed.json()["status"] == "dismissed"
    assert await count(db_session, Suppression) == 0


# ---------------- #17 echo ----------------


async def test_app_echo_is_not_a_campaign_send(  # 17
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    before = await get(db_session, CampaignRecipient, recipients[PHONE].id)
    snapshot = (before.status, before.sent_at, before.wamid, before.replied_at)
    await store(sessionmaker, echo_env("wamid.ECHO.1", LATER))
    await store(sessionmaker, echo_env("wamid.ECHO.2", LATER, to="5521987000077"))  # contato novo
    await run_all(processor(sessionmaker, settings))

    echo = await message_by_wamid(db_session, "wamid.ECHO.1")
    assert echo.origin is MessageOrigin.APP_ECHO and echo.campaign_recipient_id is None
    after = await get(db_session, CampaignRecipient, recipients[PHONE].id)
    assert (after.status, after.sent_at, after.wamid, after.replied_at) == snapshot
    assert await count(db_session, CampaignRecipient, CampaignRecipient.campaign_id == campaign.id) == 1
    conversations = (await db_session.scalars(select(Conversation))).all()
    assert all(c.window_expires_at is None and c.unread_count == 0 for c in conversations)
    new = (await db_session.scalars(select(Contact).where(Contact.phone_e164 == "5521987000077"))).one()
    assert new.opt_in_status is OptInStatus.UNKNOWN and new.last_marketing_sent_at is None


# ---------------- #18 quarentena ----------------


async def test_quarantine_investigation_and_recovery(  # 18
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    client: AsyncClient,
    test_settings: Settings,
    make_user: MakeUser,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    failing = await store(sessionmaker, status_env(recipient.wamid, "delivered", NOW))
    garbage = await store(sessionmaker, {"object": "outra_coisa"})

    async def bug(stage: str, event_id: int) -> None:
        if stage == "after_apply" and event_id == failing:
            raise RuntimeError("bug")

    now = LATER
    for _ in range(3):
        now += timedelta(hours=2)
        await run_all(processor(sessionmaker, settings, now, fault=bug))
    # Gravado depois, sob o perfil direto: só ele passa pelo processador com o canal configurado.
    wrong = await store(
        sessionmaker, channel(status_env(recipient.wamid, "read", NOW), phone="100000000000009")
    )
    await run_all(processor(sessionmaker, direct(settings), now))

    admin = await make_user(UserRole.ADMIN)
    analyst = await make_user(UserRole.ANALYST)
    headers = auth_headers(admin, test_settings)
    assert (
        await client.get("/admin/webhook-events", headers=auth_headers(analyst, test_settings))
    ).status_code == 403
    listed = (await client.get("/admin/webhook-events?state=quarantined", headers=headers)).json()
    assert {(item["id"], item["quarantine_reason"]) for item in listed} == {
        (failing, "processing_failed"),
        (garbage, "invalid_format"),
        (wrong, "channel_mismatch"),
    }
    detail = (await client.get(f"/admin/webhook-events/{failing}", headers=headers)).json()
    assert detail["raw_present"] and detail["raw_sha256_ok"] is True
    assert "payload" not in detail and "body" not in detail and detail["error"] == "RuntimeError"

    reason = {"reason": "Bug corrigido na versão nova do processador"}
    requeued = await client.post(f"/admin/webhook-events/{failing}/requeue", json=reason, headers=headers)
    assert requeued.status_code == 200 and requeued.json()["attempts"] == 0
    # Canal divergente nunca é reprocessado fora do canal certo.
    mixed = await client.post(f"/admin/webhook-events/{wrong}/requeue", json=reason, headers=headers)
    assert mixed.status_code == 409 and mixed.json()["error"]["code"] == "channel_still_mismatched"
    dismissed = await client.post(f"/admin/webhook-events/{garbage}/dismiss", json=reason, headers=headers)
    assert dismissed.status_code == 200 and dismissed.json()["dismissed_at"] is not None
    assert (
        await client.post(f"/admin/webhook-events/{garbage}/requeue", json=reason, headers=headers)
    ).status_code == 409

    await run_all(processor(sessionmaker, settings, now))
    assert (await get(db_session, WebhookEvent, failing)).processed_at is not None
    assert (await get(db_session, CampaignRecipient, recipient.id)).status is RecipientStatus.DELIVERED
    actions = Counter((await db_session.scalars(select(AuditLog.action))).all())
    assert actions["webhook_event.requeue"] == 1 and actions["webhook_event.dismiss"] == 1
    assert actions["webhook_event.view"] == 1

    summary = await processor(sessionmaker, settings, now).publish_summary()
    assert summary["quarantined"] == 1 and summary["pending"] == 0
    stored = await get(db_session, SystemStatus, "events")
    assert stored.value["quarantined"] == 1


async def test_raw_bodies_are_purged_only_when_expired_and_closed(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    done = await store(sessionmaker, status_env("wamid.Z", "sent", NOW))
    open_ = await store(sessionmaker, {"object": "outra_coisa"})
    await run_all(processor(sessionmaker, settings))
    assert await processor(sessionmaker, settings, NOW + timedelta(days=29)).purge_raw_bodies() == 0
    assert await processor(sessionmaker, settings, NOW + timedelta(days=31)).purge_raw_bodies() == 1
    remaining = (await db_session.scalars(select(WebhookRawBody.webhook_event_id))).all()
    assert remaining == [open_]  # quarentena guarda os bytes para a investigação
    assert (await get(db_session, WebhookEvent, done)).processed_at is not None


async def test_raw_body_integrity_is_enforced_by_the_database(db_session: AsyncSession) -> None:
    event = WebhookEvent(body_sha256="0" * 64, provider=Provider.MOCK, headers={}, payload={})
    db_session.add(event)
    await db_session.flush()
    db_session.add(WebhookRawBody(webhook_event_id=event.id, body=b"x", sha256="0" * 64, expires_at=NOW))
    with pytest.raises(DBAPIError):
        await db_session.flush()


# ---------------- #20 muitos eventos simultâneos ----------------


async def test_many_simultaneous_webhooks_are_all_processed(  # 20
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    engine: AsyncEngine,
) -> None:
    phones = [f"5521987{i:06d}" for i in range(1, 61)]
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta, phones)
    application = create_app(settings.model_copy(update={"webhook_basic_pass": SecretStr("token-do-mock")}))
    sessions = create_sessionmaker(engine)

    async def independent() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            yield session

    application.dependency_overrides[get_session] = independent
    bodies = []
    for phone, recipient in recipients.items():
        for status in ("sent", "delivered", "read"):
            bodies.append(json.dumps(status_env(recipient.wamid, status, NOW, wa_id=phone)).encode())
    async with AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as http:
        responses = await asyncio.gather(
            *(
                http.post("/webhooks/whatsapp", content=body, headers={"X-Mock-Token": "token-do-mock"})
                for body in bodies
            )
        )
    assert {r.status_code for r in responses} == {200}
    assert await count(db_session, WebhookEvent) == 180

    makers = [create_sessionmaker(engine) for _ in range(3)]
    done = await asyncio.gather(*(run_all(processor(maker, settings)) for maker in makers))
    assert sum(done) == 180
    rows = await recipients_by_phone(db_session, next(iter(recipients.values())).campaign_id)
    assert {row.status for row in rows.values()} == {RecipientStatus.READ}
    assert await count(db_session, WaEvent) == 180


# ---------------- snapshot imutável por tentativa (D13) ----------------


async def test_retry_never_rewrites_the_meaning_of_an_old_message(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    old_wamid = recipient.wamid or ""
    await store(sessionmaker, status_env(old_wamid, "failed", NOW, code=131049))
    await run_all(processor(sessionmaker, settings))
    assert (await get(db_session, CampaignRecipient, recipient.id)).status is RecipientStatus.DEFERRED

    # Entre as tentativas, o mapeamento da campanha muda: "Quero!" passa a valer rejeição.
    await db_session.execute(
        update(Campaign).where(Campaign.id == campaign.id).values(button_outcomes={"0": "rejection"})
    )
    await db_session.commit()
    resend_at = NOW + timedelta(hours=25)
    await drain(Sender(sessionmaker, CountingProvider(settings), settings, clock=Clock(resend_at)))
    row = await get(db_session, CampaignRecipient, recipient.id)
    assert row.status is RecipientStatus.SENT and row.wamid != old_wamid
    old_message = await message_by_wamid(db_session, old_wamid)
    new_message = await message_by_wamid(db_session, row.wamid or "")
    assert old_message.send_snapshot is not None and new_message.send_snapshot is not None
    assert old_message.send_snapshot["buttons"][0]["outcome"] is None
    assert new_message.send_snapshot["buttons"][0]["outcome"] == "rejection"
    assert row.send_snapshot == new_message.send_snapshot

    # Resposta tardia à mensagem ANTIGA: vale o snapshot dela (sem mapeamento → heurística: interesse).
    await store(
        sessionmaker,
        reply_env(
            "wamid.IN.OLD",
            resend_at + timedelta(minutes=5),
            context=old_wamid,
            payload=f"r{recipient.id}|b0",
            button="Quero!",
        ),
    )
    await run_all(processor(sessionmaker, settings, resend_at + timedelta(hours=1)))
    outcome = (await db_session.scalars(select(Outcome))).one()
    assert outcome.type is OutcomeType.INTEREST
    # Status tardio da mensagem antiga só atualiza a mensagem antiga.
    await store(sessionmaker, status_env(old_wamid, "delivered", NOW + timedelta(minutes=1)))
    await run_all(processor(sessionmaker, settings, resend_at + timedelta(hours=1)))
    assert (await get(db_session, CampaignRecipient, recipient.id)).status is RecipientStatus.SENT
    assert (await message_by_wamid(db_session, old_wamid)).status is MessageStatus.DELIVERED


async def test_message_snapshot_is_immutable_in_the_database(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    with pytest.raises(DBAPIError):
        await db_session.execute(
            text("UPDATE messages SET send_snapshot = '{}'::jsonb WHERE wamid = :w"),
            {"w": recipients[PHONE].wamid},
        )
    await db_session.rollback()
    # Outras colunas continuam atualizáveis (o status avança normalmente).
    await db_session.execute(
        text("UPDATE messages SET status = 'sent' WHERE wamid = :w"), {"w": recipients[PHONE].wamid}
    )
    await db_session.commit()


async def test_processor_is_off_by_default(test_settings: Settings) -> None:
    from app.core.config import Settings as Fresh

    assert Fresh.model_fields["event_processor_enabled"].default is False
    assert test_settings.event_processor_enabled is False


@pytest.mark.parametrize("enabled", [True, False])
async def test_worker_runs_the_event_loop_only_when_enabled(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    enabled: bool,
) -> None:
    from app.providers.mock import MockProvider
    from app.workers.run import Worker

    configured = settings.model_copy(update={"event_processor_enabled": enabled, "event_poll_seconds": 0.05})
    event_id = await store(sessionmaker, status_env("wamid.W", "sent", NOW))
    worker = Worker(sessionmaker, MockProvider(configured), configured)
    task = asyncio.create_task(worker.run())
    for _ in range(40):
        await asyncio.sleep(0.05)
        if (await get(db_session, WebhookEvent, event_id)).processed_at is not None:
            break
    worker.stop.set()
    await asyncio.wait_for(task, timeout=10)
    processed = (await get(db_session, WebhookEvent, event_id)).processed_at is not None
    assert processed is enabled
    summary = await db_session.get(SystemStatus, "events", populate_existing=True)
    assert (summary is not None) is enabled
