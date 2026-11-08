"""Ciclo de vida de uma importação de histórico (M8.1): registro idempotente, chunks, checkpoints, retomada.

Não lê nem projeta mensagens (M8.2/M8.3): só guarda e controla os metadados. Nada faz commit; o chamador
decide a transação (uma por chunk ou sub-lote, no M8.3). Erros, logs e auditoria levam só ids, contagens e
códigos curtos: nunca telefone, texto, token ou wamid.
"""

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.logging import get_logger
from app.models import HistoryImport, HistoryImportChunk, HistoryImportRaw, User
from app.models.enums import (
    HistoryChunkStatus,
    HistoryImportStatus,
    HistoryProviderStatus,
    HistorySource,
    Provider,
)
from app.services.audit import log_action
from app.services.history_completeness import ChunkFacts, assess_provider
from app.webhooks.parser import canonical_hash

logger = get_logger(__name__)

S = HistoryImportStatus
TRANSITIONS: dict[HistoryImportStatus, frozenset[HistoryImportStatus]] = {
    S.RECEIVED: frozenset({S.VALIDATED, S.FAILED, S.ABORTED}),
    S.VALIDATED: frozenset({S.APPLYING, S.ABORTED}),
    S.APPLYING: frozenset({S.APPLIED, S.FAILED, S.ABORTED}),
    S.FAILED: frozenset({S.APPLYING, S.ABORTED}),
    S.APPLIED: frozenset({S.RECONCILED}),
    S.RECONCILED: frozenset(),
    S.ABORTED: frozenset(),
}
TERMINAL = frozenset({S.APPLIED, S.RECONCILED, S.ABORTED})
FILE_SOURCES = frozenset({HistorySource.HUB_FILE, HistorySource.SYNTHETIC_FILE})


