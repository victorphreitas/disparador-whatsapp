"""M8.6: agenda do app (`smb_app_state_sync`), echoes do app e conflito de mídia.

Banco temporário; tudo fictício.
"""

import logging
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import (
    AuditLog,
    CampaignRecipient,
    Contact,
    ContactAppEntry,
    Message,
    MessageMedia,
    Suppression,
    Template,
    User,
    WaEvent,
)
from app.models.enums import (
    AppContactState,
    MessageDirection,
    MessageOrigin,
    OptInStatus,
    SuppressionReason,
    SuppressionSource,
    UserRole,
    WaEventResult,
)
from app.providers.mock import MOCK_DISPLAY_NUMBER, MOCK_PHONE_NUMBER_ID, meta_envelope
from app.services.contacts import add_suppression
from app.services.echo_review import reproject_review_echoes
from app.services.history_import_runner import ImportRunner
from app.services.templates import sync_templates
from tests.conftest import MakeUser
from tests.integration.test_event_processor import LATER, count, processor, run_all, sent_campaign, store, ts
from tests.integration.test_history_import_runner import document
from tests.integration.test_worker import _Source

PHONE = "5521994440001"
PHONE_NO9 = "552194440001"  # o mesmo celular sem o 9º dígito
T0 = LATER - timedelta(days=2)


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


def sync_env(*items: dict[str, Any], phone_number_id: str = MOCK_PHONE_NUMBER_ID) -> dict[str, Any]:
    envelope = meta_envelope({"state_sync": list(items)})
    change = envelope["entry"][0]["changes"][0]
    change["field"] = "smb_app_state_sync"
    change["value"]["metadata"]["phone_number_id"] = phone_number_id
    return envelope


def contact_item(
    action: str | None = "add",
    *,
    phone: str | None = PHONE,
    name: str = "Cliente Sintético",
    at: datetime = T0,
    kind: str = "contact",
) -> dict[str, Any]:
    contact: dict[str, Any] = {"full_name": name, "first_name": name.split()[0]}
    if phone is not None:
        contact["phone_number"] = phone
    item: dict[str, Any] = {"type": kind, "contact": contact, "metadata": {"timestamp": ts(at)}}
    if action is not None:
        item["action"] = action
    return item


async def deliver(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, *envelopes: Any
) -> None:
    for number, envelope in enumerate(envelopes):
        await store(sessionmaker, envelope, variant=number)
    await run_all(processor(sessionmaker, settings))


async def entry_for(session: AsyncSession, phone: str = PHONE) -> ContactAppEntry | None:
    return await session.scalar(
        select(ContactAppEntry)
        .where(ContactAppEntry.phone_e164 == phone)
        .execution_options(populate_existing=True)
    )


async def last_results(session: AsyncSession) -> list[tuple[WaEventResult, str | None]]:
    rows = await session.execute(select(WaEvent.result, WaEvent.detail).order_by(WaEvent.id))
    return [(result, detail) for result, detail in rows.all()]


# ---------------- 1. agenda do app ----------------


