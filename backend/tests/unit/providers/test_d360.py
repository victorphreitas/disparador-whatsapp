import base64
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx

from app.models.enums import SendEndpoint, TemplateCategory
from app.providers.d360 import D360Provider
from app.providers.d360_sandbox_templates import D360_SANDBOX_TEMPLATES
from app.providers.types import ErrorKind, SendOutcome, SendTemplateRequest
from tests.helpers import D360_PROD, D360_SANDBOX, build_settings

SANDBOX = "https://waba-sandbox.360dialog.io"
PROD = "https://waba-v2.360dialog.io"
MM_URL = f"{PROD}/marketing_messages"
MESSAGES_URL = f"{PROD}/messages"

# Código fictício usado como "conta sem Marketing Messages habilitado" nos testes.
NOT_ONBOARDED = 999001

REQ = SendTemplateRequest(
    to="5521999998888",
    template_name="oferta_produto",
    language="pt_BR",
    category=TemplateCategory.MARKETING,
    body_params=["Ana", "JBL", "sexta"],
    callback_data="r:1",
)
SUCCESS = {
    "contacts": [{"input": "5521999998888", "wa_id": "5521999998888"}],
    "messages": [{"id": "wamid.D360"}],
}
# Resposta documentada do sandbox: HTTP 201, sem "contacts".
SANDBOX_SUCCESS = {
    "messages": [{"id": "wamid.SANDBOX"}],
    "meta": {"api_status": "stable", "version": "2.31.5"},
}


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=15) as http_client:
        yield http_client


def prod(client: httpx.AsyncClient, **overrides: Any) -> D360Provider:
    values = {"d360_mm_fallback_error_codes": [NOT_ONBOARDED], **overrides}
    return D360Provider(build_settings(**D360_PROD, **values), client)


def sandbox(client: httpx.AsyncClient) -> D360Provider:
    return D360Provider(build_settings(**D360_SANDBOX), client)


def _body(route: respx.Route) -> dict[str, Any]:
    body: dict[str, Any] = json.loads(route.calls.last.request.read())
    return body


# ---------------- sandbox ----------------


@respx.mock
async def test_sandbox_201_without_contacts_is_accepted(client: httpx.AsyncClient) -> None:
    route = respx.post(f"{SANDBOX}/v1/messages").respond(201, json=SANDBOX_SUCCESS)
    mm = respx.post(f"{SANDBOX}/marketing_messages")
    result = await sandbox(client).send_template(REQ)

    assert result.outcome is SendOutcome.ACCEPTED and result.ok
    assert result.wamid == "wamid.SANDBOX"
    assert result.wa_id is None and result.user_id is None
    assert result.http_status == 201
    assert result.endpoint_used is SendEndpoint.MESSAGES
    assert mm.call_count == 0  # sandbox nunca usa Marketing Messages
    headers = route.calls.last.request.headers
    assert headers["d360-api-key"] == "D360-KEY"
    assert "authorization" not in headers
    assert "product_policy" not in _body(route)


@respx.mock
async def test_sandbox_send_by_bsuid_recipient(client: httpx.AsyncClient) -> None:
    route = respx.post(f"{SANDBOX}/v1/messages").respond(201, json=SANDBOX_SUCCESS)
    req = SendTemplateRequest(
        recipient="BR.13491208655302741918",
        template_name="disclaimer",
        language="en",
        category=TemplateCategory.UTILITY,
    )
    result = await sandbox(client).send_template(req)
    body = _body(route)
    assert result.ok
    assert body["recipient"] == "BR.13491208655302741918"
    assert "to" not in body


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (401, ErrorKind.ACCOUNT_FATAL),  # chave inválida
        (403, ErrorKind.RECIPIENT_FATAL),  # destinatário diferente do número do sandbox
        (429, ErrorKind.ACCOUNT_FATAL),  # cota de 25 requisições esgotada: tentar de novo não adianta
    ],
)
@respx.mock
async def test_sandbox_documented_statuses(client: httpx.AsyncClient, status: int, kind: ErrorKind) -> None:
    respx.post(f"{SANDBOX}/v1/messages").respond(status, json={"meta": {"success": False}})
    result = await sandbox(client).send_template(REQ)
    assert result.outcome is SendOutcome.REJECTED
    assert result.error is not None and result.error.kind is kind


@respx.mock
async def test_sandbox_quota_title_states_25_requests(client: httpx.AsyncClient) -> None:
    respx.post(f"{SANDBOX}/v1/messages").respond(429, json={"meta": {"success": False}})
    result = await sandbox(client).send_template(REQ)
    assert result.error is not None
    assert result.error.title == "Cota de 25 requisições do sandbox esgotada"


@respx.mock
async def test_sandbox_mapped_code_wins_over_status_semantics(client: httpx.AsyncClient) -> None:
    respx.post(f"{SANDBOX}/v1/messages").respond(
        429, json={"error": {"code": 130429, "message": "throughput"}}
    )
    result = await sandbox(client).send_template(REQ)
    assert result.error is not None and result.error.kind is ErrorKind.RETRYABLE


