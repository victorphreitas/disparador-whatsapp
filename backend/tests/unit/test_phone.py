import pytest

from app.services.phone import (
    WARNING_LANDLINE,
    WARNING_NINTH_DIGIT_ADDED,
    InvalidPhone,
    br_variants,
    canonical_br,
    normalize_phone,
)

CANONICAL = "5521997436706"


@pytest.mark.parametrize(
    "raw",
    [
        "(21) 99743-6706",
        "21997436706",
        "+55 21 99743-6706",
        "5521997436706",
        "+5521997436706",
        "021 99743-6706",  # prefixo de longa distância
        " 21 99743.6706 ",
        "0 41 21 99743-6706",  # com código de operadora
    ],
)
def test_formats_of_the_same_mobile(raw: str) -> None:
    result = normalize_phone(raw)
    assert result.digits == CANONICAL
    assert result.warnings == []


@pytest.mark.parametrize("raw", ["552197436706", "2197436706", "(21) 9743-6706"])
def test_mobile_without_ninth_digit_gets_it_added(raw: str) -> None:
    result = normalize_phone(raw)
    assert result.digits == CANONICAL
    assert result.warnings == [WARNING_NINTH_DIGIT_ADDED]


def test_ten_digit_landline_is_kept_with_warning_not_error() -> None:
    result = normalize_phone("(21) 2555-1234")
    assert result.digits == "552125551234"
    assert result.warnings == [WARNING_LANDLINE]


def test_ddd_55_is_not_confused_with_country_code() -> None:
    assert normalize_phone("55 99743-6706").digits == "5555997436706"


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("", "telefone vazio"),
        ("   ", "telefone vazio"),
        (None, "telefone vazio"),
        ("99743-6706", "falta DDD"),
        ("9743-6706", "falta DDD"),
        ("21 9974-ABCD", "telefone inválido"),  # o phonenumbers converteria letras em dígitos
        ("abc", "telefone inválido"),
        ("21997436706 ramal 2", "telefone inválido"),
        ("(20) 99743-6706", "telefone inválido"),  # DDD inexistente
        ("123", "telefone inválido"),
        ("21#997436706", "telefone inválido"),
    ],
)
def test_invalid_phones(raw: str | None, message: str) -> None:
    with pytest.raises(InvalidPhone, match=message):
        normalize_phone(raw)


def test_international_number_with_plus() -> None:
    assert normalize_phone("+1 650 253 0000").digits == "16502530000"


def test_br_variants() -> None:
    assert br_variants("5521997436706") == {"5521997436706", "552197436706"}
    assert br_variants("552197436706") == {"5521997436706", "552197436706"}
    assert br_variants("552125551234") == {"552125551234"}  # fixo: sem variante
    assert br_variants("16502530000") == {"16502530000"}


def test_canonical_br() -> None:
    assert canonical_br("552197436706") == CANONICAL
    assert canonical_br(CANONICAL) == CANONICAL
    assert canonical_br("552125551234") == "552125551234"
