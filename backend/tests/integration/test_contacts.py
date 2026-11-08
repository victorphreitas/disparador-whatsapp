import json
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import AuditLog, Contact, Suppression
from app.models.enums import OptInStatus, SuppressionReason, SuppressionSource, UserRole
from app.services.contacts import (
    add_suppression,
    find_contact_by_wa,
    is_suppressed,
    opt_out,
    upsert_contact,
)
from tests.conftest import MakeUser, auth_headers

PHONE = "5521987654101"
PHONE_WITHOUT_9 = "552187654101"


async def _count(session: AsyncSession, model: Any) -> int:
    return (await session.scalar(select(func.count()).select_from(model))) or 0


async def _contact(session: AsyncSession, digits: str = PHONE) -> Contact:
    rows = await session.scalars(
        select(Contact).where(Contact.phone_e164 == digits).execution_options(populate_existing=True)
    )
    return rows.one()


# ---------------- serviço ----------------


async def test_upsert_creates_and_matches_any_format(db_session: AsyncSession) -> None:
    first = await upsert_contact(
        db_session, "(21) 98765-4101", name="Ana", attributes={"segmento": "academia"}
    )
    assert first.created and first.contact.phone_e164 == PHONE

    for raw in ("+55 21 98765-4101", PHONE_WITHOUT_9, "21 8765-4101"):
        again = await upsert_contact(db_session, raw, attributes={"loja": "Leblon"})
        assert not again.created and again.contact.id == first.contact.id
    await db_session.commit()

    contact = await _contact(db_session)
    assert contact.name == "Ana"  # nome vazio não apaga
    assert contact.attributes == {"segmento": "academia", "loja": "Leblon"}
    assert await _count(db_session, Contact) == 1


async def test_opt_in_and_opt_out_precedence(db_session: AsyncSession) -> None:
    change = await upsert_contact(db_session, PHONE, opt_in=True, source="import:a.csv")
    contact = change.contact
    assert contact.opt_in_status is OptInStatus.OPTED_IN
    assert contact.opt_in_source == "import:a.csv" and contact.opt_in_at is not None

    await opt_out(db_session, contact, SuppressionSource.KEYWORD)
    await db_session.commit()
    reloaded = await _contact(db_session)
    assert reloaded.opt_in_status is OptInStatus.OPTED_OUT and reloaded.opted_out_at is not None

    # Importação com "sim" depois do opt-out: opt-out vence.
    again = await upsert_contact(db_session, PHONE, opt_in=True, source="import:b.csv")
    assert again.opt_out_preserved is True
    assert again.contact.opt_in_status is OptInStatus.OPTED_OUT
    # "não" também não mexe em opted_out.
    assert (
        await upsert_contact(db_session, PHONE, opt_in=False)
    ).contact.opt_in_status is OptInStatus.OPTED_OUT


async def test_opt_in_false_downgrades_to_unknown_never_to_opted_out(db_session: AsyncSession) -> None:
    await upsert_contact(db_session, PHONE, opt_in=True, source="s")
    change = await upsert_contact(db_session, PHONE, opt_in=False)
    assert change.contact.opt_in_status is OptInStatus.UNKNOWN
    assert (await upsert_contact(db_session, PHONE, opt_in=None)).contact.opt_in_status is OptInStatus.UNKNOWN


async def test_find_contact_by_wa(db_session: AsyncSession) -> None:
    contact = (await upsert_contact(db_session, PHONE)).contact
    # sem wa_id gravado: casa pelas variantes (wa_id veio sem o 9º dígito)
    assert (await find_contact_by_wa(db_session, PHONE_WITHOUT_9)) is contact
    assert (await find_contact_by_wa(db_session, PHONE)) is contact
    # wa_id gravado no envio tem prioridade
    other = (await upsert_contact(db_session, "21988887777")).contact
    other.wa_id = "552190001111"
    await db_session.flush()
    assert (await find_contact_by_wa(db_session, "552190001111")) is other
    assert await find_contact_by_wa(db_session, "5511912345678") is None


