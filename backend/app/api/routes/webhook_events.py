"""Investigação e recuperação de webhooks (somente admin). Sem payload, sem bytes: só metadados auditados."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import AdminUser, SessionDep, SettingsDep
from app.schemas.events import EventState, Justification, WebhookEventDetail, WebhookEventOut
from app.services.webhook_events_admin import dismiss_event, event_detail, list_events, requeue_event

router = APIRouter(prefix="/admin/webhook-events", tags=["webhook-events"])


@router.get("", response_model=list[WebhookEventOut])
async def list_(
    _admin: AdminUser,
    session: SessionDep,
    state: EventState = EventState.QUARANTINED,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[WebhookEventOut]:
    return await list_events(session, state, limit)


@router.get("/{event_id}", response_model=WebhookEventDetail)
async def detail(
    event_id: int, admin: AdminUser, session: SessionDep, settings: SettingsDep
) -> WebhookEventDetail:
    result = await event_detail(session, settings, event_id, admin)
    await session.commit()  # grava a auditoria da consulta
    return result


@router.post("/{event_id}/requeue", response_model=WebhookEventOut)
async def requeue(
    event_id: int, body: Justification, admin: AdminUser, session: SessionDep, settings: SettingsDep
) -> WebhookEventOut:
    result, _changed = await requeue_event(session, settings, event_id, admin, body.reason)
    await session.commit()
    return result


@router.post("/{event_id}/dismiss", response_model=WebhookEventOut)
async def dismiss(
    event_id: int, body: Justification, admin: AdminUser, session: SessionDep
) -> WebhookEventOut:
    result, _changed = await dismiss_event(session, event_id, admin, body.reason)
    await session.commit()
    return result
