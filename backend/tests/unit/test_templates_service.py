from datetime import UTC, datetime
from typing import Any

import pytest

from app.models import Template
from app.models.enums import HeaderType, ParameterFormat, Provider, TemplateCategory, TemplateStatus
from app.providers.mock import MOCK_TEMPLATES
from app.providers.types import ProviderTemplate
from app.services.templates import (
    _apply,
    parse_components,
    render_preview,
    template_issues,
    validate_params,
)

CONVITE = MOCK_TEMPLATES[0]  # header IMAGE + 3 variáveis + 3 botões quick reply

NAMED_COMPONENTS: list[dict[str, Any]] = [
    {"type": "HEADER", "format": "TEXT", "text": "Novidade para {{nome}}"},
    {"type": "BODY", "text": "Oi, {{nome}}! O {{produto}} chegou. Até {{prazo}}, {{nome}}."},
    {"type": "FOOTER", "text": "Cluster · Shopping Leblon"},
    {
        "type": "BUTTONS",
        "buttons": [
            {"type": "QUICK_REPLY", "text": "Quero"},
            {"type": "URL", "text": "Site", "url": "https://x.com"},
        ],
    },
]


def make_template(source: ProviderTemplate) -> Template:
    template = Template(provider=Provider.MOCK, name=source.name, language=source.language)
    _apply(template, source, datetime.now(UTC))
    return template


def named_template(**overrides: Any) -> Template:
    source = ProviderTemplate(
        name="aviso_nomeado",
        language="pt_BR",
        category=TemplateCategory.MARKETING,
        status=TemplateStatus.APPROVED,
        parameter_format=ParameterFormat.NAMED,
        components=NAMED_COMPONENTS,
        **overrides,
    )
    return make_template(source)


# ---------------- parse_components ----------------


def test_parse_image_header_three_vars_three_buttons() -> None:
    parsed = parse_components(CONVITE.components)
    assert parsed.header_type is HeaderType.IMAGE
    assert parsed.header_param_count == 1
    assert parsed.body_param_count == 3
    assert parsed.body_param_names == []
    assert parsed.body_text is not None and parsed.body_text.startswith("Oi, {{1}}!")
    assert parsed.buttons == [
        {"index": 0, "type": "QUICK_REPLY", "text": "Quero minhas fotos"},
        {"index": 1, "type": "QUICK_REPLY", "text": "Agora não"},
        {"index": 2, "type": "QUICK_REPLY", "text": "Parar promoções"},
    ]
    assert parsed.unsupported == []


def test_parse_named_with_text_header_and_footer() -> None:
    parsed = parse_components(NAMED_COMPONENTS)
    assert parsed.header_type is HeaderType.TEXT
    assert parsed.header_param_count == 1
    assert parsed.body_param_names == ["nome", "produto", "prazo"]  # ordem da 1ª aparição, sem repetir
    assert parsed.body_param_count == 3
    assert parsed.footer_text == "Cluster · Shopping Leblon"
    assert [b["type"] for b in parsed.buttons] == ["QUICK_REPLY", "URL"]
    assert parsed.unsupported == []  # URL fixa é suportada


def test_parse_positional_counts_highest_index_and_spaces() -> None:
    parsed = parse_components([{"type": "BODY", "text": "{{ 1 }} e {{3}} e {{1}}"}])
    assert parsed.body_param_count == 3


def test_parse_without_variables_and_text_header_without_var() -> None:
    parsed = parse_components(
        [{"type": "HEADER", "format": "TEXT", "text": "Olá"}, {"type": "BODY", "text": "Hello World"}]
    )
    assert (parsed.header_type, parsed.header_param_count, parsed.body_param_count) == (HeaderType.TEXT, 0, 0)


def test_parse_flags_unsupported_features() -> None:
    parsed = parse_components(
        [
            {"type": "HEADER", "format": "LOCATION"},
            {"type": "BODY", "text": "x"},
            {
                "type": "BUTTONS",
                "buttons": [
                    {"type": "URL", "text": "Ver", "url": "https://x.com/{{1}}"},
                    {"type": "COPY_CODE"},
                ],
            },
            {"type": "CAROUSEL", "cards": []},
        ]
    )
    assert parsed.header_type is HeaderType.NONE
    assert len(parsed.unsupported) == 4


# ---------------- render_preview ----------------


