"""Contatos (importação, listagem, edição, opt-out) e lista de supressão global."""

import json
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Response, UploadFile, status
from pydantic import ValidationError
from sqlalchemy import ColumnElement, delete, exists, func, or_, select

from app.api.deps import AdminUser, AnalystUser, CurrentUser, SessionDep
from app.core.errors import AppError
from app.models import Contact, Suppression
from app.models.enums import OptInStatus, SuppressionReason, SuppressionSource, UserRole
from app.schemas.contacts import (
    ContactOut,
    ContactPage,
    ContactPatch,
    ImportMappingIn,
    ImportOut,
    OptOutIn,
    SuppressionIn,
    SuppressionOut,
    SuppressionPage,
)
from app.services.audit import log_action
from app.services.contacts import (
    ImportMapping,
    add_suppression,
    find_suppression,
    import_contacts,
    missing_columns,
    opt_out,
)
from app.services.csv_import import MAX_BYTES, CsvError, read_csv
from app.services.phone import InvalidPhone, normalize_phone

router = APIRouter(tags=["contacts"])

_SUPPRESSED = exists().where(Suppression.phone_e164 == Contact.phone_e164)
PageQuery = Annotated[int, Query(ge=1)]
PageSizeQuery = Annotated[int, Query(ge=1, le=100)]


def _contact_out(contact: Contact, suppressed: bool) -> ContactOut:
    return ContactOut.model_validate(contact).model_copy(update={"suppressed": suppressed})


async def _get_contact(session: SessionDep, contact_id: int) -> Contact:
    contact = await session.get(Contact, contact_id)
    if contact is None:
        raise AppError("contact_not_found", "Contato não encontrado.", status_code=404)
    return contact


# ---------------- importação ----------------


@router.post("/contacts/import", response_model=ImportOut)
async def import_csv(
    user: AnalystUser,
    session: SessionDep,
    file: Annotated[
        UploadFile, File(description="CSV (, ; ou TAB; UTF-8 ou Latin-1; até 5 MB / 20.000 linhas)")
    ],
    mapping: Annotated[
        str, Form(description='JSON: {"phone_col", "name_col"?, "opt_in_col"?, "attribute_cols"?}')
    ],
) -> ImportOut:
    try:
        mapping_in = ImportMappingIn.model_validate(json.loads(mapping))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise AppError(
            "invalid_mapping", "O mapeamento de colunas não é um JSON válido.", status_code=422
        ) from exc

    data = await file.read(MAX_BYTES + 1)
    try:
        table = read_csv(data)
    except CsvError as exc:
        raise AppError("invalid_csv", str(exc), status_code=422) from exc

    mapping_obj = ImportMapping(**mapping_in.model_dump())
    missing = missing_columns(table, mapping_obj)
    if missing:
        raise AppError(
            "unknown_columns",
            f"Coluna(s) não encontrada(s) no arquivo: {', '.join(missing)}.",
            status_code=422,
            details={"columns_in_file": table.headers},
        )

    source = f"import:{(file.filename or 'csv')[:100]}"
    try:
        result = await import_contacts(session, table, mapping_obj, source=source)
        await log_action(
            session,
            user,
            "contacts.import",
            "contact",
            None,
            {
                "file": file.filename,
                "rows": len(table.rows),
                "created": result.created,
                "updated": result.updated,
                "skipped": result.skipped,
                "invalid": len(result.invalid),
                "opt_out_preserved": result.opt_out_preserved,
            },
        )
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return ImportOut.model_validate(
        {**result.__dict__, "encoding": table.encoding, "delimiter": table.delimiter}
    )


# ---------------- contatos ----------------


