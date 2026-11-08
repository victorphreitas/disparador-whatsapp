"""Migração d7e3f9b2a4c8 (M8.1) só no banco temporário, com dados sintéticos.

- upgrade sobre dados anteriores (webhook, evento, mensagem com direção unknown, candidato pendente): tudo
  preservado, colunas novas nulas;
- downgrade recusado enquanto houver qualquer dado do M8.1 (cada gatilho isolado), sem apagar nada;
- downgrade permitido sem dado do M8.1, preservando os dados anteriores; upgrade de novo, idempotente.
(O upgrade sobre banco vazio é o próprio fixture `engine`, que migra do zero até o head.)
"""

from typing import Any

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.conftest import run_alembic, truncate_all

M81 = "d7e3f9b2a4c8"
BEFORE = "c5d2e8a1f3b6"
SHA = "a" * 64

SEED = [
    "INSERT INTO contacts (id, phone_e164, attributes, opt_in_status)"
    " VALUES (900, '5521987000001', '{}', 'unknown')",
    "INSERT INTO conversations (id, contact_id) VALUES (900, 900)",
    "INSERT INTO messages (id, conversation_id, contact_id, direction, origin, type)"
    " VALUES (900, 900, 900, 'unknown', 'history', 'text')",
    f"INSERT INTO webhook_events (id, body_sha256, provider, payload) VALUES (900, '{SHA}', 'd360', '{{}}')",
    "INSERT INTO wa_events (id, webhook_event_id, event_key, kind, result, data)"
    " VALUES (900, 900, 'hi:sintetico', 'history', 'needs_review', '{}')",
    "INSERT INTO suppression_candidates (id, contact_id, message_id, wa_event_id, rule)"
    " VALUES (900, 900, 900, 900, 'keyword')",
]

SNAPSHOT = {
    "messages": "SELECT direction, origin FROM messages WHERE id = 900",
    "wa_events": "SELECT webhook_event_id, result FROM wa_events WHERE id = 900",
    "candidates": "SELECT status, wa_event_id, message_id FROM suppression_candidates WHERE id = 900",
    "webhook_events": "SELECT body_sha256 FROM webhook_events WHERE id = 900",
}

IMPORT = (
    "INSERT INTO history_imports (id, source, channel_provider, channel_id)"
    " VALUES (900, 'webhook', 'd360', 'pnid-sintetico-1')"
)
# Cada gatilho da recusa, isolado; o segundo comando desfaz o gatilho.
TRIGGERS = {
    "import": (IMPORT, "DELETE FROM history_imports"),
    "message_history_status": (
        "UPDATE messages SET history_status = 'read' WHERE id = 900",
        "UPDATE messages SET history_status = NULL",
    ),
    "candidate_auto_resolution": (
        "UPDATE suppression_candidates SET status = 'dismissed', auto_resolution = 'direction_out',"
        " decided_at = now(), reason = 'auto' WHERE id = 900",
        "UPDATE suppression_candidates SET status = 'pending', auto_resolution = NULL, decided_at = NULL,"
        " reason = NULL",
    ),
}


async def _snapshot(engine: AsyncEngine) -> dict[str, Any]:
    async with engine.connect() as conn:
        return {name: tuple((await conn.execute(text(sql))).one()) for name, sql in SNAPSHOT.items()}


async def _run(engine: AsyncEngine, *statements: str) -> None:
    async with engine.begin() as conn:
        for statement in statements:
            await conn.execute(text(statement))


async def _new_columns(engine: AsyncEngine) -> tuple[Any, ...]:
    async with engine.connect() as conn:
        return tuple(
            (
                await conn.execute(
                    text(
                        "SELECT m.history_status, m.history_import_id, c.auto_resolution,"
                        " c.history_import_id, w.history_chunk_id"
                        " FROM messages m, suppression_candidates c, wa_events w"
                        " WHERE m.id = 900 AND c.id = 900 AND w.id = 900"
                    )
                )
            ).one()
        )


async def test_upgrade_preserves_prior_data_and_downgrade_refuses_m81_data(
    engine: AsyncEngine, alembic_config: Config
) -> None:
    try:
        await run_alembic(alembic_config, "downgrade", BEFORE)
        await _run(engine, *SEED)  # dados anteriores, inclusive a direção unknown do M8.0
        before = await _snapshot(engine)

        await run_alembic(alembic_config, "upgrade", M81)
        assert await _snapshot(engine) == before
        assert await _new_columns(engine) == (None, None, None, None, None)

        for name, (create, undo) in TRIGGERS.items():
            await _run(engine, create)
            with pytest.raises(DBAPIError, match="downgrade recusado"):
                await run_alembic(alembic_config, "downgrade", BEFORE)
            # A recusa não apagou nada: o gatilho e os dados anteriores continuam.
            async with engine.connect() as conn:
                assert (
                    await conn.execute(text("SELECT version_num FROM alembic_version"))
                ).scalar_one() == M81
            assert (await _snapshot(engine))["webhook_events"] == before["webhook_events"], name
            await _run(engine, undo)

        # Evento vindo de chunk (webhook_event_id nulo) também recusa.
        await _run(
            engine,
            IMPORT,
            "INSERT INTO history_import_chunks (id, import_id, channel_id, ordinal, sha256, item_count)"
            f" VALUES (900, 900, 'pnid-sintetico-1', 0, '{SHA}', 1)",
            "INSERT INTO wa_events (webhook_event_id, history_chunk_id, event_key, kind, result, data)"
            " VALUES (NULL, 900, 'hi:do-chunk', 'history', 'recorded', '{}')",
        )
        with pytest.raises(DBAPIError, match="downgrade recusado"):
            await run_alembic(alembic_config, "downgrade", BEFORE)
        await _run(
            engine,
            "DELETE FROM wa_events WHERE history_chunk_id IS NOT NULL",
            "DELETE FROM history_import_chunks",
            "DELETE FROM history_imports",
        )

        # Sem dado do M8.1: o downgrade remove só estrutura vazia e colunas nulas.
        await run_alembic(alembic_config, "downgrade", BEFORE)
        assert await _snapshot(engine) == before
        async with engine.connect() as conn:
            tables = (
                await conn.execute(
                    text("SELECT count(*) FROM pg_tables WHERE tablename LIKE 'history_import%'")
                )
            ).scalar_one()
            nullable = (
                await conn.execute(
                    text(
                        "SELECT is_nullable FROM information_schema.columns"
                        " WHERE table_name = 'wa_events' AND column_name = 'webhook_event_id'"
                    )
                )
            ).scalar_one()
        assert tables == 0 and nullable == "NO"

        await run_alembic(alembic_config, "upgrade", "head")
        assert await _snapshot(engine) == before
    finally:
        await run_alembic(alembic_config, "upgrade", "head")
        await truncate_all(engine)
