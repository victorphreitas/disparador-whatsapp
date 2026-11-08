"""M8.5: mídia histórica como referência ou marcador, sem download. Banco temporário; tudo fictício."""

from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import Message, MessageMedia, Template, User
from app.models.enums import (
    MediaAvailability,
    MediaReason,
    MediaSource,
    MessageDirection,
    MessageOrigin,
    MessageType,
    UserRole,
)
from app.providers.mock import MOCK_DISPLAY_NUMBER, meta_envelope
from app.services.history_import_runner import ImportRunner
from app.services.templates import sync_templates
from scripts.synthetic_history import thread_phone
from tests.conftest import MakeUser
from tests.integration.test_event_processor import LATER, processor, run_all, sent_campaign, store, ts
from tests.integration.test_history_import_runner import document
from tests.integration.test_history_sync import meta_hist
from tests.integration.test_worker import _Source

PHONE = thread_phone(7)
OLD = LATER - timedelta(days=30)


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


def msg(
    wamid: str, kind: str, *, sender: str | None = PHONE, minute: int = 0, **media: Any
) -> dict[str, Any]:
    item: dict[str, Any] = {"id": wamid, "timestamp": ts(OLD + timedelta(minutes=minute)), "type": kind}
    if sender:
        item["from"] = sender
    if media:
        item[kind] = media
    return item


def chunk(*messages: dict[str, Any], order: int = 1, progress: int = 100) -> dict[str, Any]:
    return {
        "metadata": {"phase": 0, "chunk_order": order, "progress": progress},
        "threads": [{"id": PHONE, "messages": list(messages)}],
    }


async def apply(engine: AsyncEngine, settings: Settings, *elements: dict[str, Any]) -> dict[str, Any]:
    result = await ImportRunner(engine, settings, batch_size=3).apply_file(document(*elements))
    assert result.outcome in {"applied", "already_applied"}, result
    return result.report


async def media_of(session: AsyncSession, wamid: str) -> tuple[Message, MessageMedia | None]:
    message = (
        await session.scalars(
            select(Message).where(Message.wamid == wamid).execution_options(populate_existing=True)
        )
    ).one()
    media = await session.scalar(
        select(MessageMedia)
        .where(MessageMedia.message_id == message.id)
        .execution_options(populate_existing=True)
    )
    return message, media


def no_downloads() -> Any:
    """Qualquer HTTP durante o teste falha: prova que nada é baixado."""

    async def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("chamada HTTP proibida no M8.5")

    return patch("httpx.AsyncClient.send", refuse)


# ---------------- tipos, referências e marcadores ----------------


async def test_each_media_shape_is_described_without_inventing_anything(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings
) -> None:
    with no_downloads():
        report = await apply(
            engine,
            settings,
            chunk(
                msg(
                    "wamid.M.ref",
                    "image",
                    id="MID-1",
                    mime_type="image/jpeg",
                    sha256="c2ludGV0aWNv",
                    caption="Foto",
                ),
                msg("wamid.M.ph", "media_placeholder", minute=1),
                msg("wamid.M.noid", "audio", minute=2, mime_type="audio/ogg"),
                msg("wamid.M.poll", "poll_v9", minute=3),
                msg("wamid.M.doc", "document", minute=4, id="MID-2", filename="catalogo.pdf"),
                msg("wamid.M.anon", "media_placeholder", sender=None, minute=5),
            ),
        )
    ref_msg, ref = await media_of(db_session, "wamid.M.ref")
    assert (ref_msg.type, ref_msg.body, ref_msg.status) == (MessageType.IMAGE, "Foto", None)
    assert ref is not None and (ref.availability, ref.kind, ref.media_id, ref.mime_type, ref.reason) == (
        MediaAvailability.REFERENCED,
        "image",
        "MID-1",
        "image/jpeg",
        None,
    )
    assert ref.source is MediaSource.HISTORY_FILE

    ph_msg, ph = await media_of(db_session, "wamid.M.ph")
    assert (ph_msg.type, ph_msg.body) == (MessageType.MEDIA_PLACEHOLDER, None)  # nada de legenda inventada
    assert ph is not None and (ph.availability, ph.reason, ph.kind, ph.media_id, ph.mime_type) == (
        MediaAvailability.UNAVAILABLE,
        MediaReason.PLACEHOLDER,
        None,
        None,
        None,
    )
    noid_msg, noid = await media_of(db_session, "wamid.M.noid")
    assert noid_msg.type is MessageType.AUDIO
    assert noid is not None and (noid.availability, noid.reason, noid.mime_type) == (
        MediaAvailability.UNAVAILABLE,
        MediaReason.NO_MEDIA_ID,
        None,  # sem identificador, nenhum detalhe é guardado
    )
    poll_msg, poll = await media_of(db_session, "wamid.M.poll")
    assert poll_msg.type is MessageType.UNKNOWN
    assert poll is not None and (poll.availability, poll.kind) == (MediaAvailability.UNKNOWN, "poll_v9")
    _, doc = await media_of(db_session, "wamid.M.doc")
    assert doc is not None and doc.filename == "catalogo.pdf"

    anon_msg, anon = await media_of(db_session, "wamid.M.anon")
    assert anon_msg.direction is MessageDirection.UNKNOWN and anon_msg.needs_review  # direção não presumida
    assert anon is not None and anon.reason is MediaReason.PLACEHOLDER

    assert report["media"] == {
        "referenced": 2,
        "unavailable_placeholder": 2,
        "unavailable_no_media_id": 1,
        "unknown_type": 1,
    }
    assert report["file"]["media"] == report["media"]  # a verificação offline já dizia o mesmo
    assert "MID-1" not in str(report) and "catalogo" not in str(report)


