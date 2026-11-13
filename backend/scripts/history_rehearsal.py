"""M8.7: ensaio de volume, interrupção, concorrência e reconciliação do histórico. SÓ bancos temporários.

Uso, dentro de backend/:
    python -m scripts.history_rehearsal --workdir DIR [--threads 2000] [--messages 52] [--interrupt-at 0.4]

O que faz (tudo fictício, nenhuma chamada externa, nenhum envio):
1. gera um arquivo canônico sintético grande (scripts/synthetic_history): mensagens do contato e do negócio,
   direção desconhecida, pedidos de saída, mídia referenciada e indisponível, chunks repetidos e fora de
   ordem, mensagens repetidas, horários ilegíveis e no futuro;
2. cria TRÊS bancos temporários (`disparador_it_<hex>_test`, com o marcador do scripts/test_db), migra cada
   um até o head e semeia o MESMO estado ao vivo: supressões, mensagens recebidas e echoes do app com o
   mesmo wamid de itens do histórico, echoes duplicados;
3. banco A (referência): importa sem interrupção (o script real `scripts.import_history`, num subprocesso,
   medindo tempo e pico de memória), DEPOIS processa os webhooks "do meio" (echoes e respostas que chegam
   durante a importação);
4. bancos B e C: importam e são MORTOS com SIGKILL no meio (queda real do processo, no meio da persistência);
   retomam com `--resume`, medindo o tempo até o primeiro checkpoint novo e o total; reexecutam o arquivo e a
   retomada (reprocessamento de importação já aplicada). Em B os webhooks "do meio" vêm depois, como em A; em
   C, DOIS processadores de webhook rodam AO MESMO TEMPO que a importação;
5. compara pela impressão digital do estado (mensagens, mídia, candidatos, supressões, conversas, contatos):
   B tem de ser IDÊNTICO a A; C tem de ter o mesmo efeito (só o rastro de candidatos fechados
   automaticamente pode variar com a ordem); confere o relatório técnico e a reconciliação por conversa
   (HS5) e mede o tamanho no banco;
6. apaga os bancos (mesmo em falha) e imprime um JSON SEM telefone, wamid, texto ou nome.

Guarda: os bancos são criados e apagados pelas funções do scripts/test_db (nome + marcador conferidos no
servidor); o importador recusa qualquer banco que não seja descartável. O backend/.env não é alterado nem
impresso: dele só se usa o servidor da TEST_DATABASE_URL, como no `make test`.
"""

import argparse
import asyncio
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from alembic import command
from app.core.config import BACKEND_DIR, Settings
from app.core.db import create_engine, create_sessionmaker
from app.models import WebhookEvent, WebhookRawBody
from app.models.enums import Provider, SuppressionReason, SuppressionSource
from app.providers.mock import MOCK_DISPLAY_NUMBER, MOCK_PHONE_NUMBER_ID, meta_envelope
from app.services.contacts import add_suppression
from app.services.history_import_runner import import_report
from app.services.history_reconciliation import conversation_reconciliation
from app.webhooks.processor import EventProcessor
from scripts import test_db
from scripts.synthetic_history import Spec, generate

ENVELOPE_SIZE = 10  # mensagens por envelope de webhook semeado


# ---------------- seleção do estado ao vivo (determinística, a partir do arquivo) ----------------


@dataclass
class LivePlan:
    suppressed: list[str] = field(default_factory=list)
    before: list[dict[str, Any]] = field(default_factory=list)  # envelopes processados antes da importação
    during: list[dict[str, Any]] = field(default_factory=list)  # chegam enquanto a importação roda
    counts: dict[str, int] = field(default_factory=dict)


def _ts(value: datetime) -> str:
    return str(int(value.timestamp()))


def _inbound(items: list[dict[str, Any]]) -> dict[str, Any]:
    contacts = [{"profile": {"name": "Contato Sintético"}, "wa_id": item["from"]} for item in items]
    return meta_envelope({"contacts": contacts, "messages": items})


def _echo(items: list[dict[str, Any]]) -> dict[str, Any]:
    envelope = meta_envelope({"message_echoes": items})
    change = envelope["entry"][0]["changes"][0]
    change["field"] = "smb_message_echoes"
    change["value"]["metadata"]["phone_number_id"] = MOCK_PHONE_NUMBER_ID
    return envelope


