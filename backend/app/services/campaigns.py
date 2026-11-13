"""Campanhas: contadores, estimativa de custo/limite, início e cancelamento."""

import hashlib
import json
from collections.abc import Iterable
from datetime import UTC, datetime, time
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import COEXISTENCE_MAX_RATE, Settings
from app.core.errors import AppError
from app.models import Campaign, CampaignRecipient, Template, User
from app.models.enums import CampaignStatus, Provider, RecipientStatus, SendEndpoint, TemplateCategory
from app.schemas.campaigns import SEND_CONFIG_FIELDS, CampaignCreate
from app.services.audit import log_action
from app.services.campaign_recipients import CAMPAIGN_CATEGORIES, unsupported_category_message
from app.services.campaign_state import can_transition, ensure_draft, transition
from app.services.messaging_limit import days_needed, used_last_24h
from app.services.pricing import (
    UnsupportedPricingCategory,
    expected_endpoint,
    format_usd_ptbr,
    price_for,
    round_usd,
    to_brl,
    worst_case_endpoint,
)
from app.services.templates import template_fingerprint, template_issues

# Destinatários que ainda vão sair (contam na estimativa e no limite).
PENDING_STATUSES = (RecipientStatus.DRAFT, RecipientStatus.QUEUED, RecipientStatus.DEFERRED)
# Já custam ou podem custar: em 'sending' e 'unknown' o provedor pode ter aceitado. 'failed' só com wamid.
COMMITTED_STATUSES = (
    RecipientStatus.SENDING,
    RecipientStatus.SENT,
    RecipientStatus.DELIVERED,
    RecipientStatus.READ,
    RecipientStatus.UNKNOWN,
)


class CreationOutcome(StrEnum):
    CREATED = "created"
    REPLAYED = "replayed"
    CONFLICT = "conflict"


def _canonical_value(value: object) -> str:
    if isinstance(value, Decimal):
        # + 0 elimina o -0; normalize() iguala 1.50 e 1.5; "f" evita a notação 1E+1.
        return format((value + 0).normalize(), "f")
    if isinstance(value, time):
        return value.isoformat()
    raise TypeError(f"Campo sem forma canônica: {type(value).__name__}")


