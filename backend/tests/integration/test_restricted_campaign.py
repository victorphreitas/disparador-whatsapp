"""Campanha restrita (scripts/restricted_campaign.py): allowlist, teto de 3 POSTs, T11 só no executor e
processamento só dos eventos novos dos números autorizados.

Dados sintéticos (bloco 98765-41xx), MockProvider contando chamadas, banco de teste. Nenhum HTTP real.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import (
    AuditLog,
    Campaign,
    CampaignRecipient,
    Contact,
    Message,
    Suppression,
    SystemStatus,
    Template,
    User,
    WebhookEvent,
)
from app.models.enums import (
    CampaignStatus,
    MessageDirection,
    OptInStatus,
    RecipientStatus,
    TemplateStatus,
    UserRole,
)
from app.providers.types import SendResult, SendTemplateRequest
from app.services.templates import sync_templates
from scripts import restricted_campaign as rc
from tests.conftest import MakeUser
from tests.integration.test_event_processor import echo_env, history_env, reply_env, status_env, store
from tests.integration.test_worker import (
    NOW,
    Clock,
    CountingProvider,
    _Source,
    make_campaign,
    recipients_by_phone,
    unknown_result,
)

ANA = "5521987654140"
BIA = "5521987654141"
CAIO = "5521987654142"  # nunca autorizado, salvo nos testes de 3 participantes
DUDA = "5521987654144"  # o 4º: sempre acima do teto
CONFIRM = rc.CONFIRMATION


@pytest.fixture
def settings(test_settings: Settings) -> Settings:
    return test_settings.model_copy(
        update={
            "wa_provider": "mock",
            "mock_emit_webhooks": False,
            "send_rate_per_second": 10_000.0,
            "worker_batch_size": 50,
            "messaging_limit_24h": 10_000,
            "send_window_days": ["mon", "tue", "wed", "thu", "fri", "sat"],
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


async def _no_sleep(_: float) -> None:
    return None


def typed(*numbers: str) -> Callable[[str], str]:
    """Simula o getpass: cada número digitado duas vezes, na ordem."""
    queue = [n for n in numbers for _ in (0, 1)]
    return lambda _prompt: queue.pop(0)


async def restricted(
    session: AsyncSession, owner: User, template: Template, phones: list[str] | None = None
) -> Campaign:
    campaign = await make_campaign(session, owner, template, phones or [ANA, BIA])
    await session.execute(
        update(Contact)
        .where(Contact.phone_e164.in_(phones or [ANA, BIA]))
        .values(opt_in_at=NOW - timedelta(days=1), opt_in_source="manual:teste@exemplo.invalid")
    )
    await session.commit()
    return campaign


async def authorize(
    settings: Settings, sessionmaker: async_sessionmaker[AsyncSession], campaign_id: int, *numbers: str
) -> dict[str, Any]:
    return await rc.authorize(
        settings,
        sessionmaker,
        campaign_id,
        minutes=30,
        read_secret=typed(*(numbers or (ANA, BIA))),
        confirm=lambda _p: CONFIRM,
    )


async def run(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    campaign_id: int,
    respond: Callable[[SendTemplateRequest], SendResult | None] | None = None,
) -> tuple[dict[str, Any], CountingProvider]:
    provider = CountingProvider(settings, respond=respond)
    summary = await rc.run(settings, sessionmaker, provider, campaign_id, clock=Clock(), sleep=_no_sleep)
    return summary, provider


async def record(session: AsyncSession, campaign_id: int) -> dict[str, Any] | None:
    row = await session.get(SystemStatus, rc.key_of(campaign_id), populate_existing=True)
    return row.value if row else None


async def count(session: AsyncSession, model: Any, *where: Any) -> int:
    return int(await session.scalar(select(func.count()).select_from(model).where(*where)) or 0)


# ---------------- check (dry-run) ----------------


async def test_check_is_read_only_and_reports_two_recipients(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await restricted(db_session, owner, oferta)
    statuses = await count(db_session, SystemStatus)
    lines = await rc.check(settings, sessionmaker, campaign.id)
    text = "\n".join(lines)
    assert "válidas=2" in text and "PRONTA para autorizar" in text
    assert "final 4140" in text and "final 4141" in text and ANA not in text and BIA not in text
    assert "outras campanhas executáveis: nenhuma" in text
    assert await count(db_session, SystemStatus) == statuses  # nada gravado
    assert await count(db_session, Message) == 0


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("four", r"4 destinatário\(s\) válido\(s\): o teste aceita de 1 a 3"),
        ("other_running", "outras campanhas executáveis"),
        ("draft", "inicie pela interface"),
        ("cancelled", "campanha em 'cancelled'"),
        ("no_opt_in_date", "sem opt-in registrado com data"),
        ("opted_out", "sem opt-in registrado com data"),
        ("suppressed", "descadastrado ou suprimido"),
        ("pending_template", "não está aprovado"),
    ],
)
async def test_authorize_refuses_unsafe_campaigns(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    change: str,
    reason: str,
) -> None:
    phones = [ANA, BIA, CAIO, DUDA] if change == "four" else [ANA, BIA]
    campaign = await restricted(db_session, owner, oferta, phones)
    if change == "other_running":
        await make_campaign(db_session, owner, oferta, ["5521987654143"])
    if change == "draft":
        await db_session.execute(
            update(Campaign).where(Campaign.id == campaign.id).values(status=CampaignStatus.DRAFT)
        )
    if change == "cancelled":
        await db_session.execute(
            update(Campaign).where(Campaign.id == campaign.id).values(status=CampaignStatus.CANCELLED)
        )
    if change == "no_opt_in_date":
        await db_session.execute(update(Contact).where(Contact.phone_e164 == BIA).values(opt_in_at=None))
    if change == "opted_out":
        await db_session.execute(
            update(Contact).where(Contact.phone_e164 == BIA).values(opt_in_status=OptInStatus.OPTED_OUT)
        )
    if change == "suppressed":
        await db_session.execute(
            update(Contact).where(Contact.phone_e164 == BIA).values(opted_out_at=NOW - timedelta(hours=1))
        )
    if change == "pending_template":
        await db_session.execute(
            update(Template).where(Template.id == oferta.id).values(status=TemplateStatus.PENDING)
        )
    await db_session.commit()
    with pytest.raises(rc.Refused, match=reason):
        await authorize(settings, sessionmaker, campaign.id)
    assert await record(db_session, campaign.id) is None


async def test_authorize_binds_exactly_the_typed_numbers(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await restricted(db_session, owner, oferta)
    with pytest.raises(rc.Refused, match="final 4141 não está entre"):
        await authorize(settings, sessionmaker, campaign.id, ANA, CAIO)
    with pytest.raises(rc.Refused, match="diferentes entre si"):
        await authorize(settings, sessionmaker, campaign.id, ANA, ANA)
    mismatch = iter([ANA, BIA])  # número 1 digitado diferente na confirmação
    with pytest.raises(rc.Refused, match="duas vezes não confere"):
        await rc.authorize(
            settings, sessionmaker, campaign.id, minutes=30,
            read_secret=lambda _p: next(mismatch), confirm=lambda _p: CONFIRM,
        )  # fmt: skip
    with pytest.raises(rc.Refused, match="confirmação não digitada"):
        await rc.authorize(
            settings, sessionmaker, campaign.id, minutes=30,
            read_secret=typed(ANA, BIA), confirm=lambda _p: "sim",
        )  # fmt: skip
    assert await record(db_session, campaign.id) is None

    # O wa_id sem o 9º dígito é o mesmo número (forma canônica).
    value = await authorize(settings, sessionmaker, campaign.id, "552187654140", BIA)
    assert value["state"] == "authorized" and value["max_sends"] == 2 and value["sends_used"] == 0
    assert value["allowlist_last4"] == ["4140", "4141"] and len(value["allowlist"]) == 2
    stored = str(await record(db_session, campaign.id))
    assert ANA not in stored and BIA not in stored and "87654140" not in stored  # só HMAC e finais
    audit = (await db_session.scalars(select(AuditLog).where(AuditLog.entity == rc.ENTITY))).one()
    assert "allowlist" not in audit.data
    with pytest.raises(rc.Refused, match="já teve autorização"):
        await authorize(settings, sessionmaker, campaign.id)


async def test_three_participants_are_checked_authorized_and_sent_once(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Teto atual (3, opção A de 11/11/2026): PRONTA, autoriza os 3 e cada um recebe um único POST."""
    assert rc.MAX_SENDS == 3
    campaign = await restricted(db_session, owner, oferta, [ANA, BIA, CAIO])
    text = "\n".join(await rc.check(settings, sessionmaker, campaign.id))
    assert "válidas=3" in text and "PRONTA para autorizar" in text
    value = await authorize(settings, sessionmaker, campaign.id, ANA, BIA, CAIO)
    assert value["max_sends"] == 3 and value["allowlist_last4"] == ["4140", "4141", "4142"]
    summary, provider = await run(settings, sessionmaker, campaign.id)
    assert len(provider.requests) == 3 and set(provider.calls.values()) == {1}
    assert {r.to for r in provider.requests} == {ANA, BIA, CAIO}
    assert summary["state"] == "finished" and summary["sends_used"] == 3
    rows = await recipients_by_phone(db_session, campaign.id)
    assert {r.status for r in rows.values()} == {RecipientStatus.SENT}
    with pytest.raises(rc.Refused, match="não há autorização restrita pendente"):
        await run(settings, sessionmaker, campaign.id)
    assert len(provider.requests) == 3  # repetir o run não gera envio novo