def _chunked(items: list[dict[str, Any]], build: Any) -> list[dict[str, Any]]:
    return [build(items[i : i + ENVELOPE_SIZE]) for i in range(0, len(items), ENVELOPE_SIZE)]


def plan_live(body: bytes, *, now: datetime) -> LivePlan:
    """Escolhe, de forma determinística, quais itens do arquivo também aparecem ao vivo."""
    document = json.loads(body)
    from_contact: list[tuple[str, dict[str, Any]]] = []
    from_business: list[tuple[str, dict[str, Any]]] = []
    unknown: list[tuple[str, dict[str, Any]]] = []
    seen: set[str] = set()
    for element in document["history"]:
        for thread in element["threads"]:
            for item in thread["messages"]:
                wamid = item.get("id")
                if not wamid or wamid in seen or not str(item.get("timestamp", "")).isdigit():
                    continue
                if int(item["timestamp"]) > now.timestamp():
                    continue
                seen.add(wamid)
                sender = item.get("from")
                bucket = (
                    from_business
                    if sender == MOCK_DISPLAY_NUMBER
                    else from_contact
                    if sender == thread["id"]
                    else unknown
                    if sender is None
                    else None
                )
                if bucket is not None and item.get("type") == "text":
                    bucket.append((thread["id"], item))

    def inbound_copy(phone: str, item: dict[str, Any]) -> dict[str, Any]:
        return {
            "from": phone,
            "id": item["id"],
            "timestamp": item["timestamp"],
            "type": "text",
            "text": item["text"],
        }

    def echo_copy(phone: str, item: dict[str, Any]) -> dict[str, Any]:
        return {
            "from": MOCK_DISPLAY_NUMBER,
            "to": phone,
            "id": item["id"],
            "timestamp": item["timestamp"],
            "type": "text",
            "text": item["text"],
        }

    plan = LivePlan()
    phones = sorted({phone for phone, _ in from_contact})
    plan.suppressed = phones[::50]  # 2% dos contatos já suprimidos antes da importação
    inbound_before = [inbound_copy(p, i) for p, i in from_contact[0:1000]]
    echo_before = [echo_copy(p, i) for p, i in from_business[0:1000]] + [
        echo_copy(p, i) for p, i in unknown[0:300]
    ]
    inbound_during = [inbound_copy(p, i) for p, i in from_contact[1000:1500]]
    echo_during = [echo_copy(p, i) for p, i in from_business[1000:1500]] + [
        echo_copy(p, i) for p, i in unknown[300:800]
    ]
    fresh = [
        {
            "from": phone,
            "id": f"wamid.SYNTH.LIVE.{n}",
            "timestamp": _ts(now - timedelta(hours=2) + timedelta(seconds=n)),
            "type": "text",
            "text": {"body": "Ainda tem?"},
        }
        for n, phone in enumerate(phones[:1000])
    ]
    plan.before = _chunked(inbound_before, _inbound) + _chunked(echo_before, _echo)
    plan.before += _chunked(echo_before[:100], _echo)  # reentrega idêntica (outros bytes)
    plan.during = (
        _chunked(inbound_during, _inbound) + _chunked(echo_during, _echo) + _chunked(fresh, _inbound)
    )
    plan.counts = {
        "suppressed_contacts": len(plan.suppressed),
        "live_inbound_same_wamid_before": len(inbound_before),
        "app_echo_same_wamid_before": len(echo_before),
        "app_echo_redelivered": 100,
        "live_inbound_same_wamid_during": len(inbound_during),
        "app_echo_same_wamid_during": len(echo_during),
        "live_inbound_new": len(fresh),
        "envelopes_before": len(plan.before),
        "envelopes_during": len(plan.during),
    }
    return plan


# ---------------- banco temporário ----------------


def _alembic(url: str) -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    config.attributes["configure_logger"] = False
    command.upgrade(config, "head")


