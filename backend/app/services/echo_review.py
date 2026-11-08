"""Reprojeção de echoes em revisão (M8.7).

Um echo que ficou em `needs_review` (canal ou remetente sem prova, destino não identificado, tipo fora do
contrato, conteúdo divergente para o mesmo id) NÃO é descartado: o evento lógico guarda o item em
`wa_events.data` e aponta para o envelope em `webhook_events` (JSONB preservado). Esta função relê o envelope,
reconstrói o MESMO evento (mesma `event_key`) e aplica de novo `apply_echo` com o código e a configuração
atuais. Uso típico: depois de configurar o canal, ou de uma versão que passe a entender edição/revogação.

Garantias:
- só eventos de echo em revisão; um por vez, cada um no seu SAVEPOINT (falha não desfaz os outros);
- idempotente: reprojetar de novo um echo já aplicado não duplica mensagem (`messages.wamid` UNIQUE e a regra
  de echo repetido);
- envelope ausente ou que não reproduz a chave → o evento continua em revisão, contado como `unparsable`;
- logs só com ids e contagens.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import get_logger
from app.models import WaEvent, WebhookEvent
from app.models.enums import WaEventKind, WaEventResult
from app.services.inbound import apply_echo
from app.webhooks.parser import EchoInfo, InvalidEnvelope, canonical_hash, parse

logger = get_logger(__name__)


async def reproject_review_echoes(
    session: AsyncSession, settings: Settings, *, limit: int = 100
) -> dict[str, int]:
    """Reaplica até `limit` echoes em revisão. Não faz commit (quem chama decide a transação)."""
    events = list(
        await session.scalars(
            select(WaEvent)
            .where(WaEvent.kind == WaEventKind.ECHO, WaEvent.result == WaEventResult.NEEDS_REVIEW)
            .order_by(WaEvent.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    counts = {"examined": 0, "unparsable": 0, "still_review": 0, "applied": 0}
    for event in events:
        counts["examined"] += 1
        info = await _rebuild(session, event)
        if info is None:
            counts["unparsable"] += 1
            continue
        async with session.begin_nested():
            projection = await apply_echo(session, settings, event, info)
            event.result = projection.result
            event.detail = projection.detail[:64] if projection.detail else None
            await session.flush()
        counts["still_review" if projection.result is WaEventResult.NEEDS_REVIEW else "applied"] += 1
    logger.info("echo_reprojection", **counts)
    return counts


async def _rebuild(session: AsyncSession, event: WaEvent) -> EchoInfo | None:
    if event.webhook_event_id is None:
        return None
    envelope = await session.get(WebhookEvent, event.webhook_event_id)
    if envelope is None:
        return None
    try:
        parsed = parse(envelope.payload, include_history=False)
    except InvalidEnvelope:
        return None
    for candidate in parsed:
        if not isinstance(candidate.info, EchoInfo):
            continue
        # Chave atual, ou chave antiga `ec:{id}` (anterior ao M8.7) com o mesmo item.
        if candidate.key == event.event_key or canonical_hash(candidate.data) == canonical_hash(event.data):
            return candidate.info
    return None