async def test_add_creates_contact_without_consent_and_keeps_app_data_apart(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        await deliver(sessionmaker, settings, sync_env(contact_item()))
    contact = (await db_session.scalars(select(Contact))).one()
    assert contact.phone_e164 == PHONE and contact.opt_in_status is OptInStatus.UNKNOWN
    assert contact.name is None  # o nome do app não vai para o cadastro do Pulso
    entry = await entry_for(db_session)
    assert entry is not None and (entry.state, entry.contact_id, entry.full_name) == (
        AppContactState.PRESENT,
        contact.id,
        "Cliente Sintético",
    )
    assert await count(db_session, Suppression) == 0
    actions = (await db_session.scalars(select(AuditLog.action))).all()
    assert actions == ["contact_app_sync.add"]
    assert PHONE not in caplog.text and "Sintético" not in caplog.text


async def test_existing_manual_contact_is_matched_by_br_variant_and_never_overwritten(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    manual = Contact(
        phone_e164=PHONE, name="Cadastro Manual", attributes={}, opt_in_status=OptInStatus.OPTED_IN
    )
    db_session.add(manual)
    await db_session.commit()
    await deliver(
        sessionmaker,
        settings,
        sync_env(
            contact_item(phone=f"+{PHONE_NO9[:2]} {PHONE_NO9[2:4]} {PHONE_NO9[4:]}", name="Nome do App")
        ),
    )
    assert await count(db_session, Contact) == 1  # sem duplicar
    await db_session.refresh(manual)
    assert (manual.name, manual.opt_in_status) == ("Cadastro Manual", OptInStatus.OPTED_IN)
    entry = await entry_for(db_session)
    assert entry is not None and entry.contact_id == manual.id and entry.full_name == "Nome do App"


async def test_updates_removals_and_readds_follow_the_provider_clock(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await deliver(sessionmaker, settings, sync_env(contact_item(name="Primeiro Nome")))
    await deliver(
        sessionmaker,
        settings,
        sync_env(contact_item(name="Nome Novo", at=T0 + timedelta(hours=1))),
        sync_env(contact_item(name="Nome Velho", at=T0 - timedelta(hours=1))),  # atrasado: ignorado
    )
    entry = await entry_for(db_session)
    assert entry is not None and entry.full_name == "Nome Novo"

    contact = (await db_session.scalars(select(Contact))).one()
    await deliver(sessionmaker, settings, sync_env(contact_item("remove", at=T0 + timedelta(hours=2))))
    entry = await entry_for(db_session)
    assert entry is not None and entry.state is AppContactState.REMOVED and entry.removed_at is not None
    assert await count(db_session, Contact) == 1  # nada apagado
    await db_session.refresh(contact)
    assert contact.opt_in_status is OptInStatus.UNKNOWN

    await deliver(sessionmaker, settings, sync_env(contact_item(at=T0 + timedelta(hours=3), name="Voltou")))
    entry = await entry_for(db_session)
    assert entry is not None and (entry.state, entry.full_name, entry.removed_at) == (
        AppContactState.PRESENT,
        "Voltou",
        None,
    )
    details = [detail for _, detail in await last_results(db_session)]
    assert details.count("state_sync_stale") == 1


@pytest.mark.parametrize("remove_first", [True, False])
async def test_add_and_remove_in_any_order_end_the_same(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    remove_first: bool,
) -> None:
    add = sync_env(contact_item("add", at=T0))
    remove = sync_env(contact_item("remove", at=T0 + timedelta(minutes=5)))
    await deliver(sessionmaker, settings, *((remove, add) if remove_first else (add, remove)))
    entry = await entry_for(db_session)
    assert entry is not None and entry.state is AppContactState.REMOVED
    # Remoção de número desconhecido não cria contato; o add mais antigo, depois, também não.
    assert await count(db_session, Contact) == (0 if remove_first else 1)


async def test_same_second_tie_resolves_to_removed_in_both_orders(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await deliver(sessionmaker, settings, sync_env(contact_item("remove")), sync_env(contact_item("add")))
    await deliver(
        sessionmaker,
        settings,
        sync_env(contact_item("add", phone="5521994440002")),
        sync_env(contact_item("remove", phone="5521994440002")),
    )
    assert {e.state for e in (await db_session.scalars(select(ContactAppEntry))).all()} == {
        AppContactState.REMOVED
    }


async def test_sync_never_touches_consent_or_suppression(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await add_suppression(
        db_session, PHONE, reason=SuppressionReason.OPT_OUT, source=SuppressionSource.KEYWORD
    )
    await db_session.commit()
    await deliver(
        sessionmaker,
        settings,
        sync_env(contact_item("add")),
        sync_env(contact_item("remove", at=T0 + timedelta(minutes=1))),
        sync_env(contact_item("add", at=T0 + timedelta(minutes=2))),
    )
    assert await count(db_session, Suppression, Suppression.phone_e164 == PHONE) == 1
    contact = (await db_session.scalars(select(Contact))).one()
    assert contact.opt_in_status is not OptInStatus.OPTED_IN


async def test_duplicate_items_apply_once(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    same = contact_item()
    await deliver(sessionmaker, settings, sync_env(same), sync_env(same, same))
    assert await count(db_session, WaEvent) == 1 and await count(db_session, ContactAppEntry) == 1
    assert await count(db_session, AuditLog, AuditLog.action == "contact_app_sync.add") == 1


@pytest.mark.parametrize(
    ("envelope", "detail"),
    [
        (sync_env(contact_item(), phone_number_id="OUTRO_NUMERO"), "state_sync_channel_mismatch"),
        (sync_env(contact_item(phone=None)), "state_sync_contact_unidentified"),
        (sync_env(contact_item(phone="12ab")), "state_sync_contact_unidentified"),
        (sync_env(contact_item("edit")), "state_sync_action_unknown"),
        (sync_env(contact_item(None)), "state_sync_action_unknown"),
        (sync_env(contact_item(kind="label")), "state_sync_type_ignored"),
    ],
)
async def test_items_without_proof_change_nothing(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    envelope: dict[str, Any],
    detail: str,
) -> None:
    await deliver(sessionmaker, settings, envelope)
    assert [d for _, d in await last_results(db_session)] == [detail]
    assert await count(db_session, Contact) == 0 and await count(db_session, ContactAppEntry) == 0


async def test_item_without_timestamp_goes_to_review(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    item = contact_item()
    del item["metadata"]
    await deliver(sessionmaker, settings, sync_env(item))
    assert await last_results(db_session) == [(WaEventResult.NEEDS_REVIEW, "state_sync_without_timestamp")]


# ---------------- 2. echoes ----------------


def echo(
    wamid: str,
    *,
    at: datetime = T0,
    to: str | None = PHONE,
    sender: str | None = MOCK_DISPLAY_NUMBER,
    body: str = "Oi, separei para você.",
    kind: str = "text",
    phone_number_id: str = MOCK_PHONE_NUMBER_ID,
) -> dict[str, Any]:
    item: dict[str, Any] = {"id": wamid, "timestamp": ts(at), "type": kind}
    if kind == "text":
        item["text"] = {"body": body}
    if to is not None:
        item["to"] = to
    if sender is not None:
        item["from"] = sender
    envelope = meta_envelope({"message_echoes": [item]})
    change = envelope["entry"][0]["changes"][0]
    change["field"] = "smb_message_echoes"
    change["value"]["metadata"]["phone_number_id"] = phone_number_id
    return envelope


async def message(session: AsyncSession, wamid: str) -> Message | None:
    return await session.scalar(
        select(Message).where(Message.wamid == wamid).execution_options(populate_existing=True)
    )


async def campaign_to_phone(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    make_user: MakeUser,
) -> tuple[Message, CampaignRecipient]:
    await sync_templates(db_session, _Source())
    await db_session.commit()
    oferta = (await db_session.scalars(select(Template).where(Template.name == "oferta_produto"))).one()
    owner: User = await make_user(UserRole.ANALYST)
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta, [PHONE])
    sent = (await db_session.scalars(select(Message).where(Message.direction == MessageDirection.OUT))).one()
    return sent, recipients[PHONE]


async def test_app_echo_is_never_attributed_to_a_campaign(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    make_user: MakeUser,
) -> None:
    _, recipient = await campaign_to_phone(db_session, sessionmaker, settings, make_user)
    await deliver(sessionmaker, settings, echo("wamid.APP.1", at=LATER))
    row = await message(db_session, "wamid.APP.1")
    assert row is not None and (row.origin, row.direction) == (MessageOrigin.APP_ECHO, MessageDirection.OUT)
    assert row.campaign_recipient_id is None and row.candidate_recipient_id is None
    after = await db_session.get(CampaignRecipient, recipient.id, populate_existing=True)
    assert after is not None and (after.replied_at, after.outcome) == (
        recipient.replied_at,
        recipient.outcome,
    )


async def test_echo_of_an_api_message_changes_nothing(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    make_user: MakeUser,
) -> None:
    sent, _ = await campaign_to_phone(db_session, sessionmaker, settings, make_user)
    before = (sent.origin, sent.campaign_recipient_id, sent.status, sent.body, sent.type)
    await deliver(sessionmaker, settings, echo(sent.wamid or "", body="texto diferente"))
    after = await message(db_session, sent.wamid or "")
    assert after is not None and (
        after.origin,
        after.campaign_recipient_id,
        after.status,
        after.body,
        after.type,
    ) == (before)
    assert (await last_results(db_session))[-1] == (WaEventResult.RECORDED, "echo_of_api_message")


async def test_duplicate_or_edited_echo_keeps_the_first_content(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await deliver(sessionmaker, settings, echo("wamid.E.1"), echo("wamid.E.1"))
    assert await count(db_session, WaEvent) == 1  # reentrega idêntica: deduplicada
    # M8.7: edição/revogação sem formato documentado. Mesmo id com outro conteúdo não reescreve a linha nem
    # é descartado: vira evento próprio, em revisão, e a mensagem fica marcada. Tipo novo não cria mensagem.
    await deliver(
        sessionmaker,
        settings,
        echo("wamid.E.1", body="editado"),
        echo("wamid.E.2", kind="revoke", at=T0 + timedelta(minutes=1)),
    )
    first = await message(db_session, "wamid.E.1")
    assert first is not None and first.body == "Oi, separei para você."
    assert first.needs_review and first.review_reason == "echo_content_divergent"
    assert await count(db_session, Message, Message.wamid == "wamid.E.1") == 1
    assert await message(db_session, "wamid.E.2") is None
    assert await last_results(db_session) == [
        (WaEventResult.RECORDED, "app_echo"),
        (WaEventResult.NEEDS_REVIEW, "echo_content_divergent"),
        (WaEventResult.NEEDS_REVIEW, "echo_type_unrecognized"),
    ]
    kept = list(await db_session.scalars(select(WaEvent.data).order_by(WaEvent.id)))
    assert kept[1]["text"] == {"body": "editado"} and kept[2]["type"] == "revoke"  # nada descartado


async def test_old_style_echo_key_redelivery_is_only_recorded(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    """Evento gravado com a chave anterior ao M8.7 (`ec:{id}`): a reentrega idêntica ganha a chave nova, mas
    o conteúdo igual não abre revisão."""
    await deliver(sessionmaker, settings, echo("wamid.E.9"))
    event = (await db_session.scalars(select(WaEvent))).one()
    event.event_key = "ec:wamid.E.9"
    await db_session.commit()
    await store(sessionmaker, echo("wamid.E.9"), variant=1)  # mesmo JSON, outros bytes
    await run_all(processor(sessionmaker, settings))
    assert [detail for _, detail in await last_results(db_session)] == ["app_echo", "echo_duplicate"]
    kept = await message(db_session, "wamid.E.9")
    assert kept is not None and not kept.needs_review


async def test_echoes_in_review_can_be_reprojected(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    """Revisão não é descarte: com o canal configurado depois, o mesmo evento é reaplicado, uma vez só."""
    unconfigured = settings.model_copy(update={"wa_provider": "d360", "d360_phone_number_id": None})
    await deliver(sessionmaker, unconfigured, echo("wamid.E.5"), echo("wamid.E.6", kind="revoke"))
    assert [d for _, d in await last_results(db_session)] == ["echo_channel_unverifiable"] * 2
    assert await message(db_session, "wamid.E.5") is None

    for _ in range(2):  # idempotente
        async with sessionmaker() as session, session.begin():
            counts = await reproject_review_echoes(session, settings)
    assert counts == {"examined": 1, "unparsable": 0, "still_review": 1, "applied": 0}
    assert await last_results(db_session) == [
        (WaEventResult.RECORDED, "app_echo"),
        (WaEventResult.NEEDS_REVIEW, "echo_type_unrecognized"),  # continua à espera do formato
    ]
    assert await count(db_session, Message, Message.wamid == "wamid.E.5") == 1


async def test_echo_before_or_after_history_and_out_of_order(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    later, earlier = T0 + timedelta(hours=2), T0
    await deliver(sessionmaker, settings, echo("wamid.H.1", at=later), echo("wamid.H.0", at=earlier))
    chunk = {
        "metadata": {"phase": 0, "chunk_order": 1, "progress": 100},
        "threads": [
            {
                "id": PHONE,
                "messages": [
                    {"id": "wamid.H.1", "timestamp": ts(later), "type": "text", "text": {"body": "outro"}},
                    {"id": "wamid.H.2", "timestamp": ts(earlier), "type": "text", "text": {"body": "?"}},
                ],
            }
        ],
    }
    report = (await ImportRunner(engine, settings).apply_file(document(chunk))).report
    assert report["technical"]["messages"]["duplicate_live"] == 1  # echo antes do histórico prevalece
    kept = await message(db_session, "wamid.H.1")
    assert kept is not None and (kept.origin, kept.body) == (MessageOrigin.APP_ECHO, "Oi, separei para você.")

    pending = await message(db_session, "wamid.H.2")
    assert pending is not None and pending.direction is MessageDirection.UNKNOWN  # sem prova
    await deliver(sessionmaker, settings, echo("wamid.H.2", at=earlier))  # echo depois do histórico
    promoted = await message(db_session, "wamid.H.2")
    assert promoted is not None and (promoted.origin, promoted.direction) == (
        MessageOrigin.APP_ECHO,
        MessageDirection.OUT,
    )
    from app.models import Conversation

    conversation = (
        await db_session.scalars(select(Conversation).execution_options(populate_existing=True))
    ).one()
    assert conversation.last_message_at == later  # fora de ordem não regride


@pytest.mark.parametrize(
    ("envelope", "detail"),
    [
        (echo("wamid.X.1", to=None), "echo_recipient_unidentified"),
        (echo("wamid.X.2", sender="5521911112222"), "echo_sender_mismatch"),
        (echo("wamid.X.3", sender=None), "echo_sender_unverifiable"),
        (echo("wamid.X.4", phone_number_id="OUTRO_NUMERO"), "echo_channel_mismatch"),
    ],
)
async def test_echo_without_enough_identification_writes_no_message(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    envelope: dict[str, Any],
    detail: str,
) -> None:
    await deliver(sessionmaker, settings, envelope)
    assert await last_results(db_session) == [(WaEventResult.NEEDS_REVIEW, detail)]
    assert await count(db_session, Message) == 0


# ---------------- 3. conflito de mídia ----------------


async def test_divergent_media_ids_with_the_same_priority_go_to_review(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings
) -> None:
    def chunk(media_id: str, order: int) -> dict[str, Any]:
        item = {
            "id": "wamid.C.1",
            "from": PHONE,
            "timestamp": ts(T0),
            "type": "image",
            "image": {"id": media_id, "mime_type": "image/jpeg"},
        }
        return {
            "metadata": {"phase": 0, "chunk_order": order, "progress": 100},
            "threads": [{"id": PHONE, "messages": [item]}],
        }

    await ImportRunner(engine, settings).apply_file(document(chunk("MID-PRIMEIRO", 1)))
    await ImportRunner(engine, settings).apply_file(document(chunk("MID-OUTRO", 2)))
    row = await message(db_session, "wamid.C.1")
    assert row is not None and row.needs_review and row.review_reason == "media_reference_conflict"
    media = await db_session.scalar(select(MessageMedia).where(MessageMedia.message_id == row.id))
    assert media is not None and media.media_id == "MID-PRIMEIRO"  # estado seguro: a primeira fica
    audit = (
        await db_session.scalars(select(AuditLog).where(AuditLog.action == "message_media.conflict"))
    ).one()
    assert "MID" not in str(audit.data)
    # A mesma referência de novo não é conflito.
    await ImportRunner(engine, settings).apply_file(document(chunk("MID-PRIMEIRO", 3)))
    assert await count(db_session, AuditLog, AuditLog.action == "message_media.conflict") == 1
