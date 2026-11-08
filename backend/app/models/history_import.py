"""Metadados da importação do histórico da coexistência (M8.1).

Sem conteúdo de conversa fora dos bytes originais.

- `history_imports`: identidade da importação e do canal de origem, status técnico × status do provedor.
- `history_import_chunks`: fases, chunks e checkpoints. A FK composta (import_id, channel_id) garante no
  BANCO que um chunk só entra numa importação do mesmo canal: nada de histórico associado em silêncio ao
  canal errado.
- `history_import_raw`: bytes originais do arquivo; o CHECK prova que o SHA-256 é o do corpo, e a FK composta
  (import_id, sha256) prova que é o mesmo SHA declarado na importação.

Idempotência: arquivo (canal + SHA do arquivo), chunk (importação + SHA do chunk canônico) e mensagem
(`wa_events.event_key` e `messages.wamid`). Retomada: o primeiro chunk `pending` por `ordinal`, a partir de
`item_offset`.
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin, str_enum
from app.models.enums import (
    HistoryChunkStatus,
    HistoryImportStatus,
    HistoryProviderStatus,
    HistorySource,
    Provider,
)

SHA256_HEX = "~ '^[0-9a-f]{64}$'"


class HistoryImport(IdMixin, TimestampMixin, Base):
    __tablename__ = "history_imports"
    __table_args__ = (
        # Alvos das FKs compostas (chunks e bytes).
        UniqueConstraint("id", "channel_id"),
        UniqueConstraint("id", "file_sha256"),
        # Nível 1 da idempotência: o mesmo arquivo no mesmo canal é a mesma importação.
        UniqueConstraint("channel_id", "file_sha256"),
        # Uma aplicação por canal de cada vez (a interrompida continua 'applying' até ser retomada ou
        # abortada).
        Index(
            "uq_history_imports_channel_id_applying",
            "channel_id",
            unique=True,
            postgresql_where=text("status = 'applying'"),
        ),
        CheckConstraint(f"file_sha256 IS NULL OR file_sha256 {SHA256_HEX}", name="file_sha256_hex"),
        # Arquivo ⇔ fonte de arquivo; webhook não tem arquivo.
        CheckConstraint("(source = 'webhook') = (file_sha256 IS NULL)", name="file_iff_not_webhook"),
        CheckConstraint("(file_sha256 IS NULL) = (file_bytes IS NULL)", name="file_bytes_with_file"),
        CheckConstraint("file_bytes IS NULL OR file_bytes >= 0", name="file_bytes_non_negative"),
        CheckConstraint("progress_max IS NULL OR progress_max BETWEEN 0 AND 100", name="progress_max_range"),
        CheckConstraint(
            "(chunk_count IS NULL OR chunk_count >= 0) AND (message_count IS NULL OR message_count >= 0)",
            name="counts_non_negative",
        ),
        CheckConstraint(
            "(finished_at IS NOT NULL) = (status IN ('applied', 'reconciled', 'aborted'))",
            name="finished_iff_terminal",
        ),
        CheckConstraint("status <> 'failed' OR error_code IS NOT NULL", name="failed_has_code"),
    )

    source: Mapped[HistorySource] = mapped_column(str_enum(HistorySource, "source"))
    # Canal de origem: o número (phone_number_id) e a WABA do envelope/arquivo, conferidos contra a config.
    channel_provider: Mapped[Provider] = mapped_column(str_enum(Provider, "channel_provider"))
    channel_id: Mapped[str] = mapped_column(String(64))
    channel_waba_id: Mapped[str | None] = mapped_column(String(64))
    # Número do NEGÓCIO (display_phone_number), usado para provar a direção. Não é dado de cliente.
    channel_display_number: Mapped[str | None] = mapped_column(String(20))
    onboarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # T0, informado e auditado
    file_sha256: Mapped[str | None] = mapped_column(String(64))
    file_bytes: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[HistoryImportStatus] = mapped_column(
        str_enum(HistoryImportStatus, "status"),
        default=HistoryImportStatus.RECEIVED,
        server_default=HistoryImportStatus.RECEIVED.value,
    )
    provider_status: Mapped[HistoryProviderStatus] = mapped_column(
        str_enum(HistoryProviderStatus, "provider_status"),
        default=HistoryProviderStatus.UNKNOWN,
        server_default=HistoryProviderStatus.UNKNOWN.value,
    )
    progress_max: Mapped[int | None] = mapped_column(Integer)
    chunk_count: Mapped[int | None] = mapped_column(Integer)  # fixado na validação
    message_count: Mapped[int | None] = mapped_column(Integer)  # fixado na validação
    # Código curto (ex.: channel_mismatch). Nunca um valor recebido.
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HistoryImportChunk(IdMixin, TimestampMixin, Base):
    __tablename__ = "history_import_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["import_id", "channel_id"],
            ["history_imports.id", "history_imports.channel_id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("import_id", "ordinal"),
        # Nível 2 da idempotência: o mesmo chunk canônico (reentrega, outro lote) entra uma vez.
        UniqueConstraint("import_id", "sha256"),
        Index(
            "ix_history_import_chunks_pending",
            "import_id",
            "ordinal",
            postgresql_where=text("status = 'pending'"),
        ),
        CheckConstraint(f"sha256 {SHA256_HEX}", name="sha256_hex"),
        CheckConstraint("ordinal >= 0", name="ordinal_non_negative"),
        CheckConstraint("phase IS NULL OR phase >= 0", name="phase_non_negative"),
        CheckConstraint("chunk_order IS NULL OR chunk_order >= 0", name="chunk_order_non_negative"),
        CheckConstraint("progress IS NULL OR progress BETWEEN 0 AND 100", name="progress_range"),
        CheckConstraint("item_offset >= 0 AND item_offset <= item_count", name="offset_within_items"),
        # Checkpoint: cada item processado está em exatamente uma categoria.
        CheckConstraint(
            "new_count >= 0 AND duplicate_live_count >= 0 AND duplicate_import_count >= 0"
            " AND invalid_count >= 0"
            " AND new_count + duplicate_live_count + duplicate_import_count + invalid_count = item_offset",
            name="counts_add_up",
        ),
        CheckConstraint(
            "unknown_direction_count >= 0 AND unknown_direction_count <= new_count", name="unknown_within_new"
        ),
        CheckConstraint("(status = 'applied') = (applied_at IS NOT NULL)", name="applied_at_iff_applied"),
        CheckConstraint("status <> 'applied' OR item_offset = item_count", name="applied_is_complete"),
        CheckConstraint("status <> 'invalid' OR error_code IS NOT NULL", name="invalid_has_code"),
        CheckConstraint("NOT declined OR item_count = 0", name="declined_has_no_items"),
        CheckConstraint("provider_error_count >= 0", name="provider_errors_non_negative"),
    )

    import_id: Mapped[int] = mapped_column(BigInteger)
    channel_id: Mapped[str] = mapped_column(
        String(64)
    )  # repetido de propósito: a FK composta confere o canal
    ordinal: Mapped[int] = mapped_column(
        Integer
    )  # posição de chegada (arquivo ou webhook), não a ordem da Meta
    phase: Mapped[int | None] = mapped_column(Integer)
    chunk_order: Mapped[int | None] = mapped_column(Integer)
    progress: Mapped[int | None] = mapped_column(Integer)
    # Variante recusada pela empresa (errors[] com 2593109): sem mensagens.
    declined: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    # M8.4: itens `errors[]` do provedor no chunk (inclusive o 2593109), para a completude do provedor.
    provider_error_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[HistoryChunkStatus] = mapped_column(
        str_enum(HistoryChunkStatus, "status"),
        default=HistoryChunkStatus.PENDING,
        server_default=HistoryChunkStatus.PENDING.value,
    )
    item_count: Mapped[int] = mapped_column(Integer)
    item_offset: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # checkpoint
    new_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    duplicate_live_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    duplicate_import_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    invalid_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    unknown_direction_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error_code: Mapped[str | None] = mapped_column(String(64))
    # Fonte webhook: o envelope que trouxe o chunk.
    webhook_event_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("webhook_events.id", ondelete="SET NULL"), index=True
    )
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HistoryImportRaw(Base):
    """Bytes originais do arquivo importado. Sem acesso pela API.

    `expires_at` nulo = sem expurgo agendado: a D19 ainda não fixou prazo para este dado (proposta: até a
    conciliação + margem, a validar com o controlador).
    """

    __tablename__ = "history_import_raw"
    __table_args__ = (
        ForeignKeyConstraint(
            ["import_id", "sha256"],
            ["history_imports.id", "history_imports.file_sha256"],
            ondelete="CASCADE",
        ),
        CheckConstraint("sha256 = encode(sha256(body), 'hex')", name="sha256_matches_body"),
    )

    import_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    body: Mapped[bytes] = mapped_column(LargeBinary)
    sha256: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
