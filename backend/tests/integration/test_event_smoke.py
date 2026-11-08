"""Smoke integrado do M2: receptor HTTP real → persistência → worker real → projeções.

Tudo isolado: banco temporário de testes (scripts/test_db), servidor uvicorn em 127.0.0.1 numa porta livre,
MockProvider emitindo webhooks no formato da Meta por HTTP de verdade, telefones sintéticos. Nenhuma API
real, nenhuma credencial real, nenhum processo existente envolvido.

Fase 1 (rollback operacional): EVENT_PROCESSOR_ENABLED=false. Envio e receptor funcionam; os envelopes se
acumulam como pendentes e nenhuma projeção do M2 acontece.
Fase 2: o processador é ligado e drena o acumulado: status, respostas, conversas e opt-out aplicados.
"""

import asyncio
import random
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker, get_session
from app.main import create_app
from app.models import (
    CampaignRecipient,
    Contact,
    Message,
    Suppression,
    Template,
    User,
    WaEvent,
    WebhookEvent,
    WebhookRawBody,
)
from app.models.enums import MessageDirection, RecipientStatus, UserRole, WaEventResult
from app.providers.mock import MockProvider
from app.services.templates import sync_templates
from app.workers.run import Worker
from app.workers.sender import Sender
from tests.conftest import MakeUser
from tests.integration.test_worker import NOW, Clock, _Source, make_campaign

