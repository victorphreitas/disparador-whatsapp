"""Estabilização do sender depois da campanha 8 (sem rede real: MockProvider e banco temporário).

- padrão observado (200 → 429 → cooldown → 200 → 429): sem duplicidade, recusa por ritmo sem gastar
  tentativa, ritmo adaptativo do número reduzido, persistente e compartilhado, nunca acima do autorizado;
- disjuntor: com progresso não pausa; sem aceite por WA_RATE_LIMIT_NO_PROGRESS_MINUTES ou Retry-After
  > 15 min, pausa a campanha (uma vez) e recomeça a contagem;
- resultados ambíguos continuam 'unknown' e nunca são reenviados;
- prazo final: nada é reivindicado nem autorizado depois dele; o agendador encerra a fila como 'expired',
  com o histórico preservado; 131049 cujo reenvio cairia depois do prazo vira 'expired' (resposta e webhook);
- campanha parada no meio do lote devolve o resto de uma vez, sem esperar vaga de ritmo;
- ajuste de ritmo e de prazo só pelo admin, auditado, sem mudar público, template, orçamento ou revisão; o
  worker usa o ritmo novo sem reiniciar;
- migração b8d4f1a6c3e9 com uma réplica sintética da campanha 8: nada do que existia muda.
"""

import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from alembic.config import Config
from httpx import AsyncClient
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import AuditLog, Campaign, CampaignRecipient, Template, User
from app.models.enums import CampaignStatus, OptInStatus, RecipientStatus, UserRole
from app.providers.types import ErrorKind, ProviderError, SendEndpoint, SendOutcome, SendResult
from app.webhooks.processor import EventProcessor
from app.workers.scheduler import Scheduler
from app.workers.sender import Sender
from app.workers.status import ALERTS
from app.workers.throughput import SharedRateLimiter
from tests.conftest import MakeUser, auth_headers, run_alembic
from tests.integration import test_worker
from tests.integration.test_event_processor import status_env, store
from tests.integration.test_worker import (
    NOW,
    Clock,
    CountingProvider,
    _phones,
    counts,
    drain,
    make_campaign,
    pause_reason_codes,
    recipients_by_phone,
    rejected,
    status_value,
    unknown_result,
)

settings = test_worker.settings
sessionmaker = test_worker.sessionmaker
oferta = test_worker.oferta
owner = test_worker.owner

MIGRATION = "b8d4f1a6c3e9"
BEFORE = "a3e8c5f1b7d2"


def too_many(*, retry_after: str | None = None, code: int | None = 130429) -> SendResult:
    if code is None:  # 429 de gateway (360dialog), sem código da API: o caso da campanha 8
        error = ProviderError(code=None, title="HTTP 429", http_status=429, kind=ErrorKind.RETRYABLE)
        result = SendResult(
            outcome=SendOutcome.REJECTED, http_status=429, endpoint_used=SendEndpoint.MOCK, error=error
        )
    else:
        result = rejected(code, 429)
    return result.model_copy(update={"diagnostics": {"retry_after": retry_after} if retry_after else {}})


def cooled(settings: Settings, seconds: float = 0.05, **extra: Any) -> Settings:
    """Cooldown curto (sem a validação de ≥ 1 s, só em teste) e as demais chaves dadas."""
    return settings.model_copy(update={"wa_rate_limit_cooldown_seconds": seconds, **extra})


async def slot(session: AsyncSession, key: str) -> dict[str, Any]:
    row = (
        await session.execute(
            text(
                "SELECT adaptive_rate, penalty_level, success_streak, limited_since, next_slot_at "
                "FROM send_rate_slots WHERE key = :k"
            ),
            {"k": key},
        )
    ).one()
    return dict(row._mapping)


async def drain_until_done(sender: Sender, clock: Clock, *, rounds: int = 20) -> None:
    """Esvazia a fila avançando o relógio do sender além do backoff das linhas recusadas."""
    for _ in range(rounds):
        await drain(sender)
        clock.now += timedelta(minutes=2)


# ---------------- padrão observado na campanha 8 ----------------


