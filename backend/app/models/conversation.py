from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin, str_enum
from app.models.enums import (
    AttributionSource,
    Correlation,
    HistoryMessageStatus,
    MessageDirection,
    MessageOrigin,
    MessageStatus,
    MessageType,
)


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
    __table_args__ = (
        Index("ix_messages_conversation_id_wa_timestamp", "conversation_id", "wa_timestamp"),
        Index("ix_messages_contact_id_wa_timestamp", "contact_id", "wa_timestamp"),
        Index("ix_messages_needs_review", "id", postgresql_where=text("needs_review")),
        Index("ix_messages_candidate_recipient_id", "candidate_recipient_id"),
    )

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
    # --- M2: correlação de mensagens recebidas (D13/D15) ---
    context_wamid: Mapped[str | None] = mapped_column(String(255))
    correlation: Mapped[Correlation | None] = mapped_column(str_enum(Correlation, "correlation"))
    # Correlação fraca: só a candidata, fora do funil (campaign_recipient_id fica nulo).
    candidate_recipient_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("campaign_recipients.id", ondelete="SET NULL")
    )
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    review_reason: Mapped[str | None] = mapped_column(String(64))
    # --- Atribuição de respostas (revisão da D15, 13/11/2026) ---
    # Origem da atribuição; a confiança fica em `correlation`. Inferida/fraca: candidata em
    # candidate_recipient_id. Ambígua: as candidatas em candidate_recipient_ids (para o usuário escolher).
    # Reação: `body` guarda o emoji (nulo = reação removida) e `context_wamid` o reaction.message_id.
    attribution_source: Mapped[AttributionSource | None] = mapped_column(
        str_enum(AttributionSource, "attribution_source")
    )
    candidate_recipient_ids: Mapped[list[int] | None] = mapped_column(ARRAY(BigInteger))
    attribution_reviewed_by_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    attribution_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    wa_event_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("wa_events.id", ondelete="SET NULL")
    )
    # --- M8.1: histórico da coexistência ---
    # Último status conhecido no app (history_context.status). Separado de `status`: nunca o rebaixa nem o
    # substitui (regra 6). Continua na linha se ela for promovida por um evento ao vivo.
    history_status: Mapped[HistoryMessageStatus | None] = mapped_column(
        str_enum(HistoryMessageStatus, "history_status")
    )
    history_import_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("history_imports.id", ondelete="SET NULL"), index=True
    )
    # Mensagens de saída: cópia do snapshot da tentativa que gerou ESTE wamid. Imutável (trigger no banco).
    send_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    conversation: Mapped[Conversation] = relationship(back_populates="messages", lazy="raise")
