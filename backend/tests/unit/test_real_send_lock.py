"""T11: trava global de envio real (WA_REAL_SEND_ENABLED). Nada aqui fala com a rede: respx captura tudo."""

import argparse
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
import respx
from pydantic import ValidationError

from app.core.config import Settings
from app.models.enums import SendEndpoint, TemplateCategory
from app.providers.d360 import D360Provider
from app.providers.meta_cloud import MetaCloudProvider
from app.providers.mock import MockProvider
from app.providers.permits import CURRENT_PERMIT, REAL_SEND_DISABLED_TITLE, SendPermit
from app.providers.types import (
    NOT_STARTED_KINDS,
    ErrorKind,
    SendOutcome,
    SendResult,
    SendTemplateRequest,
    SendTextRequest,
)
from scripts.send_test import REAL_SEND_REFUSED, main, parse_args, run
from tests.helpers import BASE_SETTINGS, D360_PROD, D360_SANDBOX, META_SETTINGS, build_settings

PROD = "https://waba-v2.360dialog.io"
NOT_ONBOARDED = 999001
REQ = SendTemplateRequest(
    to="5521999998888",
    template_name="oferta_produto",
    language="pt_BR",
    category=TemplateCategory.MARKETING,
    body_params=["Ana", "JBL", "sexta"],
    callback_data="r:1",
)
TEXT = SendTextRequest(to="5521999998888", body="Oi")
SUCCESS = {"contacts": [{"wa_id": "5521999998888"}], "messages": [{"id": "wamid.T11"}]}


def _locked(**provider: Any) -> Settings:
    """Provedor real SEM a trava ligada: o estado padrão de qualquer ambiente."""
    return build_settings(**{**provider, "wa_real_send_enabled": False})


def _without_flag(**provider: Any) -> Settings:
    values = {k: v for k, v in provider.items() if k != "wa_real_send_enabled"}
    return build_settings(**values)


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=15) as http_client:
        yield http_client


# ---------------- configuração ----------------


def test_absent_flag_is_false_and_blocks_every_real_provider() -> None:
    for provider in (D360_SANDBOX, D360_PROD, META_SETTINGS):
        settings = _without_flag(**provider)
        assert settings.wa_real_send_enabled is False
        assert settings.sends_real_messages is True
        assert settings.real_send_allowed is False


def test_absent_flag_from_the_environment_is_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WA_REAL_SEND_ENABLED", raising=False)
    values = {k: v for k, v in D360_SANDBOX.items() if k != "wa_real_send_enabled"}
    settings = Settings(_env_file=None, **BASE_SETTINGS, **values)
    assert settings.real_send_allowed is False


def test_meta_test_number_does_not_bypass_the_lock() -> None:
    # is_sandbox da Meta vem de META_IS_TEST_NUMBER (padrão true): a trava não pode depender disso.
    settings = _without_flag(**META_SETTINGS, meta_is_test_number=True)
    assert settings.is_sandbox is True
    assert settings.real_send_allowed is False


