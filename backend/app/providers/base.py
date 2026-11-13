"""Interface única dos provedores WhatsApp + utilitários HTTP compartilhados."""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Protocol, runtime_checkable

import httpx

from app.core.logging import get_logger
from app.models.enums import (
    ParameterFormat,
    SendEndpoint,
    TemplateCategory,
    TemplateStatus,
)
from app.providers.errors import error_from_exception, parse_error, send_error_from_exception
from app.providers.permits import not_sent, permit_post, send_disabled
from app.providers.types import (
    ErrorKind,
    InvalidProviderTemplate,
    ProviderError,
    ProviderRequestError,
    ProviderTemplate,
    SendOutcome,
    SendResult,
    SendTemplateRequest,
    SendTextRequest,
)

logger = get_logger(__name__)

HTTP_TIMEOUT_SECONDS = 15.0


@runtime_checkable
class WhatsAppProvider(Protocol):
    name: str

    async def send_template(self, req: SendTemplateRequest) -> SendResult: ...

    async def send_text(self, req: SendTextRequest) -> SendResult: ...

    async def list_templates(self) -> list[ProviderTemplate]: ...

    async def set_webhook(self, url: str, basic_user: str, basic_pass: str) -> None: ...

    async def health_check(self) -> dict[str, Any]: ...


def new_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS)


def _json_or_text(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return response.text


def _accepted_wamid(body: Any) -> str | None:
    if isinstance(body, dict):
        messages = body.get("messages")
        if isinstance(messages, list) and messages and isinstance(messages[0], dict):
            wamid = messages[0].get("id")
            return str(wamid) if wamid else None
    return None


# Só estes cabeçalhos da resposta são guardados (allowlist): nenhum outro, e nunca os da requisição.
DIAGNOSTIC_HEADERS = {
    "retry-after": "retry_after",
    "x-fb-trace-id": "fb_trace_id",
    "x-fb-request-id": "fb_request_id",
    "x-request-id": "request_id",
    "x-amzn-requestid": "request_id",
}
_SAFE_VALUE = re.compile(r"[A-Za-z0-9._:/+=, -]{1,128}")
MAX_RETRY_AFTER_SECONDS = 24 * 3600


def response_diagnostics(response: httpx.Response) -> dict[str, str]:
    """Retry-After e ids de requisição, para diagnosticar recusas (ex.: HTTP 429) com o provedor.

    Valor fora do formato esperado (curto, sem caracteres de controle) é descartado em vez de truncado.
    """
    found: dict[str, str] = {}
    for header, key in DIAGNOSTIC_HEADERS.items():
        value = response.headers.get(header)
        if value is not None and key not in found and _SAFE_VALUE.fullmatch(value.strip()):
            found[key] = value.strip()
    return found


def retry_after_seconds(diagnostics: dict[str, str], now: datetime | None = None) -> float | None:
    """Retry-After em segundos: forma numérica ou data HTTP (RFC 9110). Data no passado = 0 s; ilegível ou
    acima de 24 h (valor absurdo) = None (o chamador usa o próprio backoff)."""
    value = diagnostics.get("retry_after", "").strip()
    if value.isdigit():
        seconds = float(int(value))
    else:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError, IndexError):
            return None
        if when.tzinfo is None:
            return None
        seconds = max((when - (now or datetime.now(UTC))).total_seconds(), 0.0)
    return seconds if seconds <= MAX_RETRY_AFTER_SECONDS else None


def _with_diagnostics(error: ProviderError, diagnostics: dict[str, str]) -> ProviderError:
    """Anexa os metadados ao detalhe do erro, que é o que fica gravado na linha (last_error_detail)."""
    if not diagnostics:
        return error
    tags = "; ".join(f"{key}={value}" for key, value in sorted(diagnostics.items()))
    # Sem `details`, a mensagem (ex.: corpo de um 429 de gateway) continua no que fica gravado.
    base = error.details or error.message
    details = f"{base} [{tags}]" if base else f"[{tags}]"
    return error.model_copy(update={"details": details[:1000]})


def _has_structured_error(body: Any) -> bool:
    """A Cloud API respondeu com um erro dela (tem código) — e não um gateway/proxy no caminho."""
    if not isinstance(body, dict):
        return False
    if isinstance(body.get("error"), dict):
        return body["error"].get("code") is not None
    errors = body.get("errors")
    return isinstance(errors, list) and bool(errors) and isinstance(errors[0], dict) and "code" in errors[0]


