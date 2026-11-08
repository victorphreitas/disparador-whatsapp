"""Provedor falso: desenvolve e testa a fila, o worker, o webhook e o funil sem gastar mensagem (D1).

Falhas determinísticas pelo final do número de destino:
    ...0000 → 131026 (bloqueio técnico)     ...1111 → 131049 (adiar 24h)
    ...2222 → 130429 só na 1ª tentativa (retry)     ...3333 → 132000 (template)
    ...4444 → aceitação DESCONHECIDA (resposta perdida após o POST), mas a "Meta" aceitou:
              os webhooks saem normalmente, para testar a reconciliação do 'unknown'.
Depois de cada envio aceito, emite webhooks simulados NO FORMATO DA META (Apêndice 13.2), se
MOCK_EMIT_WEBHOOKS=true (o endpoint de webhook só existe a partir do B09).
"""

import asyncio
import random
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from app.core.config import Settings
from app.core.logging import get_logger
from app.models.enums import ParameterFormat, SendEndpoint, TemplateCategory, TemplateStatus
from app.providers.errors import ERROR_TABLE, classify, send_error_from_exception
from app.providers.payload import build_template_payload, build_text_payload
from app.providers.permits import not_sent, permit_post
from app.providers.types import (
    ProviderError,
    ProviderTemplate,
    SendOutcome,
    SendResult,
    SendTemplateRequest,
    SendTextRequest,
)

logger = get_logger(__name__)

WebhookEmitter = Callable[[dict[str, Any]], Awaitable[None]]

MOCK_PHONE_NUMBER_ID = "MOCK_PHONE_NUMBER_ID"
MOCK_WABA_ID = "MOCK_WABA_ID"
MOCK_DISPLAY_NUMBER = "5521900000000"

FAILURES_BY_SUFFIX: dict[str, int] = {"0000": 131026, "1111": 131049, "2222": 130429, "3333": 132000}
FIRST_ATTEMPT_ONLY = {130429}
UNKNOWN_OUTCOME_SUFFIX = "4444"
REPLY_TEXTS = ("Quero sim!", "SAIR")


def _quick_replies(*texts: str) -> dict[str, Any]:
    return {"type": "BUTTONS", "buttons": [{"type": "QUICK_REPLY", "text": text} for text in texts]}


MOCK_TEMPLATES: list[ProviderTemplate] = [
    ProviderTemplate(
        name="convite_evento_fotos",
        language="pt_BR",
        category=TemplateCategory.MARKETING,
        status=TemplateStatus.APPROVED,
        parameter_format=ParameterFormat.POSITIONAL,
        provider_template_id="mock-1",
        quality="GREEN",
        components=[
            {
                "type": "HEADER",
                "format": "IMAGE",
                "example": {"header_handle": ["https://exemplo.com/foto.jpg"]},
            },
            {
                "type": "BODY",
                "text": (
                    "Oi, {{1}}! Separamos as fotos do evento na {{2}} pra você. Passa na Cluster do "
                    "Shopping Leblon até {{3}} pra retirar e conhecer as novidades."
                ),
                "example": {"body_text": [["Ana", "Bodytech", "sábado"]]},
            },
            _quick_replies("Quero minhas fotos", "Agora não", "Parar promoções"),
        ],
    ),
    ProviderTemplate(
        name="oferta_produto",
        language="pt_BR",
        category=TemplateCategory.MARKETING,
        status=TemplateStatus.APPROVED,
        parameter_format=ParameterFormat.POSITIONAL,
        provider_template_id="mock-2",
        quality="GREEN",
        components=[
            {
                "type": "BODY",
                "text": (
                    "{{1}}, chegou {{2}} na Cluster com condição especial até {{3}}. "
                    "Quer que a gente separe um pra você?"
                ),
                "example": {"body_text": [["Ana", "JBL Flip", "sexta"]]},
            },
            _quick_replies("Quero!", "Não, obrigado", "Parar promoções"),
        ],
    ),
    ProviderTemplate(
        name="reativacao_cliente",
        language="pt_BR",
        category=TemplateCategory.MARKETING,
        status=TemplateStatus.APPROVED,
        parameter_format=ParameterFormat.POSITIONAL,
        provider_template_id="mock-3",
        quality="GREEN",
        components=[
            {
                "type": "BODY",
                "text": (
                    "Oi, {{1}}! Faz tempo que você não passa na Cluster. Tem novidade esperando por você."
                ),
                "example": {"body_text": [["Ana"]]},
            },
            _quick_replies("Quero saber", "Parar promoções"),
        ],
    ),
]


def _button_texts(template_name: str) -> dict[int, str]:
    for template in MOCK_TEMPLATES:
        if template.name == template_name:
            for component in template.components:
                if component.get("type") == "BUTTONS":
                    return {i: button["text"] for i, button in enumerate(component["buttons"])}
    return {}


