"""CSV para abrir no Excel BR: separador ;, UTF-8 com BOM e sem fórmulas vindas dos dados."""

import csv
import io
from collections.abc import Iterable
from typing import Any

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(value: Any) -> Any:
    """Texto que começa como fórmula vira texto puro (CSV Injection): a planilha não pode executá-lo."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return f"'{value}"
    return value


def render_csv(header: list[str], rows: Iterable[Iterable[Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows([safe_cell(cell) for cell in row] for row in rows)
    return "﻿" + buffer.getvalue()
