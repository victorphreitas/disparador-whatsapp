import asyncio
import os
import time
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from datetime import time as wall_time
from decimal import Decimal
from functools import partial
from typing import Any
from unittest.mock import Mock

import httpx
import pytest
import respx
from sqlalchemy import Select, Update, func, select, text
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
)
from app.models.enums import (
    CampaignStatus,
    OptInStatus,
    Provider,
    RecipientStatus,
    SendEndpoint,
    SuppressionReason,
    SuppressionSource,
    TemplateCategory,
    TemplateStatus,
    UserRole,
)
from app.providers.d360 import D360Provider
from app.providers.errors import classify, send_error_from_exception
from app.providers.mock import MOCK_TEMPLATES, MockProvider
from app.providers.types import (
    ErrorKind,
    ProviderError,
    ProviderTemplate,
    SendOutcome,
    SendResult,
    SendTemplateRequest,
)
from app.services import campaigns as campaign_service
from app.services.campaign_recipients import recently_marketed
from app.services.campaign_state import transition
from app.services.contacts import add_suppression
from app.services.messaging_limit import next_slot_at, used_last_24h
from app.services.pricing import round_usd
from app.services.templates import sync_templates, template_fingerprint
from app.workers.run import Worker
from app.workers.scheduler import Scheduler
from app.workers.sender import HALTED_REASON, Claimed, Sender, _Halt, _Prepared, _Wait
from app.workers.status import ALERTS, HEARTBEAT, MESSAGING_LIMIT
from tests.conftest import MakeUser

NOW = datetime(2026, 10, 28, 18, 0, tzinfo=UTC)  # quarta-feira, 15:00 em São Paulo (janela aberta)
OFERTA_PARAMS = ["Ana", "JBL Flip", "sexta"]


class _Source:
    name = "mock"

    async def list_templates(self) -> list[ProviderTemplate]:
        return list(MOCK_TEMPLATES)


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class CountingProvider(MockProvider):
    """Mock que conta chamadas por destinatário; `respond` permite forçar um resultado."""

    def __init__(
        self,
        settings: Settings,
        respond: Callable[[SendTemplateRequest], SendResult | None] | None = None,
        on_call: Callable[[], None] | None = None,
        during_post: Callable[[int], Awaitable[None]] | None = None,
    ) -> None:
        super().__init__(settings)
        self.calls: Counter[str] = Counter()
        self.requests: list[SendTemplateRequest] = []
        self._respond = respond
        self._on_call = on_call
        self._during_post = during_post  # recebe o nº da chamada; simula algo acontecendo durante o POST

    async def send_template(self, req: SendTemplateRequest) -> SendResult:
        self.calls[req.callback_data or ""] += 1
        self.requests.append(req)
        await asyncio.sleep(0)  # cede a vez: deixa outro worker concorrer de verdade
        if self._on_call is not None:
            self._on_call()
        if self._during_post is not None:
            await self._during_post(len(self.requests))
        forced = self._respond(req) if self._respond else None
        return forced if forced is not None else await super().send_template(req)


def rejected(code: int, http_status: int = 400) -> SendResult:
    error = ProviderError(
        code=code, title=f"erro {code}", http_status=http_status, kind=classify(code, http_status)
    )
    return SendResult(
        outcome=SendOutcome.REJECTED, http_status=http_status, endpoint_used=SendEndpoint.MOCK, error=error
    )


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
            "retry_base_seconds": 30,
            "max_send_attempts": 5,
            "defer_131049_hours": 24,
            "stale_sending_minutes": 10,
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


async def make_campaign(
    session: AsyncSession,
    owner: User,
    template: Template,
    phones: list[str],
    *,
    status: CampaignStatus = CampaignStatus.RUNNING,
    rate: float | None = None,
    params: list[str] | None = None,
    header: str | None = None,
    provider: Provider = Provider.MOCK,
    budget: str | None = None,
) -> Campaign:
    campaign = Campaign(
        name="Worker",
        wa_provider=provider,
        created_by=owner.id,
        status=status,
        rate_per_second=rate,
        budget_cap_usd=Decimal(budget) if budget else None,
        template_fingerprints={str(template.id): template_fingerprint(template)},
    )
    contacts = [Contact(phone_e164=p, opt_in_status=OptInStatus.OPTED_IN, attributes={}) for p in phones]
    session.add_all([campaign, *contacts])
    await session.flush()
    session.add_all(
        CampaignRecipient(
            campaign_id=campaign.id,
            contact_id=contact.id,
            template_id=template.id,
            params=params or OFERTA_PARAMS,
            header_media_url=header,
            status=RecipientStatus.QUEUED,
            next_attempt_at=NOW - timedelta(minutes=1),
        )
        for contact in contacts
    )
    await session.commit()
    return campaign


async def recipients_by_phone(session: AsyncSession, campaign_id: int) -> dict[str, CampaignRecipient]:
    rows = await session.execute(
        select(CampaignRecipient, Contact.phone_e164)
        .join(Contact, Contact.id == CampaignRecipient.contact_id)
        .where(CampaignRecipient.campaign_id == campaign_id)
        .execution_options(populate_existing=True)
    )
    return {phone: recipient for recipient, phone in rows.all()}


async def drain(sender: Sender) -> int:
    total = 0
    while processed := await sender.run_once():
        total += processed
    return total


async def campaign_status(session: AsyncSession, campaign_id: int) -> Campaign:
    campaign = await session.get(Campaign, campaign_id, populate_existing=True)
    assert campaign is not None
    return campaign


async def status_value(session: AsyncSession, key: str) -> dict[str, Any]:
    row = await session.get(SystemStatus, key, populate_existing=True)
    assert row is not None
    return row.value


def _phones(count: int) -> list[str]:
    return [f"5521987{i:06d}" for i in range(1, count + 1)]


async def counts(sessionmaker: async_sessionmaker[AsyncSession], campaign_id: int) -> dict[str, int]:
    async with sessionmaker() as session:
        return (await campaign_service.recipient_counts(session, [campaign_id]))[campaign_id]


def unknown_result() -> SendResult:
    return SendResult(outcome=SendOutcome.UNKNOWN, endpoint_used=SendEndpoint.MOCK)


# ---------------- 300 destinatários ----------------


