"""M8.7 (HS5): reconciliação técnica por conversa. Banco temporário; tudo fictício.

Separa integridade técnica, completude informada pelo provedor e o que não pode ser comprovado. Nenhuma
conversa é declarada completa sem evidência.
"""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import AuditLog, HistoryImportRaw, Message
from app.models.enums import UserRole
from app.providers.mock import MOCK_DISPLAY_NUMBER
from app.services.history_import_runner import ImportRunner
from app.services.history_reconciliation import conversation_reconciliation
from tests.conftest import MakeUser, auth_headers
from tests.integration.test_app_sync_and_echoes import echo
from tests.integration.test_event_processor import processor, reply_env, run_all, store
from tests.integration.test_history_import_runner import document, element, item

A, B, C, D = "5521993000001", "5521993000002", "5521993000003", "5521993000004"
OLD = datetime.now(UTC) - timedelta(days=30)
LIVE_AT = datetime.now(UTC) - timedelta(days=1)


@pytest.fixture
def settings(test_settings: Settings) -> Settings:
    return test_settings.model_copy(
        update={"wa_provider": "mock", "mock_emit_webhooks": False, "event_processor_enabled": True}
    )


@pytest.fixture
def sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_sessionmaker(engine)


def at(minutes: int) -> datetime:
    return OLD + timedelta(minutes=minutes)


