"""POST /webhooks/whatsapp: autentica, grava com commit e só então responde. Sem regra de negócio."""

import hashlib
import json
import math
import re
import time
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import get_session
from app.core.errors import STATUS_MESSAGES, error_response
from app.core.logging import get_logger
from app.models import WebhookEvent
from app.models.enums import Provider
from app.webhooks.auth import authenticate, header_names, storable_headers
from app.workers.status import set_status

logger = get_logger(__name__)

router = APIRouter(tags=["webhooks"])

LAST_WEBHOOK = "last_webhook_at"
MAX_JSON_DEPTH = 64

_CONTENT_LENGTH = re.compile(r"[0-9]{1,20}")
# O JSONB recusa NUL e surrogate isolado; um par válido já chega combinado do json.loads.
_UNSTORABLE_TEXT = re.compile("[\x00\ud800-\udfff]")


def _is_storable(data: dict[str, Any]) -> bool:
    """Confere de forma iterativa o que o JSONB recusaria, para responder 400 em vez de falhar no banco."""
    stack: list[tuple[Any, int]] = [(data, 1)]
    while stack:
        value, depth = stack.pop()
        if isinstance(value, str):
            if _UNSTORABLE_TEXT.search(value):
                return False
        elif isinstance(value, float):
            if not math.isfinite(value):
                return False
        elif isinstance(value, dict | list):
            if depth > MAX_JSON_DEPTH:
                return False
            items = list(value.keys()) + list(value.values()) if isinstance(value, dict) else value
            stack.extend((item, depth + 1) for item in items)
    return True


def parse_event(body: bytes) -> dict[str, Any] | None:
    """Objeto JSON em UTF-8 estrito que o JSONB aceita; None em qualquer outro caso."""
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) and _is_storable(data) else None


def _reject(request: Request, status: int, reason: str, body_bytes: int, **extra: Any) -> JSONResponse:
    logger.warning(
        "webhook_rejected",
        reason=reason,
        status=status,
        body_bytes=body_bytes,
        header_names=header_names(request.headers),
        **extra,
    )
    if status == 401:
        return error_response(401, "unauthorized", STATUS_MESSAGES[401])
    if status == 413:
        return error_response(413, "payload_too_large", STATUS_MESSAGES[413])
    return error_response(400, "bad_request", STATUS_MESSAGES[400])


async def _read_limited(request: Request, limit: int) -> bytes | None:
    """Lê o stream contando bytes: o Content-Length pode mentir ou faltar. None se passar do limite."""
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            return None
    return bytes(body)


async def _rollback_quietly(session: AsyncSession) -> None:
    try:
        await session.rollback()
    except Exception as exc:
        logger.warning("webhook_rollback_failed", error_type=type(exc).__name__)


async def _persist(
    session: AsyncSession,
    settings: Settings,
    body_sha256: str,
    headers: dict[str, Any],
    payload: dict[str, Any],
) -> bool:
    """Grava com commit durável. Devolve True se a linha é nova; repetição byte a byte devolve False."""
    statement = (
        insert(WebhookEvent)
        .values(
            body_sha256=body_sha256,
            provider=Provider(settings.wa_provider),
            headers=headers,
            payload=payload,
        )
        .on_conflict_do_nothing(index_elements=[WebhookEvent.body_sha256])
        .returning(WebhookEvent.id)
    )
    inserted = await session.scalar(statement)
    await session.commit()
    return inserted is not None


async def _touch_last_webhook(session: AsyncSession) -> None:
    """Best effort, depois do commit: nunca derruba um evento já gravado."""
    try:
        await set_status(session, LAST_WEBHOOK, {"at": datetime.now(UTC).isoformat()})
        await session.commit()
    except Exception as exc:
        logger.warning("webhook_status_update_failed", error_type=type(exc).__name__)
        await _rollback_quietly(session)


@router.post("/webhooks/whatsapp")
async def receive_whatsapp_webhook(
    request: Request, session: Annotated[AsyncSession, Depends(get_session)]
) -> JSONResponse:
    started = time.perf_counter()
    settings: Settings = request.app.state.settings
    limit = settings.webhook_max_body_bytes

    declared = request.headers.get("content-length")
    if declared is not None:
        if not _CONTENT_LENGTH.fullmatch(declared):
            return _reject(request, 400, "invalid_content_length", 0)
        if int(declared) > limit:
            return _reject(request, 413, "body_too_large", int(declared))

    body = await _read_limited(request, limit)
    if body is None:
        return _reject(request, 413, "body_too_large", limit)

    failure = authenticate(settings, request.headers, body)
    if failure is not None:
        return _reject(request, 401, failure, len(body))

    body_sha256 = hashlib.sha256(body).hexdigest()
    payload = parse_event(body)
    if payload is None:
        return _reject(request, 400, "invalid_json", len(body), body_sha256=body_sha256)

    try:
        is_new = await _persist(session, settings, body_sha256, storable_headers(request.headers), payload)
    except Exception as exc:
        # Só o tipo: a mensagem do banco pode trazer o payload, com telefone.
        logger.error("webhook_persist_failed", body_sha256=body_sha256, error_type=type(exc).__name__)
        await _rollback_quietly(session)
        return error_response(503, "service_unavailable", STATUS_MESSAGES[503])

    await _touch_last_webhook(session)
    logger.info(
        "webhook_received",
        body_sha256=body_sha256,
        is_new=is_new,
        body_bytes=len(body),
        duration_ms=round((time.perf_counter() - started) * 1000, 2),
    )
    return JSONResponse({"ok": True})
