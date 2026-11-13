"""Agendador: liga campanhas agendadas, conclui as que esvaziaram, recupera linhas presas em 'sending' e
encerra como 'expired' o que ficou na fila depois do prazo final da campanha (send_deadline)."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, and_, exists, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.models import Campaign, CampaignRecipient
from app.models.enums import QUEUE_STATUSES, CampaignStatus, RecipientStatus
from app.services.audit import log_action
from app.services.campaign_state import campaign_is_cancelled, transition

logger = get_logger(__name__)

PENDING = (RecipientStatus.QUEUED, RecipientStatus.SENDING, RecipientStatus.DEFERRED)
STALE_TITLE = "Envio interrompido: aceitação desconhecida"
STALE_DETAIL = (
    "O POST foi autorizado e nenhum resultado foi gravado em STALE_SENDING_MINUTES (worker caiu durante o "
    "envio?). A mensagem pode ou não ter saído. Não é reenviada; o webhook reconcilia pelo "
    "biz_opaque_callback_data."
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
        await self.expire_past_deadline(now)
        await self.complete_finished()

    async def recover_stale(self, now: datetime) -> int:
        """Resolve as linhas presas em 'sending'. Devolve quantas mudaram.

        POST autorizado (locked_at) pode ter saído: vira 'unknown' e NUNCA volta para a fila (regra 4).
        Reserva sem autorização prova que o POST não começou: volta para a fila.
        """
        cutoff = now - timedelta(minutes=self._settings.stale_sending_minutes)
        return await self._mark_unknown(cutoff) + await self._release_reservations(cutoff)

    async def _mark_unknown(self, cutoff: datetime) -> int:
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

    async def _release_reservations(self, cutoff: datetime) -> int:
        expired = and_(
            CampaignRecipient.status == RecipientStatus.SENDING,
            CampaignRecipient.locked_at.is_(None),
            CampaignRecipient.updated_at < cutoff,
        )
        async with self._sessionmaker() as session:
            campaign_ids = sorted(
                await session.scalars(select(CampaignRecipient.campaign_id).where(expired).distinct())
            )
        released = 0
        for campaign_id in campaign_ids:
            async with self._sessionmaker() as session, session.begin():
                released += await self._release_campaign(session, campaign_id, expired)
        return released

    async def _release_campaign(
        self, session: AsyncSession, campaign_id: int, expired: ColumnElement[bool]
    ) -> int:
        """Mesma ordem de travas da porta (campanha, depois linha) e o mesmo destino de Sender._release_many.

        O UPDATE reavalia `expired` depois de esperar a trava da linha: se a porta autorizou primeiro, a linha
        fica de fora; se este UPDATE vem primeiro, a porta encontra a linha fora de 'sending' e não envia.
        """
        cancelled = await campaign_is_cancelled(session, campaign_id)
        status = RecipientStatus.CANCELLED if cancelled else RecipientStatus.QUEUED
        result = await session.execute(
            update(CampaignRecipient)
            .where(CampaignRecipient.campaign_id == campaign_id, expired)
            .values(status=status, attempts=CampaignRecipient.attempts - 1)
            .returning(CampaignRecipient.id)
        )
        ids = list(result.scalars())
        if ids:
            logger.warning(
                "stale_reservation_released",
                campaign_id=campaign_id,
                status=status.value,
                recipient_ids=ids,
            )
        return len(ids)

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

    async def expire_past_deadline(self, now: datetime) -> int:
        """Prazo final vencido: 'queued' e 'deferred' viram 'expired' (estado final, nunca reenviado).

        Só a fila: 'sending' com POST autorizado pode ter saído (vira 'unknown' pelo recover_stale) e reserva
        sem POST volta à fila pelo recover_stale ou pela porta, que também recusa depois do prazo; no ciclo
        seguinte ela é encerrada aqui. last_error_*, tentativas e wamid ficam como estão (histórico).
        """
        active = (CampaignStatus.SCHEDULED, CampaignStatus.RUNNING, CampaignStatus.PAUSED)
        async with self._sessionmaker() as session:
            due = list(
                await session.scalars(
                    select(Campaign.id).where(Campaign.send_deadline <= now, Campaign.status.in_(active))
                )
            )
        total = 0
        for campaign_id in due:
            async with self._sessionmaker() as session, session.begin():
                # Mesma ordem de travas da porta: campanha, depois linhas.
                campaign = await session.get(Campaign, campaign_id, with_for_update=True)
                if (
                    campaign is None
                    or campaign.status not in active
                    or campaign.send_deadline is None
                    or campaign.send_deadline > now
                ):
                    continue
                result = await session.execute(
                    update(CampaignRecipient)
                    .where(
                        CampaignRecipient.campaign_id == campaign_id,
                        CampaignRecipient.status.in_(QUEUE_STATUSES),
                    )
                    .values(status=RecipientStatus.EXPIRED, updated_at=now)
                    .returning(CampaignRecipient.id)
                )
                count = len(list(result.scalars()))
                if count:
                    await log_action(
                        session,
                        None,
                        "campaign.deadline_expired",
                        "campaign",
                        campaign_id,
                        {"expired": count, "send_deadline": campaign.send_deadline.isoformat()},
                    )
                    logger.warning(
                        "campaign_deadline_expired",
                        campaign_id=campaign_id,
                        expired=count,
                        send_deadline=campaign.send_deadline.isoformat(),
                    )
                total += count
        return total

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