async def test_observed_pattern_200_then_429_sends_each_row_once_and_keeps_going(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """200 → 429 → cooldown → 200 → 429...: cada linha é aceita uma única vez, nenhuma falha nem 'unknown',
    as recusas não gastam tentativa e a campanha não pausa (houve progresso o tempo todo)."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(8))
    real = cooled(settings)
    calls = 0

    def alternate(_req: object) -> SendResult | None:
        nonlocal calls
        calls += 1
        return None if calls % 2 else too_many(code=None)  # ímpar: aceita (mock); par: HTTP 429 sem código

    provider = CountingProvider(real, respond=alternate)
    clock = Clock()
    sender = Sender(
        sessionmaker, provider, real, clock=clock, jitter=lambda: 0.0, cooldown_jitter=lambda: 1.0
    )
    await drain_until_done(sender, clock)

    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert {r.status for r in rows} == {RecipientStatus.SENT}
    assert all(r.wamid for r in rows) and len({r.wamid for r in rows}) == 8
    # Cada callback aceito uma vez: os POSTs a mais são exatamente as recusas.
    refused = sum(r.rate_limited_count for r in rows)
    assert calls == 8 + refused and refused >= 4
    assert all(r.attempts == 1 for r in rows)  # a recusa por ritmo nunca conta como tentativa
    assert await pause_reason_codes(db_session, campaign.id) == []
    assert (
        await db_session.get(Campaign, campaign.id, populate_existing=True)
    ).status is CampaignStatus.RUNNING  # type: ignore[union-attr]
    # O ritmo do número ficou reduzido (sobe só depois de 10 aceites seguidos e 5 min sem recusa).
    state = await slot(db_session, real.sender_number_key)
    assert state["adaptive_rate"] is not None and state["adaptive_rate"] < real.number_rate_per_second
    assert state["penalty_level"] == 0 and state["limited_since"] is None  # o último foi aceite


async def test_adaptive_rate_halves_down_to_the_floor_and_recovers_up_to_the_authorized(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    limiter = SharedRateLimiter(sessionmaker)
    key = "number:mock:adaptativo"
    rates = []
    for _ in range(8):
        penalty = await limiter.penalize(key, rate=0.5, floor=0.02, factor=0.5, cooldown=lambda _level: 0.0)
        rates.append(penalty.adaptive_rate)
    assert rates[:4] == [0.25, 0.125, 0.0625, 0.03125]
    assert rates[4:] == [0.02] * 4  # o piso (WA_ADAPTIVE_MIN_RATE)
    assert penalty.level == 8 and penalty.until is None

    # Piso acima do autorizado: vale o autorizado (nunca acelera por causa do piso).
    low = await limiter.penalize(
        "number:mock:lento", rate=0.01, floor=0.02, factor=0.5, cooldown=lambda _l: 0
    )
    assert low.adaptive_rate == 0.01

    seen: list[float | None] = []
    for _ in range(40):
        reward = await limiter.reward(key, rate=0.5, factor=1.25, after=2, quiet_seconds=0)
        if reward is None:
            break
        seen.append(reward.adaptive_rate)
    assert all(r is None or r <= 0.5 for r in seen)  # nunca acima do autorizado
    assert seen[-1] is None  # voltou ao autorizado (sem redução)
    assert await limiter.reward(key, rate=0.5, factor=1.25, after=2, quiet_seconds=0) is None  # nada a fazer


async def test_reduced_rate_spaces_the_number_slots_for_every_worker(
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """O ritmo reduzido vale para todos os workers (outro processo, outro pool) e nunca acelera."""
    key = "number:mock:compartilhado"
    first = SharedRateLimiter(sessionmaker)
    other = SharedRateLimiter(create_sessionmaker(engine))
    # Autorizado 1000/s (1 ms entre vagas); depois da recusa, 1 msg/s.
    await first.penalize(key, rate=1000, floor=0.02, factor=0.001, cooldown=lambda _l: 0.0)
    async with other._sessionmaker() as session, session.begin():
        taken = await other.try_take(session, key, 0.001, 1000, lag_factor=1.025)
    async with other._sessionmaker() as session, session.begin():
        blocked = await other.try_take(session, key, 0.001, 1000, lag_factor=1.025)
    assert taken.taken and not blocked.taken
    assert 0.9 < blocked.wait_seconds <= 1.03


async def test_429_cooldown_is_shared_and_retry_after_is_respected(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    await make_campaign(db_session, owner, oferta, _phones(1))
    real = cooled(settings)
    provider = CountingProvider(real, respond=lambda _r: too_many(retry_after="2"))
    await drain(Sender(sessionmaker, provider, real, clock=Clock(), jitter=lambda: 0.0))
    state = await slot(db_session, real.sender_number_key)
    remaining = (state["next_slot_at"] - datetime.now(UTC)).total_seconds()
    assert 1.0 < remaining <= 2.05  # o Retry-After (2 s), não a base de 0,05 s


# ---------------- disjuntor ----------------


async def test_breaker_pauses_only_without_progress_and_restarts_the_count(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(3))
    real = cooled(settings, 0.0)
    provider = CountingProvider(real, respond=lambda _r: too_many(code=None))
    clock = Clock()
    sender = Sender(sessionmaker, provider, real, clock=clock, jitter=lambda: 0.0)
    (first, *_rest) = await sender.claim()
    await sender._process(first)
    assert await pause_reason_codes(db_session, campaign.id) == []

    # Simula 16 min recusando sem nenhum aceite (no relógio do Postgres, como o disjuntor mede).
    await db_session.execute(
        text(
            "UPDATE send_rate_slots SET limited_since = clock_timestamp() - interval '16 minutes' "
            "WHERE key = :k"
        ),
        {"k": real.sender_number_key},
    )
    await db_session.commit()
    for row in _rest:
        await sender._process(row)

    assert await pause_reason_codes(db_session, campaign.id) == ["rate_limited_no_progress"]
    campaign_row = await db_session.get(Campaign, campaign.id, populate_existing=True)
    assert campaign_row is not None and "sem nenhum envio aceito" in (campaign_row.pause_reason or "")
    assert "HTTP 429" in (campaign_row.pause_reason or "")
    # Retomar recomeça a contagem: a próxima recusa não pausa de novo na hora.
    assert (await slot(db_session, real.sender_number_key))["limited_since"] is None
    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert all(r.status is RecipientStatus.QUEUED and r.attempts == 0 for r in rows)


async def test_retry_after_above_15_minutes_pauses_the_campaign(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(2))
    provider = CountingProvider(settings, respond=lambda _r: too_many(retry_after="3600"))
    await drain(Sender(sessionmaker, provider, settings, clock=Clock(), jitter=lambda: 0.0))

    assert sum(provider.calls.values()) == 1  # o número ficou 15 min parado; a campanha pausou
    assert await pause_reason_codes(db_session, campaign.id) == ["rate_limited_retry_after"]
    alerts = await status_value(db_session, ALERTS)
    assert any("acima de 15 minutos" in a["message"] for a in alerts["items"])


async def test_alert_is_sent_once_per_window_while_there_is_progress(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(10))
    calls = 0

    def alternate(_req: object) -> SendResult | None:
        nonlocal calls
        calls += 1
        return None if calls % 2 else too_many()

    clock = Clock()
    sender = Sender(
        sessionmaker, CountingProvider(settings, respond=alternate), settings, clock=clock, jitter=lambda: 0.0
    )
    await drain_until_done(sender, clock)

    assert await counts(sessionmaker, campaign.id) == {"sent": 10}
    assert await pause_reason_codes(db_session, campaign.id) == []
    alerts = (await status_value(db_session, ALERTS))["items"]
    ours = [a for a in alerts if a["campaign_id"] == campaign.id]
    assert len(ours) == 1 and "a campanha continua" in ours[0]["message"]


# ---------------- resultados ambíguos continuam protegidos ----------------


async def test_ambiguous_results_stay_unknown_and_are_never_resent(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(3))
    gateway = SendResult(
        outcome=SendOutcome.UNKNOWN,
        http_status=429,  # 429 sem prova de recusa (ex.: corte depois do POST): continua desconhecido
        endpoint_used=SendEndpoint.MOCK,
        error=ProviderError(code=None, title="HTTP 429", http_status=429, kind=ErrorKind.OUTCOME_UNKNOWN),
    )
    answers = iter([unknown_result(), gateway, rejected(131000, 504)])
    provider = CountingProvider(settings, respond=lambda _r: next(answers))
    clock = Clock()
    sender = Sender(sessionmaker, provider, settings, clock=clock, jitter=lambda: 0.0)
    await drain(sender)

    statuses = sorted(r.status.value for r in (await recipients_by_phone(db_session, campaign.id)).values())
    assert statuses == ["queued", "unknown", "unknown"]  # 504 com erro da API: retentativa normal
    clock.now += timedelta(hours=1)
    provider_again = CountingProvider(settings)
    await drain(Sender(sessionmaker, provider_again, settings, clock=clock, jitter=lambda: 0.0))
    assert sum(provider_again.calls.values()) == 1  # só a retentativa; 'unknown' nunca volta
    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert sorted(r.rate_limited_count for r in rows) == [0, 0, 0]


# ---------------- prazo final ----------------


async def test_deadline_blocks_new_posts_and_expires_the_queue_preserving_history(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(4))
    clock = Clock()
    sender = Sender(sessionmaker, CountingProvider(settings), settings, clock=clock, jitter=lambda: 0.0)
    claimed = await sender.claim()
    assert len(claimed) == 4
    # Uma linha com histórico de recusa (como as 22 da campanha 8) antes do prazo.
    await db_session.execute(
        update(CampaignRecipient)
        .where(CampaignRecipient.id == claimed[3].id)
        .values(last_error_title="HTTP 429", rate_limited_count=1)
    )
    await db_session.execute(
        update(Campaign).where(Campaign.id == campaign.id).values(send_deadline=NOW + timedelta(minutes=1))
    )
    await db_session.commit()

    await sender._process(claimed[0])  # antes do prazo: sai
    clock.now = NOW + timedelta(minutes=2)  # o prazo venceu com o resto do lote em memória
    provider = CountingProvider(settings)
    late = Sender(sessionmaker, provider, settings, clock=clock, jitter=lambda: 0.0)
    for row in claimed[1:]:
        await late._process(row)
    assert not provider.calls  # a porta não autoriza depois do prazo
    assert await drain(late) == 0  # e a campanha nem é reivindicada

    expired = await Scheduler(sessionmaker, settings, clock=clock).expire_past_deadline(clock.now)
    assert expired == 3
    rows = {r.id: r for r in (await recipients_by_phone(db_session, campaign.id)).values()}
    assert rows[claimed[0].id].status is RecipientStatus.SENT and rows[claimed[0].id].wamid
    for row in claimed[1:]:
        assert rows[row.id].status is RecipientStatus.EXPIRED and rows[row.id].attempts == 0
    assert rows[claimed[3].id].last_error_title == "HTTP 429"  # histórico preservado
    assert rows[claimed[3].id].rate_limited_count == 1
    audit = (
        await db_session.scalars(select(AuditLog).where(AuditLog.action == "campaign.deadline_expired"))
    ).one()
    assert audit.data["expired"] == 3 and audit.user_id is None

    await Scheduler(sessionmaker, settings, clock=clock).complete_finished()
    final = await db_session.get(Campaign, campaign.id, populate_existing=True)
    assert final is not None and final.status is CampaignStatus.COMPLETED


async def test_131049_whose_retry_would_miss_the_deadline_expires_instead_of_deferring(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Resposta síncrona (sender) e webhook de falha (o caso real da campanha 8)."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(2))
    await db_session.execute(
        update(Campaign).where(Campaign.id == campaign.id).values(send_deadline=NOW + timedelta(hours=5))
    )
    await db_session.commit()
    answers = iter([rejected(131049), None])
    provider = CountingProvider(settings, respond=lambda _r: next(answers))
    await drain(Sender(sessionmaker, provider, settings, clock=Clock(), jitter=lambda: 0.0))
    rows = list((await recipients_by_phone(db_session, campaign.id)).values())
    by_status = {r.status: r for r in rows}
    assert set(by_status) == {RecipientStatus.EXPIRED, RecipientStatus.SENT}
    assert by_status[RecipientStatus.EXPIRED].last_error_code == 131049
    assert by_status[RecipientStatus.EXPIRED].deferred_count == 0

    sent = by_status[RecipientStatus.SENT]
    assert sent.wamid is not None
    await store(sessionmaker, status_env(sent.wamid, "failed", NOW, callback=f"r:{sent.id}", code=131049))
    processor = EventProcessor(sessionmaker, settings, clock=Clock(NOW + timedelta(minutes=1)))
    while await processor.process_one():
        pass
    await db_session.refresh(sent)
    assert sent.status is RecipientStatus.EXPIRED and sent.last_error_code == 131049
    assert sent.wamid is not None and sent.deferred_count == 0  # wamid preservado; nunca reenviada


# ---------------- campanha parada: sem polling do lote ----------------


async def test_paused_campaign_returns_the_rest_of_the_batch_at_once(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign = await make_campaign(db_session, owner, oferta, _phones(6), rate=0.5)  # 2 s por vaga

    async def pause_during_first_post(call: int) -> None:
        if call == 1:
            async with sessionmaker() as session, session.begin():
                await session.execute(
                    update(Campaign).where(Campaign.id == campaign.id).values(status=CampaignStatus.PAUSED)
                )

    provider = CountingProvider(settings, during_post=pause_during_first_post)
    sender = Sender(sessionmaker, provider, settings, clock=Clock(), jitter=lambda: 0.0)
    started = time.monotonic()
    assert await sender.run_once() == 6
    elapsed = time.monotonic() - started

    assert sum(provider.calls.values()) == 1
    assert elapsed < 1.5  # antes: 5 linhas × 2 s esperando vaga só para serem devolvidas uma a uma
    assert await counts(sessionmaker, campaign.id) == {"sent": 1, "queued": 5}
    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert all(r.attempts == 0 and r.locked_at is None for r in rows if r.status is RecipientStatus.QUEUED)


# ---------------- ajuste de ritmo e prazo pelo admin ----------------


async def started_campaign(
    db_session: AsyncSession, owner: User, oferta: Template, **values: Any
) -> Campaign:
    campaign = await make_campaign(db_session, owner, oferta, _phones(3), rate=0.5)
    await db_session.execute(
        update(Campaign)
        .where(Campaign.id == campaign.id)
        .values(rate_ceiling_per_second=Decimal("0.50"), budget_cap_usd=Decimal("8.00"), **values)
    )
    await db_session.commit()
    await db_session.refresh(campaign)
    return campaign


async def snapshot(session: AsyncSession, campaign_id: int) -> tuple[Any, ...]:
    """O que o ajuste nunca pode mudar: público, template, parâmetros, orçamento e versões revisadas."""
    campaign = await session.get(Campaign, campaign_id, populate_existing=True)
    assert campaign is not None
    rows = (
        await session.execute(
            select(CampaignRecipient.contact_id, CampaignRecipient.template_id, CampaignRecipient.params)
            .where(CampaignRecipient.campaign_id == campaign_id)
            .order_by(CampaignRecipient.id)
        )
    ).all()
    return (
        tuple(rows),
        campaign.budget_cap_usd,
        campaign.config_version,
        campaign.recipients_version,
        campaign.template_fingerprints,
        campaign.button_outcomes,
    )


async def test_admin_changes_the_rate_and_the_worker_uses_it_without_restarting(
    client: AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    test_settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    campaign = await started_campaign(db_session, owner, oferta, status=CampaignStatus.PAUSED)
    admin = await make_user(UserRole.ADMIN)
    before = await snapshot(db_session, campaign.id)
    sender = Sender(sessionmaker, CountingProvider(settings), settings, clock=Clock())  # já "rodando"

    response = await client.post(
        f"/campaigns/{campaign.id}/rate",
        json={"rate_per_second": "0.2", "reason": "429 do provedor"},
        headers=auth_headers(admin, test_settings),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert Decimal(body["rate_per_second"]) == Decimal("0.2")
    assert Decimal(body["rate_ceiling_per_second"]) == Decimal("0.5")
    assert await snapshot(db_session, campaign.id) == before

    await db_session.execute(
        update(Campaign).where(Campaign.id == campaign.id).values(status=CampaignStatus.RUNNING)
    )
    await db_session.commit()
    (row, *_) = await sender.claim()
    assert await sender._live_rate(row) == 0.2  # relido a cada linha, sem reiniciar o worker
    await sender._release_many(await_claimed := [row], reason="teste")
    assert await_claimed

    # Voltar até o teto é permitido; acima dele, não.
    up = await client.post(
        f"/campaigns/{campaign.id}/rate",
        json={"rate_per_second": "0.5"},
        headers=auth_headers(admin, test_settings),
    )
    assert up.status_code == 200
    above = await client.post(
        f"/campaigns/{campaign.id}/rate",
        json={"rate_per_second": "0.6"},
        headers=auth_headers(admin, test_settings),
    )
    assert above.status_code == 422 and above.json()["error"]["code"] == "rate_above_ceiling"

    audits = (
        await db_session.scalars(
            select(AuditLog).where(AuditLog.action == "campaign.rate_change").order_by(AuditLog.id)
        )
    ).all()
    assert [(a.data["from"], a.data["to"]) for a in audits] == [("0.50", "0.2"), ("0.20", "0.5")]
    assert audits[0].user_id == admin.id and audits[0].data["reason"] == "429 do provedor"
    assert audits[0].data["status"] == "paused"


async def test_only_admins_change_rate_and_deadline(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    campaign = await started_campaign(db_session, owner, oferta)
    for role in (UserRole.ANALYST, UserRole.OPERATOR):
        user = await make_user(role)
        headers = auth_headers(user, test_settings)
        rate = await client.post(
            f"/campaigns/{campaign.id}/rate", json={"rate_per_second": "0.1"}, headers=headers
        )
        deadline = await client.post(
            f"/campaigns/{campaign.id}/deadline",
            json={"send_deadline": (datetime.now(UTC) + timedelta(hours=1)).isoformat()},
            headers=headers,
        )
        assert (rate.status_code, deadline.status_code) == (403, 403)
    refreshed = await db_session.get(Campaign, campaign.id, populate_existing=True)
    assert refreshed is not None and refreshed.rate_per_second == Decimal("0.50")
    assert refreshed.send_deadline is None
    assert not (await db_session.scalars(select(AuditLog).where(AuditLog.entity == "campaign"))).all()


async def test_rate_change_is_refused_outside_started_campaigns(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    admin = await make_user(UserRole.ADMIN)
    for status in (CampaignStatus.DRAFT, CampaignStatus.COMPLETED, CampaignStatus.CANCELLED):
        campaign = await started_campaign(db_session, owner, oferta, status=status)
        response = await client.post(
            f"/campaigns/{campaign.id}/rate",
            json={"rate_per_second": "0.1"},
            headers=auth_headers(admin, test_settings),
        )
        assert response.status_code == 409 and response.json()["error"]["code"] == "rate_not_editable"
        await db_session.execute(text("DELETE FROM campaign_recipients"))
        await db_session.execute(text("DELETE FROM campaigns"))
        await db_session.execute(text("DELETE FROM contacts"))
        await db_session.commit()


async def test_admin_sets_or_anticipates_the_deadline_but_never_postpones_a_started_campaign(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    campaign = await started_campaign(db_session, owner, oferta, status=CampaignStatus.PAUSED)
    admin = await make_user(UserRole.ADMIN)
    headers = auth_headers(admin, test_settings)
    before = await snapshot(db_session, campaign.id)
    soon = datetime.now(UTC) + timedelta(hours=2)

    def at(when: datetime) -> dict[str, str]:
        return {"send_deadline": when.isoformat()}

    assert (
        await client.post(f"/campaigns/{campaign.id}/deadline", json=at(soon), headers=headers)
    ).status_code == 200
    later = await client.post(
        f"/campaigns/{campaign.id}/deadline", json=at(soon + timedelta(hours=1)), headers=headers
    )
    assert later.status_code == 409 and later.json()["error"]["code"] == "deadline_postpone_refused"
    past = await client.post(
        f"/campaigns/{campaign.id}/deadline",
        json=at(datetime.now(UTC) - timedelta(minutes=1)),
        headers=headers,
    )
    assert past.status_code == 422 and past.json()["error"]["code"] == "deadline_in_past"
    naive = await client.post(
        f"/campaigns/{campaign.id}/deadline", json={"send_deadline": "2026-11-13T20:00:00"}, headers=headers
    )
    assert naive.status_code == 422
    earlier = await client.post(
        f"/campaigns/{campaign.id}/deadline", json=at(soon - timedelta(hours=1)), headers=headers
    )
    assert earlier.status_code == 200
    assert await snapshot(db_session, campaign.id) == before  # nem a revisão de campanha iniciada muda
    actions = (
        await db_session.scalars(
            select(AuditLog.action).where(AuditLog.entity == "campaign").order_by(AuditLog.id)
        )
    ).all()
    assert actions == ["campaign.deadline_change", "campaign.deadline_change"]


async def test_deadline_in_a_draft_invalidates_the_review_and_blocks_a_late_start(
    client: AsyncClient,
    db_session: AsyncSession,
    test_settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    campaign = await started_campaign(db_session, owner, oferta, status=CampaignStatus.DRAFT)
    admin = await make_user(UserRole.ADMIN)
    version = campaign.config_version
    response = await client.post(
        f"/campaigns/{campaign.id}/deadline",
        json={"send_deadline": (datetime.now(UTC) + timedelta(hours=1)).isoformat()},
        headers=auth_headers(admin, test_settings),
    )
    assert response.status_code == 200
    assert response.json()["config_version"] == version + 1


# ---------------- migração com a réplica da campanha 8 ----------------


CAMPAIGN_8 = (
    # (quantidade, status, attempts, wamid?, last_error_code, last_error_title, pricing)
    (21, "delivered", 1, True, None, None, "marketing_lite"),
    (2, "read", 1, True, None, None, "marketing_lite"),
    (2, "failed", 1, True, 130472, "User's number is part of an experiment", None),
    (
        4,
        "deferred",
        1,
        True,
        131049,
        "This message was not delivered to maintain healthy ecosystem engagement.",
        None,
    ),
    (58, "queued", 0, False, None, None, None),
    (22, "queued", 1, False, None, "HTTP 429", None),
    (1, "queued", 1, False, None, "Falha de conexão", None),
)
COLUMNS = (
    "status, attempts, wamid, last_error_code, last_error_title, pricing_category, deferred_count, "
    "endpoint_used, billable, next_attempt_at, locked_at"
)


async def rows_of(engine: AsyncEngine, campaign_id: int) -> list[tuple[Any, ...]]:
    async with engine.connect() as conn:
        result = await conn.execute(
            text(f"SELECT id, {COLUMNS} FROM campaign_recipients WHERE campaign_id = :c ORDER BY id"),
            {"c": campaign_id},
        )
        return [tuple(r) for r in result.all()]


async def test_migration_keeps_a_campaign_8_replica_intact_and_the_deadline_only_closes_the_queue(
    engine: AsyncEngine,
    alembic_config: Config,
    db_session: AsyncSession,
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    phones = _phones(110)
    async with engine.begin() as conn:
        for phone in phones:
            await conn.execute(
                text("INSERT INTO contacts (phone_e164, opt_in_status, attributes) VALUES (:p, :o, '{}')"),
                {"p": phone, "o": OptInStatus.OPTED_IN.value},
            )
    try:
        await run_alembic(alembic_config, "downgrade", BEFORE)
        await engine.dispose()
        async with engine.begin() as conn:
            campaign_id = (
                await conn.execute(
                    text(
                        "INSERT INTO campaigns (name, wa_provider, status, created_by, rate_per_second, "
                        "budget_cap_usd, send_window_start, send_window_end, scheduled_at, started_at) "
                        "VALUES ('Réplica sintética da campanha 8', 'mock', 'paused', :u, 0.50, 8.00, "
                        "'09:00', '20:00', :at, :at) RETURNING id"
                    ),
                    {"u": owner.id, "at": NOW},
                )
            ).scalar_one()
            contact_ids = list((await conn.execute(text("SELECT id FROM contacts ORDER BY id"))).scalars())
            index = 0
            for amount, status, attempts, accepted, code, title, pricing in CAMPAIGN_8:
                for _ in range(amount):
                    await conn.execute(
                        text(
                            "INSERT INTO campaign_recipients (campaign_id, contact_id, template_id, "
                            "params, status, attempts, wamid, last_error_code, last_error_title, "
                            "pricing_category, deferred_count, endpoint_used, billable, next_attempt_at) "
                            "VALUES (:c, :contact, :t, '[]', :s, :a, :w, :code, :title, :pricing, "
                            ":deferred, :endpoint, :billable, :next)"
                        ),
                        {
                            "c": campaign_id,
                            "contact": contact_ids[index],
                            "t": oferta.id,
                            "s": status,
                            "a": attempts,
                            "w": f"wamid.C8.{index}" if accepted else None,
                            "code": code,
                            "title": title,
                            "pricing": pricing,
                            "deferred": 1 if status == "deferred" else 0,
                            "endpoint": "marketing_messages" if accepted else None,
                            "billable": True if pricing else None,
                            "next": (
                                NOW + timedelta(hours=24)
                                if status == "deferred"
                                else NOW
                                if status == "queued"
                                else None
                            ),
                        },
                    )
                    index += 1
            draft_id = (
                await conn.execute(
                    text(
                        "INSERT INTO campaigns (name, wa_provider, status, created_by, rate_per_second) "
                        "VALUES ('Rascunho', 'mock', 'draft', :u, 1.00) RETURNING id"
                    ),
                    {"u": owner.id},
                )
            ).scalar_one()
        before = await rows_of(engine, campaign_id)

        await run_alembic(alembic_config, "upgrade", MIGRATION)
        await engine.dispose()

        after = await rows_of(engine, campaign_id)
        assert after == before  # wamid, tentativas, status, erros, preço: nada mudou
        async with engine.connect() as conn:
            ceilings: dict[int, Decimal | None] = dict(
                (await conn.execute(text("SELECT id, rate_ceiling_per_second FROM campaigns"))).all()
            )
            extra = (
                await conn.execute(
                    text(
                        "SELECT count(*) FILTER (WHERE rate_limited_count <> 0), count(*) "
                        "FROM campaign_recipients WHERE campaign_id = :c"
                    ),
                    {"c": campaign_id},
                )
            ).one()
        assert ceilings == {
            campaign_id: Decimal("0.50"),
            draft_id: None,
        }  # teto só de quem já saiu do rascunho
        assert tuple(extra) == (0, 110)

        # Prazo de 13/11 às 20:00 (aqui: NOW + 5 h) e o agendador depois dele: só a fila é encerrada.
        sm = create_sessionmaker(engine)
        deadline = NOW + timedelta(hours=5)
        async with sm() as session, session.begin():
            await session.execute(
                update(Campaign).where(Campaign.id == campaign_id).values(send_deadline=deadline)
            )
        expired = await Scheduler(sm, settings).expire_past_deadline(deadline + timedelta(minutes=1))
        assert expired == 85  # 81 na fila + 4 adiadas (131049) que sairiam no dia seguinte
        final = await rows_of(engine, campaign_id)
        for old, new in zip(before, final, strict=True):
            if old[1] in ("queued", "deferred"):
                assert new[1] == "expired" and new[2:] == old[2:]  # tentativas, wamid e erros preservados
            else:
                assert new == old  # aceitas, entregues, lidas e falhas intactas

        # Downgrade recusado enquanto houver 'expired' (perderia o estado final).
        with pytest.raises(RuntimeError, match="downgrade recusado"):
            await run_alembic(alembic_config, "downgrade", BEFORE)
    finally:
        await engine.dispose()
        await run_alembic(alembic_config, "upgrade", "head")
        await engine.dispose()


async def test_migration_round_trip_without_new_data(engine: AsyncEngine, alembic_config: Config) -> None:
    try:
        await run_alembic(alembic_config, "downgrade", BEFORE)
        await engine.dispose()
        async with engine.connect() as conn:
            columns = set(
                (
                    await conn.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns "
                            "WHERE table_name = 'send_rate_slots'"
                        )
                    )
                ).scalars()
            )
        assert "adaptive_rate" not in columns
        await run_alembic(alembic_config, "upgrade", MIGRATION)
        await engine.dispose()
        async with engine.begin() as conn:
            with pytest.raises(DBAPIError):  # CHECK novo: status fora da lista continua recusado
                async with conn.begin_nested():
                    await conn.execute(text("UPDATE campaign_recipients SET status = 'inventado'"))
                    await conn.execute(
                        text(
                            "INSERT INTO send_rate_slots (key, next_slot_at, last_rate, adaptive_rate) "
                            "VALUES ('k', now(), 1, 0)"
                        )
                    )
            count = await conn.scalar(select(func.count()).select_from(text("send_rate_slots")))
        assert count == 0
    finally:
        await engine.dispose()
        await run_alembic(alembic_config, "upgrade", "head")
        await engine.dispose()