def creation_fingerprint(body: CampaignCreate) -> str:
    """SHA-256 do que o POST pede, depois de validado: dois pedidos iguais têm a mesma impressão digital.

    Vale o valor interpretado, não o texto recebido: 1.50, "1.5" e 1.5 coincidem, assim como "09:00" e
    "09:00:00", e a ordem das chaves não importa. Campo ausente, null e o padrão coincidem porque o schema
    já os igualou (description ausente = null; button_outcomes ausente = {}). Texto vale como veio: "" não é
    null e "A " não é "A". Todo campo de CampaignCreate entra; um campo novo sem forma canônica levanta.

    Mudar esta representação faz uma repetição em andamento durante o deploy cair em 409, nunca em duplicata.
    """
    canonical = json.dumps(
        body.model_dump(),
        default=_canonical_value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def check_rate_for_number(settings: Settings, rate: Decimal | None) -> None:
    """Em coexistência, nenhuma campanha é configurada acima de 20 msg/s (M1b). O worker também limita o
    agregado do número; esta recusa só impede guardar uma configuração que nunca seria cumprida."""
    if rate is not None and settings.wa_coexistence and rate > Decimal(str(COEXISTENCE_MAX_RATE)):
        raise AppError(
            "rate_above_coexistence_limit",
            f"Com o número em coexistência, o ritmo vai até {COEXISTENCE_MAX_RATE:g} mensagens por segundo.",
            status_code=422,
            details={"max_rate_per_second": COEXISTENCE_MAX_RATE},
        )


async def create_idempotent(
    session: AsyncSession, body: CampaignCreate, *, user: User, settings: Settings, key: UUID
) -> tuple[Campaign, CreationOutcome]:
    """Cria a campanha ou encontra a que esta chave já criou. Não faz commit; quem chama decide (D38).

    Com o vencedor sem commit, o ON CONFLICT espera: se ele confirmar, nada é inserido e o SELECT seguinte
    já o enxerga (READ COMMITTED); se desfizer, esta inserção vence. O alvo é só o índice da chave: qualquer
    outra constraint continua levantando.
    """
    check_rate_for_number(settings, body.rate_per_second)
    fingerprint = creation_fingerprint(body)
    created_id = await session.scalar(
        insert(Campaign)
        .values(
            **body.model_dump(),
            status=CampaignStatus.DRAFT,
            wa_provider=Provider(settings.wa_provider),
            created_by=user.id,
            creation_key=key,
            creation_fingerprint=fingerprint,
        )
        .on_conflict_do_nothing(
            index_elements=[Campaign.created_by, Campaign.creation_key],
            index_where=Campaign.creation_key.is_not(None),
        )
        .returning(Campaign.id)
    )
    if created_id is not None:
        data = {**body.model_dump(mode="json"), "creation_key": str(key)}
        await log_action(session, user, "campaign.create", "campaign", created_id, data)
        return await session.get_one(Campaign, created_id), CreationOutcome.CREATED

    campaign = (
        await session.scalars(
            select(Campaign).where(Campaign.created_by == user.id, Campaign.creation_key == key)
        )
    ).one()
    same_payload = campaign.creation_fingerprint == fingerprint
    outcome = CreationOutcome.REPLAYED if same_payload else CreationOutcome.CONFLICT
    action = "campaign.create_replayed" if same_payload else "campaign.create_conflict"
    await log_action(session, user, action, "campaign", campaign.id, {"creation_key": str(key)})
    return campaign, outcome


async def recipient_counts(session: AsyncSession, campaign_ids: Iterable[int]) -> dict[int, dict[str, int]]:
    ids = list(campaign_ids)
    counts: dict[int, dict[str, int]] = {campaign_id: {} for campaign_id in ids}
    if not ids:
        return counts
    rows = await session.execute(
        select(CampaignRecipient.campaign_id, CampaignRecipient.status, func.count())
        .where(CampaignRecipient.campaign_id.in_(ids))
        .group_by(CampaignRecipient.campaign_id, CampaignRecipient.status)
    )
    for campaign_id, status, count in rows.all():
        counts[campaign_id][str(status)] = count
    return counts


async def estimate(session: AsyncSession, campaign: Campaign, settings: Settings) -> dict[str, Any]:
    """Custo por mensagem ENTREGUE, pela tabela do .env, nunca o valor cobrado pelo provedor.

    Esperado = endpoint previsto × EXPECTED_DELIVERY_RATE. Máximo = todas entregues pelo endpoint mais caro.
    """
    rows = await session.execute(
        select(Template.category, func.count())
        .select_from(CampaignRecipient)
        .join(Template, Template.id == CampaignRecipient.template_id)
        .where(
            CampaignRecipient.campaign_id == campaign.id,
            CampaignRecipient.status.in_(PENDING_STATUSES),
        )
        .group_by(Template.category)
    )
    rate = settings.expected_delivery_rate
    provider = Provider(campaign.wa_provider)
    by_category: dict[TemplateCategory, dict[str, Any]] = {}
    total_expected = Decimal("0")
    total_max = Decimal("0")
    surcharge = False
    fallback = False
    for category, count in sorted(rows.all()):
        endpoint = expected_endpoint(category, provider, settings)
        worst = worst_case_endpoint(category, provider, settings)
        try:
            unit = price_for(category, provider, endpoint, settings=settings)
            unit_max = price_for(category, provider, worst, settings=settings)
        except UnsupportedPricingCategory as exc:
            raise AppError(
                "template_category_unsupported",
                f"Há destinatários com template da categoria {category}, que não tem preço configurado "
                "e não é suportada em campanhas. Envie o CSV de novo com outro template.",
                status_code=409,
            ) from exc
        cost_expected = unit * count * rate
        cost_max = unit_max * count
        total_expected += cost_expected
        total_max += cost_max
        surcharge |= (
            provider is Provider.D360
            and category is TemplateCategory.MARKETING
            and endpoint is SendEndpoint.MESSAGES
        )
        fallback |= worst is not endpoint
        by_category[category] = {
            "count": count,
            "endpoint": endpoint,
            "unit_price_usd": round_usd(unit),
            "cost_usd_expected": round_usd(cost_expected),
            "cost_usd_max": round_usd(cost_max),
        }
    valid = sum(item["count"] for item in by_category.values())

    now = datetime.now(UTC)
    limit = settings.messaging_limit_24h
    used = await used_last_24h(session, now)
    available = max(0, limit - used)
    budget = campaign.budget_cap_usd
    return {
        "valid": valid,
        "by_category": by_category,
        "expected_delivered": int((Decimal(valid) * rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP)),
        "cost_usd_expected": round_usd(total_expected),
        "cost_usd_max": round_usd(total_max),
        "cost_brl_expected": to_brl(total_expected, settings),
        "surcharge_note": (
            f"Marketing pela 360dialog via /messages: +{settings.d360_marketing_surcharge_pct}% de sobretaxa "
            "(Marketing Messages API desligada ou sandbox)."
            if surcharge
            else f"O custo máximo inclui +{settings.d360_marketing_surcharge_pct}% caso o envio recorra a "
            "/messages (fallback da 360dialog)."
            if fallback
            else None
        ),
        "messaging_limit": {
            "limit": limit,
            "used_last_24h": used,
            "available_now": available,
            "days_needed": days_needed(valid, available, limit),
        },
        "budget_cap_usd": budget,
        "budget_ok": budget is None or budget >= round_usd(total_max),
    }


def _label(template: Template) -> str:
    return f"{template.name} ({template.language})"


def check_templates_for_send(campaign: Campaign, templates: dict[int, Template]) -> None:
    """Os templates das linhas válidas ainda podem ser enviados exatamente como foram validados?

    Ordem: categoria sem suporte → status → fingerprint. Levanta 409; não altera nada.
    O B08 deve chamar a mesma verificação (fingerprint + status) imediatamente antes de cada envio e,
    se ela falhar, pausar a campanha em vez de enviar.
    """
    unsupported = [t for t in templates.values() if t.category not in CAMPAIGN_CATEGORIES]
    if unsupported:
        raise AppError(
            "template_category_unsupported",
            " ".join(unsupported_category_message(t) for t in unsupported)
            + " Envie o CSV de novo com outro template.",
            status_code=409,
            details={"templates": {_label(t): t.category.value for t in unsupported}},
        )
    blocked = {_label(t): template_issues(t) for t in templates.values() if template_issues(t)}
    if blocked:
        raise AppError(
            "template_not_approved",
            "Template(s) que deixaram de estar aptos ao envio: " + ", ".join(blocked) + ".",
            status_code=409,
            details={"templates": blocked},
        )
    stored = campaign.template_fingerprints or {}
    changed = sorted(
        _label(t) for t in templates.values() if stored.get(str(t.id)) != template_fingerprint(t)
    )
    if changed:
        raise AppError(
            "template_changed",
            "O template mudou depois do upload (texto, botões, categoria ou variáveis): "
            + ", ".join(changed)
            + ". Envie o CSV de novo para revalidar.",
            status_code=409,
            details={"templates": changed},
        )


async def committed_cost(session: AsyncSession, campaign: Campaign, settings: Settings) -> Decimal:
    """Custo já comprometido pela tabela do .env, com a linha que está na porta (ela já está em 'sending').

    Só o endpoint de uma aceitação confirmada vale: sem wamid, a linha pode ter ido pelo mais caro.
    """
    rows = await session.execute(
        select(
            Template.category,
            CampaignRecipient.endpoint_used,
            CampaignRecipient.wamid.is_not(None),
            func.count(),
        )
        .join(Template, Template.id == CampaignRecipient.template_id)
        .where(
            CampaignRecipient.campaign_id == campaign.id,
            or_(CampaignRecipient.status.in_(COMMITTED_STATUSES), CampaignRecipient.wamid.is_not(None)),
        )
        .group_by(Template.category, CampaignRecipient.endpoint_used, CampaignRecipient.wamid.is_not(None))
    )
    provider = Provider(campaign.wa_provider)
    total = Decimal("0")
    for category, endpoint_used, accepted, count in rows.all():
        endpoint = endpoint_used if accepted and endpoint_used else None
        endpoint = endpoint or worst_case_endpoint(category, provider, settings)
        total += price_for(category, provider, endpoint, settings=settings) * count
    return round_usd(total)


async def check_budget_for_send(session: AsyncSession, campaign: Campaign, settings: Settings) -> None:
    """A linha na porta cabe no limite estimado da campanha? Levanta 409; não altera nada.

    Dois workers não passam juntos do limite: a reivindicação faz commit antes da porta, então a última linha
    autorizada sempre enxerga todas as anteriores, ainda em 'sending' ou já aceitas ou 'unknown'.
    """
    cap = campaign.budget_cap_usd
    if cap is None:
        return
    try:
        committed = await committed_cost(session, campaign, settings)
    except UnsupportedPricingCategory as exc:
        raise AppError(
            "budget_unverifiable",
            f"Não foi possível conferir o limite de custo: a categoria {exc.category} não tem preço "
            "configurado. Revise a tabela de preços ou cancele a campanha.",
            status_code=409,
        ) from exc
    if committed > cap:
        raise AppError(
            "budget_limit_reached",
            f"Limite de custo estimado atingido: US$ {committed} comprometidos para um limite de US$ {cap}. "
            "Revise a tabela de preços ou cancele a campanha.",
            status_code=409,
        )


def ensure_config_version(campaign: Campaign, expected_config_version: int | None) -> None:
    """Chamar sob a trava da campanha: quem leu uma versão antiga não decide sobre a nova (D28)."""
    if campaign.config_version != expected_config_version:
        raise AppError(
            "campaign_config_changed",
            "A configuração de envio mudou depois da revisão. Revise a campanha antes de disparar.",
            status_code=409,
            details={
                "expected_config_version": expected_config_version,
                "config_version": campaign.config_version,
            },
        )


async def update_draft(
    session: AsyncSession,
    campaign: Campaign,
    changes: dict[str, Any],
    *,
    expected_config_version: int | None,
) -> dict[str, Any]:
    """Aplica o PATCH no rascunho e devolve o que mudou de fato.

    Só compara e grava sob a trava do start: quem chega depois dele encontra a campanha fora de draft, e
    quem leu uma configuração antiga não grava por cima da nova.
    """
    await session.refresh(campaign, with_for_update=True)
    ensure_draft(campaign)
    if any(key in changes for key in SEND_CONFIG_FIELDS):
        ensure_config_version(campaign, expected_config_version)
    if changes.get("name", "") is None:
        raise AppError("invalid_name", "O nome da campanha não pode ficar vazio.", status_code=422)
    window_start = changes.get("send_window_start", campaign.send_window_start)
    window_end = changes.get("send_window_end", campaign.send_window_end)
    if (window_start is None) != (window_end is None) or (
        window_start is not None and window_end is not None and window_start >= window_end
    ):
        raise AppError(
            "invalid_send_window",
            "A janela de envio precisa de início e fim, com o início antes do fim.",
            status_code=422,
        )
    if changes.get("button_outcomes", {}) is None:
        changes = {**changes, "button_outcomes": {}}
    # Compara por valor: 10 e 10.00, ou os mesmos desfechos em outra ordem, são a mesma configuração.
    effective = {key: value for key, value in changes.items() if value != getattr(campaign, key)}
    if any(key in effective for key in SEND_CONFIG_FIELDS):
        campaign.config_version += 1
    for key, value in effective.items():
        setattr(campaign, key, value)
    return effective


async def start(
    session: AsyncSession,
    campaign: Campaign,
    *,
    user: User,
    settings: Settings,
    expected_recipients_version: int,
    expected_config_version: int,
    scheduled_at: datetime | None,
) -> int:
    """draft → scheduled|running; destinatários draft → queued. Devolve quantos entraram na fila.

    Tudo ou nada: qualquer verificação que falhe levanta antes de mudar uma linha sequer.
    """
    # Trava a campanha: dois starts simultâneos não enfileiram nem auditam duas vezes.
    await session.refresh(campaign, with_for_update=True)
    ensure_draft(campaign)
    # Sob a trava que o upload também usa: a lista não muda entre esta comparação e a fila (D27).
    if campaign.recipients_version != expected_recipients_version:
        raise AppError(
            "recipients_changed",
            "A lista de destinatários mudou depois da revisão. Revise a lista antes de disparar.",
            status_code=409,
            details={
                "expected_recipients_version": expected_recipients_version,
                "recipients_version": campaign.recipients_version,
            },
        )
    # Mesma trava do PATCH: daqui até o commit, o que foi revisado é o que o worker vai ler (D28).
    ensure_config_version(campaign, expected_config_version)
    now = datetime.now(UTC)
    if scheduled_at is not None and scheduled_at <= now:
        raise AppError("scheduled_in_past", "O horário agendado já passou.", status_code=422)

    template_ids = list(
        await session.scalars(
            select(CampaignRecipient.template_id)
            .where(
                CampaignRecipient.campaign_id == campaign.id,
                CampaignRecipient.status == RecipientStatus.DRAFT,
            )
            .distinct()
        )
    )
    if not template_ids:
        raise AppError(
            "no_valid_recipients", "A campanha não tem nenhum destinatário válido.", status_code=422
        )
    # FOR SHARE: uma sincronização concorrente espera este start terminar (não muda o template no meio).
    templates = {
        t.id: t
        for t in await session.scalars(
            select(Template).where(Template.id.in_(template_ids)).with_for_update(read=True)
        )
    }
    check_templates_for_send(campaign, templates)

    deadline = campaign.send_deadline
    if deadline is not None and deadline <= (scheduled_at or now):
        raise AppError(
            "deadline_before_start",
            "O prazo final de envio já passou ou é anterior ao início. Ajuste o prazo antes de iniciar.",
            status_code=409,
            details={"send_deadline": deadline.isoformat()},
        )

    cost = await estimate(session, campaign, settings)
    cap = campaign.budget_cap_usd
    if not cost["budget_ok"] and cap is not None:
        raise AppError(
            "budget_exceeded",
            f"O custo máximo estimado ({format_usd_ptbr(cost['cost_usd_max'])}) passa do teto da campanha "
            f"({format_usd_ptbr(cap)}).",
            status_code=409,
            details={
                "cost_usd_max": str(cost["cost_usd_max"]),
                "budget_cap_usd": str(campaign.budget_cap_usd),
            },
        )

    queued = await session.execute(
        update(CampaignRecipient)
        .where(
            CampaignRecipient.campaign_id == campaign.id,
            CampaignRecipient.status == RecipientStatus.DRAFT,
        )
        .values(status=RecipientStatus.QUEUED, next_attempt_at=scheduled_at or now)
        .execution_options(synchronize_session=False)
    )
    count = int(getattr(queued, "rowcount", 0) or 0)
    campaign.approved_by = user.id
    campaign.scheduled_at = scheduled_at
    # Teto do ajuste de ritmo depois do início: o ritmo revisado e aprovado agora.
    campaign.rate_ceiling_per_second = campaign.rate_per_second
    campaign.estimated_cost_usd = cost["cost_usd_expected"]
    target = CampaignStatus.SCHEDULED if scheduled_at is not None else CampaignStatus.RUNNING
    await transition(
        session,
        campaign,
        target,
        user=user,
        data={
            "queued": count,
            "recipients_version": campaign.recipients_version,
            "config_version": campaign.config_version,
            "scheduled_at": scheduled_at.isoformat() if scheduled_at else None,
            "cost_usd_max": str(cost["cost_usd_max"]),
        },
    )
    return count


async def cancel(session: AsyncSession, campaign: Campaign, *, user: User) -> int:
    """Cancela a campanha; queued/deferred → cancelled. 'sending' fica para o worker reconciliar."""
    # Trava a campanha antes de tocar nos destinatários: o worker lê o status com FOR SHARE ao devolver
    # linhas à fila, então nenhuma linha volta a 'queued' numa campanha já cancelada.
    await session.refresh(campaign, with_for_update=True)
    if not can_transition(campaign.status, CampaignStatus.CANCELLED):
        await transition(session, campaign, CampaignStatus.CANCELLED, user=user)  # levanta o 409
    result = await session.execute(
        update(CampaignRecipient)
        .where(
            CampaignRecipient.campaign_id == campaign.id,
            CampaignRecipient.status.in_((RecipientStatus.QUEUED, RecipientStatus.DEFERRED)),
        )
        .values(status=RecipientStatus.CANCELLED)
        .execution_options(synchronize_session=False)
    )
    count = int(getattr(result, "rowcount", 0) or 0)
    await transition(
        session, campaign, CampaignStatus.CANCELLED, user=user, data={"cancelled_recipients": count}
    )
    return count


# ---------------- ajustes do admin em campanha iniciada (estabilização pós-campanha 8) ----------------

RATE_EDITABLE = (CampaignStatus.SCHEDULED, CampaignStatus.RUNNING, CampaignStatus.PAUSED)
DEADLINE_EDITABLE = (CampaignStatus.DRAFT, *RATE_EDITABLE)


def _rate_ptbr(rate: Decimal) -> str:
    return f"{rate.normalize():f}".replace(".", ",")


def rate_ceiling(campaign: Campaign, settings: Settings) -> Decimal:
    """Teto do ajuste: o ritmo aprovado no início (ou, em campanha antiga sem teto, o ritmo atual)."""
    ceiling = campaign.rate_ceiling_per_second or campaign.rate_per_second
    return ceiling if ceiling is not None else Decimal(str(settings.send_rate_per_second))


async def change_rate(
    session: AsyncSession,
    campaign: Campaign,
    *,
    user: User,
    settings: Settings,
    rate: Decimal,
    reason: str | None,
) -> bool:
    """Muda só o ritmo (reduzir ou voltar até o teto aprovado). Público, template, janela, orçamento e
    config_version não mudam. O worker relê o ritmo a cada linha: vale sem reiniciar. Não faz commit."""
    await session.refresh(campaign, with_for_update=True)
    if campaign.status not in RATE_EDITABLE:
        raise AppError(
            "rate_not_editable",
            "O ritmo só pode ser ajustado em campanha agendada, em andamento ou pausada. "
            "No rascunho, edite a configuração da campanha.",
            status_code=409,
            details={"status": campaign.status.value},
        )
    check_rate_for_number(settings, rate)
    ceiling = rate_ceiling(campaign, settings)
    if rate > ceiling:
        raise AppError(
            "rate_above_ceiling",
            f"O ritmo vai até {_rate_ptbr(ceiling)} msg/s, o aprovado no início da campanha.",
            status_code=422,
            details={"rate_ceiling_per_second": str(ceiling)},
        )
    previous = campaign.rate_per_second
    if previous is not None and previous == rate:
        return False
    campaign.rate_per_second = rate
    if campaign.rate_ceiling_per_second is None:
        campaign.rate_ceiling_per_second = ceiling
    await log_action(
        session,
        user,
        "campaign.rate_change",
        "campaign",
        campaign.id,
        {
            "from": str(previous) if previous is not None else None,
            "to": str(rate),
            "ceiling": str(ceiling),
            "status": campaign.status.value,
            "reason": reason,
        },
    )
    return True


async def change_deadline(
    session: AsyncSession,
    campaign: Campaign,
    *,
    user: User,
    deadline: datetime,
    reason: str | None,
    now: datetime | None = None,
) -> bool:
    """Define ou antecipa o prazo final. Em campanha iniciada nunca adia: o conteúdo pode ter data, e o que
    ficou na fila depois do prazo é encerrado ('expired'). No rascunho, invalida a revisão (D28). Não faz
    commit."""
    await session.refresh(campaign, with_for_update=True)
    if campaign.status not in DEADLINE_EDITABLE:
        raise AppError(
            "deadline_not_editable",
            "O prazo final só pode ser definido em campanha em rascunho, agendada, em andamento ou pausada.",
            status_code=409,
            details={"status": campaign.status.value},
        )
    now = now or datetime.now(UTC)
    if deadline <= now:
        raise AppError(
            "deadline_in_past",
            "O prazo final precisa estar no futuro. Para parar o envio agora, pause ou cancele a campanha.",
            status_code=422,
        )
    if campaign.scheduled_at is not None and deadline <= campaign.scheduled_at:
        raise AppError(
            "deadline_before_start",
            "O prazo final precisa ser depois do início agendado da campanha.",
            status_code=422,
            details={"scheduled_at": campaign.scheduled_at.isoformat()},
        )
    current = campaign.send_deadline
    started = campaign.status is not CampaignStatus.DRAFT
    if started and current is not None and deadline > current:
        raise AppError(
            "deadline_postpone_refused",
            "Com a campanha iniciada, o prazo final só pode ser antecipado: a mensagem pode ter data. "
            "Para enviar depois, crie outra campanha.",
            status_code=409,
            details={"send_deadline": current.isoformat()},
        )
    if current is not None and current == deadline:
        return False
    campaign.send_deadline = deadline
    if not started:
        campaign.config_version += 1  # quem revisou sem o prazo precisa revisar de novo
    await log_action(
        session,
        user,
        "campaign.deadline_change",
        "campaign",
        campaign.id,
        {
            "from": current.isoformat() if current is not None else None,
            "to": deadline.isoformat(),
            "status": campaign.status.value,
            "config_version": campaign.config_version,
            "reason": reason,
        },
    )
    return True
