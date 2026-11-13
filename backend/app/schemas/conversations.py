"""Inbox (B12/F05): conversas e mensagens já persistidas, e a revisão da atribuição de respostas."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    AttributionSource,
    Correlation,
    HistoryMessageStatus,
    MessageDirection,
    MessageOrigin,
    MessageStatus,
    MessageType,
)

# Como a Inbox mostra a atribuição (derivado de correlation e do tipo):
# - confirmed: citação ou botão comprovados; reaction: reação ao wamid da campanha;
# - confirmed_by_user: um usuário confirmou; rejected: um usuário rejeitou;
# - inferred: possível resposta (janela curta, candidata única); possible: só a janela longa;
# - ambiguous: mais de uma candidata ou outra mensagem nossa no meio; conflict: evidências contraditórias.
#   Ambas aguardam revisão.
AttributionState = Literal[
    "confirmed", "reaction", "confirmed_by_user", "inferred", "ambiguous", "possible", "conflict", "rejected"
]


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


class AttributionCampaign(BaseModel):
    campaign_recipient_id: int
    campaign_id: int
    campaign_name: str
    sent_at: datetime | None


class MessageAttribution(BaseModel):
    state: AttributionState
    source: AttributionSource | None
    # Campanha atribuída (confirmed, reaction, confirmed_by_user) ou sugerida (inferred, possible).
    campaign: AttributionCampaign | None
    # Candidatas para o usuário escolher (ambiguous) ou conferir (inferred, possible).
    candidates: list[AttributionCampaign]
    reviewable: bool
    reviewed_at: datetime | None


class MessageOut(BaseModel):
    """Sem payload bruto nem dados do envelope: só o que a Inbox mostra."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    direction: MessageDirection
    origin: MessageOrigin
    type: MessageType
    body: str | None  # reação: o emoji (nulo = reação removida)
    status: MessageStatus | None
    history_status: HistoryMessageStatus | None
    wa_timestamp: datetime | None
    created_at: datetime
    needs_review: bool
    correlation: Correlation | None = None
    attribution: MessageAttribution | None = None


class AttributionReviewIn(BaseModel):
    decision: Literal["confirm", "reject"]
    # Obrigatória para confirmar uma resposta ambígua (a escolhida entre as candidatas).
    campaign_recipient_id: int | None = Field(default=None, ge=1)
    reason: str | None = Field(default=None, max_length=500)


class MessagePage(BaseModel):
    """Mais recentes primeiro (page=1 = as últimas); a tela reordena para leitura."""

    conversation_id: int
    items: list[MessageOut]
    total: int
    page: int
    page_size: int
