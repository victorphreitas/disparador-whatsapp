"""Limite de contatos únicos por 24h (MESSAGING_LIMIT_24H): quantos ainda cabem agora."""

import math
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import CampaignRecipient


async def used_last_24h(session: AsyncSession, now: datetime) -> int:
    """Contatos distintos que receberam template (sent_at) nas últimas 24h."""
    query = select(func.count(func.distinct(CampaignRecipient.contact_id))).where(
        CampaignRecipient.sent_at >= now - timedelta(hours=24)
    )
    return (await session.scalar(query)) or 0


async def available_now(session: AsyncSession, settings: Settings, now: datetime) -> int:
    return max(0, settings.messaging_limit_24h - await used_last_24h(session, now))


def days_needed(valid: int, available: int, limit: int) -> int:
    """Dias (janelas de 24h) para enviar `valid` contatos: o que cabe agora + blocos de `limit`."""
    if valid <= 0:
        return 0
    if valid <= available:
        return 1
    return 1 + math.ceil((valid - available) / limit)
