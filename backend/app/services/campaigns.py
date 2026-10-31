"""Campanhas: contadores, estimativa de custo/limite, início e cancelamento."""

from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models import Campaign, CampaignRecipient, Template, User
from app.models.enums import CampaignStatus, Provider, RecipientStatus, SendEndpoint, TemplateCategory
from app.services.campaign_recipients import CAMPAIGN_CATEGORIES, unsupported_category_message
from app.services.campaign_state import can_transition, ensure_draft, transition
from app.services.messaging_limit import days_needed, used_last_24h
from app.services.pricing import (
    UnsupportedPricingCategory,
    expected_endpoint,
    price_for,
    round_usd,
    to_brl,
)
from app.services.templates import template_fingerprint, template_issues

# Destinatários que ainda vão sair (contam na estimativa e no limite).
PENDING_STATUSES = (RecipientStatus.DRAFT, RecipientStatus.QUEUED, RecipientStatus.DEFERRED)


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
    """Custo por mensagem ENTREGUE: máximo = todas entregues; esperado = × EXPECTED_DELIVERY_RATE."""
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
    total_max = Decimal("0")
    surcharge = False
    for category, count in sorted(rows.all()):
        endpoint = expected_endpoint(category, provider, settings)
        try:
            unit = price_for(category, provider, endpoint, settings=settings)
        except UnsupportedPricingCategory as exc:
            raise AppError(
                "template_category_unsupported",
                f"Há destinatários com template da categoria {category}, que não tem preço configurado "
                "e não é suportada em campanhas. Envie o CSV de novo com outro template.",
                status_code=409,
            ) from exc
        cost_max = unit * count
        total_max += cost_max
        surcharge |= (
            provider is Provider.D360
            and category is TemplateCategory.MARKETING
            and endpoint is SendEndpoint.MESSAGES
        )
        by_category[category] = {
            "count": count,
            "endpoint": endpoint,
            "unit_price_usd": round_usd(unit),
            "cost_usd_expected": round_usd(cost_max * rate),
            "cost_usd_max": round_usd(cost_max),
        }
    valid = sum(item["count"] for item in by_category.values())
    total_expected = total_max * rate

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


async def start(
    session: AsyncSession,
    campaign: Campaign,
    *,
    user: User,
    settings: Settings,
    expected_recipients_version: int,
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

    cost = await estimate(session, campaign, settings)
    if not cost["budget_ok"]:
        raise AppError(
            "budget_exceeded",
            f"O custo máximo estimado (US$ {cost['cost_usd_max']}) passa do teto da campanha "
            f"(US$ {campaign.budget_cap_usd}).",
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
