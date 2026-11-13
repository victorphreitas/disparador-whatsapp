"""M3: funil real (GET /campaigns/{id}/funnel) sobre as projeções do M2.

- Cenário Bodytech do v1.2 (79,3%, 29,0%, 18,8%, 13,0%, 69,2%, 5,8%).
- Zero entregues → taxas null.
- Entrega inferida FORA de entregues e das taxas, listada à parte; correlação fraca fora das respostas.
- Evento tardio (delivered depois da resposta) move o recipient de inferida para confirmada.
- Manual prevalece; venda manual fora do funil técnico (D15b).
- Propriedade: numerador ≤ denominador em toda etapa e partições exatas, com estados aleatórios.
- Custo: só o estimado pela tabela; real null até a D9.
Dados sintéticos, banco temporário, provedor mock; nenhum HTTP real.
"""

import random
from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
import respx
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import Campaign, CampaignRecipient, Contact, Conversation, Outcome, Template, User
from app.models.enums import (
    CampaignStatus,
    OptInStatus,
    OutcomeSource,
    OutcomeType,
    Provider,
    RecipientStatus,
    SendEndpoint,
    UserRole,
)
from app.schemas.funnel import FunnelOut
from app.services.funnel import compute_funnel
from app.services.templates import sync_templates, template_fingerprint
from tests.conftest import MakeUser, auth_headers
from tests.integration.test_event_processor import (
    LATER,
    processor,
    reply_env,
    run_all,
    sent_campaign,
    status_env,
    store,
)
from tests.integration.test_worker import NOW, OFERTA_PARAMS, _Source

PRICE = Decimal("0.0625")


@pytest.fixture
def settings(test_settings: Settings) -> Settings:
    return test_settings.model_copy(
        update={
            "wa_provider": "mock",
            "mock_emit_webhooks": False,
            "send_rate_per_second": 10_000.0,
            "messaging_limit_24h": 10_000,
            "send_window_days": ["mon", "tue", "wed", "thu", "fri", "sat"],
            "marketing_frequency_cap_days": 0,
            "event_processor_enabled": True,
            "event_max_attempts": 3,
            "event_retry_base_seconds": 15,
            "event_rematch_seconds": 60,
            "event_rematch_hours": 48,
            "attribution_window_days": 7,
            "price_marketing_usd": PRICE,
        }
    )


@pytest.fixture
def sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_sessionmaker(engine)


@pytest.fixture
async def oferta(db_session: AsyncSession) -> Template:
    await sync_templates(db_session, _Source())
    await db_session.commit()
    return (await db_session.scalars(select(Template).where(Template.name == "oferta_produto"))).one()


@pytest.fixture
async def owner(make_user: MakeUser) -> User:
    return await make_user(UserRole.ANALYST)


@pytest.fixture(autouse=True)
def no_real_http() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        yield router


# ---------------- montagem direta das projeções ----------------

_serial = iter(range(1, 10_000_000))


async def campaign_with(
    session: AsyncSession,
    owner: User,
    template: Template,
    rows: list[dict[str, Any]],
    *,
    provider: Provider = Provider.MOCK,
) -> Campaign:
    """Campanha com recipients já no estado pedido (como o M2 os deixaria): cada linha traz as colunas."""
    await session.refresh(owner)  # o funil anterior pode ter expirado a sessão
    await session.refresh(template)
    campaign = Campaign(
        name="Funil",
        wa_provider=provider,
        created_by=owner.id,
        status=CampaignStatus.RUNNING,
        template_fingerprints={str(template.id): template_fingerprint(template)},
    )
    session.add(campaign)
    await session.flush()
    for spec in rows:
        n = next(_serial)
        contact = Contact(phone_e164=f"55219{n:08d}", opt_in_status=OptInStatus.OPTED_IN, attributes={})
        session.add(contact)
        await session.flush()
        values: dict[str, Any] = {
            "status": RecipientStatus.SENT,
            "wamid": f"wamid.F{n}",
            "sent_at": NOW,
            "endpoint_used": SendEndpoint.MOCK,
        } | spec
        if values["status"] in (RecipientStatus.QUEUED, RecipientStatus.DEFERRED):
            values.setdefault("next_attempt_at", NOW)
        session.add(
            CampaignRecipient(
                campaign_id=campaign.id,
                contact_id=contact.id,
                template_id=template.id,
                params=OFERTA_PARAMS,
                **values,
            )
        )
    await session.commit()
    return campaign


