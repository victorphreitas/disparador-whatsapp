"""Migração e9a4b6c1d3f5 (M8.4) só no banco temporário, com dados sintéticos.

Upgrade preserva o M8.1; downgrade recusa com erro do provedor ou importação `unavailable`, sem apagar nada;
sem esses dados, desce e sobe de novo.
"""

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.conftest import run_alembic, truncate_all

M84 = "e9a4b6c1d3f5"
M81 = "d7e3f9b2a4c8"
SHA = "b" * 64
IMPORT = (
    "INSERT INTO history_imports (id, source, channel_provider, channel_id, provider_status)"
    " VALUES (901, 'webhook', 'd360', 'pnid-sintetico-2', 'declined')"
)
CHUNK = (
    "INSERT INTO history_import_chunks (id, import_id, channel_id, ordinal, sha256, item_count, declined)"
    f" VALUES (901, 901, 'pnid-sintetico-2', 0, '{SHA}', 0, true)"
)


async def _run(engine: AsyncEngine, *statements: str) -> None:
    async with engine.begin() as conn:
        for statement in statements:
            await conn.execute(text(statement))


async def _version(engine: AsyncEngine) -> str:
    async with engine.connect() as conn:
        return str((await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one())


async def test_provider_migration_round_trip(engine: AsyncEngine, alembic_config: Config) -> None:
    try:
        await run_alembic(alembic_config, "downgrade", M81)
        await _run(engine, IMPORT, CHUNK)  # dado do M8.1
        await run_alembic(alembic_config, "upgrade", M84)
        async with engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT i.provider_status, c.provider_error_count FROM history_imports i"
                        " JOIN history_import_chunks c ON c.import_id = i.id WHERE i.id = 901"
                    )
                )
            ).one()
        assert tuple(row) == ("declined", 0)

        for create, undo in (
            (
                "UPDATE history_import_chunks SET provider_error_count = 1",
                "UPDATE history_import_chunks SET provider_error_count = 0",
            ),
            (
                "UPDATE history_imports SET provider_status = 'unavailable'",
                "UPDATE history_imports SET provider_status = 'declined'",
            ),
        ):
            await _run(engine, create)
            with pytest.raises(DBAPIError, match="downgrade recusado"):
                await run_alembic(alembic_config, "downgrade", M81)
            assert await _version(engine) == M84
            await _run(engine, undo)

        await run_alembic(alembic_config, "downgrade", M81)
        assert await _version(engine) == M81
        with pytest.raises(DBAPIError):
            await _run(engine, "UPDATE history_imports SET provider_status = 'unavailable'")
        await run_alembic(alembic_config, "upgrade", "head")
        async with engine.connect() as conn:
            assert (
                await conn.execute(text("SELECT provider_status FROM history_imports WHERE id = 901"))
            ).scalar_one() == "declined"
    finally:
        await run_alembic(alembic_config, "upgrade", "head")
        await truncate_all(engine)
