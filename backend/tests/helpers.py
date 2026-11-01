from typing import Any

from app.core.config import Settings

BASE_SETTINGS: dict[str, Any] = {
    "database_url": "postgresql+asyncpg://u:p@localhost:5432/db",
    "jwt_secret": "x" * 64,
}

META_SETTINGS: dict[str, Any] = {
    "wa_provider": "meta",
    "meta_access_token": "META-TOKEN-123",
    "meta_phone_number_id": "PHONE_ID",
    "meta_waba_id": "WABA_ID",
    "meta_app_secret": "app-secret",
    "meta_webhook_verify_token": "verify",
}

WEBHOOK_BASIC_PASS = "senha-de-teste-do-webhook-com-32-caracteres"
WEBHOOK_SIGNING_SECRET = "segredo-de-teste-da-assinatura"

D360_SANDBOX: dict[str, Any] = {
    "wa_provider": "d360",
    "d360_api_key": "D360-KEY",
    "webhook_basic_user": "disparador",
    "webhook_basic_pass": WEBHOOK_BASIC_PASS,
}
D360_PROD: dict[str, Any] = {
    **D360_SANDBOX,
    "d360_base_url": "https://waba-v2.360dialog.io",
    "d360_messages_path": "/messages",
    "d360_webhook_signing_secret": WEBHOOK_SIGNING_SECRET,
}


def build_settings(**overrides: Any) -> Settings:
    """Settings isolado do .env, com o mínimo obrigatório + overrides."""
    values = {"wa_provider": "mock", **BASE_SETTINGS, **overrides}
    return Settings(_env_file=None, **values)
