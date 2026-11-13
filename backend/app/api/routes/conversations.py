"""Inbox (B12/F05): lista de conversas, mensagens de uma conversa e revisão da atribuição de respostas.

Qualquer usuário autenticado lê. A única mutação é a revisão da atribuição (confirmar ou rejeitar uma resposta
inferida, ambígua ou fraca), por admin, analista ou operador, auditada. Nada aqui marca como lida, processa
eventos ou envia mensagem.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import aliased

from app.api.deps import CurrentUser, OperatorUser, SessionDep, SettingsDep
from app.core.errors import AppError
from app.models import Contact, Conversation, Message
from app.models.enums import Correlation, MessageType
from app.schemas.conversations import (
    AttributionCampaign,
    AttributionReviewIn,
    AttributionState,
    ConversationContact,
    ConversationOut,
    ConversationPage,
    LastMessage,
    MessageAttribution,
    MessageOut,
    MessagePage,
)
from app.services.reply_attribution import (
    REVIEWABLE,
    CandidateInfo,
    candidate_ids,
    candidates_info,
    review_attribution,
)

router = APIRouter(tags=["conversations"])

PageQuery = Annotated[int, Query(ge=1)]
PageSizeQuery = Annotated[int, Query(ge=1, le=100)]
PREVIEW_CHARS = 140


def _preview(body: str | None) -> str | None:
    if body is None:
        return None
    flat = " ".join(body.split())
    return flat if len(flat) <= PREVIEW_CHARS else flat[: PREVIEW_CHARS - 1] + "…"


@router.get("/conversations", response_model=ConversationPage)
async def list_conversations(
    _user: CurrentUser,
    session: SessionDep,
    q: str | None = None,
    window_open: bool | None = None,
    page: PageQuery = 1,
    page_size: PageSizeQuery = 30,
) -> ConversationPage:
    now = datetime.now(UTC)
    filters: list[ColumnElement[bool]] = []
    if q and q.strip():
        term = q.strip()
        digits = "".join(ch for ch in term if ch.isdigit())
        conditions: list[ColumnElement[bool]] = [Contact.name.ilike(f"%{term}%")]
        if digits:
            conditions.append(Contact.phone_e164.contains(digits))
        filters.append(or_(*conditions))
    if window_open is not None:
        is_open = Conversation.window_expires_at > now
        filters.append(is_open if window_open else or_(Conversation.window_expires_at.is_(None), ~is_open))

    base = select(Conversation).join(Contact, Contact.id == Conversation.contact_id).where(*filters)
    total = await session.scalar(select(func.count()).select_from(base.subquery())) or 0

    last = aliased(Message)
    latest_id = (
        select(last.id)
        .where(last.conversation_id == Conversation.id)
        .order_by(last.wa_timestamp.desc().nulls_last(), last.id.desc())
        .limit(1)
        .correlate(Conversation)
        .scalar_subquery()
    )
    count = (
        select(func.count(last.id)).where(last.conversation_id == Conversation.id).correlate(Conversation)
    ).scalar_subquery()
    rows = (
        await session.execute(
            select(Conversation, Contact, Message, count.label("message_count"))
            .join(Contact, Contact.id == Conversation.contact_id)
            .outerjoin(Message, Message.id == latest_id)
            .where(*filters)
            .order_by(Conversation.last_message_at.desc().nulls_last(), Conversation.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    items = [
        ConversationOut(
            id=conversation.id,
            contact=ConversationContact(id=contact.id, name=contact.name, phone_e164=contact.phone_e164),
            last_message_at=conversation.last_message_at,
            last_inbound_at=conversation.last_inbound_at,
            window_expires_at=conversation.window_expires_at,
            window_open=bool(conversation.window_expires_at and conversation.window_expires_at > now),
            unread_count=conversation.unread_count,
            message_count=int(message_count or 0),
            last_message=(
                LastMessage(
                    direction=message.direction,
                    type=message.type,
                    preview=_preview(message.body),
                    wa_timestamp=message.wa_timestamp,
                )
                if message is not None
                else None
            ),
        )
        for conversation, contact, message, message_count in rows
    ]
    return ConversationPage(items=items, total=total, page=page, page_size=page_size)


@router.get("/conversations/{conversation_id}/messages", response_model=MessagePage)
async def list_messages(
    conversation_id: int,
    _user: CurrentUser,
    session: SessionDep,
    page: PageQuery = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> MessagePage:
    if await session.get(Conversation, conversation_id) is None:
        raise AppError("conversation_not_found", "Conversa não encontrada.", status_code=404)
    where = Message.conversation_id == conversation_id
    total = await session.scalar(select(func.count()).select_from(Message).where(where)) or 0
    messages = list(
        await session.scalars(
            select(Message)
            .where(where)
            .order_by(Message.wa_timestamp.desc().nulls_last(), Message.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return MessagePage(
        conversation_id=conversation_id,
        items=await _with_attribution(session, messages),
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/messages/{message_id}/attribution", response_model=MessageOut)
async def review_message_attribution(
    message_id: int, body: AttributionReviewIn, user: OperatorUser, session: SessionDep, settings: SettingsDep
) -> MessageOut:
    """Confirma (escolhendo a campanha, se ambígua) ou rejeita a atribuição sugerida de uma resposta."""
    message = await review_attribution(
        session,
        settings,
        message_id,
        user=user,
        decision=body.decision,
        recipient_id=body.campaign_recipient_id,
        reason=body.reason,
        now=datetime.now(UTC),
    )
    await session.commit()
    await session.refresh(message)
    (out,) = await _with_attribution(session, [message])
    return out


_STATE: dict[Correlation, AttributionState] = {
    Correlation.STRONG: "confirmed",
    Correlation.MANUAL: "confirmed_by_user",
    Correlation.INFERRED: "inferred",
    Correlation.AMBIGUOUS: "ambiguous",
    Correlation.WEAK: "possible",
    Correlation.CONFLICT: "conflict",
    Correlation.REJECTED: "rejected",
}


def _campaign(info: CandidateInfo | None) -> AttributionCampaign | None:
    if info is None:
        return None
    return AttributionCampaign(
        campaign_recipient_id=info.recipient_id,
        campaign_id=info.campaign_id,
        campaign_name=info.campaign_name,
        sent_at=info.sent_at,
    )


async def _with_attribution(session: SessionDep, messages: list[Message]) -> list[MessageOut]:
    """Mensagens com a atribuição legível (campanha atribuída ou candidatas), numa consulta só."""
    ids: set[int] = set()
    for message in messages:
        if message.campaign_recipient_id is not None:
            ids.add(message.campaign_recipient_id)
        ids.update(candidate_ids(message))
    info = await candidates_info(session, ids)
    items = []
    for message in messages:
        out = MessageOut.model_validate(message)
        if message.type is MessageType.REACTION and message.body is None:
            out.body = _legacy_reaction_emoji(message)
        state = _STATE.get(message.correlation) if message.correlation else None
        if state is not None:
            if state == "confirmed" and message.type is MessageType.REACTION:
                state = "reaction"
            assigned = message.campaign_recipient_id or message.candidate_recipient_id
            out.attribution = MessageAttribution(
                state=state,
                source=message.attribution_source,
                campaign=_campaign(info.get(assigned)) if assigned is not None else None,
                candidates=[c for c in (_campaign(info.get(rid)) for rid in candidate_ids(message)) if c],
                reviewable=message.correlation in REVIEWABLE and message.type is not MessageType.REACTION,
                reviewed_at=message.attribution_reviewed_at,
            )
        items.append(out)
    return items


def _legacy_reaction_emoji(message: Message) -> str | None:
    """Reação gravada antes da revisão da D15 (body vazio): o emoji vem do JSON do evento guardado na
    mensagem. Só exibição; nada é regravado. Emoji vazio continua sendo reação removida."""
    payload = message.payload if isinstance(message.payload, dict) else {}
    item = payload.get("message")
    reaction = item.get("reaction") if isinstance(item, dict) else None
    emoji = reaction.get("emoji") if isinstance(reaction, dict) else None
    return emoji[:16] if isinstance(emoji, str) and emoji else None