async def test_300_recipients_with_mock_failures(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    special = ["5521988880000", "5521988881111", "5521988882222", "5521988884444"]
    phones = _phones(296) + special
    campaign = await make_campaign(db_session, owner, oferta, phones)
    clock = Clock()
    provider = CountingProvider(settings)
    sender = Sender(sessionmaker, provider, settings, clock=clock, jitter=lambda: 0.0)

    assert await drain(sender) == 300
    rows = await recipients_by_phone(db_session, campaign.id)
    failed, deferred, retry, unknown = (rows[p] for p in special)
    assert failed.status is RecipientStatus.FAILED and failed.last_error_code == 131026
    assert deferred.status is RecipientStatus.DEFERRED and deferred.deferred_count == 1
    assert deferred.next_attempt_at == NOW + timedelta(hours=24) and deferred.last_error_code == 131049
    # 130429 é recusa por ritmo, não falha da linha: volta à fila sem gastar tentativa (só conta a recusa).
    assert retry.status is RecipientStatus.QUEUED and (retry.attempts, retry.rate_limited_count) == (0, 1)
    assert retry.next_attempt_at == NOW + timedelta(seconds=30) and retry.last_error_code == 130429
    assert unknown.status is RecipientStatus.UNKNOWN and unknown.wamid is None
    assert all(rows[p].status is RecipientStatus.SENT and rows[p].wamid for p in phones[:296])

    # 131026 é bloqueio técnico, não opt-out: nenhuma supressão, consentimento intacto, contato bloqueado.
    assert (await db_session.scalars(select(Suppression))).all() == []
    blocked = await db_session.get(Contact, failed.contact_id, populate_existing=True)
    assert blocked is not None and blocked.delivery_block_code == 131026
    assert blocked.delivery_blocked_until == NOW + timedelta(days=settings.undeliverable_block_days)
    # Contagem por destinatário (cada linha em exatamente um estado; soma = 300).
    assert await counts(sessionmaker, campaign.id) == {
        "sent": 296,
        "failed": 1,
        "deferred": 1,
        "queued": 1,  # o 2222 esperando o backoff
        "unknown": 1,
    }

    # Passou o backoff: o 2222 sai (a recusa por ritmo não gastou tentativa: 1ª tentativa contada, 1 recusa);
    # 1111 continua adiado; 4444 nunca é reenviado.
    clock.now = NOW + timedelta(minutes=5)
    assert await drain(sender) == 1
    rows = await recipients_by_phone(db_session, campaign.id)
    retried = rows["5521988882222"]
    assert retried.status is RecipientStatus.SENT and (retried.attempts, retried.rate_limited_count) == (1, 1)
    assert rows["5521988881111"].status is RecipientStatus.DEFERRED
    assert rows["5521988884444"].status is RecipientStatus.UNKNOWN

    assert provider.calls[f"r:{retry.id}"] == 2
    assert {key: n for key, n in provider.calls.items() if n != 1} == {f"r:{retry.id}": 2}
    assert sum(provider.calls.values()) == 301
    # O 2222 é UMA linha e conta UMA vez como enviada (attempts = 2); as 301 chamadas ao provedor são
    # tentativas, não envios. Enviadas = linhas com wamid = 297 = mensagens criadas.
    assert await counts(sessionmaker, campaign.id) == {"sent": 297, "failed": 1, "deferred": 1, "unknown": 1}

    sent = [r for r in rows.values() if r.status is RecipientStatus.SENT]
    assert len(sent) == 297
    assert all(r.sent_at is not None and r.endpoint_used is SendEndpoint.MOCK for r in sent)
    messages = list(await db_session.scalars(select(Message)))
    assert len(messages) == 297
    assert (messages[0].body or "").startswith("Ana, chegou JBL Flip na Cluster")
    contact = (await db_session.scalars(select(Contact).where(Contact.phone_e164 == phones[0]))).one()
    assert contact.wa_id == phones[0] and contact.last_marketing_sent_at is not None

    # Ainda há adiado: a campanha não conclui.
    assert await Scheduler(sessionmaker, settings, clock=clock).complete_finished() == []


async def test_request_carries_callback_buttons_and_header(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, owner: User
) -> None:
    await sync_templates(db_session, _Source())
    await db_session.commit()
    convite = (
        await db_session.scalars(select(Template).where(Template.name == "convite_evento_fotos"))
    ).one()
    campaign = await make_campaign(
        db_session,
        owner,
        convite,
        ["5521987654101"],
        params=["Ana", "Bodytech", "sábado"],
        header="https://exemplo.com/a.jpg",
    )
    provider = CountingProvider(settings)
    await drain(Sender(sessionmaker, provider, settings, clock=Clock()))

    recipient = (await recipients_by_phone(db_session, campaign.id))["5521987654101"]
    (req,) = provider.requests
    assert req.callback_data == f"r:{recipient.id}" and req.to == "5521987654101"
    assert [(b.index, b.payload) for b in req.buttons] == [(i, f"r{recipient.id}|b{i}") for i in range(3)]
    assert req.header is not None and (req.header.type, req.header.value) == (
        "image",
        "https://exemplo.com/a.jpg",
    )
    payload = provider.sent_payloads[-1]
    assert payload["biz_opaque_callback_data"] == f"r:{recipient.id}"


# ---------------- concorrência ----------------


async def test_two_concurrent_workers_never_send_twice(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(60))
    small = settings.model_copy(update={"worker_batch_size": 7})
    provider = CountingProvider(small)
    first = Sender(sessionmaker, provider, small, clock=Clock())
    second = Sender(create_sessionmaker(sessionmaker.kw["bind"]), provider, small, clock=Clock())

    done_first, done_second = await asyncio.gather(drain(first), drain(second))
    assert done_first + done_second == 60 and done_first > 0 and done_second > 0
    assert len(provider.calls) == 60 and set(provider.calls.values()) == {1}
    rows = await recipients_by_phone(db_session, campaign.id)
    assert {r.status for r in rows.values()} == {RecipientStatus.SENT}


# ---------------- janela e limite ----------------


@pytest.mark.parametrize(
    ("now", "window"),
    [
        (datetime(2026, 11, 1, 15, 0, tzinfo=UTC), None),  # domingo
        (datetime(2026, 10, 28, 23, 30, tzinfo=UTC), None),  # quarta 20:30 local
        (NOW, ("08:00", "10:00")),  # janela da campanha
    ],
)
async def test_closed_window_sends_nothing(
    now: datetime,
    window: tuple[str, str] | None,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(3))
    if window:
        campaign.send_window_start = datetime.strptime(window[0], "%H:%M").time()
        campaign.send_window_end = datetime.strptime(window[1], "%H:%M").time()
        await db_session.commit()
    provider = CountingProvider(settings)
    assert await drain(Sender(sessionmaker, provider, settings, clock=Clock(now))) == 0
    assert not provider.calls
    rows = await recipients_by_phone(db_session, campaign.id)
    assert {(r.status, r.attempts) for r in rows.values()} == {(RecipientStatus.QUEUED, 0)}


@pytest.mark.parametrize(
    ("now", "posts"),
    [
        pytest.param(datetime(2026, 10, 28, 12, 59, 59, tzinfo=UTC), 0, id="um_segundo_antes_do_inicio"),
        pytest.param(datetime(2026, 10, 28, 13, 0, tzinfo=UTC), 1, id="inicio_inclusivo"),
        pytest.param(datetime(2026, 10, 28, 20, 59, 59, tzinfo=UTC), 1, id="um_segundo_antes_do_fim"),
        pytest.param(datetime(2026, 10, 28, 21, 0, tzinfo=UTC), 0, id="fim_exclusivo"),
    ],
)
async def test_worker_respects_the_window_edges(  # M
    now: datetime,
    posts: int,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Janela 10:00–18:00 em São Paulo (UTC−3), nos dois lados de cada limite."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    campaign.send_window_start, campaign.send_window_end = wall_time(10, 0), wall_time(18, 0)
    (row,) = (await recipients_by_phone(db_session, campaign.id)).values()
    row.next_attempt_at = now - timedelta(minutes=1)
    await db_session.commit()
    provider = CountingProvider(settings)

    await drain(Sender(sessionmaker, provider, settings, clock=Clock(now)))

    assert sum(provider.calls.values()) == posts


async def test_messaging_limit_caps_sends(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(8))
    limited = settings.model_copy(update={"messaging_limit_24h": 5})
    provider = CountingProvider(limited)
    assert await drain(Sender(sessionmaker, provider, limited, clock=Clock())) == 5
    rows = await recipients_by_phone(db_session, campaign.id)
    assert Counter(r.status for r in rows.values()) == {RecipientStatus.SENT: 5, RecipientStatus.QUEUED: 3}
    status = await status_value(db_session, MESSAGING_LIMIT)
    assert status["blocked"] is True and status["used_last_24h"] == 5
    assert status["next_available_at"] == (NOW + timedelta(hours=24)).isoformat()


# ---------------- pausa, presas, encerramento ----------------


async def test_pause_stops_claiming_and_resume_continues(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(9))
    small = settings.model_copy(update={"worker_batch_size": 3})
    provider = CountingProvider(small)
    sender = Sender(sessionmaker, provider, small, clock=Clock())
    assert await sender.run_once() == 3

    await transition(
        db_session, await campaign_status(db_session, campaign.id), CampaignStatus.PAUSED, user=owner
    )
    await db_session.commit()
    assert await sender.run_once() == 0 and sum(provider.calls.values()) == 3

    await transition(
        db_session, await campaign_status(db_session, campaign.id), CampaignStatus.RUNNING, user=owner
    )
    await db_session.commit()
    assert await drain(sender) == 6
    assert len(provider.calls) == 9 and set(provider.calls.values()) == {1}


async def test_stale_sending_becomes_unknown_and_is_never_resent(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(2))
    old, recent = (await recipients_by_phone(db_session, campaign.id)).values()
    old.status, old.locked_at, old.attempts = RecipientStatus.SENDING, NOW - timedelta(minutes=11), 1
    recent.status, recent.locked_at, recent.attempts = RecipientStatus.SENDING, NOW - timedelta(minutes=5), 1
    await db_session.commit()

    clock = Clock()
    assert await Scheduler(sessionmaker, settings, clock=clock).recover_stale(clock.now) == 1
    provider = CountingProvider(settings)
    assert await drain(Sender(sessionmaker, provider, settings, clock=clock)) == 0
    assert not provider.calls
    rows = {r.id: r for r in (await recipients_by_phone(db_session, campaign.id)).values()}
    assert rows[old.id].status is RecipientStatus.UNKNOWN and "desconhecida" in (
        rows[old.id].last_error_title or ""
    )
    assert rows[recent.id].status is RecipientStatus.SENDING


async def test_stop_mid_batch_returns_unsent_rows_to_queue(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(5))
    stop = asyncio.Event()
    provider = CountingProvider(settings, on_call=stop.set)
    assert await Sender(sessionmaker, provider, settings, clock=Clock(), stop=stop).run_once() == 1
    rows = await recipients_by_phone(db_session, campaign.id)
    assert Counter((r.status, r.attempts, r.locked_at) for r in rows.values()) == {
        (RecipientStatus.SENT, 1, None): 1,
        (RecipientStatus.QUEUED, 0, None): 4,
    }


# ---------------- reações por ErrorKind ----------------


async def test_three_template_errors_pause_the_campaign(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    phones = ["5521911113333", "5521922223333", "5521933333333", "5521944443333"]  # mock: 132000
    campaign = await make_campaign(db_session, owner, oferta, phones)
    provider = CountingProvider(settings)
    await drain(Sender(sessionmaker, provider, settings, clock=Clock()))

    assert sum(provider.calls.values()) == 3
    paused = await campaign_status(db_session, campaign.id)
    assert paused.status is CampaignStatus.PAUSED and "3 erros de template" in (paused.pause_reason or "")
    rows = await recipients_by_phone(db_session, campaign.id)
    assert Counter(r.status for r in rows.values()) == {RecipientStatus.FAILED: 3, RecipientStatus.QUEUED: 1}
    assert rows[phones[3]].attempts == 0
    alerts = (await status_value(db_session, ALERTS))["items"]
    assert alerts[-1]["campaign_id"] == campaign.id and alerts[-1]["code"] == 132000


async def test_account_error_requeues_and_pauses(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(3))
    provider = CountingProvider(settings, respond=lambda req: rejected(190, 401))
    await drain(Sender(sessionmaker, provider, settings, clock=Clock()))

    assert sum(provider.calls.values()) == 1
    paused = await campaign_status(db_session, campaign.id)
    assert paused.status is CampaignStatus.PAUSED and "Erro de conta: 190" in (paused.pause_reason or "")
    rows = await recipients_by_phone(db_session, campaign.id)
    assert {(r.status, r.attempts) for r in rows.values()} == {(RecipientStatus.QUEUED, 0)}
    assert sorted(r.last_error_code or 0 for r in rows.values()) == [0, 0, 190]


async def test_retryable_gives_up_after_max_attempts(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    two = settings.model_copy(update={"max_send_attempts": 2})
    clock = Clock()
    sender = Sender(
        sessionmaker,
        CountingProvider(two, respond=lambda req: rejected(131000, 500)),
        two,
        clock=clock,
        jitter=lambda: 0.0,
    )
    await drain(sender)
    (row,) = (await recipients_by_phone(db_session, campaign.id)).values()
    assert (row.status, row.attempts) == (RecipientStatus.QUEUED, 1)
    clock.now += timedelta(minutes=1)
    await drain(sender)
    (row,) = (await recipients_by_phone(db_session, campaign.id)).values()
    assert (row.status, row.attempts, row.last_error_code) == (RecipientStatus.FAILED, 2, 131000)


async def test_second_131049_fails_and_131050_suppresses_marketing(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    deferred_phone, optout_phone = "5521900000001", "5521900000002"
    campaign = await make_campaign(db_session, owner, oferta, [deferred_phone, optout_phone])
    clock = Clock()

    def respond(req: SendTemplateRequest) -> SendResult:
        return rejected(131049) if req.to == deferred_phone else rejected(131050)

    sender = Sender(sessionmaker, CountingProvider(settings, respond=respond), settings, clock=clock)
    await drain(sender)
    clock.now += timedelta(hours=25)
    await drain(sender)
    rows = await recipients_by_phone(db_session, campaign.id)
    assert (rows[deferred_phone].status, rows[deferred_phone].deferred_count) == (RecipientStatus.FAILED, 1)
    assert rows[optout_phone].status is RecipientStatus.FAILED
    suppression = (await db_session.scalars(select(Suppression))).one()
    assert (suppression.phone_e164, suppression.reason, suppression.source) == (
        optout_phone,
        SuppressionReason.MARKETING_OPT_OUT,
        SuppressionSource.WEBHOOK_ERROR,
    )


# ---------------- 131026 (bloqueio técnico) x 131050 (preferência) ----------------


async def campaign_for(session: AsyncSession, owner: User, template: Template, contact_id: int) -> Campaign:
    """Nova campanha para um contato que já existe (make_campaign sempre cria contatos)."""
    campaign = await make_campaign(session, owner, template, [])
    session.add(
        CampaignRecipient(
            campaign_id=campaign.id,
            contact_id=contact_id,
            template_id=template.id,
            params=OFERTA_PARAMS,
            status=RecipientStatus.QUEUED,
            next_attempt_at=NOW - timedelta(minutes=1),
        )
    )
    await session.commit()
    return campaign


async def test_131026_blocks_delivery_without_touching_consent(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """131026 na resposta: FAILED, bloqueio temporário auditado, sem supressão e sem mudar opt_in. Outra
    campanha não posta para o número enquanto o bloqueio vale; depois do prazo, posta normalmente."""
    phone = "5521900000011"
    first = await make_campaign(db_session, owner, oferta, [phone])
    clock = Clock()
    provider = CountingProvider(settings, respond=lambda req: rejected(131026))
    await drain(Sender(sessionmaker, provider, settings, clock=clock))
    [row] = (await recipients_by_phone(db_session, first.id)).values()
    assert (row.status, row.last_error_code) == (RecipientStatus.FAILED, 131026)
    contact = await db_session.get(Contact, row.contact_id, populate_existing=True)
    assert contact is not None
    consent_before = contact.opt_in_status
    assert consent_before is OptInStatus.OPTED_IN
    assert (contact.delivery_block_code, contact.delivery_blocked_at) == (131026, NOW)
    assert (await db_session.scalars(select(Suppression))).all() == []
    [audit] = (
        await db_session.scalars(select(AuditLog).where(AuditLog.action == "contact.delivery_block"))
    ).all()
    assert audit.data is not None
    assert audit.data["consent_changed"] is False and audit.data["origin"] == "send_response"
    assert audit.data["recipient_id"] == row.id
    assert not (await db_session.scalars(select(AuditLog).where(AuditLog.action.like("%suppress%")))).all()

    posts = len(provider.requests)
    second = await campaign_for(db_session, owner, oferta, contact.id)
    await drain(Sender(sessionmaker, provider, settings, clock=clock))
    [skipped] = (await recipients_by_phone(db_session, second.id)).values()
    assert (skipped.status, skipped.last_error_code) == (RecipientStatus.SKIPPED, 131026)
    assert skipped.last_error_title is not None and "bloqueado até" in skipped.last_error_title
    assert len(provider.requests) == posts  # recusado na porta: nenhum POST

    clock.now = NOW + timedelta(days=settings.undeliverable_block_days, minutes=1)
    provider._respond = None
    third = await campaign_for(db_session, owner, oferta, contact.id)
    await drain(Sender(sessionmaker, provider, settings, clock=clock))
    [sent] = (await recipients_by_phone(db_session, third.id)).values()
    assert sent.status is RecipientStatus.SENT and len(provider.requests) == posts + 1
    contact = await db_session.get(Contact, row.contact_id, populate_existing=True)
    assert contact is not None and contact.opt_in_status is consent_before


async def test_131050_suppresses_with_evidence_and_131026_does_not(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    optout_phone, undeliverable_phone = "5521900000021", "5521900000022"
    campaign = await make_campaign(db_session, owner, oferta, [optout_phone, undeliverable_phone])

    def respond(req: SendTemplateRequest) -> SendResult:
        return rejected(131050) if req.to == optout_phone else rejected(131026)

    await drain(Sender(sessionmaker, CountingProvider(settings, respond=respond), settings, clock=Clock()))
    rows = await recipients_by_phone(db_session, campaign.id)
    [suppression] = (await db_session.scalars(select(Suppression))).all()
    assert (suppression.phone_e164, suppression.reason, suppression.source) == (
        optout_phone,
        SuppressionReason.MARKETING_OPT_OUT,
        SuppressionSource.WEBHOOK_ERROR,
    )
    optout = await db_session.get(Contact, rows[optout_phone].contact_id, populate_existing=True)
    blocked = await db_session.get(Contact, rows[undeliverable_phone].contact_id, populate_existing=True)
    assert optout is not None and blocked is not None
    assert optout.delivery_blocked_until is None  # 131050 não é bloqueio técnico
    assert blocked.delivery_blocked_until is not None and blocked.opt_in_status is OptInStatus.OPTED_IN


# ---------------- re-checagens antes do envio ----------------


async def test_consent_is_rechecked_before_each_send(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    ok, suppressed, no_opt_in = "5521900000001", "5521900000002", "5521900000003"
    campaign = await make_campaign(db_session, owner, oferta, [ok, suppressed, no_opt_in])
    # Depois do start: um pediu para sair (variante sem o 9º dígito), outro perdeu o opt-in.
    await add_suppression(
        db_session, "552100000002", reason=SuppressionReason.OPT_OUT, source=SuppressionSource.KEYWORD
    )
    contact = (await db_session.scalars(select(Contact).where(Contact.phone_e164 == no_opt_in))).one()
    contact.opt_in_status = OptInStatus.UNKNOWN
    await db_session.commit()

    provider = CountingProvider(settings)
    await drain(Sender(sessionmaker, provider, settings, clock=Clock()))
    rows = await recipients_by_phone(db_session, campaign.id)
    assert rows[ok].status is RecipientStatus.SENT
    assert rows[suppressed].status is RecipientStatus.SUPPRESSED
    assert rows[no_opt_in].status is RecipientStatus.SUPPRESSED
    assert [req.to for req in provider.requests] == [ok]


@pytest.mark.parametrize(
    ("change", "reason"), [("components", "mudou depois do upload"), ("status", "deixaram de estar aptos")]
)
async def test_template_changed_after_start_pauses_without_sending(
    change: str,
    reason: str,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(2))
    if change == "components":
        oferta.components = [{"type": "BODY", "text": "{{1}}, texto novo com {{2}} e {{3}}."}]
    else:
        oferta.status = TemplateStatus.PAUSED  # pausado pela Meta depois do start
    await db_session.commit()

    provider = CountingProvider(settings)
    await drain(Sender(sessionmaker, provider, settings, clock=Clock()))
    assert not provider.calls
    paused = await campaign_status(db_session, campaign.id)
    assert paused.status is CampaignStatus.PAUSED and reason in (paused.pause_reason or "")
    rows = await recipients_by_phone(db_session, campaign.id)
    assert {(r.status, r.attempts) for r in rows.values()} == {(RecipientStatus.QUEUED, 0)}


async def test_frequency_cap_is_rechecked_before_send(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    recent, ok = "5521900000001", "5521900000002"
    campaign = await make_campaign(db_session, owner, oferta, [recent, ok])
    # Depois do start, o contato recebeu marketing por outra campanha (cap padrão: 7 dias).
    contact = (await db_session.scalars(select(Contact).where(Contact.phone_e164 == recent))).one()
    contact.last_marketing_sent_at = NOW - timedelta(days=1)
    await db_session.commit()

    provider = CountingProvider(settings)
    await drain(Sender(sessionmaker, provider, settings, clock=Clock()))
    assert [req.to for req in provider.requests] == [ok]
    rows = await recipients_by_phone(db_session, campaign.id)
    assert rows[recent].status is RecipientStatus.SKIPPED
    assert [e["code"] for e in rows[recent].validation_errors] == ["FREQUENCY_CAP"]
    assert rows[ok].status is RecipientStatus.SENT


async def test_window_closing_mid_batch_stops_new_posts(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(4))
    clock = Clock()

    async def close_window(call: int) -> None:
        clock.now = datetime(2026, 10, 28, 23, 0, tzinfo=UTC)  # 20:00 local: fim (exclusivo) da janela

    provider = CountingProvider(settings, during_post=close_window)
    assert await Sender(sessionmaker, provider, settings, clock=clock).run_once() == 4
    assert sum(provider.calls.values()) == 1
    assert await counts(sessionmaker, campaign.id) == {"sent": 1, "queued": 3}
    rows = await recipients_by_phone(db_session, campaign.id)
    assert sorted(r.attempts for r in rows.values()) == [0, 0, 0, 1]


# ---------------- pausa/cancelamento durante um lote ----------------


@pytest.mark.parametrize("target", [CampaignStatus.PAUSED, CampaignStatus.CANCELLED])
@pytest.mark.parametrize("in_flight", ["accepted", "unknown", "retry"])
async def test_pause_or_cancel_during_batch(
    target: CampaignStatus,
    in_flight: str,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """A API pausa/cancela durante o 2º POST de um lote de 5 já reivindicado."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(5))

    async def api_changes_state(call: int) -> None:
        if call != 2:
            return
        async with sessionmaker() as session:
            current = await session.get(Campaign, campaign.id)
            assert current is not None
            if target is CampaignStatus.CANCELLED:
                await campaign_service.cancel(session, current, user=owner)
            else:
                await transition(session, current, CampaignStatus.PAUSED, user=owner)
            await session.commit()

    def respond(req: SendTemplateRequest) -> SendResult | None:
        if len(provider.requests) != 2 or in_flight == "accepted":
            return None
        return unknown_result() if in_flight == "unknown" else rejected(130429)

    provider = CountingProvider(settings, respond=respond, during_post=api_changes_state)
    sender = Sender(sessionmaker, provider, settings, clock=Clock(), jitter=lambda: 0.0)
    assert await sender.run_once() == 5
    assert await drain(sender) == 0

    # Nenhum POST novo depois que a mudança foi observada: só as 2 chamadas.
    assert sum(provider.calls.values()) == 2 and set(provider.calls.values()) == {1}
    assert (await campaign_status(db_session, campaign.id)).status is target

    # O POST em curso tem o resultado gravado; as 3 linhas não enviadas ficam consistentes.
    rest = "queued" if target is CampaignStatus.PAUSED else "cancelled"
    second = {"accepted": "sent", "unknown": "unknown", "retry": rest}[in_flight]
    expected = Counter({"sent": 1, rest: 3})
    expected[second] += 1
    assert await counts(sessionmaker, campaign.id) == dict(expected)
    rows = sorted((await recipients_by_phone(db_session, campaign.id)).values(), key=lambda r: r.id)
    assert all(r.locked_at is None for r in rows)
    assert [r.attempts for r in rows[2:]] == [0, 0, 0]  # devolvidas sem gastar tentativa

    if target is CampaignStatus.PAUSED:  # retomar envia só o que faltou, sem repetir ninguém
        await transition(
            db_session, await campaign_status(db_session, campaign.id), CampaignStatus.RUNNING, user=owner
        )
        await db_session.commit()
        sender._clock = Clock(NOW + timedelta(minutes=5))
        await drain(sender)
        assert set(provider.calls.values()) == {1} or in_flight == "retry"
        assert len(provider.calls) == 5
        assert (await counts(sessionmaker, campaign.id)).get("queued") is None


async def test_slow_post_expires_only_the_reservations_and_each_row_goes_out_once(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """POST muito lento: o agendador resolve o lote no meio, cada linha conforme o que está provado."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(3))
    clock = Clock()

    async def slow_post(call: int) -> None:
        if call == 1:
            clock.now = NOW + timedelta(minutes=11)
            assert await Scheduler(sessionmaker, settings, clock=clock).recover_stale(clock.now) == 3

    provider = CountingProvider(settings, during_post=slow_post)
    await drain(Sender(sessionmaker, provider, settings, clock=clock))
    rows = sorted((await recipients_by_phone(db_session, campaign.id)).values(), key=lambda r: r.id)
    # A 1ª estava autorizada: virou 'unknown' e o aceite do provedor a confirmou. As outras eram só reservas,
    # que provam que o POST não começou: voltaram à fila, sem bloquear ninguém por 7 dias, e saíram uma vez.
    assert provider.calls == {f"r:{r.id}": 1 for r in rows}
    assert [(r.status, r.attempts) for r in rows] == [(RecipientStatus.SENT, 1)] * 3


# ---------------- falha entre o POST e o commit ----------------


class ProcessDied(BaseException):
    """Simula a morte do processo (SIGKILL, OOM, queda da máquina): nada mais roda no worker."""


@pytest.mark.parametrize("failure", ["process_dies_after_accept", "commit_fails"])
async def test_failure_between_post_and_commit_never_resends(
    failure: str,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(3))
    clock = Clock()
    first = CountingProvider(settings)
    if failure == "process_dies_after_accept":
        accept = first.send_template

        async def accept_then_die(req: SendTemplateRequest) -> SendResult:
            result = await accept(req)
            assert result.outcome is SendOutcome.ACCEPTED and result.wamid
            raise ProcessDied

        monkeypatch.setattr(first, "send_template", accept_then_die)
    else:

        async def db_down(*args: object, **kwargs: object) -> None:
            raise OSError("conexão com o banco caiu")

        monkeypatch.setattr(Sender, "_mark_sent", db_down)

    with pytest.raises((ProcessDied, OSError)):
        await Sender(sessionmaker, first, settings, clock=clock).run_once()
    monkeypatch.undo()
    rows = sorted((await recipients_by_phone(db_session, campaign.id)).values(), key=lambda r: r.id)
    lost = rows[0]
    assert (lost.status, lost.attempts, lost.wamid) == (RecipientStatus.SENDING, 1, None)
    assert [(r.status, r.attempts) for r in rows[1:]] == [(RecipientStatus.QUEUED, 0)] * 2
    assert first.calls == {f"r:{lost.id}": 1}

    # "Reinício": worker novo. A linha 'sending' não é reivindicada; as outras saem normalmente.
    second = CountingProvider(settings)
    restarted = Sender(sessionmaker, second, settings, clock=clock)
    assert await drain(restarted) == 2
    # Passado o limite, o agendador a dá como 'unknown' — e ela continua sem ser reenviada.
    clock.now = NOW + timedelta(minutes=11)
    assert await Scheduler(sessionmaker, settings, clock=clock).recover_stale(clock.now) == 1
    assert await drain(restarted) == 0
    assert f"r:{lost.id}" not in second.calls and sum(second.calls.values()) == 2
    assert await counts(sessionmaker, campaign.id) == {"sent": 2, "unknown": 1}
    messages = await db_session.scalar(
        select(func.count()).select_from(Message).where(Message.campaign_recipient_id == lost.id)
    )
    assert messages == 0  # fica para o B10 reconciliar pelo biz_opaque_callback_data


# ---------------- ritmo ----------------


async def test_rate_limit_20_sends_at_10_per_second(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    await make_campaign(db_session, owner, oferta, _phones(20), rate=10)
    started = time.monotonic()
    assert await drain(Sender(sessionmaker, CountingProvider(settings), settings, clock=Clock())) == 20
    assert time.monotonic() - started >= 1.85


# ---------------- agendador e worker ----------------


async def test_scheduler_starts_due_and_completes_finished(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    due = await make_campaign(db_session, owner, oferta, _phones(1), status=CampaignStatus.SCHEDULED)
    due.scheduled_at = NOW - timedelta(minutes=1)
    later = await make_campaign(db_session, owner, oferta, ["5521900000009"], status=CampaignStatus.SCHEDULED)
    later.scheduled_at = NOW + timedelta(hours=1)
    await db_session.commit()

    clock = Clock()
    scheduler = Scheduler(sessionmaker, settings, clock=clock)
    await scheduler.run_once()
    assert (await campaign_status(db_session, due.id)).status is CampaignStatus.RUNNING
    assert (await campaign_status(db_session, later.id)).status is CampaignStatus.SCHEDULED

    await drain(Sender(sessionmaker, CountingProvider(settings), settings, clock=clock))
    await scheduler.run_once()
    finished = await campaign_status(db_session, due.id)
    assert finished.status is CampaignStatus.COMPLETED and finished.finished_at is not None


async def test_worker_heartbeat_and_graceful_stop(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    worker = Worker(
        sessionmaker, CountingProvider(settings), settings.model_copy(update={"worker_poll_seconds": 0.05})
    )
    task = asyncio.create_task(worker.run())
    await asyncio.sleep(0.3)
    worker.stop.set()
    await asyncio.wait_for(task, timeout=5)
    heartbeat = await status_value(db_session, HEARTBEAT)  # legado: último heartbeat de qualquer worker
    assert {"at", "pid", "version"} <= set(heartbeat) and heartbeat["version"] == "0.1.0"
    assert heartbeat["worker_id"] == worker.worker_id and heartbeat["pid"] == os.getpid()
    # M3: uma chave por worker; a parada limpa marca stopped_at (o /system/status mostra "parado").
    own = await status_value(db_session, f"worker:{worker.worker_id}")
    assert own["stopped_at"] and own["rate"]["per_second"] == settings.number_rate_per_second
    keys = set((await db_session.scalars(select(SystemStatus.key))).all())
    assert keys == {HEARTBEAT, f"worker:{worker.worker_id}"}


# ---------------- provedor da campanha ----------------

D360_URL = "https://waba-v2.360dialog.io"
PRICE = Decimal("0.0625")
SURCHARGED = Decimal("0.066875")  # 0,0625 + 7%


def named(settings: Settings, name: str) -> CountingProvider:
    provider = CountingProvider(settings)
    provider.name = name
    return provider


def d360_settings(settings: Settings, **overrides: Any) -> Settings:
    # T11 ligada de propósito: rede simulada com respx. O padrão false tem testes próprios.
    return settings.model_copy(
        update={
            "wa_provider": "d360",
            "wa_real_send_enabled": True,
            "d360_base_url": D360_URL,
            "d360_use_marketing_messages_api": True,
            "d360_mm_fallback_to_messages": True,
            "d360_mm_fallback_error_codes": [],
            **overrides,
        }
    )


async def pause_reason_codes(session: AsyncSession, campaign_id: int) -> list[str | None]:
    rows = await session.scalars(
        select(AuditLog.data).where(
            AuditLog.entity == "campaign",
            AuditLog.entity_id == str(campaign_id),
            AuditLog.action == "campaign.transition",
        )
    )
    return [data.get("reason_code") for data in rows if data["to"] == "paused"]


async def assert_blocked_intact(session: AsyncSession, campaign_id: int, code: str, queued: int) -> None:
    """Pausada, com o motivo na auditoria, e toda linha sem envio de volta à fila como estava."""
    campaign = await campaign_status(session, campaign_id)
    assert campaign.status is CampaignStatus.PAUSED and campaign.pause_reason
    assert await pause_reason_codes(session, campaign_id) == [code]
    rows = (await recipients_by_phone(session, campaign_id)).values()
    waiting = [r for r in rows if r.status is RecipientStatus.QUEUED]
    assert len(waiting) == queued
    assert {(r.attempts, r.locked_at, r.next_attempt_at, r.wamid) for r in waiting} <= {
        (0, None, NOW - timedelta(minutes=1), None)
    }
    assert not [r for r in rows if r.status in (RecipientStatus.UNKNOWN, RecipientStatus.SENDING)]


@pytest.mark.parametrize(
    ("campaign_provider", "worker_provider"),
    [
        pytest.param(Provider.MOCK, "d360", id="mock_com_worker_d360"),
        pytest.param(Provider.MOCK, "meta", id="mock_com_worker_meta"),
        pytest.param(Provider.D360, "mock", id="d360_com_worker_mock"),
        pytest.param(Provider.META, "mock", id="meta_com_worker_mock"),
        pytest.param(Provider.META, "d360", id="meta_com_worker_d360"),
    ],
)
async def test_provider_mismatch_never_calls_the_provider(  # A, B, H
    campaign_provider: Provider,
    worker_provider: str,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(3), provider=campaign_provider)
    provider = named(settings, worker_provider)

    await drain(Sender(sessionmaker, provider, settings, clock=Clock()))

    assert not provider.calls
    await assert_blocked_intact(db_session, campaign.id, "provider_mismatch", queued=3)
    assert not await db_session.scalar(select(func.count()).select_from(Message))
    alerts = (await status_value(db_session, ALERTS))["items"]
    assert alerts[-1]["campaign_id"] == campaign.id


@respx.mock(assert_all_called=False)
async def test_global_switch_to_360dialog_never_sends_a_mock_campaign(  # C
    respx_mock: respx.MockRouter,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """O provedor real de verdade, com a rede simulada: nenhuma requisição pode sair."""
    route = respx_mock.route(url__startswith=D360_URL).mock(return_value=httpx.Response(200, json={}))
    campaign = await make_campaign(db_session, owner, oferta, _phones(2))
    real = d360_settings(settings)

    async with httpx.AsyncClient() as client:
        await drain(Sender(sessionmaker, D360Provider(real, client), real, clock=Clock()))

    assert route.call_count == 0
    await assert_blocked_intact(db_session, campaign.id, "provider_mismatch", queued=2)


@respx.mock(assert_all_called=False)
async def test_real_campaign_with_the_matching_provider_is_sent(
    respx_mock: respx.MockRouter,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    phone = "5521987000001"
    accepted = {"contacts": [{"input": phone, "wa_id": phone}], "messages": [{"id": "wamid.D360"}]}
    route = respx_mock.post(f"{D360_URL}/marketing_messages").mock(
        return_value=httpx.Response(200, json=accepted)
    )
    campaign = await make_campaign(db_session, owner, oferta, [phone], provider=Provider.D360)
    real = d360_settings(settings)

    async with httpx.AsyncClient() as client:
        assert await drain(Sender(sessionmaker, D360Provider(real, client), real, clock=Clock())) == 1

    assert route.call_count == 1
    assert (await campaign_status(db_session, campaign.id)).status is CampaignStatus.RUNNING
    rows = await recipients_by_phone(db_session, campaign.id)
    assert rows[phone].status is RecipientStatus.SENT
    assert rows[phone].endpoint_used is SendEndpoint.MARKETING_MESSAGES


async def test_mock_campaign_with_mock_worker_is_sent(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(2))
    provider = CountingProvider(settings)

    assert await drain(Sender(sessionmaker, provider, settings, clock=Clock())) == 2

    assert sum(provider.calls.values()) == 2
    assert await pause_reason_codes(db_session, campaign.id) == []


async def test_aligning_the_provider_and_resuming_recovers_the_campaign(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(2))
    await drain(Sender(sessionmaker, named(settings, "d360"), settings, clock=Clock()))

    await transition(
        db_session, await campaign_status(db_session, campaign.id), CampaignStatus.RUNNING, user=owner
    )
    await db_session.commit()
    provider = CountingProvider(settings)

    assert await drain(Sender(sessionmaker, provider, settings, clock=Clock())) == 2
    assert len(provider.calls) == 2 and set(provider.calls.values()) == {1}


# ---------------- custo máximo ----------------


@pytest.mark.parametrize(
    ("overrides", "unit_max", "note"),
    [
        pytest.param({}, PRICE, None, id="sem_codigos_de_fallback"),
        pytest.param({"d360_mm_fallback_error_codes": [999001]}, SURCHARGED, "inclui", id="com_fallback"),
        pytest.param(
            {"d360_mm_fallback_error_codes": [999001], "d360_mm_fallback_to_messages": False},
            PRICE,
            None,
            id="fallback_desligado",
        ),
    ],
)
async def test_maximum_cost_considers_the_360dialog_fallback(  # D
    overrides: dict[str, Any],
    unit_max: Decimal,
    note: str | None,
    db_session: AsyncSession,
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(2), provider=Provider.D360)

    estimate = await campaign_service.estimate(db_session, campaign, d360_settings(settings, **overrides))

    item = estimate["by_category"]["MARKETING"]
    assert item["endpoint"] is SendEndpoint.MARKETING_MESSAGES
    assert estimate["cost_usd_max"] == item["cost_usd_max"] == unit_max * 2
    # O esperado continua sendo o caminho normal: o fallback só alarga o máximo.
    assert item["unit_price_usd"] == PRICE
    assert estimate["cost_usd_expected"] == item["cost_usd_expected"] == PRICE * 2 * Decimal("0.79")
    assert (estimate["surcharge_note"] is None) == (note is None)


async def test_surcharge_is_never_counted_twice(
    db_session: AsyncSession, settings: Settings, owner: User, oferta: Template
) -> None:
    """Quem já sai por /messages paga +7% uma vez, mesmo com fallback configurado."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(2), provider=Provider.D360)
    sandbox = d360_settings(
        settings,
        d360_base_url="https://waba-sandbox.360dialog.io",
        d360_mm_fallback_error_codes=[999001],
    )

    estimate = await campaign_service.estimate(db_session, campaign, sandbox)

    assert estimate["by_category"]["MARKETING"]["endpoint"] is SendEndpoint.MESSAGES
    assert estimate["cost_usd_max"] == SURCHARGED * 2
    assert estimate["cost_usd_expected"] == round_usd(SURCHARGED * 2 * Decimal("0.79"))


async def test_fallback_can_make_the_limit_refuse_the_start_estimate(  # D, E
    db_session: AsyncSession, settings: Settings, owner: User, oferta: Template
) -> None:
    campaign = await make_campaign(
        db_session, owner, oferta, _phones(2), provider=Provider.D360, budget="0.13"
    )

    without = await campaign_service.estimate(db_session, campaign, d360_settings(settings))
    with_fallback = await campaign_service.estimate(
        db_session, campaign, d360_settings(settings, d360_mm_fallback_error_codes=[999001])
    )

    assert (without["budget_ok"], with_fallback["budget_ok"]) == (True, False)


# ---------------- limite de custo no worker ----------------


async def test_committed_cost_counts_what_may_be_billed(
    db_session: AsyncSession, settings: Settings, owner: User, oferta: Template
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(13), provider=Provider.D360)
    rows = list((await recipients_by_phone(db_session, campaign.id)).values())
    mm = SendEndpoint.MARKETING_MESSAGES
    states: list[tuple[RecipientStatus, SendEndpoint | None, str | None]] = [
        (RecipientStatus.SENT, SendEndpoint.MESSAGES, "w1"),  # aceita por /messages: +7%
        (RecipientStatus.SENT, mm, "w2"),
        (RecipientStatus.DELIVERED, mm, "w3"),
        (RecipientStatus.READ, mm, "w4"),
        (RecipientStatus.FAILED, mm, "w5"),  # aceita pela API: pode ter custado
        (RecipientStatus.SENDING, mm, None),
        (RecipientStatus.UNKNOWN, mm, None),
        (RecipientStatus.FAILED, mm, None),  # recusada: não custa
        (RecipientStatus.QUEUED, None, None),
        (RecipientStatus.DEFERRED, None, None),
        (RecipientStatus.CANCELLED, None, None),
        (RecipientStatus.SUPPRESSED, None, None),
        (RecipientStatus.SKIPPED, None, None),
    ]
    for row, (status, endpoint, wamid) in zip(rows, states, strict=True):
        row.status, row.endpoint_used, row.wamid = status, endpoint, wamid
    await db_session.commit()

    plain = await campaign_service.committed_cost(db_session, campaign, d360_settings(settings))
    fallback = await campaign_service.committed_cost(
        db_session, campaign, d360_settings(settings, d360_mm_fallback_error_codes=[999001])
    )

    assert plain == SURCHARGED + PRICE * 6
    # Sem aceitação confirmada, 'sending' e 'unknown' podem ter ido pelo mais caro.
    assert fallback == SURCHARGED * 3 + PRICE * 4


async def test_limit_stops_new_sends_and_keeps_the_rows(  # E, H
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(6), budget="0.25")  # 4 × 0,0625
    one_by_one = settings.model_copy(update={"worker_batch_size": 1})
    provider = CountingProvider(one_by_one)

    await drain(Sender(sessionmaker, provider, one_by_one, clock=Clock()))

    assert sum(provider.calls.values()) == 4  # exatamente no limite ainda passa
    await assert_blocked_intact(db_session, campaign.id, "budget_limit_reached", queued=2)
    assert "US$ 0.25" in str((await campaign_status(db_session, campaign.id)).pause_reason)
    assert (await counts(sessionmaker, campaign.id)) == {"sent": 4, "queued": 2}


async def test_crash_while_pausing_never_leaves_a_blocked_row_in_sending(  # H
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Se ficasse em 'sending', o agendador a tornaria 'unknown', mesmo sem POST nenhum."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(1), budget="0.01")
    provider = CountingProvider(settings)
    sender = Sender(sessionmaker, provider, settings, clock=Clock())

    async def dies(*_args: Any, **_kwargs: Any) -> None:
        raise ProcessDied

    monkeypatch.setattr(sender, "_pause", dies)
    (row,) = await sender.claim()
    with pytest.raises(ProcessDied):  # sem o run_once: uma queda real não passa pelo tratamento dele
        await sender._process(row)
    monkeypatch.undo()

    assert not provider.calls
    assert await counts(sessionmaker, campaign.id) == {"queued": 1}
    await drain(sender)
    await assert_blocked_intact(db_session, campaign.id, "budget_limit_reached", queued=1)


async def test_campaign_without_limit_is_not_stopped(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(4))

    assert await drain(Sender(sessionmaker, CountingProvider(settings), settings, clock=Clock())) == 4
    assert (await campaign_status(db_session, campaign.id)).status is CampaignStatus.RUNNING


async def test_scheduled_campaign_respects_the_limit(  # F
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """O preço subiu entre o agendamento e o horário: o start aprovou, a porta recusa."""
    campaign = await make_campaign(
        db_session, owner, oferta, _phones(3), status=CampaignStatus.SCHEDULED, budget="0.19"
    )
    campaign.scheduled_at = NOW - timedelta(minutes=1)
    await db_session.commit()
    pricier = settings.model_copy(update={"price_marketing_usd": Decimal("0.10")})
    provider = CountingProvider(pricier)

    await Scheduler(sessionmaker, pricier, clock=Clock()).run_once()
    assert (await campaign_status(db_session, campaign.id)).status is CampaignStatus.RUNNING
    await drain(Sender(sessionmaker, provider, pricier, clock=Clock()))

    assert not provider.calls
    await assert_blocked_intact(db_session, campaign.id, "budget_limit_reached", queued=3)


async def test_resumed_campaign_respects_the_limit_until_it_is_recovered(  # G, H
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(3), budget="0.10")
    one_by_one = settings.model_copy(update={"worker_batch_size": 1})
    provider = CountingProvider(one_by_one)
    sender = Sender(sessionmaker, provider, one_by_one, clock=Clock())
    await drain(sender)
    assert sum(provider.calls.values()) == 1

    await transition(
        db_session, await campaign_status(db_session, campaign.id), CampaignStatus.RUNNING, user=owner
    )
    await db_session.commit()
    await drain(sender)

    assert sum(provider.calls.values()) == 1
    assert await counts(sessionmaker, campaign.id) == {"sent": 1, "queued": 2}
    assert (await campaign_status(db_session, campaign.id)).status is CampaignStatus.PAUSED

    # Corrigida a causa (aqui, a tabela de preços), retomar volta a enviar o que ficou na fila.
    await transition(
        db_session, await campaign_status(db_session, campaign.id), CampaignStatus.RUNNING, user=owner
    )
    await db_session.commit()
    cheaper = one_by_one.model_copy(update={"price_marketing_usd": Decimal("0.03")})
    await drain(Sender(sessionmaker, provider, cheaper, clock=Clock()))

    assert len(provider.calls) == 3 and set(provider.calls.values()) == {1}


async def test_blocked_campaign_can_be_cancelled_with_its_rows(  # H
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(3), budget="0.01")
    await drain(Sender(sessionmaker, CountingProvider(settings), settings, clock=Clock()))

    await campaign_service.cancel(db_session, await campaign_status(db_session, campaign.id), user=owner)
    await db_session.commit()

    assert await counts(sessionmaker, campaign.id) == {"cancelled": 3}


async def test_rejected_attempt_frees_the_limit_for_the_next_row(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Recusa comprovada não custa; a linha só volta a pesar quando for reivindicada de novo."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(2), budget="0.07")
    one_by_one = settings.model_copy(update={"worker_batch_size": 1})
    answers = iter([rejected(130429, 429), None, None])
    provider = CountingProvider(one_by_one, respond=lambda _req: next(answers))
    clock = Clock()
    sender = Sender(sessionmaker, provider, one_by_one, clock=clock, jitter=lambda: 0.0)

    await drain(sender)
    assert await counts(sessionmaker, campaign.id) == {"sent": 1, "queued": 1}

    clock.now = NOW + timedelta(hours=1)
    await drain(sender)

    assert sum(provider.calls.values()) == 2  # a retentativa passaria do limite
    assert await pause_reason_codes(db_session, campaign.id) == ["budget_limit_reached"]
    assert await counts(sessionmaker, campaign.id) == {"sent": 1, "queued": 1}


async def test_price_missing_for_a_billed_row_stops_the_send(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Sem como conferir o limite, não autoriza: a porta falha fechada, sem derrubar o laço."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(2), budget="10")
    other = (await db_session.scalars(select(Template).where(Template.id != oferta.id))).first()
    assert other is not None
    other.category = TemplateCategory.AUTHENTICATION
    sent = list((await recipients_by_phone(db_session, campaign.id)).values())[0]
    sent.template_id, sent.status, sent.wamid = other.id, RecipientStatus.SENT, "w1"
    await db_session.commit()
    provider = CountingProvider(settings)

    await drain(Sender(sessionmaker, provider, settings, clock=Clock()))

    assert not provider.calls
    assert await pause_reason_codes(db_session, campaign.id) == ["budget_unverifiable"]
    assert await counts(sessionmaker, campaign.id) == {"sent": 1, "queued": 1}


# ---------------- limite de custo com dois workers ----------------


async def test_row_in_flight_in_another_worker_holds_the_budget(  # J
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """O POST do primeiro worker ainda não voltou: nada foi aceito, mas o limite já está ocupado."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(3), budget="0.07")
    one_by_one = settings.model_copy(update={"worker_batch_size": 1})
    in_post, release = asyncio.Event(), asyncio.Event()

    async def hold(_call: int) -> None:
        in_post.set()
        await release.wait()

    provider = CountingProvider(one_by_one, during_post=hold)
    first = Sender(sessionmaker, provider, one_by_one, clock=Clock())
    second = Sender(create_sessionmaker(sessionmaker.kw["bind"]), provider, one_by_one, clock=Clock())

    posting = asyncio.create_task(first.run_once())
    await asyncio.wait_for(in_post.wait(), timeout=5)
    await asyncio.wait_for(second.run_once(), timeout=5)
    assert sum(provider.calls.values()) == 1

    release.set()
    await asyncio.wait_for(posting, timeout=5)

    assert sum(provider.calls.values()) == 1
    await assert_blocked_intact(db_session, campaign.id, "budget_limit_reached", queued=2)
    assert await counts(sessionmaker, campaign.id) == {"sent": 1, "queued": 2}


async def test_two_workers_at_the_gate_together_never_pass_the_limit(  # J
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """As duas linhas reivindicadas antes de qualquer porta: cada uma enxerga a outra."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(2), budget="0.07")
    one_by_one = settings.model_copy(update={"worker_batch_size": 1})
    provider = CountingProvider(one_by_one)
    first = Sender(sessionmaker, provider, one_by_one, clock=Clock())
    second = Sender(create_sessionmaker(sessionmaker.kw["bind"]), provider, one_by_one, clock=Clock())
    (row_a,), (row_b,) = await first.claim(), await second.claim()

    await asyncio.gather(first._process(row_a), second._process(row_b))

    assert sum(provider.calls.values()) <= 1
    await assert_blocked_intact(db_session, campaign.id, "budget_limit_reached", queued=2)


@pytest.mark.parametrize("attempt", range(8))
async def test_two_workers_never_authorize_more_than_the_limit(  # J, H
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    attempt: int,
) -> None:
    """Sessões separadas e POSTs lentos: o que saiu nunca passa do limite, e nenhuma linha se perde."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(14), budget="0.25")  # 4 × 0,0625
    small = settings.model_copy(update={"worker_batch_size": 1 + attempt % 3})

    async def slow(_call: int) -> None:
        await asyncio.sleep(0.002)

    provider = CountingProvider(small, during_post=slow)
    first = Sender(sessionmaker, provider, small, clock=Clock())
    second = Sender(create_sessionmaker(sessionmaker.kw["bind"]), provider, small, clock=Clock())

    await asyncio.gather(drain(first), drain(second))

    sent = sum(provider.calls.values())
    assert sent <= 4 and set(provider.calls.values()) <= {1}
    states = await counts(sessionmaker, campaign.id)
    assert (states.get("sent", 0), states["queued"], sum(states.values())) == (sent, 14 - sent, 14)
    assert await pause_reason_codes(db_session, campaign.id) == ["budget_limit_reached"]


# ---------------- unknown no limite de 24 horas ----------------


async def test_unknown_counts_in_the_24h_limit_and_is_never_resent(  # I
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(8))
    rows = list((await recipients_by_phone(db_session, campaign.id)).values())
    for row in rows[:2]:
        row.status = RecipientStatus.UNKNOWN
    await db_session.commit()
    unknown_ids = {f"r:{row.id}" for row in rows[:2]}
    limited = settings.model_copy(update={"messaging_limit_24h": 5})
    provider = CountingProvider(limited)

    assert await drain(Sender(sessionmaker, provider, limited, clock=Clock())) == 3

    assert not unknown_ids & set(provider.calls)
    status = await status_value(db_session, MESSAGING_LIMIT)
    assert status["blocked"] is True and status["used_last_24h"] == 5
    assert await counts(sessionmaker, campaign.id) == {"unknown": 2, "sent": 3, "queued": 3}


async def test_stale_row_turned_unknown_keeps_counting_in_the_limit(  # I
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    (row,) = (await recipients_by_phone(db_session, campaign.id)).values()
    row.status, row.locked_at = RecipientStatus.SENDING, NOW - timedelta(hours=1)
    row.updated_at = NOW - timedelta(days=3)
    await db_session.commit()

    await Scheduler(sessionmaker, settings, clock=Clock()).recover_stale(NOW)

    await db_session.refresh(row)
    assert row.status is RecipientStatus.UNKNOWN
    assert await used_last_24h(db_session, NOW) == 1


async def test_unknown_leaves_the_limit_after_24h(  # I
    db_session: AsyncSession, settings: Settings, owner: User, oferta: Template
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(2))
    old, recent = list((await recipients_by_phone(db_session, campaign.id)).values())
    old.status, old.updated_at = RecipientStatus.UNKNOWN, NOW - timedelta(hours=25)
    recent.status, recent.updated_at = RecipientStatus.UNKNOWN, NOW - timedelta(hours=1)
    await db_session.commit()

    assert await used_last_24h(db_session, NOW) == 1
    assert await next_slot_at(db_session, NOW) == NOW + timedelta(hours=23)


async def test_contact_with_sent_and_unknown_counts_once(  # I
    db_session: AsyncSession, settings: Settings, owner: User, oferta: Template
) -> None:
    first = await make_campaign(db_session, owner, oferta, ["5521987000001"])
    (row,) = (await recipients_by_phone(db_session, first.id)).values()
    row.status, row.sent_at = RecipientStatus.SENT, NOW - timedelta(hours=1)
    second = Campaign(
        name="Outra",
        wa_provider=Provider.MOCK,
        created_by=owner.id,
        status=CampaignStatus.RUNNING,
        template_fingerprints={},
    )
    db_session.add(second)
    await db_session.flush()
    db_session.add(
        CampaignRecipient(
            campaign_id=second.id,
            contact_id=row.contact_id,
            template_id=oferta.id,
            status=RecipientStatus.UNKNOWN,
        )
    )
    await db_session.commit()

    assert await used_last_24h(db_session, NOW) == 1


# ---------------- frequency cap: unknown e campanhas concorrentes ----------------


async def rival_campaign(
    session: AsyncSession, owner: User, template: Template, contact_ids: list[int | None]
) -> Campaign:
    """Campanha em andamento para contatos que já estão em outra (make_campaign cria contatos novos)."""
    campaign = await make_campaign(session, owner, template, [])
    session.add_all(
        CampaignRecipient(
            campaign_id=campaign.id,
            contact_id=contact_id,
            template_id=template.id,
            params=OFERTA_PARAMS,
            status=RecipientStatus.QUEUED,
            next_attempt_at=NOW - timedelta(minutes=1),
        )
        for contact_id in contact_ids
    )
    await session.commit()
    return campaign


async def contact_ids(session: AsyncSession, campaign_id: int) -> list[int | None]:
    return sorted(
        await session.scalars(
            select(CampaignRecipient.contact_id).where(CampaignRecipient.campaign_id == campaign_id)
        )
    )  # type: ignore[type-var]


class HeldPost:
    """Segura o primeiro POST até `release`: outro worker roda com o resultado ainda desconhecido."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def __call__(self, call: int) -> None:
        if call == 1:
            self.started.set()
            await self.release.wait()


def rival_workers(
    sessionmaker: async_sessionmaker[AsyncSession], provider: CountingProvider, settings: Settings
) -> tuple[Sender, Sender]:
    other = create_sessionmaker(sessionmaker.kw["bind"])  # conexões independentes
    return (
        Sender(sessionmaker, provider, settings, clock=Clock()),
        Sender(other, provider, settings, clock=Clock()),
    )


@pytest.mark.parametrize(
    ("status", "sent_at", "updated_at", "blocked"),
    [
        pytest.param(RecipientStatus.SENT, timedelta(days=1), timedelta(days=1), True, id="sent-recente"),
        pytest.param(RecipientStatus.UNKNOWN, None, timedelta(days=1), True, id="unknown-recente"),
        pytest.param(RecipientStatus.FAILED, None, timedelta(days=1), False, id="failed-nao-aceito"),
        pytest.param(RecipientStatus.FAILED, timedelta(days=1), timedelta(days=1), True, id="failed-aceito"),
        pytest.param(RecipientStatus.UNKNOWN, None, timedelta(days=8), False, id="unknown-fora-da-janela"),
        pytest.param(RecipientStatus.SENT, timedelta(days=8), timedelta(days=8), False, id="sent-fora"),
    ],
)
async def test_frequency_cap_counts_what_may_have_been_sent(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    status: RecipientStatus,
    sent_at: timedelta | None,
    updated_at: timedelta,
    blocked: bool,
) -> None:
    earlier = await make_campaign(db_session, owner, oferta, _phones(1), status=CampaignStatus.COMPLETED)
    (before,) = (await recipients_by_phone(db_session, earlier.id)).values()
    before.status, before.sent_at = status, NOW - sent_at if sent_at else None
    before.updated_at = NOW - updated_at
    await db_session.commit()
    campaign = await rival_campaign(db_session, owner, oferta, [before.contact_id])

    provider = CountingProvider(settings)
    await drain(Sender(sessionmaker, provider, settings, clock=Clock()))

    assert sum(provider.calls.values()) == (0 if blocked else 1)
    assert f"r:{before.id}" not in provider.calls  # a linha antiga nunca é reenviada
    (row,) = (await recipients_by_phone(db_session, campaign.id)).values()
    if blocked:
        assert row.status is RecipientStatus.SKIPPED
        assert [e["code"] for e in row.validation_errors] == ["FREQUENCY_CAP"]
    else:
        assert row.status is RecipientStatus.SENT
    await db_session.refresh(before)
    assert before.status is status


@pytest.mark.parametrize(
    ("first_result", "second_status", "posts"),
    [
        pytest.param(None, RecipientStatus.SKIPPED, 1, id="aceita"),
        pytest.param(unknown_result(), RecipientStatus.SKIPPED, 1, id="desconhecida"),
        pytest.param(rejected(131008), RecipientStatus.SENT, 2, id="recusada-com-prova"),
    ],
)
async def test_rival_campaign_waits_for_the_post_in_flight(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    first_result: SendResult | None,
    second_status: RecipientStatus,
    posts: int,
) -> None:
    """O POST da campanha A está em andamento quando o worker da campanha B roda."""
    first_campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    second_campaign = await rival_campaign(
        db_session, owner, oferta, await contact_ids(db_session, first_campaign.id)
    )
    held = HeldPost()

    def respond(_req: SendTemplateRequest) -> SendResult | None:
        return first_result if len(provider.requests) == 1 else None

    provider = CountingProvider(settings, respond=respond, during_post=held)
    first, second = rival_workers(sessionmaker, provider, settings)

    running = asyncio.create_task(first.run_once())
    await asyncio.wait_for(held.started.wait(), timeout=5)
    assert await asyncio.wait_for(second.run_once(), timeout=5) == 0
    assert sum(provider.calls.values()) == 1
    (waiting,) = (await recipients_by_phone(db_session, second_campaign.id)).values()
    assert waiting.status is RecipientStatus.QUEUED and waiting.attempts == 0

    held.release.set()
    await running
    await drain(second)

    assert sum(provider.calls.values()) == posts
    (row,) = (await recipients_by_phone(db_session, second_campaign.id)).values()
    assert row.status is second_status


async def test_same_batch_takes_one_marketing_row_per_contact(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    first = await make_campaign(db_session, owner, oferta, _phones(1))
    second = await rival_campaign(db_session, owner, oferta, await contact_ids(db_session, first.id))
    sender = Sender(sessionmaker, CountingProvider(settings), settings, clock=Clock())

    assert [row.campaign_id for row in await sender.claim()] == [first.id]
    assert await counts(sessionmaker, second.id) == {"queued": 1}


async def test_held_contact_does_not_block_the_rest_of_the_queue(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """A linha retida não ocupa a vaga do lote: mesmo com lote 1, o outro contato segue."""
    first = await make_campaign(db_session, owner, oferta, _phones(1))
    (held_contact,) = await contact_ids(db_session, first.id)
    free = await make_campaign(db_session, owner, oferta, ["5521987000099"], status=CampaignStatus.DRAFT)
    (free_contact,) = await contact_ids(db_session, free.id)
    await rival_campaign(db_session, owner, oferta, [held_contact, free_contact])
    one_by_one = settings.model_copy(update={"worker_batch_size": 1})
    first_worker = Sender(sessionmaker, CountingProvider(one_by_one), one_by_one, clock=Clock())
    second_worker = Sender(sessionmaker, CountingProvider(one_by_one), one_by_one, clock=Clock())

    (claimed,) = await first_worker.claim()
    (next_row,) = await second_worker.claim()

    assert claimed.campaign_id == first.id
    async with sessionmaker() as session:
        taken = await session.get(CampaignRecipient, next_row.id)
    assert taken is not None and taken.contact_id == free_contact


async def test_row_lost_in_sending_releases_the_rival_as_a_skip_never_a_post(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    first = await make_campaign(db_session, owner, oferta, _phones(1))
    second = await rival_campaign(db_session, owner, oferta, await contact_ids(db_session, first.id))
    clock = Clock()
    provider = CountingProvider(settings)
    sender = Sender(sessionmaker, provider, settings, clock=clock)
    (lost,) = await sender.claim()  # a queda: a reserva fica em 'sending' e o POST nunca começou

    assert await sender.run_once() == 0  # a rival segue retida enquanto a outra estiver em 'sending'
    clock.now = NOW + timedelta(minutes=11)
    assert await Scheduler(sessionmaker, settings, clock=clock).recover_stale(clock.now) == 1
    await drain(sender)

    # Sem POST iniciado não há 'unknown': a linha perdida sai uma vez e só então a rival é pulada.
    assert provider.calls == {f"r:{lost.id}": 1}
    assert lost.campaign_id == first.id
    assert await counts(sessionmaker, first.id) == {"sent": 1}
    assert await counts(sessionmaker, second.id) == {"skipped": 1}


@pytest.mark.parametrize("attempt", range(8))
async def test_two_workers_send_one_marketing_message_per_contact(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    attempt: int,
) -> None:
    """Sessões separadas, POSTs lentos e as duas campanhas disputando os mesmos 12 contatos."""
    first = await make_campaign(db_session, owner, oferta, _phones(12))
    second = await rival_campaign(db_session, owner, oferta, await contact_ids(db_session, first.id))
    small = settings.model_copy(update={"worker_batch_size": 1 + attempt % 4})

    async def slow(_call: int) -> None:
        await asyncio.sleep(0.002)

    provider = CountingProvider(small, during_post=slow)
    await asyncio.gather(*(drain(worker) for worker in rival_workers(sessionmaker, provider, small)))
    await drain(Sender(sessionmaker, provider, small, clock=Clock()))  # o que estava retido ao final

    assert Counter(req.to for req in provider.requests) == dict.fromkeys(_phones(12), 1)
    states = [await counts(sessionmaker, campaign.id) for campaign in (first, second)]
    assert sum(state.get("sent", 0) for state in states) == 12
    assert sum(state.get("skipped", 0) for state in states) == 12


@pytest.mark.parametrize(
    "utility_first", [True, False], ids=["utilidade-em-andamento", "marketing-em-andamento"]
)
async def test_frequency_hold_applies_only_between_marketing_rows(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    utility_first: bool,
) -> None:
    utility = (await db_session.scalars(select(Template).where(Template.name == "reativacao_cliente"))).one()
    utility.category = TemplateCategory.UTILITY
    first_template, second_template = (utility, oferta) if utility_first else (oferta, utility)
    first = await make_campaign(db_session, owner, first_template, _phones(1))
    second = await rival_campaign(db_session, owner, second_template, await contact_ids(db_session, first.id))
    one_by_one = settings.model_copy(update={"worker_batch_size": 1})
    sender = Sender(sessionmaker, CountingProvider(one_by_one), one_by_one, clock=Clock())

    claimed = [*await sender.claim(), *await sender.claim()]  # a primeira já está em 'sending' na segunda

    assert [row.campaign_id for row in claimed] == [first.id, second.id]


async def test_frequency_hold_is_off_when_the_cap_is_off(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    first = await make_campaign(db_session, owner, oferta, _phones(1))
    second = await rival_campaign(db_session, owner, oferta, await contact_ids(db_session, first.id))
    no_cap = settings.model_copy(update={"marketing_frequency_cap_days": 0, "worker_batch_size": 1})
    sender = Sender(sessionmaker, CountingProvider(no_cap), no_cap, clock=Clock())

    claimed = [*await sender.claim(), *await sender.claim()]

    assert [row.campaign_id for row in claimed] == [first.id, second.id]


async def test_sending_is_not_counted_at_the_gate(
    db_session: AsyncSession, owner: User, oferta: Template
) -> None:
    """Quem resolve 'sending' é a reivindicação: contar aqui faria duas linhas se bloquearem até o fim."""
    first = await make_campaign(db_session, owner, oferta, _phones(1))
    (row,) = (await recipients_by_phone(db_session, first.id)).values()
    row.status = RecipientStatus.SENDING
    await db_session.commit()
    second = await rival_campaign(db_session, owner, oferta, [row.contact_id])
    contact = await db_session.get(Contact, row.contact_id)
    assert contact is not None

    assert await recently_marketed(db_session, second.id, [contact], NOW - timedelta(days=7)) == set()


async def test_frequency_skip_does_not_change_the_24h_limit(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Contato em duas campanhas, resultado desconhecido na primeira: ocupa uma vaga, não duas."""
    first = await make_campaign(db_session, owner, oferta, _phones(1))
    second = await rival_campaign(db_session, owner, oferta, await contact_ids(db_session, first.id))
    provider = CountingProvider(settings, respond=lambda _req: unknown_result())

    await drain(Sender(sessionmaker, provider, settings, clock=Clock()))

    assert sum(provider.calls.values()) == 1
    assert await counts(sessionmaker, second.id) == {"skipped": 1}
    assert await used_last_24h(db_session, datetime.now(UTC)) == 1


# ---------------- recuperação de envios interrompidos (R1) ----------------

ROUNDS = range(5)  # as corridas são repetidas: uma ordem que falha às vezes precisa aparecer aqui
AFTER_STALE = NOW + timedelta(minutes=11)


class KilledSender(Sender):
    """SIGKILL: ao contrário do SIGTERM, nada roda depois da morte, nem a devolução à fila."""

    async def _release_many(self, *args: Any, **kwargs: Any) -> None:
        return None


_PAUSES: list["Pause"] = []


class Pause:
    """Suspende quem chamar `hit` até `resume`, com a transação aberta e as travas seguras."""

    def __init__(self) -> None:
        self.reached = asyncio.Event()
        self.resume = asyncio.Event()
        _PAUSES.append(self)

    async def hit(self) -> None:
        self.reached.set()
        await self.resume.wait()


@pytest.fixture(autouse=True)
async def _free_paused_transactions(db_session: AsyncSession) -> AsyncIterator[None]:
    """Roda antes da limpeza do banco: um teste que falhe não deixa transação aberta travando o TRUNCATE."""
    yield
    for pause in _PAUSES:
        pause.resume.set()
    _PAUSES.clear()
    pending = asyncio.all_tasks() - {asyncio.current_task()}
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)


class PausingSession(AsyncSession):
    """Pausa o código real logo depois de um comando, antes do commit; produção não precisa de ganchos."""

    pause: Pause | None = None
    matches: Callable[[Any], bool] = staticmethod(lambda _statement: False)

    async def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        result = await super().execute(statement, *args, **kwargs)
        await self._pause_after(statement)
        return result

    async def scalar(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        result = await super().scalar(statement, *args, **kwargs)
        await self._pause_after(statement)
        return result

    async def _pause_after(self, statement: Any) -> None:
        if self.pause is not None and self.matches(statement):
            pause, type(self).pause = self.pause, None  # uma vez só: os próximos comandos seguem
            await pause.hit()


def _releases_reservations(statement: Any) -> bool:
    return isinstance(statement, Update) and "locked_at IS NULL" in str(statement)


def _reads_campaign_status(statement: Any) -> bool:
    return isinstance(statement, Select) and "campaigns.status" in str(statement)


def pausing(
    sessionmaker: async_sessionmaker[AsyncSession], matches: Callable[[Any], bool] = _releases_reservations
) -> tuple[async_sessionmaker[AsyncSession], Pause]:
    """Sessões em conexões próprias que pausam depois do primeiro comando reconhecido por `matches`."""
    pause = Pause()

    class Paused(PausingSession):
        pass

    Paused.pause, Paused.matches = pause, staticmethod(matches)
    return async_sessionmaker(sessionmaker.kw["bind"], class_=Paused, expire_on_commit=False), pause


class PausingGateSender(Sender):
    """Para na porta já decidida, com a transação aberta e a linha travada."""

    def __init__(self, *args: Any, pause: Pause, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._gate_pause = pause

    async def _gate(self, session: AsyncSession, row: Claimed, now: datetime) -> Any:
        verdict = await super()._gate(session, row, now)
        await self._gate_pause.hit()
        return verdict


async def wait_for_lock_wait(sessionmaker: async_sessionmaker[AsyncSession], waiting: int = 1) -> None:
    """Espera outra sessão bloquear numa trava do PostgreSQL: é assim que a ordem das corridas fica exata."""
    query = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    async with asyncio.timeout(5):
        while True:
            async with sessionmaker() as session:
                if (await session.scalar(query) or 0) >= waiting:
                    return
            await asyncio.sleep(0.005)


async def single_row(session: AsyncSession, campaign_id: int) -> CampaignRecipient:
    (row,) = (await recipients_by_phone(session, campaign_id)).values()
    return row


async def reserve_and_expire(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    clock: Clock,
    provider: CountingProvider,
) -> tuple[Sender, Claimed]:
    """Worker reivindica, para de responder e a reserva passa do prazo, ainda sem recuperação."""
    sender = Sender(sessionmaker, provider, settings, clock=clock)
    (row,) = await sender.claim()
    clock.now = AFTER_STALE
    return sender, row


async def recover(sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, clock: Clock) -> int:
    return await Scheduler(sessionmaker, settings, clock=clock).recover_stale(clock.now)


async def authorize(worker: Sender, row: Claimed) -> None:
    """Passa a linha pela porta até gravar locked_at. A vaga do número (M1b.1) pode ainda não estar livre
    logo depois de outra autorização: _Wait não autoriza nada, então espera a vaga e refaz a porta."""
    for _ in range(50):
        prepared = await worker._prepare(row)
        if not isinstance(prepared, _Wait):
            assert isinstance(prepared, _Prepared)
            return
        await asyncio.sleep(prepared.seconds)
    raise AssertionError("a vaga do número não ficou livre")


# ---- onde o processo morreu ----


async def test_death_before_claim_changes_nothing(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(2))
    clock = Clock(AFTER_STALE)
    assert await recover(sessionmaker, settings, clock) == 0
    assert await counts(sessionmaker, campaign.id) == {"queued": 2}
    assert all(r.attempts == 0 for r in (await recipients_by_phone(db_session, campaign.id)).values())


@pytest.mark.parametrize("death", ["depois-da-reivindicacao", "no-ritmo", "dentro-da-porta"])
async def test_death_before_authorization_returns_the_row_and_it_goes_out_once(
    death: str,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(3))
    next_attempt = (await single_or_first(db_session, campaign.id)).next_attempt_at
    clock = Clock()
    provider = CountingProvider(settings)
    dead = KilledSender(sessionmaker, provider, settings, clock=clock)

    async def die(*_args: object, **_kwargs: object) -> None:
        raise ProcessDied

    if death == "depois-da-reivindicacao":
        await dead.claim()
    else:
        with monkeypatch.context() as patch:
            patch.setattr(
                "app.workers.throughput.SharedRateLimiter.acquire"
                if death == "no-ritmo"
                else "app.workers.sender.Sender._gate",
                die,
            )
            with pytest.raises(ProcessDied):
                await dead.run_once()

    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert {(r.status, r.locked_at, r.attempts) for r in rows} == {(RecipientStatus.SENDING, None, 1)}
    # Dentro do prazo a reserva é respeitada: pode ser só um worker lento.
    clock.now = NOW + timedelta(minutes=9)
    assert await recover(sessionmaker, settings, clock) == 0

    clock.now = AFTER_STALE
    assert await recover(sessionmaker, settings, clock) == 3
    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert {
        (r.status, r.locked_at, r.attempts, r.next_attempt_at, r.last_error_title, r.last_error_code)
        for r in rows
    } == {(RecipientStatus.QUEUED, None, 0, next_attempt, None, None)}
    assert await recover(sessionmaker, settings, clock) == 0

    assert not provider.calls
    assert await drain(Sender(sessionmaker, provider, settings, clock=clock)) == 3
    assert set(provider.calls.values()) == {1} and len(provider.calls) == 3
    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert {(r.status, r.attempts) for r in rows} == {(RecipientStatus.SENT, 1)}


async def single_or_first(session: AsyncSession, campaign_id: int) -> CampaignRecipient:
    return next(iter((await recipients_by_phone(session, campaign_id)).values()))


async def test_reservation_recovered_while_the_window_is_closed_waits_for_it(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """A janela não prende linha em 'sending': a reserva volta à fila e o POST só sai quando ela reabrir."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    provider = CountingProvider(settings)
    await Sender(sessionmaker, provider, settings, clock=clock).claim()

    clock.now = NOW + timedelta(hours=8)  # 23:00 em São Paulo
    assert await recover(sessionmaker, settings, clock) == 1
    worker = Sender(sessionmaker, provider, settings, clock=clock)
    assert await drain(worker) == 0
    assert (await single_row(db_session, campaign.id)).status is RecipientStatus.QUEUED
    assert not provider.calls

    clock.now = NOW + timedelta(hours=24)
    assert await drain(worker) == 1
    assert sum(provider.calls.values()) == 1


async def test_authorization_is_committed_before_the_post_starts(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    await make_campaign(db_session, owner, oferta, _phones(1))
    seen: list[tuple[RecipientStatus, datetime | None]] = []

    async def read_from_another_session(_call: int) -> None:
        async with sessionmaker() as session:  # outra conexão: só enxerga o que já teve commit
            row = await session.scalar(select(CampaignRecipient))
            assert row is not None
            seen.append((row.status, row.locked_at))

    provider = CountingProvider(settings, during_post=read_from_another_session)
    await drain(Sender(sessionmaker, provider, settings, clock=Clock()))
    assert seen == [(RecipientStatus.SENDING, NOW)]


@pytest.mark.parametrize("death", ["antes-do-http", "commit-da-porta-ambiguo"])
async def test_death_after_authorization_is_unknown_even_without_any_post(
    death: str,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """O marcador prova só que o POST podia começar: sem prova do contrário, a linha fica 'unknown'."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    rival = await rival_campaign(db_session, owner, oferta, await contact_ids(db_session, campaign.id))
    clock = Clock()
    provider = CountingProvider(settings)
    prepare = Sender._prepare

    async def durable_then_lost(self: Sender, row: Claimed) -> None:
        await prepare(self, row)
        raise OSError("resposta do commit perdida")

    async def never_reaches_http(_req: SendTemplateRequest) -> SendResult:
        raise ProcessDied

    with monkeypatch.context() as patch:
        if death == "antes-do-http":
            patch.setattr(provider, "send_template", never_reaches_http)
            worker: Sender = KilledSender(sessionmaker, provider, settings, clock=clock)
        else:
            # Commit durável com erro no cliente: o worker segue vivo e tenta devolver a linha, sem efeito.
            patch.setattr(Sender, "_prepare", durable_then_lost)
            worker = Sender(sessionmaker, provider, settings, clock=clock)
        with pytest.raises((ProcessDied, OSError)):
            await worker.run_once()

    row = await single_row(db_session, campaign.id)
    assert (row.status, row.locked_at, row.attempts) == (RecipientStatus.SENDING, NOW, 1)

    clock.now = AFTER_STALE
    assert await recover(sessionmaker, settings, clock) == 1
    assert await recover(sessionmaker, settings, clock) == 0
    assert await drain(Sender(sessionmaker, provider, settings, clock=clock)) == 1  # só a rival, pulada
    row = await single_row(db_session, campaign.id)
    await db_session.refresh(row)
    assert (row.status, row.locked_at, row.attempts) == (RecipientStatus.UNKNOWN, NOW, 1)
    assert not provider.calls
    assert await counts(sessionmaker, rival.id) == {"skipped": 1}  # pode ter saído: conta na frequência


async def test_failed_authorization_commit_returns_the_row_to_the_queue(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    gate = Sender._gate
    provider = CountingProvider(settings)

    async def db_down_on_commit(self: Sender, session: AsyncSession, row: Claimed, now: datetime) -> Any:
        await gate(self, session, row, now)
        await session.flush()
        raise OSError("transação desfeita")

    with monkeypatch.context() as patch:
        patch.setattr(Sender, "_gate", db_down_on_commit)
        with pytest.raises(OSError, match="desfeita"):
            await Sender(sessionmaker, provider, settings, clock=Clock()).run_once()

    row = await single_row(db_session, campaign.id)
    assert (row.status, row.locked_at, row.attempts) == (RecipientStatus.QUEUED, None, 0)
    assert not provider.calls


def network_failure(exc: httpx.HTTPError) -> SendResult:
    error = send_error_from_exception(exc)
    return SendResult(
        outcome=SendOutcome.UNKNOWN if error.kind is ErrorKind.OUTCOME_UNKNOWN else SendOutcome.REJECTED,
        endpoint_used=SendEndpoint.MOCK,
        error=error,
    )


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(httpx.ReadTimeout("x"), id="timeout-de-resposta"),
        pytest.param(httpx.WriteTimeout("x"), id="timeout-de-escrita"),
        pytest.param(httpx.ReadError("x"), id="conexao-interrompida"),
        pytest.param(httpx.RemoteProtocolError("x"), id="protocolo-remoto"),
    ],
)
async def test_network_failure_after_the_request_may_have_left_is_never_retried(
    failure: httpx.HTTPError,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    provider = CountingProvider(settings, respond=lambda _req: network_failure(failure))
    worker = Sender(sessionmaker, provider, settings, clock=clock)
    assert await drain(worker) == 1

    clock.now = NOW + timedelta(days=2)
    assert await recover(sessionmaker, settings, clock) == 0
    assert await drain(worker) == 0
    assert sum(provider.calls.values()) == 1
    assert (await single_row(db_session, campaign.id)).status is RecipientStatus.UNKNOWN


async def test_connection_never_established_is_a_proven_failure_and_retries(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()

    def fail_once(_req: SendTemplateRequest) -> SendResult | None:
        return network_failure(httpx.ConnectError("x")) if len(provider.requests) == 1 else None

    provider = CountingProvider(settings, respond=fail_once)
    worker = Sender(sessionmaker, provider, settings, clock=clock, jitter=lambda: 0.0)
    assert await drain(worker) == 1
    row = await single_row(db_session, campaign.id)
    assert (row.status, row.locked_at, row.attempts) == (RecipientStatus.QUEUED, None, 1)

    clock.now = NOW + timedelta(seconds=31)
    assert await drain(worker) == 1
    await db_session.refresh(row)
    assert (row.status, row.attempts) == (RecipientStatus.SENT, 2)
    assert sum(provider.calls.values()) == 2  # a 1ª recusa está provada: isto não é POST duplicado


async def test_account_fatal_releases_the_row_it_posted_and_a_late_rejection_never_undoes_unknown(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    fatal = await make_campaign(db_session, owner, oferta, _phones(1))
    provider = CountingProvider(settings, respond=lambda _req: rejected(131031))
    await drain(Sender(sessionmaker, provider, settings, clock=Clock()))
    row = await single_row(db_session, fatal.id)
    assert (row.status, row.locked_at, row.attempts, row.last_error_code) == (
        RecipientStatus.QUEUED,
        None,
        0,
        131031,
    )
    assert (await campaign_status(db_session, fatal.id)).status is CampaignStatus.PAUSED

    slow = await make_campaign(db_session, owner, oferta, ["5521987999999"])
    clock = Clock()

    async def expired_during_post(_call: int) -> None:
        clock.now = AFTER_STALE
        assert await recover(sessionmaker, settings, clock) == 1

    provider = CountingProvider(
        settings, respond=lambda _req: rejected(131031), during_post=expired_during_post
    )
    await drain(Sender(sessionmaker, provider, settings, clock=clock))
    assert (await single_row(db_session, slow.id)).status is RecipientStatus.UNKNOWN


async def test_stop_while_a_row_is_authorized_keeps_it_and_returns_only_the_reservations(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """SIGTERM no meio do POST: quem já foi autorizado termina; o resto do lote volta na hora."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(3))
    stop = asyncio.Event()
    held = HeldPost()
    provider = CountingProvider(settings, during_post=held)
    worker = Sender(sessionmaker, provider, settings, clock=Clock(), stop=stop)
    running = asyncio.create_task(worker.run_once())
    await asyncio.wait_for(held.started.wait(), timeout=5)
    stop.set()
    held.release.set()
    assert await running == 1
    assert await counts(sessionmaker, campaign.id) == {"sent": 1, "queued": 2}
    assert sum(provider.calls.values()) == 1


# ---- cópia antiga do lote ----


@pytest.mark.parametrize("old_first", [True, False], ids=["antigo-primeiro", "novo-primeiro"])
@pytest.mark.parametrize("attempt", ROUNDS)
async def test_worker_that_lost_the_reservation_never_duplicates_the_new_holder(
    old_first: bool,
    attempt: int,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    provider = CountingProvider(settings)
    old, old_row = await reserve_and_expire(sessionmaker, settings, clock, provider)
    assert await recover(sessionmaker, settings, clock) == 1
    new = Sender(create_sessionmaker(sessionmaker.kw["bind"]), provider, settings, clock=clock)
    (new_row,) = await new.claim()

    steps = [old._process(old_row), new._process(new_row)]
    for step in steps if old_first else reversed(steps):
        await step

    row = await single_row(db_session, campaign.id)
    assert (row.status, row.attempts, row.locked_at) == (RecipientStatus.SENT, 1, None)
    assert sum(provider.calls.values()) == 1


@pytest.mark.parametrize("attempt", range(8))
async def test_old_and_new_holder_race_at_the_gate_and_only_one_posts(
    attempt: int,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    provider = CountingProvider(settings)
    old, old_row = await reserve_and_expire(sessionmaker, settings, clock, provider)
    await recover(sessionmaker, settings, clock)
    new = Sender(create_sessionmaker(sessionmaker.kw["bind"]), provider, settings, clock=clock)
    (new_row,) = await new.claim()

    pair = [old._process(old_row), new._process(new_row)]
    await asyncio.gather(*(pair if attempt % 2 else reversed(pair)))

    assert sum(provider.calls.values()) == 1
    row = await single_row(db_session, campaign.id)
    assert (row.status, row.attempts) == (RecipientStatus.SENT, 1)


async def test_old_holder_stopping_never_releases_a_post_in_flight(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Sem o filtro em _release_many, a linha voltaria à fila com o POST em andamento e sairia duas vezes."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    held = HeldPost()
    provider = CountingProvider(settings, during_post=held)
    old, old_row = await reserve_and_expire(sessionmaker, settings, clock, provider)
    await recover(sessionmaker, settings, clock)
    new = Sender(create_sessionmaker(sessionmaker.kw["bind"]), provider, settings, clock=clock)
    running = asyncio.create_task(new.run_once())
    await asyncio.wait_for(held.started.wait(), timeout=5)

    await old._release_many([old_row], reason="encerramento")
    await old._process(old_row)
    row = await single_row(db_session, campaign.id)
    assert (row.status, row.locked_at, row.attempts) == (RecipientStatus.SENDING, AFTER_STALE, 1)

    held.release.set()
    await running
    await db_session.refresh(row)
    assert (row.status, row.attempts) == (RecipientStatus.SENT, 1)
    assert sum(provider.calls.values()) == 1


@pytest.mark.parametrize("refusal", ["janela-fechada", "suprimido"], ids=["devolve-a-fila", "desfecho-final"])
async def test_gate_refusal_applied_late_never_overwrites_a_newer_authorization(
    refusal: str,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """A recusa roda depois que a transação da porta fecha: outro worker pode autorizar nesse intervalo."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    provider = CountingProvider(settings)
    (claimed,) = await Sender(sessionmaker, provider, settings, clock=clock).claim()
    old_clock = Clock(NOW + timedelta(hours=8)) if refusal == "janela-fechada" else clock
    old = Sender(sessionmaker, provider, settings, clock=old_clock)
    if refusal == "suprimido":
        await add_suppression(
            db_session,
            _phones(1)[0],
            reason=SuppressionReason.UNDELIVERABLE,
            source=SuppressionSource.WEBHOOK_ERROR,
        )
        await db_session.commit()
    async with sessionmaker() as session, session.begin():
        verdict = await old._gate(session, claimed, old_clock())
    if isinstance(verdict, _Halt):  # campanha parada: _prepare devolve a linha à fila depois da porta
        verdict = partial(old._release_many, [claimed], reason=HALTED_REASON)
    assert callable(verdict)
    if refusal == "suprimido":  # a supressão sai do caminho para o outro worker chegar a autorizar
        await db_session.execute(text("DELETE FROM suppressions"))
        await db_session.commit()

    new = Sender(create_sessionmaker(sessionmaker.kw["bind"]), provider, settings, clock=clock)
    await authorize(new, claimed)
    await verdict()

    row = await single_row(db_session, campaign.id)
    assert (row.status, row.locked_at, row.attempts) == (RecipientStatus.SENDING, NOW, 1)


async def test_result_uses_the_counters_of_the_authorization_not_of_the_old_batch(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """131049 só reagenda uma vez, ainda que o POST saia pela cópia antiga, de antes da 1ª reagenda."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    provider = CountingProvider(settings, respond=lambda _req: rejected(131049))
    old, old_row = await reserve_and_expire(sessionmaker, settings, clock, provider)
    await recover(sessionmaker, settings, clock)
    worker = Sender(sessionmaker, provider, settings, clock=clock)
    assert await drain(worker) == 1
    row = await single_row(db_session, campaign.id)
    assert (row.status, row.deferred_count) == (RecipientStatus.DEFERRED, 1)

    clock.now = AFTER_STALE + timedelta(hours=25)
    (new_row,) = await worker.claim()
    assert (old_row.deferred_count, new_row.deferred_count) == (0, 1)
    await old._process(old_row)

    await db_session.refresh(row)
    assert (row.status, row.deferred_count) == (RecipientStatus.FAILED, 1)


# ---- corridas em duas sessões do PostgreSQL, com a ordem forçada por travas reais ----


@pytest.mark.parametrize("attempt", ROUNDS)
async def test_gate_first_blocks_recovery_and_the_authorization_wins(
    attempt: int,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    provider = CountingProvider(settings)
    pause = Pause()
    worker = PausingGateSender(sessionmaker, provider, settings, clock=clock, pause=pause)
    (row,) = await worker.claim()
    clock.now = AFTER_STALE

    gate = asyncio.create_task(worker._process(row))
    await asyncio.wait_for(pause.reached.wait(), timeout=5)
    recovery = asyncio.create_task(recover(create_sessionmaker(sessionmaker.kw["bind"]), settings, clock))
    await wait_for_lock_wait(sessionmaker)
    pause.resume.set()
    await gate

    assert await recovery == 0
    final = await single_row(db_session, campaign.id)
    assert (final.status, final.attempts) == (RecipientStatus.SENT, 1)
    assert sum(provider.calls.values()) == 1


@pytest.mark.parametrize("attempt", ROUNDS)
async def test_recovery_first_blocks_the_gate_and_no_post_starts(
    attempt: int,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    provider = CountingProvider(settings)
    worker, row = await reserve_and_expire(sessionmaker, settings, clock, provider)
    paused_sessions, pause = pausing(sessionmaker)

    recovery = asyncio.create_task(recover(paused_sessions, settings, clock))
    await asyncio.wait_for(pause.reached.wait(), timeout=5)
    gate = asyncio.create_task(worker._process(row))
    await wait_for_lock_wait(sessionmaker)
    pause.resume.set()
    assert await recovery == 1
    await gate

    final = await single_row(db_session, campaign.id)
    assert (final.status, final.attempts, final.locked_at) == (RecipientStatus.QUEUED, 0, None)
    assert not provider.calls
    assert await drain(worker) == 1
    assert sum(provider.calls.values()) == 1


@pytest.mark.parametrize("attempt", ROUNDS)
async def test_claim_during_uncommitted_recovery_skips_the_row_and_takes_it_afterwards(
    attempt: int,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    provider = CountingProvider(settings)
    worker, _row = await reserve_and_expire(sessionmaker, settings, clock, provider)
    paused_sessions, pause = pausing(sessionmaker)

    recovery = asyncio.create_task(recover(paused_sessions, settings, clock))
    await asyncio.wait_for(pause.reached.wait(), timeout=5)
    assert await asyncio.wait_for(worker.claim(), timeout=5) == []  # não bloqueia nem pega a linha
    pause.resume.set()
    assert await recovery == 1

    (again,) = await worker.claim()
    assert again.attempts == 1
    row = await single_row(db_session, campaign.id)
    assert (row.status, row.attempts, row.updated_at) == (RecipientStatus.SENDING, 1, AFTER_STALE)


@pytest.mark.parametrize("attempt", ROUNDS)
async def test_recovery_that_read_an_expired_row_never_touches_the_new_claim(
    attempt: int,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Recuperação lenta: viu a reserva expirada, mas outra recuperação e um novo claim vieram antes."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    provider = CountingProvider(settings)
    worker, _row = await reserve_and_expire(sessionmaker, settings, clock, provider)
    paused_sessions, pause = pausing(sessionmaker, _reads_campaign_status)  # antes do UPDATE

    slow = asyncio.create_task(recover(paused_sessions, settings, clock))
    await asyncio.wait_for(pause.reached.wait(), timeout=5)
    assert await recover(create_sessionmaker(sessionmaker.kw["bind"]), settings, clock) == 1
    (claimed,) = await worker.claim()
    pause.resume.set()

    assert await slow == 0
    row = await single_row(db_session, campaign.id)
    assert (row.status, row.attempts) == (RecipientStatus.SENDING, claimed.attempts)
    assert row.attempts == 1


@pytest.mark.parametrize("attempt", ROUNDS)
async def test_release_blocked_by_the_gate_leaves_the_authorized_row_alone(
    attempt: int,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    provider = CountingProvider(settings)
    pause = Pause()
    worker = PausingGateSender(sessionmaker, provider, settings, clock=Clock(), pause=pause)
    (row,) = await worker.claim()
    stale = Sender(create_sessionmaker(sessionmaker.kw["bind"]), provider, settings, clock=Clock())

    gate = asyncio.create_task(worker._process(row))
    await asyncio.wait_for(pause.reached.wait(), timeout=5)
    release = asyncio.create_task(stale._release_many([row], reason="encerramento"))
    await wait_for_lock_wait(sessionmaker)
    pause.resume.set()
    await asyncio.gather(gate, release)

    final = await single_row(db_session, campaign.id)
    assert (final.status, final.attempts) == (RecipientStatus.SENT, 1)
    assert sum(provider.calls.values()) == 1


@pytest.mark.parametrize("attempt", ROUNDS)
async def test_release_first_blocks_the_gate_and_no_post_starts(
    attempt: int,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    provider = CountingProvider(settings)
    worker = Sender(sessionmaker, provider, settings, clock=Clock())
    (row,) = await worker.claim()
    paused_sessions, pause = pausing(sessionmaker)
    releasing = Sender(paused_sessions, provider, settings, clock=Clock())

    release = asyncio.create_task(releasing._release_many([row], reason="encerramento"))
    await asyncio.wait_for(pause.reached.wait(), timeout=5)
    gate = asyncio.create_task(worker._process(row))
    await wait_for_lock_wait(sessionmaker)
    pause.resume.set()
    await asyncio.gather(gate, release)

    final = await single_row(db_session, campaign.id)
    assert (final.status, final.attempts, final.locked_at) == (RecipientStatus.QUEUED, 0, None)
    assert not provider.calls


@pytest.mark.parametrize("cancel_first", [True, False], ids=["cancelamento-primeiro", "recuperacao-primeiro"])
@pytest.mark.parametrize("attempt", ROUNDS)
async def test_cancel_and_recovery_never_leave_the_row_in_the_queue(
    cancel_first: bool,
    attempt: int,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    provider = CountingProvider(settings)
    worker, _row = await reserve_and_expire(sessionmaker, settings, clock, provider)

    async def cancel_campaign() -> None:
        async with create_sessionmaker(sessionmaker.kw["bind"])() as session, session.begin():
            target = await session.get(Campaign, campaign.id)
            assert target is not None
            await campaign_service.cancel(session, target, user=owner)

    if cancel_first:
        async with create_sessionmaker(sessionmaker.kw["bind"])() as session:
            target = await session.get(Campaign, campaign.id)
            assert target is not None
            await campaign_service.cancel(session, target, user=owner)  # travada, ainda sem commit
            recovery = asyncio.create_task(recover(sessionmaker, settings, clock))
            await wait_for_lock_wait(sessionmaker)
            await session.commit()
        assert await recovery == 1
    else:
        paused_sessions, pause = pausing(sessionmaker)
        recovery = asyncio.create_task(recover(paused_sessions, settings, clock))
        await asyncio.wait_for(pause.reached.wait(), timeout=5)
        cancelling = asyncio.create_task(cancel_campaign())
        await wait_for_lock_wait(sessionmaker)
        pause.resume.set()
        assert await recovery == 1
        await cancelling

    row = await single_row(db_session, campaign.id)
    assert (row.status, row.attempts) == (RecipientStatus.CANCELLED, 0)
    assert await drain(worker) == 0
    assert not provider.calls


@pytest.mark.parametrize("attempt", ROUNDS)
async def test_two_recoveries_apply_once(
    attempt: int,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """A segunda espera a trava da linha; depois do commit da primeira, a linha já não se qualifica."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    await reserve_and_expire(sessionmaker, settings, clock, CountingProvider(settings))
    paused_sessions, pause = pausing(sessionmaker)

    first = asyncio.create_task(recover(paused_sessions, settings, clock))
    await asyncio.wait_for(pause.reached.wait(), timeout=5)
    second = asyncio.create_task(recover(create_sessionmaker(sessionmaker.kw["bind"]), settings, clock))
    await wait_for_lock_wait(sessionmaker)
    pause.resume.set()

    assert sorted(await asyncio.gather(first, second)) == [0, 1]
    row = await single_row(db_session, campaign.id)
    assert (row.status, row.attempts) == (RecipientStatus.QUEUED, 0)


@pytest.mark.parametrize("attempt", ROUNDS)
async def test_simultaneous_recoveries_split_batches_without_double_effects(
    attempt: int,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Duas linhas autorizadas e cinco reservas, em duas campanhas: cada uma muda exatamente uma vez."""
    first = await make_campaign(db_session, owner, oferta, _phones(4))
    second = await make_campaign(db_session, owner, oferta, [f"5521986{i:06d}" for i in range(3)])
    clock = Clock()
    worker = Sender(sessionmaker, CountingProvider(settings), settings, clock=clock)
    claimed = await worker.claim()
    for row in (claimed[0], claimed[-1]):
        await authorize(worker, row)
    clock.now = AFTER_STALE

    results = await asyncio.gather(
        recover(sessionmaker, settings, clock),
        recover(create_sessionmaker(sessionmaker.kw["bind"]), settings, clock),
    )

    assert sum(results) == 7
    state = Counter(await counts(sessionmaker, first.id)) + Counter(await counts(sessionmaker, second.id))
    assert state == {"unknown": 2, "queued": 5}
    rows = list((await recipients_by_phone(db_session, first.id)).values())
    rows += (await recipients_by_phone(db_session, second.id)).values()
    assert {(r.status, r.attempts) for r in rows} == {
        (RecipientStatus.UNKNOWN, 1),
        (RecipientStatus.QUEUED, 0),
    }


@pytest.mark.parametrize("attempt", range(8))
async def test_workers_dying_and_recovering_at_random_never_post_a_row_twice(
    attempt: int,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Vários workers em conexões próprias, lotes abandonados e agendador sempre correndo junto."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(15))
    clock = Clock()
    small = settings.model_copy(update={"worker_batch_size": 1 + attempt % 4})
    other = create_sessionmaker(sessionmaker.kw["bind"])
    third = create_sessionmaker(sessionmaker.kw["bind"])

    async def jitter_post(_call: int) -> None:
        await asyncio.sleep(0.001 * (attempt % 3))

    provider = CountingProvider(small, during_post=jitter_post)
    abandoned = [
        (
            Sender(maker, provider, small, clock=clock),
            await Sender(maker, provider, small, clock=clock).claim(),
        )
        for maker in (sessionmaker, other)
    ]
    clock.now = AFTER_STALE

    async def old_copies_wake_up() -> None:
        for worker, rows in abandoned:
            for row in rows:
                await worker._process(row)

    async def scheduler_keeps_running() -> None:
        for _ in range(10):
            await recover(third, small, clock)
            await asyncio.sleep(0.001)

    await asyncio.gather(
        old_copies_wake_up(),
        scheduler_keeps_running(),
        drain(Sender(sessionmaker, provider, small, clock=clock)),
        drain(Sender(other, provider, small, clock=clock)),
    )
    clock.now = AFTER_STALE + timedelta(minutes=11)
    await recover(third, small, clock)
    await drain(Sender(third, provider, small, clock=clock))

    assert Counter(req.to for req in provider.requests) == dict.fromkeys(_phones(15), 1)
    assert await counts(sessionmaker, campaign.id) == {"sent": 15}
    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert {r.attempts for r in rows} == {1}


# ---- frequência, orçamento, limite, tentativas e auditoria ----


@pytest.mark.parametrize(
    ("authorized", "rival_status"),
    [
        pytest.param(False, RecipientStatus.SENT, id="reserva-nao-bloqueia-7-dias"),
        pytest.param(True, RecipientStatus.SKIPPED, id="autorizada-bloqueia"),
    ],
)
async def test_frequency_blocks_only_what_may_have_gone_out(
    authorized: bool,
    rival_status: RecipientStatus,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    first = await make_campaign(db_session, owner, oferta, _phones(1))
    second = await rival_campaign(db_session, owner, oferta, await contact_ids(db_session, first.id))
    clock = Clock()
    provider = CountingProvider(settings)
    worker = Sender(sessionmaker, provider, settings, clock=clock)
    (row,) = await worker.claim()
    if authorized:
        await authorize(worker, row)
    assert await worker.run_once() == 0  # enquanto o resultado não é conhecido, a rival espera

    clock.now = AFTER_STALE
    assert await recover(sessionmaker, settings, clock) == 1
    if not authorized:  # a primeira campanha desiste: nada dela saiu, e a rival não pode ser punida
        async with sessionmaker() as session, session.begin():
            target = await session.get(Campaign, first.id)
            assert target is not None
            await campaign_service.cancel(session, target, user=owner)
    contact = await session_contact(db_session, first.id)
    recent = await recently_marketed(db_session, second.id, [contact], clock.now - timedelta(days=7))
    await db_session.commit()
    assert recent == ({contact.id} if authorized else set())

    await drain(worker)
    assert (await single_row(db_session, second.id)).status is rival_status
    assert sum(provider.calls.values()) == (0 if authorized else 1)


async def session_contact(session: AsyncSession, campaign_id: int) -> Contact:
    return (
        await session.scalars(
            select(Contact)
            .join(CampaignRecipient, CampaignRecipient.contact_id == Contact.id)
            .where(CampaignRecipient.campaign_id == campaign_id)
        )
    ).one()


async def test_budget_counts_a_recovered_row_once_and_is_never_exceeded(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(1), budget="0.07")  # cabe 1 de 0,0625
    clock = Clock()
    provider = CountingProvider(settings)

    async def committed() -> Decimal:
        target = await campaign_status(db_session, campaign.id)
        value = await campaign_service.committed_cost(db_session, target, settings)
        await db_session.commit()
        return value

    await reserve_and_expire(sessionmaker, settings, clock, provider)
    price = await committed()
    assert price == Decimal("0.0625")
    await recover(sessionmaker, settings, clock)
    assert await committed() == 0

    assert await drain(Sender(sessionmaker, provider, settings, clock=clock)) == 1
    assert await committed() == price
    assert sum(provider.calls.values()) == 1
    assert (await campaign_status(db_session, campaign.id)).status is CampaignStatus.RUNNING


async def test_budget_keeps_counting_an_authorized_row_after_recovery(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Duas linhas, teto para uma: a autorizada que virou 'unknown' segura a outra, sem POST."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(2), budget="0.07")
    clock = Clock()
    provider = CountingProvider(settings)
    worker = Sender(sessionmaker, provider, settings, clock=clock)
    first_row, second_row = await worker.claim()
    await worker._release_many([second_row], reason="teste")
    await authorize(worker, first_row)

    clock.now = AFTER_STALE
    assert await recover(sessionmaker, settings, clock) == 1
    await drain(worker)

    assert not provider.calls
    assert await counts(sessionmaker, campaign.id) == {"unknown": 1, "queued": 1}
    assert (await campaign_status(db_session, campaign.id)).status is CampaignStatus.PAUSED


async def test_limit_frees_recovered_reservations_and_is_never_exceeded(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    limited = settings.model_copy(update={"messaging_limit_24h": 2})
    campaign = await make_campaign(db_session, owner, oferta, _phones(3))
    clock = Clock()
    provider = CountingProvider(limited)
    worker = Sender(sessionmaker, provider, limited, clock=clock)
    assert len(await worker.claim()) == 2
    assert await worker.claim() == []  # as reservas ocupam o limite

    async def used() -> int:
        value = await used_last_24h(db_session, clock.now, include_in_flight=True)
        await db_session.commit()
        return value

    assert await used() == 2
    clock.now = AFTER_STALE
    assert await recover(sessionmaker, limited, clock) == 2
    assert await used() == 0

    await drain(worker)
    assert sum(provider.calls.values()) == 2
    assert await used() == 2
    assert await counts(sessionmaker, campaign.id) == {"sent": 2, "queued": 1}


async def test_repeated_recovery_never_spends_attempts_or_counters(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Mais ciclos que MAX_SEND_ATTEMPTS: a reserva abandonada não consome tentativas nem reagendas."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    worker = Sender(sessionmaker, CountingProvider(settings), settings, clock=clock)
    for _ in range(settings.max_send_attempts + 2):
        assert len(await worker.claim()) == 1
        clock.now += timedelta(minutes=11)
        assert await recover(sessionmaker, settings, clock) == 1

    row = await single_row(db_session, campaign.id)
    assert (row.status, row.attempts, row.deferred_count) == (RecipientStatus.QUEUED, 0, 0)
    assert await drain(worker) == 1
    await db_session.refresh(row)
    assert (row.status, row.attempts) == (RecipientStatus.SENT, 1)


async def test_recovery_leaves_a_log_trail_and_no_campaign_audit_entry(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """audit_log registra decisões sobre a campanha; recuperar linha não muda a campanha nem seu histórico."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(2))
    clock = Clock()
    worker = Sender(sessionmaker, CountingProvider(settings), settings, clock=clock)
    first_row, second_row = await worker.claim()
    await authorize(worker, first_row)
    clock.now = AFTER_STALE

    logger = Mock()
    monkeypatch.setattr("app.workers.scheduler.logger", logger)
    assert await recover(sessionmaker, settings, clock) == 2

    assert (await db_session.scalar(select(func.count()).select_from(AuditLog))) == 0
    assert [(call.args[0], call.kwargs) for call in logger.warning.call_args_list] == [
        ("stale_sending_marked_unknown", {"recipient_id": first_row.id, "campaign_id": campaign.id}),
        (
            "stale_reservation_released",
            {"campaign_id": campaign.id, "status": "queued", "recipient_ids": [second_row.id]},
        ),
    ]


async def test_only_rows_with_a_proven_absence_of_post_leave_sending(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Marcador é possibilidade, nunca prova: reserva no prazo fica; 'unknown' nunca volta para a fila."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(2))
    clock = Clock()
    worker = Sender(sessionmaker, CountingProvider(settings), settings, clock=clock)
    authorized, reserved = await worker.claim()
    await authorize(worker, authorized)
    await db_session.execute(
        text("UPDATE campaign_recipients SET updated_at = :at WHERE id = :id"),
        {"at": AFTER_STALE + timedelta(minutes=5), "id": reserved.id},
    )
    await db_session.commit()

    clock.now = AFTER_STALE
    assert await recover(sessionmaker, settings, clock) == 1
    assert await counts(sessionmaker, campaign.id) == {"unknown": 1, "sending": 1}
    clock.now = NOW + timedelta(days=30)
    assert await recover(sessionmaker, settings, clock) == 1
    assert await counts(sessionmaker, campaign.id) == {"unknown": 1, "queued": 1}


async def test_authorized_row_never_returns_even_if_updated_at_looks_expired(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """updated_at vem do relógio do banco na porta: com o banco atrasado, só o marcador protege a linha."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(1))
    clock = Clock()
    worker = Sender(sessionmaker, CountingProvider(settings), settings, clock=clock)
    (row,) = await worker.claim()
    await authorize(worker, row)
    await db_session.execute(
        text("UPDATE campaign_recipients SET updated_at = :at"), {"at": NOW - timedelta(days=1)}
    )
    await db_session.commit()

    clock.now = NOW + timedelta(minutes=9)  # o marcador ainda está no prazo
    assert await recover(sessionmaker, settings, clock) == 0
    assert await counts(sessionmaker, campaign.id) == {"sending": 1}
