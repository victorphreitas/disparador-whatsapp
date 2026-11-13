"""Funil real de uma campanha (M3; CLAUDE.md "Funil"; D15, D15b, D9; CONTRATOS_E_DADOS.md §1.1).

Lê só as projeções do M2 (campaign_recipients, messages, outcomes, wa_events); nada aqui escreve.

Definições (todas por recipient, numerador sempre contido no denominador):
- elegíveis: tudo que não foi pulado nem suprimido antes do envio (ou que tem wamid);
- aceitas: têm wamid (aceitas pela API);
- entregues: aceitas com ENTREGA CONFIRMADA por webhook (delivered_at ou read_at). É a única etapa comparada
  com aceitas. A entrega INFERIDA (resposta forte sem delivered/read) fica fora de entregues e de toda taxa,
  num bloco próprio (D15);
- respostas: entregues com resposta CONFIRMADA (replied_at só é gravado pela forte, citação ou botão, ou
  pela confirmação de um usuário). Detalhe em `replies`, sempre por destinatário: confirmadas (diretas e por
  usuário), INFERIDAS (janela curta, candidata única; indicativas, nunca somadas às confirmadas),
  identificadas (confirmadas + inferidas), ambíguas (aguardam revisão, por mensagem e contato) e "Reagiram"
  (reação comprovada, separada das respostas). Fracas (só a janela longa) ficam à parte, fora do funil;
- desfechos (interesse, rejeição, opt-out, fotos, outro): respostas com aquele desfecho. Vale o desfecho
  manual mais recente (diferente de venda) e, sem ele, o automático do M2 (último clique; opt-out absoluto);
- leitura mínima: entregues com read OU resposta. Indicativa, fora da cadeia;
- vendas: só manuais (venda nunca é automática) e FORA do funil técnico (D15b), com contagem e valor;
- custo: só o ESTIMADO pela tabela do .env sobre as entregues. Custo real fica null até a D9 (moeda e fatura).
"""

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import ColumnElement, and_, any_, case, exists, func, not_, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import Campaign, CampaignRecipient, Message, Outcome, Template, WaEvent
from app.models.enums import (
    Correlation,
    MessageDirection,
    MessageType,
    OutcomeSource,
    OutcomeType,
    Provider,
    RecipientStatus,
    WaEventResult,
)
from app.schemas.funnel import (
    AmbiguousReplies,
    DeliveredStage,
    DeliveryInferred,
    Excluded,
    FunnelCost,
    FunnelOut,
    FunnelStages,
    InterestStage,
    ManualSales,
    NeedsReview,
    NotAccepted,
    NotDelivered,
    ReadMin,
    RepliesBreakdown,
    Stage,
    WeakReplies,
)
from app.services.pricing import UnsupportedPricingCategory, price_for, round_usd

RATE_DIGITS = 4
ESTIMATED_LABEL = "Estimativa pela tabela de preços do sistema (não é a fatura)"
INFERRED_NOTE = "Respostas com correlação forte sem confirmação de entrega: fora de entregues e das taxas"
WEAK_NOTE = "Texto livre na janela de atribuição, sem contexto: possivelmente relacionadas, fora do funil"
REPLIES_NOTE = (
    "Confirmadas: citação, botão ou confirmação de um usuário (só elas têm desfecho). Inferidas: sem "
    "citação, única campanha enviada ao contato na janela curta; indicativas, não são confirmação. "
    "Reagiram: reação à mensagem da campanha, fora das respostas."
)
SALES_NOTE = "Vendas registradas manualmente (D15b): fora do funil técnico"

WAITING = (RecipientStatus.DRAFT, RecipientStatus.QUEUED, RecipientStatus.SENDING, RecipientStatus.DEFERRED)
RESCHEDULED = (RecipientStatus.QUEUED, RecipientStatus.SENDING, RecipientStatus.DEFERRED)
OUTCOME_STAGES = (OutcomeType.INTEREST, OutcomeType.REJECTION, OutcomeType.OPT_OUT, OutcomeType.PHOTOS)


def rate(count: int, base: int) -> float | None:
    return round(count / base, RATE_DIGITS) if base else None


def _per(total: Decimal, count: int) -> Decimal | None:
    return (total / count).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP) if count else None


