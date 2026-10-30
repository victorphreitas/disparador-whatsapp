"""Agendador: liga campanhas agendadas, conclui as que esvaziaram e recupera linhas presas em 'sending'."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.models import Campaign, CampaignRecipient
from app.models.enums import CampaignStatus, RecipientStatus
from app.services.campaign_state import transition

logger = get_logger(__name__)

PENDING = (RecipientStatus.QUEUED, RecipientStatus.SENDING, RecipientStatus.DEFERRED)
STALE_TITLE = "Envio interrompido: aceitação desconhecida"
STALE_DETAIL = (
    "A linha ficou em 'sending' além de STALE_SENDING_MINUTES (worker caiu durante o envio?). "
    "Não é reenviada; o webhook reconcilia pelo biz_opaque_callback_data."
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Scheduler:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        settings: Settings,
        *,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._settings = settings
        self._clock = clock

    async def run_once(self) -> None:
        now = self._clock()
        await self.recover_stale(now)
        await self.start_due(now)
        await self.complete_finished()

    async def recover_stale(self, now: datetime) -> int:
        """'sending' antiga → 'unknown'. NUNCA volta para a fila (regra 4)."""
        cutoff = now - timedelta(minutes=self._settings.stale_sending_minutes)
        async with self._sessionmaker() as session, session.begin():
            result = await session.execute(
                update(CampaignRecipient)
                .where(
                    CampaignRecipient.status == RecipientStatus.SENDING, CampaignRecipient.locked_at < cutoff
                )
                .values(
                    status=RecipientStatus.UNKNOWN,
                    last_error_title=STALE_TITLE,
                    last_error_detail=STALE_DETAIL,
                )
                .returning(CampaignRecipient.id, CampaignRecipient.campaign_id)
            )
            rows = result.all()
        for recipient_id, campaign_id in rows:
            logger.warning("stale_sending_marked_unknown", recipient_id=recipient_id, campaign_id=campaign_id)
        return len(rows)

    async def start_due(self, now: datetime) -> list[int]:
        async with self._sessionmaker() as session:
            due = list(
                await session.scalars(
                    select(Campaign.id).where(
                        Campaign.status == CampaignStatus.SCHEDULED, Campaign.scheduled_at <= now
                    )
                )
            )
        started = [
            cid for cid in due if await self._move(cid, CampaignStatus.SCHEDULED, CampaignStatus.RUNNING)
        ]
        return started

    async def complete_finished(self) -> list[int]:
        pending = exists().where(
            CampaignRecipient.campaign_id == Campaign.id, CampaignRecipient.status.in_(PENDING)
        )
        async with self._sessionmaker() as session:
            done = list(
                await session.scalars(
                    select(Campaign.id).where(Campaign.status == CampaignStatus.RUNNING, ~pending)
                )
            )
        return [
            cid for cid in done if await self._move(cid, CampaignStatus.RUNNING, CampaignStatus.COMPLETED)
        ]

    async def _move(self, campaign_id: int, expected: CampaignStatus, target: CampaignStatus) -> bool:
        """Transição com a campanha travada; outro processo pode ter mudado o status no meio."""
        async with self._sessionmaker() as session, session.begin():
            campaign = await session.get(Campaign, campaign_id, with_for_update=True, populate_existing=True)
            if campaign is None or campaign.status is not expected:
                return False
            if target is CampaignStatus.COMPLETED:
                still_pending = await session.scalar(
                    select(
                        exists().where(
                            CampaignRecipient.campaign_id == campaign_id,
                            CampaignRecipient.status.in_(PENDING),
                        )
                    )
                )
                if still_pending:
                    return False
            await transition(session, campaign, target, user=None, reason="worker")
        logger.info("campaign_transition", campaign_id=campaign_id, to=target.value)
        return True
