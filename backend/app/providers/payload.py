"""Payloads da Cloud API, construídos uma vez e usados por todos os provedores (Apêndice 13.2)."""

import re
from typing import Any

from app.models.enums import ParameterFormat
from app.providers.types import SendTemplateRequest, SendTextRequest

MAX_PARAM_LENGTH = 1024
# Marketing Messages: STRICT impede que a Meta/360dialog reroteie sozinha para a Cloud API (o padrão
# da Meta é CLOUD_API_FALLBACK). Quem decide o endpoint e o custo é o nosso código.
MARKETING_PRODUCT_POLICY = "STRICT"
_WHITESPACE_CONTROL = re.compile(r"[\n\r\t]")
_FOUR_OR_MORE_SPACES = re.compile(r" {4,}")


def sanitize_param(value: str) -> tuple[str, bool]:
    """A Meta recusa parâmetro com \\n, \\t ou 4+ espaços seguidos. Devolve (valor, foi_alterado)."""
    cleaned = _WHITESPACE_CONTROL.sub(" ", value)
    cleaned = _FOUR_OR_MORE_SPACES.sub(" ", cleaned).strip()[:MAX_PARAM_LENGTH]
    return cleaned, cleaned != value


def _text_param(value: str, name: str | None = None) -> dict[str, Any]:
    param: dict[str, Any] = {"type": "text"}
    if name is not None:
        param["parameter_name"] = name
    param["text"] = sanitize_param(value)[0]
    return param


def _header_component(req: SendTemplateRequest) -> dict[str, Any] | None:
    if req.header is None:
        return None
    if req.header.type == "text":
        parameter = _text_param(req.header.value, req.header.parameter_name)
    else:
        media = req.header.type
        parameter = {"type": media, media: {"link": req.header.value}}
    return {"type": "header", "parameters": [parameter]}


def _body_component(req: SendTemplateRequest) -> dict[str, Any] | None:
    params = req.body_params
    if not params:
        return None
    if isinstance(params, dict):
        parameters = [_text_param(value, name) for name, value in params.items()]
    elif req.parameter_format is ParameterFormat.NAMED:
        raise ValueError("parameter_format NAMED exige body_params como dict {nome: valor}")
    else:
        parameters = [_text_param(value) for value in params]
    return {"type": "body", "parameters": parameters}


def build_template_components(req: SendTemplateRequest) -> list[dict[str, Any]]:
    components = [c for c in (_header_component(req), _body_component(req)) if c is not None]
    for button in sorted(req.buttons, key=lambda b: b.index):
        components.append(
            {
                "type": "button",
                "sub_type": "quick_reply",
                "index": str(button.index),
                "parameters": [{"type": "payload", "payload": button.payload}],
            }
        )
    return components


def _envelope(req: SendTemplateRequest | SendTextRequest, message_type: str) -> dict[str, Any]:
    """Destino: `to` (telefone) e/ou `recipient` (BSUID). Com os dois, a Meta usa o telefone."""
    payload: dict[str, Any] = {"messaging_product": "whatsapp", "recipient_type": "individual"}
    if req.to:
        payload["to"] = req.to
    if req.recipient:
        payload["recipient"] = req.recipient
    payload["type"] = message_type
    return payload


def build_template_payload(req: SendTemplateRequest) -> dict[str, Any]:
    template: dict[str, Any] = {"name": req.template_name, "language": {"code": req.language}}
    components = build_template_components(req)
    if components:
        template["components"] = components
    payload = _envelope(req, "template")
    if req.callback_data:
        payload["biz_opaque_callback_data"] = req.callback_data
    payload["template"] = template
    return payload


def build_marketing_messages_payload(req: SendTemplateRequest) -> dict[str, Any]:
    """Mesmo payload do /messages + language.policy=deterministic + product_policy=STRICT."""
    payload = build_template_payload(req)
    payload["template"]["language"]["policy"] = "deterministic"
    payload["product_policy"] = MARKETING_PRODUCT_POLICY
    return payload


def build_text_payload(req: SendTextRequest) -> dict[str, Any]:
    payload = _envelope(req, "text")
    payload["text"] = {"preview_url": False, "body": req.body}
    if req.reply_to_wamid:
        payload["context"] = {"message_id": req.reply_to_wamid}
    return payload