async def compute_funnel(
    session: AsyncSession, campaign: Campaign, settings: Settings, *, now: datetime
) -> FunnelOut:
    cr = CampaignRecipient
    accepted = cr.wamid.is_not(None)
    confirmed = and_(accepted, or_(cr.delivered_at.is_not(None), cr.read_at.is_not(None)))
    replied = and_(confirmed, cr.replied_at.is_not(None))
    pre_send_excluded = cr.status.in_((RecipientStatus.SKIPPED, RecipientStatus.SUPPRESSED))
    eligible = or_(accepted, not_(pre_send_excluded))
    not_accepted = and_(cr.wamid.is_(None), not_(pre_send_excluded))
    unconfirmed = and_(accepted, not_(confirmed))

    # Desfecho manual mais recente que não é venda (o manual prevalece sobre o automático).
    manual = (
        select(Outcome.campaign_recipient_id.label("recipient_id"), Outcome.type.label("type"))
        .join(cr, cr.id == Outcome.campaign_recipient_id)
        .where(
            cr.campaign_id == campaign.id,
            Outcome.source == OutcomeSource.MANUAL,
            Outcome.type != OutcomeType.SALE,
        )
        .ext(distinct_on(Outcome.campaign_recipient_id))
        .order_by(Outcome.campaign_recipient_id, Outcome.created_at.desc(), Outcome.id.desc())
        .subquery()
    )
    # Venda nunca é etapa técnica (D15b): recipient com outcome 'sale' (gravado à mão) cai em "sem desfecho"
    # aqui e aparece em manual_sales. Assim os desfechos sempre particionam as respostas.
    technical = case((cr.outcome == OutcomeType.SALE, None), else_=cr.outcome)
    effective = func.coalesce(manual.c.type, technical)

    def count(condition: ColumnElement[bool]) -> ColumnElement[int]:
        return func.count().filter(condition)

    def inbound(*where: ColumnElement[bool]) -> ColumnElement[bool]:
        return exists().where(Message.direction == MessageDirection.IN, *where)

    direct = inbound(
        Message.campaign_recipient_id == cr.id,
        Message.correlation == Correlation.STRONG,
        Message.type != MessageType.REACTION,
    )
    inferred_reply = and_(
        confirmed,
        cr.replied_at.is_(None),
        inbound(Message.candidate_recipient_id == cr.id, Message.correlation == Correlation.INFERRED),
    )
    reacted = and_(
        confirmed,
        inbound(
            Message.campaign_recipient_id == cr.id,
            Message.correlation == Correlation.STRONG,
            Message.type == MessageType.REACTION,
            Message.body.is_not(None),
        ),
    )

    columns: dict[str, ColumnElement[int]] = {
        "eligible": count(eligible),
        "accepted": count(accepted),
        "delivered": count(confirmed),
        "replied": count(replied),
        "read_min": count(and_(confirmed, or_(cr.read_at.is_not(None), cr.replied_at.is_not(None)))),
        "other": count(and_(replied, effective == OutcomeType.OTHER)),
        "no_outcome": count(and_(replied, effective.is_(None))),
        "inferred": count(and_(unconfirmed, cr.delivery_inferred)),
        "inferred_replies": count(and_(unconfirmed, cr.delivery_inferred, cr.replied_at.is_not(None))),
        "na_failed": count(and_(not_accepted, cr.status == RecipientStatus.FAILED)),
        "na_unknown": count(and_(not_accepted, cr.status == RecipientStatus.UNKNOWN)),
        "na_waiting": count(and_(not_accepted, cr.status.in_(WAITING))),
        "na_cancelled": count(and_(not_accepted, cr.status == RecipientStatus.CANCELLED)),
        "na_expired": count(and_(not_accepted, cr.status == RecipientStatus.EXPIRED)),
        "nd_failed": count(and_(unconfirmed, cr.status == RecipientStatus.FAILED)),
        "nd_rescheduled": count(and_(unconfirmed, cr.status.in_(RESCHEDULED))),
        "nd_expired": count(and_(unconfirmed, cr.status == RecipientStatus.EXPIRED)),
        "skipped": count(and_(cr.wamid.is_(None), cr.status == RecipientStatus.SKIPPED)),
        "suppressed": count(and_(cr.wamid.is_(None), cr.status == RecipientStatus.SUPPRESSED)),
        "billable": count(and_(accepted, cr.billable.is_(True))),
        "replied_direct": count(and_(replied, direct)),
        "inferred_replied": count(inferred_reply),
        "reacted": count(reacted),
    }
    for outcome in OUTCOME_STAGES:
        columns[outcome.value] = count(and_(replied, effective == outcome))
    row = (
        await session.execute(
            select(*(column.label(name) for name, column in columns.items()))
            .select_from(cr)
            .outerjoin(manual, manual.c.recipient_id == cr.id)
            .where(cr.campaign_id == campaign.id)
        )
    ).one()
    n: dict[str, int] = {name: int(getattr(row, name)) for name in columns}

    weak = (
        await session.execute(
            select(func.count(Message.id), func.count(func.distinct(Message.candidate_recipient_id)))
            .join(cr, cr.id == Message.candidate_recipient_id)
            .where(
                cr.campaign_id == campaign.id,
                Message.direction == MessageDirection.IN,
                Message.correlation == Correlation.WEAK,
            )
        )
    ).one()
    ambiguous = (
        await session.execute(
            select(func.count(Message.id), func.count(func.distinct(Message.contact_id))).where(
                Message.direction == MessageDirection.IN,
                Message.correlation == Correlation.AMBIGUOUS,
                exists().where(cr.campaign_id == campaign.id, cr.id == any_(Message.candidate_recipient_ids)),
            )
        )
    ).one()
    needs_review = await session.scalar(
        select(func.count(func.distinct(WaEvent.id)))
        .join(cr, cr.id == WaEvent.campaign_recipient_id)
        .where(cr.campaign_id == campaign.id, WaEvent.result == WaEventResult.NEEDS_REVIEW)
    )
    sales = (
        await session.execute(
            select(
                func.count(func.distinct(Outcome.campaign_recipient_id)),
                func.coalesce(func.sum(Outcome.value_brl), 0),
            )
            .join(cr, cr.id == Outcome.campaign_recipient_id)
            .where(
                cr.campaign_id == campaign.id,
                Outcome.source == OutcomeSource.MANUAL,
                Outcome.type == OutcomeType.SALE,
            )
        )
    ).one()

    estimated, unpriced = await _estimated_delivered_cost(session, campaign, settings, confirmed)
    delivered, replies = n["delivered"], n["replied"]

    def stage(name: str, of: str, base: int) -> Stage:
        return Stage.model_validate({"count": n[name], "of": of, "rate": rate(n[name], base)})

    return FunnelOut(
        campaign_id=campaign.id,
        provider=campaign.wa_provider,
        simulated=campaign.wa_provider == Provider.MOCK,
        as_of=now,
        eligible=n["eligible"],
        stages=FunnelStages(
            accepted=stage("accepted", "eligible", n["eligible"]),
            delivered=DeliveredStage(count=delivered, of="accepted", rate=rate(delivered, n["accepted"])),
            replied=stage("replied", "delivered", delivered),
            interest=InterestStage(
                count=n["interest"],
                of="delivered",
                rate=rate(n["interest"], delivered),
                over_replied=rate(n["interest"], replies),
            ),
            rejection=stage("rejection", "delivered", delivered),
            opt_out=stage("opt_out", "delivered", delivered),
            photos=stage("photos", "delivered", delivered),
            other=stage("other", "delivered", delivered),
            no_outcome=stage("no_outcome", "replied", replies),
            no_reply=Stage(
                count=delivered - replies, of="delivered", rate=rate(delivered - replies, delivered)
            ),
        ),
        read_min=ReadMin(count=n["read_min"], of="delivered", rate=rate(n["read_min"], delivered)),
        delivery_inferred=DeliveryInferred(
            count=n["inferred"], replies=n["inferred_replies"], note=INFERRED_NOTE
        ),
        weakly_related_replies=WeakReplies(count=int(weak[0]), recipients=int(weak[1]), note=WEAK_NOTE),
        needs_review=NeedsReview(count=int(needs_review or 0)),
        replies=RepliesBreakdown(
            confirmed=stage("replied", "delivered", delivered),
            confirmed_direct=n["replied_direct"],
            confirmed_by_user=replies - n["replied_direct"],
            inferred=stage("inferred_replied", "delivered", delivered),
            identified=Stage(
                count=replies + n["inferred_replied"],
                of="delivered",
                rate=rate(replies + n["inferred_replied"], delivered),
            ),
            ambiguous=AmbiguousReplies(messages=int(ambiguous[0]), contacts=int(ambiguous[1])),
            reacted=stage("reacted", "delivered", delivered),
            inferred_window_hours=settings.inferred_reply_window_hours,
            note=REPLIES_NOTE,
        ),
        manual_sales=ManualSales(count=int(sales[0]), value_brl=Decimal(sales[1] or 0), note=SALES_NOTE),
        not_accepted=NotAccepted(
            failed=n["na_failed"],
            unknown=n["na_unknown"],
            waiting=n["na_waiting"],
            cancelled=n["na_cancelled"],
            expired=n["na_expired"],
        ),
        not_delivered=NotDelivered(
            failed=n["nd_failed"],
            rescheduled=n["nd_rescheduled"],
            expired=n["nd_expired"],
            pending=n["accepted"] - delivered - n["nd_failed"] - n["nd_rescheduled"] - n["nd_expired"],
        ),
        excluded=Excluded(skipped=n["skipped"], suppressed=n["suppressed"]),
        cost=FunnelCost(
            currency="USD",
            estimated=estimated,
            estimated_label=ESTIMATED_LABEL,
            unpriced=unpriced,
            per_delivered=_per(estimated, delivered - unpriced),
            per_reply=_per(estimated, replies),
            per_interest=_per(estimated, n["interest"]),
            actual=None,
            actual_status="pending_d9",
            billable_reported=n["billable"],
        ),
    )


async def _estimated_delivered_cost(
    session: AsyncSession, campaign: Campaign, settings: Settings, confirmed: ColumnElement[bool]
) -> tuple[Decimal, int]:
    """Preço da tabela do .env por mensagem ENTREGUE, pelo endpoint que de fato aceitou a mensagem."""
    cr = CampaignRecipient
    rows = await session.execute(
        select(Template.category, cr.endpoint_used, func.count())
        .join(Template, Template.id == cr.template_id)
        .where(cr.campaign_id == campaign.id, confirmed)
        .group_by(Template.category, cr.endpoint_used)
    )
    provider = Provider(campaign.wa_provider)
    total, unpriced = Decimal("0"), 0
    for category, endpoint_used, count in rows.all():
        try:
            total += price_for(category, provider, endpoint_used, settings=settings) * count
        except UnsupportedPricingCategory:
            unpriced += count
    return round_usd(total), unpriced
