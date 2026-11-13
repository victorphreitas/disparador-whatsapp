"""Migração c5e2a9d7f1b3 (atribuição de respostas) só no banco temporário.

Só schema: mensagens existentes não mudam de correlação. Downgrade recusado quando já há atribuição nova ou
decisão de usuário; ida e volta sem ela.
"""

import pytest
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.conftest import run_alembic, truncate_all

MIGRATION = "c5e2a9d7f1b3"
PREVIOUS = "b8d4f1a6c3e9"
SEED = (
    "INSERT INTO contacts (phone_e164, opt_in_status, attributes) VALUES ('5521990000070', 'unknown', '{}')",
    "INSERT INTO conversations (contact_id) SELECT id FROM contacts WHERE phone_e164 = '5521990000070'",
    "INSERT INTO messages (wamid, conversation_id, contact_id, direction, origin, type, body, correlation)"
    " SELECT 'wamid.MIG.W', c.id, c.contact_id, 'in', 'api', 'text', 'oi', 'weak' FROM conversations c",
)
CORRELATION = "SELECT correlation FROM messages WHERE wamid = 'wamid.MIG.W'"


async def _run(engine: AsyncEngine, *statements: str) -> None:
    async with engine.begin() as conn:
        for statement in statements:
            await conn.execute(text(statement))


async def _scalar(engine: AsyncEngine, statement: str) -> object:
    async with engine.connect() as conn:
        return (await conn.execute(text(statement))).scalar_one()


async def test_reply_attribution_migration_never_reclassifies_and_refuses_to_lose_decisions(
    engine: AsyncEngine, alembic_config: Config
) -> None:
    try:
        await run_alembic(alembic_config, "downgrade", PREVIOUS)
        await _run(engine, *SEED)
        with pytest.raises(DBAPIError):  # o CHECK antigo não conhece os níveis novos
            await _run(engine, "UPDATE messages SET correlation = 'inferred'")
        await run_alembic(alembic_config, "upgrade", MIGRATION)
        assert await _scalar(engine, CORRELATION) == "weak"  # nada reclassificado
        assert await _scalar(engine, "SELECT attribution_source IS NULL FROM messages") is True
        with pytest.raises(DBAPIError):
            await _run(engine, "UPDATE messages SET attribution_source = 'palpite'")

        await _run(engine, "UPDATE messages SET correlation = 'rejected', attribution_source = 'operator'")
        with pytest.raises(RuntimeError, match="downgrade recusado"):
            await run_alembic(alembic_config, "downgrade", PREVIOUS)
        assert await _scalar(engine, CORRELATION) == "rejected"

        await _run(engine, "UPDATE messages SET correlation = 'weak', attribution_source = NULL")
        await run_alembic(alembic_config, "downgrade", PREVIOUS)
        assert await _scalar(engine, CORRELATION) == "weak"
        await run_alembic(alembic_config, "upgrade", MIGRATION)
    finally:
        await run_alembic(alembic_config, "upgrade", "head")
        await truncate_all(engine)