async def _store(
    sessionmaker: async_sessionmaker[AsyncSession], envelopes: list[dict[str, Any]], tag: int
) -> None:
    async with sessionmaker() as session, session.begin():
        for n, payload in enumerate(envelopes):
            body = json.dumps(payload, indent=(tag + n) % 3 or None).encode() + f"\n{tag}:{n}".encode()
            digest = hashlib.sha256(body).hexdigest()
            event = WebhookEvent(body_sha256=digest, provider=Provider.MOCK, headers={}, payload=payload)
            session.add(event)
            await session.flush()
            session.add(
                WebhookRawBody(
                    webhook_event_id=event.id,
                    body=body,
                    sha256=digest,
                    expires_at=datetime.now(UTC) + timedelta(days=30),
                )
            )


async def _drain(processor: EventProcessor) -> int:
    total = 0
    while done := await processor.run_once():
        total += done
    return total


async def _seed(engine: AsyncEngine, settings: Settings, plan: LivePlan) -> None:
    sessionmaker = create_sessionmaker(engine)
    async with sessionmaker() as session, session.begin():
        for phone in plan.suppressed:
            await add_suppression(
                session,
                phone,
                reason=SuppressionReason.MANUAL,
                source=SuppressionSource.MANUAL,
                note="ensaio M8.7",
            )
    await _store(sessionmaker, plan.before, 1)
    await _drain(EventProcessor(sessionmaker, settings))


# ---------------- importação em subprocesso (o script real) ----------------


@dataclass
class ChildRun:
    seconds: float
    max_rss_mb: float
    returncode: int
    output: dict[str, Any] | None


def _import_command(url: str, name: str, *args: str) -> list[str]:
    return [
        sys.executable,
        "-m",
        "scripts.import_history",
        *args,
        "--database-url",
        url,
        "--confirm-database",
        name,
    ]


def _child_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "TEST_DATABASE_URL"}
    return env | {"WA_PROVIDER": "mock", "APP_ENV": "development", "LOG_LEVEL": "WARNING"}


async def _run_child(cmd: list[str], *, kill_when: Any = None) -> ChildRun:
    """Roda o importador e mede o PRÓPRIO filho (os.wait4). `kill_when`: corrotina que devolve quando matar.
    A saída vai para um arquivo, não para um pipe: um relatório grande nunca trava o filho."""
    with tempfile.TemporaryFile() as sink:
        started = time.perf_counter()
        proc = await asyncio.to_thread(
            subprocess.Popen, cmd, cwd=BACKEND_DIR, env=_child_env(), stdout=sink, stderr=subprocess.DEVNULL
        )
        waiter = asyncio.create_task(asyncio.to_thread(os.wait4, proc.pid, 0))
        if kill_when is not None:
            killer = asyncio.create_task(kill_when())
            done, _ = await asyncio.wait({waiter, killer}, return_when=asyncio.FIRST_COMPLETED)
            if killer in done and not waiter.done():
                os.kill(proc.pid, signal.SIGKILL)
            else:
                killer.cancel()
        _, status, usage = await waiter
        seconds = time.perf_counter() - started
        sink.seek(0)
        raw = sink.read()
    # Logs (structlog) também vão para a saída padrão: o relatório é o objeto que começa numa linha "{".
    start = 0 if raw.startswith(b"{\n") else raw.rfind(b"\n{\n") + 1
    try:
        output = json.loads(raw[start:]) if start or raw.startswith(b"{\n") else None
    except json.JSONDecodeError:
        output = None
    return ChildRun(seconds, usage.ru_maxrss / 1024, os.waitstatus_to_exitcode(status), output)


async def _processed_items(engine: AsyncEngine) -> int:
    async with engine.connect() as conn:
        return int(
            (await conn.scalar(text("SELECT coalesce(sum(item_offset), 0) FROM history_import_chunks"))) or 0
        )


# ---------------- impressão digital e tamanho ----------------

