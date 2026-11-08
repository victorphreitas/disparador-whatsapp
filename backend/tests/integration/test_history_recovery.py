"""M8.7: recuperação e concorrência da importação, comparadas com uma execução SEM interrupção.

Cada cenário roda duas vezes no mesmo banco temporário (limpo entre as duas): a referência e a execução com
falha + retomada. A impressão digital do estado (scripts/history_rehearsal.fingerprint: mensagens, mídia,
candidatos, supressões, conversas, contatos) precisa ser idêntica. Ao vivo concorrente: o mesmo EFEITO
(só o rastro de candidatos fechados automaticamente pode variar com a ordem de chegada).
"""

import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.services import history_apply
from app.services.history_import_runner import ImportRunner, RunResult
from scripts.history_rehearsal import fingerprint, plan_live
from scripts.synthetic_history import Spec, generate
from tests.conftest import truncate_all
from tests.integration.test_app_sync_and_echoes import echo
from tests.integration.test_event_processor import processor, reply_env, run_all, store
from tests.integration.test_history_import_runner import document, element, item

SPEC = Spec(
    threads=12,
    messages=9,
    chunk_size=10,
    seed=21,
    media_rate=0.2,
    bad_timestamps=3,
    duplicate_chunks=2,
    repeats=5,
)
NOW = datetime.now(UTC)


@pytest.fixture
def settings(test_settings: Settings) -> Settings:
    return test_settings.model_copy(
        update={"wa_provider": "mock", "mock_emit_webhooks": False, "event_processor_enabled": True}
    )


@pytest.fixture
def sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_sessionmaker(engine)


class Crash(BaseException):
    """Queda do processo: nenhum except do runner trata."""


async def deliver(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    envelopes: list[dict[str, Any]],
    tag: int,
) -> None:
    for n, envelope in enumerate(envelopes):
        await store(sessionmaker, envelope, variant=tag * 1000 + n + 1)
    await run_all(processor(sessionmaker, settings))


async def scenario(
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    body: bytes,
    run: Callable[[], Awaitable[RunResult]],
) -> tuple[RunResult, dict[str, Any]]:
    """Banco limpo + o mesmo estado ao vivo antes; a importação `run`; os webhooks "do meio" depois."""
    await truncate_all(engine)
    plan = plan_live(body, now=NOW)
    await deliver(sessionmaker, settings, plan.before, 1)
    result = await run()
    await deliver(sessionmaker, settings, plan.during, 2)
    return result, await fingerprint(engine)


def runner(engine: AsyncEngine, settings: Settings, **kwargs: Any) -> ImportRunner:
    return ImportRunner(engine, settings, batch_size=kwargs.pop("batch_size", 7), **kwargs)


async def resume_until_applied(engine: AsyncEngine, settings: Settings, import_id: int) -> RunResult:
    result = await runner(engine, settings).resume(import_id)
    assert result.outcome == "applied", result
    assert result.report["technical"]["verification"]["consistent"]
    return result


async def reference(
    engine: AsyncEngine, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, body: bytes
) -> dict[str, Any]:
    result, state = await scenario(
        engine, sessionmaker, settings, body, lambda: runner(engine, settings).apply_file(body)
    )
    assert result.outcome == "applied" and result.report["technical"]["complete"]
    return state


# ---------------- falhas em cada etapa ----------------


