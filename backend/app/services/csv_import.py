"""Leitura de CSV de contatos/campanhas (Apêndice 13.3). Reutilizado pelo upload de destinatários (B07).

- Codificação: UTF-8 (com ou sem BOM); se não decodificar, Latin-1.
- Delimitador: , ; ou TAB (csv.Sniffer, com contagem no cabeçalho como plano B).
- Limites: 5 MB e 20.000 linhas de dados.
"""

import csv
import io
import unicodedata
from dataclasses import dataclass

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20_000
DELIMITERS = ",;\t"

_TRUE = {"sim", "s", "yes", "y", "1", "true", "x", "opt-in", "optin", "opt in"}
_FALSE = {"nao", "n", "no", "0", "false"}


class CsvError(ValueError):
    """Problema no arquivo como um todo (mensagem em português)."""


@dataclass(frozen=True)
class CsvRow:
    number: int  # linha no arquivo (o cabeçalho é a linha 1)
    values: dict[str, str]


@dataclass(frozen=True)
class CsvTable:
    headers: list[str]
    rows: list[CsvRow]
    encoding: str
    delimiter: str


def _decode(data: bytes) -> tuple[str, str]:
    try:
        return data.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("latin-1"), "latin-1"


def _detect_delimiter(text: str) -> str:
    sample = text[: 64 * 1024]
    try:
        return csv.Sniffer().sniff(sample, delimiters=DELIMITERS).delimiter
    except csv.Error:
        header = sample.splitlines()[0] if sample else ""
        counts = {d: header.count(d) for d in DELIMITERS}
        best = max(counts, key=lambda d: counts[d])
        return best if counts[best] else ","


def read_csv(data: bytes) -> CsvTable:
    if len(data) > MAX_BYTES:
        raise CsvError("O arquivo passa de 5 MB.")
    text, encoding = _decode(data)
    if not text.strip():
        raise CsvError("O arquivo está vazio.")
    delimiter = _detect_delimiter(text)

    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        raw_headers = next(reader)
    except StopIteration:
        raise CsvError("O arquivo está vazio.") from None
    headers = [h.strip() for h in raw_headers]
    if not any(headers):
        raise CsvError("O cabeçalho (primeira linha) está vazio.")
    duplicated = sorted({h for h in headers if h and headers.count(h) > 1})
    if duplicated:
        raise CsvError(f"Colunas repetidas no cabeçalho: {', '.join(duplicated)}.")

    rows: list[CsvRow] = []
    try:
        for cells in reader:
            if not any(cell.strip() for cell in cells):
                continue  # linha em branco
            if len(rows) >= MAX_ROWS:
                raise CsvError(f"O arquivo passa de {MAX_ROWS:,} linhas.".replace(",", "."))
            padded = cells + [""] * (len(headers) - len(cells))
            values = {h: padded[i].strip() for i, h in enumerate(headers) if h}
            rows.append(CsvRow(number=reader.line_num, values=values))
    except csv.Error as exc:
        raise CsvError(f"CSV malformado perto da linha {reader.line_num}: {exc}") from exc
    return CsvTable(headers=[h for h in headers if h], rows=rows, encoding=encoding, delimiter=delimiter)


def _fold(value: str) -> str:
    """Minúsculas sem acento: "NÃO" → "nao"."""
    decomposed = unicodedata.normalize("NFKD", value.strip().lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def parse_opt_in(value: str | None) -> bool | None:
    """sim/s/yes/y/1/true/x/opt-in → True; não/n/no/0/false → False; vazio → None.

    Qualquer outro valor levanta ValueError (a linha vira inválida, em vez de adivinhar consentimento).
    """
    folded = _fold(value or "")
    if not folded:
        return None
    if folded in _TRUE:
        return True
    if folded in _FALSE:
        return False
    raise ValueError(f"valor de opt-in não reconhecido: {value!r}")
