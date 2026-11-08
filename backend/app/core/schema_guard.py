"""Guarda de release (M7.1): API, worker e ferramentas só sobem com o banco exatamente no head do código.

A migração é uma etapa separada e única (`make prod-migrate`, serviço `migrate` do compose), feita depois do
backup. Este módulo nunca migra: só compara. Banco atrás, à frente ou com outro head → o contêiner não inicia,
com a explicação no log.

Uso: python -m app.core.schema_guard   (o entrypoint da imagem chama antes de iniciar o processo)
Saída: 0 = no head; 3 = schema diferente do código; 4 = banco inacessível depois das tentativas.
"""

import asyncio
import sys
from dataclasses import dataclass

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import BACKEND_DIR, get_settings
from app.core.db import create_engine
from app.core.logging import configure_logging, get_logger

logger = get_logger(__name__)

EXIT_OK = 0
EXIT_SCHEMA_MISMATCH = 3
EXIT_DB_UNREACHABLE = 4


@dataclass(frozen=True)
class SchemaCheck:
    ok: bool
    exit_code: int
    message: str
    database: frozenset[str] = frozenset()
    code: frozenset[str] = frozenset()


def code_heads() -> frozenset[str]:
    """Heads das migrações empacotadas com este código (alembic.ini ao lado de app/)."""
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    return frozenset(ScriptDirectory.from_config(config).get_heads())


def _current(connection: Connection) -> frozenset[str]:
    return frozenset(MigrationContext.configure(connection).get_current_heads())


async def database_heads(engine: AsyncEngine) -> frozenset[str]:
    async with engine.connect() as conn:
        return await conn.run_sync(_current)


def compare(database: frozenset[str], code: frozenset[str]) -> SchemaCheck:
    if database == code:
        return SchemaCheck(True, EXIT_OK, f"Schema no head: {', '.join(sorted(code))}.", database, code)
    found = ", ".join(sorted(database)) or "nenhuma migração aplicada"
    expected = ", ".join(sorted(code))
    return SchemaCheck(
        False,
        EXIT_SCHEMA_MISMATCH,
        f"Banco em [{found}], o código espera [{expected}]. Nada foi iniciado. "
        "Faça o backup e rode a etapa única de migração (make prod-migrate); "
        "se o banco estiver à frente, volte para a versão do código correspondente.",
        database,
        code,
    )


async def check(engine: AsyncEngine, *, attempts: int = 15, delay: float = 2.0) -> SchemaCheck:
    """Compara o schema do banco com o do código. Tenta de novo só enquanto o banco estiver inacessível."""
    code = code_heads()
    last_error = ""
    for attempt in range(1, attempts + 1):
        try:
            return compare(await database_heads(engine), code)
        except (OSError, SQLAlchemyError) as exc:
            last_error = type(exc).__name__
            logger.warning("schema_guard_db_unreachable", attempt=attempt, error=last_error)
            if attempt < attempts:
                await asyncio.sleep(delay)
    return SchemaCheck(
        False,
        EXIT_DB_UNREACHABLE,
        f"Banco inacessível depois de {attempts} tentativas ({last_error}). Nada foi iniciado.",
        code=code,
    )


async def run() -> SchemaCheck:
    settings = get_settings()
    configure_logging(settings)
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        return await check(engine)
    finally:
        await engine.dispose()


def main() -> int:
    result = asyncio.run(run())
    if result.ok:
        logger.info("schema_guard_ok", heads=sorted(result.code))
    else:
        logger.error("schema_guard_refused", reason=result.message)
        print(result.message, file=sys.stderr)
    return result.exit_code


if __name__ == "__main__":
    sys.exit(main())
