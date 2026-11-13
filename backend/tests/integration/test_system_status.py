"""M3: /system/status, alertas e contadores GLOBAIS com vários workers; fallback da 360dialog sem vaga.

- Heartbeat por worker (relógio do banco): ativos, sem sinal e parados; configuração de ritmo divergente.
- Erros de template seguidos contam no sistema inteiro (antes: por processo) e um envio aceito em QUALQUER
  worker zera a sequência.
- 130429 repetido por número gera UM alerta, mesmo vindo de workers diferentes.
- Primeiro alerta concorrente não se perde.
- Fallback /marketing_messages → /messages sem vaga do número (limitador indisponível ou worker parando): a
  linha volta à fila sem gastar tentativa, sem supressão e sem falha definitiva.
- Falha no contador de monitoramento nunca muda o resultado gravado do envio.
Banco temporário, mock ou respx; nenhum HTTP real.
"""

import asyncio
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import httpx
import pytest
import respx
from httpx import AsyncClient
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import Campaign, CampaignRecipient, Contact, Suppression, SystemStatus, Template, User
from app.models.enums import CampaignStatus, OptInStatus, Provider, RecipientStatus, UserRole
from app.providers.d360 import D360Provider
from app.providers.types import SendResult, SendTemplateRequest
from app.services.templates import sync_templates
from app.workers import sender as sender_module
from app.workers.run import Worker
from app.workers.sender import RATE_LIMIT_ALERT_HITS, TEMPLATE_FATAL_PAUSE_AFTER, Sender
from app.workers.status import ALERTS, add_alert, template_fatal_key, write_heartbeat
from app.workers.throughput import SharedRateLimiter
from tests.conftest import MakeUser, auth_headers
from tests.helpers import D360_PROD, build_settings
from tests.integration.test_worker import (
    NOW,
    Clock,
    CountingProvider,
    _Source,
    drain,
    make_campaign,
    recipients_by_phone,
    rejected,
)
from tests.unit.providers.test_d360 import MESSAGES_URL, MM_URL, NOT_ONBOARDED


