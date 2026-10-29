import argparse

import pytest

from app.models.enums import ParameterFormat, TemplateCategory
from app.providers.mock import MockProvider
from app.providers.types import SendOutcome, SendTemplateRequest, SendTextRequest
from scripts.send_test import UsageError, build_request, main, parse_args, resolve_category, run
from tests.helpers import build_settings


def _args(*argv: str) -> argparse.Namespace:
    return parse_args(list(argv))


def test_build_template_request() -> None:
    args = _args(
        "--to", "5521999998888", "--template", "convite_evento_fotos",
        "--param", "Ana", "--param", "Bodytech", "--header-image", "https://x.com/f.jpg",
        "--button-payload", "b0", "--callback", "r:1",
    )  # fmt: skip
    req = build_request(args, TemplateCategory.MARKETING)
    assert isinstance(req, SendTemplateRequest)
    assert req.body_params == ["Ana", "Bodytech"]
    assert req.header is not None and req.header.type == "image"
    assert req.buttons[0].payload == "b0"
    assert req.callback_data == "r:1"
    assert req.category is TemplateCategory.MARKETING


def test_template_request_without_category_is_refused() -> None:
    with pytest.raises(UsageError):
        build_request(_args("--to", "5521999998888", "--template", "t"))


def test_named_params_text_and_bsuid() -> None:
    named = build_request(
        _args("--to", "5521999998888", "--template", "t", "--named-param", "nome=Ana"),
        TemplateCategory.UTILITY,
    )
    assert isinstance(named, SendTemplateRequest)
    assert named.parameter_format is ParameterFormat.NAMED
    assert named.body_params == {"nome": "Ana"}
    text = build_request(_args("--recipient", "BR.123", "--text", "Oi"))
    assert isinstance(text, SendTextRequest) and text.recipient == "BR.123" and text.to is None


@pytest.mark.parametrize("argv", [["--to", "5521999998888"], ["--template", "t"]])
def test_requires_template_or_text_and_destination(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        parse_args(argv)


async def test_category_is_resolved_from_provider() -> None:
    provider = MockProvider(build_settings())
    assert await resolve_category(provider, "oferta_produto", "pt_BR") is TemplateCategory.MARKETING
    with pytest.raises(UsageError, match="--category"):
        await resolve_category(provider, "oferta_produto", "en_US")


async def test_run_with_mock_discovers_category(capsys: pytest.CaptureFixture[str]) -> None:
    args = _args("--to", "5521999998888", "--template", "oferta_produto", "--param", "Ana")
    result = await run(build_settings(mock_emit_webhooks=False), args)
    assert result.ok
    out = capsys.readouterr().out
    assert "Categoria descoberta no provedor: MARKETING" in out
    assert '"name": "oferta_produto"' in out


async def test_run_reports_unknown_outcome() -> None:
    args = _args("--to", "5521999994444", "--template", "oferta_produto", "--category", "MARKETING")
    result = await run(build_settings(mock_emit_webhooks=False), args)
    assert result.outcome is SendOutcome.UNKNOWN


def test_main_exit_codes(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr("scripts.send_test.get_settings", lambda: build_settings(mock_emit_webhooks=False))
    assert main(["--to", "5521999998888", "--template", "oferta_produto", "--param", "a"]) == 0
    assert main(["--to", "5521999990000", "--template", "oferta_produto"]) == 1
    assert main(["--to", "5521999994444", "--template", "oferta_produto"]) == 1
    assert "DESCONHECIDO" in capsys.readouterr().out
    assert main(["--to", "5521999998888", "--template", "nao_existe"]) == 2
    assert "informe --category" in capsys.readouterr().err