def delivered(**extra: Any) -> dict[str, Any]:
    return {"status": RecipientStatus.DELIVERED, "delivered_at": NOW} | extra


def read(**extra: Any) -> dict[str, Any]:
    return {"status": RecipientStatus.READ, "delivered_at": NOW, "read_at": NOW} | extra


def replied(outcome: OutcomeType | None = None, **extra: Any) -> dict[str, Any]:
    return {"replied_at": NOW, "outcome": outcome} | extra


async def funnel(session: AsyncSession, campaign: Campaign, settings: Settings) -> FunnelOut:
    session.expire_all()
    await session.refresh(campaign)
    return await compute_funnel(session, campaign, settings, now=NOW)


def pct(value: float | None) -> str:
    assert value is not None
    return f"{value * 100:.1f}"


# ---------------- cenário Bodytech (v1.2, obrigatório) ----------------


async def test_bodytech_scenario(
    db_session: AsyncSession, settings: Settings, owner: User, oferta: Template
) -> None:
    """87 aceitas, 69 entregues, 20 lidas, 13 respostas (9 interesse, 4 rejeição), 0 venda."""
    rows = (
        [read(**replied(OutcomeType.INTEREST)) for _ in range(9)]
        + [read(**replied(OutcomeType.REJECTION)) for _ in range(4)]
        + [read() for _ in range(7)]
        + [delivered() for _ in range(49)]
        + [{} for _ in range(18)]  # aceitas, sem webhook de entrega
    )
    campaign = await campaign_with(db_session, owner, oferta, rows)
    result = await funnel(db_session, campaign, settings)
    stages = result.stages

    assert (stages.accepted.count, stages.delivered.count, result.read_min.count) == (87, 69, 20)
    assert (stages.replied.count, stages.interest.count, stages.rejection.count) == (13, 9, 4)
    assert result.manual_sales.count == 0
    assert pct(stages.delivered.rate) == "79.3"
    assert pct(result.read_min.rate) == "29.0"
    assert pct(stages.replied.rate) == "18.8"
    assert pct(stages.interest.rate) == "13.0"
    assert pct(stages.interest.over_replied) == "69.2"
    assert pct(stages.rejection.rate) == "5.8"
    # Denominadores explícitos.
    assert (stages.delivered.of, stages.replied.of, result.read_min.of) == (
        "accepted",
        "delivered",
        "delivered",
    )
    assert result.read_min.indicative and stages.delivered.confirmed_only
    # Custo por interessado: estimado pela tabela sobre as entregues; nunca apresentado como real (D9).
    assert result.cost.estimated == PRICE * 69
    assert result.cost.per_interest == (PRICE * 69 / 9).quantize(Decimal("0.000001"))
    assert result.cost.actual is None and result.cost.actual_status == "pending_d9"
    assert result.not_delivered.pending == 18 and result.simulated


async def test_zero_delivered_gives_null_rates(
    db_session: AsyncSession, settings: Settings, owner: User, oferta: Template
) -> None:
    campaign = await campaign_with(db_session, owner, oferta, [{} for _ in range(3)])
    result = await funnel(db_session, campaign, settings)
    stages = result.stages
    assert stages.accepted.rate == 1.0 and stages.delivered.rate == 0.0
    for stage in (stages.replied, stages.rejection, stages.opt_out, stages.no_reply, result.read_min):
        assert stage.count == 0 and stage.rate is None
    assert stages.interest.rate is None and stages.interest.over_replied is None
    assert result.cost.per_delivered is None and result.cost.per_interest is None

    empty = await campaign_with(db_session, owner, oferta, [])
    nothing = await funnel(db_session, empty, settings)
    assert nothing.eligible == 0 and nothing.stages.accepted.rate is None


