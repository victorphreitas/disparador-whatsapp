import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx

from app.models.enums import SendEndpoint, TemplateCategory, TemplateStatus
from app.providers.meta_cloud import MetaCloudProvider
from app.providers.types import (
    ErrorKind,
    NotSupportedError,
    SendOutcome,
    SendTemplateRequest,
    SendTextRequest,
)
from tests.helpers import META_SETTINGS, build_settings

BASE = "https://graph.facebook.com/v24.0"
MESSAGES = f"{BASE}/PHONE_ID/messages"
MARKETING = f"{BASE}/PHONE_ID/marketing_messages"

REQ = SendTemplateRequest(
    to="5521999998888",
    template_name="oferta_produto",
    language="pt_BR",
    category=TemplateCategory.MARKETING,
    body_params=["Ana", "JBL", "sexta"],
    callback_data="r:1",
)

SUCCESS = {
    "messaging_product": "whatsapp",
    "contacts": [{"input": "5521999998888", "wa_id": "552199998888"}],
    "messages": [{"id": "wamid.HBgM123", "message_status": "accepted"}],
}


def meta_error(code: int) -> dict[str, object]:
    return {
        "error": {
            "message": f"(#{code}) erro",
            "type": "OAuthException",
            "code": code,
            "error_data": {"details": "d"},
        }
    }


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=15) as http_client:
        yield http_client


def provider(client: httpx.AsyncClient, **overrides: object) -> MetaCloudProvider:
    return MetaCloudProvider(build_settings(**META_SETTINGS, **overrides), client)


@respx.mock
async def test_send_success_extracts_wamid_and_wa_id(client: httpx.AsyncClient) -> None:
    route = respx.post(MESSAGES).respond(200, json=SUCCESS)
    result = await provider(client).send_template(REQ)

    assert result.ok
    assert result.wamid == "wamid.HBgM123"
    assert result.wa_id == "552199998888"  # sem o 9º dígito (D8)
    assert result.endpoint_used is SendEndpoint.MESSAGES
    request = route.calls.last.request
    assert request.headers["authorization"] == "Bearer META-TOKEN-123"
    body = request.read()
    assert b'"biz_opaque_callback_data":"r:1"' in body


@pytest.mark.parametrize(
    ("status", "code", "kind"),
    [
        (400, 131049, ErrorKind.DEFER_24H),
        (400, 131026, ErrorKind.SUPPRESS_CONTACT),
        (429, 130429, ErrorKind.RETRYABLE),
        (401, 190, ErrorKind.ACCOUNT_FATAL),
        (400, 132000, ErrorKind.TEMPLATE_FATAL),
    ],
)
@respx.mock
async def test_send_errors_are_classified(
    client: httpx.AsyncClient, status: int, code: int, kind: ErrorKind
) -> None:
    respx.post(MESSAGES).respond(status, json=meta_error(code))
    result = await provider(client).send_template(REQ)
    assert not result.ok
    assert result.error is not None
    assert (result.error.code, result.error.kind, result.http_status) == (code, kind, status)


@pytest.mark.parametrize(
    "exc",
    [
        httpx.ReadTimeout("lento"),
        httpx.WriteTimeout("lento"),
        httpx.ReadError("caiu"),
        httpx.RemoteProtocolError("x"),
    ],
)
@respx.mock
async def test_failure_after_post_is_unknown_and_not_retried(
    client: httpx.AsyncClient, exc: Exception
) -> None:
    route = respx.post(MESSAGES).mock(side_effect=exc)
    result = await provider(client).send_template(REQ)
    assert result.outcome is SendOutcome.UNKNOWN and not result.ok
    assert result.error is not None and result.error.kind is ErrorKind.OUTCOME_UNKNOWN
    assert result.http_status is None
    assert route.call_count == 1  # nenhum reenvio automático


@pytest.mark.parametrize(
    "exc", [httpx.ConnectError("recusada"), httpx.ConnectTimeout("lento"), httpx.PoolTimeout("x")]
)
@respx.mock
async def test_failure_before_sending_is_rejected_and_retryable(
    client: httpx.AsyncClient, exc: Exception
) -> None:
    route = respx.post(MESSAGES).mock(side_effect=exc)
    result = await provider(client).send_template(REQ)
    assert result.outcome is SendOutcome.REJECTED
    assert result.error is not None and result.error.kind is ErrorKind.RETRYABLE
    assert route.call_count == 1


