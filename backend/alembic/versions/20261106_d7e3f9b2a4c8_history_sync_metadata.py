"""M8.1: metadados da sincronização do histórico (importações, chunks, checkpoints, bytes) e ciclo de vida
dos candidatos de opt-out

Revision ID: d7e3f9b2a4c8
Revises: c5d2e8a1f3b6
Create Date: 2026-11-06 20:00:00

Aditiva:
- tabelas novas `history_imports`, `history_import_chunks` e `history_import_raw`;
- `wa_events.webhook_event_id` passa a aceitar nulo, com a nova `history_chunk_id` e o CHECK `one_source`
  (exatamente uma origem). Todas as linhas existentes têm `webhook_event_id` e continuam válidas;
- colunas nulas `messages.history_status`, `messages.history_import_id`,
  `suppression_candidates.auto_resolution` e `suppression_candidates.history_import_id`, com os CHECKs da
  resolução automática.
Nenhuma linha existente muda. `direction = 'unknown'` (c5d2e8a1f3b6) não é tocado.

Rollback sem perda de dados: o downgrade só roda se NADA do M8.1 tiver sido usado (nenhuma importação,
nenhum `history_status`, nenhuma resolução automática, nenhum evento sem webhook). Nesse caso ele só remove
estruturas vazias e colunas nulas: nada se perde. Havendo dado do M8.1, o downgrade RECUSA e não apaga nada.
Para voltar mesmo assim: backup verificado, exportação das importações e decisão expressa; nunca forçar.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d7e3f9b2a4c8"
down_revision: str | Sequence[str] | None = "c5d2e8a1f3b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SOURCES = ("hub_file", "webhook", "synthetic_file")
PROVIDERS = ("mock", "meta", "d360")
IMPORT_STATUSES = ("received", "validated", "applying", "applied", "reconciled", "failed", "aborted")
PROVIDER_STATUSES = ("unknown", "complete", "incomplete", "declined")
CHUNK_STATUSES = ("pending", "applied", "invalid")
HISTORY_STATUSES = ("sent", "delivered", "read", "played", "error", "pending")
AUTO_RESOLUTIONS = ("direction_out", "already_suppressed")
SHA256_HEX = "~ '^[0-9a-f]{64}$'"


def _check(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def _timestamps() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "history_imports",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("channel_provider", sa.String(32), nullable=False),
        sa.Column("channel_id", sa.String(64), nullable=False),
        sa.Column("channel_waba_id", sa.String(64), nullable=True),
        sa.Column("channel_display_number", sa.String(20), nullable=True),
        sa.Column("onboarded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("file_sha256", sa.String(64), nullable=True),
        sa.Column("file_bytes", sa.BigInteger(), nullable=True),
        sa.Column("status", sa.String(32), server_default="received", nullable=False),
        sa.Column("provider_status", sa.String(32), server_default="unknown", nullable=False),
        sa.Column("progress_max", sa.Integer(), nullable=True),
        sa.Column("chunk_count", sa.Integer(), nullable=True),
        sa.Column("message_count", sa.Integer(), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_history_imports")),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_history_imports_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint("id", "channel_id", name=op.f("uq_history_imports_id_channel_id")),
        sa.UniqueConstraint("id", "file_sha256", name=op.f("uq_history_imports_id_file_sha256")),
        sa.UniqueConstraint(
            "channel_id", "file_sha256", name=op.f("uq_history_imports_channel_id_file_sha256")
        ),
        sa.CheckConstraint(_check("source", SOURCES), name=op.f("ck_history_imports_source")),
        sa.CheckConstraint(
            _check("channel_provider", PROVIDERS), name=op.f("ck_history_imports_channel_provider")
        ),
        sa.CheckConstraint(_check("status", IMPORT_STATUSES), name=op.f("ck_history_imports_status")),
        sa.CheckConstraint(
            _check("provider_status", PROVIDER_STATUSES), name=op.f("ck_history_imports_provider_status")
        ),
        sa.CheckConstraint(
            f"file_sha256 IS NULL OR file_sha256 {SHA256_HEX}",
            name=op.f("ck_history_imports_file_sha256_hex"),
        ),
        sa.CheckConstraint(
            "(source = 'webhook') = (file_sha256 IS NULL)",
            name=op.f("ck_history_imports_file_iff_not_webhook"),
        ),
        sa.CheckConstraint(
            "(file_sha256 IS NULL) = (file_bytes IS NULL)",
            name=op.f("ck_history_imports_file_bytes_with_file"),
        ),
        sa.CheckConstraint(
            "file_bytes IS NULL OR file_bytes >= 0", name=op.f("ck_history_imports_file_bytes_non_negative")
        ),
        sa.CheckConstraint(
            "progress_max IS NULL OR progress_max BETWEEN 0 AND 100",
            name=op.f("ck_history_imports_progress_max_range"),
        ),
        sa.CheckConstraint(
            "(chunk_count IS NULL OR chunk_count >= 0) AND (message_count IS NULL OR message_count >= 0)",
            name=op.f("ck_history_imports_counts_non_negative"),
        ),
        sa.CheckConstraint(
            "(finished_at IS NOT NULL) = (status IN ('applied', 'reconciled', 'aborted'))",
            name=op.f("ck_history_imports_finished_iff_terminal"),
        ),
        sa.CheckConstraint(
            "status <> 'failed' OR error_code IS NOT NULL", name=op.f("ck_history_imports_failed_has_code")
        ),
    )
    op.create_index(
        "uq_history_imports_channel_id_applying",
        "history_imports",
        ["channel_id"],
        unique=True,
        postgresql_where=sa.text("status = 'applying'"),
    )

    op.create_table(
        "history_import_chunks",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("import_id", sa.BigInteger(), nullable=False),
        sa.Column("channel_id", sa.String(64), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("phase", sa.Integer(), nullable=True),
        sa.Column("chunk_order", sa.Integer(), nullable=True),
        sa.Column("progress", sa.Integer(), nullable=True),
        sa.Column("declined", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), server_default="pending", nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("item_offset", sa.Integer(), server_default="0", nullable=False),
        sa.Column("new_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("duplicate_live_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("duplicate_import_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("invalid_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("unknown_direction_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("webhook_event_id", sa.BigInteger(), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_history_import_chunks")),
        sa.ForeignKeyConstraint(
            ["import_id", "channel_id"],
            ["history_imports.id", "history_imports.channel_id"],
            name=op.f("fk_history_import_chunks_import_id_channel_id_history_imports"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["webhook_event_id"],
            ["webhook_events.id"],
            name=op.f("fk_history_import_chunks_webhook_event_id_webhook_events"),
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint("import_id", "ordinal", name=op.f("uq_history_import_chunks_import_id_ordinal")),
        sa.UniqueConstraint("import_id", "sha256", name=op.f("uq_history_import_chunks_import_id_sha256")),
        sa.CheckConstraint(_check("status", CHUNK_STATUSES), name=op.f("ck_history_import_chunks_status")),
        sa.CheckConstraint(f"sha256 {SHA256_HEX}", name=op.f("ck_history_import_chunks_sha256_hex")),
        sa.CheckConstraint("ordinal >= 0", name=op.f("ck_history_import_chunks_ordinal_non_negative")),
        sa.CheckConstraint(
            "phase IS NULL OR phase >= 0", name=op.f("ck_history_import_chunks_phase_non_negative")
        ),
        sa.CheckConstraint(
            "chunk_order IS NULL OR chunk_order >= 0",
            name=op.f("ck_history_import_chunks_chunk_order_non_negative"),
        ),
        sa.CheckConstraint(
            "progress IS NULL OR progress BETWEEN 0 AND 100",
            name=op.f("ck_history_import_chunks_progress_range"),
        ),
        sa.CheckConstraint(
            "item_offset >= 0 AND item_offset <= item_count",
            name=op.f("ck_history_import_chunks_offset_within_items"),
        ),
        sa.CheckConstraint(
            "new_count >= 0 AND duplicate_live_count >= 0 AND duplicate_import_count >= 0"
            " AND invalid_count >= 0"
            " AND new_count + duplicate_live_count + duplicate_import_count + invalid_count = item_offset",
            name=op.f("ck_history_import_chunks_counts_add_up"),
        ),
        sa.CheckConstraint(
            "unknown_direction_count >= 0 AND unknown_direction_count <= new_count",
            name=op.f("ck_history_import_chunks_unknown_within_new"),
        ),
        sa.CheckConstraint(
            "(status = 'applied') = (applied_at IS NOT NULL)",
            name=op.f("ck_history_import_chunks_applied_at_iff_applied"),
        ),
        sa.CheckConstraint(
            "status <> 'applied' OR item_offset = item_count",
            name=op.f("ck_history_import_chunks_applied_is_complete"),
        ),
        sa.CheckConstraint(
            "status <> 'invalid' OR error_code IS NOT NULL",
            name=op.f("ck_history_import_chunks_invalid_has_code"),
        ),
        sa.CheckConstraint(
            "NOT declined OR item_count = 0", name=op.f("ck_history_import_chunks_declined_has_no_items")
        ),
    )
    op.create_index(
        "ix_history_import_chunks_pending",
        "history_import_chunks",
        ["import_id", "ordinal"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        op.f("ix_history_import_chunks_webhook_event_id"), "history_import_chunks", ["webhook_event_id"]
    )

    op.create_table(
        "history_import_raw",
        sa.Column("import_id", sa.BigInteger(), nullable=False),
        sa.Column("body", sa.LargeBinary(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("import_id", name=op.f("pk_history_import_raw")),
        sa.ForeignKeyConstraint(
            ["import_id", "sha256"],
            ["history_imports.id", "history_imports.file_sha256"],
            name=op.f("fk_history_import_raw_import_id_sha256_history_imports"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "sha256 = encode(sha256(body), 'hex')", name=op.f("ck_history_import_raw_sha256_matches_body")
        ),
    )

    # wa_events: origem webhook OU chunk.
    op.alter_column("wa_events", "webhook_event_id", existing_type=sa.BigInteger(), nullable=True)
    op.add_column("wa_events", sa.Column("history_chunk_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_wa_events_history_chunk_id_history_import_chunks"),
        "wa_events",
        "history_import_chunks",
        ["history_chunk_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(op.f("ix_wa_events_history_chunk_id"), "wa_events", ["history_chunk_id"])
    op.create_check_constraint(
        op.f("ck_wa_events_one_source"), "wa_events", "num_nonnulls(webhook_event_id, history_chunk_id) = 1"
    )

    # messages: status do app e importação de origem.
    op.add_column("messages", sa.Column("history_status", sa.String(32), nullable=True))
    op.create_check_constraint(
        op.f("ck_messages_history_status"), "messages", _check("history_status", HISTORY_STATUSES)
    )
    op.add_column("messages", sa.Column("history_import_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_messages_history_import_id_history_imports"),
        "messages",
        "history_imports",
        ["history_import_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_messages_history_import_id"), "messages", ["history_import_id"])

    # suppression_candidates: ciclo de vida automático e importação de origem.
    op.add_column("suppression_candidates", sa.Column("auto_resolution", sa.String(32), nullable=True))
    op.create_check_constraint(
        op.f("ck_suppression_candidates_auto_resolution"),
        "suppression_candidates",
        _check("auto_resolution", AUTO_RESOLUTIONS),
    )
    op.create_check_constraint(
        op.f("ck_suppression_candidates_auto_resolution_by_system"),
        "suppression_candidates",
        "auto_resolution IS NULL OR (decided_by IS NULL AND decided_at IS NOT NULL AND reason IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_suppression_candidates_auto_resolution_matches_status"),
        "suppression_candidates",
        "auto_resolution IS NULL"
        " OR (auto_resolution = 'direction_out' AND status = 'dismissed')"
        " OR (auto_resolution = 'already_suppressed' AND status = 'confirmed')",
    )
    op.add_column("suppression_candidates", sa.Column("history_import_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_suppression_candidates_history_import_id_history_imports"),
        "suppression_candidates",
        "history_imports",
        ["history_import_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("ix_suppression_candidates_history_import_id"), "suppression_candidates", ["history_import_id"]
    )


def downgrade() -> None:
    # Só desce sem dado do M8.1: assim nada se perde. Com dado, recusa e não apaga nada.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM history_imports)
               OR EXISTS (SELECT 1 FROM wa_events WHERE webhook_event_id IS NULL)
               OR EXISTS (
                   SELECT 1 FROM messages
                   WHERE history_status IS NOT NULL OR history_import_id IS NOT NULL
               )
               OR EXISTS (
                   SELECT 1 FROM suppression_candidates
                   WHERE auto_resolution IS NOT NULL OR history_import_id IS NOT NULL
               )
            THEN
                RAISE EXCEPTION 'downgrade recusado: há dados de importação de histórico (M8.1)'
                    USING ERRCODE = 'check_violation';
            END IF;
        END $$;
        """
    )
    op.drop_index(op.f("ix_suppression_candidates_history_import_id"), table_name="suppression_candidates")
    op.drop_constraint(
        op.f("fk_suppression_candidates_history_import_id_history_imports"),
        "suppression_candidates",
        type_="foreignkey",
    )
    op.drop_column("suppression_candidates", "history_import_id")
    for name in ("auto_resolution_matches_status", "auto_resolution_by_system", "auto_resolution"):
        op.drop_constraint(op.f(f"ck_suppression_candidates_{name}"), "suppression_candidates", type_="check")
    op.drop_column("suppression_candidates", "auto_resolution")

    op.drop_index(op.f("ix_messages_history_import_id"), table_name="messages")
    op.drop_constraint(op.f("fk_messages_history_import_id_history_imports"), "messages", type_="foreignkey")
    op.drop_column("messages", "history_import_id")
    op.drop_constraint(op.f("ck_messages_history_status"), "messages", type_="check")
    op.drop_column("messages", "history_status")

    op.drop_constraint(op.f("ck_wa_events_one_source"), "wa_events", type_="check")
    op.drop_index(op.f("ix_wa_events_history_chunk_id"), table_name="wa_events")
    op.drop_constraint(
        op.f("fk_wa_events_history_chunk_id_history_import_chunks"), "wa_events", type_="foreignkey"
    )
    op.drop_column("wa_events", "history_chunk_id")
    op.alter_column("wa_events", "webhook_event_id", existing_type=sa.BigInteger(), nullable=False)

    op.drop_table("history_import_raw")
    op.drop_index(op.f("ix_history_import_chunks_webhook_event_id"), table_name="history_import_chunks")
    op.drop_index("ix_history_import_chunks_pending", table_name="history_import_chunks")
    op.drop_table("history_import_chunks")
    op.drop_index("uq_history_imports_channel_id_applying", table_name="history_imports")
    op.drop_table("history_imports")
