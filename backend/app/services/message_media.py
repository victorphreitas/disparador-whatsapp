"""Mídia como referência (M8.5, PLANO_M8 §3.6). Sem download, sem URL, sem conteúdo inventado.

Uma descrição por mensagem (`message_media`), que só MELHORA e nunca regride, em qualquer ordem de chegada:

- ordem de disponibilidade: `unknown` < `unavailable` < `referenced`;
- fonte: ao vivo (webhook ou echo) prevalece sobre o histórico; o histórico nunca muda a descrição gravada por
  um evento ao vivo;
- empate (mesma disponibilidade e mesma classe de fonte) → fica a primeira: o identificador gravado não troca.
  Se o empate traz OUTRO identificador, a inconsistência é registrada (M8.6): a mensagem vai para revisão
  (`media_reference_conflict`) e a auditoria guarda o fato, sem os ids. A referência gravada continua.

Nunca toca `messages.status` (entrega/leitura). Na linha que ainda é do HISTÓRICO, e só nela, a referência que
chega depois corrige `type = media_placeholder` para o tipo real e preenche `body` com a legenda, se vazio.
"""

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models import Message, MessageMedia
from app.models.enums import MediaAvailability, MediaReason, MediaSource, MessageOrigin, MessageType
from app.services.audit import log_action
from app.webhooks.parser import MediaRef

_AVAILABILITY_RANK = {
    MediaAvailability.UNKNOWN: 0,
    MediaAvailability.UNAVAILABLE: 1,
    MediaAvailability.REFERENCED: 2,
}
LIVE_SOURCES = frozenset({MediaSource.LIVE_WEBHOOK, MediaSource.APP_ECHO})
MEDIA_CONFLICT_REVIEW = "media_reference_conflict"
logger = get_logger(__name__)


def _rank(availability: MediaAvailability, source: MediaSource) -> tuple[int, int]:
    return _AVAILABILITY_RANK[availability], int(source in LIVE_SOURCES)


def _replaces(existing: MessageMedia, availability: MediaAvailability, source: MediaSource) -> bool:
    if existing.source in LIVE_SOURCES and source not in LIVE_SOURCES:
        return False
    return _rank(availability, source) > _rank(existing.availability, existing.source)


def _conflicts(
    existing: MessageMedia, ref: MediaRef, availability: MediaAvailability, source: MediaSource
) -> bool:
    """Mesma prioridade, as duas com identificador, identificadores diferentes: não há como escolher."""
    return (
        availability is MediaAvailability.REFERENCED
        and existing.availability is MediaAvailability.REFERENCED
        and _rank(availability, source) == _rank(existing.availability, existing.source)
        and ref.media_id != existing.media_id
    )


async def _record_conflict(
    session: AsyncSession, message_id: int, existing: MessageMedia, source: MediaSource
) -> None:
    """M8.6: mantém a referência gravada (estado seguro), põe a mensagem em revisão e audita. Sem os ids."""
    await session.execute(
        update(Message)
        .where(Message.id == message_id)
        .values(
            needs_review=True,
            review_reason=func.coalesce(Message.review_reason, MEDIA_CONFLICT_REVIEW),
        )
        .execution_options(synchronize_session=False)
    )
    await log_action(
        session,
        None,
        "message_media.conflict",
        "message",
        message_id,
        {"kept_source": existing.source.value, "ignored_source": source.value},
    )
    logger.warning("message_media_conflict", message_id=message_id)


async def record_media(
    session: AsyncSession,
    message_id: int,
    ref: MediaRef | None,
    source: MediaSource,
    *,
    caption: str | None = None,
) -> bool:
    """Grava ou melhora a descrição da mídia. Devolve True se algo mudou."""
    if ref is None:
        return False
    availability = MediaAvailability(ref.availability)
    values = {
        "kind": ref.kind,
        "availability": availability,
        "reason": MediaReason(ref.reason) if ref.reason else None,
        "media_id": ref.media_id,
        "mime_type": ref.mime_type,
        "sha256": ref.sha256,
        "filename": ref.filename,
        "source": source,
    }
    created = await session.scalar(
        insert(MessageMedia)
        .values(message_id=message_id, **values)
        .on_conflict_do_nothing(index_elements=[MessageMedia.message_id])
        .returning(MessageMedia.id)
    )
    if created is None:
        existing = await session.scalar(
            select(MessageMedia).where(MessageMedia.message_id == message_id).with_for_update()
        )
        assert existing is not None
        if not _replaces(existing, availability, source):
            if _conflicts(existing, ref, availability, source):
                await _record_conflict(session, message_id, existing, source)
            return False
        await session.execute(
            update(MessageMedia)
            .where(MessageMedia.id == existing.id)
            .values(**values, updated_at=func.now())
            .execution_options(synchronize_session=False)
        )
    if availability is MediaAvailability.REFERENCED and ref.kind:
        # Só a linha do histórico: o tipo real substitui o marcador; a legenda entra se o corpo estiver vazio.
        await session.execute(
            update(Message)
            .where(
                Message.id == message_id,
                Message.origin == MessageOrigin.HISTORY,
                Message.type == MessageType.MEDIA_PLACEHOLDER,
            )
            .values(type=MessageType(ref.kind), body=func.coalesce(Message.body, caption))
            .execution_options(synchronize_session=False)
        )
    return True


async def record_media_for_wamid(
    session: AsyncSession,
    wamid: str,
    ref: MediaRef | None,
    source: MediaSource,
    *,
    caption: str | None = None,
) -> bool:
    """Reentrega do histórico (evento `hi:` já existe): só melhora mensagem que ainda é do histórico."""
    if ref is None:
        return False
    message_id = await session.scalar(
        select(Message.id).where(Message.wamid == wamid, Message.origin == MessageOrigin.HISTORY)
    )
    if message_id is None:
        return False
    return await record_media(session, message_id, ref, source, caption=caption)