def file_body(*, progress: int = 100) -> bytes:
    """A: sobrepõe o ao vivo (mesmo wamid) — a única que pode ter evidência suficiente.
    B: só histórico, sem sobreposição. C: direção desconhecida, mídia sem conteúdo, item inválido e repetido.
    D: o echo do app e o histórico têm o mesmo wamid."""
    return document(
        element(
            item("wamid.R.A1", at(1), sender=A),
            item("wamid.R.A2", at(2), "Temos sim", sender=MOCK_DISPLAY_NUMBER),
            item("wamid.R.ALIVE", LIVE_AT, sender=A),
            thread=A,
            order=1,
            progress=progress // 2,
        ),
        element(item("wamid.R.B1", at(3), sender=B), thread=B, order=2, progress=progress * 3 // 4),
        element(
            item("wamid.R.C1", at(4)),  # sem `from`: direção desconhecida (o placeholder também)
            {"id": "wamid.R.C2", "timestamp": str(int(at(5).timestamp())), "type": "media_placeholder"},
            item("wamid.R.C1", at(4)),  # repetida no arquivo
            {"id": "wamid.R.C3", "type": "text"},  # sem horário: inválida
            thread=C,
            order=3,
            progress=progress,
        ),
        element(
            item("wamid.R.D1", at(6), "Separei", sender=MOCK_DISPLAY_NUMBER),
            thread=D,
            order=4,
            progress=progress,
        ),
    )


async def live_first(sessionmaker: async_sessionmaker[AsyncSession], settings: Settings) -> None:
    await store(sessionmaker, reply_env("wamid.R.ALIVE", LIVE_AT, wa_id=A, body="Ainda tem?"))
    await store(sessionmaker, echo("wamid.R.D1", at=at(6), to=D))
    await run_all(processor(sessionmaker, settings))


def by_thread(data: dict[str, Any], session_rows: dict[int, str]) -> dict[str, dict[str, Any]]:
    return {session_rows[row["contact_id"]]: row for row in data["conversations"] if row["contact_id"]}


async def phones(session: AsyncSession) -> dict[int, str]:
    rows = await session.execute(select(Message.contact_id, Message.wamid))
    owner = {"A": A, "B": B, "C": C, "D": D}
    return {contact: owner[(wamid or "").split(".")[2][0]] for contact, wamid in rows.all()}


async def test_reconciliation_separates_integrity_provider_and_unprovable(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    await live_first(sessionmaker, settings)
    result = await ImportRunner(engine, settings).apply_file(file_body())
    assert result.outcome == "applied" and result.import_id is not None
    data = await conversation_reconciliation(db_session, result.import_id)
    rows = by_thread(data, await phones(db_session))

    assert data["source"] == "file" and data["provider"] == {
        "scope": "import",
        "state": "complete",
        "final": True,
    }
    assert all(row["technical"]["consistent"] for row in data["conversations"])
    # A: tudo comprovado, inclusive a fronteira com o ao vivo.
    assert rows[A]["assessment"] == "complete_by_evidence" and rows[A]["unprovable"] == []
    assert rows[A]["rows"]["overlap_with_live"] == 1 and rows[A]["rows"]["by_origin"] == {
        "api": 1,
        "history": 2,
    }
    # B: íntegra tecnicamente, mas nada prova que chega até o ao vivo.
    assert rows[B]["assessment"] == "not_proven"
    assert rows[B]["unprovable"] == ["history_live_boundary_unverified"]
    # C: cada lacuna nomeada; a repetida não vira linha nova.
    assert rows[C]["assessment"] == "not_proven"
    assert set(rows[C]["unprovable"]) == {
        "invalid_items",
        "direction_unknown",
        "media_unavailable",
        "pending_review",
        "history_live_boundary_unverified",
    }
    assert rows[C]["file"] | {"first_at": None, "last_at": None} == {
        "items": 4,
        "valid": 2,
        "invalid": 1,
        "repeated_in_file": 1,
        "first_at": None,
        "last_at": None,
    }
    assert rows[C]["rows"]["direction_unknown"] == 2 and rows[C]["media"]["unavailable_placeholder"] == 1
    # D: echo e histórico com o mesmo wamid: uma linha só, a do echo.
    assert rows[D]["rows"]["by_origin"] == {"app_echo": 1} and rows[D]["rows"]["found"] == 1
    assert rows[D]["assessment"] == "complete_by_evidence"

    summary = data["summary"]
    assert summary["messages"] == {"items": 9, "valid": 7, "invalid": 1, "repeated_in_file": 1}
    assert summary["rows_missing"] == 0 and summary["technical_consistent"] == 4
    technical = result.report["technical"]["messages"]
    assert summary["messages"]["valid"] == technical["new"] + technical["duplicate_live"]


async def test_provider_without_conclusion_makes_nothing_complete(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    await live_first(sessionmaker, settings)
    result = await ImportRunner(engine, settings).apply_file(file_body(progress=80))
    assert result.import_id is not None
    data = await conversation_reconciliation(db_session, result.import_id)
    assert data["provider"]["state"] != "complete"
    assert data["summary"]["assessment"]["complete_by_evidence"] == 0
    assert all("provider_not_complete" in row["unprovable"] for row in data["conversations"])
    assert all(row["technical"]["consistent"] for row in data["conversations"])


async def test_lost_rows_and_missing_bytes_are_detected(
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    await live_first(sessionmaker, settings)
    result = await ImportRunner(engine, settings).apply_file(file_body())
    assert result.import_id is not None
    await db_session.execute(delete(Message).where(Message.wamid == "wamid.R.A1"))  # perda simulada
    await db_session.commit()
    data = await conversation_reconciliation(db_session, result.import_id)
    lost = next(row for row in data["conversations"] if row["rows"]["missing"])
    assert lost["assessment"] == "inconsistent" and lost["technical"]["problems"] == ["rows_missing"]
    assert data["summary"]["rows_missing"] == 1

    # Sem os bytes (expurgo ou importação por webhook): reconstrói pelos eventos e diz que não dá para provar.
    await db_session.execute(delete(HistoryImportRaw))
    await db_session.commit()
    fallback = await conversation_reconciliation(db_session, result.import_id)
    assert fallback["source"] == "events"
    assert all("file_bytes_unavailable" in row["unprovable"] for row in fallback["conversations"])
    assert fallback["summary"]["assessment"]["complete_by_evidence"] == 0


async def test_reconciliation_endpoint_is_admin_only_and_has_no_personal_data(
    client: AsyncClient,
    db_session: AsyncSession,
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    test_settings: Settings,
    make_user: MakeUser,
) -> None:
    await live_first(sessionmaker, settings)
    result = await ImportRunner(engine, settings).apply_file(file_body())
    url = f"/admin/history-imports/{result.import_id}/conversations"
    analyst = await make_user(UserRole.ANALYST)
    assert (await client.get(url, headers=auth_headers(analyst, test_settings))).status_code == 403
    headers = auth_headers(await make_user(UserRole.ADMIN), test_settings)
    assert (
        await client.get("/admin/history-imports/999999/conversations", headers=headers)
    ).status_code == 404

    attention = (await client.get(url, headers=headers)).json()
    assert attention["total"] == 2 and attention["summary"]["conversations"] == 4
    assert {row["assessment"] for row in attention["conversations"]} == {"not_proven"}
    everything = (await client.get(f"{url}?attention_only=false&limit=1&offset=1", headers=headers)).json()
    assert everything["total"] == 4 and len(everything["conversations"]) == 1

    raw = json.dumps([attention, everything])
    for secret in (A, B, C, D, A[2:], "wamid.R", "Ainda tem", "Separei", "Temos sim"):
        assert secret not in raw
    assert all(row["thread_ref"].startswith("t:") for row in attention["conversations"])
    audit = (
        await db_session.scalars(
            select(AuditLog).where(AuditLog.action == "history_import.reconciliation_view")
        )
    ).all()
    assert len(audit) == 2
