"""Guardas de release do M7.1 no banco temporário: schema no head e healthcheck do worker."""

from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.db import create_engine, create_sessionmaker
from app.core.schema_guard import EXIT_DB_UNREACHABLE, EXIT_SCHEMA_MISMATCH, check, code_heads
from app.workers.healthcheck import heartbeat_prefix, is_fresh
from app.workers.status import write_heartbeat
from tests.conftest import run_alembic, truncate_all


async def test_schema_guard_accepts_head_and_refuses_behind(
    engine: AsyncEngine, alembic_config: Config
) -> None:
    at_head = await check(engine, attempts=1)
    assert at_head.ok and at_head.database == code_heads()
    try:
        await run_alembic(alembic_config, "downgrade", "-1")
        behind = await check(engine, attempts=1)
        assert not behind.ok
        assert behind.exit_code == EXIT_SCHEMA_MISMATCH
        assert behind.database != behind.code
    finally:
        await run_alembic(alembic_config, "upgrade", "head")
    assert (await check(engine, attempts=1)).ok


async def test_schema_guard_reports_unreachable_database() -> None:
    unreachable = create_engine("postgresql+asyncpg://ninguem:x@127.0.0.1:1/nada")
    try:
        result = await check(unreachable, attempts=2, delay=0)
    finally:
        await unreachable.dispose()
    assert not result.ok and result.exit_code == EXIT_DB_UNREACHABLE
    assert "2 tentativas" in result.message


async def test_worker_healthcheck_reads_only_this_container_heartbeat(engine: AsyncEngine) -> None:
    await truncate_all(engine)
    async with create_sessionmaker(engine)() as session, session.begin():
        await write_heartbeat(session, "c0ffee123456:1:aaaa1111", {"pid": 1})
    assert await is_fresh(engine, "c0ffee123456")
    assert not await is_fresh(engine, "outrohost")
    # Prefixo literal: hostnames com curinga do LIKE não casam com outros contêineres.
    assert not await is_fresh(engine, "c0ffee12345_")
    assert heartbeat_prefix("c0ffee123456") == "worker:c0ffee123456:"

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE system_status SET updated_at = clock_timestamp() - interval '1 hour'"
                " WHERE key LIKE 'worker:%'"
            )
        )
    assert not await is_fresh(engine, "c0ffee123456")
    await truncate_all(engine)
