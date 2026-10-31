"""campaigns.recipients_version: versão da lista efetiva de destinatários

Revision ID: d41e8a7c2b60
Revises: c72b3f1e9a40
Create Date: 2026-10-31 12:00:00

D27: o start só enfileira se a versão for a apresentada na revisão, comparada sob a mesma trava da campanha.
Campanhas com destinatários draft começam na versão 1, a mesma de um primeiro upload com linhas válidas;
as demais ficam em 0.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d41e8a7c2b60"
down_revision: str | Sequence[str] | None = "c72b3f1e9a40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VERSION_CHECK = "ck_campaigns_recipients_version_non_negative"


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column("recipients_version", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.create_check_constraint(op.f(VERSION_CHECK), "campaigns", "recipients_version >= 0")
    op.execute(
        "UPDATE campaigns SET recipients_version = 1 WHERE EXISTS ("
        "SELECT 1 FROM campaign_recipients r WHERE r.campaign_id = campaigns.id AND r.status = 'draft')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f(VERSION_CHECK), "campaigns", type_="check")
    op.drop_column("campaigns", "recipients_version")
