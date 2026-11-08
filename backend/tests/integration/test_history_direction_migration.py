"""Migração c5d2e8a1f3b6 (M8.0) só no banco temporário: amplia o CHECK de messages.direction e é reversível,
recusando o downgrade enquanto houver direção desconhecida (convertê-la seria inventar a direção)."""

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.conftest import run_alembic

M80 = "c5d2e8a1f3b6"
BEFORE = "b4e8f1c2d9a7"

SEED = """
WITH c AS (
    INSERT INTO contacts (phone_e164, attributes, opt_in_status) VALUES ('5521987000001', '{}', 'unknown')
    RETURNING id
), conv AS (
    INSERT INTO conversations (contact_id) SELECT id FROM c RETURNING id, contact_id
)
INSERT INTO messages (conversation_id, contact_id, direction, origin, type)
SELECT conv.id, conv.contact_id, :direction, 'history', 'text' FROM conv
"""


async def _clean(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM messages"))
        await conn.execute(text("DELETE FROM conversations"))
        await conn.execute(text("DELETE FROM contacts"))


async def test_unknown_direction_exists_only_with_the_migration(
    engine: AsyncEngine, alembic_config: Config
) -> None:
    try:
        async with engine.begin() as conn:
            await conn.execute(text(SEED), {"direction": "unknown"})
        # Com linha 'unknown', o downgrade recusa e nada muda.
        with pytest.raises(DBAPIError, match="downgrade recusado"):
            await run_alembic(alembic_config, "downgrade", BEFORE)
        await _clean(engine)

        await run_alembic(alembic_config, "downgrade", BEFORE)
        with pytest.raises(IntegrityError):
            async with engine.begin() as conn:
                await conn.execute(text(SEED), {"direction": "unknown"})
        async with engine.begin() as conn:
            await conn.execute(text(SEED), {"direction": "in"})  # o que já existia continua válido
        await run_alembic(alembic_config, "upgrade", M80)
        async with engine.connect() as conn:
            assert (await conn.execute(text("SELECT direction FROM messages"))).scalar_one() == "in"
    finally:
        await _clean(engine)
        await run_alembic(alembic_config, "upgrade", "head")
