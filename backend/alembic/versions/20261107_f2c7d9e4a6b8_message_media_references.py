"""M8.5: mídia como referência (message_media) e o tipo `media_placeholder`

Revision ID: f2c7d9e4a6b8
Revises: e9a4b6c1d3f5
Create Date: 2026-11-07 16:00:00

Aditiva:
- tabela `message_media` (uma linha por mensagem): disponibilidade (`referenced` | `unavailable` | `unknown`),
  motivo, tipo original, identificador do provedor e o que veio junto (mime, sha256,
  nome do documento), fonte.
  Sem arquivo, sem URL, sem miniatura: os CHECKs impedem detalhe sem identificador.
- `messages.type` aceita `media_placeholder`.

Rollback: o downgrade RECUSA se houver linha em `message_media` ou mensagem `media_placeholder`
(apagar perderia a referência; trocar o tipo inventaria outro). Sem esses dados, remove a tabela e volta o
CHECK. Em produção, o mesmo procedimento das outras migrações: backup verificado antes, downgrade só com
autorização expressa.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f2c7d9e4a6b8"
down_revision: str | Sequence[str] | None = "e9a4b6c1d3f5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TYPES = (
    "text",
    "template",
    "button",
    "interactive",
    "image",
    "video",
    "audio",
    "document",
    "sticker",
    "location",
    "contacts",
    "reaction",
    "order",
    "system",
    "unsupported",
    "unknown",
)


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{value}'" for value in values) + ")"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_messages_type"), "messages", type_="check")
    op.create_check_constraint(
        op.f("ck_messages_type"), "messages", _in("type", (*TYPES, "media_placeholder"))
    )
    op.create_table(
        "message_media",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("message_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=True),
        sa.Column("availability", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(32), nullable=True),
        sa.Column("media_id", sa.String(255), nullable=True),
        sa.Column("mime_type", sa.String(128), nullable=True),
        sa.Column("sha256", sa.String(128), nullable=True),
        sa.Column("filename", sa.String(255), nullable=True),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            _in("availability", ("referenced", "unavailable", "unknown")),
            name=op.f("ck_message_media_availability"),
        ),
        sa.CheckConstraint(
            _in("reason", ("placeholder", "no_media_id", "unrecognized_type")),
            name=op.f("ck_message_media_reason"),
        ),
        sa.CheckConstraint(
            _in("source", ("history_file", "history_webhook", "live_webhook", "app_echo")),
            name=op.f("ck_message_media_source"),
        ),
        sa.CheckConstraint(
            "(availability = 'referenced') = (media_id IS NOT NULL)",
            name=op.f("ck_message_media_id_iff_referenced"),
        ),
        sa.CheckConstraint(
            "availability = 'referenced' OR (mime_type IS NULL AND sha256 IS NULL AND filename IS NULL)",
            name=op.f("ck_message_media_details_only_with_id"),
        ),
        sa.CheckConstraint(
            "(availability = 'referenced' AND reason IS NULL)"
            " OR (availability = 'unavailable' AND reason IN ('placeholder', 'no_media_id'))"
            " OR (availability = 'unknown' AND reason = 'unrecognized_type')",
            name=op.f("ck_message_media_reason_matches_availability"),
        ),
        sa.ForeignKeyConstraint(
            ["message_id"],
            ["messages.id"],
            name=op.f("fk_message_media_message_id_messages"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_message_media")),
        sa.UniqueConstraint("message_id", name=op.f("uq_message_media_message_id")),
    )


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM message_media)
               OR EXISTS (SELECT 1 FROM messages WHERE type = 'media_placeholder')
            THEN
                RAISE EXCEPTION 'downgrade recusado: há referências de mídia ou media_placeholder (M8.5)'
                    USING ERRCODE = 'check_violation';
            END IF;
        END $$;
        """
    )
    op.drop_table("message_media")
    op.drop_constraint(op.f("ck_messages_type"), "messages", type_="check")
    op.create_check_constraint(op.f("ck_messages_type"), "messages", _in("type", TYPES))
