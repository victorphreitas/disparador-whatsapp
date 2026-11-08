"""Meta Cloud API direta (hoje: número de TESTE do app; D1)."""

from typing import Any

import httpx

from app.core.config import Settings
from app.models.enums import SendEndpoint, TemplateCategory
from app.providers.base import post_message, request_json, templates_from_api
from app.providers.payload import build_marketing_messages_payload, build_template_payload, build_text_payload
from app.providers.types import (
    ErrorKind,
    NotSupportedError,
    ProviderError,
    ProviderRequestError,
    ProviderTemplate,
    SendResult,
    SendTemplateRequest,
    SendTextRequest,
)

TEMPLATE_FIELDS = "name,status,category,language,components,parameter_format,quality_score,rejected_reason"
MAX_TEMPLATE_PAGES = 50


class MetaCloudProvider:
    name = "meta"

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._client = client
        self._base = f"{settings.meta_graph_base_url.rstrip('/')}/{settings.meta_graph_version}"

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._settings.meta_access_token.get_secret_value()}"}

    def _real_send_allowed(self) -> bool:
        """T11: lido na hora de cada POST (nunca guardado)."""
        return self._settings.wa_real_send_enabled is True

    def _phone_url(self, path: str) -> str:
        return f"{self._base}/{self._settings.meta_phone_number_id}/{path}"

    async def send_template(self, req: SendTemplateRequest) -> SendResult:
        if self._settings.meta_use_marketing_messages_api and req.category is TemplateCategory.MARKETING:
            # product_policy=STRICT: sem reroteamento automático; não há fallback na Meta direta.
            return await post_message(
                self._client,
                self._phone_url("marketing_messages"),
                self._headers,
                build_marketing_messages_payload(req),
                SendEndpoint.MARKETING_MESSAGES,
                real_send_allowed=self._real_send_allowed,
            )
        return await post_message(
            self._client,
            self._phone_url("messages"),
            self._headers,
            build_template_payload(req),
            SendEndpoint.MESSAGES,
            real_send_allowed=self._real_send_allowed,
        )

    async def send_text(self, req: SendTextRequest) -> SendResult:
        return await post_message(
            self._client,
            self._phone_url("messages"),
            self._headers,
            build_text_payload(req),
            SendEndpoint.MESSAGES,
            real_send_allowed=self._real_send_allowed,
        )

    async def list_templates(self) -> list[ProviderTemplate]:
        url: str | None = f"{self._base}/{self._settings.meta_waba_id}/message_templates"
        params: dict[str, Any] | None = {"fields": TEMPLATE_FIELDS, "limit": 100}
        templates: list[ProviderTemplate] = []
        for _ in range(MAX_TEMPLATE_PAGES):
            if url is None:
                break
            body = await request_json(self._client, "GET", url, headers=self._headers, params=params)
            templates.extend(templates_from_api(body.get("data", []), self.name))
            # paging.next já traz todos os parâmetros (inclusive o cursor "after").
            url = (body.get("paging") or {}).get("next")
            params = None
        if url is not None:
            # Lista truncada faria a sincronização marcar como UNKNOWN templates que existem.
            raise ProviderRequestError(
                ProviderError(
                    code=None,
                    title="Paginação incompleta",
                    message=f"Mais de {MAX_TEMPLATE_PAGES} páginas de templates; sincronização abortada.",
                    kind=ErrorKind.RETRYABLE,
                )
            )
        return templates

    async def set_webhook(self, url: str, basic_user: str, basic_pass: str) -> None:
        raise NotSupportedError(
            "Na Meta direta o webhook é configurado no App Dashboard: developers.facebook.com → seu app → "
            "WhatsApp → Configuração → Webhook. Use a URL "
            f"{url} e o META_WEBHOOK_VERIFY_TOKEN, assine o campo 'messages' e depois rode "
            "subscribe_app_to_waba() para ligar o app à WABA."
        )

    async def subscribe_app_to_waba(self) -> dict[str, Any]:
        return await request_json(
            self._client,
            "POST",
            f"{self._base}/{self._settings.meta_waba_id}/subscribed_apps",
            headers=self._headers,
        )

    async def health_check(self) -> dict[str, Any]:
        try:
            body = await request_json(
                self._client,
                "GET",
                f"{self._base}/{self._settings.meta_phone_number_id}",
                headers=self._headers,
                params={"fields": "display_phone_number,verified_name,quality_rating"},
            )
        except ProviderRequestError as exc:
            return {"ok": False, "provider": self.name, "error": exc.error.model_dump()}
        return {
            "ok": True,
            "provider": self.name,
            "display_phone_number": body.get("display_phone_number"),
            "verified_name": body.get("verified_name"),
            "quality_rating": body.get("quality_rating"),
            "test_number": self._settings.meta_is_test_number,
        }
