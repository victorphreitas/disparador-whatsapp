"""Aplicação do histórico canônico (M8.2): um único caminho de projeção para webhook e arquivo.

webhook (Meta ou F2) ─┐
                      ├─► chunk canônico ─► IDENTIDADE DO CANAL ─► chunk registrado ─► apply_history
arquivo canônico ─────┘                                                                 └─► checkpoint

Identidade do canal (além da FK composta do M8.1): o canal que o PAYLOAD declara (phone_number_id, WABA,
número do negócio) é conferido contra o canal configurado (webhook) ou o da importação (arquivo).
- divergência comprovada → recusa (webhook: quarentena channel_mismatch; arquivo: importação `failed`);
- sem phone_number_id, ou canal não configurado → sem prova → recusa (webhook: quarentena invalid_format,
  reenfileirável depois de corrigir; arquivo: `failed`).
Nada é aplicado antes da conferência de TODOS os chunks do envelope/arquivo.

Idempotência: chunk por (importação, SHA do elemento canônico); mensagem por `wa_events.event_key`
(`hi:{wamid}`) e `messages.wamid`. O mesmo conteúdo em formato Meta, F2 ou arquivo dá o mesmo resultado.
Nada aqui faz commit; logs e erros só com ids, contagens e códigos.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import get_logger
from app.models import HistoryImport, HistoryImportChunk, HistoryImportRaw, WaEvent
from app.models.enums import (
    HistoryChunkStatus,
    HistoryImportStatus,
    MediaSource,
    Provider,
    WaEventKind,
    WaEventResult,
)
from app.services.history_canonical import (
    CanonicalChunk,
    ChannelEvidence,
    ExpectedChannel,
    IdentityProblem,
    canonical_file_chunks,
    configured_channel,
    error_events,
    identity_problem,
    message_events,
)
from app.services.history_imports import (
    FILE_SOURCES,
    Channel,
    ChunkCounts,
    HistoryImportError,
    add_chunk,
    checkpoint,
    fail_import,
    mark_validated,
    next_pending_chunk,
    open_webhook_import,
)
from app.services.inbound import apply_history
from app.services.message_media import record_media_for_wamid
from app.webhooks.parser import HistoryInfo, InvalidEnvelope, ParsedEvent, canonical_hash

logger = get_logger(__name__)

# Tolerância de relógio para horários de mensagens do histórico (sempre passadas).
HISTORY_MAX_FUTURE = timedelta(minutes=10)
IMPORT_CATEGORY = "import_category"


class HistoryChannelRefused(Exception):
    """O histórico não prova pertencer ao canal. Só o código curto, nunca um valor recebido."""

    def __init__(self, problem: IdentityProblem) -> None:
        super().__init__(problem.code)
        self.problem = problem


@dataclass
class HistoryCounts:
    chunks: int = 0
    duplicate_chunks: int = 0
    items: dict[str, int] = field(default_factory=dict)

    def add(self, counts: ChunkCounts) -> None:
        for name, value in (
            ("new", counts.new),
            ("duplicate_live", counts.duplicate_live),
            ("duplicate_import", counts.duplicate_import),
            ("invalid", counts.invalid),
            ("unknown_direction", counts.unknown_direction),
        ):
            self.items[name] = self.items.get(name, 0) + value

    def as_log(self) -> dict[str, int]:
        return {
            "history_chunks": self.chunks,
            "history_duplicate_chunks": self.duplicate_chunks,
            **{f"history_{name}": value for name, value in self.items.items()},
        }


def _import_channel(settings: Settings, expected: ExpectedChannel) -> Channel:
    return Channel(
        Provider(settings.wa_provider), expected.phone_number_id, expected.waba_id, expected.display_number
    )


def check_identity(chunks: list[CanonicalChunk], expected: ExpectedChannel | None) -> None:
    if expected is None:
        raise HistoryChannelRefused(IdentityProblem("history_channel_unconfigured", False))
    for chunk in chunks:
        problem = identity_problem(chunk.channel, expected)
        if problem is not None:
            raise HistoryChannelRefused(problem)


async def claim_event(
    session: AsyncSession,
    parsed: ParsedEvent,
    *,
    webhook_event_id: int | None = None,
    history_chunk_id: int | None = None,
) -> WaEvent | None:
    """Insere o evento lógico; None se a mesma event_key já existe (idempotência). Origem: exatamente uma."""
    event_id = await session.scalar(
        insert(WaEvent)
        .values(
            webhook_event_id=webhook_event_id,
            history_chunk_id=history_chunk_id,
            event_key=parsed.key,
            kind=parsed.kind,
            wamid=parsed.wamid,
            occurred_at=parsed.occurred_at,
            result=WaEventResult.RECORDED,
            detail=parsed.detail,
            data=parsed.data,
        )
        .on_conflict_do_nothing(index_elements=[WaEvent.event_key])
        .returning(WaEvent.id)
    )
    if event_id is None:
        return None
    return await session.get(WaEvent, event_id)


async def apply_canonical_chunk(
    session: AsyncSession,
    settings: Settings,
    imp: HistoryImport,
    chunk_row: HistoryImportChunk,
    chunk: CanonicalChunk,
    *,
    webhook_event_id: int | None = None,
    limit: int | None = None,
    now: datetime | None = None,
) -> ChunkCounts:
    """Projeta até `limit` mensagens do chunk A PARTIR DO CHECKPOINT e avança o checkpoint, na MESMA
    transação (M8.3: um lote = uma transação). Sem `limit`, o chunk inteiro.

    Mensagem com horário no futuro (além de HISTORY_MAX_FUTURE) é item inválido: o histórico é passado, e um
    horário assim empurraria `last_message_at` da conversa para frente. A chave `hi:{wamid}` não é gasta,
    então    uma cópia correta ainda pode entrar depois."""
    if chunk_row.sha256 != chunk.sha256 or chunk_row.channel_id != imp.channel_id:
        raise HistoryImportError(
            "history_chunk_changed", "O trecho do histórico não confere com o registrado."
        )
    origin = (
        {"webhook_event_id": webhook_event_id} if webhook_event_id else {"history_chunk_id": chunk_row.id}
    )
    horizon = (now or datetime.now(UTC)) + HISTORY_MAX_FUTURE
    events = message_events(chunk)
    start = chunk_row.item_offset
    stop = len(events) if limit is None else min(len(events), start + limit)
    new = duplicate_live = duplicate_import = invalid = unknown_direction = 0
    for parsed in events[start:stop]:
        if (
            parsed.kind is WaEventKind.HISTORY
            and parsed.occurred_at is not None
            and parsed.occurred_at > horizon
        ):
            parsed = ParsedEvent(
                WaEventKind.INVALID,
                f"iv:{canonical_hash(parsed.data)}",
                parsed.data,
                detail="history_timestamp_future",
            )
        event = await claim_event(session, parsed, **origin)
        if parsed.kind is WaEventKind.INVALID:
            if event is not None:
                event.result = WaEventResult.INVALID
            invalid += 1
            continue
        if event is None:
            duplicate_import += 1
            if isinstance(parsed.info, HistoryInfo):
                # Reentrega: o evento já existe, mas pode trazer a referência que faltava (M8.5).
                source = MediaSource.HISTORY_WEBHOOK if webhook_event_id else MediaSource.HISTORY_FILE
                await record_media_for_wamid(
                    session, parsed.info.id, parsed.info.media, source, caption=parsed.info.text
                )
            continue
        assert isinstance(parsed.info, HistoryInfo)
        result = await apply_history(session, settings, event, parsed.info, history_import_id=imp.id)
        event.result = result.projection.result
        event.detail = result.projection.detail[:64] if result.projection.detail else None
        # Categoria do item no checkpoint: permite conferir contagens × linhas (relatório do M8.3/M8.4).
        event.data = {**event.data, IMPORT_CATEGORY: result.category}
        await session.flush()
        if result.category == "new":
            new += 1
            unknown_direction += int(result.unknown_direction)
        elif result.category == "duplicate_live":
            duplicate_live += 1
        elif result.category == "duplicate_import":
            duplicate_import += 1
        else:
            invalid += 1
    if start == 0:
        for error in error_events(chunk):
            await claim_event(session, error, **origin)
    counts = ChunkCounts(new, duplicate_live, duplicate_import, invalid, unknown_direction)
    await checkpoint(session, chunk_row.id, counts)
    return counts


# ---------------- webhook ----------------


async def ingest_webhook_history(
    session: AsyncSession, settings: Settings, webhook_event_id: int, chunks: list[CanonicalChunk]
) -> HistoryCounts:
    """Chunks de UM envelope de webhook já autenticado. Recusa (HistoryChannelRefused) antes de qualquer
    efeito."""
    expected = configured_channel(settings)
    check_identity(chunks, expected)
    assert expected is not None
    imp = (await open_webhook_import(session, channel=_import_channel(settings, expected))).row
    totals = HistoryCounts()
    for chunk in chunks:
        registered = await add_chunk(
            session,
            imp.id,
            channel_id=chunk.channel.phone_number_id or "",
            sha256=chunk.sha256,
            item_count=chunk.item_count,
            phase=chunk.phase,
            chunk_order=chunk.chunk_order,
            progress=chunk.progress,
            declined=chunk.declined,
            provider_errors=len(chunk.errors),
            webhook_event_id=webhook_event_id,
        )
        if registered.row.status is not HistoryChunkStatus.PENDING:
            totals.duplicate_chunks += 1  # reentrega: o chunk já foi aplicado
            continue
        totals.chunks += 1
        totals.add(
            await apply_canonical_chunk(
                session, settings, imp, registered.row, chunk, webhook_event_id=webhook_event_id
            )
        )
    return totals


# ---------------- arquivo canônico (o leitor do Hub continua pendente) ----------------


@dataclass(frozen=True)
class FileValidation:
    ok: bool
    code: str | None = None
    chunks: int = 0
    messages: int = 0


async def _file_document(
    session: AsyncSession, imp: HistoryImport
) -> tuple[ChannelEvidence, list[CanonicalChunk]]:
    raw = await session.get(HistoryImportRaw, imp.id)
    if raw is None:
        raise InvalidEnvelope("history_file_bytes_missing")
    return canonical_file_chunks(raw.body)


async def validate_file_import(session: AsyncSession, import_id: int) -> FileValidation:
    """Lê os bytes guardados, confere FORMA e CANAL e registra os chunks. Falha → importação `failed` com o
    código (o chamador faz commit), sem nenhum chunk nem mensagem."""
    imp = await session.get(HistoryImport, import_id, with_for_update=True, populate_existing=True)
    if imp is None or imp.source not in FILE_SOURCES:
        raise HistoryImportError("history_import_not_file", "Esta importação de histórico não é de arquivo.")
    if imp.status is not HistoryImportStatus.RECEIVED:
        raise HistoryImportError(
            "history_import_invalid_transition", "A importação já foi validada ou encerrada."
        )
    try:
        evidence, chunks = await _file_document(session, imp)
        expected = ExpectedChannel(imp.channel_id, imp.channel_waba_id, imp.channel_display_number)
        problem = identity_problem(evidence, expected)
        if problem is not None:
            raise HistoryChannelRefused(problem)
        check_identity(chunks, expected)
    except InvalidEnvelope as exc:
        return await _refuse_file(session, imp, exc.code)
    except HistoryChannelRefused as exc:
        return await _refuse_file(session, imp, exc.problem.code)
    distinct: dict[str, CanonicalChunk] = {}
    for chunk in chunks:
        distinct.setdefault(chunk.sha256, chunk)
    for chunk in distinct.values():
        await add_chunk(
            session,
            imp.id,
            channel_id=chunk.channel.phone_number_id or "",
            sha256=chunk.sha256,
            item_count=chunk.item_count,
            phase=chunk.phase,
            chunk_order=chunk.chunk_order,
            progress=chunk.progress,
            declined=chunk.declined,
            provider_errors=len(chunk.errors),
        )
    messages = sum(chunk.item_count for chunk in distinct.values())
    await mark_validated(session, imp.id, chunk_count=len(distinct), message_count=messages)
    return FileValidation(True, chunks=len(distinct), messages=messages)


async def _refuse_file(session: AsyncSession, imp: HistoryImport, code: str) -> FileValidation:
    logger.warning("history_file_refused", import_id=imp.id, code=code)
    await fail_import(session, imp.id, code)
    return FileValidation(False, code)


async def apply_next_file_chunk(
    session: AsyncSession,
    settings: Settings,
    import_id: int,
    chunks: dict[str, CanonicalChunk] | None = None,
    *,
    batch_size: int | None = None,
    now: datetime | None = None,
) -> ChunkCounts | None:
    """Aplica o próximo LOTE (até `batch_size` mensagens; sem ele, o chunk inteiro) do primeiro chunk pendente
    por ordem de chegada, numa importação `applying`. None = nada pendente. Não faz commit: um lote, uma
    transação (o orquestrador é services/history_import_runner).

    O canal da importação precisa ser o canal configurado AGORA: um arquivo de outro número nunca é aplicado
    neste ambiente."""
    imp = await session.get(HistoryImport, import_id, with_for_update=True, populate_existing=True)
    if imp is None or imp.source not in FILE_SOURCES or imp.status is not HistoryImportStatus.APPLYING:
        raise HistoryImportError(
            "history_import_not_applying", "A importação de histórico não está em aplicação."
        )
    expected = configured_channel(settings)
    declared = ChannelEvidence(imp.channel_id, imp.channel_waba_id, imp.channel_display_number)
    if expected is None or identity_problem(declared, expected) is not None:
        raise HistoryImportError(
            "history_import_other_channel",
            "A importação é de outro canal que o configurado: nada foi aplicado.",
        )
    chunk_row = await next_pending_chunk(session, imp.id)
    if chunk_row is None:
        return None
    by_sha = (
        chunks
        if chunks is not None
        else {chunk.sha256: chunk for chunk in (await _file_document(session, imp))[1]}
    )
    chunk = by_sha.get(chunk_row.sha256)
    if chunk is None:
        raise HistoryImportError(
            "history_chunk_changed", "O trecho do histórico não confere com o registrado."
        )
    return await apply_canonical_chunk(session, settings, imp, chunk_row, chunk, limit=batch_size, now=now)
