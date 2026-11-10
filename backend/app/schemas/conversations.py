"""Inbox mínima (B12/F05): conversas e mensagens já persistidas, só leitura."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import HistoryMessageStatus, MessageDirection, MessageOrigin, MessageStatus, MessageType


class ConversationContact(BaseModel):
    id: int
    name: str | None
    phone_e164: str


class LastMessage(BaseModel):
    direction: MessageDirection
    type: MessageType
    preview: str | None
    wa_timestamp: datetime | None


class ConversationOut(BaseModel):
    id: int
    contact: ConversationContact
    last_message_at: datetime | None
    last_inbound_at: datetime | None
    window_expires_at: datetime | None
    window_open: bool
    unread_count: int
    message_count: int
    last_message: LastMessage | None


class ConversationPage(BaseModel):
    items: list[ConversationOut]
    total: int
    page: int
    page_size: int


class MessageOut(BaseModel):
    """Sem payload bruto nem dados do envelope: só o que a Inbox mostra."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    direction: MessageDirection
    origin: MessageOrigin
    type: MessageType
    body: str | None
    status: MessageStatus | None
    history_status: HistoryMessageStatus | None
    wa_timestamp: datetime | None
    created_at: datetime
    needs_review: bool


class MessagePage(BaseModel):
    """Mais recentes primeiro (page=1 = as últimas); a tela reordena para leitura."""

    conversation_id: int
    items: list[MessageOut]
    total: int
    page: int
    page_size: int
