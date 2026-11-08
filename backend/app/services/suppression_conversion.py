"""D22.2: conversão das supressões `undeliverable` antigas (regra anterior do 131026) em bloqueio técnico.

Antes da revisão do M2, o 131026 na resposta do envio gravava uma supressão global
(`reason=undeliverable`, `source=webhook_error`, nota "Erro 131026 no envio (recipient N)"). Hoje o 131026 é
bloqueio técnico temporário, sem mexer no consentimento (services/delivery_blocks.py). Este módulo identifica
as linhas antigas que podem ser convertidas e, só com `apply=True`, converte.

Critérios ESTRITOS: uma supressão só é convertível se TODOS valerem:
1. reason = undeliverable e source = webhook_error;
2. a nota é exatamente a da regra antiga para 131026 e aponta um recipient que existe, tem last_error_code
   131026 e é do mesmo contato do telefone suprimido (variantes BR);
3. o telefone casa com exatamente UM contato;
4. NENHUMA evidência de opt-out do contato: opt_in_status opted_out ou opted_out_at; auditoria
   contact.opt_out; desfecho opt_out; mensagem recebida com palavra ou botão de descadastramento;
   candidato de supressão do histórico (qualquer status); recipient com erro 131050.
Na dúvida, a supressão fica. Uma supressão com evidência válida de opt-out NUNCA é removida.

Conversão (só com apply): apaga a linha de `suppressions`, grava o bloqueio técnico a partir de AGORA
(conservador: UNDELIVERABLE_BLOCK_DAYS a contar da conversão) e audita `suppression.convert_to_delivery_block`
com a cópia integral da linha removida (permite restaurar). opt_in_status não muda. Nada aqui faz commit.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import (
    AuditLog,
    CampaignRecipient,
    Contact,
    Message,
    Outcome,
    Suppression,
    SuppressionCandidate,
)
from app.models.enums import (
    MessageDirection,
    OptInStatus,
    OutcomeType,
    SuppressionReason,
    SuppressionSource,
)
from app.services.audit import log_action
from app.services.delivery_blocks import UNDELIVERABLE_CODE, block_delivery
from app.services.phone import br_variants
from app.services.reply_rules import is_opt_out_button, is_opt_out_keyword

LEGACY_NOTE = re.compile(rf"Erro {UNDELIVERABLE_CODE} no envio \(recipient (\d+)\)")
MARKETING_OPT_OUT_CODE = 131050


class Verdict(StrEnum):
    CONVERTIBLE = "convertible"
    KEEP_OPT_OUT_EVIDENCE = "keep_opt_out_evidence"
    KEEP_NO_131026_EVIDENCE = "keep_no_131026_evidence"
    KEEP_NO_CONTACT = "keep_no_contact"
    KEEP_AMBIGUOUS_CONTACT = "keep_ambiguous_contact"


@dataclass
class Item:
    suppression_id: int
    verdict: Verdict
    contact_id: int | None = None
    evidence: list[str] = field(default_factory=list)  # só códigos, nunca telefone ou texto


@dataclass
class Report:
    items: list[Item]
    applied: bool

    @property
    def counts(self) -> dict[str, int]:
        return dict(Counter(item.verdict.value for item in self.items))

    @property
    def evidence_counts(self) -> dict[str, int]:
        return dict(Counter(code for item in self.items for code in item.evidence))


async def _opt_out_evidence(session: AsyncSession, settings: Settings, contact: Contact) -> list[str]:
    found: list[str] = []
    if contact.opt_in_status is OptInStatus.OPTED_OUT or contact.opted_out_at is not None:
        found.append("contact_opted_out")
    checks = {
        "audit_contact_opt_out": select(AuditLog.id).where(
            AuditLog.action == "contact.opt_out",
            AuditLog.entity == "contact",
            AuditLog.entity_id == str(contact.id),
        ),
        "outcome_opt_out": select(Outcome.id).where(
            Outcome.contact_id == contact.id, Outcome.type == OutcomeType.OPT_OUT
        ),
        "history_candidate": select(SuppressionCandidate.id).where(
            SuppressionCandidate.contact_id == contact.id
        ),
        "error_131050": select(CampaignRecipient.id).where(
            CampaignRecipient.contact_id == contact.id,
            CampaignRecipient.last_error_code == MARKETING_OPT_OUT_CODE,
        ),
    }
    for code, statement in checks.items():
        if await session.scalar(select(exists(statement))):
            found.append(code)
    bodies = await session.scalars(
        select(Message.body).where(
            Message.contact_id == contact.id,
            # Direção desconhecida do histórico (M8.0) também conta: aqui o erro seguro é manter a supressão.
            Message.direction.in_((MessageDirection.IN, MessageDirection.UNKNOWN)),
            Message.body.is_not(None),
        )
    )
    # Botão OU palavra: a regra do botão é mais larga ("parar", "sair"...), o que só aumenta o que fica.
    if any(is_opt_out_button(body) or is_opt_out_keyword(body, settings.opt_out_keywords) for body in bodies):
        found.append("inbound_opt_out_text")
    return found


async def classify(session: AsyncSession, settings: Settings, suppression: Suppression) -> Item:
    item = Item(suppression_id=suppression.id, verdict=Verdict.KEEP_NO_131026_EVIDENCE)
    contacts = list(
        await session.scalars(
            select(Contact).where(Contact.phone_e164.in_(br_variants(suppression.phone_e164)))
        )
    )
    if not contacts:
        item.verdict = Verdict.KEEP_NO_CONTACT
        return item
    if len(contacts) > 1:
        item.verdict = Verdict.KEEP_AMBIGUOUS_CONTACT
        return item
    contact = contacts[0]
    item.contact_id = contact.id
    # A evidência de opt-out vem antes de tudo: com ela, a linha fica, qualquer que seja a nota.
    item.evidence = await _opt_out_evidence(session, settings, contact)
    if item.evidence:
        item.verdict = Verdict.KEEP_OPT_OUT_EVIDENCE
        return item
    match = LEGACY_NOTE.fullmatch((suppression.note or "").strip())
    if match is None:
        return item
    recipient = await session.get(CampaignRecipient, int(match.group(1)))
    if (
        recipient is None
        or recipient.contact_id != contact.id
        or recipient.last_error_code != UNDELIVERABLE_CODE
    ):
        return item
    item.verdict = Verdict.CONVERTIBLE
    return item


async def convert_legacy_undeliverable(
    session: AsyncSession, settings: Settings, *, now: datetime, apply: bool = False
) -> Report:
    """Classifica todas as supressões undeliverable/webhook_error; com apply, converte as convertíveis."""
    suppressions = list(
        await session.scalars(
            select(Suppression)
            .where(
                Suppression.reason == SuppressionReason.UNDELIVERABLE,
                Suppression.source == SuppressionSource.WEBHOOK_ERROR,
            )
            .order_by(Suppression.id)
            .with_for_update()
        )
    )
    items = [await classify(session, settings, suppression) for suppression in suppressions]
    if apply:
        by_id = {suppression.id: suppression for suppression in suppressions}
        for item in items:
            if item.verdict is Verdict.CONVERTIBLE:
                await _convert(session, settings, by_id[item.suppression_id], item, now)
    return Report(items=items, applied=apply)


async def _convert(
    session: AsyncSession, settings: Settings, suppression: Suppression, item: Item, now: datetime
) -> None:
    assert item.contact_id is not None
    contact = await session.get(Contact, item.contact_id, with_for_update=True)
    assert contact is not None
    removed = {
        "id": suppression.id,
        "phone_e164": suppression.phone_e164,
        "reason": suppression.reason,
        "source": suppression.source,
        "note": suppression.note,
        "created_at": suppression.created_at.isoformat() if suppression.created_at else None,
    }
    await session.delete(suppression)
    await block_delivery(
        session,
        contact,
        code=UNDELIVERABLE_CODE,
        at=now,
        days=settings.undeliverable_block_days,
        origin="legacy_suppression_conversion",
    )
    await log_action(
        session,
        None,
        "suppression.convert_to_delivery_block",
        "suppression",
        suppression.id,
        {"removed": removed, "contact_id": contact.id, "consent_changed": False, "rule": "D22.2"},
    )
    await session.flush()
