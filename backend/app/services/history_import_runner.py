"""Orquestração da importação de arquivo canônico (M8.3): verificação, lotes, checkpoints e retomada.

Etapas (cada uma na sua transação; nada é aplicado antes da 2):
1. `check_file` (puro, sem banco): integridade (SHA-256, opcionalmente o esperado), FORMA canônica e
   IDENTIDADE do canal declarado contra o canal configurado. Qualquer problema → recusa, e NADA é gravado
   (nem os bytes: histórico de outro canal não entra neste banco).
2. registro (bytes + SHA, idempotente por canal + SHA) e validação (chunks registrados, contagens fixadas).
3. aplicação em LOTES de até `batch_size` mensagens: um lote = uma transação = um checkpoint. Queda no meio
   desfaz só o lote aberto; a retomada recomeça do checkpoint, sem pular nem repetir item.
4. encerramento (`applied`, status do provedor) e relatório com conferência contagens × linhas.

Concorrência: uma trava de sessão (`pg_try_advisory_lock`) por CANAL, presa numa conexão dedicada durante toda
a execução; outra execução no mesmo canal é recusada na hora (`history_import_busy`). Queda do processo solta
a trava junto com a conexão. Além disso o banco garante uma importação `applying` por canal (M8.1).

Logs e relatório: só ids, contagens, códigos e o SHA do arquivo. Nunca telefone, wamid, texto ou nome.
"""

import hashlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.core.logging import get_logger
from app.models import (
    AuditLog,
    HistoryImport,
    HistoryImportChunk,
    HistoryImportRaw,
    Message,
    MessageMedia,
    SuppressionCandidate,
    WaEvent,
)
from app.models.enums import (
    CandidateAutoResolution,
    CandidateStatus,
    HistoryChunkStatus,
    HistoryImportStatus,
    HistorySource,
    MessageDirection,
    Provider,
    WaEventKind,
)
from app.services.history_apply import (
    HISTORY_MAX_FUTURE,
    IMPORT_CATEGORY,
    HistoryChannelRefused,
    apply_next_file_chunk,
    check_identity,
    configured_channel,
    validate_file_import,
)
from app.services.history_canonical import (
    CanonicalChunk,
    ExpectedChannel,
    canonical_file_chunks,
    identity_problem,
    message_events,
)
from app.services.history_completeness import ChunkFacts, ProviderAssessment, assess_provider
from app.services.history_imports import (
    Channel,
    HistoryImportError,
    begin_apply,
    chunk_facts,
    fail_import,
    finish_apply,
    register_file,
)
from app.services.suppression_candidates import block_summary
from app.webhooks.parser import HistoryInfo, InvalidEnvelope

logger = get_logger(__name__)

DEFAULT_BATCH_SIZE = 500
MAX_BATCH_SIZE = 5000
# Ganchos de teste: "after_batch" (dentro da transação do lote, antes do commit) e "between_batches".
FaultHook = Callable[[str, int], Awaitable[None]]


def _utcnow() -> datetime:
    return datetime.now(UTC)


# ---------------- 1. verificação (sem banco) ----------------


@dataclass(frozen=True)
class FileCheck:
    ok: bool
    code: str | None
    sha256: str
    bytes: int
    chunks: int = 0
    distinct_chunks: int = 0
    repeated_chunk_items: int = 0  # itens de chunks repetidos no arquivo (mesmo SHA): registrados uma vez
    messages: int = 0
    invalid_items: int = 0
    future_items: int = 0
    unknown_fields: list[str] = field(default_factory=list)
    first_at: str | None = None
    last_at: str | None = None
    provider: ProviderAssessment | None = None
    media: dict[str, int] = field(default_factory=dict)

    @property
    def content(self) -> str | None:
        """Recusado → None. Válido: `messages`, `no_messages` (chunks sem mensagem) ou `no_chunks`."""
        if not self.ok:
            return None
        return "messages" if self.messages else ("no_messages" if self.distinct_chunks else "no_chunks")

    def as_report(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "code": self.code,
            "content": self.content,
            "file_sha256": self.sha256,
            "file_bytes": self.bytes,
            "chunks": {
                "in_file": self.chunks,
                "distinct": self.distinct_chunks,
                "repeated_items": self.repeated_chunk_items,
            },
            "messages": {
                "in_file": self.messages,
                "invalid": self.invalid_items,
                "timestamp_in_future": self.future_items,
            },
            "unknown_fields": self.unknown_fields,
            "first_at": self.first_at,
            "last_at": self.last_at,
            # Prévia do provedor só pelo arquivo; o relatório da importação recalcula pelos chunks gravados.
            "provider": self.provider.as_report() if self.provider else None,
            "media": self.media or _media_counts([]),
        }


