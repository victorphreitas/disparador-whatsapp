"""Consulta administrativa do histórico (M8.4): importações, relatório e eventos históricos.

Eventos históricos NÃO são webhooks ao vivo: vêm de um chunk de arquivo (`history_chunk_id`) ou de um envelope
`history` de sincronização. Esta consulta só lê `wa_events` dessas origens e nunca devolve `data` (lá estão
texto, telefone e wamid). Cada consulta de relatório/eventos é auditada (sem nenhum valor recebido).
"""

import hashlib
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.core.errors import AppError
from app.models import HistoryImport, HistoryImportChunk, Message, User, WaEvent
from app.models.enums import WaEventKind
from app.schemas.history import (
    HistoryEventOrigin,
    HistoryEventOut,
    HistoryImportOut,
    HistoryImportReport,
    HistoryReconciliation,
)
from app.services.audit import log_action
from app.services.history_apply import IMPORT_CATEGORY
from app.services.history_import_runner import import_report
from app.services.history_reconciliation import NOT_PROVEN, conversation_reconciliation

HISTORY_EVENT_KINDS = (WaEventKind.HISTORY, WaEventKind.INVALID, WaEventKind.PROVIDER_ERROR)


def wamid_ref(wamid: str | None) -> str | None:
    """Referência curta e irreversível: compara eventos sem expor o wamid."""
    return None if wamid is None else "h:" + hashlib.sha256(wamid.encode()).hexdigest()[:12]


async def _import(session: AsyncSession, import_id: int) -> HistoryImport:
    imp = await session.get(HistoryImport, import_id)
    if imp is None:
        raise AppError("history_import_not_found", "Importação de histórico não encontrada.", status_code=404)
    return imp


async def list_imports(session: AsyncSession, limit: int, before_id: int | None) -> list[HistoryImportOut]:
    query = select(HistoryImport).order_by(HistoryImport.id.desc()).limit(limit)
    if before_id is not None:
        query = query.where(HistoryImport.id < before_id)
    return [HistoryImportOut.model_validate(row) for row in await session.scalars(query)]


async def report(session: AsyncSession, import_id: int, user: User) -> HistoryImportReport:
    await _import(session, import_id)
    result = HistoryImportReport.model_validate(await import_report(session, import_id))
    await log_action(session, user, "history_import.report_view", "history_import", import_id, {})
    return result


async def reconciliation(
    session: AsyncSession,
    import_id: int,
    user: User,
    *,
    attention_only: bool,
    offset: int,
    limit: int,
) -> HistoryReconciliation:
    """M8.7 (HS5): reconciliação por conversa. `attention_only` deixa de fora só as `complete_by_evidence`."""
    await _import(session, import_id)
    data = await conversation_reconciliation(session, import_id)
    rows = [
        c for c in data["conversations"] if not attention_only or c["assessment"] != "complete_by_evidence"
    ]
    data |= {"total": len(rows), "conversations": rows[offset : offset + limit]}
    await log_action(
        session,
        user,
        "history_import.reconciliation_view",
        "history_import",
        import_id,
        {"attention_only": attention_only, "not_proven": data["summary"]["assessment"][NOT_PROVEN]},
    )
    return HistoryReconciliation.model_validate(data)


async def list_events(
    session: AsyncSession,
    import_id: int,
    user: User,
    *,
    kind: WaEventKind | None,
    category: str | None,
    after_id: int | None,
    limit: int,
) -> list[HistoryEventOut]:
    await _import(session, import_id)
    chunks = list(
        (
            await session.execute(
                select(
                    HistoryImportChunk.id,
                    HistoryImportChunk.ordinal,
                    HistoryImportChunk.sha256,
                    HistoryImportChunk.webhook_event_id,
                ).where(HistoryImportChunk.import_id == import_id)
            )
        ).all()
    )
    if not chunks:
        return []
    by_id = {c.id: c for c in chunks}
    by_sha = {c.sha256: c for c in chunks}
    webhook_ids = [c.webhook_event_id for c in chunks if c.webhook_event_id is not None]
    origin: ColumnElement[bool] = WaEvent.history_chunk_id.in_(list(by_id))
    if webhook_ids:
        origin = or_(
            origin,
            and_(
                WaEvent.webhook_event_id.in_(webhook_ids),
                WaEvent.data["chunk"]["sha256"].astext.in_(list(by_sha)),
            ),
        )
    query = (
        select(
            WaEvent.id,
            WaEvent.kind,
            WaEvent.result,
            WaEvent.detail,
            WaEvent.occurred_at,
            WaEvent.created_at,
            WaEvent.wamid,
            WaEvent.history_chunk_id,
            WaEvent.webhook_event_id,
            WaEvent.data["chunk"]["sha256"].astext.label("chunk_sha"),
            WaEvent.data[IMPORT_CATEGORY].astext.label("category"),
            Message.id.label("message_id"),
        )
        .outerjoin(Message, and_(WaEvent.wamid.is_not(None), Message.wamid == WaEvent.wamid))
        .where(origin, WaEvent.kind.in_(HISTORY_EVENT_KINDS))
        .order_by(WaEvent.id)
        .limit(limit)
    )
    if kind is not None:
        query = query.where(WaEvent.kind == kind)
    if category is not None:
        query = query.where(WaEvent.data[IMPORT_CATEGORY].astext == category)
    if after_id is not None:
        query = query.where(WaEvent.id > after_id)
    result: list[HistoryEventOut] = []
    for row in (await session.execute(query)).all():
        chunk: Any = by_id.get(row.history_chunk_id) if row.history_chunk_id else by_sha.get(row.chunk_sha)
        result.append(
            HistoryEventOut(
                id=row.id,
                origin=HistoryEventOrigin.HISTORY_FILE
                if row.history_chunk_id is not None
                else HistoryEventOrigin.HISTORY_WEBHOOK,
                import_id=import_id,
                chunk_id=chunk.id if chunk else None,
                chunk_ordinal=chunk.ordinal if chunk else None,
                webhook_event_id=row.webhook_event_id,
                kind=row.kind,
                result=row.result,
                category=row.category,
                detail=row.detail,
                occurred_at=row.occurred_at,
                recorded_at=row.created_at,
                message_id=row.message_id,
                wamid_ref=wamid_ref(row.wamid),
            )
        )
    await log_action(
        session, user, "history_import.events_view", "history_import", import_id, {"returned": len(result)}
    )
    return result
