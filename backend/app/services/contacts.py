"""Contatos: upsert por telefone canônico, casamento por wa_id (variantes BR), opt-out e supressão global.

Regras:
- Opt-out é global, imediato e vence qualquer opt-in vindo de importação.
- Opt-in "não" numa importação de contatos rebaixa opted_in → unknown (sem consentimento, não envia), nunca →
  opted_out: opted_out é reservado ao pedido explícito do cliente (botão/palavra-chave) ou da equipe.
- Upload de campanha não revoga nem concede a quem está suprimido: bloqueia a linha e deixa o consentimento
  como está (keep_consent_of). "Não" no CSV não é opt-out: isso cabe ao fluxo explícito de supressão.
- Supressão é guardada no telefone canônico e consultada com as variantes do 9º dígito.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Contact, Suppression, User
from app.models.enums import OptInStatus, SuppressionReason, SuppressionSource
from app.services.audit import log_action
from app.services.csv_import import CsvTable, parse_opt_in
from app.services.phone import InvalidPhone, br_variants, canonical_br, normalize_phone

_LOOKUP_CHUNK = 1000


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------- aplicação de dados num contato ----------------


@dataclass
class ContactChange:
    contact: Contact
    created: bool
    opt_out_preserved: bool = False  # opt-in ignorado porque o contato fez opt-out


def _apply_data(
    contact: Contact,
    *,
    name: str | None,
    attributes: dict[str, Any] | None,
    opt_in: bool | None,
    source: str | None,
    now: datetime,
) -> bool:
    """Aplica nome/atributos/opt-in. Devolve True se um opt-in foi ignorado por causa de opt-out."""
    if name and name.strip():
        contact.name = name.strip()[:200]
    if attributes:
        contact.attributes = {**(contact.attributes or {}), **attributes}

    if opt_in is True:
        if contact.opt_in_status is OptInStatus.OPTED_OUT:
            return True  # opt-out vence
        if contact.opt_in_status is not OptInStatus.OPTED_IN:
            contact.opt_in_status = OptInStatus.OPTED_IN
            contact.opt_in_at = now
            contact.opt_in_source = source
    elif opt_in is False and contact.opt_in_status is OptInStatus.OPTED_IN:
        contact.opt_in_status = OptInStatus.UNKNOWN
    return False


async def _find_by_variants(session: AsyncSession, digits: str) -> Contact | None:
    result = await session.scalars(
        select(Contact).where(Contact.phone_e164.in_(br_variants(digits))).order_by(Contact.id).limit(1)
    )
    return result.first()


async def upsert_contact(
    session: AsyncSession,
    phone: str,
    *,
    name: str | None = None,
    attributes: dict[str, Any] | None = None,
    opt_in: bool | None = None,
    source: str | None = None,
) -> ContactChange:
    """Cria ou atualiza pelo telefone (qualquer formato; normaliza e casa pelas variantes BR).

    Levanta InvalidPhone. Não faz commit.
    """
    digits = normalize_phone(phone).digits
    contact = await _find_by_variants(session, digits)
    created = contact is None
    if contact is None:
        contact = Contact(phone_e164=digits, attributes={}, opt_in_status=OptInStatus.UNKNOWN)
        session.add(contact)
    preserved = _apply_data(
        contact, name=name, attributes=attributes, opt_in=opt_in, source=source, now=_now()
    )
    await session.flush()
    return ContactChange(contact=contact, created=created, opt_out_preserved=preserved)


async def find_contact_by_wa(session: AsyncSession, wa_id: str) -> Contact | None:
    """Pelo wa_id guardado no envio; se não houver, pelo telefone nas variantes BR do wa_id (D8)."""
    result = await session.scalars(
        select(Contact).where(Contact.wa_id == wa_id).order_by(Contact.id).limit(1)
    )
    contact = result.first()
    if contact is not None:
        return contact
    return await _find_by_variants(session, wa_id)


# ---------------- supressão e opt-out ----------------


async def find_suppression(session: AsyncSession, phone_digits: str) -> Suppression | None:
    result = await session.scalars(
        select(Suppression).where(Suppression.phone_e164.in_(br_variants(phone_digits))).limit(1)
    )
    return result.first()


async def is_suppressed(session: AsyncSession, phone: str) -> bool:
    """Aceita dígitos (ex.: wa_id) ou qualquer formato; considera as variantes do 9º dígito."""
    try:
        digits = normalize_phone(phone).digits
    except InvalidPhone:
        digits = "".join(ch for ch in phone if ch.isdigit())
    return await find_suppression(session, digits) is not None


async def add_suppression(
    session: AsyncSession,
    phone_digits: str,
    *,
    reason: SuppressionReason,
    source: SuppressionSource,
    note: str | None = None,
    user: User | None = None,
) -> tuple[Suppression, bool]:
    """Idempotente: se o número (ou variante) já está suprimido, devolve o existente e False."""
    existing = await find_suppression(session, phone_digits)
    if existing is not None:
        return existing, False
    suppression = Suppression(phone_e164=canonical_br(phone_digits), reason=reason, source=source, note=note)
    session.add(suppression)
    await session.flush()
    await log_action(
        session,
        user,
        "suppression.create",
        "suppression",
        suppression.id,
        {"phone": suppression.phone_e164, "reason": reason, "source": source},
    )
    # M8.2: candidatos de opt-out do histórico pendentes do mesmo número são resolvidos sem outra supressão.
    from app.services.suppression_candidates import resolve_for_suppression  # noqa: PLC0415 (ciclo)

    await resolve_for_suppression(session, suppression)
    return suppression, True


async def opt_out(
    session: AsyncSession,
    contact: Contact,
    source: SuppressionSource,
    *,
    user: User | None = None,
    reason: SuppressionReason = SuppressionReason.OPT_OUT,
    note: str | None = None,
) -> Suppression:
    """Opt-out global e imediato: status opted_out + supressão + auditoria. Idempotente. Não faz commit."""
    already = contact.opt_in_status is OptInStatus.OPTED_OUT
    if not already:
        contact.opt_in_status = OptInStatus.OPTED_OUT
        contact.opted_out_at = _now()
    suppression, _created = await add_suppression(
        session, contact.phone_e164, reason=reason, source=source, note=note, user=user
    )
    if not already:
        await log_action(
            session,
            user,
            "contact.opt_out",
            "contact",
            contact.id,
            {"source": source, "reason": reason, "suppression_id": suppression.id},
        )
    await session.flush()
    return suppression


# ---------------- importação ----------------


@dataclass(frozen=True)
class ImportMapping:
    phone_col: str
    name_col: str | None = None
    opt_in_col: str | None = None
    attribute_cols: list[str] = field(default_factory=list)

    def columns(self) -> list[str]:
        cols = [self.phone_col, self.name_col, self.opt_in_col, *self.attribute_cols]
        return [c for c in cols if c]


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    skipped: int = 0  # linhas repetidas no arquivo (dados da primeira; opt-in mais restritivo)
    opt_out_preserved: int = 0
    invalid: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class _ParsedRow:
    number: int
    digits: str
    name: str | None
    opt_in: bool | None
    attributes: dict[str, str]


def _most_restrictive(current: bool | None, new: bool | None) -> bool | None:
    """False ("não") vence True ("sim"); None (vazio) nunca revoga uma decisão explícita."""
    if current is False or new is False:
        return False
    if current is True or new is True:
        return True
    return None


def missing_columns(table: CsvTable, mapping: ImportMapping) -> list[str]:
    return [col for col in mapping.columns() if col not in table.headers]


async def preload_by_variants(session: AsyncSession, phones: Iterable[str]) -> dict[str, Contact]:
    """Mapa variante → contato para todos os telefones do arquivo (poucas consultas, não uma por linha)."""
    variants = sorted({v for digits in phones for v in br_variants(digits)})
    by_variant: dict[str, Contact] = {}
    for start in range(0, len(variants), _LOOKUP_CHUNK):
        chunk = variants[start : start + _LOOKUP_CHUNK]
        rows = await session.scalars(
            select(Contact).where(Contact.phone_e164.in_(chunk)).order_by(Contact.id)
        )
        for contact in rows:
            for variant in br_variants(contact.phone_e164):
                by_variant.setdefault(variant, contact)
    return by_variant


async def import_contacts(
    session: AsyncSession,
    table: CsvTable,
    mapping: ImportMapping,
    *,
    source: str,
    keep_consent_of: Collection[str] = (),
) -> ImportResult:
    """Importa contatos do CSV já lido. Não faz commit (a rota decide a transação).

    keep_consent_of: telefones canônicos que recebem nome e atributos, mas não mudam de opt-in.
    """
    result = ImportResult()
    parsed: list[_ParsedRow] = []
    seen: dict[str, _ParsedRow] = {}  # telefone canônico → primeira linha (variantes BR já unificadas)

    for row in table.rows:
        raw_phone = row.values.get(mapping.phone_col, "")
        try:
            phone = normalize_phone(raw_phone)
        except InvalidPhone as exc:
            result.invalid.append({"row": row.number, "phone": raw_phone, "reason": str(exc)})
            continue
        try:
            opt_in = parse_opt_in(row.values.get(mapping.opt_in_col, "")) if mapping.opt_in_col else None
        except ValueError:
            value = row.values.get(mapping.opt_in_col or "", "")
            result.invalid.append(
                {"row": row.number, "phone": raw_phone, "reason": f"opt-in inválido: {value!r}"}
            )
            continue
        first = seen.get(phone.digits)
        if first is not None:
            # Telefone repetido no arquivo: nome e atributos ficam os da primeira linha, mas o opt-in
            # mais restritivo vence qualquer que seja a ordem ("não" > "sim" > vazio).
            first.opt_in = _most_restrictive(first.opt_in, opt_in)
            result.skipped += 1
            continue
        for warning in phone.warnings:
            result.warnings.append({"row": row.number, "phone": phone.digits, "message": warning})
        attributes = {col: row.values[col] for col in mapping.attribute_cols if row.values.get(col)}
        name = row.values.get(mapping.name_col) if mapping.name_col else None
        item = _ParsedRow(row.number, phone.digits, name, opt_in, attributes)
        seen[phone.digits] = item
        parsed.append(item)

    existing = await preload_by_variants(session, (p.digits for p in parsed))
    now = _now()
    for item in parsed:
        contact = existing.get(item.digits)
        if contact is None:
            contact = Contact(phone_e164=item.digits, attributes={}, opt_in_status=OptInStatus.UNKNOWN)
            session.add(contact)
            for variant in br_variants(item.digits):
                existing[variant] = contact
            result.created += 1
        else:
            result.updated += 1
        opt_in = None if item.digits in keep_consent_of else item.opt_in
        if _apply_data(
            contact, name=item.name, attributes=item.attributes, opt_in=opt_in, source=source, now=now
        ):
            result.opt_out_preserved += 1
    await session.flush()
    return result
