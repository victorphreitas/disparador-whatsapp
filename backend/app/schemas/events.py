"""Contratos da investigação de webhooks e dos candidatos a supressão. Nunca expõem payload nem bytes."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import (
    CandidateAutoResolution,
    CandidateRule,
    CandidateStatus,
    QuarantineReason,
    WaEventKind,
    WaEventResult,
)


class EventState(StrEnum):
    PENDING = "pending"
    QUARANTINED = "quarantined"
    DISMISSED = "dismissed"


class WebhookEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    provider: str
    received_at: datetime
    processed_at: datetime | None
    attempts: int
    error: str | None
    next_attempt_at: datetime | None
    quarantined_at: datetime | None
    quarantine_reason: QuarantineReason | None
    quarantine_detail: str | None
    dismissed_at: datetime | None
    # M8.4: o envelope traz sincronização `history` (não é mensagem ao vivo). Os eventos dela aparecem em
    # /admin/history-imports/{id}/events com origem `history_webhook`.
    carries_history: bool = False


class WaEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: WaEventKind
    result: WaEventResult
    detail: str | None
    occurred_at: datetime | None
    campaign_recipient_id: int | None
    rematch_attempts: int


class WebhookEventDetail(WebhookEventOut):
    body_sha256: str
    # Integridade dos bytes guardados (D11): presente, hash confere com o corpo e com o hash do receptor.
    raw_present: bool
    raw_sha256_ok: bool | None
    raw_expires_at: datetime | None
    channel_ok: bool | None
    wa_events: list[WaEventOut]


class Justification(BaseModel):
    reason: str = Field(min_length=10, max_length=2000)


class SuppressionCandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    contact_id: int
    message_id: int | None
    occurred_at: datetime | None
    rule: CandidateRule
    status: CandidateStatus
    decided_by: int | None
    decided_at: datetime | None
    reason: str | None
    # M8.2/M8.3: nulo = pendente ou decisão humana. `already_suppressed` NÃO prova que o contato pediu a saída
    # (pode ser só um bloqueio manual); `direction_out` = a mensagem era do negócio.
    auto_resolution: CandidateAutoResolution | None
    history_import_id: int | None
    created_at: datetime
