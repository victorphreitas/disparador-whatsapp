"""Migração a7d3c9e2f184 (M2) só no banco temporário: aditiva, reversível e fiel aos modelos."""

from typing import Any

from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Connection, inspect, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.db import Base
from tests.conftest import run_alembic

M2 = "a7d3c9e2f184"
BEFORE = "f2c9b6d1e5a3"
NEW_TABLES = {"wa_events", "suppression_candidates", "webhook_raw_bodies"}


async def _tables(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as conn:
        return set(await conn.run_sync(lambda sync: inspect(sync).get_table_names()))


async def _rows(engine: AsyncEngine, sql: str) -> list[Any]:
    async with engine.connect() as conn:
        return list((await conn.execute(text(sql))).all())


async def test_models_match_the_migrated_schema(engine: AsyncEngine) -> None:
    def diff(sync: Connection) -> list[Any]:
        context = MigrationContext.configure(sync, opts={"compare_type": True})
        return list(compare_metadata(context, Base.metadata))

    async with engine.connect() as conn:
        differences = await conn.run_sync(diff)
    assert differences == []


async def test_m1_quarantine_round_trips_through_the_migration(
    engine: AsyncEngine, alembic_config: Config
) -> None:
    await run_alembic(alembic_config, "downgrade", BEFORE)
    try:
        assert not NEW_TABLES & await _tables(engine)
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO webhook_events (body_sha256, provider, payload, processed_at, error) VALUES "
                    "('a', 'd360', '{}', now(), 'quarantined:phone_number_mismatch'), "
                    "('b', 'd360', '{}', NULL, NULL), "
                    "('c', 'd360', '{}', now(), NULL)"
                )
            )
        await run_alembic(alembic_config, "upgrade", M2)
        assert await _tables(engine) >= NEW_TABLES
        rows = await _rows(
            engine,
            (
                "SELECT body_sha256, quarantine_reason, quarantine_detail, quarantined_at IS NOT NULL, "
                "processed_at IS NOT NULL, error, auth_profile FROM webhook_events ORDER BY body_sha256"
            ),
        )
        assert [tuple(row) for row in rows] == [
            # fora da fila; só o perfil direct gerava essa quarentena no M1
            ("a", "channel_mismatch", "phone_number_mismatch", True, False, None, "d360_production_direct"),
            ("b", None, None, False, False, None, None),  # pendente continua pendente
            ("c", None, None, False, True, None, None),
        ]
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE webhook_events SET quarantined_at = now(), quarantine_reason = 'invalid_format', "
                    "quarantine_detail = 'no_entries' WHERE body_sha256 = 'b'"
                )
            )
        await run_alembic(alembic_config, "downgrade", BEFORE)
        rows = await _rows(
            engine,
            ("SELECT body_sha256, processed_at IS NOT NULL, error FROM webhook_events ORDER BY body_sha256"),
        )
        assert [tuple(row) for row in rows] == [
            ("a", True, "quarantined:phone_number_mismatch"),  # formato do M1 restaurado
            ("b", False, None),  # quarentena sem equivalente no M1 volta à fila: não some
            ("c", True, None),
        ]
        # O downgrade APAGA as colunas novas (e seus dados): é por isso que produção exige backup.
        dropped = await _rows(
            engine,
            (
                "SELECT table_name || '.' || column_name FROM information_schema.columns WHERE "
                "(table_name, column_name) IN (('webhook_events', 'auth_profile'), "
                "('contacts', 'delivery_blocked_until'), ('contacts', 'delivery_block_code'), "
                "('contacts', 'delivery_blocked_at'))"
            ),
        )
        assert dropped == []
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM webhook_events"))
        await run_alembic(alembic_config, "upgrade", "head")
    assert await _tables(engine) >= NEW_TABLES


async def test_snapshot_trigger_exists_only_with_the_migration(
    engine: AsyncEngine, alembic_config: Config
) -> None:
    sql = "SELECT count(*) FROM pg_trigger WHERE tgname = 'messages_send_snapshot_immutable'"
    assert (await _rows(engine, sql))[0][0] == 1
    await run_alembic(alembic_config, "downgrade", BEFORE)
    try:
        assert (await _rows(engine, sql))[0][0] == 0
    finally:
        await run_alembic(alembic_config, "upgrade", "head")
    assert (await _rows(engine, sql))[0][0] == 1
