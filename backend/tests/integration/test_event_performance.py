"""Desempenho com dados sintéticos: latência do receptor sob concorrência e vazão do processador.

Os limites são folgados (máquina de desenvolvimento); os números medidos são impressos para o relatório.
"""

import asyncio
import json
import statistics
import time
from collections.abc import AsyncIterator
from datetime import timedelta

from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker, get_session
from app.main import create_app
from app.models import CampaignRecipient, Template, User, WaEvent, WebhookEvent
from app.models.enums import RecipientStatus
from tests.integration.test_event_processor import (  # noqa: F401  # fixtures
    NOW,
    oferta,
    owner,
    processor,
    run_all,
    sent_campaign,
    sessionmaker,
    settings,
    status_env,
    store,
)

TOKEN = "token-do-mock-de-desempenho"


async def test_receiver_latency_under_concurrency(
    db_session: AsyncSession,  # limpa as tabelas ao final
    settings: Settings,  # noqa: F811
    engine: AsyncEngine,
) -> None:
    application = create_app(settings.model_copy(update={"webhook_basic_pass": SecretStr(TOKEN)}))
    sessions = create_sessionmaker(engine)

    async def independent() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            yield session

    application.dependency_overrides[get_session] = independent
    durations: list[float] = []

    async def one(http: AsyncClient, seq: int) -> int:
        body = json.dumps(status_env(f"wamid.PERF.{seq}", "delivered", NOW)).encode()
        started = time.perf_counter()
        response = await http.post("/webhooks/whatsapp", content=body, headers={"X-Mock-Token": TOKEN})
        durations.append((time.perf_counter() - started) * 1000)
        return response.status_code

    async with AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as http:
        for wave in range(4):  # 4 ondas de 25 requisições simultâneas
            codes = await asyncio.gather(*(one(http, wave * 25 + i) for i in range(25)))
            assert set(codes) == {200}
    p50 = statistics.median(durations)
    p95 = statistics.quantiles(durations, n=20)[18]
    print(f"\nreceptor, 100 requisições (25 simultâneas): p50 {p50:.1f} ms, p95 {p95:.1f} ms")
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(WebhookEvent)) == 100
    assert p50 < 250  # cada requisição espera as outras 24 da onda; sozinha fica < 100 ms (receiver tests)


async def test_processor_throughput_with_four_workers(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],  # noqa: F811
    settings: Settings,  # noqa: F811
    owner: User,  # noqa: F811
    oferta: Template,  # noqa: F811
    engine: AsyncEngine,
) -> None:
    phones = [f"5521986{i:06d}" for i in range(1, 101)]
    campaign, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta, phones)
    for phone, recipient in recipients.items():
        for minutes, status in ((1, "sent"), (2, "delivered"), (3, "read")):
            await store(
                sessionmaker,
                status_env(recipient.wamid, status, NOW + timedelta(minutes=minutes), wa_id=phone),
            )

    makers = [create_sessionmaker(engine) for _ in range(4)]
    started = time.perf_counter()
    done = await asyncio.gather(*(run_all(processor(maker, settings)) for maker in makers))
    elapsed = time.perf_counter() - started
    print(
        f"\nprocessador, 300 envelopes com 4 workers: {elapsed:.2f} s ({300 / elapsed:.0f} envelopes/s), "
        f"divisão {sorted(done)}"
    )
    assert sum(done) == 300
    async with sessionmaker() as session:
        statuses = (
            await session.scalars(
                select(CampaignRecipient.status).where(CampaignRecipient.campaign_id == campaign.id)
            )
        ).all()
        assert set(statuses) == {RecipientStatus.READ}
        assert await session.scalar(select(func.count()).select_from(WaEvent)) == 300
    assert elapsed < 60
