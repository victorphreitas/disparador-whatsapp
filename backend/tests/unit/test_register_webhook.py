import base64
import json
from typing import Any
from unittest.mock import AsyncMock

import pytest
import respx
from pydantic import SecretStr

from scripts import register_webhook
from scripts.register_webhook import (
    DatabaseState,
    main,
    parse_args,
    public_url_problems,
    run,
    target_problems,
)
from tests.helpers import D360_PROD, D360_SANDBOX, META_SETTINGS, WEBHOOK_BASIC_PASS, build_settings

CONFIG_URL = "https://waba-sandbox.360dialog.io/v1/configs/webhook"
PUBLIC_URL = "https://webhook-de-teste.ngrok-free.app"
SANDBOX_DB = "postgresql+asyncpg://u:senha-do-banco@localhost:5432/disparador_sandbox"


def settings(**overrides: Any) -> Any:
    values = {**D360_SANDBOX, "database_url": SANDBOX_DB, "webhook_public_url": PUBLIC_URL, **overrides}
    return build_settings(**values)


@pytest.fixture
def database(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    inspect = AsyncMock(return_value=DatabaseState(name="disparador_sandbox", webhook_events=0))
    monkeypatch.setattr(register_webhook, "inspect_database", inspect)
    return inspect


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("http://webhook.exemplo.com", "HTTPS"),
        ("https://webhook.exemplo.com:8443", "porta"),
        ("https://webhook_teste.exemplo.com", "underscore"),
        ("https://webhook.exemplo.com/caminho", "só a base"),
        ("https://u:p@webhook.exemplo.com", "só a base"),
        ("https://webhook.exemplo.com?x=1", "só a base"),
        ("https://seu-dominio.ngrok-free.app", "valor de exemplo"),
        ("", "HTTPS"),
        ("https://webhook.exemplo.com:porta", "inválida"),
        ("https://webhook.exemplo.com:", "inválida"),
        ("https://:@webhook.exemplo.com", "inválida"),
        ("https://webhook.exemplo.com?", "inválida"),
        ("https://webhook.exemplo.com#", "inválida"),
        ("https://webhook\n.exemplo.com", "inválida"),
        ("https://webhook.exemplo.com\t", "inválida"),
        ("https://webhook.exemplo.com:0", "porta"),
    ],
)
def test_public_url_refused(url: str, message: str) -> None:
    assert any(message in problem for problem in public_url_problems(url))


def test_public_url_accepted() -> None:
    assert public_url_problems(PUBLIC_URL) == []
    assert public_url_problems(PUBLIC_URL + "/") == []


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"wa_provider": "mock"}, "não precisa de cadastro"),
        ({"database_url": "postgresql+asyncpg://u:p@localhost/disparador"}, "descartável"),
        ({"database_url": "postgresql+asyncpg://u:p@db.exemplo.com/disparador_sandbox"}, "não é local"),
        ({"webhook_public_url": "http://inseguro.exemplo.com"}, "HTTPS"),
    ],
)
def test_target_refused(values: dict[str, Any], message: str) -> None:
    assert any(message in problem for problem in target_problems(settings(**values)))


def test_target_refuses_production_and_meta() -> None:
    prod = build_settings(**D360_PROD, database_url=SANDBOX_DB, webhook_public_url=PUBLIC_URL)
    meta = build_settings(**META_SETTINGS, database_url=SANDBOX_DB, webhook_public_url=PUBLIC_URL)
    for target in (prod, meta):
        assert "só o sandbox" in target_problems(target)[0]


@pytest.mark.parametrize(
    "values", [{"wa_provider": "mock"}, {"database_url": "postgresql+asyncpg://u:p@localhost/x"}]
)
@respx.mock(assert_all_called=False)
async def test_refused_target_exits_nonzero_without_any_call(
    database: AsyncMock, values: dict[str, Any]
) -> None:
    route = respx.post(CONFIG_URL).respond(200, json={})
    assert await run(settings(**values), confirm=True) == 2
    assert not route.called
    database.assert_not_called()


