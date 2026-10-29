"""campaigns.template_fingerprints e CHECK da fila em campaign_recipients

Revision ID: c72b3f1e9a40
Revises: b07a1c2d3e4f
Create Date: 2026-10-29 21:00:00

B07.2:
- campaigns.template_fingerprints (JSONB, {template_id: sha256}): conteúdo dos templates validado no upload.
- ck_campaign_recipients_queue_has_next_attempt: linha queued/deferred sempre tem next_attempt_at.
  Antes de criar a CHECK, conferimos se há linhas incompatíveis; se houver, a migração PARA com a contagem
  (nada é apagado nem alterado automaticamente — corrija os dados e rode de novo).
Os índices existentes (fila parcial, campaign_id+status, contact_id+sent_at, únicos) não mudam.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c72b3f1e9a40"
down_revision: str | Sequence[str] | None = "b07a1c2d3e4f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

QUEUE_CHECK = "status NOT IN ('queued', 'deferred') OR next_attempt_at IS NOT NULL"


def upgrade() -> None:
    bad = op.get_bind().scalar(sa.text(f"SELECT count(*) FROM campaign_recipients WHERE NOT ({QUEUE_CHECK})"))
    if bad:
        raise RuntimeError(
            f"{bad} linha(s) de campaign_recipients em queued/deferred sem next_attempt_at. "
            "Defina next_attempt_at (ou o status) dessas linhas e rode a migração de novo; nada foi alterado."
        )
    op.add_column(
        "campaigns",
        sa.Column(
            "template_fingerprints",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_campaign_recipients_queue_has_next_attempt"), "campaign_recipients", QUEUE_CHECK
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_campaign_recipients_queue_has_next_attempt"), "campaign_recipients", type_="check"
    )
    op.drop_column("campaigns", "template_fingerprints")
