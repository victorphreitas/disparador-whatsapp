"""Conciliação dos opt-outs encontrados no histórico (D17). Analista ou admin; toda decisão é auditada."""

from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import AnalystUser, SessionDep
from app.models import SuppressionCandidate
from app.models.enums import CandidateStatus
from app.schemas.events import Justification, SuppressionCandidateOut
from app.services.suppression_candidates import confirm_candidate, dismiss_candidate

router = APIRouter(prefix="/suppression-candidates", tags=["suppression-candidates"])


@router.get("", response_model=list[SuppressionCandidateOut])
async def list_(
    _analyst: AnalystUser,
    session: SessionDep,
    status: CandidateStatus = CandidateStatus.PENDING,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[SuppressionCandidateOut]:
    rows = await session.scalars(
        select(SuppressionCandidate)
        .where(SuppressionCandidate.status == status)
        .order_by(SuppressionCandidate.id)
        .limit(limit)
    )
    return [SuppressionCandidateOut.model_validate(row) for row in rows]


@router.post("/{candidate_id}/confirm", response_model=SuppressionCandidateOut)
async def confirm(
    candidate_id: int, body: Justification, analyst: AnalystUser, session: SessionDep
) -> SuppressionCandidateOut:
    decision = await confirm_candidate(session, candidate_id, analyst, body.reason)
    await session.commit()
    return SuppressionCandidateOut.model_validate(decision.candidate)


@router.post("/{candidate_id}/dismiss", response_model=SuppressionCandidateOut)
async def dismiss(
    candidate_id: int, body: Justification, analyst: AnalystUser, session: SessionDep
) -> SuppressionCandidateOut:
    decision = await dismiss_candidate(session, candidate_id, analyst, body.reason)
    await session.commit()
    return SuppressionCandidateOut.model_validate(decision.candidate)