def test_preview_positional_with_image() -> None:
    preview = render_preview(
        make_template(CONVITE), ["Ana\nMaria", "Bodytech", "sábado"], "https://exemplo.com/f.jpg"
    )
    assert preview["header"] == {"type": "IMAGE", "value": "https://exemplo.com/f.jpg"}
    assert preview["body"] == (
        "Oi, Ana Maria! Separamos as fotos do evento na Bodytech pra você. "
        "Passa na Cluster do Shopping Leblon até sábado pra retirar e conhecer as novidades."
    )  # parâmetro sanitizado (\n → espaço)
    assert preview["buttons"] == ["Quero minhas fotos", "Agora não", "Parar promoções"]
    assert preview["footer"] is None


def test_preview_keeps_missing_variables_visible() -> None:
    preview = render_preview(make_template(CONVITE), ["Ana"], None)
    assert "{{2}}" in preview["body"] and "{{3}}" in preview["body"]
    assert preview["header"] == {"type": "IMAGE", "value": None}


def test_preview_keeps_blank_variables_visible() -> None:
    body = render_preview(make_template(CONVITE), ["Ana", "", "   "], None)["body"]
    assert "Ana" in body
    assert "{{2}}" in body and "{{3}}" in body


def test_preview_named_with_text_header() -> None:
    preview = render_preview(named_template(), {"nome": "Ana", "produto": "JBL", "prazo": "sexta"}, "Ana")
    assert preview["header"] == {"type": "TEXT", "value": "Novidade para Ana"}
    assert preview["body"] == "Oi, Ana! O JBL chegou. Até sexta, Ana."
    assert preview["footer"] == "Cluster · Shopping Leblon"


# ---------------- validate_params ----------------


def test_valid_params() -> None:
    assert (
        validate_params(make_template(CONVITE), ["Ana", "Bodytech", "sábado"], "https://exemplo.com/f.jpg")
        == []
    )
    assert validate_params(named_template(), {"nome": "Ana", "produto": "JBL", "prazo": "sexta"}, "Ana") == []


@pytest.mark.parametrize(
    ("params", "header", "expected"),
    [
        (["Ana", "Bodytech"], "https://x.com/f.jpg", "espera 3 parâmetro(s) no texto, mas recebeu 2"),
        (["Ana", "  ", "sábado"], "https://x.com/f.jpg", "O parâmetro {{2}} está vazio."),
        (["Ana", "\n\t", "sábado"], "https://x.com/f.jpg", "O parâmetro {{2}} está vazio."),
        (["Ana", "x" * 1025, "sábado"], "https://x.com/f.jpg", "passa de 1024 caracteres"),
        (["Ana", "B", "C"], None, "O header de imagem precisa de uma URL."),
        (["Ana", "B", "C"], "http://x.com/f.jpg", "precisa ser https://"),
        (["Ana", "B", "C"], "https://", "precisa ser https://"),
        ({"nome": "Ana"}, "https://x.com/f.jpg", "usa parâmetros posicionais"),
    ],
)
def test_positional_errors(params: Any, header: str | None, expected: str) -> None:
    errors = validate_params(make_template(CONVITE), params, header)
    assert any(expected in error for error in errors), errors


def test_named_errors() -> None:
    template = named_template()
    errors = validate_params(template, {"nome": "Ana", "cupom": "X"}, "Ana")
    assert "Faltam parâmetros: produto, prazo." in errors
    assert "Parâmetros desconhecidos para este template: cupom." in errors
    assert any("parâmetros nomeados" in e for e in validate_params(template, ["Ana"], "Ana"))
    assert any("header deste template tem uma variável" in e for e in validate_params(template, {}, None))


def test_header_value_for_template_without_header_variable() -> None:
    oferta = make_template(MOCK_TEMPLATES[1])  # sem header
    assert validate_params(oferta, ["Ana", "JBL", "sexta"], None) == []
    assert validate_params(oferta, ["Ana", "JBL", "sexta"], "https://x.com/a.jpg") == [
        "Este template não tem variável no header; remova o valor do header."
    ]


def test_template_issues() -> None:
    assert template_issues(make_template(CONVITE)) == []
    paused = make_template(CONVITE.model_copy(update={"status": TemplateStatus.PAUSED}))
    assert template_issues(paused) == ["Template não está aprovado (status PAUSED)."]
    odd = make_template(CONVITE.model_copy(update={"components": [{"type": "HEADER", "format": "LOCATION"}]}))
    assert any("não suportado" in issue for issue in template_issues(odd))
