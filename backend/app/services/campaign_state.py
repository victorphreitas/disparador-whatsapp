"""Máquina de estados da campanha: só as transições abaixo existem; toda transição é auditada."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import Campaign, User
from app.models.enums import CampaignStatus
from app.services.audit import log_action

S = CampaignStatus
TRANSITIONS: dict[CampaignStatus, frozenset[CampaignStatus]] = {
    S.DRAFT: frozenset({S.SCHEDULED, S.RUNNING, S.CANCELLED}),
    S.SCHEDULED: frozenset({S.RUNNING, S.PAUSED, S.CANCELLED}),
    S.RUNNING: frozenset({S.PAUSED, S.COMPLETED, S.CANCELLED}),
    S.PAUSED: frozenset({S.RUNNING, S.CANCELLED}),
    S.COMPLETED: frozenset(),
    S.CANCELLED: frozenset(),
}

STATUS_LABELS: dict[CampaignStatus, str] = {
    S.DRAFT: "rascunho",
    S.SCHEDULED: "agendada",
    S.RUNNING: "em andamento",
    S.PAUSED: "pausada",
    S.COMPLETED: "concluída",
    S.CANCELLED: "cancelada",
}


def ensure_draft(campaign: Campaign) -> None:
    if campaign.status is not CampaignStatus.DRAFT:
        raise AppError(
            "campaign_not_draft",
            "Só é possível alterar campanhas em rascunho.",
            status_code=409,
            details={"status": campaign.status.value},
        )


def can_transition(current: CampaignStatus, target: CampaignStatus) -> bool:
    return target in TRANSITIONS[current]


async def transition(
    session: AsyncSession,
    campaign: Campaign,
    target: CampaignStatus,
    *,
    user: User | None,
    reason: str | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    """Muda o status (ou levanta 409) e grava audit_log. Não faz commit."""
    current = campaign.status
    if not can_transition(current, target):
        raise AppError(
            "invalid_transition",
            f"Não é possível passar a campanha de '{STATUS_LABELS[current]}' para '{STATUS_LABELS[target]}'.",
            status_code=409,
            details={"from": current.value, "to": target.value},
        )
    now = datetime.now(UTC)
    campaign.status = target
    if target is S.RUNNING and campaign.started_at is None:
        campaign.started_at = now
    if target in (S.COMPLETED, S.CANCELLED):
        campaign.finished_at = now
    if target is S.PAUSED:
        campaign.pause_reason = reason
    elif target is S.RUNNING:
        campaign.pause_reason = None
    await log_action(
        session,
        user,
        "campaign.transition",
        "campaign",
        campaign.id,
        {"from": current.value, "to": target.value, "reason": reason, **(data or {})},
    )
    await session.flush()


async def campaign_is_cancelled(session: AsyncSession, campaign_id: int) -> bool:
    """Chamar antes de devolver linhas à fila. FOR SHARE serializa com o cancelamento (trava a campanha)."""
    status = await session.scalar(
        select(Campaign.status).where(Campaign.id == campaign_id).with_for_update(read=True)
    )
    return status is CampaignStatus.CANCELLED
