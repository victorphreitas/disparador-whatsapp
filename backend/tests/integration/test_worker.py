import asyncio
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import (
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
    TemplateStatus,
    UserRole,
)
from app.providers.errors import classify
from app.providers.mock import MOCK_TEMPLATES, MockProvider
from app.providers.types import ProviderError, ProviderTemplate, SendOutcome, SendResult, SendTemplateRequest
from app.services import campaigns as campaign_service
from app.services.campaign_state import transition
from app.services.contacts import add_suppression
from app.services.templates import sync_templates, template_fingerprint
from app.workers.run import Worker
from app.workers.scheduler import Scheduler
from app.workers.sender import Sender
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
) -> Campaign:
    campaign = Campaign(
        name="Worker",
        wa_provider=Provider.MOCK,
        created_by=owner.id,
        status=status,
        rate_per_second=rate,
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
    assert retry.status is RecipientStatus.QUEUED and retry.attempts == 1
    assert retry.next_attempt_at == NOW + timedelta(seconds=30) and retry.last_error_code == 130429
    assert unknown.status is RecipientStatus.UNKNOWN and unknown.wamid is None
    assert all(rows[p].status is RecipientStatus.SENT and rows[p].wamid for p in phones[:296])

    suppression = (await db_session.scalars(select(Suppression))).one()
    assert (suppression.phone_e164, suppression.reason) == ("5521988880000", SuppressionReason.UNDELIVERABLE)
    # Contagem por destinatário (cada linha em exatamente um estado; soma = 300).
    assert await counts(sessionmaker, campaign.id) == {
        "sent": 296,
        "failed": 1,
        "deferred": 1,
        "queued": 1,  # o 2222 esperando o backoff
        "unknown": 1,
    }

    # Passou o backoff: o 2222 sai na 2ª tentativa; 1111 continua adiado; 4444 nunca é reenviado.
    clock.now = NOW + timedelta(minutes=5)
    assert await drain(sender) == 1
    rows = await recipients_by_phone(db_session, campaign.id)
    assert rows["5521988882222"].status is RecipientStatus.SENT and rows["5521988882222"].attempts == 2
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
        ["5521997436706"],
        params=["Ana", "Bodytech", "sábado"],
        header="https://exemplo.com/a.jpg",
    )
    provider = CountingProvider(settings)
    await drain(Sender(sessionmaker, provider, settings, clock=Clock()))

    recipient = (await recipients_by_phone(db_session, campaign.id))["5521997436706"]
    (req,) = provider.requests
    assert req.callback_data == f"r:{recipient.id}" and req.to == "5521997436706"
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


async def test_row_given_up_as_unknown_is_never_posted(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """POST muito lento: o agendador marca as linhas reivindicadas como 'unknown' no meio do lote."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(3))
    clock = Clock()

    async def slow_post(call: int) -> None:
        if call == 1:
            clock.now = NOW + timedelta(minutes=11)
            assert await Scheduler(sessionmaker, settings, clock=clock).recover_stale(clock.now) == 3

    provider = CountingProvider(settings, during_post=slow_post)
    await drain(Sender(sessionmaker, provider, settings, clock=clock))
    assert sum(provider.calls.values()) == 1
    rows = sorted((await recipients_by_phone(db_session, campaign.id)).values(), key=lambda r: r.id)
    # A 1ª teve aceitação confirmada pelo provedor → sent; as outras nunca saíram e não saem mais.
    assert [r.status for r in rows] == [
        RecipientStatus.SENT,
        RecipientStatus.UNKNOWN,
        RecipientStatus.UNKNOWN,
    ]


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
    heartbeat = await status_value(db_session, HEARTBEAT)
    assert set(heartbeat) == {"at", "pid", "version"} and heartbeat["version"] == "0.1.0"
    count = await db_session.scalar(select(func.count()).select_from(SystemStatus))
    assert count == 1
