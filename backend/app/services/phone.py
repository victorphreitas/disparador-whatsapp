"""Normalização de telefone (região padrão BR) e variantes do 9º dígito.

O telefone digitado não é a identidade no WhatsApp; o wa_id é — e no Brasil ele pode vir SEM o 9º dígito
(D8). Por isso guardamos o telefone canônico (com o 9) e casamos por variantes.
"""

import re
from dataclasses import dataclass, field

import phonenumbers

DEFAULT_REGION = "BR"
BR_CC = "55"

_ALLOWED = re.compile(r"^[\d\s()+\-./]+$")
_LETTERS = re.compile(r"[A-Za-z]")
# 55 + DDD + 9 + 8 dígitos (celular atual) / 55 + DDD + [6-9] + 7 dígitos (celular antigo, sem o 9)
_BR_MOBILE_WITH_9 = re.compile(r"^55(\d{2})9(\d{8})$")
_BR_MOBILE_WITHOUT_9 = re.compile(r"^55(\d{2})([6-9]\d{7})$")

WARNING_LANDLINE = "fixo sem WhatsApp provável"
WARNING_NINTH_DIGIT_ADDED = "9º dígito adicionado (celular no formato antigo)"


class InvalidPhone(ValueError):
    """Mensagem em português, pronta para o relatório de importação."""


@dataclass(frozen=True)
class NormalizedPhone:
    digits: str  # ex.: 5521997436706 (DDI + DDD + número, só dígitos)
    warnings: list[str] = field(default_factory=list)


def normalize_phone(raw: str | None) -> NormalizedPhone:
    """Aceita qualquer formato BR ((21) 99743-6706, 21997436706, +55 21..., 0xx21...) e internacional com +.

    Erros (InvalidPhone): vazio, letras, sem DDD, inválido.
    Avisos (não bloqueiam): fixo, 9º dígito adicionado.
    """
    text = (raw or "").strip()
    if not text:
        raise InvalidPhone("telefone vazio")
    # phonenumbers converteria letras em dígitos (teclado do telefone): recusamos antes.
    if _LETTERS.search(text) or not _ALLOWED.match(text):
        raise InvalidPhone("telefone inválido")

    try:
        number = phonenumbers.parse(text, DEFAULT_REGION)
    except phonenumbers.NumberParseException as exc:
        raise InvalidPhone("telefone inválido") from exc

    country = str(number.country_code)
    national = str(number.national_number)
    warnings: list[str] = []

    if country == BR_CC:
        if len(national) in (8, 9):
            raise InvalidPhone("falta DDD")
        if len(national) == 10 and national[2] in "6789":
            national = f"{national[:2]}9{national[2:]}"
            warnings.append(WARNING_NINTH_DIGIT_ADDED)
            number = phonenumbers.parse(f"+{BR_CC}{national}")
        if not phonenumbers.is_valid_number(number):
            raise InvalidPhone("telefone inválido")
        if phonenumbers.number_type(number) == phonenumbers.PhoneNumberType.FIXED_LINE:
            warnings.append(WARNING_LANDLINE)
    elif not phonenumbers.is_valid_number(number):
        raise InvalidPhone("telefone inválido")

    return NormalizedPhone(digits=f"{country}{national}", warnings=warnings)


def br_variants(digits: str) -> set[str]:
    """{com 9º dígito, sem 9º dígito} para celulares BR; o próprio número para qualquer outro."""
    if match := _BR_MOBILE_WITH_9.match(digits):
        ddd, rest = match.groups()
        return {digits, f"{BR_CC}{ddd}{rest}"}
    if match := _BR_MOBILE_WITHOUT_9.match(digits):
        ddd, rest = match.groups()
        return {digits, f"{BR_CC}{ddd}9{rest}"}
    return {digits}


def canonical_br(digits: str) -> str:
    """Forma canônica (com o 9º dígito) de um número só com dígitos — ex.: wa_id vindo do webhook."""
    if match := _BR_MOBILE_WITHOUT_9.match(digits):
        ddd, rest = match.groups()
        return f"{BR_CC}{ddd}9{rest}"
    return digits


def mask_phone(phone: str | None) -> str:
    """5521997436706 → 5521*****6706 (logs nunca levam o número inteiro)."""
    if not phone:
        return ""
    if len(phone) <= 8:
        return "*" * len(phone)
    return f"{phone[:4]}{'*' * (len(phone) - 8)}{phone[-4:]}"