async def test_inferred_delivery_and_unaccepted_rows_stay_out_of_the_rates(
    db_session: AsyncSession, settings: Settings, owner: User, oferta: Template
) -> None:
    rows = [
        delivered(**replied(OutcomeType.INTEREST)),
        delivered(),
        # Resposta forte sem delivered/read: entrega INFERIDA. Fora de entregues, respostas e interesse.
        replied(OutcomeType.INTEREST, delivery_inferred=True, delivery_inferred_at=NOW),
        {"status": RecipientStatus.FAILED, "failed_at": NOW},  # aceita e falhou depois (webhook failed)
        {"status": RecipientStatus.FAILED, "wamid": None, "sent_at": None},  # recusada pela API
        {"status": RecipientStatus.UNKNOWN, "wamid": None, "sent_at": None},  # aceitação desconhecida
        {"status": RecipientStatus.QUEUED, "wamid": None, "sent_at": None},
        {"status": RecipientStatus.CANCELLED, "wamid": None, "sent_at": None},
        {"status": RecipientStatus.SKIPPED, "wamid": None, "sent_at": None},
        {"status": RecipientStatus.SUPPRESSED, "wamid": None, "sent_at": None},
    ]
    campaign = await campaign_with(db_session, owner, oferta, rows)
    result = await funnel(db_session, campaign, settings)
    stages = result.stages

    assert result.eligible == 8 and result.excluded.model_dump() == {"skipped": 1, "suppressed": 1}
    assert stages.accepted.count == 4 and stages.delivered.count == 2
    assert stages.replied.count == 1 and stages.interest.count == 1 and stages.interest.over_replied == 1.0
    assert result.delivery_inferred.count == 1 and result.delivery_inferred.replies == 1
    assert result.not_accepted.model_dump() == {
        "failed": 1,
        "unknown": 1,
        "waiting": 1,
        "cancelled": 1,
        "expired": 0,
    }
    assert result.not_delivered.model_dump() == {"failed": 1, "rescheduled": 0, "expired": 0, "pending": 1}
    assert result.cost.estimated == PRICE * 2  # só as confirmadas


async def test_manual_outcome_prevails_and_manual_sales_stay_outside_the_funnel(
    db_session: AsyncSession, settings: Settings, owner: User, oferta: Template
) -> None:
    campaign = await campaign_with(
        db_session,
        owner,
        oferta,
        [
            delivered(**replied(OutcomeType.REJECTION)),  # analista corrige para interesse
            delivered(**replied(OutcomeType.INTEREST)),  # vendeu: venda manual, o interesse continua
            delivered(**replied(OutcomeType.SALE)),  # outcome gravado como venda à mão (M2)
        ],
    )
    recipients = (
        await db_session.scalars(
            select(CampaignRecipient)
            .where(CampaignRecipient.campaign_id == campaign.id)
            .order_by(CampaignRecipient.id)
        )
    ).all()

    async def manual(recipient: CampaignRecipient, kind: OutcomeType, value: str | None = None) -> None:
        conversation = Conversation(contact_id=recipient.contact_id, last_message_at=NOW)
        db_session.add(conversation)
        await db_session.flush()
        assert recipient.contact_id is not None
        db_session.add(
            Outcome(
                campaign_recipient_id=recipient.id,
                conversation_id=conversation.id,
                contact_id=recipient.contact_id,
                type=kind,
                source=OutcomeSource.MANUAL,
                value_brl=Decimal(value) if value else None,
                created_by=owner.id,
            )
        )

    await manual(recipients[0], OutcomeType.INTEREST)
    await manual(recipients[1], OutcomeType.SALE, "199.90")
    await manual(recipients[2], OutcomeType.SALE, "50.00")
    await db_session.commit()

    result = await funnel(db_session, campaign, settings)
    stages = result.stages
    assert (stages.interest.count, stages.rejection.count, stages.no_outcome.count) == (2, 0, 1)
    assert result.manual_sales.count == 2 and result.manual_sales.value_brl == Decimal("249.90")
    assert not hasattr(stages, "sale")


async def test_d360_campaign_is_not_simulated_and_uses_the_endpoint_price(
    db_session: AsyncSession, settings: Settings, owner: User, oferta: Template
) -> None:
    rows = [
        delivered(endpoint_used=SendEndpoint.MARKETING_MESSAGES),
        delivered(endpoint_used=SendEndpoint.MESSAGES),  # fallback: +7%
        {"billable": True},
    ]
    campaign = await campaign_with(db_session, owner, oferta, rows, provider=Provider.D360)
    result = await funnel(db_session, campaign, settings)
    surcharge = 1 + settings.d360_marketing_surcharge_pct / 100
    assert not result.simulated and result.provider == "d360"
    assert result.cost.estimated == (PRICE + PRICE * surcharge).quantize(Decimal("0.000001"))
    assert result.cost.billable_reported == 1 and result.cost.actual is None


# ---------------- propriedade: numerador ≤ denominador, partições exatas ----------------

