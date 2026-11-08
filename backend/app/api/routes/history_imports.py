"""Histórico importado (M8.4): somente leitura, somente admin. Sem texto, telefone, wamid completo nem bytes.

Separado de /admin/webhook-events (webhooks recebidos ao vivo): aqui só entram eventos de importação
histórica, de arquivo ou de sincronização `history` por webhook, sempre rotulados pela origem.
"""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import AdminUser, SessionDep
from app.models.enums import WaEventKind
from app.schemas.history import HistoryEventOut, HistoryImportOut, HistoryImportReport, HistoryReconciliation
from app.services.history_imports_admin import list_events, list_imports, reconciliation, report

router = APIRouter(prefix="/admin/history-imports", tags=["history-imports"])


@router.get("", response_model=list[HistoryImportOut])
async def list_(
    _admin: AdminUser,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before_id: int | None = None,
) -> list[HistoryImportOut]:
    return await list_imports(session, limit, before_id)


@router.get("/{import_id}", response_model=HistoryImportReport)
async def detail(import_id: int, admin: AdminUser, session: SessionDep) -> HistoryImportReport:
    result = await report(session, import_id, admin)
    await session.commit()  # grava a auditoria da consulta
    return result


@router.get("/{import_id}/events", response_model=list[HistoryEventOut])
async def events(
    import_id: int,
    admin: AdminUser,
    session: SessionDep,
    kind: WaEventKind | None = None,
    category: Annotated[str | None, Query(pattern="^(new|duplicate_live|invalid)$")] = None,
    after_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[HistoryEventOut]:
    result = await list_events(
        session, import_id, admin, kind=kind, category=category, after_id=after_id, limit=limit
    )
    await session.commit()
    return result


@router.get("/{import_id}/conversations", response_model=HistoryReconciliation)
async def conversations(
    import_id: int,
    admin: AdminUser,
    session: SessionDep,
    attention_only: bool = True,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> HistoryReconciliation:
    """M8.7 (HS5): reconciliação técnica por conversa. Sem telefone, texto, nome ou wamid."""
    result = await reconciliation(
        session, import_id, admin, attention_only=attention_only, offset=offset, limit=limit
    )
    await session.commit()
    return result
