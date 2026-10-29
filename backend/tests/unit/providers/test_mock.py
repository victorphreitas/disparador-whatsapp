import random
from typing import Any

import pytest

from app.models.enums import SendEndpoint, TemplateCategory
from app.providers.mock import MOCK_TEMPLATES, MockProvider
from app.providers.types import ButtonParam, ErrorKind, SendOutcome, SendTemplateRequest, SendTextRequest
from tests.helpers import build_settings


def _req(to: str | None, **overrides: Any) -> SendTemplateRequest:
    values: dict[str, Any] = {
        "to": to,
        "template_name": "convite_evento_fotos",
        "language": "pt_BR",
        "category": TemplateCategory.MARKETING,
        "body_params": ["Ana", "Bodytech", "sábado"],
        **overrides,
    }
    return SendTemplateRequest.model_validate(values)


class Collector:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def __call__(self, event: dict[str, Any]) -> None:
        self.events.append(event)


def _value(event: dict[str, Any]) -> dict[str, Any]:
    value: dict[str, Any] = event["entry"][0]["changes"][0]["value"]
    return value


def _statuses(events: list[dict[str, Any]]) -> list[str]:
    return [_value(e)["statuses"][0]["status"] for e in events if "statuses" in _value(e)]


def mock(
    rates: dict[str, float] | None = None, emitter: Collector | None = None, seed: int = 1
) -> MockProvider:
    settings = build_settings(mock_webhook_delay_seconds=0, **(rates or {}))
    return MockProvider(settings, emitter=emitter, rng=random.Random(seed))


@pytest.mark.parametrize(
    ("to", "code", "kind"),
    [
        ("5521999990000", 131026, ErrorKind.SUPPRESS_CONTACT),
        ("5521999991111", 131049, ErrorKind.DEFER_24H),
        ("5521999992222", 130429, ErrorKind.RETRYABLE),
        ("5521999993333", 132000, ErrorKind.TEMPLATE_FATAL),
    ],
)
async def test_deterministic_failures_by_suffix(to: str, code: int, kind: ErrorKind) -> None:
    result = await mock().send_template(_req(to))
    assert not result.ok
    assert result.error is not None
    assert (result.error.code, result.error.kind) == (code, kind)
    assert result.endpoint_used is SendEndpoint.MOCK


async def test_130429_only_on_first_attempt() -> None:
    provider = mock()
    req = _req("5521999992222", callback_data="r:7")
    assert not (await provider.send_template(req)).ok
    assert (await provider.send_template(req)).ok
    # outro destinatário com o mesmo final volta a falhar na 1ª tentativa
    assert not (await provider.send_template(_req("5521888882222", callback_data="r:8"))).ok


async def test_other_numbers_succeed_with_mock_wamid() -> None:
    result = await mock().send_template(_req("5521999998888"))
    assert result.ok
    assert result.wamid is not None and result.wamid.startswith("wamid.MOCK.")
    assert result.wa_id == "5521999998888"
    assert (await mock().send_text(SendTextRequest(to="5521999998888", body="Oi"))).ok
    assert not (await mock().send_text(SendTextRequest(to="5521999990000", body="Oi"))).ok


async def test_no_webhooks_when_emitter_disabled() -> None:
    provider = MockProvider(build_settings(mock_emit_webhooks=False))
    assert (await provider.send_template(_req("5521999998888"))).ok
    assert not provider._tasks


async def test_full_happy_path_events_in_meta_format() -> None:
    collector = Collector()
    provider = mock({"mock_delivery_rate": 1, "mock_read_rate": 1, "mock_reply_rate": 1}, collector)
    req = _req(
        "5521999998888",
        callback_data="r:42",
        buttons=[ButtonParam(index=0, payload="r42|b0"), ButtonParam(index=1, payload="r42|b1")],
    )
    result = await provider.send_template(req)
    await provider.drain()

    assert _statuses(collector.events) == ["sent", "delivered", "read"]
    for event in collector.events[:3]:
        assert event["object"] == "whatsapp_business_account"
        status = _value(event)["statuses"][0]
        assert status["id"] == result.wamid
        assert status["biz_opaque_callback_data"] == "r:42"
        assert status["pricing"] == {"billable": True, "pricing_model": "PMP", "category": "marketing"}

    reply = _value(collector.events[3])
    message = reply["messages"][0]
    assert reply["contacts"][0]["wa_id"] == "5521999998888"
    if message["type"] == "button":
        assert message["button"]["payload"] in {"r42|b0", "r42|b1"}
        assert message["button"]["text"] in {"Quero minhas fotos", "Agora não"}
        assert message["context"]["id"] == result.wamid
    else:
        assert message["text"]["body"] in {"Quero sim!", "SAIR"}


