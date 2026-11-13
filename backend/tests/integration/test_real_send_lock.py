"""T11: trava global de envio real no worker e no /system/status, com o banco de teste.

- Trava fechada: o worker não reivindica nada (sem 'sending', sem tentativa, sem giro da fila), nenhum HTTP.
- Linha em retentativa fica como estava (tentativas, último erro, horário).
- Trava fechada durante a espera da vaga da campanha: a porta, refeita, devolve a linha sem gastar tentativa.
- Trava fechada depois da porta (vaga do número já tomada): o provedor barra o POST; a linha volta à fila,
  sem 'unknown', sem supressão e sem falha.
- Trava fechada no meio do lote: o que não saiu volta à fila.
- Mock continua enviando com a trava false.
- /system/status separa a config da API da efetiva dos workers.
Rede sempre simulada (respx com rota pega-tudo); nenhum HTTP real.
"""

import itertools
from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from typing import Any

import httpx
import pytest
import respx
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import CampaignRecipient, Message, Suppression, Template, User
from app.models.enums import CampaignStatus, Provider, RecipientStatus, UserRole
from app.providers.d360 import D360Provider
from app.providers.permits import REAL_SEND_DISABLED_TITLE
from app.services.templates import sync_templates
from app.workers.run import Worker
from app.workers.sender import Sender
from app.workers.throughput import SharedRateLimiter
from tests.conftest import MakeUser, auth_headers
from tests.integration.test_worker import (
    NOW,
    Clock,
    CountingProvider,
    _phones,
    _Source,
    campaign_status,
    drain,
    make_campaign,
    recipients_by_phone,
)

D360_URL = "https://waba-v2.360dialog.io"
MM_URL = f"{D360_URL}/marketing_messages"
READY_AT = NOW - timedelta(minutes=1)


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
            "max_send_attempts": 5,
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


@pytest.fixture
def network() -> Iterator[respx.MockRouter]:
    """Toda requisição cai aqui; sem rota específica, a pega-tudo responde 500 e é contada."""
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        yield router


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as client:
        yield client


def d360(settings: Settings, *, enabled: bool) -> Settings:
    return settings.model_copy(
        update={
            "wa_provider": "d360",
            "wa_real_send_enabled": enabled,
            "d360_base_url": D360_URL,
            "d360_messages_path": "/messages",
            "d360_use_marketing_messages_api": True,
            "d360_mm_fallback_to_messages": True,
            "d360_mm_fallback_error_codes": [],
        }
    )


def accepted_responses() -> Any:
    counter = itertools.count(1)

    def respond(request: httpx.Request) -> httpx.Response:
        n = next(counter)
        return httpx.Response(
            200, json={"contacts": [{"wa_id": "x"}], "messages": [{"id": f"wamid.T11.{n}"}]}
        )

    return respond


async def count(session: AsyncSession, model: type[Any]) -> int:
    return int(await session.scalar(select(func.count()).select_from(model)) or 0)


async def assert_queue_intact(
    session: AsyncSession, campaign_id: int, expected: int, attempts: int = 0
) -> None:
    rows = list((await recipients_by_phone(session, campaign_id)).values())
    assert len(rows) == expected
    for row in rows:
        assert row.status is RecipientStatus.QUEUED
        assert row.attempts == attempts  # nenhuma tentativa gasta
        assert row.locked_at is None  # nenhum POST autorizado
        assert row.wamid is None and row.sent_at is None
    assert (await campaign_status(session, campaign_id)).status is CampaignStatus.RUNNING  # não pausa
    assert await count(session, Message) == 0
    assert await count(session, Suppression) == 0


# ---------------- worker com a trava fechada ----------------


