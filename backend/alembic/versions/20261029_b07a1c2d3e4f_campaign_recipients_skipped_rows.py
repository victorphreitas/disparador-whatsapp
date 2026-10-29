"""campaign_recipients: linhas skipped sem contato ou sem template

Revision ID: b07a1c2d3e4f
Revises: 70284de6d4e0
Create Date: 2026-10-29 18:00:00

B07: uma linha do CSV com telefone inválido (sem contato) ou template inexistente (sem template) é gravada
como 'skipped' para aparecer no relatório e no export.csv. Por isso contact_id/template_id ficam anuláveis,
mas só em linhas 'skipped' (ck_campaign_recipients_valid_refs). As linhas sem contato são casadas no reenvio
pelo telefone como veio (uq_campaign_recipients_campaign_id_raw_phone, parcial).
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b07a1c2d3e4f"
down_revision: str | Sequence[str] | None = "70284de6d4e0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("campaign_recipients", sa.Column("row_number", sa.Integer(), nullable=True))
    op.add_column("campaign_recipients", sa.Column("raw_phone", sa.Text(), nullable=True))
    op.alter_column("campaign_recipients", "contact_id", existing_type=sa.BigInteger(), nullable=True)
    op.alter_column("campaign_recipients", "template_id", existing_type=sa.BigInteger(), nullable=True)
    op.create_check_constraint(
        op.f("ck_campaign_recipients_valid_refs"),
        "campaign_recipients",
        "status = 'skipped' OR (contact_id IS NOT NULL AND template_id IS NOT NULL)",
    )
    op.create_index(
        "uq_campaign_recipients_campaign_id_raw_phone",
        "campaign_recipients",
        ["campaign_id", "raw_phone"],
        unique=True,
        postgresql_where=sa.text("contact_id IS NULL"),
    )


def downgrade() -> None:
    # Linhas sem contato/template não cabem no esquema antigo: são só relatório, podem ser descartadas.
    op.execute("DELETE FROM campaign_recipients WHERE contact_id IS NULL OR template_id IS NULL")
    op.drop_index("uq_campaign_recipients_campaign_id_raw_phone", table_name="campaign_recipients")
    op.drop_constraint(op.f("ck_campaign_recipients_valid_refs"), "campaign_recipients", type_="check")
    op.alter_column("campaign_recipients", "template_id", existing_type=sa.BigInteger(), nullable=False)
    op.alter_column("campaign_recipients", "contact_id", existing_type=sa.BigInteger(), nullable=False)
    op.drop_column("campaign_recipients", "raw_phone")
    op.drop_column("campaign_recipients", "row_number")
