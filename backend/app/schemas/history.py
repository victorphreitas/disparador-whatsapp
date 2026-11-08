"""Contratos administrativos do histórico (M8.4). Somente leitura e somente admin.

Nunca expõem texto, telefone, nome, wamid completo, payload ou bytes: só ids internos, códigos, contagens,
datas e uma referência curta e irreversível do wamid (`h:` + 12 hex do SHA-256), útil para comparar
dois eventos sem revelar o identificador.
"""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from app.models.enums import (
    HistoryImportStatus,
    HistoryProviderStatus,
    HistorySource,
    WaEventKind,
    WaEventResult,
)


class HistoryEventOrigin(StrEnum):
    """De onde veio o evento histórico. Nenhum dos dois é um webhook AO VIVO."""

    HISTORY_FILE = "history_file"  # arquivo importado (chunk do arquivo)
    HISTORY_WEBHOOK = "history_webhook"  # evento `history` entregue por webhook (sincronização)


class HistoryImportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: HistorySource
    status: HistoryImportStatus
    provider_status: HistoryProviderStatus
    error_code: str | None
    chunk_count: int | None
    message_count: int | None
    progress_max: int | None
    file_sha256: str | None
    file_bytes: int | None
    onboarded_at: datetime | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class TechnicalMessages(BaseModel):
    """Partição exata: received = new + duplicate_live + duplicate_import + invalid + unprocessed."""

    received: int
    processed: int
    new: int
    duplicate_live: int
    duplicate_import: int
    invalid: int
    unprocessed: int


class OfNew(BaseModel):
    """Subconjuntos de `new`: não somam com a partição e podem se sobrepor."""

    direction_unknown: int
    needs_review: int
    direction_unknown_now: int


class OfDuplicateLive(BaseModel):
    needs_review: int


class TechnicalChunks(BaseModel):
    registered: int
    applied: int
    invalid: int
    pending: int
    partially_applied: int


class Checkpoint(BaseModel):
    chunk_ordinal: int
    item_offset: int
    item_count: int


class FailureEntry(BaseModel):
    at: datetime
    code: str | None


class Failures(BaseModel):
    count: int
    history: list[FailureEntry]


class Verification(BaseModel):
    new_events: int
    new_message_rows: int
    duplicate_live_events: int
    invalid_events: int
    consistent: bool


class TechnicalCompleteness(BaseModel):
    state: str  # complete | in_progress | failed | aborted | inconsistent
    complete: bool
    content: str  # messages | no_messages | no_chunks
    messages: TechnicalMessages
    of_new: OfNew
    of_duplicate_live: OfDuplicateLive
    chunks: TechnicalChunks
    checkpoint: Checkpoint | None
    failures: Failures
    verification: Verification


class PhaseReport(BaseModel):
    chunks: int
    chunk_orders: list[int]
    without_order: int
    gaps_suspected: list[int]
    order_conflicts: list[int]


class ProviderCompleteness(BaseModel):
    state: HistoryProviderStatus
    final: bool
    chunks: int
    chunks_with_messages: int
    progress_max: int | None
    progress_100_seen: bool
    declined_chunks: int
    provider_errors: int
    phases: dict[str, PhaseReport]
    chunks_without_phase: int
    phases_without_chunks: list[int]
    alerts: list[str]


class MediaCounts(BaseModel):
    """M8.5: mídias das mensagens NOVAS da importação, pela descrição gravada (nunca há download)."""

    referenced: int
    unavailable_placeholder: int
    unavailable_no_media_id: int
    unknown_type: int


class OptOutCandidates(BaseModel):
    pending: int
    confirmed_by_person: int
    dismissed_by_person: int
    auto_already_suppressed: int
    auto_direction_out: int


class ContactBlocks(BaseModel):
    touched: int
    blocks: dict[str, int]


class HistoryImportReport(BaseModel):
    import_id: int
    source: HistorySource
    status: HistoryImportStatus
    error_code: str | None
    file_sha256: str | None
    onboarded_at: datetime | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    technical: TechnicalCompleteness
    provider: ProviderCompleteness
    provider_status: HistoryProviderStatus
    media: MediaCounts
    opt_out_candidates: OptOutCandidates
    contacts: ContactBlocks
    excluded_by_design: list[str]


class HistoryEventOut(BaseModel):
    id: int
    origin: HistoryEventOrigin
    import_id: int
    chunk_id: int | None
    chunk_ordinal: int | None
    webhook_event_id: int | None  # só origem `history_webhook`
    kind: WaEventKind
    result: WaEventResult
    category: str | None  # new | duplicate_live | invalid (itens repetidos não geram evento)
    detail: str | None
    occurred_at: datetime | None
    recorded_at: datetime
    message_id: int | None
    wamid_ref: str | None


# ---------------- M8.7: reconciliação por conversa (HS5) ----------------


class ReconciliationProvider(BaseModel):
    scope: str  # sempre "import": o provedor não informa completude por conversa
    state: str
    final: bool


class ReconciliationTechnical(BaseModel):
    consistent: bool
    problems: list[str]


class ReconciliationFile(BaseModel):
    items: int
    valid: int
    invalid: int
    repeated_in_file: int
    first_at: datetime | None
    last_at: datetime | None


class ReconciliationRows(BaseModel):
    found: int
    missing: int
    by_origin: dict[str, int]
    imported_here: int
    from_other_import: int
    overlap_with_live: int
    direction_unknown: int
    needs_review: dict[str, int]


class ReconciliationBoundary(BaseModel):
    first_live_after_at: datetime | None
    gap_seconds: int | None


class ConversationReconciliation(BaseModel):
    thread_ref: str
    contact_id: int | None
    conversation_id: int | None
    assessment: str  # complete_by_evidence | not_proven | inconsistent
    technical: ReconciliationTechnical
    unprovable: list[str]
    file: ReconciliationFile
    rows: ReconciliationRows
    media: MediaCounts
    boundary: ReconciliationBoundary


class ReconciliationSummary(BaseModel):
    conversations: int
    assessment: dict[str, int]
    technical_consistent: int
    unprovable: dict[str, int]
    messages: dict[str, int]
    rows_missing: int


class HistoryReconciliation(BaseModel):
    import_id: int
    status: HistoryImportStatus
    source: str  # file (bytes guardados) | events (sem bytes)
    provider: ReconciliationProvider
    summary: ReconciliationSummary
    total: int  # conversas que passaram no filtro (antes da paginação)
    conversations: list[ConversationReconciliation]
