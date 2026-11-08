"""Conversa por contato (upsert seguro sob concorrência).

Horários só avançam: evento antigo não atrasa a conversa.
"""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Conversation


async def upsert_conversation(
    session: AsyncSession,
    contact_id: int,
    *,
    last_message_at: datetime | None = None,
    inbound_at: datetime | None = None,
    window_expires_at: datetime | None = None,
    unread_increment: int = 0,
) -> int:
    """Cria a conversa ou avança seus horários (GREATEST). Devolve o id. Não faz commit."""
    stmt = insert(Conversation).values(
        contact_id=contact_id,
        last_message_at=last_message_at,
        last_inbound_at=inbound_at,
        window_expires_at=window_expires_at,
        unread_count=unread_increment,
    )
    table = Conversation.__table__.c
    excluded = stmt.excluded
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[Conversation.contact_id],
            set_={
                "last_message_at": func.greatest(table.last_message_at, excluded.last_message_at),
                "last_inbound_at": func.greatest(table.last_inbound_at, excluded.last_inbound_at),
                "window_expires_at": func.greatest(table.window_expires_at, excluded.window_expires_at),
                "unread_count": table.unread_count + excluded.unread_count,
            },
        )
    )
    conversation_id = await session.scalar(
        select(Conversation.id).where(Conversation.contact_id == contact_id)
    )
    assert conversation_id is not None
    return conversation_id