MEDIA_BUCKETS = ("referenced", "unavailable_placeholder", "unavailable_no_media_id", "unknown_type")


def media_bucket(availability: str, reason: str | None) -> str:
    if availability == "referenced":
        return "referenced"
    if availability == "unavailable":
        return "unavailable_placeholder" if reason == "placeholder" else "unavailable_no_media_id"
    return "unknown_type"


def _media_counts(pairs: list[tuple[str, str | None]]) -> dict[str, int]:
    counts = dict.fromkeys(MEDIA_BUCKETS, 0)
    for availability, reason in pairs:
        counts[media_bucket(availability, reason)] += 1
    return counts


def _facts(chunk: CanonicalChunk) -> ChunkFacts:
    return ChunkFacts(
        sha256=chunk.sha256,
        phase=chunk.phase,
        chunk_order=chunk.chunk_order,
        progress=chunk.progress,
        declined=chunk.declined,
        provider_errors=len(chunk.errors),
        item_count=chunk.item_count,
    )


def check_file(
    body: bytes,
    expected: ExpectedChannel | None,
    *,
    expect_sha256: str | None = None,
    now: datetime | None = None,
) -> tuple[FileCheck, list[CanonicalChunk]]:
    """Verificação completa do arquivo, sem banco e sem efeito. Distingue: arquivo fisicamente vazio
    (`history_file_empty`), formato inválido (códigos de forma) e documento válido sem mensagens
    (`content` = `no_messages` ou `no_chunks`, aceito)."""
    digest = hashlib.sha256(body).hexdigest()

    def refused(code: str) -> tuple[FileCheck, list[CanonicalChunk]]:
        return FileCheck(False, code, digest, len(body)), []

    if expect_sha256 is not None and expect_sha256.strip().lower() != digest:
        return refused("history_file_sha256_mismatch")
    if not body.strip():
        return refused("history_file_empty")
    try:
        declared, chunks = canonical_file_chunks(body)
    except InvalidEnvelope as exc:
        return refused(exc.code)
    if expected is None:
        return refused("history_channel_unconfigured")
    problem = identity_problem(declared, expected)
    if problem is not None:
        return refused(problem.code)
    try:
        check_identity(chunks, expected)
    except HistoryChannelRefused as exc:
        return refused(exc.problem.code)
    horizon = (now or _utcnow()) + HISTORY_MAX_FUTURE
    distinct: dict[str, CanonicalChunk] = {}
    for chunk in chunks:
        distinct.setdefault(chunk.sha256, chunk)
    invalid = future = 0
    moments: list[datetime] = []
    unknown: set[str] = set()
    media: list[tuple[str, str | None]] = []
    for chunk in distinct.values():
        unknown.update(chunk.unknown_fields)
        for event in message_events(chunk):
            if event.kind is WaEventKind.INVALID or event.occurred_at is None:
                invalid += 1
                continue
            if isinstance(event.info, HistoryInfo) and event.info.media is not None:
                media.append((event.info.media.availability, event.info.media.reason))
            if event.occurred_at > horizon:
                future += 1
            else:
                moments.append(event.occurred_at)
    messages = sum(chunk.item_count for chunk in distinct.values())
    check = FileCheck(
        ok=True,
        code=None,
        sha256=digest,
        bytes=len(body),
        chunks=len(chunks),
        distinct_chunks=len(distinct),
        repeated_chunk_items=sum(chunk.item_count for chunk in chunks) - messages,
        messages=messages,
        invalid_items=invalid,
        future_items=future,
        unknown_fields=sorted(unknown),
        first_at=min(moments).isoformat() if moments else None,
        last_at=max(moments).isoformat() if moments else None,
        provider=assess_provider([_facts(chunk) for chunk in chunks], final=False),
        media=_media_counts(media),
    )
    return check, chunks