FINGERPRINT_QUERIES = {
    "messages": """
        SELECT m.wamid, c.phone_e164, m.direction, m.origin, m.type, coalesce(m.body, ''), m.status,
               coalesce(m.history_status, ''), m.needs_review, coalesce(m.review_reason, ''),
               coalesce(m.wa_timestamp::text, ''), coalesce(mm.availability, ''), coalesce(mm.reason, ''),
               coalesce(mm.media_id, ''), m.campaign_recipient_id IS NULL
        FROM messages m JOIN contacts c ON c.id = m.contact_id
        LEFT JOIN message_media mm ON mm.message_id = m.id ORDER BY 1""",
    # Candidatos em três grupos: a fila (pendentes), decisões de pessoa e fechamentos automáticos com prova.
    "candidates_pending": """
        SELECT coalesce(m.wamid, ''), c.phone_e164 FROM suppression_candidates sc
        JOIN contacts c ON c.id = sc.contact_id LEFT JOIN messages m ON m.id = sc.message_id
        WHERE sc.status = 'pending' ORDER BY 1, 2""",
    "candidates_by_person": """
        SELECT coalesce(m.wamid, ''), c.phone_e164, sc.status FROM suppression_candidates sc
        JOIN contacts c ON c.id = sc.contact_id LEFT JOIN messages m ON m.id = sc.message_id
        WHERE sc.status <> 'pending' AND sc.auto_resolution IS NULL ORDER BY 1, 2""",
    "candidates_auto_resolved": """
        SELECT coalesce(m.wamid, ''), c.phone_e164, sc.status, sc.auto_resolution
        FROM suppression_candidates sc JOIN contacts c ON c.id = sc.contact_id
        LEFT JOIN messages m ON m.id = sc.message_id WHERE sc.auto_resolution IS NOT NULL ORDER BY 1, 2""",
    "suppressions": "SELECT phone_e164, reason, source FROM suppressions ORDER BY 1, 2",
    "conversations": """
        SELECT c.phone_e164, coalesce(cv.last_message_at::text, ''), coalesce(cv.last_inbound_at::text, '')
        FROM conversations cv JOIN contacts c ON c.id = cv.contact_id ORDER BY 1""",
    "contacts": "SELECT phone_e164, opt_in_status FROM contacts ORDER BY 1",
}
SIZE_TABLES = (
    "messages",
    "wa_events",
    "message_media",
    "history_import_raw",
    "history_import_chunks",
    "suppression_candidates",
    "contacts",
    "conversations",
    "audit_logs",
    "webhook_events",
    "webhook_raw_bodies",
)


async def fingerprint(engine: AsyncEngine) -> dict[str, Any]:
    result: dict[str, Any] = {}
    async with engine.connect() as conn:
        for name, sql in FINGERPRINT_QUERIES.items():
            digest = hashlib.sha256()
            rows = 0
            for row in (await conn.execute(text(sql))).all():
                digest.update(json.dumps([str(v) for v in row]).encode())
                rows += 1
            result[name] = {"rows": rows, "sha256": digest.hexdigest()}
    return result


async def sizes(engine: AsyncEngine) -> dict[str, float]:
    async with engine.connect() as conn:
        out = {
            "database_mb": (await conn.scalar(text("SELECT pg_database_size(current_database())"))) / 2**20
        }
        for table in SIZE_TABLES:
            value = await conn.scalar(text("SELECT pg_total_relation_size(:t)"), {"t": table})
            out[f"{table}_mb"] = (value or 0) / 2**20
    return {k: round(v, 1) for k, v in out.items()}


# ---------------- execução ----------------


