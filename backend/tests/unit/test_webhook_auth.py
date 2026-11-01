import base64
import hashlib
import hmac
import json
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError
from starlette.datastructures import Headers

from app.core.config import Settings, WebhookAuthProfile, d360_known_host
from app.webhooks.auth import authenticate, header_names, storable_headers
from app.webhooks.whatsapp import MAX_JSON_DEPTH, parse_event
from tests.helpers import (
    D360_PROD,
    D360_SANDBOX,
    META_SETTINGS,
    WEBHOOK_BASIC_PASS,
    WEBHOOK_SIGNING_SECRET,
    build_settings,
)

BODY = b'{"object":"whatsapp_business_account"}'
PROD_URL = "https://waba-v2.360dialog.io"
SANDBOX_URL = "https://waba-sandbox.360dialog.io"


def basic(user: str = "disparador", password: str = WEBHOOK_BASIC_PASS) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def sign(body: bytes = BODY, secret: str = WEBHOOK_SIGNING_SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def headers(*pairs: tuple[str, str]) -> Headers:
    return Headers(raw=[(name.lower().encode("latin-1"), value.encode("latin-1")) for name, value in pairs])


def sandbox() -> Settings:
    return build_settings(**D360_SANDBOX)


def production() -> Settings:
    return build_settings(**D360_PROD)


def prod_headers(*, auth: str | None = None, signature: str | None = None) -> Headers:
    return headers(("authorization", auth or basic()), ("x-360dialog-signature", signature or sign()))


# ---------------- perfis ----------------


@pytest.mark.parametrize(
    ("overrides", "profile"),
    [
        ({}, WebhookAuthProfile.MOCK),
        ({"app_env": "test"}, WebhookAuthProfile.MOCK),
        ({"app_env": "production"}, WebhookAuthProfile.DISABLED),
        (META_SETTINGS, WebhookAuthProfile.DISABLED),
        ({**META_SETTINGS, "app_env": "production"}, WebhookAuthProfile.DISABLED),
        (D360_SANDBOX, WebhookAuthProfile.D360_SANDBOX),
        (D360_PROD, WebhookAuthProfile.D360_PRODUCTION),
        ({**D360_PROD, "app_env": "production"}, WebhookAuthProfile.D360_PRODUCTION),
    ],
)
def test_profile_is_derived_from_configuration(
    overrides: dict[str, Any], profile: WebhookAuthProfile
) -> None:
    assert build_settings(**overrides).webhook_auth_profile is profile


def test_environment_variable_cannot_choose_profile() -> None:
    settings = build_settings(**D360_PROD, webhook_auth_mode="basic", webhook_auth_profile="d360_sandbox")
    assert settings.webhook_auth_profile is WebhookAuthProfile.D360_PRODUCTION


@pytest.mark.parametrize(
    "url",
    [
        "http://waba-sandbox.360dialog.io",
        "https://waba-sandbox.360dialog.io:8443",
        "https://waba-sandbox.360dialog.io/v1",
        "https://waba-sandbox.360dialog.io?x=1",
        "https://waba-sandbox.360dialog.io.exemplo.com",
        "https://sandbox.exemplo.com",
        "https://exemplo.com/waba-sandbox.360dialog.io",
        "https://u:p@waba-v2.360dialog.io",
        "https://exemplo.com\\@waba-v2.360dialog.io",
        "https://waba-sandbox.360dialog.io:porta",
        "https://waba-sandbox.360dialog.io:0",
        "https://waba-sandbox.360dialog.io:",
        "https://:@waba-sandbox.360dialog.io",
        "https://waba-sandbox.360dialog.io?",
        "https://waba-sandbox.360dialog.io#",
        "https://waba-sandbox\n.360dialog.io",
        "https://waba-sandbox.360dialog.io\t",
        "\thttps://waba-sandbox.360dialog.io",
        "",
    ],
)
def test_boot_refuses_d360_url_outside_contract(url: str) -> None:
    assert d360_known_host(url) is None
    with pytest.raises(ValidationError, match="D360_BASE_URL"):
        build_settings(**{**D360_SANDBOX, "d360_base_url": url})


@pytest.mark.parametrize(
    "url", [SANDBOX_URL, SANDBOX_URL + "/", SANDBOX_URL.upper().replace("HTTPS", "https")]
)
def test_known_host_accepts_exact_base(url: str) -> None:
    assert d360_known_host(url) == "waba-sandbox.360dialog.io"


def test_sandbox_detection_uses_exact_host_even_without_validators() -> None:
    lookalike = sandbox().model_copy(update={"d360_base_url": "https://sandbox.exemplo.com"})
    assert lookalike.is_d360_sandbox is False
    assert lookalike.is_sandbox is False


def test_boot_refuses_sandbox_in_production() -> None:
    with pytest.raises(ValidationError, match="não aceita o sandbox"):
        build_settings(**D360_SANDBOX, app_env="production")


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"webhook_basic_user": ""}, "WEBHOOK_BASIC_USER"),
        ({"webhook_basic_user": "   "}, "WEBHOOK_BASIC_USER"),
        ({"webhook_basic_user": "dis:parador"}, "WEBHOOK_BASIC_USER"),
        ({"webhook_basic_pass": ""}, "WEBHOOK_BASIC_PASS"),
        ({"webhook_basic_pass": "x" * 31}, "WEBHOOK_BASIC_PASS"),
        ({"webhook_basic_pass": "gere-" + "x" * 40}, "WEBHOOK_BASIC_PASS"),
        ({"webhook_basic_pass": " " * 40}, "WEBHOOK_BASIC_PASS"),
        ({"webhook_basic_pass": "x" * 31 + " " * 9}, "WEBHOOK_BASIC_PASS"),
    ],
)
@pytest.mark.parametrize("base", [D360_SANDBOX, D360_PROD], ids=["sandbox", "producao"])
def test_boot_requires_strong_basic(base: dict[str, Any], overrides: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        build_settings(**{**base, **overrides})


@pytest.mark.parametrize("secret", ["", "   "])
def test_boot_requires_signing_secret_in_production(secret: str) -> None:
    with pytest.raises(ValidationError, match="D360_WEBHOOK_SIGNING_SECRET"):
        build_settings(**{**D360_PROD, "d360_webhook_signing_secret": secret})


def test_sandbox_does_not_require_signing_secret() -> None:
    assert build_settings(**D360_SANDBOX).webhook_auth_profile is WebhookAuthProfile.D360_SANDBOX


def test_boot_error_text_never_shows_secrets() -> None:
    """str(exc) é o que aparece no traceback do boot; é ele que precisa estar limpo."""
    secrets = {
        "webhook_basic_pass": "senha-curta-secreta",
        "d360_api_key": "chave-api-secreta",
        "d360_webhook_signing_secret": "assinatura-secreta",
        "database_url": "postgresql+asyncpg://u:senha-do-banco@localhost/db",
    }
    with pytest.raises(ValidationError) as caught:
        build_settings(**{**D360_SANDBOX, **secrets})
    text = str(caught.value)
    assert "WEBHOOK_BASIC_PASS" in text
    for value in ("senha-curta-secreta", "chave-api-secreta", "assinatura-secreta", "senha-do-banco"):
        assert value not in text


def test_invalid_combination_never_authenticates_without_validators() -> None:
    """model_copy pula os validadores; o perfil precisa falhar fechado mesmo assim."""
    unknown_host = sandbox().model_copy(update={"d360_base_url": "https://exemplo.com"})
    sandbox_in_production = sandbox().model_copy(update={"app_env": "production"})
    for settings in (unknown_host, sandbox_in_production):
        assert settings.webhook_auth_profile is WebhookAuthProfile.DISABLED
        assert authenticate(settings, headers(("authorization", basic())), BODY) == "profile_disabled"


# ---------------- Basic ----------------


def test_basic_valid() -> None:
    assert authenticate(sandbox(), headers(("authorization", basic())), BODY) is None
    assert (
        authenticate(sandbox(), headers(("authorization", basic().replace("Basic", "basic"))), BODY) is None
    )


@pytest.mark.parametrize(
    "value",
    [
        basic(user="outro"),
        basic(password="senha-errada-com-tamanho-parecido-00000"),
        "Bearer abc",
        "Basic",
        "Basic !!!nao-base64!!!",
        "Basic " + base64.b64encode(b"sem-separador").decode(),
        "Basic " + base64.b64encode(b":").decode(),
        "Basic áéí",
    ],
    ids=["usuario", "senha", "bearer", "vazio", "base64", "sem-dois-pontos", "so-separador", "nao-ascii"],
)
def test_basic_invalid(value: str) -> None:
    assert authenticate(sandbox(), headers(("authorization", value)), BODY) == "basic_invalid"


def test_basic_missing() -> None:
    assert authenticate(sandbox(), headers(), BODY) == "basic_missing"


def test_basic_duplicated_header_is_refused() -> None:
    pair = ("authorization", basic())
    assert authenticate(sandbox(), headers(pair, pair), BODY) == "basic_invalid"


@pytest.mark.parametrize(
    "update", [{"webhook_basic_pass": SecretStr("")}, {"webhook_basic_user": ""}], ids=["senha", "usuario"]
)
def test_empty_secret_never_authenticates_basic(update: dict[str, Any]) -> None:
    settings = sandbox().model_copy(update=update)
    empty = basic(user=settings.webhook_basic_user, password=settings.webhook_basic_pass.get_secret_value())
    assert authenticate(settings, headers(("authorization", empty)), BODY) == "basic_invalid"


# ---------------- HMAC e ausência de downgrade ----------------


def test_production_accepts_basic_and_signature() -> None:
    assert authenticate(production(), prod_headers(), BODY) is None


@pytest.mark.parametrize(
    ("signature", "body"),
    [
        (sign(secret="outro-segredo"), BODY),
        (sign(), BODY + b" "),
        (sign(BODY.replace(b"whatsapp", b"whatsapP")), BODY),
        ("sha256=" + sign(), BODY),
        (sign().upper(), BODY),
        (sign()[:-1], BODY),
        (sign() + "0", BODY),
        ("z" * 64, BODY),
    ],
    ids=["segredo", "corpo-alterado", "um-byte", "prefixo", "maiusculas", "curta", "longa", "nao-hex"],
)
def test_signature_invalid(signature: str, body: bytes) -> None:
    assert authenticate(production(), prod_headers(signature=signature), body) == "signature_invalid"


def test_signature_is_over_received_bytes_not_reserialized_json() -> None:
    body = b'{ "b": 1,   "a": 2 }'
    reserialized = json.dumps(json.loads(body), separators=(",", ":"), sort_keys=True).encode()
    assert authenticate(production(), prod_headers(signature=sign(reserialized)), body) == "signature_invalid"
    assert authenticate(production(), prod_headers(signature=sign(body)), body) is None


def test_no_fallback_basic_without_signature() -> None:
    assert authenticate(production(), headers(("authorization", basic())), BODY) == "signature_missing"


def test_no_fallback_signature_without_basic() -> None:
    assert authenticate(production(), headers(("x-360dialog-signature", sign())), BODY) == "basic_missing"


def test_both_wrong_reports_failure() -> None:
    assert (
        authenticate(production(), prod_headers(auth=basic(user="x"), signature="0" * 64), BODY) is not None
    )


def test_empty_signing_secret_never_authenticates() -> None:
    settings = production().model_copy(update={"d360_webhook_signing_secret": SecretStr("")})
    assert authenticate(settings, prod_headers(signature=sign(secret="")), BODY) == "signature_invalid"


def test_sandbox_ignores_signature_alone() -> None:
    assert authenticate(sandbox(), headers(("x-360dialog-signature", sign())), BODY) == "basic_missing"


# ---------------- mock e perfis desativados ----------------


def test_mock_token() -> None:
    settings = build_settings(webhook_basic_pass="segredo-do-mock")
    assert authenticate(settings, headers(("x-mock-token", "segredo-do-mock")), BODY) is None
    assert authenticate(settings, headers(("x-mock-token", "errado")), BODY) == "mock_token_invalid"
    assert authenticate(settings, headers(("x-mock-token", "é")), BODY) == "mock_token_invalid"
    assert authenticate(settings, headers(), BODY) == "mock_token_missing"


def test_mock_with_empty_secret_never_authenticates() -> None:
    assert authenticate(build_settings(), headers(("x-mock-token", "")), BODY) == "mock_token_invalid"


def test_example_placeholder_never_authenticates() -> None:
    """O valor do .env.example é público; copiá-lo equivale a não configurar."""
    placeholder = "gere-um-segredo-longo"
    mock = build_settings(webhook_basic_pass=placeholder)
    assert authenticate(mock, headers(("x-mock-token", placeholder)), BODY) == "mock_token_invalid"

    copied = sandbox().model_copy(update={"webhook_basic_pass": SecretStr(placeholder)})
    assert (
        authenticate(copied, headers(("authorization", basic(password=placeholder))), BODY) == "basic_invalid"
    )


def test_mock_token_refused_in_production() -> None:
    settings = build_settings(webhook_basic_pass="segredo-do-mock", app_env="production")
    assert authenticate(settings, headers(("x-mock-token", "segredo-do-mock")), BODY) == "profile_disabled"


def test_meta_is_not_supported() -> None:
    settings = build_settings(**META_SETTINGS, webhook_basic_pass="segredo")
    pairs = (("authorization", basic(password="segredo")), ("x-hub-signature-256", "sha256=" + sign()))
    assert authenticate(settings, headers(*pairs), BODY) == "profile_disabled"


# ---------------- headers ----------------


def test_storable_headers_keep_names_but_not_sensitive_values() -> None:
    received = headers(
        ("Authorization", "Basic segredo"),
        ("X-360dialog-Signature", "assinatura-secreta"),
        ("X-Mock-Token", "token-secreto"),
        ("Cookie", "sessao-secreta"),
        ("Content-Type", "application/json"),
        ("User-Agent", "360dialog"),
    )
    stored = storable_headers(received)
    assert stored == {
        "content_type": "application/json",
        "user_agent": "360dialog",
        "names": [
            "authorization", "content-type", "cookie", "user-agent", "x-360dialog-signature", "x-mock-token",
        ],
    }  # fmt: skip
    assert "secret" not in json.dumps(stored) and "segredo" not in json.dumps(stored)


def test_header_storage_and_names_are_bounded() -> None:
    received = headers(*((f"x-{i:03}-{'n' * 100}", "v") for i in range(100)), ("user-agent", "u" * 1000))
    assert len(header_names(received)) == 64
    assert all(len(name) <= 64 for name in header_names(received))
    assert len(storable_headers(received)["user_agent"]) == 256


# ---------------- JSON ----------------


def test_parse_event_accepts_object() -> None:
    assert parse_event('{"a": "ação 😀", "b": [1, 2.5, null, true]}'.encode()) == {
        "a": "ação 😀",
        "b": [1, 2.5, None, True],
    }
    assert parse_event(b"{}") == {}


def _nested(depth: int) -> bytes:
    return ('{"a":' * depth + "1" + "}" * depth).encode()


def test_parse_event_depth_limit() -> None:
    assert parse_event(_nested(MAX_JSON_DEPTH)) is not None
    assert parse_event(_nested(MAX_JSON_DEPTH + 1)) is None