class HistoryImportError(AppError):
    """Código estável + mensagem em português, sem nenhum valor recebido."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code, message, status_code=409)


@dataclass(frozen=True)
class Channel:
    """Canal de origem do histórico, como configurado (e conferido contra o envelope/arquivo)."""

    provider: Provider
    channel_id: str  # phone_number_id
    waba_id: str | None = None
    display_number: str | None = None  # número do NEGÓCIO, não de cliente


@dataclass(frozen=True)
class ChunkCounts:
    """Itens processados num checkpoint. Cada item em exatamente uma categoria; unknown_direction ⊆ new."""

    new: int = 0
    duplicate_live: int = 0
    duplicate_import: int = 0
    invalid: int = 0
    unknown_direction: int = 0

    @property
    def total(self) -> int:
        return self.new + self.duplicate_live + self.duplicate_import + self.invalid


@dataclass(frozen=True)
class Registered[T]:
    row: T
    created: bool


@dataclass(frozen=True)
class ResumePoint:
    chunk_id: int
    ordinal: int
    item_offset: int


def _now() -> datetime:
    return datetime.now(UTC)


def chunk_sha256(canonical: dict[str, Any]) -> str:
    """Hash do chunk canônico (§5.1): o mesmo conteúdo em bytes ou lotes diferentes tem o mesmo hash."""
    return canonical_hash(canonical)


async def _audit(
    session: AsyncSession, user: User | None, action: str, imp: HistoryImport, **data: Any
) -> None:
    await log_action(session, user, action, "history_import", imp.id, {"source": imp.source.value, **data})


async def _transition(
    session: AsyncSession,
    imp: HistoryImport,
    target: HistoryImportStatus,
    *,
    user: User | None = None,
    error_code: str | None = None,
) -> None:
    current = imp.status
    if target not in TRANSITIONS[current]:
        raise HistoryImportError(
            "history_import_invalid_transition", "Mudança de estado da importação de histórico não permitida."
        )
    imp.status = target
    if target is S.FAILED:
        imp.error_code = error_code or "unknown_error"
    elif target is S.APPLYING:
        imp.error_code = None
        imp.started_at = imp.started_at or _now()
    if target in TERMINAL:
        imp.finished_at = _now()
    await session.flush()
    details: dict[str, Any] = {"from": current.value, "to": target.value}
    if target is S.FAILED:
        details["error_code"] = imp.error_code  # M8.4: a retomada limpa o error_code; a auditoria guarda
    await _audit(session, user, "history_import.transition", imp, **details)
    logger.info("history_import_transition", import_id=imp.id, source=imp.source.value, to=target.value)


async def _locked(session: AsyncSession, import_id: int) -> HistoryImport:
    imp = await session.get(HistoryImport, import_id, with_for_update=True, populate_existing=True)
    if imp is None:
        raise HistoryImportError("history_import_not_found", "Importação de histórico não encontrada.")
    return imp


# ---------------- registro (nível 1 da idempotência) ----------------


async def register_file(
    session: AsyncSession,
    *,
    channel: Channel,
    source: HistorySource,
    body: bytes,
    onboarded_at: datetime | None = None,
    user: User | None = None,
) -> Registered[HistoryImport]:
    """Guarda os bytes do arquivo. O mesmo arquivo no mesmo canal devolve a importação existente; o mesmo
    arquivo em OUTRO canal é recusado (um histórico nunca é associado em silêncio ao canal errado)."""
    if source not in FILE_SOURCES:
        raise HistoryImportError(
            "history_import_source_not_file", "Esta fonte de histórico não é um arquivo."
        )
    digest = hashlib.sha256(body).hexdigest()
    # Serializa o registro do mesmo arquivo (inclusive em canais diferentes) nesta transação.
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"history_file:{digest}"})
    existing = (await session.scalars(select(HistoryImport).where(HistoryImport.file_sha256 == digest))).all()
    if any(row.channel_id != channel.channel_id for row in existing):
        raise HistoryImportError(
            "history_file_other_channel", "Este arquivo de histórico já foi registrado para outro canal."
        )
    if existing:
        return Registered(existing[0], created=False)
    imp = HistoryImport(
        source=source,
        channel_provider=channel.provider,
        channel_id=channel.channel_id,
        channel_waba_id=channel.waba_id,
        channel_display_number=channel.display_number,
        onboarded_at=onboarded_at,
        file_sha256=digest,
        file_bytes=len(body),
        created_by=user.id if user else None,
    )
    session.add(imp)
    await session.flush()
    # expires_at nulo: a D19 não fixou prazo para os bytes do histórico.
    session.add(HistoryImportRaw(import_id=imp.id, body=body, sha256=digest, expires_at=None))
    await session.flush()
    await _audit(session, user, "history_import.register", imp, file_bytes=len(body))
    return Registered(imp, created=True)


async def open_webhook_import(
    session: AsyncSession, *, channel: Channel, onboarded_at: datetime | None = None
) -> Registered[HistoryImport]:
    """A importação aberta do canal para chunks recebidos por webhook (uma por canal até terminar)."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"history_webhook:{channel.channel_id}"}
    )
    open_import = await session.scalar(
        select(HistoryImport)
        .where(
            HistoryImport.channel_id == channel.channel_id,
            HistoryImport.source == HistorySource.WEBHOOK,
            HistoryImport.status.not_in(TERMINAL),
        )
        .order_by(HistoryImport.id)
        .limit(1)
    )
    if open_import is not None:
        return Registered(open_import, created=False)
    imp = HistoryImport(
        source=HistorySource.WEBHOOK,
        channel_provider=channel.provider,
        channel_id=channel.channel_id,
        channel_waba_id=channel.waba_id,
        channel_display_number=channel.display_number,
        onboarded_at=onboarded_at,
    )
    session.add(imp)
    await session.flush()
    await _audit(session, None, "history_import.register", imp)
    return Registered(imp, created=True)


# ---------------- chunks (nível 2) ----------------


