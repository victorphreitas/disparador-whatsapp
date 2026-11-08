"""M2: processamento de eventos, bytes originais, quarentena estruturada e correlação

Revision ID: a7d3c9e2f184
Revises: f2c9b6d1e5a3
Create Date: 2026-11-05 22:00:00

Aditiva. Tabelas novas: wa_events, webhook_raw_bodies, suppression_candidates. Colunas novas, todas nulas ou
com default, em webhook_events, contacts, campaign_recipients, messages e outcomes. Nenhum dado existente é
reescrito, exceto a quarentena do M1 (processed_at + error 'quarantined:<motivo>'), que passa para as colunas
estruturadas sem perder o motivo.

Rollback: o downgrade devolve a quarentena ao formato do M1 e APAGA DEFINITIVAMENTE os dados das tabelas e
colunas novas: wa_events, webhook_raw_bodies (bytes originais), suppression_candidates (inclusive os
pendentes: o bloqueio provisório de marketing do histórico deixa de existir), bloqueios técnicos 131026
dos contatos, snapshots de envio, correlação e revisão das mensagens, desfechos por evento
(occurred_at/wa_event_id) e auth_profile dos envelopes. Os envelopes ficam (webhook_events com o
payload) e as supressões já confirmadas ficam em suppressions.

Produção: aplicar (upgrade) só com backup lógico verificado e plano de recuperação aprovado; downgrade só com
autorização expressa, novo backup imediatamente antes e restauração testada. Nunca downgrade automático.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a7d3c9e2f184"
down_revision: str | Sequence[str] | None = "f2c9b6d1e5a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

M1_PREFIX = "quarantined:"

WA_EVENT_KINDS = (
    "status", "inbound", "echo", "history", "provider_error", "template_status", "state_sync", "invalid",
    "unknown",
)  # fmt: skip
WA_EVENT_RESULTS = (
    "applied", "recorded", "ignored_regression", "unmatched", "orphan", "conflict", "needs_review", "invalid",
)  # fmt: skip


def _check(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def upgrade() -> None:
    # ---------------- webhook_events: fila e quarentena estruturada ----------------
    op.add_column("webhook_events", sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("webhook_events", sa.Column("quarantined_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("webhook_events", sa.Column("quarantine_reason", sa.String(length=32), nullable=True))
    op.add_column("webhook_events", sa.Column("quarantine_detail", sa.String(length=64), nullable=True))
    op.add_column("webhook_events", sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("webhook_events", sa.Column("auth_profile", sa.String(length=32), nullable=True))
    op.create_check_constraint(
        op.f("ck_webhook_events_quarantine_reason"),
        "webhook_events",
        _check("quarantine_reason", ("channel_mismatch", "invalid_format", "processing_failed")),
    )
    # A quarentena do M1 (envelope autenticado de outro canal) vira a forma estruturada, sem processed_at.
    op.execute(
        sa.text(
            "UPDATE webhook_events SET quarantined_at = processed_at, "
            "quarantine_reason = 'channel_mismatch', "
            "quarantine_detail = left(substr(error, :start), 64), processed_at = NULL, error = NULL, "
            "auth_profile = 'd360_production_direct' "
            "WHERE error LIKE :pattern"
        ).bindparams(start=len(M1_PREFIX) + 1, pattern=M1_PREFIX + "%")
    )
    op.create_check_constraint(
        op.f("ck_webhook_events_quarantine_has_reason"),
        "webhook_events",
        "(quarantined_at IS NULL) = (quarantine_reason IS NULL)",
    )
    op.create_index(
        "ix_webhook_events_quarantined",
        "webhook_events",
        ["quarantined_at"],
        postgresql_where=sa.text("quarantined_at IS NOT NULL AND dismissed_at IS NULL"),
    )

    # ---------------- bytes originais (D11) ----------------
    op.create_table(
        "webhook_raw_bodies",
        sa.Column("webhook_event_id", sa.BigInteger(), nullable=False),
        sa.Column("body", sa.LargeBinary(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "sha256 = encode(sha256(body), 'hex')", name=op.f("ck_webhook_raw_bodies_sha256_matches_body")
        ),
        sa.ForeignKeyConstraint(
            ["webhook_event_id"],
            ["webhook_events.id"],
            name=op.f("fk_webhook_raw_bodies_webhook_event_id_webhook_events"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("webhook_event_id", name=op.f("pk_webhook_raw_bodies")),
    )
    op.create_index(
        op.f("ix_webhook_raw_bodies_expires_at"), "webhook_raw_bodies", ["expires_at"], unique=False
    )

    # ---------------- eventos lógicos ----------------
    op.create_table(
        "wa_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("webhook_event_id", sa.BigInteger(), nullable=False),
        sa.Column("event_key", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("wamid", sa.String(length=255), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("campaign_recipient_id", sa.BigInteger(), nullable=True),
        sa.Column("result", sa.String(length=32), nullable=False),
        sa.Column("detail", sa.String(length=64), nullable=True),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("rematch_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("next_rematch_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(_check("kind", WA_EVENT_KINDS), name=op.f("ck_wa_events_kind")),
        sa.CheckConstraint(_check("result", WA_EVENT_RESULTS), name=op.f("ck_wa_events_result")),
        sa.ForeignKeyConstraint(
            ["campaign_recipient_id"],
            ["campaign_recipients.id"],
            name=op.f("fk_wa_events_campaign_recipient_id_campaign_recipients"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["webhook_event_id"],
            ["webhook_events.id"],
            name=op.f("fk_wa_events_webhook_event_id_webhook_events"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_wa_events")),
        sa.UniqueConstraint("event_key", name=op.f("uq_wa_events_event_key")),
    )
    op.create_index(op.f("ix_wa_events_webhook_event_id"), "wa_events", ["webhook_event_id"], unique=False)
    op.create_index(op.f("ix_wa_events_wamid"), "wa_events", ["wamid"], unique=False)
    op.create_index(
        op.f("ix_wa_events_campaign_recipient_id"), "wa_events", ["campaign_recipient_id"], unique=False
    )
    op.create_index("ix_wa_events_kind_occurred_at", "wa_events", ["kind", "occurred_at"], unique=False)
    op.create_index(
        "ix_wa_events_rematch",
        "wa_events",
        ["next_rematch_at"],
        unique=False,
        postgresql_where=sa.text("result = 'unmatched'"),
    )

    # ---------------- contatos: BSUID ----------------
    op.add_column("contacts", sa.Column("wa_user_id", sa.String(length=64), nullable=True))
    # 131026: bloqueio técnico temporário, separado da supressão (não é opt-out).
    op.add_column("contacts", sa.Column("delivery_blocked_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("contacts", sa.Column("delivery_block_code", sa.Integer(), nullable=True))
    op.add_column("contacts", sa.Column("delivery_blocked_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "uq_contacts_wa_user_id",
        "contacts",
        ["wa_user_id"],
        unique=True,
        postgresql_where=sa.text("wa_user_id IS NOT NULL"),
    )

    # ---------------- destinatários: entrega inferida, desfecho e snapshot ----------------
    op.add_column(
        "campaign_recipients",
        sa.Column("delivery_inferred", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "campaign_recipients", sa.Column("delivery_inferred_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("campaign_recipients", sa.Column("outcome_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "campaign_recipients",
        sa.Column("send_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    # ---------------- mensagens: correlação e snapshot imutável ----------------
    op.add_column("messages", sa.Column("context_wamid", sa.String(length=255), nullable=True))
    op.add_column("messages", sa.Column("correlation", sa.String(length=32), nullable=True))
    op.create_check_constraint(
        op.f("ck_messages_correlation"),
        "messages",
        _check("correlation", ("strong", "weak", "conflict", "none")),
    )
    op.add_column("messages", sa.Column("candidate_recipient_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_messages_candidate_recipient_id_campaign_recipients"),
        "messages",
        "campaign_recipients",
        ["candidate_recipient_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "messages", sa.Column("needs_review", sa.Boolean(), server_default=sa.text("false"), nullable=False)
    )
    op.add_column("messages", sa.Column("review_reason", sa.String(length=64), nullable=True))
    op.add_column("messages", sa.Column("wa_event_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_messages_wa_event_id_wa_events"),
        "messages",
        "wa_events",
        ["wa_event_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "messages", sa.Column("send_snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.create_index(
        "ix_messages_contact_id_wa_timestamp", "messages", ["contact_id", "wa_timestamp"], unique=False
    )
    op.create_index("ix_messages_needs_review", "messages", ["id"], postgresql_where=sa.text("needs_review"))
    # O snapshot de um envio nunca muda depois de gravado: uma nova tentativa grava a própria mensagem.
    op.execute(
        """
        CREATE FUNCTION messages_send_snapshot_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.send_snapshot IS NOT NULL AND NEW.send_snapshot IS DISTINCT FROM OLD.send_snapshot THEN
                RAISE EXCEPTION 'messages.send_snapshot é imutável (mensagem %)', OLD.id
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END;
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER messages_send_snapshot_immutable BEFORE UPDATE OF send_snapshot ON messages "
        "FOR EACH ROW EXECUTE FUNCTION messages_send_snapshot_immutable()"
    )

    # ---------------- desfechos automáticos ----------------
    op.add_column("outcomes", sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("outcomes", sa.Column("wa_event_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_outcomes_wa_event_id_wa_events"),
        "outcomes",
        "wa_events",
        ["wa_event_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint(op.f("uq_outcomes_wa_event_id"), "outcomes", ["wa_event_id"])

    # ---------------- candidatos a supressão (D17) ----------------
    op.create_table(
        "suppression_candidates",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("contact_id", sa.BigInteger(), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=True),
        sa.Column("wa_event_id", sa.BigInteger(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rule", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="pending", nullable=False),
        sa.Column("decided_by", sa.BigInteger(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            _check("rule", ("button", "keyword")), name=op.f("ck_suppression_candidates_rule")
        ),
        sa.CheckConstraint(
            _check("status", ("pending", "confirmed", "dismissed")),
            name=op.f("ck_suppression_candidates_status"),
        ),
        sa.ForeignKeyConstraint(
            ["contact_id"],
            ["contacts.id"],
            name=op.f("fk_suppression_candidates_contact_id_contacts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"],
            ["users.id"],
            name=op.f("fk_suppression_candidates_decided_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["message_id"],
            ["messages.id"],
            name=op.f("fk_suppression_candidates_message_id_messages"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["wa_event_id"],
            ["wa_events.id"],
            name=op.f("fk_suppression_candidates_wa_event_id_wa_events"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_suppression_candidates")),
        sa.UniqueConstraint("wa_event_id", name=op.f("uq_suppression_candidates_wa_event_id")),
    )
    op.create_index(
        op.f("ix_suppression_candidates_contact_id"), "suppression_candidates", ["contact_id"], unique=False
    )
    op.create_index(
        op.f("ix_suppression_candidates_status"), "suppression_candidates", ["status"], unique=False
    )


def downgrade() -> None:
    op.drop_table("suppression_candidates")

    op.drop_constraint(op.f("uq_outcomes_wa_event_id"), "outcomes", type_="unique")
    op.drop_constraint(op.f("fk_outcomes_wa_event_id_wa_events"), "outcomes", type_="foreignkey")
    op.drop_column("outcomes", "wa_event_id")
    op.drop_column("outcomes", "occurred_at")

    op.execute("DROP TRIGGER messages_send_snapshot_immutable ON messages")
    op.execute("DROP FUNCTION messages_send_snapshot_immutable()")
    op.drop_index("ix_messages_needs_review", table_name="messages", postgresql_where=sa.text("needs_review"))
    op.drop_index("ix_messages_contact_id_wa_timestamp", table_name="messages")
    op.drop_column("messages", "send_snapshot")
    op.drop_constraint(op.f("fk_messages_wa_event_id_wa_events"), "messages", type_="foreignkey")
    op.drop_column("messages", "wa_event_id")
    op.drop_column("messages", "review_reason")
    op.drop_column("messages", "needs_review")
    op.drop_constraint(
        op.f("fk_messages_candidate_recipient_id_campaign_recipients"), "messages", type_="foreignkey"
    )
    op.drop_column("messages", "candidate_recipient_id")
    op.drop_constraint(op.f("ck_messages_correlation"), "messages", type_="check")
    op.drop_column("messages", "correlation")
    op.drop_column("messages", "context_wamid")

    op.drop_column("campaign_recipients", "send_snapshot")
    op.drop_column("campaign_recipients", "outcome_at")
    op.drop_column("campaign_recipients", "delivery_inferred_at")
    op.drop_column("campaign_recipients", "delivery_inferred")

    op.drop_index(
        "uq_contacts_wa_user_id", table_name="contacts", postgresql_where=sa.text("wa_user_id IS NOT NULL")
    )
    op.drop_column("contacts", "wa_user_id")
    op.drop_column("contacts", "delivery_blocked_at")
    op.drop_column("contacts", "delivery_block_code")
    op.drop_column("contacts", "delivery_blocked_until")

    op.drop_table("wa_events")
    op.drop_table("webhook_raw_bodies")

    op.drop_index(
        "ix_webhook_events_quarantined",
        table_name="webhook_events",
        postgresql_where=sa.text("quarantined_at IS NOT NULL AND dismissed_at IS NULL"),
    )
    op.drop_constraint(op.f("ck_webhook_events_quarantine_has_reason"), "webhook_events", type_="check")
    # Volta ao formato do M1: só a quarentena de canal existia, e nunca era processada (processed_at
    # preenchido).
    # As demais quarentenas (formato, falha) voltam para a fila, como pendentes, para não sumirem.
    op.execute(
        sa.text(
            "UPDATE webhook_events SET processed_at = quarantined_at, "
            "error = :prefix || coalesce(quarantine_detail, 'channel_mismatch') "
            "WHERE quarantine_reason = 'channel_mismatch' AND dismissed_at IS NULL"
        ).bindparams(prefix=M1_PREFIX)
    )
    op.drop_constraint(op.f("ck_webhook_events_quarantine_reason"), "webhook_events", type_="check")
    op.drop_column("webhook_events", "auth_profile")
    op.drop_column("webhook_events", "dismissed_at")
    op.drop_column("webhook_events", "quarantine_detail")
    op.drop_column("webhook_events", "quarantine_reason")
    op.drop_column("webhook_events", "quarantined_at")
    op.drop_column("webhook_events", "next_attempt_at")
