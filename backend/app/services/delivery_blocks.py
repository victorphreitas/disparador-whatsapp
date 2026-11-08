"""Bloqueio técnico de entrega (131026), separado da supressão por consentimento.

A Meta descreve o 131026 como impossibilidade técnica de entrega: o número não usa WhatsApp, o usuário não
aceitou os termos novos ou usa uma versão antiga do app. É algo que o próprio usuário pode resolver, e não é
uma retirada de consentimento. Por isso o 131026:
- NÃO cria linha em `suppressions` (que é a lista de quem não quer receber) e NÃO muda `opt_in_status`;
- bloqueia novos envios ao contato por UNDELIVERABLE_BLOCK_DAYS (`contacts.delivery_blocked_until`), para não
  insistir num número que não recebe;
- é liberado antes do prazo por prova de que o número recebe: mensagem recebida do contato ou status
  delivered/read de uma mensagem, desde que POSTERIORES ao bloqueio (evento atrasado não libera).

Já o 131050 ("o usuário escolheu parar de receber marketing desta empresa") é preferência do usuário e
continua gerando supressão `marketing_opt_out` (services/contacts.add_suppression), com a evidência na nota.
Tudo é auditado. Nada aqui faz commit.
"""

from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Contact
from app.services.audit import log_action

UNDELIVERABLE_CODE = 131026


def is_delivery_blocked(contact: Contact, now: datetime) -> bool:
    return contact.delivery_blocked_until is not None and contact.delivery_blocked_until > now


async def block_delivery(
    session: AsyncSession,
    contact: Contact,
    *,
    code: int,
    at: datetime,
    days: int,
    origin: str,
    recipient_id: int | None = None,
    wa_event_id: int | None = None,
) -> bool:
    """Estende (nunca encurta) o bloqueio. Devolve True se o prazo mudou. Idempotente para o mesmo evento."""
    until = at + timedelta(days=days)
    if contact.delivery_blocked_until is not None and contact.delivery_blocked_until >= until:
        return False
    contact.delivery_blocked_until = until
    contact.delivery_block_code = code
    contact.delivery_blocked_at = at
    await log_action(
        session,
        None,
        "contact.delivery_block",
        "contact",
        contact.id,
        {
            "code": code,
            "until": until.isoformat(),
            "origin": origin,
            "recipient_id": recipient_id,
            "wa_event_id": wa_event_id,
            "consent_changed": False,
        },
    )
    return True


async def clear_delivery_block(
    session: AsyncSession, contact: Contact, *, at: datetime, evidence: str, wa_event_id: int | None = None
) -> bool:
    """Libera o bloqueio só com prova de entrega POSTERIOR a ele. Devolve True se liberou."""
    if contact.delivery_blocked_until is None:
        return False
    if contact.delivery_blocked_at is not None and at <= contact.delivery_blocked_at:
        return False
    previous = contact.delivery_blocked_until
    contact.delivery_blocked_until = None
    await log_action(
        session,
        None,
        "contact.delivery_unblock",
        "contact",
        contact.id,
        {
            "code": contact.delivery_block_code,
            "previous_until": previous.isoformat(),
            "evidence": evidence,
            "wa_event_id": wa_event_id,
        },
    )
    return True