@pytest.mark.parametrize(
    ("status", "kwargs"),
    [
        (502, {"text": "<html>Bad Gateway</html>"}),
        (504, {"text": ""}),
        (503, {"json": {"message": "unavailable"}}),
    ],
)
@respx.mock
async def test_gateway_5xx_without_api_error_is_unknown(
    client: httpx.AsyncClient, status: int, kwargs: dict[str, Any]
) -> None:
    respx.post(MESSAGES).respond(status, **kwargs)
    result = await provider(client).send_template(REQ)
    assert result.outcome is SendOutcome.UNKNOWN
    assert result.error is not None and result.error.kind is ErrorKind.OUTCOME_UNKNOWN
    assert result.http_status == status


@respx.mock
async def test_5xx_with_api_error_is_rejected_retryable(client: httpx.AsyncClient) -> None:
    respx.post(MESSAGES).respond(500, json=meta_error(131000))
    result = await provider(client).send_template(REQ)
    assert result.outcome is SendOutcome.REJECTED
    assert result.error is not None and (result.error.code, result.error.kind) == (
        131000,
        ErrorKind.RETRYABLE,
    )


@pytest.mark.parametrize("body", [{"messages": []}, {"messages": [{"message_status": "accepted"}]}, {}])
@respx.mock
async def test_success_status_without_wamid_is_unknown(
    client: httpx.AsyncClient, body: dict[str, Any]
) -> None:
    respx.post(MESSAGES).respond(200, json=body)
    result = await provider(client).send_template(REQ)
    assert result.outcome is SendOutcome.UNKNOWN
    assert result.error is not None and result.error.kind is ErrorKind.OUTCOME_UNKNOWN


@respx.mock
async def test_201_without_contacts_is_accepted(client: httpx.AsyncClient) -> None:
    respx.post(MESSAGES).respond(201, json={"messages": [{"id": "wamid.X"}]})
    result = await provider(client).send_template(REQ)
    assert result.outcome is SendOutcome.ACCEPTED
    assert (result.wamid, result.wa_id, result.user_id) == ("wamid.X", None, None)


@respx.mock
async def test_send_by_bsuid_returns_user_id(client: httpx.AsyncClient) -> None:
    bsuid = "BR.13491208655302741918"
    route = respx.post(MESSAGES).respond(
        200, json={"contacts": [{"input": bsuid, "user_id": bsuid}], "messages": [{"id": "wamid.B"}]}
    )
    req = REQ.model_copy(update={"to": None, "recipient": bsuid})
    result = await provider(client).send_template(req)
    assert result.ok and result.user_id == bsuid and result.wa_id is None
    body = json.loads(route.calls.last.request.read())
    assert body["recipient"] == bsuid and "to" not in body


@respx.mock
async def test_bsuid_not_supported_error(client: httpx.AsyncClient) -> None:
    respx.post(MESSAGES).respond(400, json=meta_error(131062))
    result = await provider(client).send_template(REQ)
    assert result.error is not None and result.error.kind is ErrorKind.RECIPIENT_FATAL


@pytest.mark.parametrize(("status", "kind"), [(401, ErrorKind.ACCOUNT_FATAL), (403, ErrorKind.ACCOUNT_FATAL)])
@respx.mock
async def test_auth_statuses_without_code(client: httpx.AsyncClient, status: int, kind: ErrorKind) -> None:
    respx.post(MESSAGES).respond(status, json={})
    result = await provider(client).send_template(REQ)
    assert result.outcome is SendOutcome.REJECTED
    assert result.error is not None and result.error.kind is kind


@respx.mock
async def test_marketing_messages_flag(client: httpx.AsyncClient) -> None:
    mm = respx.post(MARKETING).respond(200, json=SUCCESS)
    messages = respx.post(MESSAGES).respond(200, json=SUCCESS)
    p = provider(client, meta_use_marketing_messages_api=True)

    result = await p.send_template(REQ)
    assert result.endpoint_used is SendEndpoint.MARKETING_MESSAGES
    assert mm.call_count == 1 and messages.call_count == 0
    body = json.loads(mm.calls.last.request.read())
    assert body["product_policy"] == "STRICT"  # a Meta reroteia sozinha se omitido (CLOUD_API_FALLBACK)
    assert body["template"]["language"]["policy"] == "deterministic"

    # UTILITY continua em /messages mesmo com a flag
    utility = REQ.model_copy(update={"category": TemplateCategory.UTILITY})
    assert (await p.send_template(utility)).endpoint_used is SendEndpoint.MESSAGES
    assert messages.call_count == 1
    assert "product_policy" not in json.loads(messages.calls.last.request.read())