async def _rehearse(args: argparse.Namespace) -> dict[str, Any]:
    spec = Spec(
        threads=args.threads,
        messages=args.messages,
        chunk_size=args.chunk_size,
        seed=args.seed,
        media_rate=0.08,
        bad_timestamps=40,
        duplicate_chunks=3,
        repeats=200,
    )
    started = time.perf_counter()
    body, expected = generate(spec)
    path = args.workdir / "historico_sintetico.json"
    path.write_bytes(body)
    now = datetime.now(UTC)
    plan = plan_live(body, now=now)
    report: dict[str, Any] = {
        "file": {
            "bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
            "generate_seconds": round(time.perf_counter() - started, 1),
            "expected": expected.__dict__,
        },
        "live": plan.counts,
    }
    base = test_db._base_url()
    names = [test_db.new_database_name() for _ in range(3)]
    engines: list[AsyncEngine] = []
    try:
        for name in names:
            await test_db._create(base, name)
        urls = [base.set(database=n).render_as_string(hide_password=False) for n in names]
        settings = Settings().model_copy(
            update={
                "wa_provider": "mock",
                "mock_emit_webhooks": False,
                "event_processor_enabled": True,
                "event_processor_include_history": True,  # o ensaio projeta o histórico
                "database_url": SecretStr(urls[0]),
            }
        )
        for url in urls:
            await asyncio.to_thread(_alembic, url)
            engines.append(create_engine(url))
        for engine in engines:
            await _seed(engine, settings, plan)
        report["a_reference"] = await _reference(engines[0], urls[0], names[0], path, settings, plan, args)
        report["b_interrupted_same_order"] = await _interrupted(
            engines[1], urls[1], names[1], path, settings, plan, args, concurrent=False
        )
        report["c_interrupted_concurrent"] = await _interrupted(
            engines[2], urls[2], names[2], path, settings, plan, args, concurrent=True
        )
        fa, fb, fc = [await fingerprint(engine) for engine in engines]
        # B: mesma ordem de chegada → estado IDÊNTICO. C: ao vivo concorrente → mesmo efeito (mensagens,
        # supressões, fila de candidatos, decisões); só o rastro de candidatos fechados sozinhos pode variar.
        effective = [key for key in fa if key != "candidates_auto_resolved"]
        report["equivalence"] = {
            "b_identical_to_a": fa == fb,
            "c_effectively_equal_to_a": all(fa[key] == fc[key] for key in effective),
            "auto_resolved_candidates": {
                "a": fa["candidates_auto_resolved"]["rows"],
                "c": fc["candidates_auto_resolved"]["rows"],
            },
            "tables": {
                key: {"rows": fa[key]["rows"], "b_equal": fa[key] == fb[key], "c_equal": fa[key] == fc[key]}
                for key in fa
            },
        }
        report["integrity"] = await _integrity(engines[0], expected, plan)
        report["db_size"] = await sizes(engines[0])
        report["total_seconds"] = round(time.perf_counter() - started, 1)
        return report
    finally:
        for engine in engines:
            await engine.dispose()
        for name in names:
            await test_db._drop(base, name)
        report["databases_dropped"] = len(names)


async def _reference(
    engine: AsyncEngine,
    url: str,
    name: str,
    path: Path,
    settings: Settings,
    plan: LivePlan,
    args: argparse.Namespace,
) -> dict[str, Any]:
    run = await _run_child(
        _import_command(url, name, "--file", str(path), "--apply", "--batch-size", str(args.batch_size))
    )
    assert run.output is not None and run.returncode == 0, run
    received = run.output["technical"]["messages"]["received"]
    sessionmaker = create_sessionmaker(engine)
    await _store(sessionmaker, plan.during, 2)
    live_started = time.perf_counter()
    await _drain(EventProcessor(sessionmaker, settings))
    return {
        "import_seconds": round(run.seconds, 1),
        "messages_per_second": round(received / run.seconds, 1),
        "peak_rss_mb": round(run.max_rss_mb, 1),
        "batches": run.output["batches"],
        "live_after_seconds": round(time.perf_counter() - live_started, 1),
        "import_id": run.output["import_id"],
    }