async def add_chunk(
    session: AsyncSession,
    import_id: int,
    *,
    channel_id: str,
    sha256: str,
    item_count: int,
    phase: int | None = None,
    chunk_order: int | None = None,
    progress: int | None = None,
    declined: bool = False,
    provider_errors: int = 0,
    webhook_event_id: int | None = None,
) -> Registered[HistoryImportChunk]:
    """Registra um chunk na ordem de CHEGADA (`ordinal`); a ordem da Meta (`phase`, `chunk_order`) é só dado.
    Reentrega do mesmo chunk canônico devolve o existente. Canal diferente do da importação → recusa."""
    imp = await _locked(session, import_id)
    if channel_id != imp.channel_id:
        logger.warning("history_chunk_channel_mismatch", import_id=imp.id)
        raise HistoryImportError(
            "history_channel_mismatch",
            "O histórico recebido é de outro canal: nada foi associado a esta importação.",
        )
    allowed = {S.RECEIVED} if imp.source in FILE_SOURCES else {S.RECEIVED, S.VALIDATED, S.APPLYING, S.FAILED}
    if imp.status not in allowed:
        raise HistoryImportError(
            "history_import_closed", "A importação de histórico não aceita novos trechos neste estado."
        )
    existing = await session.scalar(
        select(HistoryImportChunk).where(
            HistoryImportChunk.import_id == imp.id, HistoryImportChunk.sha256 == sha256
        )
    )
    if existing is not None:
        return Registered(existing, created=False)
    ordinal = await session.scalar(
        select(func.coalesce(func.max(HistoryImportChunk.ordinal) + 1, 0)).where(
            HistoryImportChunk.import_id == imp.id
        )
    )
    chunk = HistoryImportChunk(
        import_id=imp.id,
        channel_id=channel_id,
        ordinal=int(ordinal or 0),
        phase=phase,
        chunk_order=chunk_order,
        progress=progress,
        declined=declined,
        provider_error_count=provider_errors,
        sha256=sha256,
        item_count=item_count,
        webhook_event_id=webhook_event_id,
    )
    session.add(chunk)
    if progress is not None and (imp.progress_max is None or progress > imp.progress_max):
        imp.progress_max = progress
    await session.flush()
    return Registered(chunk, created=True)


async def mark_validated(
    session: AsyncSession, import_id: int, *, chunk_count: int, message_count: int
) -> None:
    """Fixa as contagens declaradas do arquivo e confere que batem com os chunks registrados."""
    imp = await _locked(session, import_id)
    found = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(HistoryImportChunk.item_count), 0)).where(
                HistoryImportChunk.import_id == imp.id
            )
        )
    ).one()
    if (int(found[0]), int(found[1])) != (chunk_count, message_count):
        raise HistoryImportError(
            "history_counts_mismatch", "As contagens do arquivo não batem com os trechos registrados."
        )
    imp.chunk_count, imp.message_count = chunk_count, message_count
    await _transition(session, imp, S.VALIDATED)


# ---------------- aplicação, checkpoints e retomada ----------------


async def begin_apply(session: AsyncSession, import_id: int, *, user: User | None = None) -> HistoryImport:
    """VALIDATED ou FAILED → APPLYING. Já em APPLYING (retomada depois de queda) → segue. Outra importação do
    mesmo canal em aplicação → recusa (índice único parcial no banco)."""
    imp = await _locked(session, import_id)
    if imp.status is S.APPLYING:
        return imp
    if imp.status is S.FAILED and imp.chunk_count is None:
        # Falhou antes de validar (formato, canal): não há o que aplicar.
        raise HistoryImportError(
            "history_import_not_validated", "A importação de histórico não foi validada: nada a aplicar."
        )
    try:
        async with session.begin_nested():
            await _transition(session, imp, S.APPLYING, user=user)
    except IntegrityError:
        raise HistoryImportError(
            "history_import_busy", "Já existe uma importação de histórico em aplicação para este canal."
        ) from None
    return imp


async def next_pending_chunk(session: AsyncSession, import_id: int) -> HistoryImportChunk | None:
    """O próximo chunk a aplicar, por ordem de chegada; travado para esta transação."""
    return await session.scalar(
        select(HistoryImportChunk)
        .where(
            HistoryImportChunk.import_id == import_id, HistoryImportChunk.status == HistoryChunkStatus.PENDING
        )
        .order_by(HistoryImportChunk.ordinal)
        .limit(1)
        .with_for_update(skip_locked=True)
    )


