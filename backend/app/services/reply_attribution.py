"""Revisão da atribuição de uma resposta por um usuário (revisão da D15, 13/11/2026).

A dedução temporal (inferida, ambígua ou fraca, ver `app.services.inbound`) nunca vira confirmação sozinha. Um
usuário da Inbox decide, com auditoria:
- confirmar: a mensagem passa a ser resposta da campanha escolhida (correlation='manual', vínculo em
  messages.campaign_recipient_id, replied_at do destinatário pelo horário da MENSAGEM). A candidata tem de ser
  uma das guardadas na dedução, do mesmo contato, aceita (wamid) e anterior à mensagem;
- rejeitar: a mensagem deixa de contar como inferida, ambígua ou fraca (correlation='rejected').

Confirmação e rejeição são finais e idempotentes: repetir a mesma decisão devolve a mensagem sem mudar
nada nem auditar de novo; decisão diferente da já tomada é recusada (409). Resposta forte, conflito, reação e
mensagem do histórico ou do app não são revisáveis aqui. Nada envia mensagem, muda consentimento ou supressão
(o opt-out por palavra-chave já foi aplicado na chegada, independentemente da atribuição); só registra o
desfecho de opt-out da resposta confirmada, como a resposta forte faria.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models import Campaign, CampaignRecipient, Message, Outcome, User
from app.models.enums import (
    AttributionSource,
    Correlation,
    MessageDirection,
    MessageOrigin,
    MessageType,
    OutcomeSource,
    OutcomeType,
)
from app.services.audit import log_action
from app.services.inbound import refresh_recipient_outcome
from app.services.reply_rules import is_opt_out_keyword

REVIEWABLE = (Correlation.INFERRED, Correlation.AMBIGUOUS, Correlation.WEAK)
Decision = Literal["confirm", "reject"]


@dataclass(frozen=True)
class CandidateInfo:
    recipient_id: int
    campaign_id: int
    campaign_name: str
    sent_at: datetime | None


def candidate_ids(message: Message) -> list[int]:
    """Candidatas guardadas na dedução, sem repetição, na ordem guardada."""
    ids = [message.candidate_recipient_id] if message.candidate_recipient_id is not None else []
    for rid in message.candidate_recipient_ids or []:
        if rid not in ids:
            ids.append(rid)
    return ids


async def candidates_info(session: AsyncSession, recipient_ids: set[int]) -> dict[int, CandidateInfo]:
    if not recipient_ids:
        return {}
    rows = await session.execute(
        select(CampaignRecipient.id, Campaign.id, Campaign.name, CampaignRecipient.sent_at)
        .join(Campaign, Campaign.id == CampaignRecipient.campaign_id)
        .where(CampaignRecipient.id.in_(recipient_ids))
    )
    return {rid: CandidateInfo(rid, cid, name, sent_at) for rid, cid, name, sent_at in rows.all()}


async def review_attribution(
    session: AsyncSession,
    settings: Settings,
    message_id: int,
    *,
    user: User,
    decision: Decision,
    recipient_id: int | None,
    reason: str | None,
    now: datetime,
) -> Message:
    """Confirma ou rejeita a atribuição sugerida. Não faz commit."""
    message = await session.get(Message, message_id, with_for_update=True)
    if message is None:
        raise AppError("message_not_found", "Mensagem não encontrada.", status_code=404)
    if message.direction is not MessageDirection.IN or message.origin is not MessageOrigin.API:
        raise AppError(
            "attribution_not_reviewable",
            "Só mensagens recebidas do contato pela API podem ter a atribuição revisada.",
            status_code=409,
        )
    if message.type is MessageType.REACTION:
        # Reação nunca é resposta: só vira vínculo comprovado pelo reaction.message_id (inclusive na
        # reclassificação das reações antigas, que ficaram como fraca antes da revisão da D15).
        raise AppError(
            "attribution_not_reviewable",
            "Reação não é resposta e não pode ser confirmada como resposta à campanha.",
            status_code=409,
        )
    if _already_decided(message, decision, recipient_id):
        return (
            message  # repetição da mesma decisão (duplo clique, nova tentativa): nada muda, nada é auditado
        )
    if message.correlation in (Correlation.MANUAL, Correlation.REJECTED):
        raise AppError(
            "attribution_already_reviewed",
            "A atribuição desta mensagem já foi revisada pela equipe.",
            status_code=409,
            details={"correlation": message.correlation.value},
        )
    if message.correlation not in REVIEWABLE:
        raise AppError(
            "attribution_not_reviewable",
            "Esta mensagem não tem uma atribuição sugerida para revisar.",
            status_code=409,
            details={"correlation": message.correlation.value if message.correlation else None},
        )
    candidates = candidate_ids(message)
    previous = message.correlation
    note = (reason or "").strip()[:500] or None

    if decision == "reject":
        message.correlation = Correlation.REJECTED
        _reviewed(message, user, now, "operator_rejected")
        await log_action(
            session,
            user,
            "message.attribution_rejected",
            "message",
            message.id,
            {"from": previous.value, "candidates": candidates, "reason": note},
        )
        return message

    chosen = recipient_id if recipient_id is not None else (candidates[0] if len(candidates) == 1 else None)
    if chosen is None:
        raise AppError(
            "attribution_recipient_required",
            "Escolha a campanha a que esta mensagem responde.",
            status_code=422,
        )
    if chosen not in candidates:
        raise AppError(
            "attribution_recipient_not_candidate",
            "A campanha escolhida não está entre as candidatas desta mensagem.",
            status_code=409,
        )
    recipient = await session.get(CampaignRecipient, chosen, with_for_update=True)
    received = message.wa_timestamp
    if (
        recipient is None
        or recipient.contact_id != message.contact_id
        or recipient.wamid is None
        or recipient.sent_at is None
        or received is None
        or recipient.sent_at > received
    ):
        raise AppError(
            "attribution_recipient_invalid",
            "Esta campanha não foi enviada a este contato antes da mensagem.",
            status_code=409,
        )
    message.campaign_recipient_id = recipient.id
    message.correlation = Correlation.MANUAL
    _reviewed(message, user, now, "operator_confirmed")
    if recipient.replied_at is None or received < recipient.replied_at:
        recipient.replied_at = received
    if recipient.delivered_at is None and recipient.read_at is None and not recipient.delivery_inferred:
        recipient.delivery_inferred = True
        recipient.delivery_inferred_at = received
    if (
        message.type is MessageType.TEXT
        and message.wa_event_id is not None
        and is_opt_out_keyword(message.body, settings.opt_out_keywords)
    ):
        await session.execute(
            insert(Outcome)
            .values(
                campaign_recipient_id=recipient.id,
                conversation_id=message.conversation_id,
                contact_id=message.contact_id,
                type=OutcomeType.OPT_OUT,
                source=OutcomeSource.KEYWORD,
                occurred_at=received,
                wa_event_id=message.wa_event_id,
            )
            .on_conflict_do_nothing(index_elements=[Outcome.wa_event_id])
        )
        await refresh_recipient_outcome(session, recipient)
    await log_action(
        session,
        user,
        "message.attribution_confirmed",
        "message",
        message.id,
        {
            "from": previous.value,
            "campaign_recipient_id": recipient.id,
            "campaign_id": recipient.campaign_id,
            "reason": note,
        },
    )
    return message


def _already_decided(message: Message, decision: Decision, recipient_id: int | None) -> bool:
    if message.attribution_source is not AttributionSource.OPERATOR:
        return False
    if decision == "reject":
        return message.correlation is Correlation.REJECTED
    return message.correlation is Correlation.MANUAL and recipient_id in (None, message.campaign_recipient_id)


def _reviewed(message: Message, user: User, now: datetime, reason: str) -> None:
    message.attribution_source = AttributionSource.OPERATOR
    message.attribution_reviewed_by_id = user.id
    message.attribution_reviewed_at = now
    message.needs_review = False
    message.review_reason = reason