async def test_opt_out_is_idempotent_and_audited(db_session: AsyncSession) -> None:
    contact = (await upsert_contact(db_session, PHONE)).contact
    first = await opt_out(db_session, contact, SuppressionSource.BUTTON)
    second = await opt_out(db_session, contact, SuppressionSource.KEYWORD)
    await db_session.commit()

    assert first.id == second.id
    assert (first.reason, first.source, first.phone_e164) == ("opt_out", "button", PHONE)
    assert await _count(db_session, Suppression) == 1
    actions = (await db_session.scalars(select(AuditLog.action).order_by(AuditLog.id))).all()
    assert actions == ["suppression.create", "contact.opt_out"]


async def test_is_suppressed_considers_br_variants(db_session: AsyncSession) -> None:
    # Supressão vinda de webhook com wa_id sem o 9º dígito é guardada na forma canônica.
    suppression, created = await add_suppression(
        db_session,
        PHONE_WITHOUT_9,
        reason=SuppressionReason.UNDELIVERABLE,
        source=SuppressionSource.WEBHOOK_ERROR,
    )
    assert created and suppression.phone_e164 == PHONE
    for phone in (PHONE, PHONE_WITHOUT_9, "(21) 98765-4101", "21 8765-4101"):
        assert await is_suppressed(db_session, phone), phone
    assert not await is_suppressed(db_session, "21988887777")

    _same, created_again = await add_suppression(
        db_session, PHONE, reason=SuppressionReason.MANUAL, source=SuppressionSource.MANUAL
    )
    assert created_again is False


# ---------------- importação ----------------


def _upload(content: bytes, mapping: dict[str, Any], filename: str = "contatos.csv") -> dict[str, Any]:
    return {"files": {"file": (filename, content, "text/csv")}, "data": {"mapping": json.dumps(mapping)}}


MAPPING = {
    "phone_col": "telefone",
    "name_col": "nome",
    "opt_in_col": "opt_in",
    "attribute_cols": ["segmento"],
}