async def test_sandbox_lists_fixed_templates(client: httpx.AsyncClient) -> None:
    with respx.mock(assert_all_called=False) as router:
        templates = await sandbox(client).list_templates()
        assert not router.calls
    assert [t.name for t in templates] == [
        "disclaimer",
        "first_welcome_messsage",
        "interactive_template_sandbox",
    ]
    assert {t.language for t in templates} == {"en"}
    assert templates == D360_SANDBOX_TEMPLATES


def test_sandbox_templates_match_documented_structure() -> None:
    by_name = {t.name: t for t in D360_SANDBOX_TEMPLATES}
    assert by_name["disclaimer"].components[0]["type"] == "BODY"
    assert "{{" not in by_name["disclaimer"].components[0]["text"]
    welcome_body = by_name["first_welcome_messsage"].components[0]
    assert welcome_body["text"].count("{{") == 1  # 1 parâmetro de texto
    buttons = next(c for c in by_name["interactive_template_sandbox"].components if c["type"] == "BUTTONS")
    assert [b["type"] for b in buttons["buttons"]] == ["QUICK_REPLY", "QUICK_REPLY"]


@respx.mock
async def test_set_webhook_sends_basic_auth_in_production_and_sandbox(client: httpx.AsyncClient) -> None:
    expected = {
        "url": "https://h.app/webhooks/whatsapp",
        "headers": {"Authorization": "Basic " + base64.b64encode(b"u:p").decode()},
    }
    prod_route = respx.post(f"{PROD}/v1/configs/webhook").respond(200, json={"url": "ok"})
    await prod(client).set_webhook("https://h.app/webhooks/whatsapp", "u", "p")
    assert _body(prod_route) == expected

    sandbox_route = respx.post(f"{SANDBOX}/v1/configs/webhook").respond(200, json={})
    await sandbox(client).set_webhook("https://h.app/webhooks/whatsapp", "u", "p")
    assert _body(sandbox_route) == expected


# ---------------- produção: Marketing Messages ----------------


@respx.mock
async def test_production_marketing_uses_mm_with_strict_policy(client: httpx.AsyncClient) -> None:
    mm = respx.post(MM_URL).respond(200, json=SUCCESS)
    result = await prod(client).send_template(REQ)

    assert result.ok and result.endpoint_used is SendEndpoint.MARKETING_MESSAGES
    body = _body(mm)
    assert body["template"]["language"] == {"code": "pt_BR", "policy": "deterministic"}
    assert body["product_policy"] == "STRICT"  # sem reroteamento automático para a Cloud API


@respx.mock
async def test_utility_in_production_uses_messages(client: httpx.AsyncClient) -> None:
    messages = respx.post(MESSAGES_URL).respond(200, json=SUCCESS)
    req = REQ.model_copy(update={"category": TemplateCategory.UTILITY})
    result = await prod(client).send_template(req)
    assert result.endpoint_used is SendEndpoint.MESSAGES and messages.call_count == 1
    assert "product_policy" not in _body(messages)


@respx.mock
async def test_listed_error_code_falls_back_once_to_messages(client: httpx.AsyncClient) -> None:
    mm = respx.post(MM_URL).respond(400, json={"error": {"code": NOT_ONBOARDED, "message": "not onboarded"}})
    messages = respx.post(MESSAGES_URL).respond(200, json=SUCCESS)
    result = await prod(client).send_template(REQ)

    assert result.ok
    assert result.endpoint_used is SendEndpoint.MESSAGES  # custo +7%
    assert mm.call_count == 1 and messages.call_count == 1
    body = _body(messages)
    assert "policy" not in body["template"]["language"]
    assert "product_policy" not in body
    assert body["biz_opaque_callback_data"] == "r:1"


@respx.mock
async def test_fallback_happens_at_most_once(client: httpx.AsyncClient) -> None:
    mm = respx.post(MM_URL).respond(400, json={"error": {"code": NOT_ONBOARDED}})
    messages = respx.post(MESSAGES_URL).respond(400, json={"error": {"code": NOT_ONBOARDED}})
    result = await prod(client).send_template(REQ)
    assert not result.ok
    assert result.endpoint_used is SendEndpoint.MESSAGES
    assert mm.call_count == 1 and messages.call_count == 1


R, U = SendOutcome.REJECTED, SendOutcome.UNKNOWN


def case(label: str, status: int, outcome: SendOutcome, kind: ErrorKind, **response: Any) -> Any:
    return pytest.param({"status_code": status, **response}, outcome, kind, id=label)


def api_error(code: int | None = None) -> dict[str, Any]:
    return {"json": {"error": {"code": code, "message": "x"} if code else {"message": "x"}}}