# ---------------- idempotência e ordem ----------------


@pytest.mark.parametrize("reference_first", [False, True])
async def test_placeholder_and_reference_reach_the_same_state_in_any_order(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings, reference_first: bool
) -> None:
    placeholder = chunk(msg("wamid.O.1", "media_placeholder"), order=1, progress=40)
    reference = chunk(msg("wamid.O.1", "image", id="MID-7", caption="Vitrine"), order=2, progress=100)
    first, second = (reference, placeholder) if reference_first else (placeholder, reference)
    with no_downloads():
        await apply(engine, settings, first)
        report = await apply(engine, settings, second)  # outro arquivo: o evento `hi:` já existe
        await apply(engine, settings, second)  # o mesmo arquivo de novo: nada muda
    assert report["technical"]["messages"]["duplicate_import"] == 1
    message, media = await media_of(db_session, "wamid.O.1")
    assert (message.type, message.body, message.origin) == (
        MessageType.IMAGE,
        "Vitrine",
        MessageOrigin.HISTORY,
    )
    assert media is not None and (media.availability, media.media_id) == (
        MediaAvailability.REFERENCED,
        "MID-7",
    )
    assert (
        await db_session.scalar(select(MessageMedia.id).where(MessageMedia.message_id != message.id)) is None
    )


async def test_duplicates_and_out_of_order_chunks_keep_one_description(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings
) -> None:
    await apply(
        engine,
        settings,
        chunk(msg("wamid.D.1", "image", id="MID-A"), order=3),
        chunk(msg("wamid.D.1", "image", id="MID-B"), order=1, progress=20),  # outro id para o mesmo wamid
        chunk(msg("wamid.D.1", "media_placeholder"), order=2, progress=60),
    )
    _, media = await media_of(db_session, "wamid.D.1")
    assert media is not None and media.media_id == "MID-A"  # o primeiro identificador gravado não troca
    assert len((await db_session.scalars(select(MessageMedia))).all()) == 1


# ---------------- histórico × ao vivo × echo ----------------


def live_image(wamid: str, media_id: str, at: Any = LATER) -> dict[str, Any]:
    message = {"from": PHONE, "id": wamid, "timestamp": ts(at), "type": "image", "image": {"id": media_id}}
    contact = {"profile": {"name": "Contato Sintético"}, "wa_id": PHONE}
    return meta_envelope({"contacts": [contact], "messages": [message]})


def echo_image(wamid: str, media_id: str) -> dict[str, Any]:
    envelope = meta_envelope(
        {
            "message_echoes": [
                {
                    "from": MOCK_DISPLAY_NUMBER,
                    "to": PHONE,
                    "id": wamid,
                    "timestamp": ts(OLD),
                    "type": "image",
                    "image": {"id": media_id, "caption": "Catálogo"},
                }
            ]
        }
    )
    envelope["entry"][0]["changes"][0]["field"] = "smb_message_echoes"
    return envelope


