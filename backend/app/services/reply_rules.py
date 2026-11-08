"""Regras de texto das respostas: opt-out reconhecido com segurança e heurística de desfecho de botão.

As expressões espelham `frontend/src/pages/campaigns/new/suggestions.ts` (`isOptOutButton`, `suggestOutcome`):
o botão que o assistente marca como descadastramento é o mesmo que o processador trata como opt-out. O teste
`test_reply_rules.py` fixa os casos em comum. `re.ASCII` reproduz o `\\b` do JavaScript.
"""

import re
import string
import unicodedata

from app.models.enums import OutcomeType

_OPT_OUT_WORDS = re.compile(r"\b(parar|sair|stop|cancelar|descadastrar)\b", re.ASCII)
_REJECTION_WORDS = re.compile(r"\bnao\b", re.ASCII)
_PHOTO_WORDS = re.compile(r"foto", re.ASCII)
_PUNCTUATION = str.maketrans("", "", string.punctuation + "¡¿“”‘’«»…")


def fold_text(text: str) -> str:
    """Sem acento e minúsculo (o foldText do frontend)."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char)).lower()


def is_opt_out_button(text: str | None) -> bool:
    """Texto de botão que indica descadastramento. Vale qualquer que seja o desfecho configurado."""
    return bool(text) and _OPT_OUT_WORDS.search(fold_text(text or "")) is not None


def normalize_keyword(text: str) -> str:
    """Sem acento, maiúsculo, sem pontuação e com espaços colapsados (regra do v1.2, B10)."""
    return " ".join(fold_text(text).translate(_PUNCTUATION).upper().split())


def is_opt_out_keyword(text: str | None, keywords: list[str]) -> bool:
    """Texto livre IGUAL a uma palavra de opt-out. "Quero sair da lista" não conta: só o pedido inequívoco."""
    if not text:
        return False
    return normalize_keyword(text) in {normalize_keyword(keyword) for keyword in keywords}


def suggest_outcome(text: str) -> OutcomeType:
    """Desfecho de um botão sem mapeamento no snapshot (heurística do v1.2)."""
    folded = fold_text(text)
    if is_opt_out_button(text):
        return OutcomeType.OPT_OUT
    if _REJECTION_WORDS.search(folded):
        return OutcomeType.REJECTION
    if _PHOTO_WORDS.search(folded):
        return OutcomeType.PHOTOS
    return OutcomeType.INTEREST
