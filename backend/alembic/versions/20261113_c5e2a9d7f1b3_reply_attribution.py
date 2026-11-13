"""Atribuição de respostas: inferida, ambígua, manual, rejeitada, reações e revisão pelo usuário

Revision ID: c5e2a9d7f1b3
Revises: b8d4f1a6c3e9
Create Date: 2026-11-13 18:00:00

Só schema, sem reescrever dado existente (revisão da D15 de 13/11/2026):
- messages.correlation: o CHECK passa a aceitar 'manual', 'inferred', 'ambiguous' e 'rejected';
- messages.attribution_source (origem da atribuição: context, button, reaction, time_window, operator);
- messages.candidate_recipient_ids (candidatas de uma resposta ambígua);
- messages.attribution_reviewed_by_id e attribution_reviewed_at (quem decidiu e quando);
- índice em messages.candidate_recipient_id (funil e Inbox procuram as candidatas).

Nenhuma mensagem existente muda de correlação: as fracas continuam fracas até uma reclassificação explícita,
com relatório prévio (fora desta migração).

Rollback: o downgrade RECUSA se alguma mensagem já usar os novos níveis ou tiver decisão de usuário (voltar o
CHECK apagaria a decisão). Sem isso, remove as colunas e volta o CHECK.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "c5e2a9d7f1b3"
down_revision: str | Sequence[str] | None = "b8d4f1a6c3e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = ("strong", "weak", "conflict", "none")
_NEW = ("strong", "manual", "inferred", "ambiguous", "weak", "conflict", "rejected", "none")
_SOURCES = ("context", "button", "reaction", "time_window", "operator")
CORRELATION_CHECK = "ck_messages_correlation"


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def upgrade() -> None:
    op.drop_constraint(op.f(CORRELATION_CHECK), "messages", type_="check")
    op.create_check_constraint(op.f(CORRELATION_CHECK), "messages", _in("correlation", _NEW))
    op.add_column("messages", sa.Column("attribution_source", sa.String(length=32), nullable=True))
    op.create_check_constraint(
        op.f("ck_messages_attribution_source"), "messages", _in("attribution_source", _SOURCES)
    )
    op.add_column(
        "messages", sa.Column("candidate_recipient_ids", postgresql.ARRAY(sa.BigInteger()), nullable=True)
    )
    op.add_column("messages", sa.Column("attribution_reviewed_by_id", sa.BigInteger(), nullable=True))
    op.add_column("messages", sa.Column("attribution_reviewed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        op.f("fk_messages_attribution_reviewed_by_id_users"),
        "messages",
        "users",
        ["attribution_reviewed_by_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_messages_candidate_recipient_id", "messages", ["candidate_recipient_id"], unique=False
    )


def downgrade() -> None:
    bind = op.get_bind()
    used = bind.scalar(
        sa.text(
            "SELECT count(*) FROM messages "
            "WHERE correlation IN ('manual', 'inferred', 'ambiguous', 'rejected') "
            "OR attribution_source IS NOT NULL OR attribution_reviewed_at IS NOT NULL "
            "OR candidate_recipient_ids IS NOT NULL"
        )
    )
    if used:
        raise RuntimeError(
            f"downgrade recusado: {used} mensagem(ns) com atribuição nova ou decisão de usuário. Voltar o "
            "schema apagaria essas decisões sem aviso; nada foi alterado."
        )
    op.drop_index("ix_messages_candidate_recipient_id", table_name="messages")
    op.drop_constraint(op.f("fk_messages_attribution_reviewed_by_id_users"), "messages", type_="foreignkey")
    for column in ("attribution_reviewed_at", "attribution_reviewed_by_id", "candidate_recipient_ids"):
        op.drop_column("messages", column)
    op.drop_constraint(op.f("ck_messages_attribution_source"), "messages", type_="check")
    op.drop_column("messages", "attribution_source")
    op.drop_constraint(op.f(CORRELATION_CHECK), "messages", type_="check")
    op.create_check_constraint(op.f(CORRELATION_CHECK), "messages", _in("correlation", _OLD))
