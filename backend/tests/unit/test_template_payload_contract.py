"""Contrato preview → payload: todo template que o preview aprova (valid=true) tem de virar um payload
coerente no builder do B04. Template que o builder não representa tem de dar valid=false (issues)."""

from datetime import UTC, datetime
from typing import Any

import pytest

from app.models import Template
from app.models.enums import HeaderType, ParameterFormat, Provider, TemplateCategory, TemplateStatus
from app.providers.mock import MOCK_TEMPLATES
from app.providers.payload import build_marketing_messages_payload, build_template_payload, sanitize_param
from app.providers.types import ButtonParam, HeaderParam, ProviderTemplate, SendTemplateRequest
from app.services.templates import (
    PLACEHOLDER,
    Params,
    _apply,
    header_parameter_name,
    render_preview,
    template_issues,
    validate_params,
)

MEDIA = {HeaderType.IMAGE: "image", HeaderType.VIDEO: "video", HeaderType.DOCUMENT: "document"}


def make(
    components: list[dict[str, Any]],
    fmt: ParameterFormat = ParameterFormat.POSITIONAL,
    name: str = "t",
) -> Template:
    source = ProviderTemplate(
        name=name,
        language="pt_BR",
        category=TemplateCategory.MARKETING,
        status=TemplateStatus.APPROVED,
        parameter_format=fmt,
        components=components,
    )
    template = Template(provider=Provider.MOCK, name=source.name, language=source.language)
    _apply(template, source, datetime.now(UTC))
    return template


def to_request(template: Template, params: Params, header_value: str | None) -> SendTemplateRequest:
    """Mapeamento template + parâmetros → SendTemplateRequest (o mesmo que o worker vai precisar fazer)."""
    header: HeaderParam | None = None
    if template.header_type in MEDIA and header_value:
        header = HeaderParam(type=MEDIA[template.header_type], value=header_value)  # type: ignore[arg-type]
    elif template.header_type is HeaderType.TEXT and template.header_param_count and header_value:
        header = HeaderParam(type="text", value=header_value, parameter_name=header_parameter_name(template))
    buttons = [
        ButtonParam(index=b["index"], payload=f"r:1|b{b['index']}")
        for b in template.buttons
        if b["type"] == "QUICK_REPLY"
    ]
    return SendTemplateRequest(
        to="5521999998888",
        template_name=template.name,
        language=template.language,
        category=template.category,
        parameter_format=template.parameter_format,
        body_params=params,
        header=header,
        buttons=buttons,
        callback_data="r:1",
    )