_CHOICES: list[dict[str, Any]] = [
    {},
    delivered(),
    read(),
    delivered(**replied(OutcomeType.INTEREST)),
    read(**replied(OutcomeType.REJECTION)),
    read(**replied(OutcomeType.OPT_OUT)),
    delivered(**replied(OutcomeType.PHOTOS)),
    delivered(**replied(OutcomeType.OTHER)),
    delivered(**replied(None)),
    delivered(**replied(OutcomeType.SALE)),
    replied(OutcomeType.INTEREST, delivery_inferred=True, delivery_inferred_at=NOW),
    delivered(**replied(OutcomeType.INTEREST, delivery_inferred=True, delivery_inferred_at=NOW)),
    {"status": RecipientStatus.FAILED, "failed_at": NOW},
    {"status": RecipientStatus.FAILED, "failed_at": NOW, "delivery_inferred": True, "replied_at": NOW},
    {"status": RecipientStatus.DEFERRED},
    {"status": RecipientStatus.FAILED, "wamid": None, "sent_at": None},
    {"status": RecipientStatus.UNKNOWN, "wamid": None, "sent_at": None},
    {"status": RecipientStatus.QUEUED, "wamid": None, "sent_at": None},
    {"status": RecipientStatus.SENDING, "wamid": None, "sent_at": None},
    {"status": RecipientStatus.DRAFT, "wamid": None, "sent_at": None},
    {"status": RecipientStatus.CANCELLED, "wamid": None, "sent_at": None},
    {"status": RecipientStatus.SKIPPED, "wamid": None, "sent_at": None},
    {"status": RecipientStatus.SUPPRESSED, "wamid": None, "sent_at": None},
]


def assert_invariants(result: FunnelOut) -> None:
    s = result.stages
    bases = {
        "eligible": result.eligible,
        "accepted": s.accepted.count,
        "delivered": s.delivered.count,
        "replied": s.replied.count,
    }
    stages = [s.accepted, s.delivered, s.replied, s.interest, s.rejection, s.opt_out, s.photos, s.other]
    for stage in [*stages, s.no_outcome, s.no_reply, result.read_min]:
        base = bases[stage.of]
        assert 0 <= stage.count <= base
        if base == 0:
            assert stage.rate is None
        else:
            assert stage.rate is not None and 0 <= stage.rate <= 1
    assert s.interest.count <= s.replied.count
    # Partições exatas: nada some nem é contado duas vezes.
    outcomes = s.interest.count + s.rejection.count + s.opt_out.count + s.photos.count + s.other.count
    assert outcomes + s.no_outcome.count == s.replied.count
    assert s.replied.count + s.no_reply.count == s.delivered.count
    nd = result.not_delivered
    assert s.delivered.count + nd.failed + nd.rescheduled + nd.pending == s.accepted.count
    assert nd.pending >= 0
    na = result.not_accepted
    assert s.accepted.count + na.failed + na.unknown + na.waiting + na.cancelled == result.eligible
    # Inferidas nunca são confirmadas e suas respostas não estão em "respostas".
    assert result.delivery_inferred.replies <= result.delivery_inferred.count <= nd.failed + nd.pending
    # Por confiança: confirmadas = etapa "respostas"; inferidas disjuntas; cada destinatário uma vez.
    r = result.replies
    assert r.confirmed == s.replied and r.confirmed_direct + r.confirmed_by_user == s.replied.count
    assert min(r.confirmed_direct, r.confirmed_by_user) >= 0
    assert r.identified.count == r.confirmed.count + r.inferred.count <= s.delivered.count
    assert 0 <= r.reacted.count <= s.delivered.count
    for stage in (r.inferred, r.identified, r.reacted):
        assert stage.of == "delivered" and (stage.rate is None) == (s.delivered.count == 0)


@pytest.mark.parametrize("seed", range(6))
async def test_property_numerators_never_exceed_denominators(
    seed: int, db_session: AsyncSession, settings: Settings, owner: User, oferta: Template
) -> None:
    rng = random.Random(seed)
    size = rng.randint(0, 40)
    rows = [dict(rng.choice(_CHOICES)) for _ in range(size)]
    campaign = await campaign_with(db_session, owner, oferta, rows)
    result = await funnel(db_session, campaign, settings)
    assert_invariants(result)
    assert result.eligible + result.excluded.skipped + result.excluded.suppressed == size


# ---------------- de ponta a ponta com o processador do M2 ----------------