async def post_message(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    endpoint: SendEndpoint,
    *,
    real_send_allowed: Callable[[], bool],
) -> SendResult:
    """POST de envio na Cloud API. Nunca levanta exceção e NUNCA reenvia.

    Separa recusa comprovada (REJECTED) de aceitação desconhecida (UNKNOWN):
    - 2xx com wamid → ACCEPTED (Meta responde 200; o sandbox da 360dialog, 201 sem "contacts").
    - 2xx sem wamid → UNKNOWN.
    - 4xx → REJECTED.
    - 5xx com erro estruturado da Cloud API → REJECTED (a API processou e recusou).
    - 5xx sem erro estruturado (502/504 de gateway, HTML) → UNKNOWN.
    - Exceção: conexão não estabelecida → REJECTED/RETRYABLE; depois do envio → UNKNOWN.
    """
    # T11: a trava global de envio real é conferida antes da cerca (não gasta vaga à toa) e de novo depois
    # dela, porque a cerca pode esperar uma vaga (fallback, send_test). É lida na hora, nunca guardada.
    if not real_send_allowed():
        return send_disabled(endpoint)
    # Último ponto antes do HTTP: a cerca de ritmo do número (M1b.1). Sem permissão, nada sai.
    if not await permit_post():
        return not_sent(endpoint)
    if not real_send_allowed():
        return send_disabled(endpoint)
    try:
        response = await client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        error = send_error_from_exception(exc)
        outcome = SendOutcome.UNKNOWN if error.kind is ErrorKind.OUTCOME_UNKNOWN else SendOutcome.REJECTED
        return SendResult(outcome=outcome, endpoint_used=endpoint, error=error)

    body = _json_or_text(response)
    raw = body if isinstance(body, dict) else {"text": str(body)[:2000]}
    status = response.status_code
    diagnostics = response_diagnostics(response)

    if response.is_success:
        wamid = _accepted_wamid(body)
        if wamid is None:
            return SendResult(
                outcome=SendOutcome.UNKNOWN,
                http_status=status,
                endpoint_used=endpoint,
                error=_unknown_outcome_error(status, "Resposta de sucesso sem wamid."),
                raw=raw,
            )
        contacts = body.get("contacts") if isinstance(body, dict) else None
        contact = (
            contacts[0] if isinstance(contacts, list) and contacts and isinstance(contacts[0], dict) else {}
        )
        return SendResult(
            outcome=SendOutcome.ACCEPTED,
            wamid=wamid,
            wa_id=contact.get("wa_id"),
            user_id=contact.get("user_id"),
            http_status=status,
            endpoint_used=endpoint,
            raw=raw,
            diagnostics=diagnostics,
        )

    if status >= 500 and not _has_structured_error(body):
        return SendResult(
            outcome=SendOutcome.UNKNOWN,
            http_status=status,
            endpoint_used=endpoint,
            error=_with_diagnostics(
                _unknown_outcome_error(status, "Erro de gateway sem resposta da Cloud API."), diagnostics
            ),
            raw=raw,
            diagnostics=diagnostics,
        )
    return SendResult(
        outcome=SendOutcome.REJECTED,
        http_status=status,
        endpoint_used=endpoint,
        error=_with_diagnostics(parse_error(status, body), diagnostics),
        raw=raw,
        diagnostics=diagnostics,
    )


def _unknown_outcome_error(http_status: int, details: str) -> ProviderError:
    return ProviderError(
        code=None,
        title=f"HTTP {http_status}: aceitação desconhecida",
        message="Não é possível saber se a mensagem foi aceita; não reenviar automaticamente.",
        details=details,
        http_status=http_status,
        kind=ErrorKind.OUTCOME_UNKNOWN,
    )


