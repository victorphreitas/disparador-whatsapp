from typing import Any

from app.core.config import Settings

BASE_SETTINGS: dict[str, Any] = {
    "database_url": "postgresql+asyncpg://u:p@localhost:5432/db",
    "jwt_secret": "x" * 64,
}

# T11: os dicionários de provedor real ligam a trava de envio real de propósito. Os testes que os usam
# falam com respx (nunca com a rede); o padrão false é coberto em tests/*/test_real_send_lock.py.
META_SETTINGS: dict[str, Any] = {
    "wa_provider": "meta",
    "wa_real_send_enabled": True,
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
    "wa_real_send_enabled": True,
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
# Canal fictício do cliente direto: ids numéricos inventados, sem relação com contas reais.
DIRECT_PHONE_NUMBER_ID = "100000000000001"
DIRECT_WABA_ID = "200000000000002"
D360_DIRECT: dict[str, Any] = {
    **D360_SANDBOX,
    "d360_base_url": "https://waba-v2.360dialog.io",
    "d360_messages_path": "/messages",
    "d360_client_type": "direct",
    "d360_phone_number_id": DIRECT_PHONE_NUMBER_ID,
    "d360_waba_id": DIRECT_WABA_ID,
    "d360_direct_webhook_confirmed": True,
}


def build_settings(**overrides: Any) -> Settings:
    """Settings isolado do .env, com o mínimo obrigatório + overrides."""
    values = {"wa_provider": "mock", **BASE_SETTINGS, **overrides}
    return Settings(_env_file=None, **values)
