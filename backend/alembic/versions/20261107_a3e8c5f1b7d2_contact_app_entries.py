"""M8.6: agenda do app WhatsApp Business (contact_app_entries)

Revision ID: a3e8c5f1b7d2
Revises: f2c7d9e4a6b8
Create Date: 2026-11-07 20:00:00

Aditiva: tabela `contact_app_entries`, uma linha por (canal, telefone canônico), com o estado na agenda do app
(`present` | `removed`), os nomes vindos do app e o horário do provedor da última ação aplicada. Separada de
`contacts`: o que vem do app nunca sobrescreve o cadastro do Pulso, o consentimento ou a supressão.

Rollback: o downgrade RECUSA se houver qualquer linha (apagar perderia o registro do app). Sem linhas, remove
a tabela. Em produção, o mesmo procedimento das outras migrações: backup verificado antes, downgrade só com
autorização expressa.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a3e8c5f1b7d2"
down_revision: str | Sequence[str] | None = "f2c7d9e4a6b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "contact_app_entries",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("channel_id", sa.String(64), nullable=False),
        sa.Column("phone_e164", sa.String(15), nullable=False),
        sa.Column("contact_id", sa.BigInteger(), nullable=True),
        sa.Column("state", sa.String(32), nullable=False),
        sa.Column("full_name", sa.String(200), nullable=True),
        sa.Column("first_name", sa.String(200), nullable=True),
        sa.Column("last_action_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("state IN ('present', 'removed')", name=op.f("ck_contact_app_entries_state")),
        sa.CheckConstraint(
            "phone_e164 ~ '^[0-9]{8,15}$'", name=op.f("ck_contact_app_entries_phone_e164_digits")
        ),
        sa.CheckConstraint(
            "state <> 'present' OR contact_id IS NOT NULL",
            name=op.f("ck_contact_app_entries_present_has_contact"),
        ),
        sa.CheckConstraint(
            "(state = 'removed') = (removed_at IS NOT NULL)",
            name=op.f("ck_contact_app_entries_removed_at_iff_removed"),
        ),
        sa.ForeignKeyConstraint(
            ["contact_id"],
            ["contacts.id"],
            name=op.f("fk_contact_app_entries_contact_id_contacts"),
            ondelete="CASCADE",  # expurgo do contato (M7) leva junto o registro do app
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contact_app_entries")),
        sa.UniqueConstraint(
            "channel_id", "phone_e164", name=op.f("uq_contact_app_entries_channel_id_phone_e164")
        ),
    )
    op.create_index(op.f("ix_contact_app_entries_contact_id"), "contact_app_entries", ["contact_id"])


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM contact_app_entries) THEN
                RAISE EXCEPTION 'downgrade recusado: há registros da agenda do app (M8.6)'
                    USING ERRCODE = 'check_violation';
            END IF;
        END $$;
        """
    )
    op.drop_index(op.f("ix_contact_app_entries_contact_id"), table_name="contact_app_entries")
    op.drop_table("contact_app_entries")
