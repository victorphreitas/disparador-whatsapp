"""Projeção dos webhooks de status em campaign_recipients e messages (M2.3, regras 4 e 6 do CLAUDE.md).

Estados que ficam distintos:
- aceito pelo provedor: recipient 'sent' (tem wamid) e mensagem 'pending' (o sender grava assim);
- enviado: mensagem 'sent' (webhook sent);
- entrega confirmada: recipient 'delivered'/'read' com delivered_at (webhook delivered, ou read, que a
  implica);
- entrega inferida: delivery_inferred (resposta correlacionada sem delivered/read). Nunca muda status nem
  delivered_at, e nunca conta como confirmada;
- lido: recipient 'read';
- falha definitiva: recipient 'failed' (ou 'deferred' uma única vez para 131049 em campanha não terminal);
  131050 suprime (preferência do usuário); 131026 só bloqueia o contato por um tempo (falha técnica, sem
  supressão nem mudança de consentimento);
- desconhecido: recipient 'unknown' — só sai daí pelo webhook com o callback r:<id> (reconciliação).

Só avança: sent < delivered < read. 'failed' depois de delivered/read é ignorado; delivered/read depois de
'failed'/'deferred' vence (há prova de entrega). Fora de ordem e repetido não regridem nem duplicam.
D14: campanha concluída ou cancelada nunca é reaberta; um 131049 tardio vira 'failed'.
Nada aqui faz commit nem loga dados pessoais.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import Campaign, CampaignRecipient, Contact, Message, Template
from app.models.enums import (
    CampaignStatus,
    MessageDirection,
    MessageOrigin,
    MessageStatus,
    MessageType,
    RecipientStatus,
    SuppressionReason,
    SuppressionSource,
    TemplateCategory,
    WaEventResult,
)
from app.providers.errors import error_from_item
from app.providers.types import ErrorKind
from app.services.contacts import add_suppression
from app.services.conversations import upsert_conversation
from app.services.delivery_blocks import UNDELIVERABLE_CODE, block_delivery, clear_delivery_block
from app.services.phone import br_variants
from app.services.templates import render_preview
from app.webhooks.parser import StatusInfo

CALLBACK = re.compile(r"r:([0-9]{1,18})")
_RANK = {"sent": 1, "delivered": 2, "read": 3}
_RECIPIENT_RANK = {RecipientStatus.SENT: 1, RecipientStatus.DELIVERED: 2, RecipientStatus.READ: 3}
_MESSAGE_RANK = {
    MessageStatus.PENDING: 0,
    MessageStatus.SENT: 1,
    MessageStatus.DELIVERED: 2,
    MessageStatus.READ: 3,
}
# Campanha que ainda pode reenviar um 131049 (D14: concluída/cancelada nunca reabre).
_DEFERRABLE_CAMPAIGN = (CampaignStatus.RUNNING, CampaignStatus.PAUSED, CampaignStatus.SCHEDULED)


@dataclass(frozen=True)
class Projection:
    result: WaEventResult
    detail: str | None = None
    recipient_id: int | None = None


def _min(current: datetime | None, new: datetime) -> datetime:
    return new if current is None or new < current else current


def callback_recipient_id(callback: str | None) -> int | None:
    match = CALLBACK.fullmatch(callback or "")
    return int(match.group(1)) if match else None


async def apply_status(
    session: AsyncSession,
    settings: Settings,
    info: StatusInfo,
    now: datetime,
    wa_event_id: int | None = None,
) -> Projection:
    recipient = await session.scalar(
        select(CampaignRecipient).where(CampaignRecipient.wamid == info.wamid).with_for_update()
    )
    if recipient is None:
        recipient_id = callback_recipient_id(info.callback_data)
        if recipient_id is not None:
            return await _by_callback(session, settings, info, recipient_id, now, wa_event_id)
        message = await _message(session, info.wamid)
        if message is None:
            return Projection(WaEventResult.UNMATCHED, "wamid_unknown")
        await _delivery_proof(session, message.contact_id, info, wa_event_id)
        return Projection(*_apply_to_message(message, info))
    message = await _message(session, info.wamid)
    if message is not None:
        _apply_to_message(message, info)
    await _delivery_proof(session, recipient.contact_id, info, wa_event_id)
    return await _apply_to_recipient(session, settings, recipient, info, now, wa_event_id)


async def _delivery_proof(
    session: AsyncSession, contact_id: int | None, info: StatusInfo, wa_event_id: int | None
) -> None:
    """delivered/read provam que o número recebe: liberam o bloqueio técnico (131026) posterior a eles."""
    if contact_id is None or info.status not in ("delivered", "read"):
        return
    contact = await session.get(Contact, contact_id, with_for_update=True)
    if contact is not None and contact.delivery_blocked_until is not None:
        await clear_delivery_block(
            session, contact, at=info.occurred_at, evidence=f"status_{info.status}", wa_event_id=wa_event_id
        )


async def _message(session: AsyncSession, wamid: str) -> Message | None:
    return await session.scalar(
        select(Message)
        .where(Message.wamid == wamid, Message.direction == MessageDirection.OUT)
        .with_for_update()
    )


def _apply_to_message(message: Message, info: StatusInfo) -> tuple[WaEventResult, str | None]:
    """Status da mensagem só avança; 'failed' só antes de delivered; 'deleted' só registra."""
    current = _MESSAGE_RANK.get(message.status, 0) if message.status is not None else 0
    if info.status == "deleted":
        return WaEventResult.RECORDED, "deleted"
    if info.status == "failed":
        if current >= 2 or message.status is MessageStatus.FAILED:
            return WaEventResult.IGNORED_REGRESSION, "failed_after_delivery"
        message.status = MessageStatus.FAILED
    else:
        new = _RANK[info.status]
        failed = message.status is MessageStatus.FAILED
        if (failed and new < 2) or (not failed and new <= current):
            return WaEventResult.IGNORED_REGRESSION, "older_than_current"
        message.status = MessageStatus(info.status)
    message.status_updated_at = info.occurred_at
    return WaEventResult.APPLIED, None


async def _by_callback(
    session: AsyncSession,
    settings: Settings,
    info: StatusInfo,
    recipient_id: int,
    now: datetime,
    wa_event_id: int | None,
) -> Projection:
    """Sem wamid conhecido, mas com r:<id>. Só reconcilia 'unknown' sem wamid, do mesmo destinatário."""
    recipient = await session.get(CampaignRecipient, recipient_id, with_for_update=True)
    if recipient is None:
        return Projection(WaEventResult.UNMATCHED, "callback_unknown_recipient")
    if recipient.status is RecipientStatus.SENDING and recipient.wamid is None:
        # POST em curso: o sender grava o wamid logo depois. O re-casador tenta de novo.
        return Projection(WaEventResult.UNMATCHED, "callback_in_flight", recipient.id)
    if recipient.wamid is not None:
        return Projection(WaEventResult.CONFLICT, "callback_wamid_mismatch", recipient.id)
    if recipient.status is not RecipientStatus.UNKNOWN:
        return Projection(WaEventResult.CONFLICT, "callback_status_conflict", recipient.id)
    contact = await session.get(Contact, recipient.contact_id) if recipient.contact_id else None
    if contact is None or not _same_phone(contact, info.recipient_wa_id):
        return Projection(WaEventResult.CONFLICT, "callback_recipient_mismatch", recipient.id)
    if info.status == "failed" and not info.errors:
        return Projection(WaEventResult.CONFLICT, "callback_failed_without_error", recipient.id)
    await _reconcile_unknown(session, recipient, contact, info)
    await _delivery_proof(session, contact.id, info, wa_event_id)
    projection = await _apply_to_recipient(session, settings, recipient, info, now, wa_event_id)
    message = await _message(session, info.wamid)
    if message is not None:
        _apply_to_message(message, info)
    return Projection(projection.result, projection.detail or "reconciled_unknown", recipient.id)


def _same_phone(contact: Contact, wa_id: str | None) -> bool:
    if not wa_id:
        return False
    return bool(br_variants(wa_id) & br_variants(contact.phone_e164)) or contact.wa_id == wa_id


async def _reconcile_unknown(
    session: AsyncSession, recipient: CampaignRecipient, contact: Contact, info: StatusInfo
) -> None:
    """'unknown' comprovadamente aceito: ganha o wamid e a mensagem de saída, com o snapshot da tentativa."""
    recipient.wamid = info.wamid
    recipient.wa_id = info.recipient_wa_id
    recipient.sent_at = info.occurred_at
    recipient.status = RecipientStatus.SENT
    recipient.locked_at = None
    if info.recipient_wa_id:
        contact.wa_id = info.recipient_wa_id
    template = await session.get(Template, recipient.template_id) if recipient.template_id else None
    marketing = template is not None and template.category is TemplateCategory.MARKETING
    last = contact.last_marketing_sent_at
    if marketing and (last is None or last < info.occurred_at):
        contact.last_marketing_sent_at = info.occurred_at
    conversation_id = await upsert_conversation(session, contact.id, last_message_at=info.occurred_at)
    body = (
        render_preview(template, recipient.params, recipient.header_media_url)["body"]
        if template is not None
        else None
    )
    await session.execute(
        insert(Message)
        .values(
            wamid=info.wamid,
            conversation_id=conversation_id,
            contact_id=contact.id,
            campaign_recipient_id=recipient.id,
            direction=MessageDirection.OUT,
            origin=MessageOrigin.API,
            type=MessageType.TEMPLATE,
            body=body,
            send_snapshot=recipient.send_snapshot,
            status=MessageStatus.PENDING,
            status_updated_at=info.occurred_at,
            wa_timestamp=info.occurred_at,
        )
        .on_conflict_do_nothing(index_elements=[Message.wamid])
    )


async def _apply_to_recipient(
    session: AsyncSession,
    settings: Settings,
    recipient: CampaignRecipient,
    info: StatusInfo,
    now: datetime,
    wa_event_id: int | None = None,
) -> Projection:
    if info.billable is not None:
        recipient.billable = info.billable
    if info.pricing_category is not None:
        recipient.pricing_category = info.pricing_category
    rid = recipient.id
    if info.status == "deleted":
        return Projection(WaEventResult.RECORDED, "deleted", rid)
    if info.status == "failed":
        return await _apply_failed(session, settings, recipient, info, now, wa_event_id)

    new = _RANK[info.status]
    current = _RECIPIENT_RANK.get(recipient.status)
    # 'expired' com wamid = 131049 encerrado pelo prazo: uma entrega tardia comprovada ainda vence.
    failed = recipient.status in (RecipientStatus.FAILED, RecipientStatus.DEFERRED, RecipientStatus.EXPIRED)
    if current is None and not failed:
        # Linha em estado sem envio (cancelada, suprimida...) com wamid: não se inventa transição.
        return Projection(WaEventResult.CONFLICT, f"status_on_{recipient.status.value}"[:64], rid)
    if failed and new < 2:
        return Projection(WaEventResult.IGNORED_REGRESSION, "sent_after_failure", rid)
    # Horários: o mais antigo visto (fora de ordem não atrasa). read implica entrega.
    if new >= 2:
        recipient.delivered_at = _min(recipient.delivered_at, info.occurred_at)
    if new == 3:
        recipient.read_at = _min(recipient.read_at, info.occurred_at)
    if failed:
        # Prova de entrega vence a falha/adiamento: nunca reenviar algo que chegou.
        previous = recipient.status
        recipient.status = RecipientStatus(info.status)
        recipient.next_attempt_at = None
        detail = (
            "delivery_cancels_defer" if previous is RecipientStatus.DEFERRED else "delivery_overrides_failure"
        )
        return Projection(WaEventResult.APPLIED, detail, rid)
    assert current is not None
    if new > current:
        recipient.status = RecipientStatus(info.status)
        return Projection(WaEventResult.APPLIED, None, rid)
    return Projection(WaEventResult.IGNORED_REGRESSION, "older_than_current", rid)


async def _apply_failed(
    session: AsyncSession,
    settings: Settings,
    recipient: CampaignRecipient,
    info: StatusInfo,
    now: datetime,
    wa_event_id: int | None = None,
) -> Projection:
    rid = recipient.id
    if recipient.status in (RecipientStatus.DELIVERED, RecipientStatus.READ) or recipient.delivered_at:
        return Projection(WaEventResult.IGNORED_REGRESSION, "failed_after_delivery", rid)
    if recipient.status in (RecipientStatus.FAILED, RecipientStatus.DEFERRED, RecipientStatus.EXPIRED):
        return Projection(WaEventResult.RECORDED, "already_failed", rid)
    if recipient.status is not RecipientStatus.SENT:
        return Projection(WaEventResult.CONFLICT, f"failed_on_{recipient.status.value}"[:64], rid)
    error = error_from_item(info.errors[0]) if info.errors else None
    if error is not None:
        recipient.last_error_code = error.code
        recipient.last_error_title = (error.title or error.message or "")[:1000] or None
        recipient.last_error_detail = (error.details or error.message or "")[:2000] or None
    kind = error.kind if error is not None else ErrorKind.UNKNOWN
    if kind is ErrorKind.DEFER_24H:
        campaign = await session.get(Campaign, recipient.campaign_id)
        if campaign is not None and campaign.status in _DEFERRABLE_CAMPAIGN and recipient.deferred_count == 0:
            retry_at = now + timedelta(hours=settings.defer_131049_hours)
            if campaign.send_deadline is not None and retry_at >= campaign.send_deadline:
                # O reenvio cairia depois do prazo final: o conteúdo estaria vencido. Encerra sem reenviar,
                # preservando o 131049 em last_error_*.
                recipient.status = RecipientStatus.EXPIRED
                return Projection(WaEventResult.APPLIED, "expired_131049_deadline", rid)
            recipient.status = RecipientStatus.DEFERRED
            recipient.deferred_count += 1
            recipient.next_attempt_at = retry_at
            return Projection(WaEventResult.APPLIED, "deferred_131049", rid)
        recipient.status = RecipientStatus.FAILED
        recipient.failed_at = info.occurred_at
        detail = "deferred_twice" if recipient.deferred_count else "campaign_terminal"
        return Projection(WaEventResult.APPLIED, f"failed_131049_{detail}", rid)
    recipient.status = RecipientStatus.FAILED
    recipient.failed_at = info.occurred_at
    contact = (
        await session.get(Contact, recipient.contact_id, with_for_update=True)
        if recipient.contact_id is not None
        else None
    )
    if kind is ErrorKind.SUPPRESS_CONTACT and contact is not None and error is not None:
        # 131050: o usuário escolheu parar o marketing desta empresa. Supressão com a evidência na nota.
        await add_suppression(
            session,
            contact.phone_e164,
            reason=SuppressionReason.MARKETING_OPT_OUT,
            source=SuppressionSource.WEBHOOK_ERROR,
            note=(
                f"Erro {error.code} no webhook de status (recipient {rid}, wamid {info.wamid}, "
                f"evento {wa_event_id}, em {info.occurred_at.isoformat()})"
            ),
        )
        return Projection(WaEventResult.APPLIED, "failed_suppressed", rid)
    if kind is ErrorKind.BLOCK_DELIVERY and contact is not None and error is not None:
        # 131026: falha técnica. Bloqueio temporário, sem supressão e sem mexer no consentimento.
        await block_delivery(
            session,
            contact,
            code=error.code or UNDELIVERABLE_CODE,
            at=info.occurred_at,
            days=settings.undeliverable_block_days,
            origin="status_webhook",
            recipient_id=rid,
            wa_event_id=wa_event_id,
        )
        return Projection(WaEventResult.APPLIED, "failed_delivery_blocked", rid)
    return Projection(WaEventResult.APPLIED, None, rid)