def _components(payload: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return [c for c in payload["template"].get("components", []) if c["type"] == kind]


def assert_contract(template: Template, params: Params, header_value: str | None) -> None:
    # 1) O preview aprova…
    assert template_issues(template) == []
    assert validate_params(template, params, header_value) == []
    preview = render_preview(template, params, header_value)

    # 2) …e o payload representa exatamente o mesmo conteúdo.
    req = to_request(template, params, header_value)
    payload = build_template_payload(req)
    assert payload["template"]["name"] == template.name
    assert payload["template"]["language"] == {"code": template.language}

    headers = _components(payload, "header")
    if template.header_type in MEDIA:
        media = MEDIA[template.header_type]
        assert headers == [{"type": "header", "parameters": [{"type": media, media: {"link": header_value}}]}]
        assert preview["header"] == {"type": template.header_type.value, "value": header_value}
    elif template.header_type is HeaderType.TEXT and template.header_param_count:
        (param,) = headers[0]["parameters"]
        assert param["text"] == sanitize_param(str(header_value))[0]
        assert preview["header"]["value"].count(param["text"]) >= 1
        if template.parameter_format is ParameterFormat.NAMED:
            assert param["parameter_name"] == header_parameter_name(template)
        else:
            assert "parameter_name" not in param
    else:
        assert headers == []

    bodies = _components(payload, "body")
    if template.body_param_count == 0:
        assert bodies == []
    else:
        (body,) = bodies
        sent = body["parameters"]
        assert len(sent) == template.body_param_count
        if template.parameter_format is ParameterFormat.NAMED:
            values = {p["parameter_name"]: p["text"] for p in sent}
            assert set(values) == set(template.body_param_names)
        else:
            assert all("parameter_name" not in p for p in sent)
            values = {str(i): p["text"] for i, p in enumerate(sent, start=1)}
        # Aplicar o que vai no payload ao texto do template reproduz o preview.
        rebuilt = PLACEHOLDER.sub(lambda m: values[m.group(1)], template.body_text or "")
        assert rebuilt == preview["body"]

    quick_replies = [b["index"] for b in template.buttons if b["type"] == "QUICK_REPLY"]
    buttons = _components(payload, "button")
    assert [int(b["index"]) for b in buttons] == quick_replies
    assert all(b["sub_type"] == "quick_reply" for b in buttons)
    assert preview["buttons"] == [b["text"] for b in template.buttons]

    # O payload do /marketing_messages é o mesmo conteúdo com as políticas a mais.
    mm = build_marketing_messages_payload(req)
    assert mm["template"].get("components") == payload["template"].get("components")


# ---------------- templates válidos ----------------

QUICK = {
    "type": "BUTTONS",
    "buttons": [{"type": "QUICK_REPLY", "text": "Sim"}, {"type": "QUICK_REPLY", "text": "Não"}],
}

VALID_CASES: list[Any] = [
    pytest.param(MOCK_TEMPLATES[0].components, ParameterFormat.POSITIONAL, ["Ana", "Bodytech", "sábado"],
                 "https://exemplo.com/f.jpg", id="mock convite: imagem + 3 posicionais + 3 botões"),
    pytest.param(MOCK_TEMPLATES[1].components, ParameterFormat.POSITIONAL, ["Ana", "JBL Flip", "sexta"], None,
                 id="mock oferta: 3 posicionais + 3 botões"),
    pytest.param(MOCK_TEMPLATES[2].components, ParameterFormat.POSITIONAL, ["Ana"], None,
                 id="mock reativação: 1 posicional + 2 botões"),
    pytest.param([{"type": "BODY", "text": "Hello World"}], ParameterFormat.POSITIONAL, [], None,
                 id="hello_world sem variáveis"),
    pytest.param(
        [{"type": "HEADER", "format": "TEXT", "text": "Para {{nome}}"},
         {"type": "BODY", "text": "Oi, {{nome}}! O {{produto}} chegou."},
         {"type": "FOOTER", "text": "Cluster"}, QUICK],
        ParameterFormat.NAMED, {"nome": "Ana", "produto": "JBL"}, "Ana", id="NAMED com header de texto",
    ),
    pytest.param(
        [{"type": "HEADER", "format": "TEXT", "text": "Oferta {{1}}"},
         {"type": "BODY", "text": "Vale até {{1}}."}],
        ParameterFormat.POSITIONAL, ["sexta"], "relâmpago", id="header de texto posicional",
    ),
    pytest.param(
        [{"type": "HEADER", "format": "TEXT", "text": "Cluster"}, {"type": "BODY", "text": "Oi {{1}}"}],
        ParameterFormat.POSITIONAL, ["Ana"], None, id="header de texto fixo",
    ),
    pytest.param(
        [{"type": "HEADER", "format": "VIDEO"}, {"type": "BODY", "text": "Veja, {{1}}"}],
        ParameterFormat.POSITIONAL, ["Ana"], "https://exemplo.com/v.mp4", id="header de vídeo",
    ),
    pytest.param(
        [{"type": "HEADER", "format": "DOCUMENT"}, {"type": "BODY", "text": "Seu catálogo"}],
        ParameterFormat.POSITIONAL, [], "https://exemplo.com/c.pdf", id="header de documento sem variáveis",
    ),
    pytest.param(
        [{"type": "BODY", "text": "Oi {{1}}, fale com a loja."},
         {"type": "BUTTONS", "buttons": [
             {"type": "QUICK_REPLY", "text": "Quero"},
             {"type": "URL", "text": "Site", "url": "https://cluster.com.br"},
             {"type": "PHONE_NUMBER", "text": "Ligar", "phone_number": "+5521999990000"},
             {"type": "QUICK_REPLY", "text": "Parar"}]}],
        ParameterFormat.POSITIONAL, ["Ana"], None, id="botões mistos: quick reply + URL fixa + telefone",
    ),
    pytest.param(
        [{"type": "BODY", "text": "Oi {{1}}\nlinha 2"}], ParameterFormat.POSITIONAL, ["Ana\tMaria"], None,
        id="parâmetro sanitizado",
    ),
]  # fmt: skip


@pytest.mark.parametrize(("components", "fmt", "params", "header_value"), VALID_CASES)
def test_valid_preview_maps_to_coherent_payload(
    components: list[dict[str, Any]], fmt: ParameterFormat, params: Params, header_value: str | None
) -> None:
    assert_contract(make(components, fmt), params, header_value)


def test_named_header_payload_has_parameter_name() -> None:
    template = make(
        [
            {"type": "HEADER", "format": "TEXT", "text": "Para {{nome}}"},
            {"type": "BODY", "text": "Oi, {{nome}}!"},
        ],
        ParameterFormat.NAMED,
    )
    payload = build_template_payload(to_request(template, {"nome": "Ana"}, "Ana"))
    assert _components(payload, "header")[0]["parameters"] == [
        {"type": "text", "parameter_name": "nome", "text": "Ana"}
    ]


# ---------------- templates que o builder NÃO representa → valid=false ----------------

BODY = {"type": "BODY", "text": "Oi {{1}}"}
POS, NAMED = ParameterFormat.POSITIONAL, ParameterFormat.NAMED


def button(kind: str, **extra: str) -> list[dict[str, Any]]:
    return [BODY, {"type": "BUTTONS", "buttons": [{"type": kind, "text": "X", **extra}]}]


def text_header(text: str, body: str = "Oi {{1}}") -> list[dict[str, Any]]:
    return [{"type": "HEADER", "format": "TEXT", "text": text}, {"type": "BODY", "text": body}]


UNSUPPORTED_CASES: list[Any] = [
    pytest.param([{"type": "HEADER", "format": "LOCATION"}, BODY], POS, id="header de localização"),
    pytest.param(button("URL", url="https://x.com/{{1}}"), POS, id="botão de URL dinâmica"),
    pytest.param(button("COPY_CODE"), POS, id="botão COPY_CODE"),
    pytest.param(button("FLOW"), POS, id="botão FLOW"),
    pytest.param(button("VOICE_CALL"), POS, id="botão de tipo desconhecido"),
    pytest.param([BODY, {"type": "CAROUSEL", "cards": []}], POS, id="carrossel"),
    pytest.param([BODY, {"type": "LIMITED_TIME_OFFER"}], POS, id="oferta por tempo limitado"),
    pytest.param([BODY, {"type": "NOVIDADE_DA_META"}], POS, id="componente desconhecido"),
    pytest.param(text_header("{{1}} e {{2}}"), POS, id="header com duas variáveis"),
    pytest.param([BODY], NAMED, id="NAMED com variável posicional"),
    pytest.param([{"type": "BODY", "text": "Oi {{nome}}"}], POS, id="POSITIONAL com variável nomeada"),
    pytest.param(text_header("Oi {{1}}", "Oi {{nome}}"), NAMED, id="NAMED com header posicional"),
]


@pytest.mark.parametrize(("components", "fmt"), UNSUPPORTED_CASES)
def test_unsupported_templates_are_never_valid(
    components: list[dict[str, Any]], fmt: ParameterFormat
) -> None:
    issues = template_issues(make(components, fmt))
    assert issues, "o preview daria valid=true para um template que o payload builder não representa"