async def request_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    json: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Chamada que não é envio. Erro → ProviderRequestError com ProviderError classificado."""
    try:
        response = await client.request(method, url, headers=headers, json=json, params=params)
    except httpx.HTTPError as exc:
        raise ProviderRequestError(error_from_exception(exc)) from exc
    body = _json_or_text(response)
    if not response.is_success:
        raise ProviderRequestError(parse_error(response.status_code, body))
    return body if isinstance(body, dict) else {}


# ---------------- normalização de templates (Meta e 360dialog usam o mesmo formato) ----------------

# Categorias anteriores a 2023, documentadas pela Meta com estes equivalentes.
_LEGACY_CATEGORIES = {"TRANSACTIONAL": TemplateCategory.UTILITY, "OTP": TemplateCategory.AUTHENTICATION}


def normalize_category(value: Any) -> TemplateCategory:
    """Categoria que não dá para determinar com segurança é REJEITADA (decide o endpoint e o custo)."""
    raw = str(value or "").strip().upper()
    if raw in _LEGACY_CATEGORIES:
        return _LEGACY_CATEGORIES[raw]
    try:
        return TemplateCategory(raw)
    except ValueError:
        raise InvalidProviderTemplate(f"categoria desconhecida: {value!r}") from None


def normalize_status(value: Any) -> TemplateStatus:
    """Status desconhecido vira UNKNOWN, que nunca é enviável (só APPROVED é)."""
    raw = str(value or "").upper().replace(" ", "_")
    try:
        return TemplateStatus(raw)
    except ValueError:
        return TemplateStatus.UNKNOWN


def normalize_parameter_format(value: Any) -> ParameterFormat:
    """Ausente → POSITIONAL (padrão da Meta). Valor desconhecido → rejeitado."""
    if value in (None, ""):
        return ParameterFormat.POSITIONAL
    try:
        return ParameterFormat(str(value).upper())
    except ValueError:
        raise InvalidProviderTemplate(f"parameter_format desconhecido: {value!r}") from None


_PLACEHOLDER = re.compile(r"{{\s*([^}]*?)\s*}}")


def infer_parameter_format(components: list[Any]) -> ParameterFormat | None:
    """Formato dos parâmetros pelos componentes, para quando o provedor omite parameter_format.

    A 360dialog (/v1/configs/templates) pode não mandar o campo em templates NAMED: o `example` vem com
    `*_named_params` e os placeholders são nomes. Só nomes → NAMED; só números → POSITIONAL; misturado ou sem
    placeholder → None (fica o padrão, e a validação do template aponta a inconsistência).
    """
    names: set[bool] = set()
    for component in components:
        if not isinstance(component, dict):
            continue
        example = component.get("example")
        if isinstance(example, dict) and any(str(k).endswith("_named_params") for k in example):
            names.add(True)
        text = component.get("text")
        if isinstance(text, str):
            names.update(not p.isdigit() for p in _PLACEHOLDER.findall(text))
    if names == {True}:
        return ParameterFormat.NAMED
    if names == {False}:
        return ParameterFormat.POSITIONAL
    return None


def template_from_api(item: dict[str, Any]) -> ProviderTemplate:
    """Levanta InvalidProviderTemplate quando um campo crítico não pode ser interpretado."""
    quality = item.get("quality_score")
    if isinstance(quality, dict):
        quality = quality.get("score")
    rejected_reason = item.get("rejected_reason")
    return ProviderTemplate(
        name=str(item.get("name", "")),
        language=str(item.get("language", "")),
        category=normalize_category(item.get("category")),
        status=normalize_status(item.get("status")),
        parameter_format=(
            normalize_parameter_format(item.get("parameter_format"))
            if item.get("parameter_format") not in (None, "")
            else infer_parameter_format(list(item.get("components") or [])) or ParameterFormat.POSITIONAL
        ),
        components=list(item.get("components") or []),
        provider_template_id=str(item["id"]) if item.get("id") is not None else None,
        quality=str(quality) if quality else None,
        rejected_reason=None if rejected_reason in (None, "", "NONE") else str(rejected_reason),
    )


def templates_from_api(items: list[Any], provider: str) -> list[ProviderTemplate]:
    """Converte a lista do provedor; item inválido é descartado com warning (não derruba a sincronização)."""
    templates: list[ProviderTemplate] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            templates.append(template_from_api(item))
        except InvalidProviderTemplate as exc:
            logger.warning(
                "provider_template_skipped",
                provider=provider,
                name=item.get("name"),
                language=item.get("language"),
                category=item.get("category"),
                parameter_format=item.get("parameter_format"),
                reason=str(exc),
            )
    return templates
