"""Regras de opt-out e heurística de desfecho (espelham frontend/src/pages/campaigns/new/suggestions.ts)."""

import pytest

from app.models.enums import OutcomeType
from app.services.reply_rules import is_opt_out_button, is_opt_out_keyword, normalize_keyword, suggest_outcome

KEYWORDS = ["SAIR", "PARAR", "STOP", "CANCELAR", "DESCADASTRAR"]


@pytest.mark.parametrize(
    "text", ["Parar promoções", "SAIR", "Não quero, parar", "stop", "Descadastrar", "Cancelar envio"]
)
def test_opt_out_buttons(text: str) -> None:
    assert is_opt_out_button(text)


@pytest.mark.parametrize("text", ["Quero!", "Não, obrigado", "Saira", "Parada", None, ""])
def test_not_opt_out_buttons(text: str | None) -> None:
    assert not is_opt_out_button(text)


@pytest.mark.parametrize("text", ["SAIR", " sair ", "Sair!", "Parar!", "STOP.", "descadastrar"])
def test_opt_out_keyword_exact(text: str) -> None:
    assert is_opt_out_keyword(text, KEYWORDS)


@pytest.mark.parametrize("text", ["Quero sair da lista", "não sair", "sairr", "", None])
def test_free_text_is_not_an_opt_out(text: str | None) -> None:
    assert not is_opt_out_keyword(text, KEYWORDS)


def test_normalize_keyword() -> None:
    assert normalize_keyword("  Pára,   já! ") == "PARA JA"


@pytest.mark.parametrize(
    ("text", "outcome"),
    [
        ("Parar promoções", OutcomeType.OPT_OUT),
        ("Não, obrigado", OutcomeType.REJECTION),
        ("Agora não", OutcomeType.REJECTION),
        ("Quero minhas fotos", OutcomeType.PHOTOS),
        ("Quero!", OutcomeType.INTEREST),
    ],
)
def test_suggest_outcome(text: str, outcome: OutcomeType) -> None:
    assert suggest_outcome(text) is outcome