async def test_locked_worker_claims_nothing_and_makes_no_http_call(
    network: respx.MockRouter,
    http: httpx.AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    anything = network.route().respond(500)
    campaign = await make_campaign(db_session, owner, oferta, _phones(3), provider=Provider.D360)
    locked = d360(settings, enabled=False)
    sender = Sender(sessionmaker, D360Provider(locked, http), locked, clock=Clock())
    claims: list[int] = []
    original_claim = sender.claim

    async def spy_claim() -> Any:
        claims.append(1)
        return await original_claim()

    monkeypatch.setattr(sender, "claim", spy_claim)

    for _ in range(5):  # vários ciclos do worker: nenhum gira a fila
        assert await sender.run_once() == 0

    assert claims == []
    assert anything.call_count == 0
    await assert_queue_intact(db_session, campaign.id, 3)
    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert {r.next_attempt_at for r in rows} == {READY_AT}
    assert {r.status for r in rows} - {RecipientStatus.QUEUED} == set()


async def test_lock_absent_from_settings_blocks_the_worker(
    network: respx.MockRouter,
    http: httpx.AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    test_settings: Settings,
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """test_settings vem do backend/.env, que não define a trava: o padrão já bloqueia."""
    assert test_settings.wa_real_send_enabled is False
    anything = network.route().respond(500)
    campaign = await make_campaign(db_session, owner, oferta, _phones(2), provider=Provider.D360)
    real = settings.model_copy(update={"wa_provider": "d360", "d360_base_url": D360_URL})

    assert await drain(Sender(sessionmaker, D360Provider(real, http), real, clock=Clock())) == 0

    assert anything.call_count == 0
    await assert_queue_intact(db_session, campaign.id, 2)


async def test_retry_row_keeps_attempts_and_last_error(
    network: respx.MockRouter,
    http: httpx.AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    anything = network.route().respond(500)
    campaign = await make_campaign(db_session, owner, oferta, _phones(1), provider=Provider.D360)
    await db_session.execute(
        update(CampaignRecipient)
        .where(CampaignRecipient.campaign_id == campaign.id)
        .values(
            status=RecipientStatus.QUEUED,
            attempts=2,
            last_error_code=130429,
            last_error_title="limite de taxa",
        )
    )
    await db_session.commit()
    locked = d360(settings, enabled=False)

    assert await drain(Sender(sessionmaker, D360Provider(locked, http), locked, clock=Clock())) == 0

    assert anything.call_count == 0
    (row,) = (await recipients_by_phone(db_session, campaign.id)).values()
    assert row.status is RecipientStatus.QUEUED
    assert (row.attempts, row.last_error_code, row.last_error_title) == (2, 130429, "limite de taxa")
    assert row.locked_at is None and row.wamid is None and row.next_attempt_at == READY_AT


class _ClosingLimiter(SharedRateLimiter):
    """Limitador real; fecha a trava no momento escolhido, simulando quem desliga durante a espera."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, at: str) -> None:
        super().__init__(sessionmaker)
        self._settings = settings
        self._at = at

    async def acquire(self, key: str, rate: float) -> bool:
        ok = await super().acquire(key, rate)
        if self._at == "campaign_slot":
            self._settings.wa_real_send_enabled = False
        return ok

    async def try_take(
        self, session: AsyncSession, key: str, interval: float, rate: float, *, lag_factor: float = 1.0
    ) -> Any:
        take = await super().try_take(session, key, interval, rate, lag_factor=lag_factor)
        if self._at == "number_slot":
            self._settings.wa_real_send_enabled = False
        return take


async def test_disabled_during_the_campaign_slot_wait_is_caught_by_the_gate(
    network: respx.MockRouter,
    http: httpx.AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    anything = network.route().respond(500)
    campaign = await make_campaign(db_session, owner, oferta, _phones(1), provider=Provider.D360)
    real = d360(settings, enabled=True)
    limiter = _ClosingLimiter(sessionmaker, real, at="campaign_slot")

    assert (
        await Sender(sessionmaker, D360Provider(real, http), real, clock=Clock(), limiter=limiter).run_once()
        == 1
    )

    assert anything.call_count == 0
    await assert_queue_intact(db_session, campaign.id, 1)
    (row,) = (await recipients_by_phone(db_session, campaign.id)).values()
    assert row.last_error_title is None  # devolvida pela porta: o provedor nem foi chamado


async def test_disabled_after_the_gate_is_caught_by_the_provider(
    network: respx.MockRouter,
    http: httpx.AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """A porta liberou (locked_at gravado, vaga do número tomada); a trava fecha antes do HTTP."""
    anything = network.route().respond(500)
    campaign = await make_campaign(db_session, owner, oferta, _phones(1), provider=Provider.D360)
    real = d360(settings, enabled=True)
    limiter = _ClosingLimiter(sessionmaker, real, at="number_slot")

    assert (
        await Sender(sessionmaker, D360Provider(real, http), real, clock=Clock(), limiter=limiter).run_once()
        == 1
    )

    assert anything.call_count == 0
    await assert_queue_intact(db_session, campaign.id, 1)  # nem 'unknown', nem 'failed', nem tentativa gasta
    (row,) = (await recipients_by_phone(db_session, campaign.id)).values()
    assert row.last_error_title == REAL_SEND_DISABLED_TITLE


async def test_disabled_mid_batch_requeues_what_did_not_leave(
    network: respx.MockRouter,
    http: httpx.AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    real = d360(settings, enabled=True)
    respond = accepted_responses()

    def accept_then_close(request: httpx.Request) -> httpx.Response:
        real.wa_real_send_enabled = False  # desligado logo depois do 1º POST do lote
        response: httpx.Response = respond(request)
        return response

    mm = network.post(MM_URL).mock(side_effect=accept_then_close)
    anything = network.route().respond(500)
    campaign = await make_campaign(db_session, owner, oferta, _phones(3), provider=Provider.D360)

    assert await drain(Sender(sessionmaker, D360Provider(real, http), real, clock=Clock())) == 1

    assert mm.call_count == 1 and anything.call_count == 0
    rows = sorted((await recipients_by_phone(db_session, campaign.id)).values(), key=lambda r: r.id)
    assert rows[0].status is RecipientStatus.SENT and rows[0].wamid
    for row in rows[1:]:
        assert row.status is RecipientStatus.QUEUED
        assert row.attempts == 0 and row.locked_at is None and row.wamid is None
    assert await count(db_session, Suppression) == 0


async def test_reopening_the_lock_sends_the_held_rows_once(
    network: respx.MockRouter,
    http: httpx.AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    mm = network.post(MM_URL).mock(side_effect=accepted_responses())
    campaign = await make_campaign(db_session, owner, oferta, _phones(2), provider=Provider.D360)
    real = d360(settings, enabled=False)
    sender = Sender(sessionmaker, D360Provider(real, http), real, clock=Clock())

    assert await drain(sender) == 0 and mm.call_count == 0
    real.wa_real_send_enabled = True  # equivale a reiniciar o worker com a trava ligada
    assert await drain(sender) == 2

    assert mm.call_count == 2
    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert {r.status for r in rows} == {RecipientStatus.SENT}
    assert {r.attempts for r in rows} == {1}  # a espera com a trava fechada não gastou tentativa


async def test_mock_worker_still_sends_with_the_lock_false(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    mock = settings.model_copy(update={"wa_real_send_enabled": False})
    campaign = await make_campaign(db_session, owner, oferta, _phones(2))
    provider = CountingProvider(mock)

    assert await drain(Sender(sessionmaker, provider, mock, clock=Clock())) == 2

    assert sum(provider.calls.values()) == 2
    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert {r.status for r in rows} == {RecipientStatus.SENT}


# ---------------- /system/status ----------------


async def _status(client: AsyncClient, user: User, settings: Settings) -> dict[str, Any]:
    response = await client.get("/system/status", headers=auth_headers(user, settings))
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()["real_send"]
    return body


async def test_status_shows_api_config_and_effective_worker_lock(
    network: respx.MockRouter,
    http: httpx.AsyncClient,
    client: AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    test_settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    operator = await make_user(UserRole.OPERATOR)
    await make_campaign(db_session, owner, oferta, _phones(2), provider=Provider.D360)
    locked = d360(settings, enabled=False)
    blocked_worker = Worker(sessionmaker, D360Provider(locked, http), locked)
    await blocked_worker.heartbeat()

    body = await _status(client, operator, test_settings)
    # A API do teste roda com o mock: a config dela não diz nada sobre o worker.
    assert body["api_config"] == {
        "provider": "mock",
        "real_provider": False,
        "enabled": False,
        "allowed": True,
    }
    assert body["workers"] == {"active": 1, "allowed": 0, "blocked": 1, "unknown": 0, "consistent": True}
    assert body["held_ready"] == 2
    assert "2 mensagem(ns) pronta(s)" in body["warning"]

    # Um segundo worker com a trava ligada: divergência sinalizada, nada fica "preso".
    opened = d360(settings, enabled=True)
    await Worker(sessionmaker, D360Provider(opened, http), opened).heartbeat()
    body = await _status(client, operator, test_settings)
    assert body["workers"]["allowed"] == 1 and body["workers"]["blocked"] == 1
    assert body["workers"]["consistent"] is False
    assert body["held_ready"] == 0
    assert "diferente" in body["warning"]
    assert network.calls.call_count == 0


async def test_status_mock_workers_have_no_warning(
    client: AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    test_settings: Settings,
    make_user: MakeUser,
) -> None:
    operator = await make_user(UserRole.OPERATOR)
    await Worker(sessionmaker, CountingProvider(settings), settings).heartbeat()
    body = await _status(client, operator, test_settings)
    assert body["workers"] == {"active": 1, "allowed": 1, "blocked": 0, "unknown": 0, "consistent": True}
    assert body["held_ready"] == 0 and body["warning"] is None