async def test_budget_above_code_ceiling_authorizes_no_post(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Registro adulterado com max_sends 4: o UPDATE condicionado recusa (≤ MAX_SENDS) e nada sai."""
    phones = [ANA, BIA, CAIO, DUDA]
    campaign = await restricted(db_session, owner, oferta, phones)
    allow = {rc.number_digest(settings, p) for p in phones}
    db_session.add(
        SystemStatus(
            key=rc.key_of(campaign.id),
            value={"state": "running", "allowlist": sorted(allow), "max_sends": 4, "sends_used": 0},
        )
    )
    await db_session.commit()
    provider = CountingProvider(settings)
    sender = rc.RestrictedSender(
        sessionmaker, provider, settings, clock=Clock(), campaign_id=campaign.id, allowlist=allow
    )
    for _ in range(3):
        await sender.run_once()
    assert provider.requests == []
    rows = await recipients_by_phone(db_session, campaign.id)
    assert all(r.status is RecipientStatus.QUEUED and r.attempts == 0 for r in rows.values())
    assert (await record(db_session, campaign.id) or {})["sends_used"] == 0


# ---------------- run ----------------


async def test_run_sends_once_to_each_authorized_number_and_never_again(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await restricted(db_session, owner, oferta)
    await authorize(settings, sessionmaker, campaign.id)
    summary, provider = await run(settings, sessionmaker, campaign.id)
    assert len(provider.requests) == 2 and set(provider.calls.values()) == {1}
    assert {r.to for r in provider.requests} == {ANA, BIA}
    assert summary["state"] == "finished" and summary["sends_used"] == 2
    rows = await recipients_by_phone(db_session, campaign.id)
    assert {r.status for r in rows.values()} == {RecipientStatus.SENT}
    assert all(r.wamid for r in rows.values())
    with pytest.raises(rc.Refused, match="não há autorização restrita pendente"):
        await run(settings, sessionmaker, campaign.id)
    assert len(provider.requests) == 2
    out = await count(db_session, Message, Message.direction == MessageDirection.OUT)
    assert out == 2  # aparecem na Inbox


async def test_run_refuses_rows_added_after_authorization(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await restricted(db_session, owner, oferta)
    await authorize(settings, sessionmaker, campaign.id)
    intruder = Contact(phone_e164=CAIO, opt_in_status=OptInStatus.OPTED_IN, opt_in_at=NOW, attributes={})
    db_session.add(intruder)
    await db_session.flush()
    db_session.add(
        CampaignRecipient(
            campaign_id=campaign.id,
            contact_id=intruder.id,
            template_id=oferta.id,
            params=["Caio", "JBL Flip", "sexta"],
            status=RecipientStatus.QUEUED,
            next_attempt_at=NOW - timedelta(minutes=1),
        )
    )
    await db_session.commit()
    with pytest.raises(rc.Refused):
        await run(settings, sessionmaker, campaign.id)
    assert (await record(db_session, campaign.id) or {})["state"] == "authorized"  # nada consumido


async def test_gate_skips_contact_outside_allowlist_and_budget_caps_posts(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await restricted(db_session, owner, oferta, [ANA, BIA, CAIO])
    other = await make_campaign(db_session, owner, oferta, ["5521987654143"])  # outra campanha em execução
    allow = {rc.number_digest(settings, ANA), rc.number_digest(settings, BIA)}
    db_session.add(
        SystemStatus(
            key=rc.key_of(campaign.id),
            value={"state": "running", "allowlist": sorted(allow), "max_sends": 1, "sends_used": 0},
        )
    )
    await db_session.commit()
    provider = CountingProvider(settings)
    sender = rc.RestrictedSender(
        sessionmaker, provider, settings, clock=Clock(), campaign_id=campaign.id, allowlist=allow
    )
    for _ in range(3):  # o run real para quando o teto acaba; aqui a linha devolvida seria pega de novo
        await sender.run_once()
    rows = await recipients_by_phone(db_session, campaign.id)
    assert len(provider.requests) == 1  # teto de 1 POST
    assert (
        rows[CAIO].status is RecipientStatus.SKIPPED and rows[CAIO].last_error_title == rc.OUT_OF_SCOPE_TITLE
    )
    held = [r for p, r in rows.items() if p != CAIO and r.status is RecipientStatus.QUEUED]
    assert len(held) == 1 and held[0].attempts == 0 and held[0].locked_at is None  # sem tentativa gasta
    assert (await record(db_session, campaign.id) or {})["sends_used"] == 1
    other_rows = await recipients_by_phone(db_session, other.id)
    assert {r.status for r in other_rows.values()} == {RecipientStatus.QUEUED}  # outra campanha intocada


async def test_unknown_outcome_is_never_repeated(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await restricted(db_session, owner, oferta)
    await authorize(settings, sessionmaker, campaign.id)
    summary, provider = await run(
        settings, sessionmaker, campaign.id, respond=lambda req: unknown_result() if req.to == ANA else None
    )
    rows = await recipients_by_phone(db_session, campaign.id)
    assert rows[ANA].status is RecipientStatus.UNKNOWN and rows[BIA].status is RecipientStatus.SENT
    assert len(provider.requests) == 2 and summary["sends_used"] == 2


async def test_closed_t11_refuses_before_consuming(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await restricted(db_session, owner, oferta)
    await authorize(settings, sessionmaker, campaign.id)
    real = settings.model_copy(update={"wa_provider": "d360", "wa_real_send_enabled": False})
    with pytest.raises(rc.Refused, match="T11 fechada"):
        await rc.run(real, sessionmaker, CountingProvider(settings), campaign.id, clock=Clock())
    assert (await record(db_session, campaign.id) or {})["state"] == "authorized"


async def test_closed_window_refuses_before_consuming(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await restricted(db_session, owner, oferta)
    await authorize(settings, sessionmaker, campaign.id)
    night = Clock(datetime(2026, 10, 29, 2, 0, tzinfo=UTC))  # 23:00 em São Paulo
    with pytest.raises(rc.Refused, match="fora da janela"):
        await rc.run(settings, sessionmaker, CountingProvider(settings), campaign.id, clock=night)
    assert (await record(db_session, campaign.id) or {})["state"] == "authorized"


async def test_revoked_authorization_stops_posts(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await restricted(db_session, owner, oferta)
    await authorize(settings, sessionmaker, campaign.id)
    await rc.revoke(sessionmaker, campaign.id)
    with pytest.raises(rc.Refused, match="não há autorização restrita pendente"):
        await run(settings, sessionmaker, campaign.id)


# ---------------- eventos restritos ----------------


async def test_events_process_only_new_messages_of_authorized_numbers(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await restricted(db_session, owner, oferta)
    old = await store(sessionmaker, reply_env("wamid.IN.OLD", NOW, wa_id=ANA, body="antes"))
    await authorize(settings, sessionmaker, campaign.id)
    await run(settings, sessionmaker, campaign.id)
    rows = await recipients_by_phone(db_session, campaign.id)
    ana, bia = rows[ANA], rows[BIA]
    later = NOW + timedelta(minutes=5)

    read = await store(sessionmaker, status_env(ana.wamid, "read", later, wa_id="552187654140"))
    late = await store(
        sessionmaker, status_env(ana.wamid, "delivered", later - timedelta(minutes=1), wa_id=ANA)
    )
    stop = await store(sessionmaker, reply_env("wamid.IN.BIA", later, wa_id=BIA, body="SAIR"))
    stranger = await store(sessionmaker, reply_env("wamid.IN.CAIO", later, wa_id=CAIO, body="oi"))
    echo = await store(sessionmaker, echo_env("wamid.ECHO.1", later, to=ANA))
    history = await store(sessionmaker, history_env(ANA, []))

    result = await rc.process_events(settings, sessionmaker, campaign.id, clock=Clock(later))
    assert result == {"processed": 3, "ignored": 3}

    processed = {
        e.id
        for e in await db_session.scalars(
            select(WebhookEvent)
            .where(WebhookEvent.processed_at.is_not(None))
            .execution_options(populate_existing=True)
        )
    }
    assert processed == {read, late, stop}
    assert not {old, stranger, echo, history} & processed  # antigos, outros clientes, ecos e histórico
    rows = await recipients_by_phone(db_session, campaign.id)
    assert rows[ANA].status is RecipientStatus.READ  # o delivered atrasado não regride
    suppression = (await db_session.scalars(select(Suppression))).one()
    assert suppression.phone_e164 == BIA
    bia_contact = await db_session.get(Contact, bia.contact_id, populate_existing=True)
    assert bia_contact is not None and bia_contact.opt_in_status is OptInStatus.OPTED_OUT
    inbound = await count(db_session, Message, Message.direction == MessageDirection.IN)
    assert inbound == 1  # a resposta autorizada entra na Inbox; a do estranho não

    again = await rc.process_events(settings, sessionmaker, campaign.id, clock=Clock(later))
    assert again == {"processed": 0, "ignored": 3}  # idempotente: nada novo


async def test_events_refused_without_started_campaign(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await restricted(db_session, owner, oferta)
    with pytest.raises(rc.Refused, match="sem campanha restrita iniciada"):
        await rc.process_events(settings, sessionmaker, campaign.id)
    await authorize(settings, sessionmaker, campaign.id)
    with pytest.raises(rc.Refused, match="sem campanha restrita iniciada"):
        await rc.process_events(settings, sessionmaker, campaign.id)