async def _interrupted(
    engine: AsyncEngine,
    url: str,
    name: str,
    path: Path,
    settings: Settings,
    plan: LivePlan,
    args: argparse.Namespace,
    *,
    concurrent: bool,
) -> dict[str, Any]:
    sessionmaker = create_sessionmaker(engine)
    if concurrent:
        await _store(sessionmaker, plan.during, 2)
    expected_items = args.threads * args.messages
    threshold = int(expected_items * args.interrupt_at)
    stop_live = asyncio.Event()
    live_counts = [0, 0]

    async def live_worker(slot: int) -> None:
        processor = EventProcessor(sessionmaker, settings)
        while True:
            done = await processor.run_once()
            live_counts[slot] += done
            if not done:
                if stop_live.is_set():
                    return
                await asyncio.sleep(0.05)

    async def at_threshold() -> None:
        while await _processed_items(engine) < threshold:  # noqa: ASYNC110 - estado no banco, sem evento
            await asyncio.sleep(0.2)

    workers = [asyncio.create_task(live_worker(n)) for n in (0, 1)] if concurrent else []
    first = await _run_child(
        _import_command(url, name, "--file", str(path), "--apply", "--batch-size", str(args.batch_size)),
        kill_when=at_threshold,
    )
    at_kill = await _processed_items(engine)
    async with engine.connect() as conn:
        import_id, status = (await conn.execute(text("SELECT id, status FROM history_imports"))).one()

    resume_started = time.perf_counter()
    first_checkpoint: list[float] = []

    async def watch_checkpoint() -> None:
        while await _processed_items(engine) <= at_kill:  # noqa: ASYNC110 - estado no banco, sem evento
            await asyncio.sleep(0.05)
        first_checkpoint.append(time.perf_counter() - resume_started)

    watcher = asyncio.create_task(watch_checkpoint())
    resumed = await _run_child(
        _import_command(url, name, "--resume", str(import_id), "--batch-size", str(args.batch_size))
    )
    await asyncio.wait_for(watcher, timeout=5)
    stop_live.set()
    await asyncio.gather(*workers)
    assert resumed.output is not None and resumed.returncode == 0, resumed
    if not concurrent:  # a mesma ordem da referência: os webhooks "do meio" só depois da importação
        await _store(sessionmaker, plan.during, 2)
        await _drain(EventProcessor(sessionmaker, settings))
    again_file = await _run_child(_import_command(url, name, "--file", str(path), "--apply"))
    again_resume = await _run_child(_import_command(url, name, "--resume", str(import_id)))
    return {
        "killed": first.returncode == -signal.SIGKILL,
        "killed_after_seconds": round(first.seconds, 1),
        "items_committed_at_kill": at_kill,
        "status_after_kill": status,
        "resume_first_checkpoint_seconds": round(first_checkpoint[0], 2) if first_checkpoint else None,
        "resume_total_seconds": round(resumed.seconds, 1),
        "resume_peak_rss_mb": round(resumed.max_rss_mb, 1),
        "live_envelopes_processed_concurrently": live_counts,
        "reprocess_same_file": (again_file.output or {}).get("outcome"),
        "reprocess_resume": (again_resume.output or {}).get("outcome"),
        "consistent_after_resume": resumed.output["technical"]["verification"]["consistent"],
    }


async def _integrity(engine: AsyncEngine, expected: Any, plan: LivePlan) -> dict[str, Any]:
    sessionmaker = create_sessionmaker(engine)
    async with sessionmaker() as session:
        import_id = int((await session.execute(text("SELECT id FROM history_imports"))).scalar_one())
        technical = (await import_report(session, import_id))["technical"]
        started = time.perf_counter()
        reconciliation = await conversation_reconciliation(session, import_id)
        seconds = time.perf_counter() - started
        counts = (
            await session.execute(
                text(
                    "SELECT count(*), count(DISTINCT wamid), "
                    "count(*) FILTER (WHERE wamid LIKE 'wamid.SYNTH.LIVE.%') FROM messages"
                )
            )
        ).one()
    summary = reconciliation["summary"]
    distinct = expected.distinct_messages
    return {
        "report_consistent": technical["verification"]["consistent"],
        "report_messages": technical["messages"],
        "messages_rows": counts[0],
        "messages_distinct_wamids": counts[1],
        "expected_rows": distinct + plan.counts["live_inbound_new"],
        "no_loss_no_duplicate": counts[0] == counts[1] == distinct + plan.counts["live_inbound_new"],
        "reconciliation_seconds": round(seconds, 1),
        "reconciliation": summary,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ensaio M8.7 do histórico em bancos temporários.")
    parser.add_argument("--workdir", type=Path, required=True, help="Pasta para o arquivo sintético")
    parser.add_argument("--threads", type=int, default=2000)
    parser.add_argument("--messages", type=int, default=52)
    parser.add_argument("--chunk-size", type=int, default=1000)
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=87)
    parser.add_argument("--interrupt-at", type=float, default=0.4, help="Fração processada ao matar o import")
    parser.add_argument("--out", type=Path, help="Grava o JSON do resultado também neste arquivo")
    args = parser.parse_args(argv)
    args.workdir.mkdir(parents=True, exist_ok=True)
    result = asyncio.run(_rehearse(args))
    payload = json.dumps(result, ensure_ascii=False, indent=2, default=str)
    if args.out:
        args.out.write_text(payload)
    print(payload)
    equivalence = result.get("equivalence", {})
    ok = (
        equivalence.get("b_identical_to_a")
        and equivalence.get("c_effectively_equal_to_a")
        and result["integrity"]["no_loss_no_duplicate"]
    )
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
