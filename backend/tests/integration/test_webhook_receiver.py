"""POST /webhooks/whatsapp no banco de teste. Nenhum teste aqui chama serviço externo."""

import asyncio
import base64
import hashlib
import hmac
import json
import statistics
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Settings
from app.core.db import create_engine, create_sessionmaker, get_session
from app.main import create_app
from app.models import (
    CampaignRecipient,
    Contact,
    Message,
    Suppression,
    SystemStatus,
    WebhookEvent,
)
from app.models.enums import Provider
from app.providers.mock import meta_envelope
from app.webhooks import whatsapp
from tests.helpers import WEBHOOK_BASIC_PASS, WEBHOOK_SIGNING_SECRET

URL = "/webhooks/whatsapp"
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "webhooks"
FIXTURE_BODIES = {path.stem: path.read_bytes() for path in FIXTURES.glob("*.json")}
BODY = json.dumps(meta_envelope({"statuses": [{"id": "wamid.A", "status": "sent"}]})).encode()
LIMIT = 1024

MakeClient = Callable[..., Awaitable[AsyncClient]]


def basic(user: str = "disparador", password: str = WEBHOOK_BASIC_PASS) -> dict[str, str]:
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def signed(body: bytes = BODY) -> dict[str, str]:
    digest = hmac.new(WEBHOOK_SIGNING_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return {**basic(), "x-360dialog-signature": digest}


def d360_update(**overrides: Any) -> dict[str, Any]:
    return {
        "wa_provider": "d360",
        "d360_base_url": "https://waba-sandbox.360dialog.io",
        "webhook_basic_user": "disparador",
        "webhook_basic_pass": SecretStr(WEBHOOK_BASIC_PASS),
        "webhook_max_body_bytes": LIMIT,
        **overrides,
    }


def production_update(**overrides: Any) -> dict[str, Any]:
    return d360_update(
        d360_base_url="https://waba-v2.360dialog.io",
        d360_webhook_signing_secret=SecretStr(WEBHOOK_SIGNING_SECRET),
        webhook_max_body_bytes=1_048_576,
        **overrides,
    )


async def rows(session: AsyncSession) -> list[WebhookEvent]:
    await session.rollback()
    return list(await session.scalars(select(WebhookEvent).order_by(WebhookEvent.id)))


@pytest.fixture
def logger(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """Mock em vez de capture_logs: o structlog guarda o logger em cache no primeiro uso."""
    fake = Mock()
    monkeypatch.setattr(whatsapp, "logger", fake)
    return fake


@pytest.fixture
async def make_client(test_settings: Settings, db_session: AsyncSession) -> AsyncIterator[MakeClient]:
    clients: list[AsyncClient] = []

    async def _make(
        update: dict[str, Any] | None = None, *, application: FastAPI | None = None
    ) -> AsyncClient:
        if application is None:
            application = create_app(test_settings.model_copy(update=update or {}))

            async def _override_session() -> AsyncIterator[AsyncSession]:
                yield db_session

            application.dependency_overrides[get_session] = _override_session
        client = AsyncClient(transport=ASGITransport(app=application), base_url="http://test")
        clients.append(client)
        return client

    yield _make
    for client in clients:
        await client.aclose()


@pytest.fixture
async def sandbox(make_client: MakeClient) -> AsyncClient:
    return await make_client(d360_update())


async def post(
    client: AsyncClient, body: bytes = BODY, headers: Mapping[str, str] | Mapping[bytes, bytes] | None = None
) -> Response:
    return await client.post(URL, content=body, headers=basic() if headers is None else headers)


# ---------------- fluxo principal ----------------


async def test_authenticated_event_is_committed(sandbox: AsyncClient, db_session: AsyncSession) -> None:
    response = await post(sandbox)

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    [event] = await rows(db_session)
    assert event.body_sha256 == hashlib.sha256(BODY).hexdigest()
    assert event.provider is Provider.D360
    assert event.payload == json.loads(BODY)
    assert event.processed_at is None and event.attempts == 0


async def test_commit_happens_before_response(
    sandbox: AsyncClient, db_session: AsyncSession, engine: AsyncEngine
) -> None:
    await post(sandbox)
    # Outra conexão só enxerga a linha se o commit já aconteceu.
    async with create_sessionmaker(engine)() as other:
        assert await other.scalar(select(func.count()).select_from(WebhookEvent)) == 1


async def test_refused_request_never_uses_the_session(
    test_settings: Settings, make_client: MakeClient
) -> None:
    application = create_app(test_settings.model_copy(update=d360_update()))
    guard = AsyncMock(spec=AsyncSession)

    async def _session() -> AsyncIterator[AsyncSession]:
        yield guard

    application.dependency_overrides[get_session] = _session
    client = await make_client(application=application)
    assert (await post(client, headers={})).status_code == 401
    assert guard.mock_calls == []


# ---------------- limites de corpo ----------------


async def test_body_at_exact_limit_is_accepted(sandbox: AsyncClient, db_session: AsyncSession) -> None:
    body = b'{"a":"' + b"x" * (LIMIT - 8) + b'"}'
    assert len(body) == LIMIT
    assert (await post(sandbox, body)).status_code == 200
    assert len(await rows(db_session)) == 1


async def test_body_over_limit_by_content_length(sandbox: AsyncClient, db_session: AsyncSession) -> None:
    body = b'{"a":"' + b"x" * (LIMIT - 7) + b'"}'
    response = await post(sandbox, body)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"
    assert await rows(db_session) == []


async def test_body_over_limit_by_stream_without_content_length(
    sandbox: AsyncClient, db_session: AsyncSession
) -> None:
    async def stream() -> AsyncIterator[bytes]:
        yield b'{"a":"'
        yield b"x" * LIMIT

    response = await sandbox.post(URL, content=stream(), headers=basic())
    assert response.status_code == 413
    assert await rows(db_session) == []


async def test_stream_lying_about_content_length_is_cut(
    sandbox: AsyncClient, db_session: AsyncSession
) -> None:
    async def stream() -> AsyncIterator[bytes]:
        yield b"x" * (LIMIT + 1)

    response = await sandbox.post(URL, content=stream(), headers={**basic(), "Content-Length": "2"})
    assert response.status_code == 413
    assert await rows(db_session) == []


async def test_declared_length_over_limit_refuses_without_reading(
    sandbox: AsyncClient, db_session: AsyncSession
) -> None:
    read = False

    async def stream() -> AsyncIterator[bytes]:
        nonlocal read
        read = True
        yield b"{}"

    headers = {**basic(), "Content-Length": str(LIMIT + 1)}
    response = await sandbox.post(URL, content=stream(), headers=headers)
    assert response.status_code == 413
    assert read is False
    assert await rows(db_session) == []


@pytest.mark.parametrize("value", ["abc", "-1", "1" * 25])
async def test_invalid_content_length_is_refused(
    sandbox: AsyncClient, db_session: AsyncSession, value: str
) -> None:
    async def stream() -> AsyncIterator[bytes]:
        yield BODY

    response = await sandbox.post(URL, content=stream(), headers={**basic(), "Content-Length": value})
    assert response.status_code == 400
    assert await rows(db_session) == []


# ---------------- autenticação no receptor ----------------


@pytest.mark.parametrize(
    "headers",
    [{}, basic(password="errada"), {b"Authorization": "Basic áé".encode()}],
    ids=["ausente", "errada", "nao-ascii"],
)
async def test_invalid_basic_is_401_without_detail(
    sandbox: AsyncClient, db_session: AsyncSession, headers: Mapping[str, str] | Mapping[bytes, bytes]
) -> None:
    response = await post(sandbox, headers=headers)
    assert response.status_code == 401
    assert response.json() == {
        "error": {"code": "unauthorized", "message": "Não autenticado.", "details": None}
    }
    assert await rows(db_session) == []


async def test_production_requires_basic_and_signature(
    make_client: MakeClient, db_session: AsyncSession
) -> None:
    client = await make_client(production_update())
    assert (await post(client, headers=basic())).status_code == 401
    only_signature = {"x-360dialog-signature": signed()["x-360dialog-signature"]}
    assert (await post(client, headers=only_signature)).status_code == 401
    assert (await post(client, BODY + b" ", headers=signed())).status_code == 401
    assert await rows(db_session) == []

    assert (await post(client, headers=signed())).status_code == 200
    assert len(await rows(db_session)) == 1


@pytest.mark.parametrize(
    "update",
    [
        {"wa_provider": "mock", "app_env": "production"},
        {"wa_provider": "meta"},
        d360_update(d360_base_url="https://exemplo.com"),
        d360_update(app_env="production"),
    ],
    ids=["mock-producao", "meta", "host-desconhecido", "sandbox-producao"],
)
async def test_disabled_profile_refuses_everything(
    make_client: MakeClient, db_session: AsyncSession, update: dict[str, Any]
) -> None:
    client = await make_client({"webhook_basic_pass": SecretStr(WEBHOOK_BASIC_PASS), **update})
    credentials = {**signed(), "X-Mock-Token": WEBHOOK_BASIC_PASS}
    assert (await post(client, headers=credentials)).status_code == 401
    assert await rows(db_session) == []


async def test_mock_envelope_accepted_with_token(make_client: MakeClient, db_session: AsyncSession) -> None:
    client = await make_client({"wa_provider": "mock", "webhook_basic_pass": SecretStr("token-do-mock")})
    assert (await post(client, headers={"X-Mock-Token": "token-do-mock"})).status_code == 200
    assert (await post(client, b'{"x":1}', headers={"X-Mock-Token": "errado"})).status_code == 401
    [event] = await rows(db_session)
    assert event.provider is Provider.MOCK


# ---------------- JSON ----------------


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"{",
        b"[]",
        b"1",
        b"null",
        b'"texto"',
        b"\xff\xfe",
        '{"a":"ação"}'.encode("utf-16"),
        '{"a":"ação"}'.encode("latin-1"),
        b"\xef\xbb\xbf{}",
        b'{"a":NaN}',
        b'{"a":Infinity}',
        b'{"a":-Infinity}',
        b'{"a":1e999}',
        b'{"a":"\\u0000"}',
        b'{"\\u0000":1}',
        b'{"a":"\\ud800"}',
        b'{"\\udc00":1}',
        b'{"a":["\\ud83d"]}',
        b'{"a":' * 70 + b"1" + b"}" * 70,
        b"[" * 100_000,
    ],
    ids=[
        "vazio", "truncado", "lista", "numero", "null", "texto", "binario", "utf16", "latin1", "bom", "nan",
        "infinity", "menos-infinity", "float-gigante", "nul-valor", "nul-chave", "surrogate-valor",
        "surrogate-chave", "surrogate-lista", "profundo", "colchetes",
    ],
)  # fmt: skip
async def test_unstorable_body_is_400_never_500(
    make_client: MakeClient, db_session: AsyncSession, body: bytes
) -> None:
    client = await make_client(d360_update(webhook_max_body_bytes=1_048_576))
    response = await post(client, body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "bad_request"
    assert await rows(db_session) == []


@pytest.mark.parametrize(
    "body",
    [b"{}", '{"a":"😀 ação"}'.encode(), b'{"a":"\\ud83d\\ude00"}', b'{"a":1.5,"b":null,"c":[true]}'],
    ids=["objeto-vazio", "unicode", "par-surrogate", "tipos"],
)
async def test_valid_json_reaches_postgres(
    sandbox: AsyncClient, db_session: AsyncSession, body: bytes
) -> None:
    assert (await post(sandbox, body)).status_code == 200
    [event] = await rows(db_session)
    assert event.payload == json.loads(body)


async def test_jsonb_does_not_preserve_original_bytes(sandbox: AsyncClient, db_session: AsyncSession) -> None:
    """Documenta a limitação temporária: conteúdo preservado, bytes não."""
    body = b'{ "b": 1,    "a": 2, "a": 3 }'
    assert (await post(sandbox, body)).status_code == 200
    [event] = await rows(db_session)
    assert event.payload == {"a": 3, "b": 1}
    assert json.dumps(event.payload).encode() != body
    assert event.body_sha256 == hashlib.sha256(body).hexdigest()


# ---------------- idempotência ----------------


async def test_same_body_three_times_is_one_row(sandbox: AsyncClient, db_session: AsyncSession) -> None:
    responses = [await post(sandbox) for _ in range(3)]
    assert [r.status_code for r in responses] == [200, 200, 200]
    assert len(await rows(db_session)) == 1


async def test_same_body_with_other_headers_keeps_the_first(
    sandbox: AsyncClient, db_session: AsyncSession
) -> None:
    await post(sandbox, headers={**basic(), "User-Agent": "primeiro"})
    assert (await post(sandbox, headers={**basic(), "User-Agent": "segundo"})).status_code == 200
    [event] = await rows(db_session)
    assert event.headers["user_agent"] == "primeiro"


async def test_concurrent_same_body_is_one_row(
    test_settings: Settings, engine: AsyncEngine, db_session: AsyncSession, make_client: MakeClient
) -> None:
    application = create_app(test_settings.model_copy(update=d360_update()))
    sessions = create_sessionmaker(engine)

    async def _independent_session() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            yield session

    application.dependency_overrides[get_session] = _independent_session
    client = await make_client(application=application)

    responses = await asyncio.gather(*(post(client) for _ in range(12)))

    assert [r.status_code for r in responses] == [200] * 12
    assert len(await rows(db_session)) == 1


async def test_same_event_in_other_envelope_is_two_rows(
    sandbox: AsyncClient, db_session: AsyncSession
) -> None:
    """Documenta o limite: body_sha256 só cobre bytes idênticos. A R3 trata o evento individual."""
    event = {"id": "wamid.REPETIDO", "status": "delivered"}
    first = json.dumps(meta_envelope({"statuses": [event]})).encode()
    second = json.dumps(
        meta_envelope({"statuses": [event, {"id": "wamid.OUTRO", "status": "sent"}]})
    ).encode()
    reserialized = json.dumps(json.loads(first), indent=1).encode()
    for body in (first, second, reserialized):
        assert (await post(sandbox, body)).status_code == 200
    assert len(await rows(db_session)) == 3


# ---------------- durabilidade ----------------


async def test_database_unreachable_is_503_never_200(
    test_settings: Settings, make_client: MakeClient
) -> None:
    application = create_app(test_settings.model_copy(update=d360_update()))
    dead = create_engine("postgresql+asyncpg://u:p@127.0.0.1:1/banco_inexistente")
    sessions = create_sessionmaker(dead)

    async def _dead_session() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            yield session

    application.dependency_overrides[get_session] = _dead_session
    client = await make_client(application=application)
    try:
        response = await post(client)
    finally:
        await dead.dispose()
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "service_unavailable"


async def test_insert_failure_is_503(
    sandbox: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, logger: Mock
) -> None:
    error = OperationalError("INSERT", {"payload": "5521900000001"}, Exception("banco fora"))
    monkeypatch.setattr(db_session, "scalar", AsyncMock(side_effect=error))
    response = await post(sandbox)
    assert response.status_code == 503
    monkeypatch.undo()
    assert await rows(db_session) == []
    assert "5521900000001" not in repr(logger.mock_calls)


async def test_commit_failure_is_503_and_keeps_nothing(
    sandbox: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(db_session, "commit", AsyncMock(side_effect=OSError("conexão perdida")))
    response = await post(sandbox)
    assert response.status_code == 503
    monkeypatch.undo()
    assert await rows(db_session) == []


async def test_retry_after_failed_commit_is_accepted(
    sandbox: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(db_session, "commit", AsyncMock(side_effect=OSError("conexão perdida")))
        assert (await post(sandbox)).status_code == 503
    assert (await post(sandbox)).status_code == 200
    assert len(await rows(db_session)) == 1


# ---------------- last_webhook_at ----------------


async def test_last_webhook_at_is_updated(sandbox: AsyncClient, db_session: AsyncSession) -> None:
    await post(sandbox)
    await db_session.rollback()
    status = await db_session.get(SystemStatus, whatsapp.LAST_WEBHOOK, populate_existing=True)
    assert status is not None and status.value["at"]


async def test_last_webhook_failure_never_affects_the_event(
    sandbox: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, logger: Mock
) -> None:
    monkeypatch.setattr(whatsapp, "set_status", AsyncMock(side_effect=OSError("indisponível")))
    assert (await post(sandbox)).status_code == 200
    assert len(await rows(db_session)) == 1
    assert await db_session.get(SystemStatus, whatsapp.LAST_WEBHOOK) is None
    logger.warning.assert_called_once_with("webhook_status_update_failed", error_type="OSError")


async def test_refused_request_does_not_touch_last_webhook(
    sandbox: AsyncClient, db_session: AsyncSession
) -> None:
    await post(sandbox, headers={})
    assert await db_session.get(SystemStatus, whatsapp.LAST_WEBHOOK) is None


# ---------------- sigilo ----------------


async def test_secrets_never_reach_storage_or_logs(
    make_client: MakeClient, db_session: AsyncSession, logger: Mock
) -> None:
    client = await make_client(production_update())
    body = json.dumps({"contacts": [{"wa_id": "5521900000001"}]}).encode()
    good = {**signed(body), "Cookie": "sessao-secreta"}

    await post(client, body, good)
    await post(client, body, basic(password="senha-enviada-errada"))
    await post(client, b"{", signed(b"{"))

    [event] = await rows(db_session)
    stored = json.dumps(event.headers)
    logged = repr(logger.mock_calls)
    forbidden = [
        WEBHOOK_BASIC_PASS, WEBHOOK_SIGNING_SECRET, "senha-enviada-errada", "sessao-secreta",
        good["Authorization"].removeprefix("Basic "), good["x-360dialog-signature"], "5521900000001",
    ]  # fmt: skip
    for value in forbidden:
        assert value not in stored
        assert value not in logged


async def test_rejection_log_shows_only_header_names(sandbox: AsyncClient, logger: Mock) -> None:
    await post(sandbox, headers={"x-360dialog-signature": "abc", "User-Agent": "teste"})
    logger.warning.assert_called_once()
    args, kwargs = logger.warning.call_args
    assert args == ("webhook_rejected",)
    assert kwargs["reason"] == "basic_missing"
    assert kwargs["status"] == 401
    assert kwargs["body_bytes"] == len(BODY)
    assert "x-360dialog-signature" in kwargs["header_names"]
    assert "authorization" not in kwargs["header_names"]
    assert "body" not in kwargs and "headers" not in kwargs


# ---------------- isolamento e fixtures ----------------


def test_all_b09_fixtures_exist() -> None:
    assert set(FIXTURE_BODIES) == {
        "status_sent", "status_delivered", "status_read", "status_failed_131049", "status_failed_131026",
        "inbound_text", "inbound_text_optout", "inbound_button_reply", "inbound_reply_with_context",
        "template_status_update", "smb_message_echo", "event_envelope_history",
    }  # fmt: skip


@pytest.mark.parametrize("name", sorted(FIXTURE_BODIES))
async def test_fixtures_are_recorded_verbatim(
    make_client: MakeClient, db_session: AsyncSession, name: str
) -> None:
    client = await make_client(d360_update(webhook_max_body_bytes=1_048_576))
    body = FIXTURE_BODIES[name]
    assert (await post(client, body)).status_code == 200
    [event] = await rows(db_session)
    assert event.payload == json.loads(body)


async def test_receiver_has_no_business_effect(make_client: MakeClient, db_session: AsyncSession) -> None:
    client = await make_client(d360_update(webhook_max_body_bytes=1_048_576))
    for body in FIXTURE_BODIES.values():
        assert (await post(client, body)).status_code == 200

    await db_session.rollback()
    for model in (Contact, CampaignRecipient, Message, Suppression):
        assert await db_session.scalar(select(func.count()).select_from(model)) == 0
    pending = select(func.count()).select_from(WebhookEvent).where(WebhookEvent.processed_at.is_(None))
    assert await db_session.scalar(pending) == 12


# ---------------- latência ----------------


async def test_average_latency_under_100_ms(sandbox: AsyncClient, db_session: AsyncSession) -> None:
    durations: list[float] = []
    for index in range(50):
        body = json.dumps({"seq": index}).encode()
        started = time.perf_counter()
        response = await post(sandbox, body)
        durations.append((time.perf_counter() - started) * 1000)
        assert response.status_code == 200

    average = statistics.fmean(durations)
    p95 = statistics.quantiles(durations, n=20)[18]
    print(f"\nlatência do webhook em 50 requisições: média {average:.2f} ms, p95 {p95:.2f} ms")
    assert average < 100
    assert len(await rows(db_session)) == 50
