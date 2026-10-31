"""Limite de contatos únicos por 24h (MESSAGING_LIMIT_24H): quantos ainda cabem agora."""

import math
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import CampaignRecipient
from app.models.enums import RecipientStatus


def maybe_sent_since(cutoff: datetime) -> ColumnElement[bool]:
    """Aceitas desde `cutoff`, mais as 'unknown': o provedor pode ter aceitado.

    'unknown' não tem sent_at; conta a partir de quando ficou assim, senão valeria para sempre. Linha recusada
    com prova ('failed' sem sent_at) não conta. Base do limite de 24h e do frequency cap.
    """
    return or_(
        CampaignRecipient.sent_at >= cutoff,
        and_(CampaignRecipient.status == RecipientStatus.UNKNOWN, CampaignRecipient.updated_at >= cutoff),
    )


async def used_last_24h(session: AsyncSession, now: datetime, *, include_in_flight: bool = False) -> int:
    """Contatos distintos que receberam, ou podem ter recebido, template nas últimas 24h.

    include_in_flight: conta também as linhas em 'sending' (o worker não pode estourar o limite com envios
    que ainda não voltaram).
    """
    condition = maybe_sent_since(now - timedelta(hours=24))
    if include_in_flight:
        condition = or_(condition, CampaignRecipient.status == RecipientStatus.SENDING)
    query = select(func.count(func.distinct(CampaignRecipient.contact_id))).where(condition)
    return (await session.scalar(query)) or 0


async def next_slot_at(session: AsyncSession, now: datetime) -> datetime | None:
    """Quando o contato mais antigo da janela de 24h deixa de contar (próximo horário provável)."""
    oldest = await session.scalar(
        select(func.min(func.coalesce(CampaignRecipient.sent_at, CampaignRecipient.updated_at))).where(
            maybe_sent_since(now - timedelta(hours=24))
        )
    )
    return oldest + timedelta(hours=24) if oldest is not None else None


async def available_now(session: AsyncSession, settings: Settings, now: datetime) -> int:
    return max(0, settings.messaging_limit_24h - await used_last_24h(session, now))


def days_needed(valid: int, available: int, limit: int) -> int:
    """Dias (janelas de 24h) para enviar `valid` contatos: o que cabe agora + blocos de `limit`."""
    if valid <= 0:
        return 0
    if valid <= available:
        return 1
    return 1 + math.ceil((valid - available) / limit)
