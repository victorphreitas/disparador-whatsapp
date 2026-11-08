"""Healthcheck do contêiner do worker (M7.1): o heartbeat DESTE contêiner está fresco no banco.

O worker publica `worker:<hostname>:<pid>:<id>` em system_status a cada HEARTBEAT_SECONDS (relógio do banco).
O healthcheck roda no mesmo contêiner (mesmo hostname) e só confere a idade do heartbeat mais recente com esse
prefixo: um worker travado, sem banco ou parado deixa de ser saudável depois de WORKER_SILENT_AFTER_SECONDS, o
mesmo limite que o /system/status usa para "sem sinal".

Uso: python -m app.workers.healthcheck   (saída 0 = saudável; 1 = sem heartbeat fresco ou sem banco)
"""

import asyncio
import socket
import sys

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import get_settings
from app.core.db import create_engine
from app.workers.status import WORKER_PREFIX, WORKER_SILENT_AFTER_SECONDS

_FRESH = text(
    """
    SELECT EXISTS (
        SELECT 1 FROM system_status
        WHERE starts_with(key, :prefix)
          AND updated_at > clock_timestamp() - make_interval(secs => :age)
    )
    """
)


def heartbeat_prefix(hostname: str) -> str:
    return f"{WORKER_PREFIX}{hostname}:"


async def is_fresh(engine: AsyncEngine, hostname: str, *, age: float = WORKER_SILENT_AFTER_SECONDS) -> bool:
    async with engine.connect() as conn:
        return bool(await conn.scalar(_FRESH, {"prefix": heartbeat_prefix(hostname), "age": age}))


async def run() -> bool:
    engine = create_engine(get_settings().database_url.get_secret_value())
    try:
        return await is_fresh(engine, socket.gethostname())
    except (OSError, SQLAlchemyError):
        return False
    finally:
        await engine.dispose()


def main() -> int:
    if asyncio.run(run()):
        return 0
    print("Worker sem heartbeat recente no banco.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
