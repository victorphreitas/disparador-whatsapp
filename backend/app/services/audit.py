"""Trilha de auditoria: responde "quem fez o quê". Não faz commit; quem chama decide a transação."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, User


async def log_action(
    session: AsyncSession,
    user: User | None,
    action: str,
    entity: str,
    entity_id: int | str | None = None,
    data: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        user_id=user.id if user is not None else None,
        action=action,
        entity=entity,
        entity_id=str(entity_id) if entity_id is not None else None,
        data=data or {},
    )
    session.add(entry)
    await session.flush()
    return entry
