"""Migração a3e8c5f1b7d2 (M8.6) só no banco temporário.

CHECKs, CASCADE ao apagar contato, downgrade recusado com dado, ida e volta sem.
"""

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.conftest import run_alembic, truncate_all

M86 = "a3e8c5f1b7d2"
M85 = "f2c7d9e4a6b8"
REMOVED = (
    "INSERT INTO contact_app_entries (channel_id, phone_e164, state, last_action_at, removed_at)"
    " VALUES ('pnid-sintetico', '5521990000060', 'removed', now(), now())"
)


async def _run(engine: AsyncEngine, *statements: str) -> None:
    async with engine.begin() as conn:
        for statement in statements:
            await conn.execute(text(statement))


async def test_contact_app_migration_round_trip(engine: AsyncEngine, alembic_config: Config) -> None:
    try:
        # Presente exige contato; removido exige removed_at.
        for bad in (
            "INSERT INTO contact_app_entries (channel_id, phone_e164, state, last_action_at)"
            " VALUES ('pnid-sintetico', '5521990000061', 'present', now())",
            "INSERT INTO contact_app_entries (channel_id, phone_e164, state, last_action_at)"
            " VALUES ('pnid-sintetico', '5521990000062', 'removed', now())",
        ):
            with pytest.raises(DBAPIError):
                await _run(engine, bad)
        # Apagar o contato (expurgo futuro, M7) leva junto o registro do app, sem violar o CHECK.
        await _run(
            engine,
            "INSERT INTO contacts (phone_e164, opt_in_status) VALUES ('5521990000063', 'unknown')",
            "INSERT INTO contact_app_entries (channel_id, phone_e164, contact_id, state, last_action_at)"
            " SELECT 'pnid-sintetico', '5521990000063', id, 'present', now() FROM contacts"
            " WHERE phone_e164 = '5521990000063'",
            "DELETE FROM contacts WHERE phone_e164 = '5521990000063'",
        )
        async with engine.connect() as conn:
            assert (await conn.execute(text("SELECT count(*) FROM contact_app_entries"))).scalar_one() == 0
        await _run(engine, REMOVED)
        with pytest.raises(DBAPIError, match="downgrade recusado"):
            await run_alembic(alembic_config, "downgrade", M85)
        await _run(engine, "DELETE FROM contact_app_entries")
        await run_alembic(alembic_config, "downgrade", M85)
        async with engine.connect() as conn:
            assert (
                await conn.execute(text("SELECT to_regclass('contact_app_entries') IS NULL"))
            ).scalar_one()
        await run_alembic(alembic_config, "upgrade", M86)
    finally:
        await run_alembic(alembic_config, "upgrade", "head")
        await truncate_all(engine)