async def test_live_first_then_history_changes_nothing(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    await store(sessionmaker, live_image("wamid.L.1", "MID-LIVE"))
    await run_all(processor(sessionmaker, settings))
    before_message, before = await media_of(db_session, "wamid.L.1")
    assert before is not None and before.source is MediaSource.LIVE_WEBHOOK
    report = await apply(engine, settings, chunk(msg("wamid.L.1", "media_placeholder")))
    assert report["technical"]["messages"]["duplicate_live"] == 1
    message, media = await media_of(db_session, "wamid.L.1")
    assert media is not None and (media.availability, media.media_id, media.source) == (
        MediaAvailability.REFERENCED,
        "MID-LIVE",
        MediaSource.LIVE_WEBHOOK,
    )
    assert (message.type, message.origin, message.status) == (
        before_message.type,
        before_message.origin,
        before_message.status,
    )


async def test_history_placeholder_then_live_or_echo_takes_the_live_reference(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    await apply(
        engine,
        settings,
        chunk(
            msg("wamid.P.in", "media_placeholder"),
            msg("wamid.P.out", "media_placeholder", sender=None, minute=1),
        ),
    )
    await store(sessionmaker, live_image("wamid.P.in", "MID-IN"))
    await store(sessionmaker, echo_image("wamid.P.out", "MID-OUT"))
    await run_all(processor(sessionmaker, settings))

    incoming, media_in = await media_of(db_session, "wamid.P.in")
    assert incoming.origin is MessageOrigin.API and incoming.direction is MessageDirection.IN
    assert media_in is not None and (media_in.media_id, media_in.source) == (
        "MID-IN",
        MediaSource.LIVE_WEBHOOK,
    )
    outgoing, media_out = await media_of(db_session, "wamid.P.out")
    assert outgoing.direction is MessageDirection.OUT  # o echo é a prova da direção
    assert media_out is not None and (media_out.media_id, media_out.source) == (
        "MID-OUT",
        MediaSource.APP_ECHO,
    )

    # Histórico chegando de novo depois do ao vivo: não rebaixa nem troca nada.
    await apply(engine, settings, chunk(msg("wamid.P.in", "media_placeholder"), order=9))
    _, again = await media_of(db_session, "wamid.P.in")
    assert again is not None and (again.media_id, again.source) == ("MID-IN", MediaSource.LIVE_WEBHOOK)


async def test_history_webhook_reference_is_tagged_and_never_downloaded(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    with no_downloads():
        await apply(engine, settings, chunk(msg("wamid.W.1", "media_placeholder")))
        await store(
            sessionmaker,
            meta_hist(
                {
                    **chunk(msg("wamid.W.1", "video", id="MID-W")),
                    "metadata": {"phase": 0, "chunk_order": 2, "progress": 100},
                }
            ),
        )
        await run_all(processor(sessionmaker, settings))
    message, media = await media_of(db_session, "wamid.W.1")
    assert message.type is MessageType.VIDEO
    assert media is not None and (media.media_id, media.source) == ("MID-W", MediaSource.HISTORY_WEBHOOK)


async def test_history_never_touches_the_status_of_a_sent_message(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    make_user: MakeUser,
) -> None:
    await sync_templates(db_session, _Source())
    await db_session.commit()
    oferta = (await db_session.scalars(select(Template).where(Template.name == "oferta_produto"))).one()
    owner: User = await make_user(UserRole.ANALYST)
    await sent_campaign(db_session, sessionmaker, settings, owner, oferta, [PHONE])
    sent = (await db_session.scalars(select(Message).where(Message.direction == MessageDirection.OUT))).one()
    before = (sent.status, sent.type, sent.body, sent.origin)
    await apply(
        engine, settings, chunk(msg(sent.wamid or "", "media_placeholder", sender=MOCK_DISPLAY_NUMBER))
    )
    message, media = await media_of(db_session, sent.wamid or "")
    assert (message.status, message.type, message.body, message.origin) == before
    assert media is None  # o histórico não descreve mídia de mensagem ao vivo
