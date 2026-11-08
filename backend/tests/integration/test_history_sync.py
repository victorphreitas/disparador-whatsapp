"""M8.2: histórico pelo pipeline de webhooks, identidade do canal, arquivo canônico e candidatos.

Banco temporário; envelopes, arquivos, números e textos fictícios.
"""

import asyncio
import json
from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.core.errors import AppError
from app.models import (
    AuditLog,
    CampaignRecipient,
    Contact,
    HistoryImport,
    HistoryImportChunk,
    Message,
    Outcome,
    Suppression,
    SuppressionCandidate,
    Template,
    User,
    WaEvent,
    WebhookEvent,
)
from app.models.enums import (
    CandidateAutoResolution,
    CandidateStatus,
    HistoryChunkStatus,
    HistoryImportStatus,
    HistoryMessageStatus,
    HistoryProviderStatus,
    HistorySource,
    MessageDirection,
    MessageOrigin,
    MessageStatus,
    OptInStatus,
    Provider,
    QuarantineReason,
    SuppressionReason,
    SuppressionSource,
    UserRole,
    WaEventResult,
)
from app.providers.mock import MOCK_DISPLAY_NUMBER, MOCK_PHONE_NUMBER_ID, MOCK_WABA_ID, meta_envelope
from app.services import history_apply
from app.services.contacts import add_suppression, opt_out
from app.services.history_apply import apply_next_file_chunk, validate_file_import
from app.services.history_canonical import CANONICAL_FILE_FORMAT
from app.services.history_imports import (
    Channel,
    HistoryImportError,
    begin_apply,
    fail_import,
    finish_apply,
    register_file,
)
from app.services.suppression_candidates import (
    CONTRADICTION_REVIEW,
    confirm_candidate,
    dismiss_candidate,
    reconcile_pending,
)
from app.services.templates import sync_templates
from app.services.webhook_events_admin import requeue_event
from app.webhooks import processor as processor_module
from tests.conftest import MakeUser
from tests.integration.test_event_processor import (
    LATER,
    NOW,
    PHONE,
    count,
    echo_env,
    get,
    message_by_wamid,
    processor,
    reply_env,
    run_all,
    sent_campaign,
    status_env,
    store,
    ts,
)
from tests.integration.test_worker import _Source

PHONE2 = "5521987000002"
OLD = NOW - timedelta(days=40)
CHANNEL = Channel(Provider.MOCK, MOCK_PHONE_NUMBER_ID, MOCK_WABA_ID, MOCK_DISPLAY_NUMBER)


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
            "event_processor_enabled": True,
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


# ---------------- envelopes e arquivos sintéticos ----------------


def hmsg(
    wamid: str, body: str, *, sender: str | None = PHONE, status: str = "read", to: str | None = None
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": wamid,
        "timestamp": ts(OLD),
        "type": "text",
        "text": {"body": body},
        "history_context": {"status": status},
    }
    if sender is not None:
        item["from"] = sender
    if to is not None:
        item["to"] = to
    return item


def element(
    *messages: dict[str, Any], order: int = 1, progress: int = 100, thread: str = PHONE
) -> dict[str, Any]:
    return {
        "metadata": {"phase": 0, "chunk_order": order, "progress": progress},
        "threads": [{"id": thread, "messages": list(messages)}],
    }


def meta_hist(
    *elements: dict[str, Any],
    waba: str = MOCK_WABA_ID,
    phone: str | None = MOCK_PHONE_NUMBER_ID,
    display: str = MOCK_DISPLAY_NUMBER,
) -> dict[str, Any]:
    envelope = meta_envelope({"history": list(elements)})
    entry = envelope["entry"][0]
    entry["id"] = waba
    entry["changes"][0]["field"] = "history"
    metadata = entry["changes"][0]["value"]["metadata"]
    metadata["display_phone_number"] = display
    if phone is None:
        del metadata["phone_number_id"]
    else:
        metadata["phone_number_id"] = phone
    return envelope


def partner_hist(*elements: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": "SYNTH-EVT-1",
        "event": "history",
        "data": {
            "id": MOCK_WABA_ID,
            "messaging_product": "whatsapp",
            "metadata": {
                "display_phone_number": MOCK_DISPLAY_NUMBER,
                "phone_number_id": MOCK_PHONE_NUMBER_ID,
            },
            "history": list(elements),
        },
    }


def canonical_file(*elements: dict[str, Any], **channel: Any) -> bytes:
    declared = {
        "phone_number_id": MOCK_PHONE_NUMBER_ID,
        "waba_id": MOCK_WABA_ID,
        "display_phone_number": MOCK_DISPLAY_NUMBER,
    } | channel
    return json.dumps(
        {"format": CANONICAL_FILE_FORMAT, "channel": declared, "history": list(elements)}
    ).encode()