NO_FALLBACK_CASES = [
    case("400 código não listado", 400, R, ErrorKind.UNKNOWN, **api_error(999777)),
    case("400 sem código", 400, R, ErrorKind.UNKNOWN, **api_error()),
    case("400 ambíguo (texto)", 400, R, ErrorKind.UNKNOWN, text="Bad Request"),
    case("401 com código listado", 401, R, ErrorKind.ACCOUNT_FATAL, **api_error(NOT_ONBOARDED)),
    case("401 sem corpo", 401, R, ErrorKind.ACCOUNT_FATAL, json={}),
    case("403 com código listado", 403, R, ErrorKind.ACCOUNT_FATAL, **api_error(NOT_ONBOARDED)),
    case("429 com código listado", 429, R, ErrorKind.RETRYABLE, **api_error(NOT_ONBOARDED)),
    case("429 throughput", 429, R, ErrorKind.RETRYABLE, **api_error(130429)),
    case("mapeado 131026", 400, R, ErrorKind.SUPPRESS_CONTACT, **api_error(131026)),
    case("mapeado 132001", 400, R, ErrorKind.TEMPLATE_FATAL, **api_error(132001)),
    case("502 de gateway", 502, U, ErrorKind.OUTCOME_UNKNOWN, text="<html>Bad Gateway</html>"),
    case("500 com erro da API", 500, R, ErrorKind.RETRYABLE, **api_error(131000)),
    case("200 sem wamid", 200, U, ErrorKind.OUTCOME_UNKNOWN, json={"messages": []}),
]


@pytest.mark.parametrize(("response", "outcome", "kind"), NO_FALLBACK_CASES)
@respx.mock
async def test_no_fallback_without_explicit_condition(
    client: httpx.AsyncClient, response: dict[str, Any], outcome: SendOutcome, kind: ErrorKind
) -> None:
    respx.post(MM_URL).respond(**response)
    messages = respx.post(MESSAGES_URL).respond(200, json=SUCCESS)
    result = await prod(client).send_template(REQ)

    assert messages.call_count == 0
    assert result.endpoint_used is SendEndpoint.MARKETING_MESSAGES
    assert result.outcome is outcome
    assert result.error is not None and result.error.kind is kind


@respx.mock
async def test_timeout_after_post_never_falls_back(client: httpx.AsyncClient) -> None:
    respx.post(MM_URL).mock(side_effect=httpx.ReadTimeout("lento"))
    messages = respx.post(MESSAGES_URL).respond(200, json=SUCCESS)
    result = await prod(client).send_template(REQ)
    assert result.outcome is SendOutcome.UNKNOWN
    assert result.error is not None and result.error.kind is ErrorKind.OUTCOME_UNKNOWN
    assert messages.call_count == 0


@respx.mock
async def test_no_fallback_when_disabled_or_list_empty(client: httpx.AsyncClient) -> None:
    respx.post(MM_URL).respond(400, json={"error": {"code": NOT_ONBOARDED}})
    messages = respx.post(MESSAGES_URL).respond(200, json=SUCCESS)
    for provider in (
        prod(client, d360_mm_fallback_to_messages=False),
        prod(client, d360_mm_fallback_error_codes=[]),
    ):
        result = await provider.send_template(REQ)
        assert not result.ok and result.endpoint_used is SendEndpoint.MARKETING_MESSAGES
    assert messages.call_count == 0


@respx.mock
async def test_mapped_code_in_list_is_still_not_a_fallback(client: httpx.AsyncClient) -> None:
    respx.post(MM_URL).respond(400, json={"error": {"code": 131026}})
    messages = respx.post(MESSAGES_URL).respond(200, json=SUCCESS)
    result = await prod(client, d360_mm_fallback_error_codes=[131026]).send_template(REQ)
    assert not result.ok and messages.call_count == 0


# ---------------- templates e health ----------------


@respx.mock
async def test_production_lists_waba_templates_and_skips_invalid(client: httpx.AsyncClient) -> None:
    respx.get(f"{PROD}/v1/configs/templates").respond(
        200,
        json={
            "waba_templates": [
                {
                    "name": "oferta",
                    "language": "pt_BR",
                    "category": "MARKETING",
                    "status": "approved",
                    "components": [],
                },
                {"name": "legado", "language": "pt_BR", "category": "TRANSACTIONAL", "status": "approved"},
                {"name": "estranho", "language": "pt_BR", "category": "PROMO", "status": "approved"},
                {"name": "sem_categoria", "language": "pt_BR", "status": "approved"},
            ]
        },
    )
    p = prod(client)
    templates = await p.list_templates()
    assert [(t.name, t.category) for t in templates] == [("oferta", "MARKETING"), ("legado", "UTILITY")]
    assert templates[0].status == "APPROVED"
    health = await p.health_check()
    assert health == {"ok": True, "provider": "d360", "sandbox": False, "templates": 2}


@respx.mock
async def test_health_check_error(client: httpx.AsyncClient) -> None:
    respx.get(f"{PROD}/v1/configs/templates").respond(401, json={"meta": {"success": False}})
    health = await prod(client).health_check()
    assert health["ok"] is False
    assert health["error"]["kind"] == "ACCOUNT_FATAL"