# ---------------- 2-4. execução ----------------


@dataclass
class RunResult:
    outcome: str  # applied | already_applied | refused | failed | busy
    code: str | None = None
    import_id: int | None = None
    batches: int = 0
    report: dict[str, Any] = field(default_factory=dict)

    @property
    def exit_code(self) -> int:
        return 0 if self.outcome in {"applied", "already_applied"} else 2


class ImportRunner:
    def __init__(
        self,
        engine: AsyncEngine,
        settings: Settings,
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
        clock: Callable[[], datetime] = _utcnow,
        fault: FaultHook | None = None,
    ) -> None:
        if not 1 <= batch_size <= MAX_BATCH_SIZE:
            raise ValueError(f"batch_size fora de 1..{MAX_BATCH_SIZE}")
        self._engine = engine
        self._sessionmaker = create_sessionmaker(engine)
        self._settings = settings
        self._batch_size = batch_size
        self._clock = clock
        self._fault = fault

    async def _hook(self, stage: str, value: int) -> None:
        if self._fault is not None:
            await self._fault(stage, value)

    def _channel(self, expected: ExpectedChannel) -> Channel:
        return Channel(
            Provider(self._settings.wa_provider),
            expected.phone_number_id,
            expected.waba_id,
            expected.display_number,
        )

    async def apply_file(
        self, body: bytes, *, onboarded_at: datetime | None = None, expect_sha256: str | None = None
    ) -> RunResult:
        expected = configured_channel(self._settings)
        check, chunks = check_file(body, expected, expect_sha256=expect_sha256, now=self._clock())
        if not check.ok:
            logger.warning("history_import_refused", code=check.code)
            return RunResult("refused", check.code, report={"file": check.as_report()})
        assert expected is not None
        async with self._engine.connect() as lock:
            if not await self._lock(lock, expected.phone_number_id):
                return RunResult("busy", "history_import_busy", report={"file": check.as_report()})
            try:
                async with self._sessionmaker() as session, session.begin():
                    registered = await register_file(
                        session,
                        channel=self._channel(expected),
                        source=HistorySource.SYNTHETIC_FILE,
                        body=body,
                        onboarded_at=onboarded_at,
                    )
                    import_id = registered.row.id
                return await self._drive(import_id, chunks, check)
            finally:
                await self._unlock(lock, expected.phone_number_id)

    async def resume(self, import_id: int) -> RunResult:
        """Retoma pelos bytes GUARDADOS (SHA conferido de novo) a partir do checkpoint."""
        expected = configured_channel(self._settings)
        async with self._sessionmaker() as session:
            imp = await session.get(HistoryImport, import_id)
            raw = await session.get(HistoryImportRaw, import_id)
            if imp is None or raw is None:
                return RunResult("refused", "history_import_not_found", import_id)
            channel_id, stored_sha, body = imp.channel_id, imp.file_sha256, raw.body
        if expected is None or expected.phone_number_id != channel_id:
            return RunResult("refused", "history_import_other_channel", import_id)
        check, chunks = check_file(body, expected, expect_sha256=stored_sha, now=self._clock())
        if not check.ok:
            return RunResult("refused", check.code, import_id, report={"file": check.as_report()})
        async with self._engine.connect() as lock:
            if not await self._lock(lock, channel_id):
                return RunResult("busy", "history_import_busy", import_id)
            try:
                return await self._drive(import_id, chunks, check)
            finally:
                await self._unlock(lock, channel_id)

    async def _drive(self, import_id: int, chunks: list[CanonicalChunk], check: FileCheck) -> RunResult:
        async with self._sessionmaker() as session, session.begin():
            imp = await session.get(HistoryImport, import_id, with_for_update=True)
            assert imp is not None
            status = imp.status
            if status in (HistoryImportStatus.APPLIED, HistoryImportStatus.RECONCILED):
                return RunResult(
                    "already_applied", None, import_id, report=await self._report(session, import_id)
                )
            if status is HistoryImportStatus.ABORTED:
                return RunResult("refused", "history_import_aborted", import_id)
            if status is HistoryImportStatus.RECEIVED:
                validation = await validate_file_import(session, import_id)
                if not validation.ok:
                    return RunResult("refused", validation.code, import_id)
            try:
                async with session.begin_nested():
                    await begin_apply(session, import_id)
            except HistoryImportError as exc:
                return RunResult(
                    "busy" if exc.code == "history_import_busy" else "refused", exc.code, import_id
                )
        by_sha = {chunk.sha256: chunk for chunk in chunks}
        batches = 0
        while True:
            try:
                async with self._sessionmaker() as session, session.begin():
                    counts = await apply_next_file_chunk(
                        session,
                        self._settings,
                        import_id,
                        by_sha,
                        batch_size=self._batch_size,
                        now=self._clock(),
                    )
                    if counts is None:
                        await finish_apply(session, import_id)
                        report = await self._report(session, import_id)
                        break
                    await self._hook("after_batch", batches)
                batches += 1
                await self._hook("between_batches", batches)
            except Exception as exc:  # noqa: BLE001 - qualquer falha encerra a execução de forma retomável
                code = (exc.code if isinstance(exc, HistoryImportError) else type(exc).__name__)[:64]
                async with self._sessionmaker() as session, session.begin():
                    await fail_import(session, import_id, code)
                logger.warning("history_import_failed", import_id=import_id, batches=batches, code=code)
                return RunResult("failed", code, import_id, batches)
        logger.info("history_import_applied", import_id=import_id, batches=batches)
        report["file"] = check.as_report()
        return RunResult("applied", None, import_id, batches, report)

    def session(self) -> AsyncSession:
        """Sessão de leitura no mesmo banco (relatórios e reconciliação)."""
        return self._sessionmaker()

    async def report(self, import_id: int) -> dict[str, Any]:
        async with self._sessionmaker() as session:
            return await self._report(session, import_id)

    async def _lock(self, connection: Any, channel_id: str) -> bool:
        acquired = await connection.scalar(
            text("SELECT pg_try_advisory_lock(hashtext(:k))"), {"k": f"history_import_run:{channel_id}"}
        )
        await connection.commit()
        if not acquired:
            logger.warning("history_import_busy")
        return bool(acquired)

    async def _unlock(self, connection: Any, channel_id: str) -> None:
        await connection.execute(
            text("SELECT pg_advisory_unlock(hashtext(:k))"), {"k": f"history_import_run:{channel_id}"}
        )
        await connection.commit()

    async def _report(self, session: AsyncSession, import_id: int) -> dict[str, Any]:
        return await import_report(session, import_id)


