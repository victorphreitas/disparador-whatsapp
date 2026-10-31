"""campaigns.creation_key: idempotência da criação de campanha

Revision ID: f2c9b6d1e5a3
Revises: e8f3a1b94c72
Create Date: 2026-10-31 18:00:00

D38: a mesma Idempotency-Key do mesmo usuário nunca cria uma segunda campanha. Campanhas existentes ficam com
NULL, fora do índice parcial: não há backfill, e o downgrade só apaga as duas colunas e o índice.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f2c9b6d1e5a3"
down_revision: str | Sequence[str] | None = "e8f3a1b94c72"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CREATION_KEY_INDEX = "uq_campaigns_created_by_creation_key"


def upgrade() -> None:
    op.add_column("campaigns", sa.Column("creation_key", sa.Uuid(), nullable=True))
    op.add_column("campaigns", sa.Column("creation_fingerprint", sa.String(length=64), nullable=True))
    op.create_index(
        CREATION_KEY_INDEX,
        "campaigns",
        ["created_by", "creation_key"],
        unique=True,
        postgresql_where=sa.text("creation_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        CREATION_KEY_INDEX,
        table_name="campaigns",
        postgresql_where=sa.text("creation_key IS NOT NULL"),
    )
    op.drop_column("campaigns", "creation_fingerprint")
    op.drop_column("campaigns", "creation_key")