@router.get("/contacts", response_model=ContactPage)
async def list_contacts(
    _user: CurrentUser,
    session: SessionDep,
    q: str | None = None,
    opt_in_status: OptInStatus | None = None,
    suppressed: bool | None = None,
    page: PageQuery = 1,
    page_size: PageSizeQuery = 50,
) -> ContactPage:
    filters: list[ColumnElement[bool]] = []
    if q and q.strip():
        term = q.strip()
        digits = "".join(ch for ch in term if ch.isdigit())
        conditions: list[ColumnElement[bool]] = [Contact.name.ilike(f"%{term}%")]
        if digits:
            conditions.append(Contact.phone_e164.contains(digits))
        filters.append(or_(*conditions))
    if opt_in_status is not None:
        filters.append(Contact.opt_in_status == opt_in_status)
    if suppressed is not None:
        filters.append(_SUPPRESSED if suppressed else ~_SUPPRESSED)

    total = await session.scalar(select(func.count()).select_from(Contact).where(*filters)) or 0
    rows = await session.execute(
        select(Contact, _SUPPRESSED.label("suppressed"))
        .where(*filters)
        .order_by(Contact.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = [_contact_out(contact, bool(flag)) for contact, flag in rows.all()]
    return ContactPage(items=items, total=total, page=page, page_size=page_size)


@router.get("/contacts/{contact_id}", response_model=ContactOut)
async def get_contact(contact_id: int, _user: CurrentUser, session: SessionDep) -> ContactOut:
    contact = await _get_contact(session, contact_id)
    return _contact_out(contact, await find_suppression(session, contact.phone_e164) is not None)


@router.patch("/contacts/{contact_id}", response_model=ContactOut)
async def patch_contact(
    contact_id: int, body: ContactPatch, user: AnalystUser, session: SessionDep
) -> ContactOut:
    contact = await _get_contact(session, contact_id)
    suppression = await find_suppression(session, contact.phone_e164)
    changes: dict[str, object] = {}

    if body.name is not None and body.name.strip() != (contact.name or ""):
        changes["name"] = body.name.strip()
        contact.name = body.name.strip() or None
    if body.attributes is not None and body.attributes != contact.attributes:
        changes["attributes"] = body.attributes
        contact.attributes = body.attributes
    if body.opt_in is True and contact.opt_in_status is not OptInStatus.OPTED_IN:
        # Reativar quem pediu para sair: só admin, e só depois de remover o número da supressão.
        opted_out = contact.opt_in_status is OptInStatus.OPTED_OUT
        if suppression is not None or (opted_out and user.role is not UserRole.ADMIN):
            raise AppError(
                "contact_opted_out",
                "Este contato pediu para não receber mensagens. Só um admin pode reativá-lo, "
                "depois de remover o número da lista de supressão.",
                status_code=409,
            )
        changes["opt_in"] = {"from": contact.opt_in_status, "to": OptInStatus.OPTED_IN}
        contact.opt_in_status = OptInStatus.OPTED_IN
        contact.opt_in_source = f"manual:{user.email}"[:255]
        contact.opt_in_at = datetime.now(UTC)
    elif body.opt_in is False and contact.opt_in_status is OptInStatus.OPTED_IN:
        changes["opt_in"] = {"from": contact.opt_in_status, "to": OptInStatus.UNKNOWN}
        contact.opt_in_status = OptInStatus.UNKNOWN

    if changes:
        await log_action(session, user, "contact.update", "contact", contact.id, changes)
        await session.commit()
        await session.refresh(contact)
    return _contact_out(contact, suppression is not None)


@router.post("/contacts/{contact_id}/opt-out", response_model=ContactOut)
async def opt_out_contact(
    contact_id: int, user: CurrentUser, session: SessionDep, body: OptOutIn | None = None
) -> ContactOut:
    """Qualquer papel: o operador do inbox registra o pedido do cliente na hora."""
    contact = await _get_contact(session, contact_id)
    await opt_out(session, contact, SuppressionSource.MANUAL, user=user, note=body.note if body else None)
    await session.commit()
    await session.refresh(contact)
    return _contact_out(contact, True)


# ---------------- supressões ----------------


@router.get("/suppressions", response_model=SuppressionPage)
async def list_suppressions(
    _user: CurrentUser,
    session: SessionDep,
    q: str | None = None,
    reason: SuppressionReason | None = None,
    page: PageQuery = 1,
    page_size: PageSizeQuery = 50,
) -> SuppressionPage:
    filters: list[ColumnElement[bool]] = []
    digits = "".join(ch for ch in (q or "") if ch.isdigit())
    if digits:
        filters.append(Suppression.phone_e164.contains(digits))
    if reason is not None:
        filters.append(Suppression.reason == reason)
    total = await session.scalar(select(func.count()).select_from(Suppression).where(*filters)) or 0
    rows = await session.scalars(
        select(Suppression)
        .where(*filters)
        .order_by(Suppression.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return SuppressionPage(
        items=[SuppressionOut.model_validate(s) for s in rows], total=total, page=page, page_size=page_size
    )


@router.post("/suppressions", response_model=SuppressionOut, status_code=status.HTTP_201_CREATED)
async def create_suppression(
    body: SuppressionIn, user: AnalystUser, session: SessionDep, response: Response
) -> SuppressionOut:
    try:
        digits = normalize_phone(body.phone).digits
    except InvalidPhone as exc:
        raise AppError("invalid_phone", f"Telefone inválido: {exc}.", status_code=422) from exc

    contact = (await session.scalars(select(Contact).where(Contact.phone_e164 == digits).limit(1))).first()
    if contact is not None and body.reason in (
        SuppressionReason.OPT_OUT,
        SuppressionReason.MARKETING_OPT_OUT,
    ):
        before = await find_suppression(session, digits)
        suppression = await opt_out(
            session, contact, SuppressionSource.MANUAL, user=user, reason=body.reason, note=body.note
        )
        created = before is None
    else:
        suppression, created = await add_suppression(
            session, digits, reason=body.reason, source=SuppressionSource.MANUAL, note=body.note, user=user
        )
    await session.commit()
    if not created:
        response.status_code = status.HTTP_200_OK  # já estava suprimido: idempotente
    return SuppressionOut.model_validate(suppression)


@router.delete("/suppressions/{suppression_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_suppression(suppression_id: int, admin: AdminUser, session: SessionDep) -> Response:
    """Só admin. Não muda o opt_in_status do contato: reativar é um passo separado e consciente."""
    suppression = await session.get(Suppression, suppression_id)
    if suppression is None:
        raise AppError("suppression_not_found", "Supressão não encontrada.", status_code=404)
    await log_action(
        session,
        admin,
        "suppression.delete",
        "suppression",
        suppression.id,
        {"phone": suppression.phone_e164, "reason": suppression.reason, "source": suppression.source},
    )
    await session.execute(delete(Suppression).where(Suppression.id == suppression_id))
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