# ---------------- relatório (M8.4; PLANO_M8 §3.7 e §5.5; sem telefone, wamid, texto ou nome) ----------------

TERMINAL_STATUSES = frozenset(
    {HistoryImportStatus.APPLIED, HistoryImportStatus.RECONCILED, HistoryImportStatus.ABORTED}
)


def _technical_state(status: HistoryImportStatus, pending: int, consistent: bool) -> str:
    if status is HistoryImportStatus.ABORTED:
        return "aborted"
    if status is HistoryImportStatus.FAILED:
        return "failed"
    if status in (HistoryImportStatus.APPLIED, HistoryImportStatus.RECONCILED):
        return "complete" if pending == 0 and consistent else "inconsistent"
    return "in_progress"


def _import_events(chunks: list[HistoryImportChunk]) -> Any:
    """Eventos de MENSAGEM criados por esta importação: do arquivo pelo chunk; do webhook pelo envelope que
    trouxe o chunk + o SHA do chunk gravado no evento (um envelope pode trazer vários chunks)."""
    chunk_ids = [c.id for c in chunks]
    by_webhook = [c.webhook_event_id for c in chunks if c.webhook_event_id is not None]
    shas = [c.sha256 for c in chunks]
    origin: ColumnElement[bool] = WaEvent.history_chunk_id.in_(chunk_ids)
    if by_webhook:
        origin = or_(
            origin,
            and_(
                WaEvent.webhook_event_id.in_(by_webhook),
                WaEvent.data["chunk"]["sha256"].astext.in_(shas),
            ),
        )
    return (
        select(
            WaEvent.id,
            WaEvent.kind,
            WaEvent.wamid,
            WaEvent.data[IMPORT_CATEGORY].astext.label("category"),
        )
        .where(origin, WaEvent.kind.in_([WaEventKind.HISTORY, WaEventKind.INVALID]))
        .subquery()
    )