async def test_end_to_end_with_events_late_delivery_weak_and_review(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    phones = ["5521987100001", "5521987100002", "5521987100003", "5521987100004"]
    campaign, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta, phones)
    a, b, c, d = (recipients[p] for p in phones)
    at = NOW + timedelta(minutes=5)
    # a: entregue e lida, clica "Quero!" (forte).
    await store(sessionmaker, status_env(a.wamid, "delivered", at, wa_id=phones[0], pricing=True))
    await store(sessionmaker, status_env(a.wamid, "read", at, wa_id=phones[0]))
    await store(
        sessionmaker,
        reply_env("wamid.IN.A", at, wa_id=phones[0], context=a.wamid, payload=f"r{a.id}|b0", button="Quero!"),
    )
    # b: responde ANTES do delivered (inferida); o delivered chega depois (evento tardio).
    await store(
        sessionmaker,
        reply_env(
            "wamid.IN.B", at, wa_id=phones[1], context=b.wamid, payload=f"r{b.id}|b1", button="Não, obrigado"
        ),
    )
    # c: texto livre sem contexto 2 dias depois (fora da janela curta: fraca), fora do funil.
    await store(sessionmaker, reply_env("wamid.IN.C", NOW + timedelta(days=2), wa_id=phones[2], body="tem?"))
    # d: botão com evidência divergente: revisão, sem desfecho.
    await store(
        sessionmaker,
        reply_env("wamid.IN.D", at, wa_id=phones[3], context=d.wamid, payload="r999999|b0", button="Quero!"),
    )
    await run_all(processor(sessionmaker, settings))

    before = await funnel(db_session, campaign, settings)
    assert_invariants(before)
    assert before.stages.delivered.count == 1 and before.stages.replied.count == 1
    assert before.stages.interest.count == 1 and before.stages.rejection.count == 0
    assert before.delivery_inferred.count == 1 and before.delivery_inferred.replies == 1
    assert before.weakly_related_replies.count == 1 and before.weakly_related_replies.recipients == 1
    assert before.needs_review.count == 1
    assert before.read_min.count == 1 and before.cost.billable_reported == 1

    await store(sessionmaker, status_env(b.wamid, "delivered", LATER, wa_id=phones[1]))
    await run_all(processor(sessionmaker, settings))
    after = await funnel(db_session, campaign, settings)
    assert_invariants(after)
    # Confirmada agora: sai de "inferidas" e a resposta e a rejeição entram nas taxas.
    assert after.stages.delivered.count == 2 and after.stages.replied.count == 2
    assert after.stages.rejection.count == 1 and after.delivery_inferred.count == 0
    assert after.stages.replied.rate == 1.0 and after.stages.interest.over_replied == 0.5


# ---------------- API ----------------


async def test_funnel_route(
    client: AsyncClient,
    db_session: AsyncSession,
    settings: Settings,
    test_settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    campaign = await campaign_with(
        db_session, owner, oferta, [delivered(**replied(OutcomeType.INTEREST)), {}]
    )
    operator = await make_user(UserRole.OPERATOR)
    response = await client.get(
        f"/campaigns/{campaign.id}/funnel", headers=auth_headers(operator, test_settings)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["simulated"] is True and body["eligible"] == 2
    assert body["stages"]["delivered"] == {"count": 1, "of": "accepted", "rate": 0.5, "confirmed_only": True}
    assert body["stages"]["interest"]["over_replied"] == 1.0
    assert body["cost"]["actual"] is None and body["cost"]["actual_status"] == "pending_d9"
    assert "sale" not in body["stages"] and body["manual_sales"]["count"] == 0

    missing = await client.get("/campaigns/999999/funnel", headers=auth_headers(operator, test_settings))
    assert missing.status_code == 404
    assert (await client.get(f"/campaigns/{campaign.id}/funnel")).status_code == 401


async def test_late_status_update_is_reflected_without_cache(
    db_session: AsyncSession, settings: Settings, owner: User, oferta: Template
) -> None:
    campaign = await campaign_with(db_session, owner, oferta, [{}])
    assert (await funnel(db_session, campaign, settings)).stages.delivered.count == 0
    await db_session.execute(
        update(CampaignRecipient)
        .where(CampaignRecipient.campaign_id == campaign.id)
        .values(status=RecipientStatus.DELIVERED, delivered_at=NOW)
    )
    await db_session.commit()
    assert (await funnel(db_session, campaign, settings)).stages.delivered.count == 1
