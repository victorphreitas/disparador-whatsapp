import pytest

from app.services import csv_import
from app.services.csv_import import CsvError, parse_opt_in, read_csv


def test_utf8_comma() -> None:
    table = read_csv(b"telefone,nome,opt_in\n(21) 98765-4101,Ana Souza,sim\n")
    assert table.headers == ["telefone", "nome", "opt_in"]
    assert table.delimiter == ","
    assert table.encoding == "utf-8"
    assert table.rows[0].values == {"telefone": "(21) 98765-4101", "nome": "Ana Souza", "opt_in": "sim"}
    assert table.rows[0].number == 2


def test_latin1_semicolon_like_excel_br() -> None:
    data = "telefone;nome;opt_in;segmento\n21987654101;João Conceição;não;academia\n".encode("latin-1")
    table = read_csv(data)
    assert (table.encoding, table.delimiter) == ("latin-1", ";")
    assert table.rows[0].values["nome"] == "João Conceição"
    assert table.rows[0].values["opt_in"] == "não"


def test_utf8_bom_and_tab() -> None:
    table = read_csv("﻿telefone\tnome\n21987654101\tAna\n".encode())
    assert table.headers == ["telefone", "nome"]  # BOM removido
    assert table.delimiter == "\t"


def test_quoted_fields_with_delimiter_inside() -> None:
    table = read_csv(b'telefone;nome\n21987654101;"Souza; Ana"\n')
    assert table.rows[0].values["nome"] == "Souza; Ana"


def test_blank_lines_ragged_rows_and_line_numbers() -> None:
    table = read_csv(b"telefone,nome,opt_in\n\n21987654101\n,,\n21988887777,Bia,sim,extra\n")
    assert [r.number for r in table.rows] == [3, 5]
    assert table.rows[0].values == {"telefone": "21987654101", "nome": "", "opt_in": ""}
    assert table.rows[1].values == {"telefone": "21988887777", "nome": "Bia", "opt_in": "sim"}


def test_single_column_without_delimiter() -> None:
    table = read_csv(b"telefone\n21987654101\n21988887777\n")
    assert table.headers == ["telefone"] and len(table.rows) == 2


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"", "vazio"),
        (b"   \n", "vazio"),
        (b",,\n1,2,3\n", "cabeçalho"),
        (b"telefone,telefone\n1,2\n", "Colunas repetidas"),
    ],
)
def test_file_level_errors(data: bytes, message: str) -> None:
    with pytest.raises(CsvError, match=message):
        read_csv(data)


def test_size_and_row_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(CsvError, match="5 MB"):
        read_csv(b"a" * (csv_import.MAX_BYTES + 1))
    monkeypatch.setattr(csv_import, "MAX_ROWS", 3)
    read_csv(b"telefone\n1\n2\n3\n")
    with pytest.raises(CsvError, match="linhas"):
        read_csv(b"telefone\n1\n2\n3\n4\n")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("sim", True), ("SIM", True), ("s", True), ("yes", True), ("y", True), ("1", True), ("true", True),
        ("x", True), ("X", True), ("opt-in", True), (" Sim ", True),
        ("não", False), ("NÃO", False), ("nao", False), ("n", False), ("no", False), ("0", False),
        ("false", False),
        ("", None), ("  ", None), (None, None),
    ],
)  # fmt: skip
def test_parse_opt_in(value: str | None, expected: bool | None) -> None:
    assert parse_opt_in(value) is expected


@pytest.mark.parametrize("value", ["talvez", "2", "opt-out"])
def test_parse_opt_in_rejects_unknown_values(value: str) -> None:
    with pytest.raises(ValueError):
        parse_opt_in(value)
