"""Inbox mínima (B12/F05): GET /conversations e GET /conversations/{id}/messages. Só leitura.

Dados sintéticos (telefones do bloco 98765-41xx). Confere autenticação, paginação, filtros, ordem, prévia e
que nada é alterado (nenhuma mutação, nenhum evento processado).
"""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import Contact, Conversation, Message, WebhookEvent
from app.models.enums import MessageDirection, MessageOrigin, MessageStatus, MessageType, Provider, UserRole
from tests.conftest import MakeUser, auth_headers

NOW = datetime.now(UTC)


async def seed(session: AsyncSession) -> tuple[int, int]:
    """Conversa A (janela aberta, 3 mensagens) e conversa B (janela fechada, 1 mensagem mais antiga)."""
    ana = Contact(phone_e164="5521987654130", name="Ana Teste", attributes={})
    bia = Contact(phone_e164="5521987654131", name="Bia Teste", attributes={})
    session.add_all([ana, bia])
    await session.flush()
    conv_a = Conversation(
        contact_id=ana.id,
        last_message_at=NOW - timedelta(minutes=1),
        last_inbound_at=NOW - timedelta(minutes=5),
        window_expires_at=NOW + timedelta(hours=23),
        unread_count=2,
    )
    conv_b = Conversation(
        contact_id=bia.id,
        last_message_at=NOW - timedelta(days=3),
        last_inbound_at=NOW - timedelta(days=3),
        window_expires_at=NOW - timedelta(days=2),
    )
    session.add_all([conv_a, conv_b])
    await session.flush()

    def msg(
        conv: Conversation, contact: Contact, minutes: int, direction: MessageDirection, body: str
    ) -> Message:
        return Message(
            conversation_id=conv.id,
            contact_id=contact.id,
            direction=direction,
            origin=MessageOrigin.API,
            type=MessageType.TEXT,
            body=body,
            status=MessageStatus.DELIVERED if direction is MessageDirection.OUT else None,
            wa_timestamp=NOW - timedelta(minutes=minutes),
            payload={"bruto": "nunca sai pela API"},
        )

    session.add_all(
        [
            msg(conv_a, ana, 10, MessageDirection.IN, "Oi, quero saber das fotos"),
            msg(conv_a, ana, 5, MessageDirection.IN, "Linha 1\nLinha 2 " + "x" * 200),
            msg(conv_a, ana, 1, MessageDirection.OUT, "Claro! Já te ajudo."),
            msg(conv_b, bia, 60 * 24 * 3, MessageDirection.IN, "Mensagem antiga"),
        ]
    )
    await session.commit()
    return conv_a.id, conv_b.id


async def test_requires_authentication(client: AsyncClient) -> None:
    assert (await client.get("/conversations")).status_code == 401
    assert (await client.get("/conversations/1/messages")).status_code == 401


async def test_lists_conversations_newest_first_with_preview(
    client: AsyncClient, db_session: AsyncSession, make_user: MakeUser, test_settings: Settings
) -> None:
    conv_a, conv_b = await seed(db_session)
    headers = auth_headers(await make_user(UserRole.OPERATOR), test_settings)
    r = await client.get("/conversations", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 2 and [c["id"] for c in body["items"]] == [conv_a, conv_b]
    first = body["items"][0]
    assert first["contact"]["name"] == "Ana Teste" and first["window_open"] is True
    assert first["message_count"] == 3 and first["unread_count"] == 2
    assert (
        first["last_message"]["direction"] == "out"
        and first["last_message"]["preview"] == "Claro! Já te ajudo."
    )
    assert body["items"][1]["window_open"] is False
    assert "payload" not in r.text and "nunca sai" not in r.text


async def test_filters_and_pagination(
    client: AsyncClient, db_session: AsyncSession, make_user: MakeUser, test_settings: Settings
) -> None:
    conv_a, conv_b = await seed(db_session)
    headers = auth_headers(await make_user(UserRole.ANALYST), test_settings)
    open_only = (await client.get("/conversations", params={"window_open": "true"}, headers=headers)).json()
    assert [c["id"] for c in open_only["items"]] == [conv_a]
    closed = (await client.get("/conversations", params={"window_open": "false"}, headers=headers)).json()
    assert [c["id"] for c in closed["items"]] == [conv_b]
    by_name = (await client.get("/conversations", params={"q": "bia"}, headers=headers)).json()
    assert [c["id"] for c in by_name["items"]] == [conv_b]
    by_phone = (await client.get("/conversations", params={"q": "654130"}, headers=headers)).json()
    assert [c["id"] for c in by_phone["items"]] == [conv_a]
    page2 = (await client.get("/conversations", params={"page": 2, "page_size": 1}, headers=headers)).json()
    assert page2["total"] == 2 and [c["id"] for c in page2["items"]] == [conv_b]
    bad = await client.get("/conversations", params={"page_size": 101}, headers=headers)
    assert bad.status_code == 422


async def test_messages_newest_first_paginated_without_payload(
    client: AsyncClient, db_session: AsyncSession, make_user: MakeUser, test_settings: Settings
) -> None:
    conv_a, _ = await seed(db_session)
    headers = auth_headers(await make_user(UserRole.OPERATOR), test_settings)
    r = await client.get(f"/conversations/{conv_a}/messages", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 3 and [m["direction"] for m in body["items"]] == ["out", "in", "in"]
    assert body["items"][0]["status"] == "delivered" and body["items"][1]["body"].startswith(
        "Linha 1\nLinha 2"
    )
    assert "payload" not in body["items"][0] and "nunca sai" not in r.text
    page = (await client.get(f"/conversations/{conv_a}/messages", params={"page": 2, "page_size": 2},
                             headers=headers)).json()  # fmt: skip
    assert [m["body"] for m in page["items"]] == ["Oi, quero saber das fotos"]


async def test_unknown_conversation_is_404(
    client: AsyncClient, db_session: AsyncSession, make_user: MakeUser, test_settings: Settings
) -> None:
    headers = auth_headers(await make_user(UserRole.OPERATOR), test_settings)
    r = await client.get("/conversations/999999/messages", headers=headers)
    assert r.status_code == 404 and r.json()["error"]["code"] == "conversation_not_found"


async def test_reading_changes_nothing(
    client: AsyncClient, db_session: AsyncSession, make_user: MakeUser, test_settings: Settings
) -> None:
    conv_a, _ = await seed(db_session)
    db_session.add(WebhookEvent(body_sha256="a" * 64, provider=Provider.D360, payload={"entry": []}))
    await db_session.commit()
    headers = auth_headers(await make_user(UserRole.OPERATOR), test_settings)
    await client.get("/conversations", headers=headers)
    await client.get(f"/conversations/{conv_a}/messages", headers=headers)
    conversation = await db_session.get(Conversation, conv_a, populate_existing=True)
    assert conversation is not None and conversation.unread_count == 2  # ler não marca como lida
    pending = await db_session.scalar(
        select(func.count()).select_from(WebhookEvent).where(WebhookEvent.processed_at.is_(None))
    )
    assert pending == 1  # a Inbox nunca processa eventos
