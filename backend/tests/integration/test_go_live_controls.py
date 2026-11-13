"""Controles do go-live controlado (sem rede real: MockProvider e respx).

- WA_SEND_CAMPAIGN_IDS: só as campanhas do escopo são reivindicadas e autorizadas na porta;
- HTTP 429/130429: pausa do número (Retry-After quando maior), pausa controlada da campanha na repetição,
  metadados seguros da resposta gravados, nunca reenvio imediato nem 'unknown';
- EVENT_PROCESSOR_INCLUDE_HISTORY=false: o processador aplica o operacional (opt-out, status) e deixa o
  histórico pendente e intacto; o opt-out aplicado barra o envio seguinte na porta do sender.
"""

import hashlib
import time
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
import respx
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models import Campaign, CampaignRecipient, Contact, Suppression, Template, User, WebhookEvent
from app.models.enums import CampaignStatus, OptInStatus, Provider, RecipientStatus, SendEndpoint
from app.providers.d360 import D360Provider
from app.providers.types import SendResult
from app.webhooks.processor import EventProcessor, events_summary
from app.workers.sender import Sender, rate_limit_cooldown, retry_after_exceeds_cap
from app.workers.status import ALERTS
from tests.integration import test_worker
from tests.integration.test_event_processor import history_env, reply_env, status_env, store
from tests.integration.test_worker import (
    D360_URL,
    NOW,
    Clock,
    CountingProvider,
    _phones,
    counts,
    d360_settings,
    drain,
    make_campaign,
    pause_reason_codes,
    recipients_by_phone,
    rejected,
    status_value,
)

# Mesmas fixtures do test_worker (ritmo liberado, mock, janela aberta em NOW).
settings = test_worker.settings
sessionmaker = test_worker.sessionmaker
oferta = test_worker.oferta
owner = test_worker.owner

LATER = NOW + timedelta(minutes=5)


def scoped(settings: Settings, *ids: int) -> Settings:
    return settings.model_copy(update={"wa_send_campaign_ids": [str(i) for i in ids]})


# ---------------- configuração ----------------


def test_campaign_scope_parses_and_refuses_garbage() -> None:
    assert Settings(wa_send_campaign_ids=" 8, 9 ,").send_campaign_scope == frozenset({8, 9})  # type: ignore[arg-type]
    assert Settings(wa_send_campaign_ids="").send_campaign_scope is None  # type: ignore[arg-type]
    for bad in ("abc", "8;9", "0", "-1", "8,x"):
        with pytest.raises(ValidationError, match="WA_SEND_CAMPAIGN_IDS"):
            Settings(wa_send_campaign_ids=bad)  # type: ignore[arg-type]


def test_history_stays_out_of_the_processor_by_default() -> None:
    assert Settings.model_fields["event_processor_include_history"].default is False
    assert Settings.model_fields["wa_send_campaign_ids"].default == []
    assert Settings.model_fields["wa_rate_limit_cooldown_seconds"].default == 60
    assert Settings.model_fields["wa_adaptive_min_rate"].default == 0.02
    assert Settings.model_fields["wa_rate_limit_no_progress_minutes"].default == 15


# ---------------- escopo do envio ----------------