async def resume_point(session: AsyncSession, import_id: int) -> ResumePoint | None:
    chunk = await session.scalar(
        select(HistoryImportChunk)
        .where(
            HistoryImportChunk.import_id == import_id, HistoryImportChunk.status == HistoryChunkStatus.PENDING
        )
        .order_by(HistoryImportChunk.ordinal)
        .limit(1)
    )
    return None if chunk is None else ResumePoint(chunk.id, chunk.ordinal, chunk.item_offset)


async def checkpoint(session: AsyncSession, chunk_id: int, counts: ChunkCounts) -> HistoryImportChunk:
    """Avança o checkpoint do chunk na MESMA transação das projeções dos itens. Queda antes do commit desfaz
    os dois juntos: a retomada recomeça deste offset, sem pular nem repetir item."""
    chunk = await session.get(HistoryImportChunk, chunk_id, with_for_update=True, populate_existing=True)
    if chunk is None or chunk.status is not HistoryChunkStatus.PENDING:
        raise HistoryImportError("history_chunk_not_pending", "Este trecho do histórico não está pendente.")
    if chunk.item_offset + counts.total > chunk.item_count or counts.unknown_direction > counts.new:
        raise HistoryImportError("history_checkpoint_overflow", "Checkpoint além dos itens do trecho.")
    chunk.item_offset += counts.total
    chunk.new_count += counts.new
    chunk.duplicate_live_count += counts.duplicate_live
    chunk.duplicate_import_count += counts.duplicate_import
    chunk.invalid_count += counts.invalid
    chunk.unknown_direction_count += counts.unknown_direction
    if chunk.item_offset == chunk.item_count:
        chunk.status = HistoryChunkStatus.APPLIED
        chunk.applied_at = _now()
    await session.flush()
    return chunk


async def mark_chunk_invalid(session: AsyncSession, chunk_id: int, error_code: str) -> None:
    chunk = await session.get(HistoryImportChunk, chunk_id, with_for_update=True, populate_existing=True)
    if chunk is None or chunk.status is not HistoryChunkStatus.PENDING:
        raise HistoryImportError("history_chunk_not_pending", "Este trecho do histórico não está pendente.")
    chunk.status = HistoryChunkStatus.INVALID
    chunk.error_code = error_code[:64]
    await session.flush()


def chunk_facts(chunks: list[HistoryImportChunk]) -> list[ChunkFacts]:
    return [
        ChunkFacts(
            sha256=c.sha256,
            phase=c.phase,
            chunk_order=c.chunk_order,
            progress=c.progress,
            declined=c.declined,
            provider_errors=c.provider_error_count,
            item_count=c.item_count,
        )
        for c in chunks
    ]


def provider_status(chunks: list[HistoryImportChunk]) -> HistoryProviderStatus:
    """Completude do PROVEDOR (§3.7 B), separada da técnica (regras em history_completeness)."""
    return assess_provider(chunk_facts(chunks), final=True).state


async def finish_apply(session: AsyncSession, import_id: int, *, user: User | None = None) -> HistoryImport:
    """APPLYING → APPLIED só com todos os chunks encerrados. Registra o que o provedor entregou."""
    imp = await _locked(session, import_id)
    if S.APPLIED not in TRANSITIONS[imp.status]:
        await _transition(session, imp, S.APPLIED)  # recusa com o erro de transição, antes de olhar chunks
    chunks = list(
        (
            await session.scalars(select(HistoryImportChunk).where(HistoryImportChunk.import_id == imp.id))
        ).all()
    )
    if any(chunk.status is HistoryChunkStatus.PENDING for chunk in chunks):
        raise HistoryImportError(
            "history_import_incomplete", "Ainda há trechos do histórico pendentes: retome a importação."
        )
    imp.provider_status = provider_status(chunks)
    await _transition(session, imp, S.APPLIED, user=user)
    return imp


async def fail_import(session: AsyncSession, import_id: int, error_code: str) -> None:
    imp = await _locked(session, import_id)
    await _transition(session, imp, S.FAILED, error_code=error_code[:64])


async def abort_import(session: AsyncSession, import_id: int, *, user: User) -> None:
    imp = await _locked(session, import_id)
    await _transition(session, imp, S.ABORTED, user=user)