@pytest.mark.parametrize("where", ["persistence", "chunk_application", "checkpoint_update"])
async def test_failure_at_each_stage_then_resume_equals_an_uninterrupted_run(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    where: str,
) -> None:
    body, _ = generate(SPEC)
    expected = await reference(engine, sessionmaker, settings, body)

    calls = {"n": 0}
    original_apply, original_checkpoint = history_apply.apply_history, history_apply.checkpoint

    async def failing_apply(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 30:  # no MEIO de um lote: itens já projetados no lote aberto são desfeitos
            raise RuntimeError("falha simulada na persistência")
        return await original_apply(*args, **kwargs)

    async def failing_checkpoint(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 4:  # projeções feitas, checkpoint não gravado
            raise RuntimeError("falha simulada no checkpoint")
        return await original_checkpoint(*args, **kwargs)

    async def crash_mid_chunk(stage: str, batch: int) -> None:
        if stage == "after_batch" and batch == 5:
            raise Crash

    async def run() -> RunResult:
        if where == "persistence":
            monkeypatch.setattr(history_apply, "apply_history", failing_apply)
        elif where == "checkpoint_update":
            monkeypatch.setattr(history_apply, "checkpoint", failing_checkpoint)
        try:
            if where == "chunk_application":
                with pytest.raises(Crash):  # queda do processo: a importação fica `applying`
                    await runner(engine, settings, fault=crash_mid_chunk).apply_file(body)
                return await runner(engine, settings).apply_file(body)  # rodar de novo retoma
            failed = await runner(engine, settings).apply_file(body)
            assert failed.outcome == "failed" and failed.import_id is not None
        finally:
            monkeypatch.undo()
        return await resume_until_applied(engine, settings, failed.import_id)

    result, state = await scenario(engine, sessionmaker, settings, body, run)
    assert result.outcome == "applied" and result.report["technical"]["complete"]
    assert state == expected


async def test_repeated_failures_and_reprocessing_converge(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """Várias quedas seguidas, a retomada repetida depois de aplicada e um segundo arquivo com o mesmo
    conteúdo (outros bytes) que também cai no meio: nada duplica, nada se perde."""
    body, expected_file = generate(SPEC)
    expected = await reference(engine, sessionmaker, settings, body)
    other_bytes = json.dumps(json.loads(body), indent=1).encode()

    async def run() -> RunResult:
        import_id = None
        for crash_at in (2, 4, 6):

            async def crash(stage: str, batch: int, at: int = crash_at) -> None:
                if stage == "between_batches" and batch == at:
                    raise Crash

            with pytest.raises(Crash):
                await runner(engine, settings, fault=crash).apply_file(body)
        result = await runner(engine, settings).apply_file(body)
        import_id = result.import_id
        assert result.outcome == "applied" and import_id is not None
        assert (await runner(engine, settings).resume(import_id)).outcome == "already_applied"

        async def crash_once(stage: str, batch: int) -> None:
            if stage == "after_batch" and batch == 3:
                raise Crash

        with pytest.raises(Crash):
            await runner(engine, settings, fault=crash_once).apply_file(other_bytes)
        second = await runner(engine, settings).apply_file(other_bytes)
        assert second.outcome == "applied" and second.import_id != import_id
        assert second.report["technical"]["messages"]["new"] == 0
        return result

    result, state = await scenario(engine, sessionmaker, settings, body, run)
    assert (
        result.report["technical"]["messages"]["new"] < expected_file.distinct_messages
    )  # parte já era ao vivo
    assert state == expected


# ---------------- concorrência ----------------


async def test_live_webhooks_processed_concurrently_have_the_same_effect(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    body, _ = generate(SPEC)
    expected = await reference(engine, sessionmaker, settings, body)

    await truncate_all(engine)
    plan = plan_live(body, now=NOW)
    await deliver(sessionmaker, settings, plan.before, 1)
    for n, envelope in enumerate(plan.during):
        await store(sessionmaker, envelope, variant=2000 + n + 1)

    async def slow(stage: str, _batch: int) -> None:
        if stage == "between_batches":
            await asyncio.sleep(0.01)  # deixa os processadores intercalarem com os lotes

    results = await asyncio.gather(
        runner(engine, settings, fault=slow).apply_file(body),
        run_all(processor(sessionmaker, settings)),
        run_all(processor(sessionmaker, settings)),
    )
    imported = results[0]
    assert isinstance(imported, RunResult) and imported.outcome == "applied"
    assert imported.report["technical"]["verification"]["consistent"]
    await run_all(processor(sessionmaker, settings))
    state = await fingerprint(engine)
    for key in expected:
        if key != "candidates_auto_resolved":
            assert state[key] == expected[key], key


@pytest.mark.parametrize("case", ["unknown_direction_and_echo", "contact_opt_out_live"])
async def test_arrival_order_never_changes_the_commercial_effect(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    case: str,
) -> None:
    """Histórico antes ou depois do ao vivo, para um pedido de saída: mesma mensagem, mesma supressão,
    nenhum candidato pendente. A única diferença admitida: com o histórico primeiro, o candidato existiu e foi
    fechado sozinho com a prova do ao vivo (rastro de auditoria)."""
    phone, at = "5521993100001", NOW - timedelta(days=20)
    if case == "unknown_direction_and_echo":
        history, live = item("wamid.O.1", at, "SAIR"), echo("wamid.O.1", at=at, to=phone, body="SAIR")
    else:
        history = item("wamid.O.1", at, "SAIR", sender=phone)
        live = reply_env("wamid.O.1", at, wa_id=phone, body="SAIR")
    body = document(element(history, thread=phone))
    states = []
    for history_first in (True, False):
        await truncate_all(engine)
        if history_first:
            await runner(engine, settings).apply_file(body)
        await deliver(sessionmaker, settings, [live], 1)
        if not history_first:
            await runner(engine, settings).apply_file(body)
        states.append(await fingerprint(engine))
    first, second = states
    for key in ("messages", "suppressions", "candidates_pending", "candidates_by_person", "conversations"):
        assert first[key] == second[key], key
    assert first["candidates_pending"]["rows"] == 0
    assert (first["candidates_auto_resolved"]["rows"], second["candidates_auto_resolved"]["rows"]) == (1, 0)