async def webhook_row(session: AsyncSession, event_id: int) -> WebhookEvent:
    row: WebhookEvent = await get(session, WebhookEvent, event_id)
    await session.refresh(row)
    return row


async def candidates(session: AsyncSession) -> list[SuppressionCandidate]:
    statement = select(SuppressionCandidate).order_by(SuppressionCandidate.id)
    return list((await session.scalars(statement.execution_options(populate_existing=True))).all())


async def contact_by_phone(session: AsyncSession, phone: str) -> Contact:
    statement = select(Contact).where(Contact.phone_e164 == phone).execution_options(populate_existing=True)
    return (await session.scalars(statement)).one()


# ---------------- 1. normalização pelo pipeline de webhooks ----------------


async def test_webhook_history_registers_the_chunk_and_keeps_its_metadata(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    event_id = await store(
        sessionmaker,
        meta_hist(
            element(
                hmsg("wamid.S.1", "Tem tamanho M?"),
                hmsg("wamid.S.2", "Temos!", sender=MOCK_DISPLAY_NUMBER, to=PHONE, status="delivered"),
                hmsg("wamid.S.3", "?", sender=None),
                order=2,
                progress=60,
            )
        ),
    )
    await run_all(processor(sessionmaker, settings))

    row = await webhook_row(db_session, event_id)
    assert row.processed_at is not None and row.quarantined_at is None
    [imp] = (await db_session.scalars(select(HistoryImport))).all()
    assert (imp.source, imp.status, imp.channel_id, imp.channel_waba_id) == (
        HistorySource.WEBHOOK,
        HistoryImportStatus.RECEIVED,  # importação por webhook fica aberta; encerrada na conciliação (M8.4)
        MOCK_PHONE_NUMBER_ID,
        MOCK_WABA_ID,
    )
    assert imp.progress_max == 60 and imp.provider_status is HistoryProviderStatus.UNKNOWN
    [chunk] = (await db_session.scalars(select(HistoryImportChunk))).all()
    assert (chunk.phase, chunk.chunk_order, chunk.progress, chunk.webhook_event_id) == (0, 2, 60, event_id)
    assert chunk.status is HistoryChunkStatus.APPLIED and chunk.item_offset == chunk.item_count == 3
    assert (chunk.new_count, chunk.unknown_direction_count, chunk.invalid_count) == (3, 1, 0)

    first = await message_by_wamid(db_session, "wamid.S.1")
    assert first.direction is MessageDirection.IN and first.origin is MessageOrigin.HISTORY
    assert (
        first.history_status is HistoryMessageStatus.READ and first.status is None
    )  # status nunca vem do histórico
    assert first.history_import_id == imp.id
    business = await message_by_wamid(db_session, "wamid.S.2")
    assert (
        business.direction is MessageDirection.OUT
        and business.history_status is HistoryMessageStatus.DELIVERED
    )
    assert (await message_by_wamid(db_session, "wamid.S.3")).direction is MessageDirection.UNKNOWN
    event = (await db_session.scalars(select(WaEvent).where(WaEvent.wamid == "wamid.S.1"))).one()
    assert event.webhook_event_id == event_id and event.history_chunk_id is None
    assert event.data["chunk"]["sha256"] == chunk.sha256 and event.data["source_format"] == "meta_webhook"

    contact = await contact_by_phone(db_session, PHONE)
    assert contact.opt_in_status is OptInStatus.UNKNOWN and contact.last_inbound_at is None  # nada de opt-in
    conversation_last = (
        await db_session.execute(select(Message.conversation_id).where(Message.wamid == "wamid.S.1"))
    ).scalar_one()
    from app.models import Conversation

    conversation = await get(db_session, Conversation, conversation_last)
    assert conversation.last_message_at == OLD and conversation.window_expires_at is None


async def test_same_content_in_partner_format_or_other_bytes_adds_nothing(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    content = element(hmsg("wamid.S.1", "Oi"), hmsg("wamid.S.2", "Tudo bem?"))
    await store(sessionmaker, meta_hist(content))
    await run_all(processor(sessionmaker, settings))
    await store(sessionmaker, partner_hist(content))  # mesmo chunk no envelope F2
    await store(sessionmaker, meta_hist(content), variant=2)  # mesmo JSON, outros bytes
    await run_all(processor(sessionmaker, settings))

    assert await count(db_session, WebhookEvent, WebhookEvent.processed_at.is_not(None)) == 3
    assert await count(db_session, WebhookEvent, WebhookEvent.quarantined_at.is_not(None)) == 0
    assert await count(db_session, HistoryImport) == 1
    assert await count(db_session, HistoryImportChunk) == 1
    assert await count(db_session, Message) == 2
    assert await count(db_session, WaEvent) == 2


async def test_chunks_out_of_order_across_envelopes(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    for order, progress in ((3, 100), (1, 30), (2, 60)):
        await store(
            sessionmaker, meta_hist(element(hmsg(f"wamid.S.{order}", "x"), order=order, progress=progress))
        )
    await run_all(processor(sessionmaker, settings))

    chunks = (await db_session.scalars(select(HistoryImportChunk).order_by(HistoryImportChunk.ordinal))).all()
    assert [(c.ordinal, c.chunk_order) for c in chunks] == [(0, 3), (1, 1), (2, 2)]
    assert all(c.status is HistoryChunkStatus.APPLIED for c in chunks)
    imp = (await db_session.scalars(select(HistoryImport))).one()
    assert imp.progress_max == 100 and await count(db_session, Message) == 3


async def test_partner_envelope_quarantined_before_m82_is_reprocessed_without_duplicates(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    make_user: MakeUser,
) -> None:
    content = element(hmsg("wamid.S.1", "Oi"), hmsg("wamid.S.2", "SAIR"))
    await store(sessionmaker, meta_hist(content))
    await run_all(processor(sessionmaker, settings))
    # O mesmo conteúdo pelo F2, como ficou guardado antes do M8.2 (quarentena invalid_format).
    quarantined = await store(sessionmaker, partner_hist(content))
    async with sessionmaker() as session, session.begin():
        await session.execute(
            update(WebhookEvent)
            .where(WebhookEvent.id == quarantined)
            .values(
                quarantined_at=NOW,
                quarantine_reason=QuarantineReason.INVALID_FORMAT,
                quarantine_detail="unexpected_object",
            )
        )
    admin = await make_user(UserRole.ADMIN)
    _, changed = await requeue_event(db_session, settings, quarantined, admin, "M8.2 aceita o envelope F2")
    await db_session.commit()
    assert changed
    await run_all(processor(sessionmaker, settings))

    row = await webhook_row(db_session, quarantined)
    assert row.processed_at is not None and row.quarantined_at is None
    assert await count(db_session, Message) == 2 and await count(db_session, SuppressionCandidate) == 1
    assert await count(db_session, HistoryImportChunk) == 1


async def test_illustrative_support_format_stays_in_quarantine(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    illustrative = {
        "id": "synthetic-event-1",
        "event": "history",
        "data": {
            "phone_number_id": MOCK_PHONE_NUMBER_ID,
            "messages": [hmsg("wamid.S.1", "Mensagem antiga.")],
        },
    }
    event_id = await store(sessionmaker, illustrative)
    await run_all(processor(sessionmaker, settings))
    row = await webhook_row(db_session, event_id)
    assert (row.quarantine_reason, row.quarantine_detail) == (
        QuarantineReason.INVALID_FORMAT,
        "unexpected_object",
    )
    assert await count(db_session, HistoryImport) == 0 and await count(db_session, Message) == 0


# ---------------- 2. identidade do canal ----------------


@pytest.mark.parametrize(
    ("overrides", "reason", "detail"),
    [
        ({"phone": "OUTRO_NUMERO"}, QuarantineReason.CHANNEL_MISMATCH, "history_phone_number_mismatch"),
        ({"waba": "OUTRA_WABA"}, QuarantineReason.CHANNEL_MISMATCH, "history_waba_mismatch"),
        ({"display": "5521900000099"}, QuarantineReason.CHANNEL_MISMATCH, "history_display_number_mismatch"),
        ({"phone": None}, QuarantineReason.INVALID_FORMAT, "history_phone_number_missing"),
    ],
)
async def test_history_from_another_channel_is_never_applied(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    overrides: dict[str, Any],
    reason: QuarantineReason,
    detail: str,
) -> None:
    event_id = await store(sessionmaker, meta_hist(element(hmsg("wamid.S.1", "SAIR")), **overrides))
    await run_all(processor(sessionmaker, settings))
    row = await webhook_row(db_session, event_id)
    assert (row.quarantine_reason, row.quarantine_detail) == (reason, detail)
    for model in (HistoryImport, HistoryImportChunk, Message, WaEvent, SuppressionCandidate, Contact):
        assert await count(db_session, model) == 0, model


async def test_refusal_rolls_back_the_whole_envelope(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    envelope = meta_hist(element(hmsg("wamid.S.1", "Oi")), phone="OUTRO_NUMERO")
    live = reply_env("wamid.LIVE.1", LATER, body="SAIR")["entry"][0]["changes"][0]
    envelope["entry"][0]["changes"].insert(0, live)  # mudança ao vivo antes da do histórico
    await store(sessionmaker, envelope)
    await run_all(processor(sessionmaker, settings))
    assert await count(db_session, Message) == 0 and await count(db_session, Suppression) == 0


async def test_unconfigured_channel_proves_nothing(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    sandbox = settings.model_copy(
        update={"wa_provider": "d360", "d360_phone_number_id": "", "d360_waba_id": ""}
    )
    event_id = await store(sessionmaker, meta_hist(element(hmsg("wamid.S.1", "Oi"))))
    await run_all(processor(sessionmaker, sandbox))
    row = await webhook_row(db_session, event_id)
    assert (row.quarantine_reason, row.quarantine_detail) == (
        QuarantineReason.INVALID_FORMAT,
        "history_channel_unconfigured",
    )


async def test_requeue_never_mixes_channels(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    make_user: MakeUser,
) -> None:
    admin = await make_user(UserRole.ADMIN)
    mismatched = await store(sessionmaker, meta_hist(element(hmsg("wamid.S.1", "Oi")), phone="OUTRO"))
    missing = await store(sessionmaker, meta_hist(element(hmsg("wamid.S.2", "Oi")), phone=None))
    await run_all(processor(sessionmaker, settings))
    with pytest.raises(AppError) as caught:
        await requeue_event(db_session, settings, mismatched, admin, "tentativa de reprocessar")
    assert caught.value.code == "channel_still_mismatched"
    await db_session.rollback()
    await db_session.refresh(admin)
    # Sem prova (invalid_format) pode voltar à fila, mas a conferência roda de novo e devolve à quarentena.
    await requeue_event(db_session, settings, missing, admin, "tentativa de reprocessar")
    await db_session.commit()
    await run_all(processor(sessionmaker, settings))
    assert (await webhook_row(db_session, missing)).quarantine_detail == "history_phone_number_missing"
    assert await count(db_session, Message) == 0


async def file_import(session: AsyncSession, body: bytes, channel: Channel = CHANNEL) -> int:
    imp = (await register_file(session, channel=channel, source=HistorySource.SYNTHETIC_FILE, body=body)).row
    return imp.id


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (
            canonical_file(element(hmsg("wamid.F.1", "Oi")), phone_number_id="OUTRO"),
            "history_phone_number_mismatch",
        ),
        (canonical_file(element(hmsg("wamid.F.1", "Oi")), waba_id="OUTRA"), "history_waba_mismatch"),
        (
            canonical_file(element(hmsg("wamid.F.1", "Oi")), display_phone_number="5521900000099"),
            "history_display_number_mismatch",
        ),
        (
            canonical_file(element(hmsg("wamid.F.1", "Oi")), phone_number_id=None),
            "history_phone_number_missing",
        ),
        (
            json.dumps([meta_hist(element(hmsg("wamid.F.1", "Oi")))]).encode(),
            "history_file_format_unsupported",
        ),
    ],
)
async def test_file_with_divergent_or_missing_identity_is_refused(
    db_session: AsyncSession, body: bytes, code: str
) -> None:
    import_id = await file_import(db_session, body)
    result = await validate_file_import(db_session, import_id)
    await db_session.commit()
    assert not result.ok and result.code == code
    imp = await get(db_session, HistoryImport, import_id)
    assert imp.status is HistoryImportStatus.FAILED and imp.error_code == code
    assert await count(db_session, HistoryImportChunk) == 0 and await count(db_session, Message) == 0
    with pytest.raises(HistoryImportError, match="nada a aplicar"):
        await begin_apply(db_session, import_id)


async def test_file_of_another_configured_channel_is_not_applied(
    db_session: AsyncSession, settings: Settings
) -> None:
    import_id = await file_import(db_session, canonical_file(element(hmsg("wamid.F.1", "Oi"))))
    assert (await validate_file_import(db_session, import_id)).ok
    await begin_apply(db_session, import_id)
    await db_session.commit()
    other = settings.model_copy(update={"wa_provider": "meta", "meta_phone_number_id": "OUTRO_NUMERO"})
    with pytest.raises(HistoryImportError) as caught:
        await apply_next_file_chunk(db_session, other, import_id)
    assert caught.value.code == "history_import_other_channel"


# ---------------- 4. concorrência, falha e retomada ----------------


async def test_two_workers_never_duplicate(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    first = element(hmsg("wamid.C.1", "a"), hmsg("wamid.C.2", "SAIR"), order=1, progress=30)
    second = element(
        hmsg("wamid.C.3", "b"), hmsg("wamid.C.2", "SAIR"), order=2, progress=100
    )  # mensagem repetida
    for payload, variant in (
        (meta_hist(first), 0),
        (partner_hist(second), 0),
        (meta_hist(first), 3),
        (meta_hist(second), 0),
        (partner_hist(first, second), 0),
    ):
        await store(sessionmaker, payload, variant=variant)
    other = create_sessionmaker(engine)
    await asyncio.gather(run_all(processor(sessionmaker, settings)), run_all(processor(other, settings)))

    assert await count(db_session, WebhookEvent, WebhookEvent.processed_at.is_(None)) == 0
    assert await count(db_session, Message) == 3 and await count(db_session, WaEvent) == 3
    assert await count(db_session, HistoryImportChunk) == 2 and await count(db_session, HistoryImport) == 1
    assert await count(db_session, SuppressionCandidate) == 1


async def test_failure_between_chunks_is_retried_without_partial_effect(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    attempts = 0

    async def flaky(stage: str, _event_id: int) -> None:
        nonlocal attempts
        if stage == "after_apply":
            attempts += 1
            if attempts == 1:
                raise RuntimeError("queda simulada depois do primeiro chunk")

    event_id = await store(
        sessionmaker,
        meta_hist(
            element(hmsg("wamid.R.1", "a"), order=1, progress=50), element(hmsg("wamid.R.2", "b"), order=2)
        ),
    )
    assert await processor(sessionmaker, settings, fault=flaky).process_one()
    assert await count(db_session, HistoryImportChunk) == 0 and await count(db_session, Message) == 0
    assert (await webhook_row(db_session, event_id)).attempts == 1
    await run_all(processor(sessionmaker, settings, now=LATER + timedelta(hours=2), fault=flaky))
    assert (
        await count(db_session, HistoryImportChunk, HistoryImportChunk.status == HistoryChunkStatus.APPLIED)
        == 2
    )
    assert await count(db_session, Message) == 2


async def test_file_import_resumes_after_a_failure_between_chunks(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    # Parte do conteúdo já veio pelo webhook: no arquivo, conta como duplicada da importação.
    await store(sessionmaker, meta_hist(element(hmsg("wamid.F.1", "a"), order=1, progress=30)))
    await run_all(processor(sessionmaker, settings))
    body = canonical_file(
        element(hmsg("wamid.F.1", "a"), hmsg("wamid.F.2", "b"), order=1, progress=30),
        element(hmsg("wamid.F.3", "SAIR"), order=2, progress=60),
        element(hmsg("wamid.F.4", "c", sender=MOCK_DISPLAY_NUMBER), order=3, progress=100),
    )
    import_id = await file_import(db_session, body)
    assert (await validate_file_import(db_session, import_id)).ok
    await begin_apply(db_session, import_id)
    await apply_next_file_chunk(db_session, settings, import_id)
    await db_session.commit()

    await apply_next_file_chunk(db_session, settings, import_id)  # queda antes do commit
    await db_session.rollback()
    await fail_import(db_session, import_id, "worker_crash")
    await db_session.commit()

    await begin_apply(db_session, import_id)  # retomada: do primeiro chunk pendente
    while await apply_next_file_chunk(db_session, settings, import_id) is not None:
        pass
    await finish_apply(db_session, import_id)
    await db_session.commit()

    imp = await get(db_session, HistoryImport, import_id)
    await db_session.refresh(imp)
    assert imp.status is HistoryImportStatus.APPLIED and imp.provider_status is HistoryProviderStatus.COMPLETE
    chunks = (
        await db_session.scalars(
            select(HistoryImportChunk)
            .where(HistoryImportChunk.import_id == import_id)
            .order_by(HistoryImportChunk.ordinal)
        )
    ).all()
    assert [(c.new_count, c.duplicate_import_count) for c in chunks] == [(1, 1), (1, 0), (1, 0)]
    assert await count(db_session, Message) == 4 and await count(db_session, SuppressionCandidate) == 1
    file_event = (await db_session.scalars(select(WaEvent).where(WaEvent.wamid == "wamid.F.3"))).one()
    assert file_event.webhook_event_id is None and file_event.history_chunk_id == chunks[1].id
    message = await message_by_wamid(db_session, "wamid.F.3")
    assert message.history_import_id == import_id


async def test_old_history_status_never_regresses_a_live_read(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    wamid = recipients[PHONE].wamid
    assert wamid is not None
    for status in ("delivered", "read"):
        await store(sessionmaker, status_env(wamid, status, LATER))
    await run_all(processor(sessionmaker, settings))
    history = hmsg(wamid, "Oferta", sender=MOCK_DISPLAY_NUMBER, to=PHONE, status="delivered")
    await store(sessionmaker, meta_hist(element(history)))
    await run_all(processor(sessionmaker, settings))

    message = await message_by_wamid(db_session, wamid)
    assert (
        message.status is MessageStatus.READ and message.origin is MessageOrigin.MOCK
    )  # envio ao vivo (mock)
    assert message.history_status is HistoryMessageStatus.DELIVERED  # metadado à parte, não o status
    recipient = await get(db_session, CampaignRecipient, recipients[PHONE].id)
    await db_session.refresh(recipient)
    assert recipient.status.value == "read"
    chunk = (await db_session.scalars(select(HistoryImportChunk))).one()
    assert (chunk.new_count, chunk.duplicate_live_count) == (0, 1)


# ---------------- 4. as duas ordens: histórico × ao vivo ----------------


async def effective_state(session: AsyncSession, wamid: str, phone: str) -> dict[str, Any]:
    """O que importa para o negócio. A trilha de auditoria (candidato resolvido) fica de fora de propósito."""
    message = await message_by_wamid(session, wamid)
    contact = await contact_by_phone(session, phone)
    suppressions = (
        await session.scalars(select(Suppression.reason).where(Suppression.phone_e164 == phone))
    ).all()
    pending = await count(
        session,
        SuppressionCandidate,
        SuppressionCandidate.contact_id == contact.id,
        SuppressionCandidate.status == CandidateStatus.PENDING,
    )
    return {
        "origin": message.origin,
        "direction": message.direction,
        "body": message.body,
        "status": message.status,
        "history_status": message.history_status,
        "needs_review": message.needs_review,
        "opt_in": contact.opt_in_status,
        "suppressions": sorted(suppressions),
        "pending_candidates": pending,
        "outcomes": await count(session, Outcome, Outcome.contact_id == contact.id),
    }


@pytest.mark.parametrize("live_kind", ["inbound_opt_out", "echo"])
async def test_both_orders_reach_the_same_state(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    live_kind: str,
) -> None:
    def history_for(phone: str, wamid: str) -> dict[str, Any]:
        if live_kind == "echo":
            return meta_hist(element(hmsg(wamid, "SAIR", sender=None), thread=phone))  # direção desconhecida
        return meta_hist(element(hmsg(wamid, "SAIR", sender=phone), thread=phone))

    def live_for(phone: str, wamid: str) -> dict[str, Any]:
        if live_kind == "echo":
            return echo_env(wamid, OLD, to=phone)
        return reply_env(wamid, OLD, wa_id=phone, body="SAIR")

    # A: histórico primeiro, ao vivo depois.
    await store(sessionmaker, history_for(PHONE, "wamid.A"))
    await run_all(processor(sessionmaker, settings))
    [pending] = await candidates(db_session)
    assert pending.status is CandidateStatus.PENDING
    await store(sessionmaker, live_for(PHONE, "wamid.A"))
    await run_all(processor(sessionmaker, settings))
    # B: ao vivo primeiro, histórico depois.
    await store(sessionmaker, live_for(PHONE2, "wamid.B"))
    await run_all(processor(sessionmaker, settings))
    await store(sessionmaker, history_for(PHONE2, "wamid.B"))
    await run_all(processor(sessionmaker, settings))

    state_a = await effective_state(db_session, "wamid.A", PHONE)
    state_b = await effective_state(db_session, "wamid.B", PHONE2)
    if live_kind == "echo":
        state_a["body"] = state_b["body"] = None  # o texto do echo sintético é outro; a linha é a mesma
    assert state_a == state_b
    [resolved] = await candidates(db_session)  # só A deixou candidato: resolvido, com trilha
    expected = (
        (CandidateStatus.DISMISSED, CandidateAutoResolution.DIRECTION_OUT)
        if live_kind == "echo"
        else (CandidateStatus.CONFIRMED, CandidateAutoResolution.ALREADY_SUPPRESSED)
    )
    assert (resolved.status, resolved.auto_resolution) == expected
    assert (
        resolved.decided_by is None
        and resolved.decided_at is not None
        and "Evidência" in (resolved.reason or "")
    )
    if live_kind == "echo":
        assert state_a["suppressions"] == [] and state_a["direction"] is MessageDirection.OUT
    else:
        assert state_a["suppressions"] == [SuppressionReason.OPT_OUT]


# ---------------- 3. resolução automática dos candidatos ----------------


async def history_opt_out(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    wamid: str,
    *,
    sender: str | None = PHONE,
    variant: int = 0,
) -> None:
    await store(sessionmaker, meta_hist(element(hmsg(wamid, "SAIR", sender=sender))), variant=variant)
    await run_all(processor(sessionmaker, settings))


async def test_existing_valid_suppression_resolves_without_a_new_one(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await add_suppression(db_session, PHONE, reason=SuppressionReason.MANUAL, source=SuppressionSource.MANUAL)
    await db_session.commit()
    await history_opt_out(sessionmaker, settings, "wamid.V.1")

    [candidate] = await candidates(db_session)
    assert (candidate.status, candidate.auto_resolution, candidate.decided_by) == (
        CandidateStatus.CONFIRMED,
        CandidateAutoResolution.ALREADY_SUPPRESSED,
        None,
    )
    suppression = (await db_session.scalars(select(Suppression))).one()
    assert f"suppression {suppression.id} (manual)" in (candidate.reason or "")
    assert candidate.history_import_id is not None
    assert await count(db_session, Suppression) == 1
    contact = await contact_by_phone(db_session, PHONE)
    assert contact.opt_in_status is OptInStatus.UNKNOWN  # nenhuma mudança de consentimento pelo histórico


async def test_technical_block_is_not_a_valid_suppression(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await add_suppression(
        db_session, PHONE, reason=SuppressionReason.UNDELIVERABLE, source=SuppressionSource.WEBHOOK_ERROR
    )
    await db_session.commit()
    await history_opt_out(sessionmaker, settings, "wamid.V.2")
    [candidate] = await candidates(db_session)
    assert candidate.status is CandidateStatus.PENDING and candidate.auto_resolution is None


async def test_later_suppression_resolves_pending_but_never_human_decisions(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    make_user: MakeUser,
) -> None:
    analyst = await make_user(UserRole.ANALYST)
    await history_opt_out(sessionmaker, settings, "wamid.L.1")
    await history_opt_out(sessionmaker, settings, "wamid.L.2", sender=None)  # direção desconhecida
    first, second = await candidates(db_session)
    contact = await contact_by_phone(db_session, PHONE)
    contact.opt_in_status, contact.opt_in_at = OptInStatus.OPTED_IN, NOW  # consentimento posterior
    await db_session.flush()
    await dismiss_candidate(db_session, first.id, analyst, "Consentimento registrado depois do pedido.")
    await db_session.commit()

    await opt_out(db_session, contact, SuppressionSource.MANUAL, user=analyst)  # supressão nova e válida
    await db_session.commit()
    first, second = await candidates(db_session)
    assert (first.status, first.auto_resolution, first.decided_by) == (
        CandidateStatus.DISMISSED,
        None,
        analyst.id,
    )
    assert (second.status, second.auto_resolution) == (
        CandidateStatus.CONFIRMED,
        CandidateAutoResolution.ALREADY_SUPPRESSED,
    )
    assert await count(db_session, Suppression) == 1


async def test_proven_outbound_dismisses_and_never_touches_suppressions(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await history_opt_out(sessionmaker, settings, "wamid.O.1", sender=None)
    await history_opt_out(sessionmaker, settings, "wamid.O.2", sender=None)
    # Supressão independente chega depois e resolve os dois; o echo prova que o segundo era do negócio.
    await add_suppression(
        db_session, PHONE, reason=SuppressionReason.OPT_OUT, source=SuppressionSource.KEYWORD
    )
    await db_session.commit()
    await store(sessionmaker, echo_env("wamid.O.2", OLD))
    await run_all(processor(sessionmaker, settings))

    first, second = await candidates(db_session)
    assert first.auto_resolution is CandidateAutoResolution.ALREADY_SUPPRESSED
    assert (second.status, second.auto_resolution) == (
        CandidateStatus.DISMISSED,
        CandidateAutoResolution.DIRECTION_OUT,
    )
    assert await count(db_session, Suppression) == 1  # descartar não remove a supressão
    echo = await message_by_wamid(db_session, "wamid.O.2")
    assert echo.direction is MessageDirection.OUT and echo.origin is MessageOrigin.APP_ECHO


async def test_unknown_direction_stays_pending(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await history_opt_out(sessionmaker, settings, "wamid.U.1", sender=None)
    await history_opt_out(sessionmaker, settings, "wamid.U.1", sender=None, variant=2)  # reentrega
    [candidate] = await candidates(db_session)
    assert candidate.status is CandidateStatus.PENDING


async def test_contradicting_a_human_confirmation_is_recorded_not_applied(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    make_user: MakeUser,
) -> None:
    analyst = await make_user(UserRole.ANALYST)
    await history_opt_out(sessionmaker, settings, "wamid.H.1", sender=None)
    [candidate] = await candidates(db_session)
    await confirm_candidate(db_session, candidate.id, analyst, "Analista confirmou o pedido de saída.")
    await db_session.commit()
    await store(sessionmaker, echo_env("wamid.H.1", OLD))  # prova posterior: era do negócio
    await run_all(processor(sessionmaker, settings))

    [candidate] = await candidates(db_session)
    assert (candidate.status, candidate.decided_by, candidate.auto_resolution) == (
        CandidateStatus.CONFIRMED,
        analyst.id,
        None,
    )
    assert await count(db_session, Suppression) == 1
    message = await message_by_wamid(db_session, "wamid.H.1")
    assert message.needs_review and message.review_reason == CONTRADICTION_REVIEW
    echo_key = WaEvent.event_key.startswith("ec:wamid.H.1:")
    event = (await db_session.scalars(select(WaEvent).where(echo_key))).one()
    assert (event.result, event.detail) == (WaEventResult.NEEDS_REVIEW, CONTRADICTION_REVIEW)
    audit = (
        await db_session.scalars(
            select(AuditLog).where(AuditLog.action == "suppression_candidate.contradicted")
        )
    ).one()
    assert audit.data["observed"] == "direction_out" and audit.data["evidence"]["label"] == "echo"


async def test_live_opt_out_after_a_human_dismissal_still_suppresses_and_is_flagged(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    make_user: MakeUser,
) -> None:
    analyst = await make_user(UserRole.ANALYST)
    await history_opt_out(sessionmaker, settings, "wamid.D.1")
    [candidate] = await candidates(db_session)
    contact = await contact_by_phone(db_session, PHONE)
    contact.opt_in_status, contact.opt_in_at = OptInStatus.OPTED_IN, NOW
    await db_session.flush()
    await dismiss_candidate(db_session, candidate.id, analyst, "Consentimento registrado depois do pedido.")
    await db_session.commit()
    await store(sessionmaker, reply_env("wamid.D.1", OLD, body="SAIR"))
    await run_all(processor(sessionmaker, settings))

    [candidate] = await candidates(db_session)
    assert (candidate.status, candidate.decided_by) == (CandidateStatus.DISMISSED, analyst.id)
    assert await count(db_session, Suppression) == 1  # regra ao vivo: opt-out suprime na hora
    assert (await message_by_wamid(db_session, "wamid.D.1")).review_reason == CONTRADICTION_REVIEW


async def test_a_person_can_override_an_automatic_decision(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    make_user: MakeUser,
) -> None:
    analyst = await make_user(UserRole.ANALYST)
    await history_opt_out(sessionmaker, settings, "wamid.P.1", sender=None)
    await store(sessionmaker, echo_env("wamid.P.1", OLD))
    await run_all(processor(sessionmaker, settings))
    [candidate] = await candidates(db_session)
    assert candidate.auto_resolution is CandidateAutoResolution.DIRECTION_OUT

    decision = await confirm_candidate(db_session, candidate.id, analyst, "Analista viu que o cliente pediu.")
    await db_session.commit()
    assert decision.changed
    [candidate] = await candidates(db_session)
    assert (candidate.status, candidate.auto_resolution, candidate.decided_by) == (
        CandidateStatus.CONFIRMED,
        None,
        analyst.id,
    )
    assert await count(db_session, Suppression) == 1
    audit = (
        await db_session.scalars(select(AuditLog).where(AuditLog.action == "suppression_candidate.confirm"))
    ).one()
    assert audit.data["overrides_auto_resolution"] == "direction_out"


async def test_sweep_resolves_legacy_pending_candidates(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await history_opt_out(sessionmaker, settings, "wamid.W.1")
    # Supressão gravada por código anterior ao M8.2 (sem o gancho de resolução).
    db_session.add(
        Suppression(phone_e164=PHONE, reason=SuppressionReason.OPT_OUT, source=SuppressionSource.KEYWORD)
    )
    await db_session.commit()
    assert await reconcile_pending(db_session) == 1
    assert await reconcile_pending(db_session) == 0
    await db_session.commit()
    [candidate] = await candidates(db_session)
    assert candidate.auto_resolution is CandidateAutoResolution.ALREADY_SUPPRESSED


# ---------------- 6. privacidade ----------------


async def test_logs_audit_and_errors_carry_no_personal_data(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    text = "SAIR, por favor"
    wamid = "wamid.PRIV.1"
    proc_logger, apply_logger = MagicMock(), MagicMock()
    with (
        patch.object(processor_module, "logger", proc_logger),
        patch.object(history_apply, "logger", apply_logger),
    ):
        await add_suppression(
            db_session, PHONE2, reason=SuppressionReason.MANUAL, source=SuppressionSource.MANUAL
        )
        await db_session.commit()
        await store(sessionmaker, meta_hist(element(hmsg(wamid, text, sender=PHONE2), thread=PHONE2)))
        await store(sessionmaker, meta_hist(element(hmsg("wamid.PRIV.2", text)), phone="OUTRO_NUMERO"))
        await run_all(processor(sessionmaker, settings))
        import_id = await file_import(
            db_session, canonical_file(element(hmsg("wamid.PRIV.3", text)), waba_id="X")
        )
        await validate_file_import(db_session, import_id)
        await db_session.commit()

    logged = " ".join(repr(call) for call in [*proc_logger.mock_calls, *apply_logger.mock_calls])
    audits = (
        await db_session.scalars(
            select(AuditLog).where(
                AuditLog.action.in_(["suppression_candidate.auto_resolve", "history_import.transition"])
            )
        )
    ).all()
    candidates_text = " ".join(c.reason or "" for c in await candidates(db_session))
    haystack = " ".join([logged, json.dumps([a.data for a in audits]), candidates_text])
    assert audits and logged
    for value in (PHONE, PHONE2, text, "SAIR", wamid, "wamid.", MOCK_DISPLAY_NUMBER):
        assert value not in haystack, value