@respx.mock(assert_all_called=False)
async def test_check_never_calls_provider(database: AsyncMock, capsys: pytest.CaptureFixture[str]) -> None:
    route = respx.post(CONFIG_URL).respond(200, json={})
    assert await run(settings(), confirm=False) == 0
    assert not route.called
    output = capsys.readouterr().out
    assert "disparador_sandbox" in output and "webhook_events: 0" in output
    assert "Nenhuma chamada ao provedor" in output


@respx.mock(assert_all_called=False)
async def test_effective_database_decides(database: AsyncMock) -> None:
    database.return_value = DatabaseState(name="disparador", webhook_events=7)
    route = respx.post(CONFIG_URL).respond(200, json={})
    assert await run(settings(), confirm=True) == 2
    assert not route.called


@respx.mock(assert_all_called=False)
async def test_connection_failure_is_refused_without_secrets(
    database: AsyncMock, capsys: pytest.CaptureFixture[str]
) -> None:
    database.side_effect = OSError("senha-do-banco")
    route = respx.post(CONFIG_URL).respond(200, json={})
    assert await run(settings(), confirm=True) == 2
    assert not route.called
    assert "senha-do-banco" not in capsys.readouterr().err


@respx.mock(assert_all_called=False)
async def test_confirm_requires_migrated_database(database: AsyncMock) -> None:
    database.return_value = DatabaseState(name="disparador_sandbox", webhook_events=None)
    route = respx.post(CONFIG_URL).respond(200, json={})
    assert await run(settings(), confirm=True) == 2
    assert not route.called
    assert await run(settings(), confirm=False) == 0


@respx.mock
async def test_confirm_posts_once_with_basic_and_prints_no_secret(
    database: AsyncMock, capsys: pytest.CaptureFixture[str]
) -> None:
    route = respx.post(CONFIG_URL).respond(200, json={"url": "ok"})

    assert await run(settings(), confirm=True) == 0

    assert route.call_count == 1
    sent = json.loads(route.calls.last.request.content)
    token = base64.b64encode(f"disparador:{WEBHOOK_BASIC_PASS}".encode()).decode()
    assert sent == {
        "url": f"{PUBLIC_URL}/webhooks/whatsapp",
        "headers": {"Authorization": f"Basic {token}"},
    }
    captured = capsys.readouterr()
    output = captured.out + captured.err
    for secret in (WEBHOOK_BASIC_PASS, token, "D360-KEY", "senha-do-banco"):
        assert secret not in output
    assert "não prova" in captured.out


@respx.mock
async def test_provider_refusal_is_not_repeated(
    database: AsyncMock, capsys: pytest.CaptureFixture[str]
) -> None:
    route = respx.post(CONFIG_URL).respond(400, json={"error": {"code": 100, "message": "headers"}})
    assert await run(settings(), confirm=True) == 1
    assert route.call_count == 1
    assert "HTTP 400" in capsys.readouterr().err


def test_args_default_to_check() -> None:
    assert parse_args([]).confirm is False
    assert parse_args(["--confirm"]).confirm is True
    with pytest.raises(SystemExit):
        parse_args(["--check", "--confirm"])


def test_main_reports_invalid_configuration_without_values(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def invalid() -> Any:
        return build_settings(**{**D360_SANDBOX, "webhook_basic_pass": SecretStr("curta-secreta")})

    monkeypatch.setattr(register_webhook, "get_settings", invalid)
    assert main([]) == 2
    captured = capsys.readouterr()
    assert "WEBHOOK_BASIC_PASS" in captured.err
    assert "curta-secreta" not in captured.err


async def test_inspect_database_propagates_connection_failure() -> None:
    dead = settings(database_url="postgresql+asyncpg://u:p@127.0.0.1:1/disparador_sandbox")
    with pytest.raises(OSError):
        await register_webhook.inspect_database(dead)
