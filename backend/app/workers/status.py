"""Estado operacional em system_status: heartbeat, limite de 24h e alertas."""

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SystemStatus

HEARTBEAT = "worker_heartbeat"
MESSAGING_LIMIT = "messaging_limit"
ALERTS = "alerts"
MAX_ALERTS = 50


async def set_status(session: AsyncSession, key: str, value: dict[str, Any]) -> None:
    stmt = insert(SystemStatus).values(key=key, value=value)
    await session.execute(
        stmt.on_conflict_do_update(index_elements=[SystemStatus.key], set_={"value": stmt.excluded.value})
    )


async def add_alert(
    session: AsyncSession,
    *,
    at: datetime,
    message: str,
    campaign_id: int | None = None,
    code: int | None = None,
) -> None:
    """Acrescenta um alerta (mantém os últimos MAX_ALERTS). Não faz commit."""
    row = await session.scalar(select(SystemStatus).where(SystemStatus.key == ALERTS).with_for_update())
    items: list[dict[str, Any]] = list((row.value if row else {}).get("items", []))
    items.append({"at": at.isoformat(), "campaign_id": campaign_id, "code": code, "message": message})
    await set_status(session, ALERTS, {"items": items[-MAX_ALERTS:]})
