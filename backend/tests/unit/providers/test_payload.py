import pytest

from app.models.enums import ParameterFormat, TemplateCategory
from app.providers.payload import (
    build_marketing_messages_payload,
    build_template_payload,
    build_text_payload,
    sanitize_param,
)
from app.providers.types import ButtonParam, HeaderParam, SendTemplateRequest, SendTextRequest


def _req(**overrides: object) -> SendTemplateRequest:
    values: dict[str, object] = {
        "to": "5521999998888",
        "template_name": "convite_evento_fotos",
        "language": "pt_BR",
        "category": TemplateCategory.MARKETING,
        **overrides,
    }
    return SendTemplateRequest.model_validate(values)


def test_positional_with_image_header_and_buttons_matches_appendix() -> None:
    payload = build_template_payload(
        _req(
            body_params=["Ana", "Bodytech", "sábado"],
            header=HeaderParam(type="image", value="https://exemplo.com/foto.jpg"),
            buttons=[ButtonParam(index=i, payload=f"r1234|b{i}") for i in (2, 0, 1)],
            callback_data="r:1234",
        )
    )
    assert payload == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": "5521999998888",
        "type": "template",
        "biz_opaque_callback_data": "r:1234",
        "template": {
            "name": "convite_evento_fotos",
            "language": {"code": "pt_BR"},
            "components": [
                {
                    "type": "header",
                    "parameters": [{"type": "image", "image": {"link": "https://exemplo.com/foto.jpg"}}],
                },
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": "Ana"},
                        {"type": "text", "text": "Bodytech"},
                        {"type": "text", "text": "sábado"},
                    ],
                },
                *[
                    {
                        "type": "button",
                        "sub_type": "quick_reply",
                        "index": str(i),
                        "parameters": [{"type": "payload", "payload": f"r1234|b{i}"}],
                    }
                    for i in (0, 1, 2)
                ],
            ],
        },
    }


def test_named_params() -> None:
    payload = build_template_payload(
        _req(parameter_format=ParameterFormat.NAMED, body_params={"nome": "Ana", "produto": "JBL"})
    )
    assert payload["template"]["components"] == [
        {
            "type": "body",
            "parameters": [
                {"type": "text", "parameter_name": "nome", "text": "Ana"},
                {"type": "text", "parameter_name": "produto", "text": "JBL"},
            ],
        }
    ]


def test_named_format_requires_dict() -> None:
    with pytest.raises(ValueError, match="NAMED"):
        build_template_payload(_req(parameter_format=ParameterFormat.NAMED, body_params=["Ana"]))


@pytest.mark.parametrize("media", ["video", "document"])
def test_media_headers(media: str) -> None:
    payload = build_template_payload(_req(header=HeaderParam(type=media, value="https://x.com/a")))  # type: ignore[arg-type]
    assert payload["template"]["components"] == [
        {"type": "header", "parameters": [{"type": media, media: {"link": "https://x.com/a"}}]}
    ]


def test_text_header_is_sanitized() -> None:
    payload = build_template_payload(_req(header=HeaderParam(type="text", value="Oi\tAna")))
    assert payload["template"]["components"][0] == {
        "type": "header",
        "parameters": [{"type": "text", "text": "Oi Ana"}],
    }


def test_components_without_parameters_are_omitted() -> None:
    payload = build_template_payload(_req(template_name="hello_world", language="en_US"))
    assert payload["template"] == {"name": "hello_world", "language": {"code": "en_US"}}
    assert "biz_opaque_callback_data" not in payload


def test_body_params_are_sanitized_in_payload() -> None:
    payload = build_template_payload(_req(body_params=["Ana\nMaria", "a     b"]))
    texts = [p["text"] for p in payload["template"]["components"][0]["parameters"]]
    assert texts == ["Ana Maria", "a b"]


@pytest.mark.parametrize(
    ("raw", "expected", "changed"),
    [
        ("Ana", "Ana", False),
        ("Ana\nMaria", "Ana Maria", True),
        ("Ana\tMaria", "Ana Maria", True),
        ("Ana    Maria", "Ana Maria", True),
        ("Ana   Maria", "Ana   Maria", False),  # 3 espaços é permitido
        ("  Ana  ", "Ana", True),
        ("x" * 2000, "x" * 1024, True),
    ],
)
def test_sanitize_param(raw: str, expected: str, changed: bool) -> None:
    assert sanitize_param(raw) == (expected, changed)


def test_callback_data_limit_and_phone_digits() -> None:
    with pytest.raises(ValueError):
        _req(callback_data="x" * 513)
    with pytest.raises(ValueError):
        _req(to="+55 21 99999-8888")


def test_text_payload_with_reply_context() -> None:
    assert build_text_payload(SendTextRequest(to="5521999998888", body="Oi!", reply_to_wamid="wamid.IN")) == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": "5521999998888",
        "type": "text",
        "text": {"preview_url": False, "body": "Oi!"},
        "context": {"message_id": "wamid.IN"},
    }
    assert "context" not in build_text_payload(SendTextRequest(to="5521999998888", body="Oi!"))


BSUID = "BR.13491208655302741918"


def test_bsuid_only_uses_recipient_field() -> None:
    payload = build_template_payload(_req(to=None, recipient=BSUID))
    assert payload["recipient"] == BSUID
    assert "to" not in payload


def test_phone_and_bsuid_together_are_both_sent() -> None:
    payload = build_text_payload(SendTextRequest(to="5521999998888", recipient=BSUID, body="Oi"))
    assert (payload["to"], payload["recipient"]) == ("5521999998888", BSUID)


@pytest.mark.parametrize(
    "overrides",
    [{"to": None}, {"to": None, "recipient": "13491208655302741918"}, {"to": None, "recipient": "br.123"},
     {"to": None, "recipient": "BR-123"}],
)  # fmt: skip
def test_destination_is_required_and_bsuid_format_validated(overrides: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        _req(**overrides)


def test_marketing_messages_payload_adds_policies_only_there() -> None:
    req = _req(body_params=["Ana"], callback_data="r:1")
    mm = build_marketing_messages_payload(req)
    regular = build_template_payload(req)
    assert mm["product_policy"] == "STRICT"
    assert mm["template"]["language"] == {"code": "pt_BR", "policy": "deterministic"}
    assert "product_policy" not in regular
    assert regular["template"]["language"] == {"code": "pt_BR"}
    assert {k: v for k, v in mm.items() if k != "product_policy"} | {
        "template": regular["template"]
    } == regular
