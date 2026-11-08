"""M8.3: importador de arquivo canônico. Banco temporário; arquivos sintéticos (scripts/synthetic_history)."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import (
    CampaignRecipient,
    Contact,
    Conversation,
    HistoryImport,
    HistoryImportChunk,
    HistoryImportRaw,
    Message,
    Outcome,
    Suppression,
    SuppressionCandidate,
    Template,
    User,
    WaEvent,
)
from app.models.enums import (
    CandidateAutoResolution,
    HistoryImportStatus,
    OptInStatus,
    SuppressionReason,
    SuppressionSource,
    UserRole,
)
from app.services.contacts import add_suppression
from app.services.history_canonical import CANONICAL_FILE_FORMAT
from app.services.history_import_runner import ImportRunner, RunResult
from app.services.templates import sync_templates
from scripts import import_history
from scripts.synthetic_history import Spec, generate, thread_phone
from tests.conftest import MakeUser
from tests.integration.test_event_processor import (
    LATER,
    count,
    processor,
    reply_env,
    run_all,
    sent_campaign,
    store,
)
from tests.integration.test_worker import _Source

SMALL = Spec(threads=8, messages=6, chunk_size=7, seed=3)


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


def runner(engine: AsyncEngine, settings: Settings, **kwargs: Any) -> ImportRunner:
    return ImportRunner(engine, settings, batch_size=kwargs.pop("batch_size", 4), **kwargs)


def document(*elements: dict[str, Any], **channel: Any) -> bytes:
    from app.providers.mock import MOCK_DISPLAY_NUMBER, MOCK_PHONE_NUMBER_ID, MOCK_WABA_ID

    declared = {
        "phone_number_id": MOCK_PHONE_NUMBER_ID,
        "waba_id": MOCK_WABA_ID,
        "display_phone_number": MOCK_DISPLAY_NUMBER,
    } | channel
    return json.dumps(
        {"format": CANONICAL_FILE_FORMAT, "channel": declared, "history": list(elements)}
    ).encode()


def element(*messages: dict[str, Any], thread: str, order: int = 1, progress: int = 100) -> dict[str, Any]:
    return {
        "metadata": {"phase": 0, "chunk_order": order, "progress": progress},
        "threads": [{"id": thread, "messages": list(messages)}],
    }


def item(wamid: str, at: Any, body: str = "Oi", sender: str | None = None) -> dict[str, Any]:
    timestamp = str(int(at.timestamp())) if isinstance(at, datetime) else at
    message: dict[str, Any] = {"id": wamid, "timestamp": timestamp, "type": "text", "text": {"body": body}}
    if sender:
        message["from"] = sender
    return message


def assert_consistent(result: RunResult, expected_new: int) -> None:
    technical = result.report["technical"]
    assert technical["verification"]["consistent"], technical["verification"]
    assert technical["complete"] and technical["state"] == "complete"
    messages = technical["messages"]
    assert messages["new"] == technical["verification"]["new_message_rows"] == expected_new
    assert messages["processed"] == messages["received"] and messages["unprocessed"] == 0
    partition = ("new", "duplicate_live", "duplicate_import", "invalid", "unprocessed")
    assert sum(messages[key] for key in partition) == messages["received"]


# ---------------- primeira e segunda importação ----------------


async def test_first_import_applies_in_batches_with_consistent_counts(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings
) -> None:
    body, expected = generate(SMALL)
    result = await runner(engine, settings).apply_file(body)

    assert result.outcome == "applied" and result.exit_code == 0
    assert result.batches > expected.chunks  # chunks maiores que o lote viram vários lotes
    assert_consistent(result, expected.distinct_messages)
    messages = result.report["technical"]["messages"]
    assert (messages["received"], messages["duplicate_import"], messages["invalid"]) == (
        expected.items,
        1,
        expected.invalid,
    )
    assert result.report["technical"]["of_new"]["direction_unknown"] == expected.unknown_direction
    chunks = result.report["technical"]["chunks"]
    assert chunks["applied"] == expected.chunks and chunks["pending"] == 0
    assert result.report["technical"]["checkpoint"] is None
    assert result.report["status"] == "applied" and result.report["provider_status"] == "complete"
    assert result.report["provider"]["state"] == "complete" and result.report["provider"]["final"]
    assert await count(db_session, Message) == expected.distinct_messages
    assert await count(db_session, SuppressionCandidate) == expected.opt_out_requests
    assert result.report["opt_out_candidates"]["pending"] == expected.opt_out_requests
    assert result.report["contacts"]["touched"] == SMALL.threads


async def test_second_identical_import_changes_nothing(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings
) -> None:
    body, expected = generate(SMALL)
    first = await runner(engine, settings).apply_file(body)
    again = await runner(engine, settings).apply_file(body)
    assert again.outcome == "already_applied" and again.import_id == first.import_id
    assert again.report["technical"] == first.report["technical"]
    # Mesmo conteúdo, outros bytes: outra importação, nenhuma mensagem nova.
    reserialized = json.dumps(json.loads(body), indent=1).encode()
    other = await runner(engine, settings).apply_file(reserialized)
    assert other.outcome == "applied" and other.import_id != first.import_id
    assert other.report["technical"]["messages"]["new"] == 0
    assert other.report["technical"]["messages"]["duplicate_import"] == expected.items - expected.invalid
    assert await count(db_session, Message) == expected.distinct_messages
    assert await count(db_session, SuppressionCandidate) == expected.opt_out_requests


# ---------------- interrupção, falha e retomada ----------------


class Crash(BaseException):
    """Queda do processo: nenhum except do runner trata."""


@pytest.mark.parametrize(
    ("stage", "error"), [("after_batch", RuntimeError), ("between_batches", RuntimeError)]
)
async def test_failure_between_batches_then_resume(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings, stage: str, error: type[Exception]
) -> None:
    body, expected = generate(SMALL)

    async def fault(name: str, batch: int) -> None:
        if name == stage and batch == 3:
            raise error("falha simulada")

    failed = await runner(engine, settings, fault=fault).apply_file(body)
    assert failed.outcome == "failed" and failed.code == "RuntimeError" and failed.exit_code == 2
    imp = await db_session.get(HistoryImport, failed.import_id)
    assert imp is not None and imp.status is HistoryImportStatus.FAILED
    partial = await count(db_session, Message)
    assert 0 < partial < expected.distinct_messages
    resumed = await runner(engine, settings).resume(failed.import_id or 0)
    assert resumed.outcome == "applied"
    assert_consistent(resumed, expected.distinct_messages)
    assert await count(db_session, Message) == expected.distinct_messages
    assert await count(db_session, WaEvent) == expected.distinct_messages + 1  # + o item inválido


async def test_process_crash_leaves_a_resumable_import(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings
) -> None:
    body, expected = generate(SMALL)

    async def crash(name: str, batch: int) -> None:
        if name == "after_batch" and batch == 2:
            raise Crash

    with pytest.raises(Crash):
        await runner(engine, settings, fault=crash).apply_file(body)
    imp = (await db_session.scalars(select(HistoryImport))).one()
    assert imp.status is HistoryImportStatus.APPLYING  # sem marcação: o processo morreu
    # Rodar de novo o mesmo arquivo retoma do checkpoint (a trava morreu com a conexão).
    result = await runner(engine, settings).apply_file(body)
    assert result.outcome == "applied" and result.import_id == imp.id
    assert_consistent(result, expected.distinct_messages)


# ---------------- concorrência ----------------


async def test_concurrent_runs_on_the_same_channel_are_refused(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings
) -> None:
    body, expected = generate(SMALL)
    started = asyncio.Event()

    async def slow(name: str, _batch: int) -> None:
        if name == "between_batches":
            started.set()
            await asyncio.sleep(0.05)

    async def second() -> RunResult:
        await started.wait()
        other_body, _ = generate(Spec(threads=2, messages=2, chunk_size=2, seed=9))
        return await runner(engine, settings).apply_file(other_body)

    first, other = await asyncio.gather(runner(engine, settings, fault=slow).apply_file(body), second())
    assert first.outcome == "applied" and (other.outcome, other.code) == ("busy", "history_import_busy")
    assert await count(db_session, HistoryImport) == 1
    assert await count(db_session, Message) == expected.distinct_messages


async def test_another_import_waits_while_one_is_left_applying(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings
) -> None:
    body, _ = generate(SMALL)

    async def crash(name: str, batch: int) -> None:
        if name == "after_batch" and batch == 1:
            raise Crash

    with pytest.raises(Crash):
        await runner(engine, settings, fault=crash).apply_file(body)
    other_body, _ = generate(Spec(threads=2, messages=2, chunk_size=2, seed=9))
    result = await runner(engine, settings).apply_file(other_body)
    assert (result.outcome, result.code) == ("busy", "history_import_busy")  # uma `applying` por canal


# ---------------- recusas antes de qualquer efeito ----------------


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (b"", "history_file_empty"),
        (b"   \n", "history_file_empty"),
        (b"{nao e json", "history_file_not_json"),
        (json.dumps({"format": "outro/1", "history": []}).encode(), "history_file_format_unsupported"),
        (document({"threads": "x"}), "history_threads_malformed"),
        (
            document(
                element(item("wamid.X.1", "1754000000"), thread=thread_phone(1)), phone_number_id="OUTRO"
            ),
            "history_phone_number_mismatch",
        ),
        (
            document(element(item("wamid.X.1", "1754000000"), thread=thread_phone(1)), waba_id="OUTRA"),
            "history_waba_mismatch",
        ),
    ],
)
async def test_refused_files_leave_no_trace(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings, body: bytes, code: str
) -> None:
    result = await runner(engine, settings).apply_file(body)
    assert (result.outcome, result.code, result.exit_code) == ("refused", code, 2)
    for model in (HistoryImport, HistoryImportRaw, HistoryImportChunk, Message, WaEvent, Contact):
        assert await count(db_session, model) == 0, model


async def test_expected_sha_must_match(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings
) -> None:
    body, _ = generate(SMALL)
    result = await runner(engine, settings).apply_file(body, expect_sha256="0" * 64)
    assert (result.outcome, result.code) == ("refused", "history_file_sha256_mismatch")
    assert await count(db_session, HistoryImport) == 0


async def test_resume_rechecks_the_stored_bytes(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings
) -> None:
    body, _ = generate(SMALL)

    async def fault(name: str, batch: int) -> None:
        if name == "after_batch" and batch == 1:
            raise RuntimeError

    failed = await runner(engine, settings, fault=fault).apply_file(body)
    other = settings.model_copy(update={"wa_provider": "meta", "meta_phone_number_id": "OUTRO_NUMERO"})
    assert (await runner(engine, other).resume(failed.import_id or 0)).code == "history_import_other_channel"
    assert (await runner(engine, settings).resume(999_999)).code == "history_import_not_found"


# ---------------- volume ----------------


async def test_large_synthetic_volume(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings
) -> None:
    spec = Spec(threads=150, messages=20, chunk_size=300, seed=11)  # 3 000 mensagens
    body, expected = generate(spec)
    started = datetime.now(UTC)
    result = await ImportRunner(engine, settings, batch_size=500).apply_file(body)
    elapsed = (datetime.now(UTC) - started).total_seconds()
    assert result.outcome == "applied"
    assert_consistent(result, expected.distinct_messages)
    assert await count(db_session, Message) == expected.distinct_messages
    assert await count(db_session, Contact) == spec.threads
    assert await count(db_session, SuppressionCandidate) == expected.opt_out_requests
    assert elapsed < 300, elapsed  # referência local; o ensaio de tempo de verdade é o M8.7


# ---------------- integridade temporal ----------------


async def test_history_never_moves_last_message_at_backwards_or_into_the_future(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    phone = thread_phone(1)
    await store(sessionmaker, reply_env("wamid.LIVE.1", LATER, wa_id=phone, body="Oi, ainda tem?"))
    await run_all(processor(sessionmaker, settings))
    contact = (await db_session.scalars(select(Contact).where(Contact.phone_e164 == phone))).one()
    conversation = (
        await db_session.scalars(select(Conversation).where(Conversation.contact_id == contact.id))
    ).one()
    live_at, inbound_at = conversation.last_message_at, contact.last_inbound_at
    assert live_at == LATER

    old = LATER - timedelta(days=60)
    future = datetime.now(UTC) + timedelta(days=365)
    body = document(
        element(item("wamid.T.3", old + timedelta(minutes=2), sender=phone), thread=phone, order=3),
        element(
            item("wamid.T.1", old, sender=phone), item("wamid.T.1", old, sender=phone), thread=phone, order=1
        ),
        {"metadata": {"phase": 1, "chunk_order": 2, "progress": 50}, "threads": []},  # chunk sem mensagens
        element(
            item("wamid.T.bad", "nao-e-data", sender=phone),
            item("wamid.T.future", future, sender=phone),
            item("wamid.LIVE.1", LATER, sender=phone),
            thread=phone,
            order=4,
        ),
    )
    result = await runner(engine, settings).apply_file(body)
    assert result.outcome == "applied"
    assert result.report["file"]["messages"]["timestamp_in_future"] == 1
    messages = result.report["technical"]["messages"]
    assert (
        messages["new"],
        messages["duplicate_import"],
        messages["duplicate_live"],
        messages["invalid"],
    ) == (
        2,
        1,
        1,
        2,
    )
    await db_session.refresh(conversation)
    await db_session.refresh(contact)
    assert conversation.last_message_at == live_at  # não regride e não vai para o futuro
    assert contact.last_inbound_at == inbound_at
    stored = set((await db_session.scalars(select(Message.wamid))).all())
    assert stored == {"wamid.LIVE.1", "wamid.T.1", "wamid.T.3"}
    future_event = (
        await db_session.scalars(select(WaEvent).where(WaEvent.detail == "history_timestamp_future"))
    ).one()
    assert future_event.wamid is None  # a chave hi: não foi gasta


async def test_history_only_conversation_gets_its_latest_history_time(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings
) -> None:
    phone = thread_phone(2)
    old = datetime(2025, 8, 1, tzinfo=UTC)
    body = document(
        element(item("wamid.O.2", old + timedelta(hours=5), sender=phone), thread=phone, order=2),
        element(item("wamid.O.1", old, sender=phone), thread=phone, order=1),  # chega depois, mais antiga
    )
    assert (await runner(engine, settings).apply_file(body)).outcome == "applied"
    last = await db_session.scalar(select(func.max(Conversation.last_message_at)))
    assert last == old + timedelta(hours=5)


# ---------------- nenhum efeito comercial ----------------


async def test_import_has_no_commercial_effect(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    phones = [thread_phone(0), thread_phone(1)]
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta, phones)

    def snapshot(rows: list[CampaignRecipient]) -> list[tuple[Any, ...]]:
        return [
            (r.status, r.replied_at, r.outcome, r.delivery_inferred, r.delivered_at, r.read_at)
            for r in sorted(rows, key=lambda r: r.id)
        ]

    before = snapshot(list(recipients.values()))
    contacts_before = {
        c.phone_e164: (c.opt_in_status, c.opt_in_at, c.last_inbound_at)
        for c in (await db_session.scalars(select(Contact))).all()
    }
    body, _ = generate(Spec(threads=4, messages=8, chunk_size=5, seed=5))
    assert (await runner(engine, settings).apply_file(body)).outcome == "applied"

    rows = list(
        (await db_session.scalars(select(CampaignRecipient).execution_options(populate_existing=True))).all()
    )
    assert snapshot(rows) == before
    assert await count(db_session, Outcome) == 0 and await count(db_session, Suppression) == 0
    for contact in (
        await db_session.scalars(select(Contact).execution_options(populate_existing=True))
    ).all():
        if contact.phone_e164 in contacts_before:
            assert (contact.opt_in_status, contact.opt_in_at, contact.last_inbound_at) == contacts_before[
                contact.phone_e164
            ]
        else:
            assert contact.opt_in_status is OptInStatus.UNKNOWN and contact.last_inbound_at is None
    windows = (await db_session.scalars(select(Conversation.window_expires_at))).all()
    assert all(window is None for window in windows)


# ---------------- supressões: comprovado × pendente × bloqueado por outra razão ----------------


async def test_report_never_reads_a_manual_block_as_a_proven_opt_out(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    proven, manual, pending, technical, clean = (thread_phone(i) for i in range(5))
    await store(sessionmaker, reply_env("wamid.LIVE.P", LATER, wa_id=proven, body="SAIR"))
    await run_all(processor(sessionmaker, settings))
    await add_suppression(
        db_session, manual, reason=SuppressionReason.MANUAL, source=SuppressionSource.MANUAL
    )
    await add_suppression(
        db_session, technical, reason=SuppressionReason.UNDELIVERABLE, source=SuppressionSource.WEBHOOK_ERROR
    )
    await db_session.commit()
    old = datetime(2025, 8, 1, tzinfo=UTC)
    body = document(
        element(item("wamid.S.P", old, "SAIR", proven), thread=proven, order=1),
        element(item("wamid.S.M", old, "SAIR", manual), thread=manual, order=2),
        element(item("wamid.S.Q", old, "SAIR", pending), thread=pending, order=3),
        element(item("wamid.S.T", old, "Oi", technical), thread=technical, order=4),
        element(item("wamid.S.C", old, "Oi", clean), thread=clean, order=5),
    )
    result = await runner(engine, settings).apply_file(body)

    candidates = result.report["opt_out_candidates"]
    assert candidates == {
        "pending": 1,
        "confirmed_by_person": 0,
        "dismissed_by_person": 0,
        "auto_already_suppressed": 2,  # o comprovado E o manual: nenhum dos dois vira "opt-out confirmado"
        "auto_direction_out": 0,
    }
    blocks = result.report["contacts"]["blocks"]
    assert blocks == {
        "opt_out_proven": 1,
        "marketing_opt_out": 0,
        "opt_out_declared": 0,
        "history_candidate_pending": 1,
        "blocked_manual": 1,
        "blocked_technical": 1,
        "not_blocked": 1,
        "history_request_unproven": 2,  # o manual (só bloqueado) e o pendente
    }
    manual_candidate = (
        await db_session.scalars(
            select(SuppressionCandidate)
            .join(Contact, Contact.id == SuppressionCandidate.contact_id)
            .where(Contact.phone_e164 == manual)
        )
    ).one()
    assert manual_candidate.auto_resolution is CandidateAutoResolution.ALREADY_SUPPRESSED
    assert "(manual)" in (manual_candidate.reason or "")


# ---------------- o script: guarda do banco ----------------


async def test_script_applies_only_to_the_confirmed_disposable_database(
    db_session: AsyncSession, settings: Settings, tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    assert settings.test_database_url is not None
    url = settings.test_database_url.get_secret_value()
    name = make_url(url).database or ""
    body, expected = generate(SMALL)
    path = tmp_path / "historico.json"
    path.write_bytes(body)

    verify = import_history.parse_args(["--file", str(path)])
    assert await import_history.run(settings, verify) == 0
    assert await count(db_session, HistoryImport) == 0  # verificação: nada gravado
    capsys.readouterr()

    wrong = import_history.parse_args(
        [
            "--file",
            str(path),
            "--apply",
            "--database-url",
            url,
            "--confirm-database",
            "disparador_it_000000000000_test",
        ]
    )
    assert await import_history.run(settings, wrong) == 2
    assert await count(db_session, HistoryImport) == 0

    apply = import_history.parse_args(
        [
            "--file",
            str(path),
            "--apply",
            "--database-url",
            url,
            "--confirm-database",
            name,
            "--batch-size",
            "5",
        ]
    )
    assert await import_history.run(settings, apply) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["outcome"] == "applied" and output["technical"]["verification"]["consistent"]
    assert output["technical"]["messages"]["new"] == expected.distinct_messages
    printed = json.dumps(output)
    assert "wamid." not in printed and thread_phone(0) not in printed and "SAIR" not in printed

    report = import_history.parse_args(
        ["--report", str(output["import_id"]), "--database-url", url, "--confirm-database", name]
    )
    assert await import_history.run(settings, report) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "applied"


async def test_script_refuses_an_unmarked_or_protected_database(
    db_session: AsyncSession, settings: Settings, tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    assert settings.test_database_url is not None
    url = make_url(settings.test_database_url.get_secret_value())
    path = tmp_path / "historico.json"
    path.write_bytes(generate(SMALL)[0])
    # `postgres` existe no servidor, mas é protegido e não tem marcador: recusa antes de qualquer gravação.
    for target in ("postgres", "disparador"):
        args = import_history.parse_args(
            [
                "--file",
                str(path),
                "--apply",
                "--database-url",
                url.set(database=target).render_as_string(hide_password=False),
                "--confirm-database",
                target,
            ]
        )
        assert await import_history.run(settings, args) == 2
        assert "Recusado" in capsys.readouterr().err
    assert await count(db_session, HistoryImport) == 0
