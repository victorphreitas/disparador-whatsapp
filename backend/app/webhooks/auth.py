"""Autenticação do receptor de webhook, por perfil fixo (Settings.webhook_auth_profile).

Fail-closed: não há fallback entre mecanismos. Cada perfil aceita exatamente um mecanismo (ou a combinação
fixa dele), e uma credencial de outra modalidade nunca autentica:
- mock: X-Mock-Token;
- d360_sandbox: Basic;
- d360_production (parceiro): Basic e HMAC, sempre os dois avaliados e os dois obrigatórios;
- d360_production_direct (cliente direto): Basic do cadastro do webhook, conforme a doc Client da 360dialog. O
  vínculo do envelope com o canal configurado é conferido depois, no receptor (app/webhooks/channel.py).
Nenhuma função aqui devolve ou registra valores recebidos.
"""

import base64
import hashlib
import hmac
from typing import Any

from starlette.datastructures import Headers

from app.core.config import Settings, WebhookAuthProfile

SIGNATURE_HEADER = "x-360dialog-signature"
MOCK_TOKEN_HEADER = "x-mock-token"

_MAX_HEADER_NAMES = 64
_MAX_HEADER_NAME_LENGTH = 64
_MAX_HEADER_VALUE_LENGTH = 256


def _verify_basic(settings: Settings, headers: Headers) -> str | None:
    user = settings.webhook_basic_user.encode()
    password = settings.webhook_basic_pass.get_secret_value().encode()
    values = headers.getlist("authorization")
    if not values:
        return "basic_missing"
    scheme, _, token = values[0].partition(" ")
    configured = bool(user.strip()) and settings.webhook_pass_is_usable
    if len(values) != 1 or scheme.lower() != "basic" or not configured:
        return "basic_invalid"
    try:
        decoded = base64.b64decode(token.encode("ascii"), validate=True)
    except ValueError:
        return "basic_invalid"
    received_user, separator, received_password = decoded.partition(b":")
    # Os dois compare_digest sempre rodam: `&` não tem curto-circuito.
    matches = hmac.compare_digest(received_user, user) & hmac.compare_digest(received_password, password)
    return None if separator and matches else "basic_invalid"


def _verify_signature(settings: Settings, headers: Headers, body: bytes) -> str | None:
    secret = settings.d360_webhook_signing_secret.get_secret_value().encode()
    values = headers.getlist(SIGNATURE_HEADER)
    if not values:
        return "signature_missing"
    if len(values) != 1 or not secret.strip():
        return "signature_invalid"
    expected = hmac.new(secret, body, hashlib.sha256).hexdigest()
    return None if hmac.compare_digest(expected.encode(), values[0].encode()) else "signature_invalid"


def _verify_mock_token(settings: Settings, headers: Headers) -> str | None:
    expected = settings.webhook_basic_pass.get_secret_value().encode()
    values = headers.getlist(MOCK_TOKEN_HEADER)
    if not values:
        return "mock_token_missing"
    received = values[0].encode("latin-1")  # a codificação em que o ASGI entrega os headers
    if len(values) != 1 or not settings.webhook_pass_is_usable or not hmac.compare_digest(received, expected):
        return "mock_token_invalid"
    return None


def authenticate(settings: Settings, headers: Headers, body: bytes) -> str | None:
    """Devolve None se autenticou; senão, o motivo (nunca um valor recebido), só para log."""
    profile = settings.webhook_auth_profile
    if profile is WebhookAuthProfile.MOCK:
        return _verify_mock_token(settings, headers)
    if profile is WebhookAuthProfile.D360_SANDBOX:
        return _verify_basic(settings, headers)
    if profile is WebhookAuthProfile.D360_PRODUCTION_DIRECT:
        return _verify_basic(settings, headers)
    if profile is WebhookAuthProfile.D360_PRODUCTION:
        basic_failure = _verify_basic(settings, headers)
        signature_failure = _verify_signature(settings, headers, body)
        return basic_failure or signature_failure
    return "profile_disabled"


def header_names(headers: Headers) -> list[str]:
    """Só nomes, limitados: é o que permite ver se Authorization ou a assinatura chegaram."""
    names = sorted({name.lower()[:_MAX_HEADER_NAME_LENGTH] for name in headers})
    return names[:_MAX_HEADER_NAMES]


def storable_headers(headers: Headers) -> dict[str, Any]:
    """O que vai para webhook_events.headers: allowlist de valores e nomes. Nada de credencial."""
    return {
        "content_type": headers.get("content-type", "")[:_MAX_HEADER_VALUE_LENGTH],
        "user_agent": headers.get("user-agent", "")[:_MAX_HEADER_VALUE_LENGTH],
        "names": header_names(headers),
    }
