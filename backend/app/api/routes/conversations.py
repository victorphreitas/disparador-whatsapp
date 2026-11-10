"""Inbox mínima (B12/F05): lista de conversas e mensagens de uma conversa. Só leitura.

Nenhuma mutação: não marca como lida, não processa eventos e não envia nada. Qualquer usuário autenticado lê.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import aliased

from app.api.deps import CurrentUser, SessionDep
from app.core.errors import AppError
from app.models import Contact, Conversation, Message
from app.schemas.conversations import (
    ConversationContact,
    ConversationOut,
    ConversationPage,
    LastMessage,
    MessageOut,
    MessagePage,
)

router = APIRouter(tags=["conversations"])

PageQuery = Annotated[int, Query(ge=1)]
PageSizeQuery = Annotated[int, Query(ge=1, le=100)]
PREVIEW_CHARS = 140


def _preview(body: str | None) -> str | None:
    if body is None:
        return None
    flat = " ".join(body.split())
    return flat if len(flat) <= PREVIEW_CHARS else flat[: PREVIEW_CHARS - 1] + "…"


@router.get("/conversations", response_model=ConversationPage)
async def list_conversations(
    _user: CurrentUser,
    session: SessionDep,
    q: str | None = None,
    window_open: bool | None = None,
    page: PageQuery = 1,
    page_size: PageSizeQuery = 30,
) -> ConversationPage:
    now = datetime.now(UTC)
    filters: list[ColumnElement[bool]] = []
    if q and q.strip():
        term = q.strip()
        digits = "".join(ch for ch in term if ch.isdigit())
        conditions: list[ColumnElement[bool]] = [Contact.name.ilike(f"%{term}%")]
        if digits:
            conditions.append(Contact.phone_e164.contains(digits))
        filters.append(or_(*conditions))
    if window_open is not None:
        is_open = Conversation.window_expires_at > now
        filters.append(is_open if window_open else or_(Conversation.window_expires_at.is_(None), ~is_open))

    base = select(Conversation).join(Contact, Contact.id == Conversation.contact_id).where(*filters)
    total = await session.scalar(select(func.count()).select_from(base.subquery())) or 0

    last = aliased(Message)
    latest_id = (
        select(last.id)
        .where(last.conversation_id == Conversation.id)
        .order_by(last.wa_timestamp.desc().nulls_last(), last.id.desc())
        .limit(1)
        .correlate(Conversation)
        .scalar_subquery()
    )
    count = (
        select(func.count(last.id)).where(last.conversation_id == Conversation.id).correlate(Conversation)
    ).scalar_subquery()
    rows = (
        await session.execute(
            select(Conversation, Contact, Message, count.label("message_count"))
            .join(Contact, Contact.id == Conversation.contact_id)
            .outerjoin(Message, Message.id == latest_id)
            .where(*filters)
            .order_by(Conversation.last_message_at.desc().nulls_last(), Conversation.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    items = [
        ConversationOut(
            id=conversation.id,
            contact=ConversationContact(id=contact.id, name=contact.name, phone_e164=contact.phone_e164),
            last_message_at=conversation.last_message_at,
            last_inbound_at=conversation.last_inbound_at,
            window_expires_at=conversation.window_expires_at,
            window_open=bool(conversation.window_expires_at and conversation.window_expires_at > now),
            unread_count=conversation.unread_count,
            message_count=int(message_count or 0),
            last_message=(
                LastMessage(
                    direction=message.direction,
                    type=message.type,
                    preview=_preview(message.body),
                    wa_timestamp=message.wa_timestamp,
                )
                if message is not None
                else None
            ),
        )
        for conversation, contact, message, message_count in rows
    ]
    return ConversationPage(items=items, total=total, page=page, page_size=page_size)


@router.get("/conversations/{conversation_id}/messages", response_model=MessagePage)
async def list_messages(
    conversation_id: int,
    _user: CurrentUser,
    session: SessionDep,
    page: PageQuery = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> MessagePage:
    if await session.get(Conversation, conversation_id) is None:
        raise AppError("conversation_not_found", "Conversa não encontrada.", status_code=404)
    where = Message.conversation_id == conversation_id
    total = await session.scalar(select(func.count()).select_from(Message).where(where)) or 0
    messages = await session.scalars(
        select(Message)
        .where(where)
        .order_by(Message.wa_timestamp.desc().nulls_last(), Message.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return MessagePage(
        conversation_id=conversation_id,
        items=[MessageOut.model_validate(m) for m in messages],
        total=total,
        page=page,
        page_size=page_size,
    )
