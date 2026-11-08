"""Migração f2c7d9e4a6b8 (M8.5) só no banco temporário, com dados sintéticos.

Upgrade preserva mensagens anteriores; downgrade recusa com referência de mídia ou `media_placeholder`, sem
apagar nada; sem esses dados, desce e sobe de novo. Os CHECKs recusam detalhe sem identificador.
"""

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.conftest import run_alembic, truncate_all

M85 = "f2c7d9e4a6b8"
M84 = "e9a4b6c1d3f5"
SEED = [
    "INSERT INTO contacts (id, phone_e164, attributes, opt_in_status)"
    " VALUES (950, '5521990009500', '{}', 'unknown')",
    "INSERT INTO conversations (id, contact_id) VALUES (950, 950)",
    "INSERT INTO messages (id, conversation_id, contact_id, direction, origin, type)"
    " VALUES (950, 950, 950, 'in', 'history', 'image')",
]


async def _run(engine: AsyncEngine, *statements: str) -> None:
    async with engine.begin() as conn:
        for statement in statements:
            await conn.execute(text(statement))


async def _version(engine: AsyncEngine) -> str:
    async with engine.connect() as conn:
        return str((await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one())


async def test_message_media_migration_round_trip(engine: AsyncEngine, alembic_config: Config) -> None:
    try:
        await run_alembic(alembic_config, "downgrade", M84)
        await _run(engine, *SEED)
        await run_alembic(alembic_config, "upgrade", M85)

        # Os CHECKs impedem inventar: detalhe sem id, referenced sem id, motivo trocado.
        for bad in (
            "INSERT INTO message_media (message_id, availability, reason, mime_type, source)"
            " VALUES (950, 'unavailable', 'no_media_id', 'image/jpeg', 'history_file')",
            "INSERT INTO message_media (message_id, availability, source)"
            " VALUES (950, 'referenced', 'history_file')",
            "INSERT INTO message_media (message_id, availability, reason, source)"
            " VALUES (950, 'unknown', 'placeholder', 'history_file')",
        ):
            with pytest.raises(DBAPIError):
                await _run(engine, bad)

        for create, undo in (
            (
                "INSERT INTO message_media (message_id, availability, reason, source)"
                " VALUES (950, 'unavailable', 'placeholder', 'history_file')",
                "DELETE FROM message_media",
            ),
            (
                "UPDATE messages SET type = 'media_placeholder' WHERE id = 950",
                "UPDATE messages SET type = 'image' WHERE id = 950",
            ),
        ):
            await _run(engine, create)
            with pytest.raises(DBAPIError, match="downgrade recusado"):
                await run_alembic(alembic_config, "downgrade", M84)
            assert await _version(engine) == M85
            await _run(engine, undo)

        await run_alembic(alembic_config, "downgrade", M84)
        with pytest.raises(DBAPIError):
            await _run(engine, "UPDATE messages SET type = 'media_placeholder' WHERE id = 950")
        await run_alembic(alembic_config, "upgrade", "head")
        async with engine.connect() as conn:
            assert (
                await conn.execute(text("SELECT type FROM messages WHERE id = 950"))
            ).scalar_one() == "image"
    finally:
        await run_alembic(alembic_config, "upgrade", "head")
        await truncate_all(engine)
