from datetime import time
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.config import Settings

BASE: dict[str, Any] = {
    "database_url": "postgresql+asyncpg://u:p@localhost:5432/db",
    "jwt_secret": "x" * 64,
}

META_REQUIRED = {
    "meta_access_token": "token",
    "meta_phone_number_id": "123",
    "meta_waba_id": "456",
    "meta_app_secret": "secret",
    "meta_webhook_verify_token": "verify",
}


def make(**overrides: Any) -> Settings:
    return Settings(_env_file=None, **{**BASE, **overrides})


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Variáveis do shell não podem vazar para estes testes."""
    for name in list(Settings.model_fields):
        monkeypatch.delenv(name.upper(), raising=False)


def test_mock_provider_needs_no_credentials() -> None:
    settings = make(wa_provider="mock")
    assert settings.is_sandbox is True


def test_meta_requires_all_credentials() -> None:
    with pytest.raises(ValidationError) as exc:
        make(wa_provider="meta")
    message = str(exc.value)
    for name in ("META_ACCESS_TOKEN", "META_PHONE_NUMBER_ID", "META_WABA_ID", "META_APP_SECRET"):
        assert name in message
    assert "META_WEBHOOK_VERIFY_TOKEN" in message


@pytest.mark.parametrize("missing", sorted(META_REQUIRED))
def test_meta_rejects_each_missing_credential(missing: str) -> None:
    values = {**META_REQUIRED, missing: "   "}
    with pytest.raises(ValidationError, match=missing.upper()):
        make(wa_provider="meta", **values)


def test_meta_with_credentials_is_valid() -> None:
    settings = make(wa_provider="meta", **META_REQUIRED)
    assert settings.is_sandbox is True
    assert make(wa_provider="meta", meta_is_test_number=False, **META_REQUIRED).is_sandbox is False


def test_d360_requires_api_key() -> None:
    with pytest.raises(ValidationError, match="D360_API_KEY"):
        make(wa_provider="d360")


def test_d360_sandbox_detection() -> None:
    sandbox = make(wa_provider="d360", d360_api_key="k")
    assert sandbox.is_d360_sandbox is True
    assert sandbox.is_sandbox is True
    prod = make(wa_provider="d360", d360_api_key="k", d360_base_url="https://waba-v2.360dialog.io")
    assert prod.is_d360_sandbox is False
    assert prod.is_sandbox is False


def test_invalid_provider_and_env_are_rejected() -> None:
    with pytest.raises(ValidationError):
        make(wa_provider="twilio")
    with pytest.raises(ValidationError):
        make(app_env="staging")


def test_parses_types_from_env_strings() -> None:
    settings = make(
        send_window_start="08:30",
        send_window_days="Mon, tue ,sat",
        opt_out_keywords="sair,Parar",
        price_marketing_usd="0.0625",
    )
    assert settings.send_window_start == time(8, 30)
    assert settings.send_window_days == ["mon", "tue", "sat"]
    assert settings.opt_out_keywords == ["SAIR", "PARAR"]
    assert settings.price_marketing_usd == Decimal("0.0625")


def test_reads_comma_lists_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEND_WINDOW_DAYS", "mon,wed")
    assert make().send_window_days == ["mon", "wed"]


def test_window_accepts_seconds() -> None:
    assert make(send_window_start="08:30:15").send_window_start == time(8, 30, 15)


@pytest.mark.parametrize("value", ["09:00-03:00", "09:00:00Z", "09:00+02:00", "32400"])
def test_window_rejects_anything_but_local_time(value: str) -> None:
    """Com offset o boot passaria e a comparação com a hora local quebraria o worker no meio da campanha."""
    with pytest.raises(ValidationError, match="sem fuso"):
        make(send_window_start=value)
    with pytest.raises(ValidationError, match="sem fuso"):
        make(send_window_end=value)


def test_rejects_invalid_window_and_days() -> None:
    with pytest.raises(ValidationError, match="SEND_WINDOW_START"):
        make(send_window_start="20:00", send_window_end="09:00")
    with pytest.raises(ValidationError, match="SEND_WINDOW_DAYS"):
        make(send_window_days="mon,funday")


def test_rejects_invalid_timezone_and_sync_url() -> None:
    with pytest.raises(ValidationError, match="APP_TIMEZONE"):
        make(app_timezone="Mars/Olympus")
    with pytest.raises(ValidationError, match="asyncpg"):
        make(database_url="postgresql://u:p@localhost/db")


def test_defer_131049_must_be_at_least_24h() -> None:
    with pytest.raises(ValidationError):
        make(defer_131049_hours=12)


def test_production_requires_strong_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        make(app_env="production", jwt_secret='gere-com: python -c "..."')
    assert make(app_env="production").app_env == "production"


def test_secrets_are_not_exposed_in_repr() -> None:
    settings = make(wa_provider="d360", d360_api_key="super-secret-key")
    assert "super-secret-key" not in repr(settings)
    assert settings.d360_api_key.get_secret_value() == "super-secret-key"


def test_mm_fallback_error_codes(monkeypatch: pytest.MonkeyPatch) -> None:
    assert make().d360_mm_fallback_error_codes == []
    assert make(d360_mm_fallback_error_codes="123, 456").d360_mm_fallback_error_codes == [123, 456]
    monkeypatch.setenv("D360_MM_FALLBACK_ERROR_CODES", "")
    assert make().d360_mm_fallback_error_codes == []
    monkeypatch.setenv("D360_MM_FALLBACK_ERROR_CODES", "999001")
    assert make().d360_mm_fallback_error_codes == [999001]
    with pytest.raises(ValidationError):
        make(d360_mm_fallback_error_codes="abc")
