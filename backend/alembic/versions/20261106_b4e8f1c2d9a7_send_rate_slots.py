"""M1b: limitador de ritmo compartilhado por número (send_rate_slots)

Revision ID: b4e8f1c2d9a7
Revises: a7d3c9e2f184
Create Date: 2026-11-06 10:00:00

Aditiva: uma tabela nova, sem tocar em dados existentes. Guarda só a agenda da próxima vaga de envio por
chave (`number:<provedor>:<id>` e `campaign:<id>`), no relógio do Postgres. Não há dado pessoal.

Rollback: o downgrade apaga a tabela. A perda é só da agenda: o worker com o código anterior volta ao token
bucket em memória (por processo), que NÃO coordena workers. Por isso, depois de um downgrade, rode um único
worker. Em produção vale o mesmo procedimento das outras migrações: backup verificado antes, downgrade só com
autorização expressa.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b4e8f1c2d9a7"
down_revision: str | Sequence[str] | None = "a7d3c9e2f184"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "send_rate_slots",
        sa.Column("key", sa.String(length=96), nullable=False),
        sa.Column("next_slot_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_rate", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("last_rate > 0", name=op.f("ck_send_rate_slots_last_rate_positive")),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_send_rate_slots")),
    )


def downgrade() -> None:
    op.drop_table("send_rate_slots")