async def test_import_latin1_semicolon(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, db_session: AsyncSession
) -> None:
    headers = auth_headers(await make_user(UserRole.ANALYST), test_settings)
    await upsert_contact(db_session, "21966665555", name="Existente")
    await db_session.commit()

    csv_text = (
        "telefone;nome;opt_in;segmento\n"
        "(21) 98765-4101;João Conceição;sim;academia\n"
        "552187654101;João Repetido;sim;academia\n"  # mesmo número sem o 9º dígito → skipped
        "21 6666-5555;Existente Atualizado;sim;\n"  # celular antigo → 9 adicionado → casa com o existente
        "(21) 2555-1234;Loja Fixo;não;varejo\n"  # fixo: aviso, não erro
        "98765-4101;Sem DDD;sim;\n"
        "21 9974-ABCD;Letras;sim;\n"
        "21988887777;Talvez;talvez;\n"
    )
    response = await client.post(
        "/contacts/import", headers=headers, **_upload(csv_text.encode("latin-1"), MAPPING)
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert (body["created"], body["updated"], body["skipped"]) == (2, 1, 1)
    assert (body["encoding"], body["delimiter"]) == ("latin-1", ";")
    assert body["invalid"] == [
        {"row": 6, "phone": "98765-4101", "reason": "falta DDD"},
        {"row": 7, "phone": "21 9974-ABCD", "reason": "telefone inválido"},
        {"row": 8, "phone": "21988887777", "reason": "opt-in inválido: 'talvez'"},
    ]
    assert {w["message"] for w in body["warnings"]} == {
        "fixo sem WhatsApp provável",
        "9º dígito adicionado (celular no formato antigo)",
    }

    joao = await _contact(db_session)
    assert joao.name == "João Conceição"
    assert joao.opt_in_status is OptInStatus.OPTED_IN
    assert joao.opt_in_source == "import:contatos.csv"
    assert joao.attributes == {"segmento": "academia"}
    assert (await _contact(db_session, "5521966665555")).name == "Existente Atualizado"
    assert (await _contact(db_session, "552125551234")).opt_in_status is OptInStatus.UNKNOWN

    audit = (await db_session.scalars(select(AuditLog).where(AuditLog.action == "contacts.import"))).one()
    assert audit.data["created"] == 2 and audit.data["invalid"] == 3


async def test_import_keeps_opt_out(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, db_session: AsyncSession
) -> None:
    contact = (await upsert_contact(db_session, PHONE)).contact
    await opt_out(db_session, contact, SuppressionSource.KEYWORD)
    await db_session.commit()

    headers = auth_headers(await make_user(UserRole.ANALYST), test_settings)
    csv_bytes = b"telefone,opt_in\n21987654101,sim\n"
    body = (
        await client.post(
            "/contacts/import",
            headers=headers,
            **_upload(csv_bytes, {"phone_col": "telefone", "opt_in_col": "opt_in"}),
        )
    ).json()
    assert body["updated"] == 1 and body["opt_out_preserved"] == 1
    assert (await _contact(db_session)).opt_in_status is OptInStatus.OPTED_OUT


@pytest.mark.parametrize("order", ["sim_then_nao", "nao_then_sim"])
async def test_import_duplicate_rows_most_restrictive_opt_in_wins(
    order: str,
    client: AsyncClient,
    make_user: MakeUser,
    test_settings: Settings,
    db_session: AsyncSession,
) -> None:
    opted_out = (await upsert_contact(db_session, PHONE)).contact
    await opt_out(db_session, opted_out, SuppressionSource.KEYWORD)
    await upsert_contact(db_session, "21966665555", opt_in=True, source="import:antigo.csv")
    await db_session.commit()

    # Cada par usa as duas variantes BR (com e sem o 9º dígito) do mesmo contato.
    pairs = [
        ("21987654101", "552187654101"),  # já opted_out
        ("5521966665555", "2166665555"),  # já opted_in
        ("21988887777", "552188887777"),  # novo
    ]
    lines = ["telefone;opt_in"]
    for first, second in pairs:
        values = ("sim", "não") if order == "sim_then_nao" else ("não", "sim")
        lines += [f"{first};{values[0]}", f"{second};{values[1]}"]
    # Linha vazia não revoga o "sim" explícito, em qualquer ordem.
    empty_pair = ["21977776666;sim", "552177776666;"]
    lines += empty_pair if order == "sim_then_nao" else empty_pair[::-1]

    csv_bytes = ("\n".join(lines) + "\n").encode("latin-1")
    headers = auth_headers(await make_user(UserRole.ANALYST), test_settings)
    response = await client.post(
        "/contacts/import",
        headers=headers,
        **_upload(csv_bytes, {"phone_col": "telefone", "opt_in_col": "opt_in"}),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["created"], body["updated"], body["skipped"]) == (2, 2, 4)
    assert body["opt_out_preserved"] == 0  # o "não" venceu: nenhum opt-in chegou a ser aplicado
    assert body["invalid"] == []

    persisted = await _contact(db_session)
    assert persisted.opt_in_status is OptInStatus.OPTED_OUT  # opted_out persistido nunca é revertido
    assert await is_suppressed(db_session, PHONE)
    assert (await _contact(db_session, "5521966665555")).opt_in_status is OptInStatus.UNKNOWN
    assert (await _contact(db_session, "5521988887777")).opt_in_status is OptInStatus.UNKNOWN
    assert (await _contact(db_session, "5521977776666")).opt_in_status is OptInStatus.OPTED_IN
    assert await _count(db_session, Contact) == 4


async def test_import_errors_and_permissions(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings
) -> None:
    operator = await make_user(UserRole.OPERATOR)
    csv_bytes = b"telefone\n21987654101\n"
    forbidden = await client.post(
        "/contacts/import",
        headers=auth_headers(operator, test_settings),
        **_upload(csv_bytes, {"phone_col": "telefone"}),
    )
    assert forbidden.status_code == 403

    headers = auth_headers(await make_user(UserRole.ANALYST), test_settings)
    unknown = await client.post(
        "/contacts/import", headers=headers, **_upload(csv_bytes, {"phone_col": "celular"})
    )
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "unknown_columns"
    assert unknown.json()["error"]["details"] == {"columns_in_file": ["telefone"]}

    bad_mapping = await client.post(
        "/contacts/import",
        headers=headers,
        files={"file": ("a.csv", csv_bytes, "text/csv")},
        data={"mapping": "{x"},
    )
    assert bad_mapping.json()["error"]["code"] == "invalid_mapping"

    empty = await client.post("/contacts/import", headers=headers, **_upload(b"", {"phone_col": "telefone"}))
    assert empty.json()["error"]["code"] == "invalid_csv"


# ---------------- listagem, detalhe, edição, opt-out ----------------


async def test_list_filters_and_detail(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, db_session: AsyncSession
) -> None:
    ana = (await upsert_contact(db_session, PHONE, name="Ana Souza", opt_in=True, source="s")).contact
    await upsert_contact(db_session, "21988887777", name="Bruno")
    await opt_out(
        db_session,
        (await upsert_contact(db_session, "21977776666", name="Carla")).contact,
        SuppressionSource.BUTTON,
    )
    await db_session.commit()
    headers = auth_headers(await make_user(UserRole.OPERATOR), test_settings)

    async def names(**params: Any) -> list[str]:
        body = (await client.get("/contacts", headers=headers, params=params)).json()
        return sorted(item["name"] for item in body["items"])

    assert await names() == ["Ana Souza", "Bruno", "Carla"]
    assert await names(q="souza") == ["Ana Souza"]
    assert await names(q="(21) 98888") == ["Bruno"]
    assert await names(opt_in_status="opted_in") == ["Ana Souza"]
    assert await names(suppressed="true") == ["Carla"]
    assert await names(suppressed="false") == ["Ana Souza", "Bruno"]

    page = (await client.get("/contacts", headers=headers, params={"page": 2, "page_size": 2})).json()
    assert (page["total"], page["page"], len(page["items"])) == (3, 2, 1)
    assert (await client.get("/contacts", headers=headers, params={"page_size": 500})).status_code == 422

    detail = (await client.get(f"/contacts/{ana.id}", headers=headers)).json()
    assert detail["phone_e164"] == PHONE and detail["suppressed"] is False
    assert (await client.get("/contacts/999999", headers=headers)).status_code == 404


async def test_patch_contact(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, db_session: AsyncSession
) -> None:
    contact = (await upsert_contact(db_session, PHONE, name="Ana")).contact
    await db_session.commit()
    analyst = await make_user(UserRole.ANALYST)
    headers = auth_headers(analyst, test_settings)

    operator_headers = auth_headers(await make_user(UserRole.OPERATOR), test_settings)
    assert (
        await client.patch(f"/contacts/{contact.id}", headers=operator_headers, json={"name": "X"})
    ).status_code == 403

    body = (
        await client.patch(
            f"/contacts/{contact.id}",
            headers=headers,
            json={"name": "Ana Souza", "attributes": {"vip": True}, "opt_in": True},
        )
    ).json()
    assert body["name"] == "Ana Souza" and body["attributes"] == {"vip": True}
    assert body["opt_in_status"] == "opted_in"
    assert body["opt_in_source"] == f"manual:{analyst.email}"
    log = (await db_session.scalars(select(AuditLog).where(AuditLog.action == "contact.update"))).one()
    assert log.user_id == analyst.id and log.data["opt_in"]["to"] == "opted_in"


async def test_opted_out_contact_cannot_be_reactivated_while_suppressed(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, db_session: AsyncSession
) -> None:
    contact = (await upsert_contact(db_session, PHONE)).contact
    suppression = await opt_out(db_session, contact, SuppressionSource.KEYWORD)
    await db_session.commit()
    analyst_headers = auth_headers(await make_user(UserRole.ANALYST), test_settings)
    admin_headers = auth_headers(await make_user(UserRole.ADMIN), test_settings)

    for headers in (analyst_headers, admin_headers):
        response = await client.patch(f"/contacts/{contact.id}", headers=headers, json={"opt_in": True})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "contact_opted_out"

    # Admin remove a supressão; o contato continua opted_out até uma reativação explícita (só admin).
    assert (await client.delete(f"/suppressions/{suppression.id}", headers=admin_headers)).status_code == 204
    assert (await _contact(db_session)).opt_in_status is OptInStatus.OPTED_OUT
    assert (
        await client.patch(f"/contacts/{contact.id}", headers=analyst_headers, json={"opt_in": True})
    ).status_code == 409
    reactivated = await client.patch(f"/contacts/{contact.id}", headers=admin_headers, json={"opt_in": True})
    assert reactivated.status_code == 200 and reactivated.json()["opt_in_status"] == "opted_in"


async def test_opt_out_route_any_role(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, db_session: AsyncSession
) -> None:
    contact = (await upsert_contact(db_session, PHONE, opt_in=True, source="s")).contact
    await db_session.commit()
    operator = await make_user(UserRole.OPERATOR)
    response = await client.post(
        f"/contacts/{contact.id}/opt-out",
        headers=auth_headers(operator, test_settings),
        json={"note": "pediu no inbox"},
    )
    assert response.status_code == 200
    assert response.json()["opt_in_status"] == "opted_out" and response.json()["suppressed"] is True
    suppression = (await db_session.scalars(select(Suppression))).one()
    assert (suppression.source, suppression.note) == ("manual", "pediu no inbox")
    log = (await db_session.scalars(select(AuditLog).where(AuditLog.action == "contact.opt_out"))).one()
    assert log.user_id == operator.id


# ---------------- supressões ----------------


async def test_suppressions_crud(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, db_session: AsyncSession
) -> None:
    contact = (await upsert_contact(db_session, PHONE, opt_in=True, source="s")).contact
    await db_session.commit()
    analyst_headers = auth_headers(await make_user(UserRole.ANALYST), test_settings)
    admin = await make_user(UserRole.ADMIN)
    admin_headers = auth_headers(admin, test_settings)
    operator_headers = auth_headers(await make_user(UserRole.OPERATOR), test_settings)

    assert (
        await client.post("/suppressions", headers=operator_headers, json={"phone": "21988887777"})
    ).status_code == 403

    manual = await client.post(
        "/suppressions", headers=analyst_headers, json={"phone": "(21) 98888-7777", "note": "pediu"}
    )
    assert manual.status_code == 201
    assert (manual.json()["phone_e164"], manual.json()["reason"], manual.json()["source"]) == (
        "5521988887777",
        "manual",
        "manual",
    )
    again = await client.post("/suppressions", headers=analyst_headers, json={"phone": "21 8888-7777"})
    assert again.status_code == 200 and again.json()["id"] == manual.json()["id"]  # variante: idempotente

    # opt_out de um contato conhecido também marca o contato como opted_out
    opted = await client.post(
        "/suppressions", headers=analyst_headers, json={"phone": PHONE, "reason": "opt_out"}
    )
    assert opted.status_code == 201
    assert (await _contact(db_session)).opt_in_status is OptInStatus.OPTED_OUT
    assert contact.id

    invalid = await client.post("/suppressions", headers=analyst_headers, json={"phone": "abc"})
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "invalid_phone"

    listed = (await client.get("/suppressions", headers=operator_headers)).json()
    assert listed["total"] == 2
    assert (await client.get("/suppressions", headers=operator_headers, params={"q": "98888"})).json()[
        "total"
    ] == 1
    assert (await client.get("/suppressions", headers=operator_headers, params={"reason": "opt_out"})).json()[
        "total"
    ] == 1

    suppression_id = manual.json()["id"]
    assert (
        await client.delete(f"/suppressions/{suppression_id}", headers=analyst_headers)
    ).status_code == 403
    assert (await client.delete(f"/suppressions/{suppression_id}", headers=admin_headers)).status_code == 204
    assert (await client.delete(f"/suppressions/{suppression_id}", headers=admin_headers)).status_code == 404
    log = (await db_session.scalars(select(AuditLog).where(AuditLog.action == "suppression.delete"))).one()
    assert log.user_id == admin.id and log.data["phone"] == "5521988887777"
    assert not await is_suppressed(db_session, "21988887777")
