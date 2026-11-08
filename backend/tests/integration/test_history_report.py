"""M8.4: relatório (completude técnica × do provedor) e consulta administrativa dos eventos históricos.

Banco temporário; arquivos e envelopes sintéticos, números e textos fictícios.
"""

import json
from collections import Counter
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import AuditLog, HistoryImport, Message
from app.models.enums import HistoryProviderStatus, UserRole
from app.services.history_import_runner import ImportRunner, import_report
from scripts.synthetic_history import Spec, generate, thread_phone
from tests.conftest import MakeUser, auth_headers
from tests.integration.test_event_processor import LATER, processor, reply_env, run_all, store
from tests.integration.test_history_import_runner import document, element, item
from tests.integration.test_history_sync import PHONE, hmsg, meta_hist
from tests.integration.test_history_sync import element as webhook_element

SMALL = Spec(threads=6, messages=5, chunk_size=6, seed=4)


@pytest.fixture
def settings(test_settings: Settings) -> Settings:
    return test_settings.model_copy(
        update={"wa_provider": "mock", "mock_emit_webhooks": False, "event_processor_enabled": True}
    )


@pytest.fixture
def sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_sessionmaker(engine)


def runner(engine: AsyncEngine, settings: Settings, **kwargs: Any) -> ImportRunner:
    return ImportRunner(engine, settings, batch_size=kwargs.pop("batch_size", 4), **kwargs)


def partition_closes(technical: dict[str, Any]) -> bool:
    messages = technical["messages"]
    parts = ("new", "duplicate_live", "duplicate_import", "invalid", "unprocessed")
    return bool(sum(messages[key] for key in parts) == messages["received"])


# ---------------- 1. completude técnica ----------------


async def test_technical_report_closes_exactly_during_and_after_a_failure(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings
) -> None:
    body, expected = generate(SMALL)

    async def fault(name: str, batch: int) -> None:
        if name == "between_batches" and batch == 2:
            raise RuntimeError("falha simulada")

    failed = await runner(engine, settings, fault=fault).apply_file(body)
    assert failed.import_id is not None
    report = await runner(engine, settings).report(failed.import_id)
    technical = report["technical"]
    assert technical["state"] == "failed" and not technical["complete"]
    assert partition_closes(technical) and technical["messages"]["unprocessed"] > 0
    assert technical["verification"]["consistent"]  # parcial, mas o que foi gravado confere com as linhas
    assert technical["chunks"]["pending"] > 0 and technical["checkpoint"] is not None
    assert (
        technical["failures"]["count"] == 1 and technical["failures"]["history"][0]["code"] == "RuntimeError"
    )
    assert report["provider"]["final"] is False  # nada é declarado completo antes do fim

    done = await runner(engine, settings).resume(failed.import_id)
    technical = done.report["technical"]
    assert technical["complete"] and technical["checkpoint"] is None and partition_closes(technical)
    assert technical["messages"]["received"] == expected.items
    assert technical["failures"]["count"] == 1  # a retomada limpa error_code, mas a falha fica no histórico
    assert technical["of_new"]["direction_unknown"] == expected.unknown_direction
    # Pendentes de revisão = as linhas novas em revisão, contadas no banco.
    in_review = await db_session.scalar(
        select(func.count()).where(Message.history_import_id == failed.import_id, Message.needs_review)
    )
    assert technical["of_new"]["needs_review"] == in_review
    assert technical["of_new"]["needs_review"] >= technical["of_new"]["direction_unknown_now"]