@respx.mock
async def test_marketing_messages_failure_has_no_fallback(client: httpx.AsyncClient) -> None:
    respx.post(MARKETING).respond(400, json={"error": {"code": 999001, "message": "not onboarded"}})
    messages = respx.post(MESSAGES).respond(200, json=SUCCESS)
    result = await provider(client, meta_use_marketing_messages_api=True).send_template(REQ)
    assert not result.ok and messages.call_count == 0


@respx.mock
async def test_send_text(client: httpx.AsyncClient) -> None:
    route = respx.post(MESSAGES).respond(200, json=SUCCESS)
    result = await provider(client).send_text(SendTextRequest(to="5521999998888", body="Oi"))
    assert result.ok
    assert b'"type":"text"' in route.calls.last.request.read()


@respx.mock
async def test_list_templates_skips_unknown_category(client: httpx.AsyncClient) -> None:
    respx.get(f"{BASE}/WABA_ID/message_templates").respond(
        200,
        json={
            "data": [
                {"name": "ok", "language": "pt_BR", "category": "UTILITY", "status": "APPROVED"},
                {"name": "otp_antigo", "language": "pt_BR", "category": "OTP", "status": "APPROVED"},
                {"name": "promo", "language": "pt_BR", "category": "PROMOTIONAL", "status": "APPROVED"},
                {"name": "fmt", "language": "pt_BR", "category": "MARKETING", "parameter_format": "MIXED"},
            ]
        },
    )
    templates = await provider(client).list_templates()
    assert [(t.name, t.category) for t in templates] == [("ok", "UTILITY"), ("otp_antigo", "AUTHENTICATION")]


@respx.mock
async def test_list_templates_follows_paging(client: httpx.AsyncClient) -> None:
    page2 = f"{BASE}/WABA_ID/message_templates?after=CURSOR"
    respx.get(page2).respond(
        200, json={"data": [{"name": "t2", "language": "pt_BR", "category": "UTILITY", "status": "PENDING"}]}
    )
    first = respx.get(f"{BASE}/WABA_ID/message_templates", params={"limit": "100"}).respond(
        200,
        json={
            "data": [
                {
                    "id": "123",
                    "name": "hello_world",
                    "language": "en_US",
                    "category": "UTILITY",
                    "status": "APPROVED",
                    "components": [{"type": "BODY", "text": "Hello World"}],
                    "quality_score": {"score": "GREEN"},
                    "rejected_reason": "NONE",
                }
            ],
            "paging": {"cursors": {"after": "CURSOR"}, "next": page2},
        },
    )
    templates = await provider(client).list_templates()

    assert [t.name for t in templates] == ["hello_world", "t2"]
    hello = templates[0]
    assert hello.status is TemplateStatus.APPROVED
    assert hello.provider_template_id == "123"
    assert hello.quality == "GREEN"
    assert hello.rejected_reason is None
    assert "fields=name%2Cstatus" in str(first.calls.last.request.url)


async def test_set_webhook_not_supported(client: httpx.AsyncClient) -> None:
    with pytest.raises(NotSupportedError, match="App Dashboard"):
        await provider(client).set_webhook("https://x.ngrok-free.app/webhooks/whatsapp", "u", "p")


@respx.mock
async def test_subscribe_and_health(client: httpx.AsyncClient) -> None:
    respx.post(f"{BASE}/WABA_ID/subscribed_apps").respond(200, json={"success": True})
    respx.get(f"{BASE}/PHONE_ID").respond(
        200, json={"display_phone_number": "+1 555", "verified_name": "Test", "quality_rating": "GREEN"}
    )
    p = provider(client)
    assert await p.subscribe_app_to_waba() == {"success": True}
    health = await p.health_check()
    assert health["ok"] and health["quality_rating"] == "GREEN"


@respx.mock
async def test_health_reports_error(client: httpx.AsyncClient) -> None:
    respx.get(f"{BASE}/PHONE_ID").respond(401, json=meta_error(190))
    health = await provider(client).health_check()
    assert health["ok"] is False
    assert health["error"]["kind"] == "ACCOUNT_FATAL"