SMOKE_TOKEN = "token-sintetico-do-smoke"
# Sintéticos, fora dos sufixos com falha forçada do mock (0000, 1111, 2222, 4444).
PHONES = [f"55219870001{i:02d}" for i in range(1, 11)]
EVENTS_PER_RECIPIENT = 4  # sent, delivered, read e uma resposta
TIMEOUT = 30.0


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
async def receiver(
    test_settings: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> AsyncIterator[tuple[Settings, str]]:
    """Receptor real (uvicorn) numa porta livre de 127.0.0.1; sessões por requisição no banco temporário."""
    app_settings = test_settings.model_copy(
        update={"wa_provider": "mock", "webhook_basic_pass": SecretStr(SMOKE_TOKEN)}
    )
    application: FastAPI = create_app(app_settings)

    async def _session() -> AsyncIterator[AsyncSession]:
        async with sessionmaker() as session:
            yield session

    application.dependency_overrides[get_session] = _session
    server = uvicorn.Server(
        uvicorn.Config(application, host="127.0.0.1", port=0, lifespan="off", log_level="warning")
    )
    task = asyncio.create_task(server.serve())
    await wait_for(lambda: _started(server), "servidor não subiu")
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield app_settings, f"http://127.0.0.1:{port}/webhooks/whatsapp"
    finally:
        server.should_exit = True
        await task


async def _started(server: uvicorn.Server) -> bool:
    return server.started


async def wait_for(condition: Callable[[], Awaitable[bool]], message: str) -> None:
    deadline = asyncio.get_running_loop().time() + TIMEOUT
    while not await condition():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(message)
        await asyncio.sleep(0.05)


async def count(sessionmaker: async_sessionmaker[AsyncSession], statement: Any) -> int:
    async with sessionmaker() as session:
        return int(await session.scalar(statement) or 0)


PENDING = (
    select(func.count())
    .select_from(WebhookEvent)
    .where(WebhookEvent.processed_at.is_(None), WebhookEvent.quarantined_at.is_(None))
)
TOTAL = select(func.count()).select_from(WebhookEvent)


def worker_settings(app_settings: Settings, target: str, *, enabled: bool) -> Settings:
    return app_settings.model_copy(
        update={
            "mock_emit_webhooks": True,
            "mock_webhook_target": target,
            "mock_webhook_delay_seconds": 0.01,
            "mock_delivery_rate": 1.0,
            "mock_read_rate": 1.0,
            "mock_reply_rate": 1.0,
            "mock_fail_131049_rate": 0.0,
            "mock_fail_131026_rate": 0.0,
            "send_rate_per_second": 10_000.0,
            "messaging_limit_24h": 10_000,
            "marketing_frequency_cap_days": 0,
            "worker_poll_seconds": 0.05,
            "event_poll_seconds": 0.05,
            "event_processor_enabled": enabled,
        }
    )


async def run_worker_until(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    provider: MockProvider,
    condition: Callable[[], Awaitable[bool]],
    message: str,
) -> None:
    worker = Worker(sessionmaker, provider, settings)
    # Relógio fixo só no envio (quarta 15h em São Paulo): a janela de envio não depende da hora do teste.
    worker.sender = Sender(sessionmaker, provider, settings, stop=worker.stop, clock=Clock(NOW))
    task = asyncio.create_task(worker.run())
    try:
        await wait_for(condition, message)
    finally:
        worker.stop.set()
        await task


async def test_receiver_to_projections_with_processor_rollback_and_enable(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    receiver: tuple[Settings, str],
    owner: User,
    oferta: Template,
) -> None:
    app_settings, target = receiver
    campaign = await make_campaign(db_session, owner, oferta, PHONES)
    expected = len(PHONES) * EVENTS_PER_RECIPIENT

    async with httpx.AsyncClient(timeout=5) as client:
        # Fase 1: processador desligado (rollback operacional do M2).
        disabled = worker_settings(app_settings, target, enabled=False)
        provider = MockProvider(disabled, client, rng=random.Random(20261105))

        async def all_received() -> bool:
            await provider.drain()
            return await count(sessionmaker, TOTAL) >= expected

        await run_worker_until(sessionmaker, disabled, provider, all_received, "webhooks não chegaram")
        await provider.drain()

    assert await count(sessionmaker, TOTAL) == expected
    assert await count(sessionmaker, PENDING) == expected  # tudo gravado, nada processado
    assert await count(sessionmaker, select(func.count()).select_from(WebhookRawBody)) == expected
    assert await count(sessionmaker, select(func.count()).select_from(WaEvent)) == 0
    async with sessionmaker() as session:
        statuses = (
            await session.scalars(
                select(CampaignRecipient.status).where(CampaignRecipient.campaign_id == campaign.id)
            )
        ).all()
        assert set(statuses) == {RecipientStatus.SENT}  # só o que o envio grava; nenhuma projeção
        assert (await session.scalars(select(Suppression))).all() == []

    # Fase 2: processador ligado drena o acumulado. Sem provider novo: nenhum envio a mais acontece.
    enabled = worker_settings(app_settings, target, enabled=True)
    idle = MockProvider(enabled, None, rng=random.Random(1))

    async def drained() -> bool:
        return await count(sessionmaker, PENDING) == 0

    await run_worker_until(sessionmaker, enabled, idle, drained, "processador não drenou a fila")

    async with sessionmaker() as session:
        recipients = (
            await session.scalars(
                select(CampaignRecipient).where(CampaignRecipient.campaign_id == campaign.id)
            )
        ).all()
        assert {row.status for row in recipients} == {RecipientStatus.READ}
        assert all(row.wamid for row in recipients)
        quarantined = await session.scalar(
            select(func.count()).select_from(WebhookEvent).where(WebhookEvent.quarantined_at.is_not(None))
        )
        assert quarantined == 0
        results = (await session.scalars(select(WaEvent.result))).all()
        assert len(results) == expected
        assert WaEventResult.UNMATCHED not in results and WaEventResult.INVALID not in results
        inbound = (
            await session.scalars(select(Message).where(Message.direction == MessageDirection.IN))
        ).all()
        assert len(inbound) == len(PHONES)
        assert all(message.wa_event_id is not None for message in inbound)
        # Opt-out por palavra ("SAIR") vira supressão global do contato que escreveu.
        suppressed = set((await session.scalars(select(Suppression.phone_e164))).all())
        sair = {message.contact_id for message in inbound if (message.body or "").strip().upper() == "SAIR"}
        assert sair, "a semente precisa sortear ao menos um SAIR"
        sair_phones = set(
            (await session.scalars(select(Contact.phone_e164).where(Contact.id.in_(sair)))).all()
        )
        assert sair_phones <= suppressed
    assert len(idle.sent_payloads) == 0