def meta_envelope(value: dict[str, Any]) -> dict[str, Any]:
    """Envelopa um 'value' no formato do webhook da Meta."""
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": MOCK_WABA_ID,
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": MOCK_DISPLAY_NUMBER,
                                "phone_number_id": MOCK_PHONE_NUMBER_ID,
                            },
                            **value,
                        },
                    }
                ],
            }
        ],
    }


class MockProvider:
    name = "mock"

    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
        *,
        emitter: WebhookEmitter | None = None,
        rng: random.Random | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._settings = settings
        self._client = client
        self._rng = rng or random.Random()
        self._clock = clock
        self._attempts: dict[str, int] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        if emitter is not None:
            self._emitter: WebhookEmitter | None = emitter
        elif settings.mock_emit_webhooks:
            self._emitter = self._http_emitter
        else:
            self._emitter = None
        self.sent_payloads: list[dict[str, Any]] = []

    # ---------------- envio ----------------
    async def send_template(self, req: SendTemplateRequest) -> SendResult:
        payload = build_template_payload(req)
        # Ponto equivalente ao HTTP: a mesma cerca de ritmo do post_message (M1b.1).
        if not await permit_post():
            return not_sent(SendEndpoint.MOCK)
        result, wamid = self._simulate_send(
            req.to, req.recipient, req.callback_data or req.destination, payload
        )
        if wamid is not None:
            texts = _button_texts(req.template_name)
            buttons = {b.index: (b.payload, texts.get(b.index, f"Botão {b.index}")) for b in req.buttons}
            self._schedule(wamid, req.destination, req.callback_data, buttons)
        return result

    async def send_text(self, req: SendTextRequest) -> SendResult:
        payload = build_text_payload(req)
        if not await permit_post():
            return not_sent(SendEndpoint.MOCK)
        result, wamid = self._simulate_send(req.to, req.recipient, req.destination, payload)
        if wamid is not None:
            self._schedule(wamid, req.destination, None, {})
        return result

    def _simulate_send(
        self, to: str | None, recipient: str | None, attempt_key: str, payload: dict[str, Any]
    ) -> tuple[SendResult, str | None]:
        """Devolve (resultado, wamid que a "Meta" aceitou — mesmo quando o cliente não ficou sabendo)."""
        self.sent_payloads.append(payload)
        attempt = self._attempts.get(attempt_key, 0) + 1
        self._attempts[attempt_key] = attempt

        suffix = to[-4:] if to else ""
        code = FAILURES_BY_SUFFIX.get(suffix)
        if code is not None and (code not in FIRST_ATTEMPT_ONLY or attempt == 1):
            return self._failure(code), None

        wamid = f"wamid.MOCK.{uuid.uuid4().hex}"
        if suffix == UNKNOWN_OUTCOME_SUFFIX:
            error = send_error_from_exception(httpx.ReadTimeout("(mock) resposta perdida após o POST"))
            return SendResult(
                outcome=SendOutcome.UNKNOWN, endpoint_used=SendEndpoint.MOCK, error=error
            ), wamid

        # Telefone tem precedência; só com BSUID a resposta traz user_id e não traz wa_id (como na Meta).
        contact: dict[str, Any] = (
            {"input": to, "wa_id": to} if to else {"input": recipient, "user_id": recipient}
        )
        raw = {
            "messaging_product": "whatsapp",
            "contacts": [contact],
            "messages": [{"id": wamid, "message_status": "accepted"}],
        }
        result = SendResult(
            outcome=SendOutcome.ACCEPTED,
            wamid=wamid,
            wa_id=contact.get("wa_id"),
            user_id=contact.get("user_id"),
            http_status=200,
            endpoint_used=SendEndpoint.MOCK,
            raw=raw,
        )
        return result, wamid

    def _failure(self, code: int) -> SendResult:
        meaning = ERROR_TABLE[code].meaning
        http_status = 429 if code == 130429 else 400
        error = ProviderError(
            code=code,
            title=meaning,
            message=f"(mock) {meaning}",
            details="Falha simulada pelo MockProvider (final do número).",
            http_status=http_status,
            kind=classify(code, http_status),
        )
        raw = {"error": {"code": code, "message": error.message, "error_data": {"details": error.details}}}
        return SendResult(
            outcome=SendOutcome.REJECTED,
            http_status=http_status,
            endpoint_used=SendEndpoint.MOCK,
            error=error,
            raw=raw,
        )

    # ---------------- webhooks simulados ----------------
    def _schedule(
        self, wamid: str, wa_id: str, callback_data: str | None, buttons: dict[int, tuple[str, str]]
    ) -> None:
        if self._emitter is None:
            return
        events = self.build_events(wamid, wa_id, callback_data, buttons)
        task = asyncio.create_task(self._emit_all(events))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def build_events(
        self, wamid: str, wa_id: str, callback_data: str | None, buttons: dict[int, tuple[str, str]]
    ) -> list[dict[str, Any]]:
        """Sorteia o destino da mensagem (pelas taxas MOCK_*) e monta os webhooks, em ordem."""
        settings = self._settings
        timestamp = int(self._clock())
        events = [self._status_event(wamid, wa_id, callback_data, "sent", timestamp)]

        if self._rng.random() >= settings.mock_delivery_rate:
            events.append(self._failed_event(wamid, wa_id, callback_data, timestamp + 1))
            return events
        events.append(self._status_event(wamid, wa_id, callback_data, "delivered", timestamp + 1))

        if self._rng.random() < settings.mock_read_rate:
            events.append(self._status_event(wamid, wa_id, callback_data, "read", timestamp + 2))

        if self._rng.random() < settings.mock_reply_rate:
            events.append(self._reply_event(wamid, wa_id, buttons, timestamp + 3))
        return events

    def _status_event(
        self, wamid: str, wa_id: str, callback_data: str | None, status: str, timestamp: int
    ) -> dict[str, Any]:
        item: dict[str, Any] = {
            "id": wamid,
            "status": status,
            "timestamp": str(timestamp),
            "recipient_id": wa_id,
            "pricing": {"billable": True, "pricing_model": "PMP", "category": "marketing"},
        }
        if callback_data:
            item["biz_opaque_callback_data"] = callback_data
        return meta_envelope({"statuses": [item]})

    def _failed_event(
        self, wamid: str, wa_id: str, callback_data: str | None, timestamp: int
    ) -> dict[str, Any]:
        settings = self._settings
        total = settings.mock_fail_131049_rate + settings.mock_fail_131026_rate
        share_131049 = settings.mock_fail_131049_rate / total if total > 0 else 0.0
        code = 131049 if self._rng.random() < share_131049 else 131026
        meaning = ERROR_TABLE[code].meaning
        item: dict[str, Any] = {
            "id": wamid,
            "status": "failed",
            "timestamp": str(timestamp),
            "recipient_id": wa_id,
            "errors": [
                {"code": code, "title": meaning, "message": meaning, "error_data": {"details": "(mock)"}}
            ],
        }
        if callback_data:
            item["biz_opaque_callback_data"] = callback_data
        return meta_envelope({"statuses": [item]})

    def _reply_event(
        self, wamid: str, wa_id: str, buttons: dict[int, tuple[str, str]], timestamp: int
    ) -> dict[str, Any]:
        choice = self._rng.choice(("button_0", "button_1", *REPLY_TEXTS))
        message: dict[str, Any] = {
            "from": wa_id,
            "id": f"wamid.MOCK.IN.{uuid.uuid4().hex}",
            "timestamp": str(timestamp),
        }
        index = {"button_0": 0, "button_1": 1}.get(choice)
        if index is not None and index in buttons:
            # O payload do botão ecoa o payload enviado no template.
            message |= {
                "type": "button",
                "context": {"from": MOCK_DISPLAY_NUMBER, "id": wamid},
                "button": {"payload": buttons[index][0], "text": buttons[index][1]},
            }
        else:
            text = choice if choice in REPLY_TEXTS else REPLY_TEXTS[0]
            message |= {"type": "text", "text": {"body": text}}
        contact = {"profile": {"name": "Contato Mock"}, "wa_id": wa_id}
        return meta_envelope({"contacts": [contact], "messages": [message]})

    async def _emit_all(self, events: list[dict[str, Any]]) -> None:
        assert self._emitter is not None
        for event in events:
            await asyncio.sleep(self._settings.mock_webhook_delay_seconds)
            try:
                await self._emitter(event)
            except Exception as exc:
                logger.warning(
                    "mock_webhook_emit_failed", error=str(exc), target=self._settings.mock_webhook_target
                )

    async def _http_emitter(self, event: dict[str, Any]) -> None:
        if self._client is None:
            raise RuntimeError("MockProvider sem httpx.AsyncClient para emitir webhooks")
        response = await self._client.post(
            self._settings.mock_webhook_target,
            json=event,
            headers={"X-Mock-Token": self._settings.webhook_basic_pass.get_secret_value()},
        )
        response.raise_for_status()

    async def drain(self) -> None:
        """Espera os webhooks simulados pendentes (testes e scripts)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    # ---------------- demais operações ----------------
    async def list_templates(self) -> list[ProviderTemplate]:
        return list(MOCK_TEMPLATES)

    async def set_webhook(self, url: str, basic_user: str, basic_pass: str) -> None:
        return None

    async def health_check(self) -> dict[str, Any]:
        return {"ok": True, "provider": self.name, "emit_webhooks": self._emitter is not None}