@pytest.fixture
def settings(test_settings: Settings) -> Settings:
    return test_settings.model_copy(
        update={
            "wa_provider": "mock",
            "mock_emit_webhooks": False,
            "send_rate_per_second": 10_000.0,
            "worker_batch_size": 1,
            "messaging_limit_24h": 10_000,
            "marketing_frequency_cap_days": 0,
            "send_window_days": ["mon", "tue", "wed", "thu", "fri", "sat"],
            "retry_base_seconds": 30,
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


@pytest.fixture(autouse=True)
def no_real_http() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        yield router


def phones(prefix: int, count: int) -> list[str]:
    return [f"55219{prefix:02d}{i:06d}" for i in range(1, count + 1)]


async def status_of(client: AsyncClient, user: User, settings: Settings) -> dict[str, Any]:
    response = await client.get("/system/status", headers=auth_headers(user, settings))
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def campaign_state(session: AsyncSession, campaign_id: int) -> Campaign:
    campaign = await session.get(Campaign, campaign_id, populate_existing=True)
    assert campaign is not None
    return campaign


# ---------------- /system/status e heartbeats ----------------


async def test_status_route_shows_every_worker_and_global_state(
    client: AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    test_settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    fast, slow = settings, settings.model_copy(update={"wa_number_rate_limit": 10.0})
    workers = [Worker(sessionmaker, CountingProvider(s), s) for s in (fast, fast, slow)]
    for worker in workers:
        await worker.heartbeat()
    # Um worker que parou limpo e outro que sumiu (heartbeat antigo, sem stopped_at).
    async with sessionmaker() as session, session.begin():
        await session.execute(
            text(
                "UPDATE system_status SET value = value || jsonb_build_object('stopped_at', now())"
                " WHERE key = :k"
            ),
            {"k": f"worker:{workers[1].worker_id}"},
        )
        await write_heartbeat(session, "host-antigo:1:dead", {"pid": 1, "version": "0.0.9"})
        await session.execute(
            text(
                "UPDATE system_status"
                " SET value = jsonb_set(value, '{at}', to_jsonb(now() - interval '5 minutes'))"
                " WHERE key = 'worker:host-antigo:1:dead'"
            )
        )
    await make_campaign(db_session, owner, oferta, phones(30, 2))

    operator = await make_user(UserRole.OPERATOR)
    body = await status_of(client, operator, test_settings)
    assert body["scope"] == "global"
    states = {item["worker_id"]: item["state"] for item in body["workers"]["items"]}
    assert states == {
        workers[0].worker_id: "active",
        workers[1].worker_id: "stopped",
        workers[2].worker_id: "active",
        "host-antigo:1:dead": "silent",
    }
    assert body["workers"]["active"] == 2
    assert body["workers"]["rate_config_consistent"] is False  # um ativo a 19/s e outro a 10/s
    rates = {item["worker_id"]: item["rate"]["per_second"] for item in body["workers"]["items"]}
    assert rates[workers[2].worker_id] == 10.0
    assert body["queue"]["ready"] + body["queue"]["scheduled"] == 2
    assert body["rate"]["api_config"]["coexistence_max_per_second"] == 20
    assert body["rate"]["api_config"]["per_second"] == test_settings.number_rate_per_second
    assert body["events"]["pending"] == 0 and body["messaging_limit"]["used_last_24h"] == 0
    assert (await client.get("/system/status")).status_code == 401


async def test_old_workers_are_pruned_and_heartbeat_uses_the_database_clock(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session, session.begin():
        await write_heartbeat(session, "velho:1:aaaa", {"pid": 1})
        await session.execute(
            text(
                "UPDATE system_status"
                " SET value = jsonb_set(value, '{at}', to_jsonb(now() - interval '2 days'))"
                " WHERE key = 'worker:velho:1:aaaa'"
            )
        )
    async with sessionmaker() as session, session.begin():
        value = await write_heartbeat(session, "novo:2:bbbb", {"pid": 2})
    db_now = await db_session.scalar(text("SELECT now()"))
    keys = set((await db_session.scalars(select(SystemStatus.key))).all())
    assert "worker:velho:1:aaaa" not in keys and "worker:novo:2:bbbb" in keys
    assert value["worker_id"] == "novo:2:bbbb" and value["at"][:10] == db_now.isoformat()[:10]


# ---------------- TEMPLATE_FATAL global ----------------


def template_error(_req: SendTemplateRequest) -> SendResult:
    return rejected(132001)


async def test_template_errors_are_counted_across_workers(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Três workers, um erro cada: a campanha pausa no 3º erro do SISTEMA (com contador por processo, cada
    worker teria 1 e nada pausaria)."""
    campaign = await make_campaign(db_session, owner, oferta, phones(31, 5))
    workers = [
        Sender(sessionmaker, CountingProvider(settings, respond=template_error), settings, clock=Clock())
        for _ in range(TEMPLATE_FATAL_PAUSE_AFTER)
    ]
    for worker in workers:
        assert await worker.run_once() == 1  # lote de 1: cada worker leva um erro
    paused = await campaign_state(db_session, campaign.id)
    assert paused.status is CampaignStatus.PAUSED and "3 erros de template seguidos" in (
        paused.pause_reason or ""
    )
    assert await db_session.get(SystemStatus, template_fatal_key(campaign.id)) is None  # pausa zera
    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert sorted(r.status for r in rows).count(RecipientStatus.FAILED) == 3


async def test_a_success_in_another_worker_resets_the_sequence(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, phones(32, 6))
    failing = Sender(
        sessionmaker, CountingProvider(settings, respond=template_error), settings, clock=Clock()
    )
    healthy = Sender(sessionmaker, CountingProvider(settings), settings, clock=Clock())
    for worker in (failing, failing, healthy, failing, failing):
        assert await worker.run_once() == 1
    row = await db_session.get(SystemStatus, template_fatal_key(campaign.id), populate_existing=True)
    assert row is not None and row.value["count"] == 2  # o aceito no worker saudável zerou a sequência
    assert (await campaign_state(db_session, campaign.id)).status is CampaignStatus.RUNNING


# ---------------- 130429 repetido ----------------


async def test_repeated_130429_alerts_once_across_workers(
    client: AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    test_settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    await make_campaign(db_session, owner, oferta, phones(33, RATE_LIMIT_ALERT_HITS + 2))

    def throttled(_req: SendTemplateRequest) -> SendResult:
        return rejected(130429, 429)

    workers = [
        Sender(sessionmaker, CountingProvider(settings, respond=throttled), settings, clock=Clock())
        for _ in range(RATE_LIMIT_ALERT_HITS + 2)
    ]
    await asyncio.gather(*(worker.run_once() for worker in workers))

    alerts = await db_session.get(SystemStatus, ALERTS, populate_existing=True)
    assert alerts is not None
    rate_alerts = [item for item in alerts.value["items"] if item["code"] == 130429]
    assert len(rate_alerts) == 1 and "130429" in rate_alerts[0]["message"]
    body = await status_of(client, owner, test_settings)
    (hits,) = body["rate"]["rate_limit_hits"]
    assert hits["count"] == RATE_LIMIT_ALERT_HITS + 2 and hits["alerted"] is True
    assert body["alerts"][0]["code"] == 130429  # mais recente primeiro
    # 130429 continua sendo retentativa com backoff: nada vira falha definitiva por causa do alerta.
    statuses = {r.status for r in (await db_session.scalars(select(CampaignRecipient))).all()}
    assert statuses == {RecipientStatus.QUEUED}


async def test_a_new_window_can_alert_again(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    await make_campaign(db_session, owner, oferta, phones(34, 2 * RATE_LIMIT_ALERT_HITS))

    def throttled(_req: SendTemplateRequest) -> SendResult:
        return rejected(130429, 429)

    for start in (NOW, NOW + timedelta(minutes=10)):
        # A repetição pausa a campanha (pausa controlada): o operador retoma antes da janela seguinte.
        await db_session.execute(update(Campaign).values(status=CampaignStatus.RUNNING))
        for _ in range(RATE_LIMIT_ALERT_HITS):
            clock = Clock(start)
            worker = Sender(
                sessionmaker, CountingProvider(settings, respond=throttled), settings, clock=clock
            )
            await db_session.execute(
                update(CampaignRecipient)
                .where(CampaignRecipient.status == RecipientStatus.QUEUED)
                .values(next_attempt_at=start - timedelta(seconds=1))
            )
            await db_session.commit()
            assert await worker.run_once() == 1
    alerts = await db_session.get(SystemStatus, ALERTS, populate_existing=True)
    assert alerts is not None
    assert sum(1 for item in alerts.value["items"] if item["code"] == 130429) == 2


async def test_monitoring_failure_never_changes_the_recorded_result(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, phones(35, 2))

    async def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("contador indisponível")

    monkeypatch.setattr(sender_module, "record_rate_limit_hit", broken)
    monkeypatch.setattr(sender_module, "bump_template_fatal", broken)
    answers = iter([rejected(130429, 429), rejected(132001)])
    worker = Sender(
        sessionmaker, CountingProvider(settings, respond=lambda _r: next(answers)), settings, clock=Clock()
    )
    assert await drain(worker) == 2
    rows = sorted((await recipients_by_phone(db_session, campaign.id)).values(), key=lambda r: r.id)
    assert [(r.status, r.last_error_code, r.locked_at) for r in rows] == [
        (RecipientStatus.QUEUED, 130429, None),
        (RecipientStatus.FAILED, 132001, None),
    ]


# ---------------- alertas concorrentes ----------------


async def test_concurrent_first_alerts_are_all_kept(sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    async def alert(n: int) -> None:
        async with sessionmaker() as session, session.begin():
            await add_alert(session, at=NOW, message=f"alerta {n}")

    await asyncio.gather(*(alert(n) for n in range(8)))
    async with sessionmaker() as session:
        row = await session.get(SystemStatus, ALERTS)
    assert row is not None and sorted(item["message"] for item in row.value["items"]) == [
        f"alerta {n}" for n in range(8)
    ]


# ---------------- fallback da 360dialog sem vaga ----------------


class LimiterDownForFallback(SharedRateLimiter):
    """A vaga da porta sai normal; a do 2º POST (fallback) falha como se o banco do limitador caísse."""

    async def authorize(self, key: str, interval: float, rate: float, max_lag: float) -> bool:
        raise ConnectionError("limitador indisponível")


class StoppingForFallback(SharedRateLimiter):
    async def authorize(self, key: str, interval: float, rate: float, max_lag: float) -> bool:
        return False  # worker parando durante a espera da 2ª vaga


@pytest.mark.parametrize("limiter_cls", [LimiterDownForFallback, StoppingForFallback])
async def test_fallback_without_capacity_requeues_without_failure_or_suppression(
    limiter_cls: type[SharedRateLimiter],
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    owner: User,
    oferta: Template,
    no_real_http: respx.MockRouter,
) -> None:
    d360 = build_settings(
        **D360_PROD,
        d360_mm_fallback_error_codes=[NOT_ONBOARDED],
        send_rate_per_second=20,
        marketing_frequency_cap_days=0,
        send_window_days=["mon", "tue", "wed", "thu", "fri", "sat"],
    )
    mm = no_real_http.post(MM_URL).respond(400, json={"error": {"code": NOT_ONBOARDED, "message": "x"}})
    messages = no_real_http.post(MESSAGES_URL).respond(500)
    campaign = await make_campaign(db_session, owner, oferta, phones(36, 1), provider=Provider.D360)
    async with httpx.AsyncClient() as http:
        worker = Sender(
            sessionmaker,
            D360Provider(d360, http),
            d360,
            clock=Clock(),
            limiter=limiter_cls(sessionmaker),
        )
        assert await worker.run_once() == 1

    (row,) = (await recipients_by_phone(db_session, campaign.id)).values()
    assert mm.call_count == 1 and messages.call_count == 0  # o 2º POST nunca começou
    assert row.status is RecipientStatus.QUEUED and row.attempts == 0 and row.locked_at is None
    assert row.wamid is None and row.failed_at is None
    contact = await db_session.get(Contact, row.contact_id, populate_existing=True)
    assert contact is not None and contact.opt_in_status is OptInStatus.OPTED_IN
    assert await db_session.scalar(select(func.count()).select_from(Suppression)) == 0
    assert (await campaign_state(db_session, campaign.id)).status is CampaignStatus.RUNNING