async def test_button_reply_echoes_sent_payload() -> None:
    seen: set[str] = set()
    for seed in range(40):
        collector = Collector()
        provider = mock({"mock_delivery_rate": 1, "mock_read_rate": 0, "mock_reply_rate": 1}, collector, seed)
        req = _req("5521999998888", buttons=[ButtonParam(index=i, payload=f"p{i}") for i in range(3)])
        await provider.send_template(req)
        await provider.drain()
        message = _value(collector.events[-1])["messages"][0]
        seen.add(message["button"]["payload"] if message["type"] == "button" else message["text"]["body"])
    assert seen == {"p0", "p1", "Quero sim!", "SAIR"}


async def test_undelivered_emits_failed_with_configured_codes() -> None:
    codes: set[int] = set()
    for seed in range(30):
        collector = Collector()
        provider = mock(
            {"mock_delivery_rate": 0, "mock_fail_131049_rate": 0.5, "mock_fail_131026_rate": 0.5},
            collector,
            seed,
        )
        await provider.send_template(_req("5521999998888"))
        await provider.drain()
        assert _statuses(collector.events) == ["sent", "failed"]
        codes.add(_value(collector.events[1])["statuses"][0]["errors"][0]["code"])
    assert codes == {131049, 131026}


async def test_emitter_errors_are_swallowed() -> None:
    async def broken(_event: dict[str, Any]) -> None:
        raise ConnectionError("webhook ainda não existe")

    provider = MockProvider(build_settings(mock_webhook_delay_seconds=0), emitter=broken)
    assert (await provider.send_template(_req("5521999998888"))).ok
    await provider.drain()


async def test_list_templates_and_misc() -> None:
    provider = mock()
    templates = await provider.list_templates()
    assert [t.name for t in templates] == ["convite_evento_fotos", "oferta_produto", "reativacao_cliente"]
    assert templates == MOCK_TEMPLATES
    assert all(
        t.language == "pt_BR" and t.status == "APPROVED" and t.category == "MARKETING" for t in templates
    )
    assert templates[0].components[0]["format"] == "IMAGE"
    await provider.set_webhook("https://x", "u", "p")
    assert (await provider.health_check())["ok"] is True


async def test_4444_is_unknown_outcome_but_meta_accepted() -> None:
    collector = Collector()
    provider = mock({"mock_delivery_rate": 1, "mock_read_rate": 0, "mock_reply_rate": 0}, collector)
    result = await provider.send_template(_req("5521999994444", callback_data="r:99"))
    await provider.drain()

    assert result.outcome is SendOutcome.UNKNOWN and not result.ok
    assert result.wamid is None
    assert result.error is not None and result.error.kind is ErrorKind.OUTCOME_UNKNOWN
    # A "Meta" aceitou: os webhooks chegam e permitem reconciliar pelo callback_data.
    assert _statuses(collector.events) == ["sent", "delivered"]
    status = _value(collector.events[0])["statuses"][0]
    assert status["biz_opaque_callback_data"] == "r:99"
    assert status["id"].startswith("wamid.MOCK.")


async def test_send_by_bsuid_only() -> None:
    bsuid = "BR.13491208655302741918"
    result = await mock().send_template(_req(None, recipient=bsuid))
    assert result.ok
    assert (result.wa_id, result.user_id) == (None, bsuid)
    assert result.raw["contacts"] == [{"input": bsuid, "user_id": bsuid}]