async def test_only_the_scoped_campaign_is_claimed(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    approved = await make_campaign(db_session, owner, oferta, _phones(3))
    old = await make_campaign(db_session, owner, oferta, ["5521987100001", "5521987100002"])
    provider = CountingProvider(settings)
    real = scoped(settings, approved.id)

    assert await drain(Sender(sessionmaker, provider, real, clock=Clock())) == 3

    assert sum(provider.calls.values()) == 3
    assert {r.callback_data for r in provider.requests} == {
        f"r:{r.id}" for r in (await recipients_by_phone(db_session, approved.id)).values()
    }
    # A outra campanha em andamento ficou intacta: na fila, sem tentativa gasta, sem 'sending'.
    rows = (await recipients_by_phone(db_session, old.id)).values()
    assert all(r.status is RecipientStatus.QUEUED and r.attempts == 0 and r.locked_at is None for r in rows)
    assert (await db_session.get(Campaign, old.id, populate_existing=True)).status is CampaignStatus.RUNNING  # type: ignore[union-attr]


async def test_the_gate_refuses_a_row_claimed_outside_the_scope(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Defesa em profundidade: uma reserva feita por outro processo (sem escopo) não passa na porta."""
    other = await make_campaign(db_session, owner, oferta, _phones(2))
    unscoped = Sender(sessionmaker, CountingProvider(settings), settings, clock=Clock())
    claimed = await unscoped.claim()
    assert len(claimed) == 2

    provider = CountingProvider(settings)
    scoped_sender = Sender(sessionmaker, provider, scoped(settings, other.id + 1000), clock=Clock())
    for row in claimed:
        await scoped_sender._process(row)

    assert not provider.calls
    rows = (await recipients_by_phone(db_session, other.id)).values()
    assert all(r.status is RecipientStatus.QUEUED and r.attempts == 0 and r.locked_at is None for r in rows)


async def test_pause_and_cancel_stop_new_claims_of_the_scoped_campaign(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    paused = await make_campaign(db_session, owner, oferta, _phones(2), status=CampaignStatus.PAUSED)
    cancelled = await make_campaign(
        db_session, owner, oferta, ["5521987100003"], status=CampaignStatus.CANCELLED
    )
    provider = CountingProvider(settings)

    assert await drain(Sender(sessionmaker, provider, scoped(settings, paused.id, cancelled.id))) == 0
    assert not provider.calls


# ---------------- HTTP 429 ----------------


def too_many(*, retry_after: str | None = None) -> SendResult:
    result = rejected(130429, 429)
    diagnostics = {"retry_after": retry_after} if retry_after else {}
    return result.model_copy(update={"diagnostics": diagnostics})


def test_cooldown_respects_retry_after_and_backs_off_with_jitter(settings: Settings) -> None:
    configured = settings.model_copy(update={"wa_rate_limit_cooldown_seconds": 60.0})
    # Retry-After vale exatamente (mínimo 1 s, teto 15 min), em segundos ou data HTTP.
    assert rate_limit_cooldown(configured, too_many(retry_after="5")) == 5
    assert rate_limit_cooldown(configured, too_many(retry_after="0")) == 1
    assert rate_limit_cooldown(configured, too_many(retry_after="120")) == 120
    assert rate_limit_cooldown(configured, too_many(retry_after="3600")) == 900
    assert retry_after_exceeds_cap(too_many(retry_after="3600"))
    assert not retry_after_exceeds_cap(too_many(retry_after="900"))
    when = datetime.now(UTC) + timedelta(seconds=90)
    by_date = rate_limit_cooldown(configured, too_many(retry_after=format_datetime(when, usegmt=True)))
    assert 85 <= by_date <= 90
    # Sem Retry-After (ou absurdo, > 24 h): base × 2^(recusas seguidas − 1), entre 50% e 100%, até 15 min.
    assert rate_limit_cooldown(configured, too_many(retry_after="86401"), 1, 1.0) == 60
    assert rate_limit_cooldown(configured, too_many(), 1, 1.0) == 60
    assert rate_limit_cooldown(configured, too_many(), 1, 0.0) == 30
    assert rate_limit_cooldown(configured, too_many(), 3, 1.0) == 240
    assert rate_limit_cooldown(configured, too_many(), 30, 1.0) == 900


async def test_429_holds_the_number_before_the_next_post(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Depois do 429, o próximo POST do número só sai depois da pausa (relógio do Postgres)."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(2))
    real = settings.model_copy(update={"wa_rate_limit_cooldown_seconds": 1.0})
    stamps: list[float] = []
    answers = iter([too_many(), None])

    def respond(_req: object) -> SendResult | None:
        stamps.append(time.monotonic())
        return next(answers)

    provider = CountingProvider(real, respond=respond)
    sender = Sender(
        sessionmaker, provider, real, clock=Clock(), jitter=lambda: 0.0, cooldown_jitter=lambda: 1.0
    )
    await drain(sender)

    assert len(stamps) == 2
    assert stamps[1] - stamps[0] >= 0.9
    assert await counts(sessionmaker, campaign.id) == {"sent": 1, "queued": 1}
    held = await db_session.scalar(
        text("SELECT count(*) FROM send_rate_slots WHERE key = :k"), {"k": real.sender_number_key}
    )
    assert held == 1


async def test_repeated_429_with_no_progress_never_fails_rows_nor_storms(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    """Só recusas: cada linha é tentada uma vez e volta à fila sem gastar tentativa; o disjuntor ainda não
    pausa (o número não está há 15 min sem aceite) e o alerta sai uma única vez."""
    campaign = await make_campaign(db_session, owner, oferta, _phones(6))
    provider = CountingProvider(settings, respond=lambda _req: too_many())

    await drain(Sender(sessionmaker, provider, settings, clock=Clock(), jitter=lambda: 0.0))

    assert sum(provider.calls.values()) == 6
    assert set(provider.calls.values()) == {1}
    assert await pause_reason_codes(db_session, campaign.id) == []
    rows = (await recipients_by_phone(db_session, campaign.id)).values()
    assert all(r.status is RecipientStatus.QUEUED for r in rows)  # nunca 'unknown', nunca 'failed'
    assert all((r.attempts, r.rate_limited_count) == (0, 1) for r in rows)
    assert all(r.next_attempt_at is not None and r.next_attempt_at > NOW for r in rows)
    assert all(r.last_error_title == "130429: Ritmo limitado pelo provedor (não enviada)" for r in rows)
    alerts = await status_value(db_session, ALERTS)
    (alert,) = [a for a in alerts["items"] if a["campaign_id"] == campaign.id]
    assert "a campanha continua" in alert["message"]


@respx.mock(assert_all_called=False)
async def test_429_keeps_safe_diagnostics_and_never_the_key(
    respx_mock: respx.MockRouter,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    respx_mock.post(f"{D360_URL}/marketing_messages").mock(
        return_value=httpx.Response(
            429,
            json={"detail": "Too Many Requests", "to": "5521987000001"},
            headers={
                "Retry-After": "120",
                "x-fb-trace-id": "AbC123trace",
                "D360-API-KEY": "segredo-que-nunca-fica",
                "Set-Cookie": "sessao=segredo",
                "x-request-id": "bad\x7fvalue",
            },
        )
    )
    campaign = await make_campaign(db_session, owner, oferta, ["5521987000001"], provider=Provider.D360)
    real = d360_settings(settings)

    async with httpx.AsyncClient() as client:
        provider = D360Provider(real, client)
        await drain(Sender(sessionmaker, provider, real, clock=Clock(), jitter=lambda: 0.0))

    row = next(iter((await recipients_by_phone(db_session, campaign.id)).values()))
    assert row.status is RecipientStatus.QUEUED and (row.attempts, row.rate_limited_count) == (0, 1)
    assert row.endpoint_used is SendEndpoint.MARKETING_MESSAGES
    assert row.last_error_title == "HTTP 429: Ritmo limitado pelo provedor (não enviada)"
    # Corpo fora do formato da Meta preservado (dígitos longos mascarados) e só os cabeçalhos permitidos.
    assert row.last_error_detail == (
        '{"detail":"Too Many Requests","to":"<n>"} [fb_trace_id=AbC123trace; retry_after=120]'
    )
    assert "segredo" not in (row.last_error_detail or "")
    # Retry-After respeitado: a linha só volta depois da pausa do número (relógio do sender).
    assert row.next_attempt_at == NOW + timedelta(seconds=120)


# ---------------- eventos: operacional x histórico ----------------


async def test_processor_applies_operational_events_and_leaves_history_intact(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    phone = "5521987000001"
    db_session.add(Contact(phone_e164=phone, opt_in_status=OptInStatus.OPTED_IN, attributes={}))
    await db_session.commit()
    old_message = {"from": phone, "id": "wamid.HIST.1", "timestamp": "1761400000", "type": "text"}
    history_id = await store(sessionmaker, history_env(phone, [old_message | {"text": {"body": "SAIR"}}]))
    partner_id = await store(sessionmaker, {"event": "history", "data": {"history": [{"threads": []}]}})
    reply_id = await store(sessionmaker, reply_env("wamid.IN.1", NOW, wa_id=phone, body="SAIR"))
    status_id = await store(sessionmaker, status_env("wamid.desconhecido", "delivered", NOW))
    real = settings.model_copy(update={"event_processor_include_history": False})
    async with sessionmaker() as session:
        before = await session.scalar(
            text("SELECT sha256 FROM webhook_raw_bodies WHERE webhook_event_id = :id"), {"id": history_id}
        )

    processor = EventProcessor(sessionmaker, real, clock=Clock(LATER))
    while await processor.process_one():
        pass

    async with sessionmaker() as session:
        events = {e.id: e for e in await session.scalars(select(WebhookEvent))}
        raw = await session.execute(
            text("SELECT sha256, body FROM webhook_raw_bodies WHERE webhook_event_id = :id"),
            {"id": history_id},
        )
        sha, body = raw.one()
        summary = await events_summary(session, LATER)
        suppression = await session.scalar(select(Suppression).where(Suppression.phone_e164 == phone))
    assert events[reply_id].processed_at is not None and events[status_id].processed_at is not None
    for pending in (history_id, partner_id):
        assert events[pending].processed_at is None and events[pending].quarantined_at is None
        assert events[pending].attempts == 0
    assert sha == before == hashlib.sha256(body).hexdigest()  # bytes originais intactos
    assert suppression is not None  # o opt-out atual (resposta "SAIR") foi aplicado
    assert summary["pending_history"] == 2 and summary["pending_operational"] == 0

    # Na importação controlada (flag ligada), o mesmo processador consome o histórico.
    history = EventProcessor(sessionmaker, real, clock=Clock(LATER), include_history=True)
    while await history.process_one():
        pass
    async with sessionmaker() as session:
        for pending in (history_id, partner_id):
            event = await session.get(WebhookEvent, pending, populate_existing=True)
            assert event is not None
            assert event.processed_at is not None or event.quarantined_at is not None


async def test_opt_out_processed_blocks_the_next_send_at_the_gate(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    out, stays = "5521987000001", "5521987000002"
    campaign = await make_campaign(db_session, owner, oferta, [out, stays])
    await store(sessionmaker, reply_env("wamid.IN.2", NOW, wa_id=out, body="PARAR"))
    real = settings.model_copy(update={"event_processor_include_history": False})
    processor = EventProcessor(sessionmaker, real, clock=Clock(LATER))
    while await processor.process_one():
        pass

    provider = CountingProvider(real)
    await drain(Sender(sessionmaker, provider, real, clock=Clock()))

    rows = await recipients_by_phone(db_session, campaign.id)
    assert provider.calls == {f"r:{rows[stays].id}": 1}
    assert rows[out].status is RecipientStatus.SUPPRESSED and rows[out].wamid is None
    recipient = await db_session.get(CampaignRecipient, rows[out].id, populate_existing=True)
    assert recipient is not None and recipient.locked_at is None
