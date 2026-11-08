"""Opt-out encontrado no histórico (D17): bloqueio provisório de marketing e conciliação.

O histórico nunca muda o funil. Mas um pedido de saída nele não pode ser ignorado: vira candidato `pending`, e
enquanto houver candidato pendente a porta do sender recusa marketing para o contato.

Conciliação HUMANA:
- confirmar → opt-out global definitivo (services/contacts.opt_out), com auditoria;
- descartar → só com justificativa E evidência de consentimento POSTERIOR ao pedido de saída.

Resolução AUTOMÁTICA (M8.2; PLANO_M8 §14.1), sem estados novos, sempre com motivo, data e evidência:
- direção provada `out` (echo do app com o mesmo wamid) → `dismissed` + `direction_out`. Nenhuma supressão é
  tocada: descartar um candidato nunca remove supressão;
- supressão VÁLIDA do contato (opt_out, marketing_opt_out ou manual; bloqueio técnico não conta) já existente
  ou criada depois → `confirmed` + `already_suppressed`, sem criar outra supressão;
- direção provada `in` sem supressão → continua `pending`: a confirmação de um pedido antigo é humana (D17);
- direção desconhecida → continua `pending`.
Decisão humana prevalece: nada automático muda um candidato decidido por pessoa. Evidência posterior que
contradiz a decisão humana fica registrada (auditoria + mensagem em revisão), sem mudar a decisão. A pessoa
pode rever uma decisão automática (confirmar um `direction_out`, descartar um `already_suppressed` com
consentimento posterior). Nada aqui cria opt-in nem mexe em campanha ou desfecho.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import Contact, Message, Suppression, SuppressionCandidate, User
from app.models.enums import (
    CandidateAutoResolution,
    CandidateRule,
    CandidateStatus,
    MessageDirection,
    OptInStatus,
    SuppressionReason,
    SuppressionSource,
)
from app.services.audit import log_action
from app.services.contacts import opt_out
from app.services.phone import br_variants

VALID_SUPPRESSION_REASONS = frozenset(
    {SuppressionReason.OPT_OUT, SuppressionReason.MARKETING_OPT_OUT, SuppressionReason.MANUAL}
)
CONTRADICTION_REVIEW = "candidate_decision_contradicted"
_AUTO_TEXT = {
    CandidateAutoResolution.DIRECTION_OUT: "Resolução automática: a mensagem foi comprovada como do negócio.",
    CandidateAutoResolution.ALREADY_SUPPRESSED: (
        "Resolução automática: o contato já tem supressão válida; nenhuma supressão nova foi criada."
    ),
}

MIN_REASON_LENGTH = 10


async def has_pending_candidate(session: AsyncSession, contact_id: int) -> bool:
    statement = select(
        exists().where(
            SuppressionCandidate.contact_id == contact_id,
            SuppressionCandidate.status == CandidateStatus.PENDING,
        )
    )
    return bool(await session.scalar(statement))


async def create_candidate(
    session: AsyncSession,
    *,
    contact: Contact,
    message_id: int | None,
    wa_event_id: int,
    occurred_at: datetime | None,
    rule: CandidateRule,
    history_import_id: int | None = None,
) -> SuppressionCandidate:
    """Idempotente por evento (UNIQUE wa_event_id). Não faz commit."""
    existing = await session.scalar(
        select(SuppressionCandidate).where(SuppressionCandidate.wa_event_id == wa_event_id)
    )
    if existing is not None:
        return existing
    candidate = SuppressionCandidate(
        contact_id=contact.id,
        message_id=message_id,
        wa_event_id=wa_event_id,
        occurred_at=occurred_at,
        rule=rule,
        status=CandidateStatus.PENDING,
        history_import_id=history_import_id,
    )
    session.add(candidate)
    await session.flush()
    await log_action(
        session,
        None,
        "suppression_candidate.create",
        "suppression_candidate",
        candidate.id,
        {"contact_id": contact.id, "rule": rule, "origin": "history"},
    )
    return candidate


@dataclass(frozen=True)
class Decision:
    candidate: SuppressionCandidate
    changed: bool


def _require_reason(reason: str) -> str:
    cleaned = " ".join(reason.split())
    if len(cleaned) < MIN_REASON_LENGTH:
        raise AppError(
            "reason_required",
            f"Informe a justificativa (pelo menos {MIN_REASON_LENGTH} caracteres).",
            status_code=422,
        )
    return cleaned[:2000]


async def _locked(session: AsyncSession, candidate_id: int) -> SuppressionCandidate:
    candidate = await session.get(SuppressionCandidate, candidate_id, with_for_update=True)
    if candidate is None:
        raise AppError("not_found", "Candidato a supressão não encontrado.", status_code=404)
    return candidate


async def confirm_candidate(session: AsyncSession, candidate_id: int, user: User, reason: str) -> Decision:
    """Supressão global definitiva. Idempotente: confirmar de novo não muda nada. Não faz commit."""
    cleaned = _require_reason(reason)
    candidate = await _locked(session, candidate_id)
    overridden = candidate.auto_resolution
    if candidate.status is CandidateStatus.CONFIRMED and overridden is None:
        return Decision(candidate, changed=False)
    if candidate.status is CandidateStatus.DISMISSED and overridden is None:
        raise AppError("candidate_already_dismissed", "Este candidato já foi descartado.", status_code=409)
    contact = await session.get(Contact, candidate.contact_id, with_for_update=True)
    assert contact is not None
    # A decisão humana é gravada ANTES da supressão: a resolução automática disparada pela supressão nova só
    # alcança os outros candidatos pendentes do contato.
    candidate.status = CandidateStatus.CONFIRMED
    candidate.auto_resolution = None
    candidate.decided_by = user.id
    candidate.decided_at = datetime.now(UTC)
    candidate.reason = cleaned
    await session.flush()
    source = SuppressionSource.BUTTON if candidate.rule is CandidateRule.BUTTON else SuppressionSource.KEYWORD
    suppression = await opt_out(
        session, contact, source, user=user, note=f"Opt-out do histórico (candidato {candidate.id})"
    )
    await log_action(
        session,
        user,
        "suppression_candidate.confirm",
        "suppression_candidate",
        candidate.id,
        {
            "contact_id": contact.id,
            "suppression_id": suppression.id,
            "reason": cleaned,
            "overrides_auto_resolution": overridden,
        },
    )
    await session.flush()
    return Decision(candidate, changed=True)


async def dismiss_candidate(session: AsyncSession, candidate_id: int, user: User, reason: str) -> Decision:
    """Descarte só com consentimento registrado DEPOIS do pedido de saída. Não faz commit."""
    cleaned = _require_reason(reason)
    candidate = await _locked(session, candidate_id)
    overridden = candidate.auto_resolution
    if candidate.status is CandidateStatus.DISMISSED and overridden is None:
        return Decision(candidate, changed=False)
    if candidate.status is CandidateStatus.CONFIRMED and overridden is None:
        raise AppError(
            "candidate_already_confirmed",
            "Este candidato já foi confirmado: o contato está suprimido e não volta por aqui.",
            status_code=409,
        )
    contact = await session.get(Contact, candidate.contact_id)
    assert contact is not None
    later_consent = (
        contact.opt_in_status is OptInStatus.OPTED_IN
        and contact.opt_in_at is not None
        and candidate.occurred_at is not None
        and contact.opt_in_at > candidate.occurred_at
    )
    if not later_consent:
        raise AppError(
            "no_later_consent",
            "Não há consentimento registrado depois do pedido de saída: o candidato só pode ser confirmado.",
            status_code=409,
        )
    # Descartar nunca remove supressão: num `already_suppressed`, a supressão independente continua.
    candidate.status = CandidateStatus.DISMISSED
    candidate.auto_resolution = None
    candidate.decided_by = user.id
    candidate.decided_at = datetime.now(UTC)
    candidate.reason = cleaned
    await log_action(
        session,
        user,
        "suppression_candidate.dismiss",
        "suppression_candidate",
        candidate.id,
        {
            "contact_id": contact.id,
            "opt_in_at": str(contact.opt_in_at),
            "reason": cleaned,
            "overrides_auto_resolution": overridden,
        },
    )
    await session.flush()
    return Decision(candidate, changed=True)


# ---------------- resolução automática (M8.2) ----------------


@dataclass(frozen=True)
class Evidence:
    """Origem da evidência de uma resolução automática: só tipo, id e um rótulo curto (sem dado pessoal)."""

    kind: str  # "wa_event" | "suppression"
    id: int
    label: str  # ex.: "echo", "inbound", "opt_out"

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "id": self.id, "label": self.label}

    def describe(self) -> str:
        return f"{self.kind} {self.id} ({self.label})"


def is_human_decision(candidate: SuppressionCandidate) -> bool:
    return candidate.status is not CandidateStatus.PENDING and candidate.auto_resolution is None


async def valid_suppression_for(session: AsyncSession, contact: Contact) -> Suppression | None:
    """Supressão que equivale a "o contato saiu": opt-out, opt-out de marketing (131050) ou manual."""
    return await session.scalar(
        select(Suppression)
        .where(
            Suppression.phone_e164.in_(br_variants(contact.phone_e164)),
            Suppression.reason.in_(VALID_SUPPRESSION_REASONS),
        )
        .order_by(Suppression.id)
        .limit(1)
    )


def suppression_evidence(suppression: Suppression) -> Evidence:
    return Evidence("suppression", suppression.id, suppression.reason.value)


async def auto_resolve(
    session: AsyncSession,
    candidate: SuppressionCandidate,
    resolution: CandidateAutoResolution,
    evidence: Evidence,
) -> bool:
    """Aplica a resolução automática. Nunca sobre decisão humana; `direction_out` refina um
    `already_suppressed` (a supressão continua). Devolve se mudou algo. Não faz commit."""
    if is_human_decision(candidate) or candidate.auto_resolution is resolution:
        return False
    if candidate.auto_resolution is CandidateAutoResolution.DIRECTION_OUT:
        return False  # mensagem do negócio: nada a confirmar
    previous = {"status": candidate.status.value, "auto_resolution": candidate.auto_resolution}
    candidate.status = (
        CandidateStatus.DISMISSED
        if resolution is CandidateAutoResolution.DIRECTION_OUT
        else CandidateStatus.CONFIRMED
    )
    candidate.auto_resolution = resolution
    candidate.decided_by = None
    candidate.decided_at = datetime.now(UTC)
    candidate.reason = f"{_AUTO_TEXT[resolution]} Evidência: {evidence.describe()}."
    await session.flush()
    await log_action(
        session,
        None,
        "suppression_candidate.auto_resolve",
        "suppression_candidate",
        candidate.id,
        {"auto_resolution": resolution.value, "evidence": evidence.as_dict(), "previous": previous},
    )
    return True


async def record_contradiction(
    session: AsyncSession, candidate: SuppressionCandidate, evidence: Evidence, observed: str
) -> None:
    """Evidência posterior contra uma decisão HUMANA: registra e põe a mensagem em revisão. A decisão fica."""
    await log_action(
        session,
        None,
        "suppression_candidate.contradicted",
        "suppression_candidate",
        candidate.id,
        {"decision": candidate.status.value, "observed": observed, "evidence": evidence.as_dict()},
    )
    if candidate.message_id is not None:
        await session.execute(
            update(Message)
            .where(Message.id == candidate.message_id)
            .values(needs_review=True, review_reason=CONTRADICTION_REVIEW)
        )


async def resolve_by_direction(
    session: AsyncSession,
    message_id: int,
    direction: MessageDirection,
    evidence: Evidence,
    *,
    live_opt_out: bool = False,
) -> int:
    """A direção de uma mensagem do histórico foi PROVADA por um evento ao vivo com o mesmo wamid.

    Devolve quantas contradições com decisão humana foram registradas."""
    candidates = list(
        await session.scalars(
            select(SuppressionCandidate)
            .where(SuppressionCandidate.message_id == message_id)
            .order_by(SuppressionCandidate.id)
            .with_for_update()
        )
    )
    contradictions = 0
    for candidate in candidates:
        human = is_human_decision(candidate)
        if direction is MessageDirection.OUT:
            if human and candidate.status is CandidateStatus.CONFIRMED:
                await record_contradiction(session, candidate, evidence, "direction_out")
                contradictions += 1
            elif not human:
                await auto_resolve(session, candidate, CandidateAutoResolution.DIRECTION_OUT, evidence)
            continue
        if human:
            if live_opt_out and candidate.status is CandidateStatus.DISMISSED:
                await record_contradiction(session, candidate, evidence, "live_opt_out")
                contradictions += 1
            continue
        if candidate.status is CandidateStatus.PENDING:
            contact = await session.get(Contact, candidate.contact_id)
            suppression = await valid_suppression_for(session, contact) if contact else None
            if suppression is not None:
                await auto_resolve(
                    session,
                    candidate,
                    CandidateAutoResolution.ALREADY_SUPPRESSED,
                    suppression_evidence(suppression),
                )
    return contradictions


async def resolve_for_suppression(session: AsyncSession, suppression: Suppression) -> int:
    """Supressão válida nova: os candidatos PENDENTES do mesmo número viram `already_suppressed`. Chamado por
    add_suppression; não cria nem remove supressão. Devolve quantos resolveu."""
    if suppression.reason not in VALID_SUPPRESSION_REASONS:
        return 0
    candidates = list(
        await session.scalars(
            select(SuppressionCandidate)
            .join(Contact, Contact.id == SuppressionCandidate.contact_id)
            .where(
                Contact.phone_e164.in_(br_variants(suppression.phone_e164)),
                SuppressionCandidate.status == CandidateStatus.PENDING,
            )
            .order_by(SuppressionCandidate.id)
            .with_for_update(of=SuppressionCandidate)
        )
    )
    evidence = suppression_evidence(suppression)
    resolved = 0
    for candidate in candidates:
        resolved += await auto_resolve(
            session, candidate, CandidateAutoResolution.ALREADY_SUPPRESSED, evidence
        )
    return resolved


async def reconcile_pending(session: AsyncSession, *, limit: int = 500) -> int:
    """Varredura: pendentes cujo contato JÁ tinha supressão válida (anteriores ao M8.2). Idempotente."""
    candidates = list(
        await session.scalars(
            select(SuppressionCandidate)
            .where(SuppressionCandidate.status == CandidateStatus.PENDING)
            .order_by(SuppressionCandidate.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    resolved = 0
    for candidate in candidates:
        contact = await session.get(Contact, candidate.contact_id)
        suppression = await valid_suppression_for(session, contact) if contact else None
        if suppression is not None:
            resolved += await auto_resolve(
                session,
                candidate,
                CandidateAutoResolution.ALREADY_SUPPRESSED,
                suppression_evidence(suppression),
            )
    return resolved


# ---------------- classificação do bloqueio (M8.3; relatórios sem contagem enganosa) ----------------

# Cada contato cai em UMA categoria, nesta ordem de precedência.
OPT_OUT_PROVEN = "opt_out_proven"  # o PRÓPRIO contato pediu, com prova no sistema (botão/palavra, ao vivo
# ou do histórico confirmado por pessoa)
MARKETING_OPT_OUT = "marketing_opt_out"  # 131050: a Meta informou que o contato parou o marketing
OPT_OUT_DECLARED = "opt_out_declared"  # opt-out registrado por operador ou CSV: sem a mensagem como prova
HISTORY_CANDIDATE_PENDING = "history_candidate_pending"  # pedido no histórico ainda sem conciliação
BLOCKED_MANUAL = "blocked_manual"  # supressão manual: bloqueia, mas NÃO prova pedido de saída
BLOCKED_TECHNICAL = "blocked_technical"  # supressão técnica legada (undeliverable)
NOT_BLOCKED = "not_blocked"
BLOCK_CATEGORIES = (
    OPT_OUT_PROVEN,
    MARKETING_OPT_OUT,
    OPT_OUT_DECLARED,
    HISTORY_CANDIDATE_PENDING,
    BLOCKED_MANUAL,
    BLOCKED_TECHNICAL,
    NOT_BLOCKED,
)
_PROVEN_SOURCES = frozenset({SuppressionSource.BUTTON, SuppressionSource.KEYWORD})


def _suppression_category(suppression: Suppression) -> str:
    if suppression.reason is SuppressionReason.OPT_OUT:
        return OPT_OUT_PROVEN if suppression.source in _PROVEN_SOURCES else OPT_OUT_DECLARED
    if suppression.reason is SuppressionReason.MARKETING_OPT_OUT:
        return MARKETING_OPT_OUT
    if suppression.reason is SuppressionReason.MANUAL:
        return BLOCKED_MANUAL
    return BLOCKED_TECHNICAL


async def block_category(session: AsyncSession, contact: Contact) -> str:
    suppressions = list(
        await session.scalars(
            select(Suppression).where(Suppression.phone_e164.in_(br_variants(contact.phone_e164)))
        )
    )
    found = {_suppression_category(suppression) for suppression in suppressions}
    if await has_pending_candidate(session, contact.id):
        found.add(HISTORY_CANDIDATE_PENDING)
    return next((category for category in BLOCK_CATEGORIES if category in found), NOT_BLOCKED)


async def block_summary(session: AsyncSession, contact_ids: list[int]) -> dict[str, int]:
    """Contagem por categoria (cada contato uma vez) + quantos têm pedido de saída NO HISTÓRICO que ainda não
    foi provado nem descartado por pessoa (`history_request_unproven`): um bloqueio manual desses contatos não
    pode ser lido como opt-out comprovado, nem liberado sem olhar o histórico."""
    summary = dict.fromkeys(BLOCK_CATEGORIES, 0)
    unproven = 0
    for contact_id in sorted(set(contact_ids)):
        contact = await session.get(Contact, contact_id)
        if contact is None:
            continue
        category = await block_category(session, contact)
        summary[category] += 1
        if category != OPT_OUT_PROVEN and await has_unproven_history_request(session, contact_id):
            unproven += 1
    summary["history_request_unproven"] = unproven
    return summary


async def has_unproven_history_request(session: AsyncSession, contact_id: int) -> bool:
    """Candidato pendente, ou resolvido só por já haver supressão (`already_suppressed`): o pedido do
    histórico existe, mas ninguém o provou. `direction_out` (era do negócio) e decisões humanas não contam."""
    statement = select(
        exists().where(
            SuppressionCandidate.contact_id == contact_id,
            (SuppressionCandidate.status == CandidateStatus.PENDING)
            | (SuppressionCandidate.auto_resolution == CandidateAutoResolution.ALREADY_SUPPRESSED),
        )
    )
    return bool(await session.scalar(statement))