async def test_reimport_and_live_duplicates_are_not_counted_twice(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    phone = thread_phone(1)
    await store(sessionmaker, reply_env("wamid.LIVE.R", LATER, wa_id=phone, body="Oi"))
    await run_all(processor(sessionmaker, settings))
    old = "1754000000"
    body = document(
        element(item("wamid.LIVE.R", old, sender=phone), item("wamid.N.1", old, sender=phone), thread=phone),
        element(item("wamid.N.1", old, sender=phone), item("nao-tem-id", "x"), thread=phone, order=2),
    )
    result = await runner(engine, settings).apply_file(body)
    messages = result.report["technical"]["messages"]
    assert (
        messages["new"],
        messages["duplicate_live"],
        messages["duplicate_import"],
        messages["invalid"],
    ) == (
        1,
        1,
        1,
        1,
    )
    assert partition_closes(result.report["technical"]) and messages["received"] == 4


# ---------------- 2. completude do provedor ----------------

META = {"phase": 0, "chunk_order": 1, "progress": 100}


@pytest.mark.parametrize(
    ("elements", "state", "content"),
    [
        ([], HistoryProviderStatus.UNKNOWN, "no_chunks"),
        ([{"metadata": META, "threads": []}], HistoryProviderStatus.COMPLETE, "no_messages"),
        (
            [{"metadata": META | {"progress": 40}, "threads": []}],
            HistoryProviderStatus.INCOMPLETE,
            "no_messages",
        ),
        (
            [{"errors": [{"code": 2593109, "title": "recusado"}]}],
            HistoryProviderStatus.DECLINED,
            "no_messages",
        ),
        (
            [{"errors": [{"code": 131000, "title": "indisponível"}]}],
            HistoryProviderStatus.UNAVAILABLE,
            "no_messages",
        ),
        (
            [
                {
                    "threads": [
                        {"id": "5521990000009", "messages": [{"id": "wamid.U.1", "timestamp": "1754000000"}]}
                    ]
                }
            ],
            HistoryProviderStatus.UNKNOWN,
            "messages",
        ),
    ],
)
async def test_end_of_script_is_not_provider_completeness(
    db_session: AsyncSession,
    engine: AsyncEngine,
    settings: Settings,
    elements: list[dict[str, Any]],
    state: HistoryProviderStatus,
    content: str,
) -> None:
    result = await runner(engine, settings).apply_file(document(*elements))
    assert result.outcome == "applied" and result.report["technical"]["complete"]  # o script terminou
    assert result.report["technical"]["content"] == content
    assert result.report["provider"]["state"] == state.value and result.report["provider"]["final"]
    imp = await db_session.get(HistoryImport, result.import_id)
    assert imp is not None and imp.provider_status is state  # gravado igual ao relatado


async def test_phases_orders_and_progress_are_evaluated(
    db_session: AsyncSession, engine: AsyncEngine, settings: Settings
) -> None:
    phone = thread_phone(3)

    def chunk(phase: int, order: int, progress: int, wamid: str) -> dict[str, Any]:
        return {
            "metadata": {"phase": phase, "chunk_order": order, "progress": progress},
            "threads": [{"id": phone, "messages": [item(wamid, "1754000000", sender=phone)]}],
        }

    body = document(chunk(0, 1, 20, "wamid.P.1"), chunk(0, 3, 50, "wamid.P.3"), chunk(2, 1, 100, "wamid.P.9"))
    provider = (await runner(engine, settings).apply_file(body)).report["provider"]
    assert provider["state"] == "complete" and provider["progress_max"] == 100
    assert provider["phases"]["0"]["chunk_orders"] == [1, 3] and provider["phases"]["0"][
        "gaps_suspected"
    ] == [2]
    assert provider["phases_without_chunks"] == [1]  # fase 1 sem chunk: informação, não perda
    assert provider["alerts"] == ["chunk_order_gap_suspected"]


async def test_webhook_import_report_is_provisional_and_consistent(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await store(
        sessionmaker,
        meta_hist(webhook_element(hmsg("wamid.W.1", "Oi"), hmsg("wamid.W.2", "?", sender=None), progress=60)),
    )
    await run_all(processor(sessionmaker, settings))
    imp = (await db_session.scalars(select(HistoryImport))).one()
    report = await import_report(db_session, imp.id)
    assert report["source"] == "webhook" and report["technical"]["state"] == "in_progress"
    assert report["technical"]["verification"]["consistent"]  # eventos casados pelo envelope + SHA do chunk
    assert report["technical"]["messages"]["new"] == 2
    assert report["provider"] | {"phases": None} == report["provider"] | {
        "state": "incomplete",
        "final": False,
        "phases": None,
    }


# ---------------- 4. consulta administrativa ----------------


async def test_admin_history_endpoints_expose_no_personal_data(
    client: AsyncClient,
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    test_settings: Settings,
    make_user: MakeUser,
) -> None:
    live = await store(sessionmaker, reply_env("wamid.LIVE.A", LATER, wa_id=PHONE, body="Quero comprar"))
    synced = await store(sessionmaker, meta_hist(webhook_element(hmsg("wamid.W.9", "Mensagem antiga"))))
    await run_all(processor(sessionmaker, settings))
    body, _ = generate(Spec(threads=3, messages=4, chunk_size=5, seed=8))
    file_result = await runner(engine, settings).apply_file(body)
    assert file_result.import_id is not None

    admin = await make_user(UserRole.ADMIN)
    analyst = await make_user(UserRole.ANALYST)
    headers = auth_headers(admin, test_settings)
    assert (
        await client.get("/admin/history-imports", headers=auth_headers(analyst, test_settings))
    ).status_code == 403
    assert (await client.get("/admin/history-imports/999999", headers=headers)).status_code == 404

    listed = (await client.get("/admin/history-imports", headers=headers)).json()
    assert {(row["source"], row["status"]) for row in listed} == {
        ("webhook", "received"),
        ("synthetic_file", "applied"),
    }

    detail = await client.get(f"/admin/history-imports/{file_result.import_id}", headers=headers)
    assert detail.status_code == 200 and detail.json()["technical"]["complete"]

    events = (
        await client.get(f"/admin/history-imports/{file_result.import_id}/events", headers=headers)
    ).json()
    assert events and {event["origin"] for event in events} == {"history_file"}
    assert all(event["webhook_event_id"] is None and event["chunk_id"] for event in events)
    refs = [event["wamid_ref"] for event in events if event["wamid_ref"]]
    assert refs and all(ref.startswith("h:") and len(ref) == 14 for ref in refs)
    new_only = (
        await client.get(
            f"/admin/history-imports/{file_result.import_id}/events?category=new", headers=headers
        )
    ).json()
    assert new_only and all(event["category"] == "new" and event["message_id"] for event in new_only)
    assert (
        await client.get(
            f"/admin/history-imports/{file_result.import_id}/events?category=data", headers=headers
        )
    ).status_code == 422

    webhook_import = next(row["id"] for row in listed if row["source"] == "webhook")
    from_webhook = (
        await client.get(f"/admin/history-imports/{webhook_import}/events", headers=headers)
    ).json()
    assert [(event["origin"], event["webhook_event_id"]) for event in from_webhook] == [
        ("history_webhook", synced)
    ]

    # O webhook AO VIVO não aparece no histórico; na lista de webhooks, o de sincronização vem rotulado.
    webhooks = {
        row["id"]: row["carries_history"]
        for row in (await client.get("/admin/webhook-events?state=pending", headers=headers)).json()
    }
    processed = (await client.get(f"/admin/webhook-events/{synced}", headers=headers)).json()
    assert processed["carries_history"] is True
    assert (await client.get(f"/admin/webhook-events/{live}", headers=headers)).json()[
        "carries_history"
    ] is False
    assert all(value is False for value in webhooks.values())

    printed = json.dumps([listed, detail.json(), events, from_webhook])
    for secret in (
        "wamid.",
        PHONE,
        thread_phone(0),
        "Mensagem antiga",
        "SAIR",
        "Temos sim",
        '"message"',
        "body",
    ):
        assert secret not in printed, secret

    actions = Counter((await db_session.scalars(select(AuditLog.action))).all())
    assert actions["history_import.report_view"] == 1 and actions["history_import.events_view"] == 3
