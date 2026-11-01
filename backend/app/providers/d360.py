"""360dialog (sandbox agora; produção no go-live). Mesmo payload da Cloud API, outra "tomada" (D1, D4)."""

import base64
from typing import Any

import httpx

from app.core.config import Settings
from app.core.logging import get_logger
from app.models.enums import SendEndpoint, TemplateCategory
from app.providers.base import post_message, request_json, templates_from_api
from app.providers.d360_sandbox_templates import D360_SANDBOX_TEMPLATES
from app.providers.errors import ERROR_TABLE
from app.providers.payload import build_marketing_messages_payload, build_template_payload, build_text_payload
from app.providers.types import (
    ErrorKind,
    ProviderRequestError,
    ProviderTemplate,
    SendOutcome,
    SendResult,
    SendTemplateRequest,
    SendTextRequest,
)

logger = get_logger(__name__)

# Status que nunca justificam trocar de endpoint: credencial, permissão e throttling.
_NO_FALLBACK_STATUSES = {401, 403, 429}

# Significados documentados no sandbox (docs.360dialog.com/docs/get-started/sandbox).
_SANDBOX_STATUS_KINDS: dict[int, tuple[ErrorKind, str]] = {
    403: (ErrorKind.RECIPIENT_FATAL, "Destinatário diferente do número cadastrado no sandbox"),
    429: (ErrorKind.ACCOUNT_FATAL, "Cota de 25 requisições do sandbox esgotada"),
}


class D360Provider:
    name = "d360"

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._client = client
        self._base = settings.d360_base_url.rstrip("/")

    @property
    def is_sandbox(self) -> bool:
        return self._settings.is_d360_sandbox

    @property
    def _headers(self) -> dict[str, str]:
        return {"D360-API-KEY": self._settings.d360_api_key.get_secret_value()}

    @property
    def _messages_url(self) -> str:
        return f"{self._base}{self._settings.d360_messages_path}"

    def _use_marketing_messages(self, req: SendTemplateRequest) -> bool:
        return (
            req.category is TemplateCategory.MARKETING
            and self._settings.d360_use_marketing_messages_api
            and not self.is_sandbox
        )

    async def _post(self, url: str, payload: dict[str, Any], endpoint: SendEndpoint) -> SendResult:
        result = await post_message(self._client, url, self._headers, payload, endpoint)
        return self._apply_sandbox_semantics(result) if self.is_sandbox else result

    def _apply_sandbox_semantics(self, result: SendResult) -> SendResult:
        """No sandbox, 403 e 429 sem código mapeado têm significado próprio (não é throttling)."""
        error = result.error
        if result.outcome is not SendOutcome.REJECTED or error is None or error.code in ERROR_TABLE:
            return result
        override = _SANDBOX_STATUS_KINDS.get(result.http_status or 0)
        if override is None:
            return result
        kind, meaning = override
        return result.model_copy(update={"error": error.model_copy(update={"kind": kind, "title": meaning})})

    async def send_template(self, req: SendTemplateRequest) -> SendResult:
        if not self._use_marketing_messages(req):
            return await self._post(self._messages_url, build_template_payload(req), SendEndpoint.MESSAGES)

        # Marketing Messages API: sem a sobretaxa de 7% do /messages (D4).
        # product_policy=STRICT: a Meta/360dialog não reroteia sozinha.
        result = await self._post(
            f"{self._base}/marketing_messages",
            build_marketing_messages_payload(req),
            SendEndpoint.MARKETING_MESSAGES,
        )
        if not self._should_fallback(result):
            return result

        logger.warning(
            "d360_marketing_messages_fallback",
            http_status=result.http_status,
            code=result.error.code if result.error else None,
        )
        # UMA única vez por /messages; o custo deste envio terá +7% (D360_MARKETING_SURCHARGE_PCT).
        return await self._post(self._messages_url, build_template_payload(req), SendEndpoint.MESSAGES)

    def _should_fallback(self, result: SendResult) -> bool:
        """Fallback só com condições EXPLÍCITAS (a 360dialog não documenta os códigos de erro do MM).

        Todas precisam valer:
        - D360_MM_FALLBACK_TO_MESSAGES=true;
        - recusa comprovada (nunca aceitação desconhecida: reenviar poderia duplicar);
        - HTTP 4xx, exceto 401/403/429;
        - código do erro listado em D360_MM_FALLBACK_ERROR_CODES (vazio = nunca);
        - código não mapeado no ERROR_TABLE (erro de contato/template/conta não muda trocando de endpoint).
        """
        settings = self._settings
        error = result.error
        status = result.http_status
        return (
            settings.d360_mm_fallback_to_messages
            and result.outcome is SendOutcome.REJECTED
            and error is not None
            and status is not None
            and 400 <= status < 500
            and status not in _NO_FALLBACK_STATUSES
            and error.code is not None
            and error.code in settings.d360_mm_fallback_error_codes
            and error.code not in ERROR_TABLE
        )

    async def send_text(self, req: SendTextRequest) -> SendResult:
        return await self._post(self._messages_url, build_text_payload(req), SendEndpoint.MESSAGES)

    async def list_templates(self) -> list[ProviderTemplate]:
        if self.is_sandbox:
            return list(D360_SANDBOX_TEMPLATES)
        body = await request_json(
            self._client, "GET", f"{self._base}/v1/configs/templates", headers=self._headers
        )
        return templates_from_api(body.get("waba_templates", []), self.name)

    async def set_webhook(self, url: str, basic_user: str, basic_pass: str) -> None:
        payload: dict[str, Any] = {"url": url}
        if not self.is_sandbox:
            # A 360dialog não assina webhooks; protegemos com Basic Auth no cadastro (D3).
            token = base64.b64encode(f"{basic_user}:{basic_pass}".encode()).decode()
            payload["headers"] = {"Authorization": f"Basic {token}"}
        await request_json(
            self._client, "POST", f"{self._base}/v1/configs/webhook", headers=self._headers, json=payload
        )

    async def health_check(self) -> dict[str, Any]:
        try:
            templates = await self.list_templates()
        except ProviderRequestError as exc:
            return {
                "ok": False,
                "provider": self.name,
                "sandbox": self.is_sandbox,
                "error": exc.error.model_dump(),
            }
        return {"ok": True, "provider": self.name, "sandbox": self.is_sandbox, "templates": len(templates)}