@pytest.mark.parametrize("raw", ["", "  ", "false", "FALSE", " False "])
def test_false_or_empty_values_keep_the_lock_closed(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("WA_REAL_SEND_ENABLED", raw)
    settings = _without_flag(**D360_SANDBOX)
    assert settings.wa_real_send_enabled is False
    assert settings.real_send_allowed is False


@pytest.mark.parametrize("raw", ["true", "TRUE", " true ", "True"])
def test_only_true_opens_the_lock(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("WA_REAL_SEND_ENABLED", raw)
    settings = _without_flag(**D360_SANDBOX)
    assert settings.wa_real_send_enabled is True
    assert settings.real_send_allowed is True


@pytest.mark.parametrize(
    "raw", ["1", "0", "yes", "no", "on", "off", "sim", "tru", "true!", "t", "verdadeiro"]
)
def test_invalid_values_refuse_the_boot(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("WA_REAL_SEND_ENABLED", raw)
    with pytest.raises(ValidationError, match="WA_REAL_SEND_ENABLED aceita só true ou false"):
        _without_flag(**D360_SANDBOX)


@pytest.mark.parametrize("raw", [1, 0, 1.0, None, [], {}])
def test_non_string_non_bool_values_are_refused(raw: object) -> None:
    with pytest.raises(ValidationError):
        build_settings(**{**D360_SANDBOX, "wa_real_send_enabled": raw})


def test_invalid_value_error_does_not_echo_the_raw_input(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WA_REAL_SEND_ENABLED", "valor-secreto-errado")
    with pytest.raises(ValidationError) as excinfo:
        _without_flag(**D360_SANDBOX)
    messages = " ".join(err["msg"] for err in excinfo.value.errors(include_input=False))
    assert "valor-secreto-errado" not in messages


def test_mock_is_never_affected() -> None:
    for flag in (False, True):
        settings = build_settings(wa_real_send_enabled=flag)
        assert settings.sends_real_messages is False
        assert settings.real_send_allowed is True


def test_bypassed_validation_cannot_open_the_lock() -> None:
    # model_construct pula o validador: um valor "verdadeiro" que não seja o bool True continua bloqueado.
    settings = Settings.model_construct(**{**BASE_SETTINGS, **D360_SANDBOX, "wa_real_send_enabled": "1"})
    assert settings.real_send_allowed is False


def test_not_started_kinds_include_the_lock() -> None:
    assert ErrorKind.SEND_DISABLED in NOT_STARTED_KINDS
    assert ErrorKind.RATE_DEFERRED in NOT_STARTED_KINDS
    assert ErrorKind.OUTCOME_UNKNOWN not in NOT_STARTED_KINDS


# ---------------- provedores: nenhum HTTP com a trava fechada ----------------


def _assert_disabled(result: SendResult) -> None:
    assert result.outcome is SendOutcome.REJECTED  # comprovadamente não enviado: nunca UNKNOWN
    assert result.wamid is None and result.http_status is None
    assert result.error is not None and result.error.kind is ErrorKind.SEND_DISABLED
    assert result.error.title == REAL_SEND_DISABLED_TITLE


@pytest.mark.parametrize(
    ("provider", "settings"),
    [
        ("d360", D360_SANDBOX),
        ("d360", D360_PROD),
        ("meta", META_SETTINGS),
        ("meta", {**META_SETTINGS, "meta_use_marketing_messages_api": True}),
    ],
)
async def test_real_providers_make_no_http_call_when_locked(
    client: httpx.AsyncClient, provider: str, settings: dict[str, Any]
) -> None:
    with respx.mock(assert_all_called=False) as router:
        anything = router.route()  # qualquer requisição seria contada aqui
        built = _locked(**settings)
        impl = D360Provider(built, client) if provider == "d360" else MetaCloudProvider(built, client)
        _assert_disabled(await impl.send_template(REQ))
        _assert_disabled(await impl.send_text(TEXT))
        assert anything.call_count == 0


async def test_lock_is_checked_before_the_rate_slot_is_spent(client: httpx.AsyncClient) -> None:
    acquired: list[str] = []

    async def acquire() -> bool:
        acquired.append("vaga")
        return True

    token = CURRENT_PERMIT.set(SendPermit(max_lag_seconds=0.025, acquire=acquire))
    try:
        with respx.mock(assert_all_called=False) as router:
            anything = router.route()
            _assert_disabled(await D360Provider(_locked(**D360_SANDBOX), client).send_template(REQ))
            assert anything.call_count == 0
    finally:
        CURRENT_PERMIT.reset(token)
    assert acquired == []  # trava fechada não gasta vaga do número


async def test_disabling_during_the_rate_wait_blocks_the_post(client: httpx.AsyncClient) -> None:
    """A vaga demora; enquanto isso a trava fecha. Depois da espera, o POST não sai."""
    settings = build_settings(**D360_SANDBOX)
    assert settings.real_send_allowed is True

    async def slow_acquire() -> bool:
        settings.wa_real_send_enabled = False  # desabilitado durante a espera pela vaga
        return True

    token = CURRENT_PERMIT.set(SendPermit(max_lag_seconds=0.025, acquire=slow_acquire))
    try:
        with respx.mock(assert_all_called=False) as router:
            anything = router.route()
            _assert_disabled(await D360Provider(settings, client).send_template(REQ))
            assert anything.call_count == 0
    finally:
        CURRENT_PERMIT.reset(token)


async def test_fallback_is_blocked_when_the_lock_closes_between_the_two_posts(
    client: httpx.AsyncClient,
) -> None:
    settings = build_settings(**D360_PROD, d360_mm_fallback_error_codes=[NOT_ONBOARDED])

    def refuse_and_close(_request: httpx.Request) -> httpx.Response:
        settings.wa_real_send_enabled = False
        return httpx.Response(400, json={"error": {"code": NOT_ONBOARDED}})

    with respx.mock(assert_all_called=False) as router:
        mm = router.post(f"{PROD}/marketing_messages").mock(side_effect=refuse_and_close)
        messages = router.post(f"{PROD}/messages").respond(200, json=SUCCESS)
        result = await D360Provider(settings, client).send_template(REQ)

    assert mm.call_count == 1 and messages.call_count == 0  # o fallback (/messages, +7%) não saiu
    assert result.outcome is SendOutcome.REJECTED and result.wamid is None
    assert result.error is not None and result.error.kind is ErrorKind.SEND_DISABLED
    assert result.endpoint_used is SendEndpoint.MARKETING_MESSAGES
    assert "trava de envio real" in (result.error.title or "")


async def test_open_lock_with_respx_still_sends(client: httpx.AsyncClient) -> None:
    """Continuidade: com a trava ligada (só no processo do teste), o sandbox continua testável."""
    with respx.mock(assert_all_called=False) as router:
        route = router.post("https://waba-sandbox.360dialog.io/v1/messages").respond(
            201, json={"messages": [{"id": "wamid.SANDBOX"}]}
        )
        result = await D360Provider(build_settings(**D360_SANDBOX), client).send_template(REQ)
    assert result.ok and route.call_count == 1


async def test_mock_provider_sends_with_the_flag_false() -> None:
    result = await MockProvider(
        build_settings(mock_emit_webhooks=False, wa_real_send_enabled=False)
    ).send_template(REQ)
    assert result.ok


# ---------------- scripts/send_test.py ----------------


def _args(*argv: str) -> argparse.Namespace:
    return parse_args(list(argv))


def _no_permits(calls: list[str]) -> Any:
    @asynccontextmanager
    async def permits(_settings: Settings) -> AsyncIterator[SendPermit]:
        calls.append("permit")

        async def acquire() -> bool:
            return True

        yield SendPermit(max_lag_seconds=0.025, acquire=acquire)

    return permits


async def test_send_test_run_refuses_before_creating_the_provider() -> None:
    calls: list[str] = []
    args = _args(
        "--to", "5521999998888", "--template", "oferta_produto"
    )  # sem --category: listaria templates
    with respx.mock(assert_all_called=False) as router:
        anything = router.route()
        result = await run(_locked(**D360_SANDBOX), args, _no_permits(calls))
        assert anything.call_count == 0
    assert result.error is not None and result.error.kind is ErrorKind.SEND_DISABLED
    assert calls == []  # nem a vaga do número foi pedida


@pytest.mark.parametrize("settings", [D360_SANDBOX, D360_PROD, META_SETTINGS])
def test_send_test_main_exits_2_with_no_http(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], settings: dict[str, Any]
) -> None:
    monkeypatch.setattr("scripts.send_test.get_settings", lambda: _without_flag(**settings))
    with respx.mock(assert_all_called=False) as router:
        anything = router.route()
        code = main(["--to", "5521999998888", "--template", "oferta_produto", "--category", "MARKETING"])
        assert anything.call_count == 0
    assert code == 2
    assert REAL_SEND_REFUSED in capsys.readouterr().err


def test_send_test_main_reports_a_lock_closed_mid_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A trava fecha depois da checagem inicial (na espera pela vaga): exit 2, sem HTTP de envio."""
    settings = build_settings(**D360_SANDBOX)

    @asynccontextmanager
    async def closing_permits(_settings: Settings) -> AsyncIterator[SendPermit]:
        async def acquire() -> bool:
            settings.wa_real_send_enabled = False
            return True

        yield SendPermit(max_lag_seconds=0.025, acquire=acquire)

    monkeypatch.setattr("scripts.send_test.get_settings", lambda: settings)
    monkeypatch.setattr("scripts.send_test.number_permit", closing_permits)
    with respx.mock(assert_all_called=False) as router:
        anything = router.route()
        code = main(["--to", "5521999998888", "--template", "oferta_produto", "--category", "MARKETING"])
        assert anything.call_count == 0
    assert code == 2
    assert REAL_SEND_REFUSED in capsys.readouterr().out


def test_send_test_with_mock_is_unaffected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "scripts.send_test.get_settings",
        lambda: build_settings(mock_emit_webhooks=False, wa_real_send_enabled=False),
    )
    assert main(["--to", "5521999998888", "--template", "oferta_produto", "--param", "a"]) == 0
