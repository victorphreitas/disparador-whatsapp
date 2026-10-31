"""campaigns.config_version: versão da configuração de envio revisada

Revision ID: e8f3a1b94c72
Revises: d41e8a7c2b60
Create Date: 2026-10-31 13:00:00

D28: o start só enfileira se a versão for a apresentada na revisão, comparada sob a mesma trava da campanha.
Toda campanha existente começa em 0: quem revisar depois da migration lê a versão atual antes de iniciar.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e8f3a1b94c72"
down_revision: str | Sequence[str] | None = "d41e8a7c2b60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VERSION_CHECK = "ck_campaigns_config_version_non_negative"


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column("config_version", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.create_check_constraint(op.f(VERSION_CHECK), "campaigns", "config_version >= 0")


def downgrade() -> None:
    op.drop_constraint(op.f(VERSION_CHECK), "campaigns", type_="check")
    op.drop_column("campaigns", "config_version")
