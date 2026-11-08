"""Agenda do app WhatsApp Business (`smb_app_state_sync`, M8.6, PLANO_M8 §3.8).

Regras:
- canal conferido: o `phone_number_id` do envelope tem de ser o do canal configurado; sem prova → revisão;
- identidade suficiente = telefone válido (só dígitos, 8 a 15). O contato é achado pelas regras de sempre
  (wa_id guardado e variantes BR do 9º dígito); se não existir e a ação for `add`, nasce SEM consentimento
  (`opt_in_status = unknown`), como qualquer contato criado por evento;
- ordem: só uma ação com horário do provedor MAIS NOVO muda o estado; no empate, `remove` vence `add` (as
  duas ordens de chegada terminam iguais). Reentrega idêntica nem chega aqui (`ss:` + SHA do item);
- `remove` só marca a linha: contato, mensagens, auditoria, consentimento e supressões ficam como estão.
  Remoção de número desconhecido vira uma marca (sem criar contato), para um `add` mais antigo chegando
  depois não o recriar;
- o nome do app fica em `contact_app_entries`, nunca em `contacts.name`: cadastro do Pulso e dado do app
  não se misturam;
- nada aqui cria, restaura ou remove opt-in ou supressão;
- logs e auditoria: só ids e códigos. Nunca telefone, nome ou texto.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import get_logger
from app.models import ContactAppEntry, WaEvent
from app.models.enums import AppContactState, WaEventResult
from app.services.audit import log_action
from app.services.contacts import find_contact_by_wa
from app.services.history_apply import configured_channel
from app.services.inbound import Projection, contact_for_wa
from app.services.phone import canonical_br
from app.webhooks.parser import STATE_SYNC_ACTIONS, StateSyncInfo

logger = get_logger(__name__)

_RANK = {AppContactState.PRESENT: 0, AppContactState.REMOVED: 1}


def _review(detail: str) -> Projection:
    return Projection(WaEventResult.NEEDS_REVIEW, detail)


async def apply_state_sync(
    session: AsyncSession, settings: Settings, event: WaEvent, info: StateSyncInfo
) -> Projection:
    if info.item_type != "contact":
        return Projection(WaEventResult.RECORDED, "state_sync_type_ignored")
    expected = configured_channel(settings)
    if expected is None or info.channel_id is None:
        return _review("state_sync_channel_unverifiable")
    if info.channel_id != expected.phone_number_id:
        logger.warning("state_sync_channel_mismatch", wa_event_id=event.id)
        return _review("state_sync_channel_mismatch")
    if info.action not in STATE_SYNC_ACTIONS:
        return _review("state_sync_action_unknown")
    if info.occurred_at is None:
        return _review("state_sync_without_timestamp")
    if info.phone is None:
        return _review("state_sync_contact_unidentified")

    target = AppContactState.PRESENT if info.action == "add" else AppContactState.REMOVED
    phone = canonical_br(info.phone)
    entry = await session.scalar(
        select(ContactAppEntry)
        .where(ContactAppEntry.channel_id == info.channel_id, ContactAppEntry.phone_e164 == phone)
        .with_for_update()
    )
    if entry is not None and (info.occurred_at, _RANK[target]) <= (entry.last_action_at, _RANK[entry.state]):
        return Projection(WaEventResult.RECORDED, "state_sync_stale")

    contact = await find_contact_by_wa(session, info.phone)
    if contact is None and target is AppContactState.PRESENT:
        contact = await contact_for_wa(session, info.phone)
    if target is AppContactState.PRESENT and contact is None:
        return _review("state_sync_contact_unidentified")
    if entry is None:
        entry = ContactAppEntry(channel_id=info.channel_id, phone_e164=phone)
        session.add(entry)
    entry.contact_id = contact.id if contact is not None else entry.contact_id
    entry.state = target
    entry.last_action_at = info.occurred_at
    if target is AppContactState.PRESENT:
        entry.full_name, entry.first_name, entry.removed_at = info.full_name, info.first_name, None
    else:
        entry.removed_at = info.occurred_at
    await session.flush()
    await log_action(
        session,
        None,
        f"contact_app_sync.{info.action}",
        "contact_app_entry",
        entry.id,
        {
            "contact_id": entry.contact_id,
            "wa_event_id": event.id,
            "unknown_fields": list(info.unknown_fields),
        },
    )
    logger.info("state_sync_applied", entry_id=entry.id, action=info.action)
    return Projection(WaEventResult.RECORDED, f"state_sync_{info.action}")