async def import_report(session: AsyncSession, import_id: int) -> dict[str, Any]:
    imp = await session.get(HistoryImport, import_id, populate_existing=True)
    if imp is None:
        raise HistoryImportError("history_import_not_found", "Importação de histórico não encontrada.")
    chunks = list(
        await session.scalars(
            select(HistoryImportChunk)
            .where(HistoryImportChunk.import_id == import_id)
            .order_by(HistoryImportChunk.ordinal)
            .execution_options(populate_existing=True)
        )
    )
    received = sum(c.item_count for c in chunks)
    processed = sum(c.item_offset for c in chunks)
    # Partição EXATA dos itens recebidos: cada item em uma, e só uma, destas categorias.
    partition = {
        "new": sum(c.new_count for c in chunks),
        "duplicate_live": sum(c.duplicate_live_count for c in chunks),
        "duplicate_import": sum(c.duplicate_import_count for c in chunks),
        "invalid": sum(c.invalid_count for c in chunks),
        "unprocessed": received - processed,
    }

    events = _import_events(chunks)
    grouped = await session.execute(
        select(events.c.kind, events.c.category, func.count()).group_by(events.c.kind, events.c.category)
    )
    by_category: dict[tuple[str, str | None], int] = {}
    for kind, category, total in grouped.all():
        by_category[(WaEventKind(kind).value, category)] = int(total)
    new_events = by_category.get(("history", "new"), 0)
    live_events = by_category.get(("history", "duplicate_live"), 0)
    invalid_events = sum(total for (kind, _), total in by_category.items() if kind == "invalid") + sum(
        total for (kind, cat), total in by_category.items() if kind == "history" and cat == "invalid"
    )

    def rows(category: str) -> Any:
        return Message.wamid.in_(select(events.c.wamid).where(events.c.category == category))

    new_rows = (
        await session.execute(
            select(
                func.count(func.distinct(Message.id)),
                func.count(func.distinct(Message.id)).filter(Message.needs_review),
                func.count(func.distinct(Message.id)).filter(Message.direction == MessageDirection.UNKNOWN),
            ).where(rows("new"))
        )
    ).one()
    live_review = int(
        await session.scalar(
            select(func.count(func.distinct(Message.id))).where(rows("duplicate_live"), Message.needs_review)
        )
        or 0
    )
    direction_unknown = sum(c.unknown_direction_count for c in chunks)
    # M8.5: mídias das linhas NOVAS desta importação, pela descrição gravada (sem download).
    media_rows = (
        await session.execute(
            select(MessageMedia.availability, MessageMedia.reason)
            .join(Message, Message.id == MessageMedia.message_id)
            .where(rows("new"))
        )
    ).all()
    media = _media_counts([(a.value, r.value if r else None) for a, r in media_rows])
    verification = {
        "new_events": new_events,
        "new_message_rows": int(new_rows[0]),
        "duplicate_live_events": live_events,
        "invalid_events": invalid_events,  # ≤ invalid: um inválido idêntico já visto não gera evento novo
        "consistent": (
            sum(partition.values()) == received
            and new_events == partition["new"] == int(new_rows[0])
            and live_events == partition["duplicate_live"]
            and invalid_events <= partition["invalid"]
        ),
    }
    pending = [c for c in chunks if c.status is HistoryChunkStatus.PENDING]
    next_chunk = pending[0] if pending else None
    failures = list(
        (
            await session.execute(
                select(AuditLog.created_at, AuditLog.data["error_code"].astext)
                .where(
                    AuditLog.entity == "history_import",
                    AuditLog.entity_id == str(import_id),
                    AuditLog.action == "history_import.transition",
                    AuditLog.data["to"].astext == HistoryImportStatus.FAILED.value,
                )
                .order_by(AuditLog.id)
            )
        ).all()
    )
    candidates = list(
        await session.scalars(
            select(SuppressionCandidate).where(SuppressionCandidate.history_import_id == import_id)
        )
    )
    contact_ids = list(
        (
            await session.scalars(
                select(func.distinct(Message.contact_id)).where(Message.history_import_id == import_id)
            )
        ).all()
    )
    provider = assess_provider(chunk_facts(chunks), final=imp.status in TERMINAL_STATUSES)
    return {
        "import_id": imp.id,
        "source": imp.source.value,
        "status": imp.status.value,
        "error_code": imp.error_code,
        "file_sha256": imp.file_sha256,
        "onboarded_at": imp.onboarded_at.isoformat() if imp.onboarded_at else None,
        "created_at": imp.created_at.isoformat(),
        "started_at": imp.started_at.isoformat() if imp.started_at else None,
        "finished_at": imp.finished_at.isoformat() if imp.finished_at else None,
        # Completude TÉCNICA (do Pulso): o arquivo foi inteiramente processado e as contagens fecham.
        "technical": {
            "state": _technical_state(imp.status, len(pending), bool(verification["consistent"])),
            "complete": _technical_state(imp.status, len(pending), bool(verification["consistent"]))
            == "complete",
            "content": "messages" if received else ("no_messages" if chunks else "no_chunks"),
            "messages": {"received": received, "processed": processed, **partition},
            # Subconjuntos de `new` (não somam com a partição; podem se sobrepor entre si).
            "of_new": {
                "direction_unknown": direction_unknown,
                "needs_review": int(new_rows[1]),
                "direction_unknown_now": int(new_rows[2]),
            },
            # Mensagens que já existiam (ao vivo) e ficaram em revisão por contradição com o histórico.
            "of_duplicate_live": {"needs_review": live_review},
            "chunks": {
                "registered": len(chunks),
                "applied": sum(c.status is HistoryChunkStatus.APPLIED for c in chunks),
                "invalid": sum(c.status is HistoryChunkStatus.INVALID for c in chunks),
                "pending": len(pending),
                "partially_applied": sum(c.item_offset > 0 for c in pending),
            },
            "checkpoint": None
            if next_chunk is None
            else {
                "chunk_ordinal": next_chunk.ordinal,
                "item_offset": next_chunk.item_offset,
                "item_count": next_chunk.item_count,
            },
            "failures": {
                "count": len(failures),
                "history": [{"at": at.isoformat(), "code": code} for at, code in failures[-10:]],
            },
            "verification": verification,
        },
        # Completude do PROVEDOR: o que foi entregue, independente do fim do script.
        "provider": provider.as_report(),
        "provider_status": imp.provider_status.value,  # gravado no encerramento; `provider.state` é o atual
        "media": media,
        "opt_out_candidates": {
            "pending": sum(c.status is CandidateStatus.PENDING for c in candidates),
            "confirmed_by_person": sum(
                c.status is CandidateStatus.CONFIRMED and c.auto_resolution is None for c in candidates
            ),
            "dismissed_by_person": sum(
                c.status is CandidateStatus.DISMISSED and c.auto_resolution is None for c in candidates
            ),
            # Resolvido porque JÁ havia supressão: não prova que o contato pediu (ver contacts.blocks).
            "auto_already_suppressed": sum(
                c.auto_resolution is CandidateAutoResolution.ALREADY_SUPPRESSED for c in candidates
            ),
            "auto_direction_out": sum(
                c.auto_resolution is CandidateAutoResolution.DIRECTION_OUT for c in candidates
            ),
        },
        "contacts": {"touched": len(contact_ids), "blocks": await block_summary(session, contact_ids)},
        "excluded_by_design": ["group_chats", "unsupported_companion_devices", "media_content"],
    }
