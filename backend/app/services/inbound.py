"""Mensagens recebidas, echoes do app e histórico (M2.2, M2.4, M2.5, M2.8).

Atribuição de uma mensagem recebida a um envio de campanha (D13/D15, revisão de 13/11/2026). A ORIGEM fica em
attribution_source e a CONFIANÇA em correlation; inferência nunca vira confirmação sozinha:
- FORTE (confirmada): context.id aponta para uma mensagem de saída da campanha DESTE contato e, se for botão,
  o botão confere com o snapshot imutável daquela mensagem (payload Pulso r{id}|b{índice} e texto); ou é uma
  REAÇÃO cujo reaction.message_id é o wamid desse envio. Resposta forte entra em "Responderam" (replied_at,
  desfecho); reação forte entra só em "Reagiram" (nunca em replied_at nem em desfecho). Ambas podem inferir
  entrega (delivery_inferred).
- CONFLITO: evidências contraditórias (payload x context, texto x snapshot, botão sem context, sem snapshot,
  context de outro contato). Vai para revisão (needs_review), sem desfecho.
- Citação de OUTRA mensagem (context.id que não é envio de campanha): vínculo explícito com outro assunto,
  NENHUMA atribuição.
- Sem context (dedução temporal, attribution_source=time_window), só envios ACEITOS (sent/delivered/read) ao
  contato, anteriores à mensagem:
  - INFERIDA: um único envio nas últimas INFERRED_REPLY_WINDOW_HOURS e nenhuma outra mensagem nossa ao
    contato entre esse envio e a resposta. Guarda a candidata (candidate_recipient_id); conta só em
    "Respostas inferidas", nunca como confirmada nem com desfecho;
  - AMBÍGUA: mais de um envio nessa janela, ou outra mensagem nossa no meio. Guarda as candidatas
    (candidate_recipient_ids) e vai para revisão;
  - FRACA: nenhum envio na janela curta e algum em ATTRIBUTION_WINDOW_DAYS ("possivelmente relacionada"). Com
    um só, ele é a candidata (candidate_recipient_id); com vários, ficam todos em candidate_recipient_ids;
  - NENHUMA: o resto.
- Um usuário confirma (MANUAL) ou rejeita (REJECTED) inferida, ambígua ou fraca: `review_attribution`.

Opt-out (M2.5) vem antes e não depende da correlação nem de button_outcomes: botão de descadastramento ou
texto igual a uma palavra-chave suprime o contato na hora (idempotente, auditado). Nenhuma mensagem informal
reativa o contato e nada é enviado em resposta.

Desfecho: só botão com correlação forte. Vale o último clique pelo horário do evento (não pela chegada);
opt-out tem prioridade absoluta; desfecho manual nunca é sobrescrito; venda nunca é automática (D15b).

Echo (mensagem enviada pelo app WhatsApp Business) e histórico nunca mexem no funil, na janela de 24h nem no
consentimento. Histórico com pedido de saída do contato vira candidato a supressão (D17), que bloqueia
marketing até a conciliação. Nada aqui faz commit nem loga dados pessoais.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import exists, func, or_, select, update
from sqlalchemy.dialects.postgresql import Insert, insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import get_logger
from app.models import (
    CampaignRecipient,
    Contact,
    Conversation,
    Message,
    Outcome,
    SuppressionCandidate,
    WaEvent,
)
from app.models.enums import (
    AttributionSource,
    CandidateAutoResolution,
    CandidateRule,
    Correlation,
    HistoryMessageStatus,
    MediaSource,
    MessageDirection,
    MessageOrigin,
    MessageStatus,
    MessageType,
    OptInStatus,
    OutcomeSource,
    OutcomeType,
    RecipientStatus,
    SuppressionSource,
    WaEventResult,
)
from app.services.contacts import find_contact_by_wa, opt_out
from app.services.conversations import upsert_conversation
from app.services.delivery_blocks import clear_delivery_block
from app.services.delivery_state import Projection
from app.services.history_canonical import configured_channel
from app.services.history_direction import classify_history_direction
from app.services.message_media import record_media
from app.services.phone import br_variants, canonical_br
from app.services.reply_rules import is_opt_out_button, is_opt_out_keyword, suggest_outcome
from app.services.send_snapshot import snapshot_button
from app.services.suppression_candidates import (
    Evidence,
    auto_resolve,
    create_candidate,
    resolve_by_direction,
    suppression_evidence,
    valid_suppression_for,
)
from app.webhooks.parser import EchoInfo, HistoryInfo, InboundInfo, canonical_hash

WINDOW = timedelta(hours=24)
PULSO_PAYLOAD = re.compile(r"r([0-9]{1,18})\|b([0-9]{1,3})")
logger = get_logger(__name__)
_WA_ID = re.compile(r"[0-9]{8,15}")
_DELIVERED = (RecipientStatus.SENT, RecipientStatus.DELIVERED, RecipientStatus.READ)
# Desfechos automáticos; MANUAL (e venda) ficam com a equipe.
_AUTOMATIC = (OutcomeSource.BUTTON, OutcomeSource.KEYWORD)


# Candidatas guardadas numa resposta ambígua (o usuário escolhe entre elas).
MAX_AMBIGUOUS_CANDIDATES = 10


@dataclass(frozen=True)
class Correlated:
    level: Correlation
    recipient: CampaignRecipient | None = None
    button: dict[str, Any] | None = None
    reason: str | None = None
    source: AttributionSource | None = None
    candidates: tuple[int, ...] = ()


def _message_type(value: str) -> MessageType:
    try:
        return MessageType(value)
    except ValueError:
        return MessageType.UNKNOWN


def _insert_or_promote(values: dict[str, Any]) -> Insert:
    """Mensagem ao vivo (API ou echo). Se o mesmo wamid já veio pelo histórico, a linha é PROMOVIDA: o
    evento ao vivo é a prova mais forte e passa a valer (origem, direção, correlação, evento). Linha ao vivo
    existente não muda. Com RETURNING, devolve o id ao inserir ou promover; None se já havia a ao vivo."""
    stmt = insert(Message).values(**values)
    return stmt.on_conflict_do_update(
        index_elements=[Message.wamid],
        set_={key: stmt.excluded[key] for key in values if key != "wamid"} | {"updated_at": func.now()},
        where=Message.origin == MessageOrigin.HISTORY,
    )


async def _history_row(session: AsyncSession, wamid: str) -> int | None:
    """Id da linha do HISTÓRICO com este wamid (que o evento ao vivo vai promover), se houver."""
    return await session.scalar(
        select(Message.id).where(Message.wamid == wamid, Message.origin == MessageOrigin.HISTORY)
    )


# ---------------- contato ----------------


async def _contact_for(
    session: AsyncSession, wa_id: str | None, user_id: str | None = None
) -> Contact | None:
    """Pelo BSUID, pelo wa_id (com variantes BR) ou criado sem consentimento. None se não identificável."""
    if user_id:
        contact = await session.scalar(select(Contact).where(Contact.wa_user_id == user_id))
        if contact is not None:
            return contact
    if not wa_id or not _WA_ID.fullmatch(wa_id):
        return None
    contact = await find_contact_by_wa(session, wa_id)
    if contact is not None:
        return contact
    await session.execute(
        insert(Contact)
        .values(
            phone_e164=canonical_br(wa_id),
            wa_id=wa_id,
            attributes={},
            opt_in_status=OptInStatus.UNKNOWN,
        )
        .on_conflict_do_nothing()
    )
    return await find_contact_by_wa(session, wa_id)


async def contact_for_wa(session: AsyncSession, wa_id: str | None) -> Contact | None:
    """Uso externo (M8.6, agenda do app): as mesmas regras de identidade dos eventos ao vivo."""
    return await _contact_for(session, wa_id)


async def _remember_ids(
    session: AsyncSession, contact: Contact, wa_id: str | None, user_id: str | None, name: str | None
) -> None:
    """Completa wa_id, BSUID e nome se vazios. Nunca toca no consentimento."""
    if wa_id and not contact.wa_id and _WA_ID.fullmatch(wa_id):
        contact.wa_id = wa_id
    if user_id and not contact.wa_user_id:
        taken = await session.scalar(select(exists().where(Contact.wa_user_id == user_id)))
        if not taken:
            contact.wa_user_id = user_id
    if name and not contact.name:
        contact.name = name.strip()[:200] or None


# ---------------- mensagens recebidas ----------------


async def apply_inbound(
    session: AsyncSession, settings: Settings, event: WaEvent, info: InboundInfo
) -> Projection:
    contact = await _contact_for(session, info.from_wa_id, info.from_user_id)
    if contact is None:
        return Projection(WaEventResult.NEEDS_REVIEW, "sender_unidentified")
    await _remember_ids(session, contact, info.from_wa_id, info.from_user_id, info.profile_name)
    if contact.last_inbound_at is None or contact.last_inbound_at < info.occurred_at:
        contact.last_inbound_at = info.occurred_at
    # Mensagem recebida prova que o número usa WhatsApp: libera o bloqueio técnico (131026) anterior a ela.
    await clear_delivery_block(
        session, contact, at=info.occurred_at, evidence="inbound", wa_event_id=event.id
    )

    reply_text = info.button_text or info.interactive_title
    payload = info.button_payload or info.interactive_id
    is_button = info.type in ("button", "interactive") and reply_text is not None
    is_reaction = info.type == MessageType.REACTION.value
    if is_reaction:
        correlated = await _correlate_reaction(session, contact, info)
    else:
        correlated = await _correlate(session, settings, contact, info, is_button, reply_text, payload)

    conversation_id = await upsert_conversation(
        session,
        contact.id,
        last_message_at=info.occurred_at,
        inbound_at=info.occurred_at,
        window_expires_at=info.occurred_at + WINDOW,
    )
    strong = correlated.level is Correlation.STRONG
    single_candidate = correlated.level in (Correlation.WEAK, Correlation.INFERRED)
    promoted_from_history = await _history_row(session, info.id)
    message_id = await session.scalar(
        _insert_or_promote(
            {
                "wamid": info.id,
                "conversation_id": conversation_id,
                "contact_id": contact.id,
                "campaign_recipient_id": correlated.recipient.id if strong and correlated.recipient else None,
                "candidate_recipient_id": (
                    correlated.recipient.id if single_candidate and correlated.recipient else None
                ),
                "candidate_recipient_ids": list(correlated.candidates) or None,
                "direction": MessageDirection.IN,
                "origin": MessageOrigin.API,
                "type": _message_type(info.type),
                "body": info.reaction_emoji if is_reaction else info.text or reply_text,
                "payload": event.data,
                "wa_timestamp": info.occurred_at,
                "context_wamid": info.reaction_message_id if is_reaction else info.context_id,
                "correlation": correlated.level,
                "attribution_source": correlated.source,
                "needs_review": correlated.level in (Correlation.CONFLICT, Correlation.AMBIGUOUS),
                "review_reason": correlated.reason,
                "wa_event_id": event.id,
            }
        ).returning(Message.id)
    )
    if message_id is not None:
        await session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(unread_count=Conversation.unread_count + 1)
        )
    if info.media is not None:
        stored = message_id or await session.scalar(select(Message.id).where(Message.wamid == info.id))
        if stored is not None:
            await record_media(session, stored, info.media, MediaSource.LIVE_WEBHOOK, caption=info.text)

    opted_out = False
    if (is_button and is_opt_out_button(reply_text)) or (
        not is_button and is_opt_out_keyword(info.text, settings.opt_out_keywords)
    ):
        source = SuppressionSource.BUTTON if is_button else SuppressionSource.KEYWORD
        await opt_out(session, contact, source, note=f"Resposta recebida (evento {event.id})")
        opted_out = True

    if promoted_from_history is not None:
        # M8.2: o evento ao vivo prova que a mensagem do histórico era do contato.
        await resolve_by_direction(
            session,
            promoted_from_history,
            MessageDirection.IN,
            Evidence("wa_event", event.id, "inbound"),
            live_opt_out=opted_out,
        )

    recipient = correlated.recipient
    if strong and recipient is not None:
        _infer_delivery(recipient, info.occurred_at)
    if strong and recipient is not None and not is_reaction:
        # Reação comprovada conta em "Reagiram", nunca em "Responderam" nem em desfecho.
        _mark_replied(recipient, info.occurred_at)
        outcome = _outcome_type(correlated.button, reply_text, opted_out, is_button)
        if outcome is not None:
            await _record_outcome(
                session, event, recipient, conversation_id, contact.id, outcome, is_button, info.occurred_at
            )

    if correlated.level is Correlation.CONFLICT:
        return Projection(WaEventResult.NEEDS_REVIEW, correlated.reason, recipient.id if recipient else None)
    detail = f"{correlated.level.value}{'_opt_out' if opted_out else ''}"
    return Projection(WaEventResult.APPLIED, detail, recipient.id if strong and recipient else None)


async def _correlate(
    session: AsyncSession,
    settings: Settings,
    contact: Contact,
    info: InboundInfo,
    is_button: bool,
    reply_text: str | None,
    payload: str | None,
) -> Correlated:
    pulso = PULSO_PAYLOAD.fullmatch(payload or "")
    context = None
    if info.context_id:
        context = await session.scalar(
            select(Message).where(Message.wamid == info.context_id, Message.direction == MessageDirection.OUT)
        )
    campaign_context = context is not None and context.campaign_recipient_id is not None
    if is_button:
        if info.context_id is None:
            return Correlated(Correlation.CONFLICT, reason="button_without_context")
        if not campaign_context:
            # Botão de uma mensagem que não é de campanha (ex.: enviada pelo app): só é conflito se o payload
            # diz que é nosso.
            if pulso:
                return Correlated(Correlation.CONFLICT, reason="payload_context_unknown")
            return Correlated(Correlation.NONE)
    elif not campaign_context:
        if info.context_id is not None:
            # Citou outra mensagem (do app, de outra conversa, desconhecida): vínculo com outro assunto.
            return Correlated(Correlation.NONE, reason="context_not_campaign")
        return await _by_time(session, settings, contact, info)

    assert context is not None and context.campaign_recipient_id is not None
    recipient = await session.get(CampaignRecipient, context.campaign_recipient_id, with_for_update=True)
    if recipient is None:
        return Correlated(Correlation.CONFLICT, reason="context_recipient_missing")
    if recipient.contact_id != contact.id or context.contact_id != contact.id:
        return Correlated(Correlation.CONFLICT, reason="context_other_contact")
    if not is_button:
        return Correlated(Correlation.STRONG, recipient, source=AttributionSource.CONTEXT)

    snapshot = context.send_snapshot
    if not snapshot:
        return Correlated(Correlation.CONFLICT, recipient, reason="snapshot_missing")
    if pulso:
        if int(pulso.group(1)) != recipient.id:
            return Correlated(Correlation.CONFLICT, recipient, reason="payload_context_mismatch")
        button = snapshot_button(snapshot, int(pulso.group(2)))
        if button is None:
            return Correlated(Correlation.CONFLICT, recipient, reason="payload_unknown_button")
        if button.get("payload") != payload:
            return Correlated(Correlation.CONFLICT, recipient, reason="payload_snapshot_mismatch")
        if str(button.get("text") or "").strip() != (reply_text or "").strip():
            return Correlated(Correlation.CONFLICT, recipient, reason="button_text_mismatch")
        return Correlated(Correlation.STRONG, recipient, button, source=AttributionSource.BUTTON)
    buttons = [b for b in snapshot.get("buttons") or [] if isinstance(b, dict)]
    by_payload = [b for b in buttons if payload and b.get("payload") == payload]
    by_text = [b for b in buttons if str(b.get("text") or "").strip() == (reply_text or "").strip()]
    if payload and not by_payload:
        return Correlated(Correlation.CONFLICT, recipient, reason="payload_not_in_snapshot")
    matches = by_payload or by_text
    if len(matches) != 1:
        reason = "button_text_ambiguous" if matches else "button_text_unknown"
        return Correlated(Correlation.CONFLICT, recipient, reason=reason)
    if matches[0] not in by_text:
        return Correlated(Correlation.CONFLICT, recipient, reason="button_text_mismatch")
    return Correlated(Correlation.STRONG, recipient, matches[0], source=AttributionSource.BUTTON)


def _mark_replied(recipient: CampaignRecipient, at: datetime) -> None:
    if recipient.replied_at is None or at < recipient.replied_at:
        recipient.replied_at = at


def _infer_delivery(recipient: CampaignRecipient, at: datetime) -> None:
    """Resposta ou reação comprovada sem delivered/read: entrega inferida (nunca confirmada)."""
    if recipient.delivered_at is None and recipient.read_at is None and not recipient.delivery_inferred:
        recipient.delivery_inferred = True
        recipient.delivery_inferred_at = at


async def _correlate_reaction(session: AsyncSession, contact: Contact, info: InboundInfo) -> Correlated:
    """Reação: comprovada só se reaction.message_id é o wamid de um envio de campanha a ESTE contato."""
    if info.reaction_message_id is None:
        return Correlated(Correlation.NONE, reason="reaction_without_target")
    target = await session.scalar(
        select(Message).where(
            Message.wamid == info.reaction_message_id, Message.direction == MessageDirection.OUT
        )
    )
    if target is None or target.campaign_recipient_id is None:
        return Correlated(Correlation.NONE, reason="reaction_not_campaign")
    recipient = await session.get(CampaignRecipient, target.campaign_recipient_id, with_for_update=True)
    if recipient is None:
        return Correlated(Correlation.CONFLICT, reason="context_recipient_missing")
    if recipient.contact_id != contact.id or target.contact_id != contact.id:
        return Correlated(Correlation.CONFLICT, reason="context_other_contact")
    return Correlated(Correlation.STRONG, recipient, source=AttributionSource.REACTION)


async def _by_time(
    session: AsyncSession, settings: Settings, contact: Contact, info: InboundInfo
) -> Correlated:
    """Sem context: dedução temporal. Inferida, ambígua ou fraca; nunca confirmada."""
    since = info.occurred_at - timedelta(days=settings.attribution_window_days)
    short_since = info.occurred_at - timedelta(hours=settings.inferred_reply_window_hours)
    candidates = list(
        await session.scalars(
            select(CampaignRecipient)
            .where(
                CampaignRecipient.contact_id == contact.id,
                CampaignRecipient.status.in_(_DELIVERED),
                CampaignRecipient.wamid.is_not(None),
                CampaignRecipient.sent_at >= since,
                CampaignRecipient.sent_at <= info.occurred_at,
            )
            .order_by(CampaignRecipient.sent_at.desc(), CampaignRecipient.id.desc())
            .limit(MAX_AMBIGUOUS_CANDIDATES + 1)
        )
    )
    recent = [c for c in candidates if c.sent_at is not None and c.sent_at >= short_since]
    source = AttributionSource.TIME_WINDOW
    if len(recent) > 1:
        ids = tuple(c.id for c in recent[:MAX_AMBIGUOUS_CANDIDATES])
        return Correlated(Correlation.AMBIGUOUS, reason="multiple_campaigns", source=source, candidates=ids)
    if len(recent) == 1:
        only = recent[0]
        if await _other_outbound_between(session, contact.id, only, info.occurred_at):
            return Correlated(
                Correlation.AMBIGUOUS, reason="outbound_after_campaign", source=source, candidates=(only.id,)
            )
        return Correlated(Correlation.INFERRED, only, source=source)
    if len(candidates) == 1:
        return Correlated(Correlation.WEAK, candidates[0], source=source)
    if candidates:
        # Várias campanhas só na janela longa: fica registrada como possível, sem candidata única, para um
        # usuário escolher (ou rejeitar). Fora do funil e da revisão obrigatória.
        ids = tuple(c.id for c in candidates[:MAX_AMBIGUOUS_CANDIDATES])
        return Correlated(
            Correlation.WEAK, reason="multiple_campaigns_long_window", source=source, candidates=ids
        )
    return Correlated(Correlation.NONE)


async def _other_outbound_between(
    session: AsyncSession, contact_id: int, recipient: CampaignRecipient, until: datetime
) -> bool:
    """Outra mensagem NOSSA ao contato (app, envio avulso, outra campanha) entre o envio e a resposta: a
    resposta pode ser para ela. Mensagem que falhou não conta (o contato não a recebeu)."""
    assert recipient.sent_at is not None
    return bool(
        await session.scalar(
            select(
                exists().where(
                    Message.contact_id == contact_id,
                    Message.direction == MessageDirection.OUT,
                    Message.wa_timestamp > recipient.sent_at,
                    Message.wa_timestamp <= until,
                    or_(
                        Message.campaign_recipient_id.is_(None), Message.campaign_recipient_id != recipient.id
                    ),
                    or_(Message.status.is_(None), Message.status != MessageStatus.FAILED),
                )
            )
        )
    )


def _outcome_type(
    button: dict[str, Any] | None, reply_text: str | None, opted_out: bool, is_button: bool
) -> OutcomeType | None:
    if opted_out:
        return OutcomeType.OPT_OUT
    if not is_button or button is None:
        return None
    configured = button.get("outcome")
    try:
        mapped = OutcomeType(configured) if configured else None
    except ValueError:
        mapped = None
    if mapped is None or mapped is OutcomeType.SALE:
        # Sem mapeamento (ou "venda", que nunca é automática): heurística sobre o texto do snapshot.
        return suggest_outcome(str(button.get("text") or reply_text or ""))
    return mapped


async def _record_outcome(
    session: AsyncSession,
    event: WaEvent,
    recipient: CampaignRecipient,
    conversation_id: int,
    contact_id: int,
    outcome: OutcomeType,
    is_button: bool,
    occurred_at: datetime,
) -> None:
    await session.execute(
        insert(Outcome)
        .values(
            campaign_recipient_id=recipient.id,
            conversation_id=conversation_id,
            contact_id=contact_id,
            type=outcome,
            source=OutcomeSource.BUTTON if is_button else OutcomeSource.KEYWORD,
            occurred_at=occurred_at,
            wa_event_id=event.id,
        )
        .on_conflict_do_nothing(index_elements=[Outcome.wa_event_id])
    )
    await refresh_recipient_outcome(session, recipient)


async def refresh_recipient_outcome(session: AsyncSession, recipient: CampaignRecipient) -> None:
    """Desfecho do destinatário: manual intocado; opt-out absoluto; senão o último clique pelo horário."""
    manual = await session.scalar(
        select(
            exists().where(
                Outcome.campaign_recipient_id == recipient.id, Outcome.source == OutcomeSource.MANUAL
            )
        )
    )
    if manual:
        return
    base = select(Outcome).where(
        Outcome.campaign_recipient_id == recipient.id,
        Outcome.source.in_(_AUTOMATIC),
        Outcome.occurred_at.is_not(None),
    )
    chosen = await session.scalar(
        base.where(Outcome.type == OutcomeType.OPT_OUT).order_by(Outcome.occurred_at, Outcome.id).limit(1)
    )
    if chosen is None:
        chosen = await session.scalar(base.order_by(Outcome.occurred_at.desc(), Outcome.id.desc()).limit(1))
    if chosen is not None:
        recipient.outcome = chosen.type
        recipient.outcome_at = chosen.occurred_at


# ---------------- echo do app ----------------


def _echo_problem(settings: Settings, info: EchoInfo) -> str | None:
    """M8.6 (lacuna E2): o echo só é do NOSSO número se o canal do envelope e o `from` conferem."""
    expected = configured_channel(settings)
    if expected is None or info.channel_id is None:
        return "echo_channel_unverifiable"
    if info.channel_id != expected.phone_number_id:
        return "echo_channel_mismatch"
    business = info.business_wa_id or expected.display_number
    if info.from_wa_id is None or business is None:
        return "echo_sender_unverifiable"
    if not br_variants(_digits(info.from_wa_id)) & br_variants(_digits(business)):
        return "echo_sender_mismatch"
    return None


ECHO_TYPE_UNRECOGNIZED = "echo_type_unrecognized"
ECHO_CONTENT_DIVERGENT = "echo_content_divergent"


async def _repeated_echo(
    session: AsyncSession, event: WaEvent, message_id: int, stored: dict[str, Any] | None
) -> Projection:
    """Outro evento de echo para um id já gravado como echo. Conteúdo igual (reentrega com outros bytes ou
    chave antiga `ec:{id}`) → só registro. Conteúdo diferente → a linha NÃO muda (pode ser edição ou
    revogação, formato não documentado): mensagem e evento em revisão."""
    if stored is not None and canonical_hash(stored) == canonical_hash(event.data):
        return Projection(WaEventResult.RECORDED, "echo_duplicate")
    await session.execute(
        update(Message)
        .where(Message.id == message_id)
        .values(
            needs_review=True,
            review_reason=func.coalesce(Message.review_reason, ECHO_CONTENT_DIVERGENT),
            updated_at=func.now(),
        )
    )
    logger.warning("echo_content_divergent", wa_event_id=event.id, message_id=message_id)
    return Projection(WaEventResult.NEEDS_REVIEW, ECHO_CONTENT_DIVERGENT)


def _digits(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())


async def apply_echo(session: AsyncSession, settings: Settings, event: WaEvent, info: EchoInfo) -> Projection:
    """Mensagem enviada pelo app WhatsApp Business: só inbox. Não é envio de campanha nem abre janela.

    M8.6: canal e remetente conferidos antes de qualquer efeito (sem prova → revisão, nada gravado em
    `messages`). Echo de mensagem que o Pulso enviou pela API não muda a linha da API (origem, campanha,
    status): só a linha do histórico é promovida. Mensagem do app nunca recebe campanha."""
    problem = _echo_problem(settings, info)
    if problem is not None:
        logger.warning("echo_refused", wa_event_id=event.id, reason=problem)
        return Projection(WaEventResult.NEEDS_REVIEW, problem)
    contact = await _contact_for(session, info.to_wa_id)
    if contact is None:
        return Projection(WaEventResult.NEEDS_REVIEW, "echo_recipient_unidentified")
    existing = (
        await session.execute(
            select(Message.id, Message.origin, Message.payload).where(Message.wamid == info.id)
        )
    ).one_or_none()
    if existing is not None and existing.origin not in (MessageOrigin.HISTORY, MessageOrigin.APP_ECHO):
        return Projection(WaEventResult.RECORDED, "echo_of_api_message")
    if existing is not None and existing.origin is MessageOrigin.APP_ECHO:
        return await _repeated_echo(session, event, existing.id, existing.payload)
    if _message_type(info.type) is MessageType.UNKNOWN:
        # M8.7: tipo fora do contrato (edição/revogação sem formato documentado, tipo novo). Nada é gravado
        # em `messages`; o evento fica em revisão com o item e o envelope, e pode ser reprojetado depois
        # (services/echo_review).
        logger.warning("echo_type_unrecognized", wa_event_id=event.id)
        return Projection(WaEventResult.NEEDS_REVIEW, ECHO_TYPE_UNRECOGNIZED)
    conversation_id = await upsert_conversation(session, contact.id, last_message_at=info.occurred_at)
    promoted_from_history = await _history_row(session, info.id)
    await session.execute(
        _insert_or_promote(
            {
                "wamid": info.id,
                "conversation_id": conversation_id,
                "contact_id": contact.id,
                "direction": MessageDirection.OUT,
                "origin": MessageOrigin.APP_ECHO,
                "type": _message_type(info.type),
                "body": info.text,
                "payload": event.data,
                "wa_timestamp": info.occurred_at,
                "needs_review": False,
                "review_reason": None,
                "wa_event_id": event.id,
            }
        )
    )
    if info.media is not None:
        stored = await session.scalar(
            select(Message.id).where(Message.wamid == info.id, Message.origin == MessageOrigin.APP_ECHO)
        )
        if stored is not None:
            await record_media(session, stored, info.media, MediaSource.APP_ECHO, caption=info.text)
    if promoted_from_history is not None:
        # M8.2: o echo prova que a mensagem do histórico era do negócio.
        contradictions = await resolve_by_direction(
            session, promoted_from_history, MessageDirection.OUT, Evidence("wa_event", event.id, "echo")
        )
        if contradictions:
            return Projection(WaEventResult.NEEDS_REVIEW, "candidate_decision_contradicted")
    return Projection(WaEventResult.RECORDED, "app_echo")


# ---------------- histórico (coexistência) ----------------


@dataclass(frozen=True)
class HistoryProjection:
    """Resultado da projeção + a categoria do item no checkpoint do chunk (M8.1/M8.2)."""

    projection: Projection
    category: str  # new | duplicate_live | duplicate_import | invalid
    unknown_direction: bool = False


def _history_status(value: str | None) -> HistoryMessageStatus | None:
    try:
        return HistoryMessageStatus(value) if value else None
    except ValueError:
        return None


async def apply_history(
    session: AsyncSession,
    settings: Settings,
    event: WaEvent,
    info: HistoryInfo,
    *,
    history_import_id: int | None = None,
) -> HistoryProjection:
    """Histórico da coexistência: só arquivo da conversa (D17, M8.0, M8.2).

    - Nunca toca funil, desfecho, janela de 24 h, `last_inbound_at`, bloqueio técnico ou consentimento. Só
      `conversations.last_message_at` avança (GREATEST), para a conversa aparecer na ordem certa.
    - Direção só com prova (`history_direction`); sem prova fica UNKNOWN, com revisão.
    - `history_context.status` vai para `history_status`; `status` nunca é tocado (regra 6).
    - Opt-out do contato OU de direção desconhecida → candidato pendente; com supressão válida já existente, o
      candidato nasce resolvido (`already_suppressed`), sem supressão nova. Mensagem do negócio nunca gera
      candidato. Nada aqui cria consentimento.
    - Mesmo wamid já recebido ao vivo: a linha ao vivo prevalece e nada muda.
    """
    contact = await _contact_for(session, info.thread_wa_id)
    if contact is None:
        return HistoryProjection(
            Projection(WaEventResult.NEEDS_REVIEW, "history_contact_unidentified"), "invalid"
        )
    verdict = classify_history_direction(
        from_wa_id=info.from_wa_id,
        to_wa_id=info.to_wa_id,
        thread_wa_id=info.thread_wa_id,
        business_wa_id=info.business_wa_id,
    )
    unknown = verdict.direction is MessageDirection.UNKNOWN
    conversation_id = await upsert_conversation(session, contact.id, last_message_at=info.occurred_at)
    message_id = await session.scalar(
        insert(Message)
        .values(
            wamid=info.id,
            conversation_id=conversation_id,
            contact_id=contact.id,
            direction=verdict.direction,
            origin=MessageOrigin.HISTORY,
            type=_message_type(info.type),
            body=info.text or info.button_text,
            payload=event.data,
            wa_timestamp=info.occurred_at,
            needs_review=unknown,
            review_reason=verdict.reason,
            wa_event_id=event.id,
            history_status=_history_status(info.history_status),
            history_import_id=history_import_id,
        )
        .on_conflict_do_nothing(index_elements=[Message.wamid])
        .returning(Message.id)
    )
    category = "new"
    if message_id is None:
        existing = (
            await session.execute(select(Message.id, Message.origin).where(Message.wamid == info.id))
        ).one()
        if existing.origin is not MessageOrigin.HISTORY:
            # A linha ao vivo prevalece: nenhum campo ao vivo muda (status, direção, origem, corpo). Só os
            # metadados do histórico, se vazios, para o estado final não depender da ordem de chegada.
            reported = _history_status(info.history_status)
            await session.execute(
                update(Message)
                .where(Message.id == existing.id)
                .values(
                    history_status=func.coalesce(Message.history_status, reported),
                    history_import_id=func.coalesce(Message.history_import_id, history_import_id),
                )
            )
            return HistoryProjection(
                Projection(WaEventResult.RECORDED, "history_duplicate_of_live"), "duplicate_live"
            )
        message_id = existing.id
        category = "duplicate_import"
        linked = await session.scalar(
            select(SuppressionCandidate.id).where(SuppressionCandidate.message_id == message_id).limit(1)
        )
        if linked is not None:
            return HistoryProjection(Projection(WaEventResult.RECORDED, "history_duplicate"), category)
    # M8.5: mídia como referência, nunca baixada; reentrega só melhora (message_media).
    source = MediaSource.HISTORY_WEBHOOK if event.webhook_event_id else MediaSource.HISTORY_FILE
    await record_media(session, message_id, info.media, source, caption=info.text)
    flagged = unknown and category == "new"
    if verdict.direction is MessageDirection.OUT:
        return HistoryProjection(Projection(WaEventResult.RECORDED, "history_out"), category)
    rule: CandidateRule | None = None
    if is_opt_out_button(info.button_text):
        rule = CandidateRule.BUTTON
    elif is_opt_out_keyword(info.text, settings.opt_out_keywords):
        rule = CandidateRule.KEYWORD
    if rule is None:
        if unknown:
            return HistoryProjection(
                Projection(WaEventResult.NEEDS_REVIEW, verdict.reason), category, flagged
            )
        return HistoryProjection(Projection(WaEventResult.RECORDED, "history_in"), category)
    candidate = await create_candidate(
        session,
        contact=contact,
        message_id=message_id,
        wa_event_id=event.id,
        occurred_at=info.occurred_at,
        rule=rule,
        history_import_id=history_import_id,
    )
    suppression = await valid_suppression_for(session, contact)
    if suppression is not None:
        await auto_resolve(
            session, candidate, CandidateAutoResolution.ALREADY_SUPPRESSED, suppression_evidence(suppression)
        )
        return HistoryProjection(
            Projection(WaEventResult.RECORDED, "history_opt_out_already_suppressed"), category, flagged
        )
    detail = "history_opt_out_candidate_unknown_direction" if unknown else "history_opt_out_candidate"
    return HistoryProjection(Projection(WaEventResult.NEEDS_REVIEW, detail), category, flagged)
