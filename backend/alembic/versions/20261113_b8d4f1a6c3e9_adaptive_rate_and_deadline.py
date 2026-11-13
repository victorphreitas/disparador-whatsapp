"""Estabilização do sender: ritmo adaptativo, recusas por ritmo, teto do ritmo e prazo final de envio

Revision ID: b8d4f1a6c3e9
Revises: a3e8c5f1b7d2
Create Date: 2026-11-13 12:00:00

Aditiva, sem reescrever dado existente:
- send_rate_slots: adaptive_rate, penalty_level, success_streak, last_limited_at, limited_since (estado do
  ritmo adaptativo do número, compartilhado entre workers);
- campaign_recipients: rate_limited_count (recusas por ritmo sem aceitação; não gastam tentativa) e o status
  'expired' no CHECK de status (prazo final da campanha);
- campaigns: rate_ceiling_per_second (teto do ajuste de ritmo do admin) e send_deadline (prazo final).

Única escrita em dado existente: rate_ceiling_per_second = rate_per_second nas campanhas que já saíram do
rascunho (o ritmo que foi revisado e aprovado no start). wamid, tentativas, status, eventos e supressões não
são tocados.

Rollback: o downgrade RECUSA se houver linha 'expired' (voltar o CHECK apagaria o estado final de prazo) ou
prazo/teto em uso que mudaria o comportamento do envio sem aviso. Sem isso, remove as colunas e volta o CHECK.
Em produção: backup verificado antes; downgrade só com autorização expressa.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b8d4f1a6c3e9"
down_revision: str | Sequence[str] | None = "a3e8c5f1b7d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_STATUSES = (
    "draft",
    "skipped",
    "queued",
    "sending",
    "sent",
    "delivered",
    "read",
    "failed",
    "deferred",
    "suppressed",
    "cancelled",
    "unknown",
)
_NEW_STATUSES = (*_OLD_STATUSES, "expired")
STATUS_CHECK = "ck_campaign_recipients_status"


def _status_in(values: Sequence[str]) -> str:
    return "status IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def upgrade() -> None:
    op.add_column("send_rate_slots", sa.Column("adaptive_rate", sa.Float(), nullable=True))
    op.add_column(
        "send_rate_slots", sa.Column("penalty_level", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column(
        "send_rate_slots", sa.Column("success_streak", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column("send_rate_slots", sa.Column("last_limited_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("send_rate_slots", sa.Column("limited_since", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        op.f("ck_send_rate_slots_adaptive_rate_positive"),
        "send_rate_slots",
        "adaptive_rate IS NULL OR adaptive_rate > 0",
    )
    op.create_check_constraint(
        op.f("ck_send_rate_slots_adaptive_counters_non_negative"),
        "send_rate_slots",
        "penalty_level >= 0 AND success_streak >= 0",
    )

    op.add_column(
        "campaign_recipients",
        sa.Column("rate_limited_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_campaign_recipients_rate_limited_count_non_negative"),
        "campaign_recipients",
        "rate_limited_count >= 0",
    )
    op.drop_constraint(op.f(STATUS_CHECK), "campaign_recipients", type_="check")
    op.create_check_constraint(op.f(STATUS_CHECK), "campaign_recipients", _status_in(_NEW_STATUSES))

    op.add_column("campaigns", sa.Column("rate_ceiling_per_second", sa.Numeric(6, 2), nullable=True))
    op.add_column("campaigns", sa.Column("send_deadline", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        op.f("ck_campaigns_rate_ceiling_positive"),
        "campaigns",
        "rate_ceiling_per_second IS NULL OR rate_ceiling_per_second > 0",
    )
    op.execute(
        "UPDATE campaigns SET rate_ceiling_per_second = rate_per_second "
        "WHERE status <> 'draft' AND rate_per_second IS NOT NULL"
    )


def downgrade() -> None:
    bind = op.get_bind()
    expired = bind.scalar(sa.text("SELECT count(*) FROM campaign_recipients WHERE status = 'expired'"))
    deadlines = bind.scalar(
        sa.text(
            "SELECT count(*) FROM campaigns WHERE send_deadline IS NOT NULL "
            "AND status IN ('draft', 'scheduled', 'running', 'paused')"
        )
    )
    if expired or deadlines:
        raise RuntimeError(
            f"downgrade recusado: {expired} destinatário(s) 'expired' e {deadlines} campanha(s) ativa(s) com "
            "prazo final. Voltar o schema apagaria o estado final ou o prazo sem aviso; nada foi alterado."
        )
    op.drop_constraint(op.f("ck_campaigns_rate_ceiling_positive"), "campaigns", type_="check")
    op.drop_column("campaigns", "send_deadline")
    op.drop_column("campaigns", "rate_ceiling_per_second")

    op.drop_constraint(op.f(STATUS_CHECK), "campaign_recipients", type_="check")
    op.create_check_constraint(op.f(STATUS_CHECK), "campaign_recipients", _status_in(_OLD_STATUSES))
    op.drop_constraint(
        op.f("ck_campaign_recipients_rate_limited_count_non_negative"), "campaign_recipients", type_="check"
    )
    op.drop_column("campaign_recipients", "rate_limited_count")

    op.drop_constraint(
        op.f("ck_send_rate_slots_adaptive_counters_non_negative"), "send_rate_slots", type_="check"
    )
    op.drop_constraint(op.f("ck_send_rate_slots_adaptive_rate_positive"), "send_rate_slots", type_="check")
    for column in ("limited_since", "last_limited_at", "success_streak", "penalty_level", "adaptive_rate"):
        op.drop_column("send_rate_slots", column)
