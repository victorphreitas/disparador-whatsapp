from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin, str_enum
from app.models.enums import MessageDirection, MessageOrigin, MessageStatus, MessageType


class Conversation(IdMixin, TimestampMixin, Base):
    """Um número de negócio = uma conversa por contato."""

    __tablename__ = "conversations"
    __table_args__ = (CheckConstraint("unread_count >= 0", name="unread_count_non_negative"),)

    contact_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("contacts.id", ondelete="CASCADE"), unique=True
    )
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Janela de atendimento de 24h: texto livre só antes deste instante.
    window_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    unread_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    assigned_user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )

    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", lazy="raise", passive_deletes=True
    )


class Message(IdMixin, TimestampMixin, Base):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_conversation_id_wa_timestamp", "conversation_id", "wa_timestamp"),)

    wamid: Mapped[str | None] = mapped_column(String(255), unique=True)
    conversation_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("conversations.id", ondelete="CASCADE")
    )
    contact_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("contacts.id", ondelete="CASCADE"))
    campaign_recipient_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("campaign_recipients.id", ondelete="SET NULL"), index=True
    )
    direction: Mapped[MessageDirection] = mapped_column(str_enum(MessageDirection, "direction"))
    origin: Mapped[MessageOrigin] = mapped_column(str_enum(MessageOrigin, "origin"))
    type: Mapped[MessageType] = mapped_column(
        str_enum(MessageType, "type"), default=MessageType.UNKNOWN, server_default=MessageType.UNKNOWN.value
    )
    body: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[MessageStatus | None] = mapped_column(str_enum(MessageStatus, "status"))
    status_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    wa_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    conversation: Mapped[Conversation] = relationship(back_populates="messages", lazy="raise")
