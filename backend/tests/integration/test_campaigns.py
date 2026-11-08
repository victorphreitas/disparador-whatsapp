import asyncio
import json
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.api.routes import campaigns as campaign_routes
from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.core.errors import AppError
from app.models import AuditLog, Campaign, CampaignRecipient, Contact, Suppression, Template, User
from app.models.enums import (
    CampaignStatus,
    OptInStatus,
    ParameterFormat,
    Provider,
    RecipientStatus,
    SuppressionReason,
    SuppressionSource,
    TemplateCategory,
    TemplateStatus,
    UserRole,
)
from app.providers.mock import MOCK_TEMPLATES, MockProvider
from app.providers.types import ProviderTemplate
from app.schemas.campaigns import SEND_CONFIG_FIELDS, RecipientMappingIn
from app.services import campaigns as campaign_service
from app.services.campaign_recipients import import_recipients
from app.services.contacts import add_suppression, upsert_contact
from app.services.csv_import import read_csv
from app.services.messaging_limit import used_last_24h
from app.services.templates import sync_templates, template_fingerprint, validate_params
from app.workers.scheduler import Scheduler
from app.workers.sender import Sender
from tests.conftest import MakeUser, auth_headers

EXTRA_TEMPLATES = [
    ProviderTemplate(
        name="aviso_pedido",
        language="pt_BR",
        category=TemplateCategory.UTILITY,
        status=TemplateStatus.APPROVED,
        parameter_format=ParameterFormat.NAMED,
        components=[
            {"type": "HEADER", "format": "TEXT", "text": "Pedido {{pedido}}"},
            {"type": "BODY", "text": "Olá {{nome}}, seu pedido chega {{data}}."},
        ],
    ),
    ProviderTemplate(
        name="codigo_acesso",
        language="pt_BR",
        category=TemplateCategory.AUTHENTICATION,
        status=TemplateStatus.APPROVED,
        parameter_format=ParameterFormat.POSITIONAL,
        components=[{"type": "BODY", "text": "Seu código de acesso é {{1}}."}],
    ),
    ProviderTemplate(
        name="promo_pendente",
        language="pt_BR",
        category=TemplateCategory.MARKETING,
        status=TemplateStatus.PENDING,
        parameter_format=ParameterFormat.POSITIONAL,
        components=[{"type": "BODY", "text": "Oi {{1}}"}],
    ),
]


class _Source:
    name = "mock"

    def __init__(self, replace: dict[str, dict[str, Any]] | None = None) -> None:
        # replace: {nome: campos alterados} — simula o template editado no WhatsApp Manager.
        self.replace = replace or {}

    async def list_templates(self) -> list[ProviderTemplate]:
        return [
            t.model_copy(update=self.replace.get(t.name, {})) for t in [*MOCK_TEMPLATES, *EXTRA_TEMPLATES]
        ]


@pytest.fixture
def settings(test_settings: Settings, app: FastAPI) -> Settings:
    """Preços e limites fixos (o teste não depende do .env) e provedor mock."""
    custom = test_settings.model_copy(
        update={
            "wa_provider": "mock",
            "price_marketing_usd": Decimal("0.0625"),
            "price_utility_usd": Decimal("0.0068"),
            "expected_delivery_rate": Decimal("0.79"),
            "usd_brl_rate": Decimal("5.30"),
            "messaging_limit_24h": 250,
            "marketing_frequency_cap_days": 7,
        }
    )
    app.state.settings = custom
    return custom


@pytest.fixture
async def templates(db_session: AsyncSession) -> dict[str, Template]:
    await sync_templates(db_session, _Source())
    await db_session.commit()
    return {t.name: t for t in await db_session.scalars(select(Template))}


@pytest.fixture
async def analyst(make_user: MakeUser) -> User:
    return await make_user(UserRole.ANALYST)


@pytest.fixture
def headers(analyst: User, settings: Settings) -> dict[str, str]:
    return auth_headers(analyst, settings)


HEADER = "telefone;nome;opt_in;template;idioma;var1;var2;var3;imagem_url;segmento"
MAPPING: dict[str, Any] = {
    "phone_col": "telefone",
    "name_col": "nome",
    "opt_in_col": "opt_in",
    "template": {"mode": "column", "column": "template", "language_column": "idioma"},
    "params": {"mode": "positional", "columns": ["var1", "var2", "var3"]},
    "header_media_col": "imagem_url",
    "attribute_cols": ["segmento"],
}


def _with_key(headers: dict[str, str]) -> dict[str, str]:
    """Cada criação é uma intenção nova; as repetições estão em test_campaign_idempotency.py."""
    return {**headers, "Idempotency-Key": str(uuid4())}


async def _create(client: AsyncClient, headers: dict[str, str], **body: Any) -> int:
    response = await client.post("/campaigns", headers=_with_key(headers), json={"name": "Teste", **body})
    assert response.status_code == 201, response.text
    return int(response.json()["id"])


async def _upload(
    client: AsyncClient,
    headers: dict[str, str],
    campaign_id: int,
    lines: list[str],
    mapping: dict[str, Any] | None = None,
    header: str = HEADER,
    replace: bool = False,
) -> Response:
    content = ("\n".join([header, *lines]) + "\n").encode("latin-1")
    return await client.post(
        f"/campaigns/{campaign_id}/recipients",
        headers=headers,
        files={"file": ("campanha.csv", content, "text/csv")},
        data={"mapping": json.dumps(mapping or MAPPING), "replace": str(replace).lower()},
    )


async def _recipients(session: AsyncSession, campaign_id: int) -> list[CampaignRecipient]:
    rows = await session.scalars(
        select(CampaignRecipient)
        .where(CampaignRecipient.campaign_id == campaign_id)
        .order_by(CampaignRecipient.row_number)
        .execution_options(populate_existing=True)
    )
    return list(rows)


async def _sent_elsewhere(
    session: AsyncSession, user: User, template: Template, contact: Contact, sent_at: datetime
) -> None:
    other = Campaign(
        name="Antiga", wa_provider=Provider.MOCK, created_by=user.id, status=CampaignStatus.COMPLETED
    )
    session.add(other)
    await session.flush()
    session.add(
        CampaignRecipient(
            campaign_id=other.id,
            contact_id=contact.id,
            template_id=template.id,
            status=RecipientStatus.DELIVERED,
            sent_at=sent_at,
        )
    )
    await session.commit()


VALID_ROW = "21987654101;Ana;sim;oferta_produto;;Ana;JBL Flip;sexta;;academia"


# ---------------- CRUD e permissões ----------------


async def test_create_list_get_patch_and_permissions(
    client: AsyncClient, make_user: MakeUser, settings: Settings, headers: dict[str, str]
) -> None:
    created = await client.post(
        "/campaigns",
        headers=_with_key(headers),
        json={
            "name": "Fotos Bodytech",
            "rate_per_second": "1.5",
            "send_window_start": "10:00",
            "send_window_end": "18:00",
            "budget_cap_usd": "20",
            "button_outcomes": {"0": "photos", "1": "rejection", "2": "opt_out"},
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "draft" and body["wa_provider"] == "mock" and body["counts"] == {}
    assert body["button_outcomes"] == {"0": "photos", "1": "rejection", "2": "opt_out"}

    operator = auth_headers(await make_user(UserRole.OPERATOR), settings)
    assert (await client.post("/campaigns", headers=operator, json={"name": "x"})).status_code == 403
    listing = await client.get("/campaigns", headers=operator)
    assert listing.status_code == 200 and listing.json()["total"] == 1
    assert (await client.get(f"/campaigns/{body['id']}", headers=operator)).json()["name"] == "Fotos Bodytech"
    assert (
        await client.patch(f"/campaigns/{body['id']}", headers=operator, json={"name": "y"})
    ).status_code == 403

    patched = await client.patch(
        f"/campaigns/{body['id']}",
        headers=headers,
        json={"name": "Fotos v2", "budget_cap_usd": None, "expected_config_version": 0},
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "Fotos v2" and patched.json()["budget_cap_usd"] is None
    assert (await client.get("/campaigns/999", headers=headers)).json()["error"][
        "code"
    ] == "campaign_not_found"


@pytest.mark.parametrize(
    "body",
    [
        {"name": "x", "send_window_start": "10:00"},
        {"name": "x", "send_window_start": "18:00", "send_window_end": "10:00"},
        {"name": "x", "button_outcomes": {"a": "interest"}},
        {"name": "x", "button_outcomes": {"0": "talvez"}},
        {"name": "x", "rate_per_second": 0},
        {"name": ""},
    ],
)
async def test_create_validation(client: AsyncClient, headers: dict[str, str], body: dict[str, Any]) -> None:
    response = await client.post("/campaigns", headers=_with_key(headers), json=body)
    assert response.status_code == 422
    assert all(error["loc"][0] == "body" for error in response.json()["error"]["details"])


# ---------------- validação de destinatários ----------------


async def test_every_validation_rule(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    analyst: User,
    templates: dict[str, Template],
) -> None:
    suppressed = await upsert_contact(db_session, "21911112222", opt_in=True, source="s")
    await add_suppression(
        db_session,
        suppressed.contact.phone_e164,
        reason=SuppressionReason.MANUAL,
        source=SuppressionSource.MANUAL,
    )
    recent = (await upsert_contact(db_session, "21933334444", opt_in=True, source="s")).contact
    old = (await upsert_contact(db_session, "21955556666", opt_in=True, source="s")).contact
    await db_session.commit()
    now = datetime.now(UTC)
    await _sent_elsewhere(db_session, analyst, templates["oferta_produto"], recent, now - timedelta(days=2))
    await _sent_elsewhere(db_session, analyst, templates["oferta_produto"], old, now - timedelta(days=10))

    campaign_id = await _create(client, headers)
    lines = [
        VALID_ROW,  # 2 válida
        "8765-4101;Sem DDD;sim;oferta_produto;;a;b;c;;",  # 3
        "21988887777;Bia;não;oferta_produto;;a;b;c;;",  # 4
        "21911112222;Supr;sim;oferta_produto;;a;b;c;;",  # 5
        "552187654101;Ana de novo;sim;oferta_produto;;a;b;c;;",  # 6 mesma Ana sem o 9
        "21977776666;Caio;sim;nao_existe;;a;b;c;;",  # 7
        "21966665555;Duda;sim;promo_pendente;;Duda;;;;",  # 8
        "21944443333;Edu;sim;reativacao_cliente;;Edu;sobrando;;;",  # 9
        "21922223333;Fê;sim;oferta_produto;;Fê;;sexta;;",  # 10
        "21933334444;Gil;sim;oferta_produto;;Gil;b;c;;",  # 11
        "21955556666;Hugo;sim;oferta_produto;;Hugo;b;c;;",  # 12 válida (envio antigo)
        "21912340000;Iara;sim;convite_evento_fotos;;Iara;Bodytech;sábado;;",  # 13
        # 14 válida, com aviso (4 espaços seguidos)
        '21912341111;Juca;sim;convite_evento_fotos;;Juca;"Body    tech";sábado;https://exemplo.com/j.jpg;',
        "21912342222;Lia;sim;reativacao_cliente;;Lia;;;;",  # 15 válida: var2/var3 vazias são ignoradas
    ]
    response = await _upload(client, headers, campaign_id, lines)
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["total"], body["valid"], body["skipped"]) == (14, 4, 10)
    assert body["by_reason"] == {
        "INVALID_PHONE": 1,
        "NO_OPT_IN": 1,
        "SUPPRESSED": 1,
        "DUPLICATE_IN_CAMPAIGN": 1,
        "TEMPLATE_NOT_FOUND": 1,
        "TEMPLATE_NOT_APPROVED": 1,
        "PARAM_COUNT_MISMATCH": 1,
        "PARAM_EMPTY": 1,
        "FREQUENCY_CAP": 1,
        "HEADER_MEDIA_MISSING": 1,
        "PARAM_SANITIZED": 1,
    }
    codes_by_row = {item["row"]: [e["code"] for e in item["errors"]] for item in body["sample_invalid"]}
    assert codes_by_row == {
        3: ["INVALID_PHONE"],
        4: ["NO_OPT_IN"],
        5: ["SUPPRESSED"],
        6: ["DUPLICATE_IN_CAMPAIGN"],
        7: ["TEMPLATE_NOT_FOUND"],
        8: ["TEMPLATE_NOT_APPROVED"],
        9: ["PARAM_COUNT_MISMATCH"],
        10: ["PARAM_EMPTY"],
        11: ["FREQUENCY_CAP"],
        13: ["HEADER_MEDIA_MISSING"],
    }

    recipients = await _recipients(db_session, campaign_id)
    assert len(recipients) == 14  # a duplicada vira linha de relatório, sem contato
    by_row = {r.row_number: r for r in recipients}
    duplicate = by_row[6]
    assert (duplicate.contact_id, duplicate.template_id, duplicate.raw_phone) == (None, None, "552187654101")
    assert duplicate.status is RecipientStatus.SKIPPED
    assert {row for row, r in by_row.items() if r.status is RecipientStatus.DRAFT} == {2, 12, 14, 15}
    invalid_phone = by_row[3]
    assert invalid_phone.contact_id is None and invalid_phone.raw_phone == "8765-4101"
    assert by_row[7].template_id is None and by_row[7].contact_id is not None
    assert by_row[2].params == ["Ana", "JBL Flip", "sexta"]
    juca = by_row[14]
    assert juca.params == ["Juca", "Body tech", "sábado"]
    assert juca.header_media_url == "https://exemplo.com/j.jpg"
    assert (
        juca.validation_errors[0]["code"] == "PARAM_SANITIZED"
        and juca.validation_errors[0]["level"] == "warning"
    )
    assert by_row[15].params == ["Lia"]

    # Contrato: toda linha válida também passa na validação do B05 (logo, no payload builder do B04).
    by_id = {t.id: t for t in templates.values()}
    for recipient in recipients:
        if recipient.status is RecipientStatus.DRAFT:
            assert recipient.template_id is not None
            assert (
                validate_params(by_id[recipient.template_id], recipient.params, recipient.header_media_url)
                == []
            )

    # O contato do CSV foi criado/atualizado pelo B06 (atributos, opt-in).
    ana = (await db_session.scalars(select(Contact).where(Contact.phone_e164 == "5521987654101"))).one()
    assert ana.attributes == {"segmento": "academia"} and ana.opt_in_status is OptInStatus.OPTED_IN


async def test_upload_is_idempotent_and_updates_draft_or_skipped_rows(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    lines = [
        VALID_ROW,
        "8765-4101;Sem DDD;sim;oferta_produto;;a;b;c;;",
        "21988887777;Bia;;oferta_produto;;a;b;c;;",
    ]
    first = (await _upload(client, headers, campaign_id, lines)).json()
    ids = [r.id for r in await _recipients(db_session, campaign_id)]
    second = (await _upload(client, headers, campaign_id, lines)).json()
    assert first == second
    assert [r.id for r in await _recipients(db_session, campaign_id)] == ids

    # Corrigido no Arede: Bia agora com opt-in → a mesma linha passa a draft.
    lines[2] = "21988887777;Bia;sim;oferta_produto;;Bia;b;c;;"
    third = (await _upload(client, headers, campaign_id, lines)).json()
    assert (third["valid"], third["skipped"]) == (2, 1)
    recipients = await _recipients(db_session, campaign_id)
    assert [r.id for r in recipients] == ids
    assert recipients[2].status is RecipientStatus.DRAFT and recipients[2].params == ["Bia", "b", "c"]


async def test_named_template_with_fixed_mapping_and_header_text(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    await upsert_contact(db_session, "21987654101", opt_in=True, source="s")
    await db_session.commit()
    campaign_id = await _create(client, headers)
    mapping = {
        "phone_col": "telefone",
        "template": {"mode": "fixed", "template_id": templates["aviso_pedido"].id},
        "params": {"mode": "named", "map": {"nome": "nome"}},
        "fixed_params": {"data": "amanhã"},
        "header_media_col": "pedido",
    }
    body = (
        await _upload(
            client, headers, campaign_id, ["21987654101;Ana;123"], mapping, header="telefone;nome;pedido"
        )
    ).json()
    assert body["valid"] == 1, body
    (recipient,) = await _recipients(db_session, campaign_id)
    assert recipient.params == {"nome": "Ana", "data": "amanhã"} and recipient.header_media_url == "123"

    preview = (await client.get(f"/campaigns/{campaign_id}/preview?index=0", headers=headers)).json()
    assert preview["preview"]["header"] == {"type": "TEXT", "value": "Pedido 123"}
    assert preview["preview"]["body"] == "Olá Ana, seu pedido chega amanhã."

    # Mapping posicional num template nomeado.
    wrong = {**mapping, "params": {"mode": "positional", "columns": ["nome"]}}
    body = (
        await _upload(
            client, headers, campaign_id, ["21987654101;Ana;123"], wrong, header="telefone;nome;pedido"
        )
    ).json()
    assert body["by_reason"] == {"PARAM_COUNT_MISMATCH": 1}


async def test_upload_errors(
    client: AsyncClient,
    make_user: MakeUser,
    settings: Settings,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    missing_template = {**MAPPING, "template": {"mode": "fixed", "template_id": 999_999}}
    response = await _upload(client, headers, campaign_id, [VALID_ROW], missing_template)
    assert response.status_code == 422 and response.json()["error"]["code"] == "template_not_found"

    unknown = {**MAPPING, "attribute_cols": ["cidade"]}
    response = await _upload(client, headers, campaign_id, [VALID_ROW], unknown)
    assert response.json()["error"]["code"] == "unknown_columns"

    bad = {**MAPPING, "template": {"mode": "magic"}}
    assert (await _upload(client, headers, campaign_id, [VALID_ROW], bad)).json()["error"][
        "code"
    ] == "invalid_mapping"

    operator = auth_headers(await make_user(UserRole.OPERATOR), settings)
    assert (await _upload(client, operator, campaign_id, [VALID_ROW])).status_code == 403


async def test_list_export_and_preview(
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(
        client,
        headers,
        campaign_id,
        [
            VALID_ROW,
            "8765-4101;Sem DDD;sim;oferta_produto;;a;b;c;;",
            "21977776666;Caio;sim;nao_existe;;a;b;c;;",
        ],
    )

    listing = (
        await client.get(f"/campaigns/{campaign_id}/recipients?status=skipped", headers=headers)
    ).json()
    assert listing["total"] == 2
    found = (await client.get(f"/campaigns/{campaign_id}/recipients?q=Caio", headers=headers)).json()
    assert [item["contact"]["name"] for item in found["items"]] == ["Caio"]
    by_raw = (await client.get(f"/campaigns/{campaign_id}/recipients?q=8765-4101", headers=headers)).json()
    assert {item["raw_phone"] for item in by_raw["items"]} >= {"8765-4101"}

    export = await client.get(f"/campaigns/{campaign_id}/recipients/export.csv", headers=headers)
    assert export.status_code == 200 and export.headers["content-type"].startswith("text/csv")
    text = export.content.decode("utf-8")
    assert text.startswith("﻿linha;telefone;nome;codigos;motivos\r\n")
    rows = text.strip().split("\r\n")[1:]
    assert rows == [
        "3;8765-4101;;INVALID_PHONE;Telefone inválido: falta DDD.",
        "4;21977776666;Caio;TEMPLATE_NOT_FOUND;Template 'nao_existe' (pt_BR) não encontrado.",
    ]

    preview = (await client.get(f"/campaigns/{campaign_id}/preview?index=0", headers=headers)).json()
    assert preview["contact"]["name"] == "Ana" and preview["template_name"] == "oferta_produto"
    assert preview["preview"]["body"].startswith("Ana, chegou JBL Flip na Cluster")
    again = await client.get(
        f"/campaigns/{campaign_id}/preview?recipient_id={preview['recipient_id']}", headers=headers
    )
    assert again.json() == preview
    assert (await client.get(f"/campaigns/{campaign_id}/preview?index=5", headers=headers)).status_code == 404
    skipped_id = listing["items"][0]["id"]
    no_template = await client.get(
        f"/campaigns/{campaign_id}/preview?recipient_id={skipped_id}", headers=headers
    )
    assert no_template.json()["error"]["code"] == "preview_unavailable"


# ---------------- estimativa ----------------


async def test_estimate_matches_manual_calculation(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    analyst: User,
    templates: dict[str, Template],
) -> None:
    other = (await upsert_contact(db_session, "21900001111", opt_in=True, source="s")).contact
    await db_session.commit()
    await _sent_elsewhere(
        db_session, analyst, templates["reativacao_cliente"], other, datetime.now(UTC) - timedelta(hours=2)
    )

    campaign_id = await _create(client, headers, budget_cap_usd="0.10")
    await _upload(
        client,
        headers,
        campaign_id,
        [
            VALID_ROW,
            "21955556666;Hugo;sim;oferta_produto;;Hugo;b;c;;",
            "21912342222;Lia;sim;reativacao_cliente;;Lia;;;;",
            "21988887777;Bia;não;oferta_produto;;a;b;c;;",  # inválida: fora da conta
        ],
    )
    estimate = (await client.get(f"/campaigns/{campaign_id}/estimate", headers=headers)).json()
    # 3 marketing × 0,0625 = 0,1875 (máximo); × 0,79 = 0,148125 (esperado); × 5,30 = R$ 0,79.
    assert estimate["valid"] == 3
    assert estimate["by_category"] == {
        "MARKETING": {
            "count": 3,
            "endpoint": "mock",
            "unit_price_usd": "0.062500",
            "cost_usd_expected": "0.148125",
            "cost_usd_max": "0.187500",
        }
    }
    assert estimate["expected_delivered"] == 2  # 3 × 0,79 = 2,37
    assert (estimate["cost_usd_max"], estimate["cost_usd_expected"]) == ("0.187500", "0.148125")
    assert estimate["cost_brl_expected"] == "0.79"
    assert estimate["surcharge_note"] is None
    assert estimate["messaging_limit"] == {
        "limit": 250,
        "used_last_24h": 1,
        "available_now": 249,
        "days_needed": 1,
    }
    assert estimate["budget_cap_usd"] == "0.10" and estimate["budget_ok"] is False


async def test_used_last_24h_counts_distinct_contacts(
    db_session: AsyncSession, analyst: User, templates: dict[str, Template]
) -> None:
    now = datetime.now(UTC)
    contact = (await upsert_contact(db_session, "21900001111")).contact
    another = (await upsert_contact(db_session, "21900002222")).contact
    await db_session.commit()
    oferta = templates["oferta_produto"]
    await _sent_elsewhere(db_session, analyst, oferta, contact, now - timedelta(hours=1))
    await _sent_elsewhere(db_session, analyst, oferta, contact, now - timedelta(hours=3))
    await _sent_elsewhere(db_session, analyst, oferta, another, now - timedelta(hours=25))
    assert await used_last_24h(db_session, now) == 1


# ---------------- início e transições ----------------


async def _audit_transitions(session: AsyncSession, campaign_id: int) -> list[tuple[str, str]]:
    rows = await session.scalars(
        select(AuditLog)
        .where(AuditLog.action == "campaign.transition", AuditLog.entity_id == str(campaign_id))
        .order_by(AuditLog.id)
    )
    return [(row.data["from"], row.data["to"]) for row in rows]


async def test_start_blocked_without_valid_recipients(
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    response = await _start(client, headers, campaign_id)
    assert response.status_code == 422 and response.json()["error"]["code"] == "no_valid_recipients"
    await _upload(client, headers, campaign_id, ["21988887777;Bia;não;oferta_produto;;a;b;c;;"])
    response = await _start(client, headers, campaign_id)
    assert response.json()["error"]["code"] == "no_valid_recipients"


async def test_start_blocked_when_template_is_no_longer_approved(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    oferta = templates["oferta_produto"]
    oferta.status = TemplateStatus.PAUSED
    await db_session.commit()

    response = await _start(client, headers, campaign_id)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "template_not_approved"
    assert "oferta_produto (pt_BR)" in response.json()["error"]["details"]["templates"]
    assert (await db_session.get(Campaign, campaign_id)) is not None
    assert [r.status for r in await _recipients(db_session, campaign_id)] == [RecipientStatus.DRAFT]


async def test_start_blocked_by_budget(
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers, budget_cap_usd="0.05")
    await _upload(client, headers, campaign_id, [VALID_ROW])
    response = await _start(client, headers, campaign_id)
    assert response.status_code == 409 and response.json()["error"]["code"] == "budget_exceeded"
    error = response.json()["error"]
    assert error["message"] == ("O custo máximo estimado (US$ 0,0625) passa do teto da campanha (US$ 0,05).")
    assert Decimal(error["details"]["cost_usd_max"]) == Decimal("0.0625")
    assert Decimal(error["details"]["budget_cap_usd"]) == Decimal("0.05")


async def test_start_now_queues_valid_rows_and_locks_the_draft(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    analyst: User,
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers, budget_cap_usd="1")
    await _upload(client, headers, campaign_id, [VALID_ROW, "8765-4101;Sem DDD;sim;oferta_produto;;a;b;c;;"])
    before = datetime.now(UTC)
    response = await _start(client, headers, campaign_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "running" and body["approved_by"] == analyst.id
    assert body["started_at"] is not None and body["estimated_cost_usd"] == "0.049375"
    assert body["counts"] == {"queued": 1, "skipped": 1}

    valid, skipped = await _recipients(db_session, campaign_id)
    assert valid.status is RecipientStatus.QUEUED and valid.next_attempt_at is not None
    assert valid.next_attempt_at >= before
    assert skipped.status is RecipientStatus.SKIPPED and skipped.next_attempt_at is None
    assert await _audit_transitions(db_session, campaign_id) == [("draft", "running")]

    assert (await client.patch(f"/campaigns/{campaign_id}", headers=headers, json={"name": "x"})).json()[
        "error"
    ]["code"] == "campaign_not_draft"
    assert (await _upload(client, headers, campaign_id, [VALID_ROW])).status_code == 409
    again = await _start(client, headers, campaign_id)
    assert again.json()["error"]["code"] == "campaign_not_draft"


async def test_start_scheduled(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    past = await _start(client, headers, campaign_id, scheduled_at="2020-01-01T09:00:00-03:00")
    assert past.json()["error"]["code"] == "scheduled_in_past"

    when = (datetime.now(UTC) + timedelta(days=1)).replace(microsecond=0)
    response = await _start(client, headers, campaign_id, scheduled_at=when.isoformat())
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "scheduled" and response.json()["started_at"] is None
    (recipient,) = await _recipients(db_session, campaign_id)
    assert recipient.status is RecipientStatus.QUEUED and recipient.next_attempt_at == when


async def test_pause_resume_cancel_and_invalid_transitions(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(
        client, headers, campaign_id, [VALID_ROW, "21955556666;Hugo;sim;oferta_produto;;Hugo;b;c;;"]
    )

    draft_pause = await client.post(f"/campaigns/{campaign_id}/pause", headers=headers)
    assert draft_pause.status_code == 409 and draft_pause.json()["error"]["code"] == "invalid_transition"
    assert "rascunho" in draft_pause.json()["error"]["message"]

    await _start(client, headers, campaign_id)
    assert (await client.post(f"/campaigns/{campaign_id}/resume", headers=headers)).status_code == 409

    paused = await client.post(
        f"/campaigns/{campaign_id}/pause", headers=headers, json={"reason": "qualidade"}
    )
    assert paused.json()["status"] == "paused" and paused.json()["pause_reason"] == "qualidade"
    resumed = await client.post(f"/campaigns/{campaign_id}/resume", headers=headers)
    assert resumed.json()["status"] == "running" and resumed.json()["pause_reason"] is None

    # Um destinatário já saiu; o outro está na fila.
    first, second = await _recipients(db_session, campaign_id)
    first.status = RecipientStatus.SENT
    await db_session.commit()
    cancelled = await client.post(f"/campaigns/{campaign_id}/cancel", headers=headers)
    assert cancelled.json()["status"] == "cancelled" and cancelled.json()["finished_at"] is not None
    first, second = await _recipients(db_session, campaign_id)
    assert (first.status, second.status) == (RecipientStatus.SENT, RecipientStatus.CANCELLED)

    again = await client.post(f"/campaigns/{campaign_id}/cancel", headers=headers)
    assert again.status_code == 409 and again.json()["error"]["code"] == "invalid_transition"
    assert await _audit_transitions(db_session, campaign_id) == [
        ("draft", "running"),
        ("running", "paused"),
        ("paused", "running"),
        ("running", "cancelled"),
    ]


async def _mark(
    session: AsyncSession, recipient: CampaignRecipient, status: RecipientStatus, **fields: Any
) -> None:
    recipient.status = status
    for key, value in fields.items():
        setattr(recipient, key, value)
    await session.commit()


async def test_recipients_expose_progress_and_error_in_portuguese(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW, HUGO_ROW])
    await _start(client, headers, campaign_id)
    first, second = await _recipients(db_session, campaign_id)
    sent_at = datetime(2026, 10, 30, 14, 31, tzinfo=UTC)
    await _mark(db_session, first, RecipientStatus.DELIVERED, attempts=1, sent_at=sent_at)
    await _mark(
        db_session,
        second,
        RecipientStatus.FAILED,
        attempts=2,
        last_error_code=131026,
        last_error_title="Message undeliverable",
    )

    items = (await client.get(f"/campaigns/{campaign_id}/recipients", headers=headers)).json()["items"]

    assert items[0]["attempts"] == 1 and items[0]["error_title_pt"] is None
    assert items[0]["sent_at"].startswith("2026-10-30T14:31")
    assert items[1]["last_error_code"] == 131026
    assert items[1]["error_title_pt"].startswith("Mensagem não entregável")
    assert "bloqueados" in items[1]["error_action_pt"]  # 131026 é bloqueio técnico, não supressão
    assert "consentimento do contato não muda" in items[1]["error_action_pt"]


async def test_failures_are_grouped_by_code_with_portuguese_texts(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW, HUGO_ROW, NEW_PHONE_ROW, REATIVACAO_ROW])
    await _start(client, headers, campaign_id)
    rows = await _recipients(db_session, campaign_id)
    await _mark(db_session, rows[0], RecipientStatus.FAILED, last_error_code=132000)
    await _mark(db_session, rows[1], RecipientStatus.FAILED, last_error_code=132000)
    await _mark(db_session, rows[2], RecipientStatus.FAILED, last_error_title="Falha local")
    # Erro antigo numa linha que deu certo depois não conta como falha.
    await _mark(db_session, rows[3], RecipientStatus.SENT, last_error_code=130429)

    body = (await client.get(f"/campaigns/{campaign_id}/failures", headers=headers)).json()

    assert [(g["code"], g["count"], g["kind"]) for g in body] == [
        (132000, 2, "TEMPLATE_FATAL"),
        (None, 1, "UNKNOWN"),
    ]
    assert body[0]["title_pt"] == "Quantidade de parâmetros diferente do template"
    assert body[1]["title_pt"] == "Falha local"
    assert body[0]["recommended_action_pt"].startswith("Revise o template")


async def test_failures_of_a_missing_campaign_is_404(client: AsyncClient, headers: dict[str, str]) -> None:
    assert (await client.get("/campaigns/999/failures", headers=headers)).status_code == 404


async def test_campaign_exposes_who_approved_and_when(
    client: AsyncClient,
    headers: dict[str, str],
    analyst: User,
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    draft = (await client.get(f"/campaigns/{campaign_id}", headers=headers)).json()
    assert draft["approved_by_name"] is None and draft["approved_at"] is None
    await _upload(client, headers, campaign_id, [VALID_ROW])
    await _start(client, headers, campaign_id)

    await client.post(f"/campaigns/{campaign_id}/pause", headers=headers)
    body = (await client.get(f"/campaigns/{campaign_id}", headers=headers)).json()

    assert body["approved_by_name"] == analyst.name
    assert body["approved_at"] is not None


async def test_report_csv_lists_all_recipients_masked_and_honors_filters(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [HUGO_ROW, BAD_PHONE_ROW])
    await _start(client, headers, campaign_id)
    (hugo, _) = await _recipients(db_session, campaign_id)
    await _mark(
        db_session,
        hugo,
        RecipientStatus.FAILED,
        attempts=1,
        last_error_code=131026,
        sent_at=datetime(2026, 10, 30, 14, 31, tzinfo=UTC),
    )

    response = await client.get(f"/campaigns/{campaign_id}/recipients/report.csv", headers=headers)

    assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
    assert f"campanha_{campaign_id}_destinatarios.csv" in response.headers["content-disposition"]
    lines = response.content.decode("utf-8").strip().split("\r\n")
    assert lines[0].startswith("\ufefflinha;telefone;nome;status;tentativas;codigo_erro;erro;enviada_em")
    assert len(lines) == 3
    first = lines[1].split(";")
    assert first[1] == "5521*****6666" and first[2:6] == ["Hugo", "falhou", "1", "131026"]
    assert first[6].startswith("Mensagem não entregável")
    assert first[7] == "30/10/2026 11:31:00", "horário de São Paulo, não UTC"
    assert "21955556666" not in response.text

    only_failed = await client.get(
        f"/campaigns/{campaign_id}/recipients/report.csv?status=failed", headers=headers
    )
    assert len(only_failed.text.strip().split("\r\n")) == 2


@pytest.mark.parametrize("path", ["export.csv", "report.csv"])
@pytest.mark.parametrize(
    "payload", ["=HYPERLINK(1)", "+1+1", "-1+1", "@SUM(1)"], ids=["igual", "mais", "menos", "arroba"]
)
async def test_csv_exports_neutralize_formulas_from_the_file(
    path: str,
    payload: str,
    client: AsyncClient,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    # Nome com fórmula e sem telefone válido: linha ignorada, presente nos dois exports.
    await _upload(client, headers, campaign_id, [f"{payload};{payload};sim;oferta_produto;;a;b;c;;"])
    await _upload(client, headers, campaign_id, [f"21922221111;{payload};sim;oferta_produto;;a;b;c;;"])

    text = (await client.get(f"/campaigns/{campaign_id}/recipients/{path}", headers=headers)).text

    cells = [cell for line in text.strip().split("\r\n")[1:] for cell in line.split(";")]
    assert not [c for c in cells if c.strip('"').startswith(("=", "+", "-", "@"))], text
    assert any(c.strip('"') == f"'{payload}" for c in cells), text


async def test_cancel_draft_campaign(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str]
) -> None:
    campaign_id = await _create(client, headers)
    response = await client.post(f"/campaigns/{campaign_id}/cancel", headers=headers)
    assert response.status_code == 200 and response.json()["status"] == "cancelled"
    count = await db_session.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.action == "campaign.transition")
    )
    assert count == 1


async def test_example_csv_from_docs(
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    """docs/exemplos/campanha_exemplo.csv: 8 válidas (inclui finais 0000/1111 do mock) e 2 inválidas."""
    content = (Path(__file__).parents[3] / "docs" / "exemplos" / "campanha_exemplo.csv").read_bytes()
    campaign_id = await _create(client, headers)
    response = await client.post(
        f"/campaigns/{campaign_id}/recipients",
        headers=headers,
        files={"file": ("campanha_exemplo.csv", content, "text/csv")},
        data={"mapping": json.dumps(MAPPING)},
    )
    body = response.json()
    assert (body["total"], body["valid"], body["skipped"]) == (10, 8, 2), body
    assert body["by_reason"] == {"INVALID_PHONE": 1, "NO_OPT_IN": 1}
    estimate = (await client.get(f"/campaigns/{campaign_id}/estimate", headers=headers)).json()
    assert estimate["valid"] == 8 and estimate["cost_usd_max"] == "0.500000"


# ---------------- precedência do opt-in do arquivo sobre o cadastro ----------------


def _opt_in_row(value: str, phone: str = "21987654101") -> str:
    return f"{phone};Ana;{value};oferta_produto;;Ana;JBL Flip;sexta;;"


async def _contact(session: AsyncSession, phone: str = "5521987654101") -> Contact | None:
    return (
        await session.scalars(
            select(Contact).where(Contact.phone_e164 == phone).execution_options(populate_existing=True)
        )
    ).one_or_none()


async def _assert_never_queued(client: AsyncClient, headers: dict[str, str], campaign_id: int) -> None:
    start = await _start(client, headers, campaign_id)
    assert start.status_code == 422 and start.json()["error"]["code"] == "no_valid_recipients"


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("talvez", "opt-in inválido: 'talvez'."),  # A
        ("não", "O arquivo informa que este contato não autorizou o envio."),  # B
    ],
)
async def test_refusal_blocks_the_row_and_keeps_the_previous_consent(
    value: str,
    message: str,
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    before = (await upsert_contact(db_session, "21987654101", opt_in=True, source="origem")).contact
    opt_in_at = before.opt_in_at
    await db_session.commit()
    campaign_id = await _create(client, headers)

    body = (await _upload(client, headers, campaign_id, [_opt_in_row(value)])).json()

    assert (body["valid"], body["skipped"], body["by_reason"]) == (0, 1, {"NO_OPT_IN": 1})
    assert body["sample_invalid"][0]["errors"][0]["message"] == message
    (recipient,) = await _recipients(db_session, campaign_id)
    assert recipient.status is RecipientStatus.SKIPPED
    contact = await _contact(db_session)
    assert contact is not None and contact.opt_in_status is OptInStatus.OPTED_IN
    assert (contact.opt_in_source, contact.opt_in_at) == ("origem", opt_in_at)
    await _assert_never_queued(client, headers, campaign_id)


async def test_refused_row_stops_a_draft_from_a_previous_upload(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [_opt_in_row("sim")])

    await _upload(client, headers, campaign_id, [_opt_in_row("talvez")])

    (recipient,) = await _recipients(db_session, campaign_id)
    assert recipient.status is RecipientStatus.SKIPPED
    await _assert_never_queued(client, headers, campaign_id)


@pytest.mark.parametrize("prior", [True, False], ids=["com_opt_in_anterior", "sem_opt_in_anterior"])
async def test_positive_value_makes_the_row_eligible(  # C
    prior: bool,
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    if prior:
        await upsert_contact(db_session, "21987654101", opt_in=True, source="s")
        await db_session.commit()
    campaign_id = await _create(client, headers)

    body = (await _upload(client, headers, campaign_id, [_opt_in_row("sim")])).json()

    assert (body["valid"], body["skipped"]) == (1, 0)
    (recipient,) = await _recipients(db_session, campaign_id)
    assert recipient.status is RecipientStatus.DRAFT


async def test_unknown_value_without_previous_consent_blocks_and_creates_nothing(  # D
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)

    body = (await _upload(client, headers, campaign_id, [_opt_in_row("talvez")])).json()

    assert body["by_reason"] == {"NO_OPT_IN": 1}
    assert await _contact(db_session) is None
    await _assert_never_queued(client, headers, campaign_id)


@pytest.mark.parametrize("prior", [True, False], ids=["com_opt_in_anterior", "sem_opt_in_anterior"])
async def test_unmapped_opt_in_column_keeps_consulting_the_registry(  # E
    prior: bool,
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    await upsert_contact(db_session, "21987654101", opt_in=prior or None, source="s")
    await db_session.commit()
    campaign_id = await _create(client, headers)
    mapping = {**MAPPING, "opt_in_col": None}

    # Sem coluna mapeada, o que estiver escrito na coluna opt_in não é lido.
    body = (await _upload(client, headers, campaign_id, [_opt_in_row("talvez")], mapping)).json()

    assert (body["valid"], body["skipped"]) == ((1, 0) if prior else (0, 1))


@pytest.mark.parametrize("registered", [True, False], ids=["manual", "opt_out"])
async def test_suppression_beats_a_positive_value(  # F
    registered: bool,
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    change = await upsert_contact(db_session, "21987654101", opt_in=registered or None, source="s")
    if not registered:
        change.contact.opt_in_status = OptInStatus.OPTED_OUT
    await add_suppression(
        db_session,
        change.contact.phone_e164,
        reason=SuppressionReason.MANUAL,
        source=SuppressionSource.MANUAL,
    )
    await db_session.commit()
    campaign_id = await _create(client, headers)

    body = (await _upload(client, headers, campaign_id, [_opt_in_row("sim")])).json()

    assert (body["valid"], body["skipped"]) == (0, 1)
    assert body["by_reason"]["SUPPRESSED"] == 1
    (recipient,) = await _recipients(db_session, campaign_id)
    assert recipient.status is RecipientStatus.SKIPPED
    await _assert_never_queued(client, headers, campaign_id)


@pytest.mark.parametrize("prior", [True, False], ids=["com_opt_in_anterior", "sem_opt_in_anterior"])
async def test_empty_cell_never_authorizes_and_keeps_the_registry(  # G
    prior: bool,
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    """Vazio é falta de informação: não concede nem revoga. Vale o que o cadastro já tinha."""
    await upsert_contact(db_session, "21987654101", opt_in=prior or None, source="s")
    await db_session.commit()
    campaign_id = await _create(client, headers)

    body = (await _upload(client, headers, campaign_id, [_opt_in_row("")])).json()

    assert (body["valid"], body["skipped"]) == ((1, 0) if prior else (0, 1))
    contact = await _contact(db_session)
    assert contact is not None
    assert contact.opt_in_status is (OptInStatus.OPTED_IN if prior else OptInStatus.UNKNOWN)


@pytest.mark.parametrize(
    ("value", "valid"),
    [(" SIM ", 1), ("Sim", 1), ("  x", 1), ("Opt-In", 1), (" NÃO ", 0), ("Nao", 0), ("N", 0), (" False ", 0)],
)
async def test_opt_in_values_keep_the_normalization(  # H
    value: str,
    valid: int,
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    await upsert_contact(db_session, "21987654101", opt_in=True, source="s")
    await db_session.commit()
    campaign_id = await _create(client, headers)

    body = (await _upload(client, headers, campaign_id, [_opt_in_row(value)])).json()

    assert body["valid"] == valid


@pytest.mark.parametrize("prior", [True, False], ids=["com_opt_in_anterior", "sem_opt_in_anterior"])
@pytest.mark.parametrize(
    "values",
    [("sim", "talvez"), ("talvez", "sim"), ("", "talvez"), ("sim", "não")],
    ids=lambda values: "_".join(values) or "vazio",
)
async def test_repeated_phone_with_a_refusal_never_passes(
    values: tuple[str, str],
    prior: bool,
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    await upsert_contact(db_session, "21987654101", opt_in=prior or None, source="s")
    await db_session.commit()
    campaign_id = await _create(client, headers)
    # A segunda linha é o mesmo número, sem o 9º dígito.
    lines = [_opt_in_row(values[0]), _opt_in_row(values[1], "552187654101")]

    body = (await _upload(client, headers, campaign_id, lines)).json()

    assert (body["valid"], body["by_reason"]) == (0, {"NO_OPT_IN": 1, "DUPLICATE_IN_CAMPAIGN": 1})
    contact = await _contact(db_session)
    assert contact is not None
    assert contact.opt_in_status is (OptInStatus.OPTED_IN if prior else OptInStatus.UNKNOWN)
    await _assert_never_queued(client, headers, campaign_id)


async def test_contact_import_still_downgrades_on_explicit_no(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str]
) -> None:
    await upsert_contact(db_session, "21987654101", opt_in=True, source="s")
    await db_session.commit()

    response = await client.post(
        "/contacts/import",
        headers=headers,
        files={"file": ("c.csv", b"telefone;opt_in\n21987654101;nao\n", "text/csv")},
        data={"mapping": json.dumps({"phone_col": "telefone", "opt_in_col": "opt_in"})},
    )

    assert response.status_code == 200, response.text
    contact = await _contact(db_session)
    assert contact is not None and contact.opt_in_status is OptInStatus.UNKNOWN


# ---------------- supressão: o CSV não mexe em consentimento nem reativa ----------------


async def _suppress(
    session: AsyncSession, *, opt_in: bool | None = None, status: OptInStatus | None = None
) -> tuple[OptInStatus, datetime | None, str | None]:
    """Contato suprimido no estado pedido. Devolve os campos de consentimento, para comparar depois."""
    contact = (await upsert_contact(session, "21987654101", opt_in=opt_in, source="origem")).contact
    if status is not None:
        contact.opt_in_status = status
    await add_suppression(
        session, contact.phone_e164, reason=SuppressionReason.MANUAL, source=SuppressionSource.MANUAL
    )
    await session.commit()
    return contact.opt_in_status, contact.opt_in_at, contact.opt_in_source


async def _consent(session: AsyncSession) -> tuple[OptInStatus, datetime | None, str | None]:
    contact = await _contact(session)
    assert contact is not None
    return contact.opt_in_status, contact.opt_in_at, contact.opt_in_source


async def _suppressions(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(Suppression)) or 0)


@pytest.mark.parametrize(
    ("opt_in", "status"),
    [(None, None), (True, None), (None, OptInStatus.OPTED_OUT)],
    ids=["sem_opt_in", "com_opt_in", "com_opt_out"],
)
@pytest.mark.parametrize("value", ["sim", "não", "talvez", ""], ids=["sim", "nao", "talvez", "vazio"])
async def test_csv_never_changes_consent_of_a_suppressed_contact(
    value: str,
    opt_in: bool | None,
    status: OptInStatus | None,
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    before = await _suppress(db_session, opt_in=opt_in, status=status)
    campaign_id = await _create(client, headers)

    body = (await _upload(client, headers, campaign_id, [_opt_in_row(value)])).json()

    assert (body["valid"], body["skipped"]) == (0, 1)
    assert body["by_reason"]["SUPPRESSED"] == 1
    assert await _consent(db_session) == before
    assert await _suppressions(db_session) == 1
    await _assert_never_queued(client, headers, campaign_id)


async def test_suppressed_number_without_contact_does_not_gain_consent(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    # Supressão gravada no número com 9º dígito; o arquivo traz a variante sem ele.
    await add_suppression(
        db_session, "5521987654101", reason=SuppressionReason.MANUAL, source=SuppressionSource.MANUAL
    )
    await db_session.commit()
    campaign_id = await _create(client, headers)

    body = (await _upload(client, headers, campaign_id, [_opt_in_row("sim", "552187654101")])).json()

    assert body["by_reason"] == {"NO_OPT_IN": 1, "SUPPRESSED": 1}
    contact = await _contact(db_session)
    assert contact is not None and contact.opt_in_status is OptInStatus.UNKNOWN
    assert contact.opt_in_at is None
    await _assert_never_queued(client, headers, campaign_id)


@pytest.mark.parametrize("opt_in", [None, True], ids=["sem_opt_in", "com_opt_in"])
@pytest.mark.parametrize(
    "values",
    [("sim", "não"), ("não", "sim"), ("sim", "talvez"), ("", "sim"), ("sim", "sim")],
    ids=lambda values: "_".join(values) or "vazio",
)
async def test_repeated_suppressed_phone_keeps_consent(
    values: tuple[str, str],
    opt_in: bool | None,
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    before = await _suppress(db_session, opt_in=opt_in)
    campaign_id = await _create(client, headers)
    lines = [_opt_in_row(values[0]), _opt_in_row(values[1], "552187654101")]

    body = (await _upload(client, headers, campaign_id, lines)).json()

    assert (body["valid"], body["skipped"]) == (0, 2)
    assert body["by_reason"]["SUPPRESSED"] == 1 and body["by_reason"]["DUPLICATE_IN_CAMPAIGN"] == 1
    assert await _consent(db_session) == before
    await _assert_never_queued(client, headers, campaign_id)


@pytest.mark.parametrize("opt_in", [None, True], ids=["sem_opt_in", "com_opt_in"])
async def test_replace_with_suppressed_contact_is_blocked_and_idempotent(
    opt_in: bool | None,
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [HUGO_ROW])
    before = await _suppress(db_session, opt_in=opt_in)
    lines = [_opt_in_row("sim")]

    first = (await _upload(client, headers, campaign_id, lines, replace=True)).json()
    snapshot = await _snapshot(db_session, campaign_id)
    again = (await _upload(client, headers, campaign_id, lines, replace=True)).json()

    assert (first["valid"], first["skipped"], first["removed"]) == (0, 1, 1)
    assert again == {**first, "removed": 0}
    assert await _snapshot(db_session, campaign_id) == snapshot and len(snapshot) == 1
    assert await _consent(db_session) == before
    assert await _suppressions(db_session) == 1
    await _assert_never_queued(client, headers, campaign_id)


async def test_replace_blocks_a_draft_suppressed_after_the_first_upload(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [_opt_in_row("sim")])
    contact = await _contact(db_session)
    assert contact is not None
    before = contact.opt_in_status, contact.opt_in_at, contact.opt_in_source
    await add_suppression(
        db_session, contact.phone_e164, reason=SuppressionReason.MANUAL, source=SuppressionSource.MANUAL
    )
    await db_session.commit()

    body = (await _upload(client, headers, campaign_id, [_opt_in_row("sim")], replace=True)).json()

    assert body["by_reason"] == {"SUPPRESSED": 1}
    assert await _consent(db_session) == before
    await _assert_never_queued(client, headers, campaign_id)


async def test_replace_with_suppressed_contact_rolls_back_when_it_fails(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = await _suppress(db_session)
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [HUGO_ROW])
    snapshot = await _snapshot(db_session, campaign_id)

    async def failing_log_action(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("falha simulada")

    monkeypatch.setattr("app.api.routes.campaigns.log_action", failing_log_action)
    with pytest.raises(RuntimeError, match="falha simulada"):
        await _upload(client, headers, campaign_id, [_opt_in_row("sim")], replace=True)

    assert await _snapshot(db_session, campaign_id) == snapshot
    assert await _consent(db_session) == before
    assert await _suppressions(db_session) == 1


async def test_other_phones_of_the_file_still_gain_consent(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    await _suppress(db_session)
    campaign_id = await _create(client, headers)

    body = (await _upload(client, headers, campaign_id, [_opt_in_row("sim"), HUGO_ROW])).json()

    assert (body["valid"], body["skipped"]) == (1, 1)
    hugo = await _contact(db_session, "5521955556666")
    assert hugo is not None and hugo.opt_in_status is OptInStatus.OPTED_IN


async def test_contact_import_of_a_suppressed_contact_is_unchanged(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str]
) -> None:
    """Fora do escopo do upload de campanha: o importador convencional segue gravando o "sim"."""
    await _suppress(db_session)

    response = await client.post(
        "/contacts/import",
        headers=headers,
        files={"file": ("c.csv", b"telefone;opt_in\n21987654101;sim\n", "text/csv")},
        data={"mapping": json.dumps({"phone_col": "telefone", "opt_in_col": "opt_in"})},
    )

    assert response.status_code == 200, response.text
    contact = await _contact(db_session)
    assert contact is not None and contact.opt_in_status is OptInStatus.OPTED_IN
    assert await _suppressions(db_session) == 1


# ---------------- revisão de integração: consentimento, fila, template, categoria ----------------


@pytest.mark.parametrize("prior_upload", [False, True], ids=["contato_novo", "ja_era_draft"])
@pytest.mark.parametrize("order", ["sim_then_nao", "nao_then_sim"])
async def test_duplicate_phone_with_conflicting_opt_in_never_stays_pending(
    order: str,
    prior_upload: bool,
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    if prior_upload:  # o contato já estava válido (draft) por um upload anterior com "sim"
        await _upload(client, headers, campaign_id, [VALID_ROW])
        (before,) = await _recipients(db_session, campaign_id)
        assert before.status is RecipientStatus.DRAFT

    yes = "21987654101;Ana;sim;oferta_produto;;Ana;JBL Flip;sexta;;"
    no = "552187654101;Ana;não;oferta_produto;;Ana;JBL Flip;sexta;;"  # mesmo número, sem o 9º dígito
    lines = [yes, no] if order == "sim_then_nao" else [no, yes]
    body = (await _upload(client, headers, campaign_id, lines)).json()
    assert (body["total"], body["valid"], body["skipped"]) == (2, 0, 2)
    assert body["by_reason"] == {"NO_OPT_IN": 1, "DUPLICATE_IN_CAMPAIGN": 1}
    assert [e["code"] for item in body["sample_invalid"] for e in item["errors"]] == [
        "NO_OPT_IN",
        "DUPLICATE_IN_CAMPAIGN",
    ]

    contact = (
        await db_session.scalars(
            select(Contact)
            .where(Contact.phone_e164 == "5521987654101")
            .execution_options(populate_existing=True)
        )
    ).one()
    # Bloquear a linha não revoga: quem já tinha opt-in continua com ele, e o "sim" conflitante não concede.
    assert contact.opt_in_status is (OptInStatus.OPTED_IN if prior_upload else OptInStatus.UNKNOWN)
    recipients = await _recipients(db_session, campaign_id)
    assert len(recipients) == 2
    assert all(r.status is RecipientStatus.SKIPPED for r in recipients)
    assert [r.contact_id for r in recipients] == [contact.id, None]  # a duplicada é só relatório

    start = await _start(client, headers, campaign_id)
    assert start.status_code == 422 and start.json()["error"]["code"] == "no_valid_recipients"
    assert not [r for r in await _recipients(db_session, campaign_id) if r.status is RecipientStatus.QUEUED]

    export = (await client.get(f"/campaigns/{campaign_id}/recipients/export.csv", headers=headers)).text
    assert ";NO_OPT_IN;" in export and ";DUPLICATE_IN_CAMPAIGN;" in export

    again = (await _upload(client, headers, campaign_id, lines)).json()  # idempotente com a duplicada gravada
    assert again == body and len(await _recipients(db_session, campaign_id)) == 2


async def test_start_queue_invariants(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(
        client,
        headers,
        campaign_id,
        [
            VALID_ROW,
            "21955556666;Hugo;sim;oferta_produto;;Hugo;b;c;;",
            "21912342222;Lia;sim;reativacao_cliente;;Lia;;;;",
            "552187654101;Ana de novo;sim;oferta_produto;;a;b;c;;",  # duplicada
            "21988887777;Bia;não;oferta_produto;;a;b;c;;",  # sem opt-in
            "8765-4101;Sem DDD;sim;oferta_produto;;a;b;c;;",  # sem contato
        ],
    )
    before = {r.id: r.status for r in await _recipients(db_session, campaign_id)}
    assert list(before.values()).count(RecipientStatus.DRAFT) == 3

    when = (datetime.now(UTC) + timedelta(hours=3)).replace(microsecond=0)
    started = await _start(client, headers, campaign_id, scheduled_at=when.isoformat())
    assert started.status_code == 200, started.text
    assert started.json()["status"] == "scheduled"
    assert started.json()["counts"] == {"queued": 3, "skipped": 3}

    recipients = await _recipients(db_session, campaign_id)
    assert {r.id for r in recipients} == set(before)  # nenhuma linha nova
    for recipient in recipients:
        if before[recipient.id] is RecipientStatus.DRAFT:
            assert recipient.status is RecipientStatus.QUEUED and recipient.next_attempt_at == when
        else:
            assert recipient.status is RecipientStatus.SKIPPED and recipient.next_attempt_at is None

    # Iniciar de novo não duplica nem reenfileira.
    again = await _start(client, headers, campaign_id)
    assert again.status_code == 409 and again.json()["error"]["code"] == "campaign_not_draft"
    assert [(r.id, r.status, r.next_attempt_at) for r in await _recipients(db_session, campaign_id)] == [
        (r.id, r.status, r.next_attempt_at) for r in recipients
    ]

    # Cancelamento: queued e deferred → cancelled; sending fica para o worker; skipped não muda.
    queued = [r for r in recipients if r.status is RecipientStatus.QUEUED]
    queued[1].status = RecipientStatus.DEFERRED
    queued[2].status = RecipientStatus.SENDING
    await db_session.commit()
    cancelled = await client.post(f"/campaigns/{campaign_id}/cancel", headers=headers)
    assert cancelled.status_code == 200
    final = {r.id: r.status for r in await _recipients(db_session, campaign_id)}
    assert final[queued[0].id] is RecipientStatus.CANCELLED
    assert final[queued[1].id] is RecipientStatus.CANCELLED
    assert final[queued[2].id] is RecipientStatus.SENDING
    assert [s for i, s in final.items() if before[i] is RecipientStatus.SKIPPED] == [
        RecipientStatus.SKIPPED
    ] * 3
    assert RecipientStatus.QUEUED not in final.values()


OFERTA_BODY = (
    "{{1}}, chegou {{2}} na Cluster com condição especial até {{3}}. Quer que a gente separe um pra você?"
)
OFERTA_BUTTONS = {
    "type": "BUTTONS",
    "buttons": [{"type": "QUICK_REPLY", "text": t} for t in ("Quero!", "Não, obrigado", "Parar promoções")],
}


def _oferta(body: str = OFERTA_BODY, buttons: dict[str, Any] = OFERTA_BUTTONS) -> list[dict[str, Any]]:
    return [{"type": "BODY", "text": body, "example": {"body_text": [["Ana", "JBL Flip", "sexta"]]}}, buttons]


async def _resync(session: AsyncSession, **changes: Any) -> None:
    """Sincronização em que o oferta_produto voltou da Meta com `changes` (mesmo id local)."""
    await sync_templates(session, _Source({"oferta_produto": changes}))
    await session.commit()


HUGO_ROW = "21955556666;Hugo;sim;oferta_produto;;Hugo;b;c;;"


async def test_upload_without_replace_keeps_rows_missing_from_the_file(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW, HUGO_ROW])

    body = (await _upload(client, headers, campaign_id, [HUGO_ROW])).json()

    assert body["valid"] == 1
    assert len(await _recipients(db_session, campaign_id)) == 2
    estimate = (await client.get(f"/campaigns/{campaign_id}/estimate", headers=headers)).json()
    assert estimate["valid"] == 2


async def test_upload_with_replace_removes_rows_missing_from_the_file(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    bad_phone = "123;Sem DDD;sim;oferta_produto;;a;b;c;;"
    await _upload(client, headers, campaign_id, [VALID_ROW, HUGO_ROW, bad_phone])
    kept = (await _recipients(db_session, campaign_id))[1].id

    body = (await _upload(client, headers, campaign_id, [HUGO_ROW], replace=True)).json()

    assert (body["total"], body["valid"], body["skipped"], body["removed"]) == (1, 1, 0, 2)
    assert [r.id for r in await _recipients(db_session, campaign_id)] == [kept]
    estimate = (await client.get(f"/campaigns/{campaign_id}/estimate", headers=headers)).json()
    assert estimate["valid"] == 1
    assert (await _start(client, headers, campaign_id)).json()["counts"] == {"queued": 1}


async def test_upload_with_replace_ignores_template_change_of_removed_rows(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    await _resync(db_session, components=_oferta(body=OFERTA_BODY.replace("Cluster", "Cluster Leblon")))
    other_template = "21955556666;Hugo;sim;reativacao_cliente;;Hugo;;;;"

    blocked = await _upload(client, headers, campaign_id, [other_template])
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "template_changed"

    replaced = await _upload(client, headers, campaign_id, [other_template], replace=True)

    assert replaced.status_code == 200 and replaced.json()["valid"] == 1
    start = await _start(client, headers, campaign_id)
    assert start.status_code == 200, start.text


async def test_upload_with_replace_is_refused_after_start(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW, HUGO_ROW])
    await _start(client, headers, campaign_id)

    response = await _upload(client, headers, campaign_id, [HUGO_ROW], replace=True)

    assert response.status_code == 409 and response.json()["error"]["code"] == "campaign_not_draft"
    assert len(await _recipients(db_session, campaign_id)) == 2


REATIVACAO_ROW = "21944443333;Rita;sim;reativacao_cliente;;Rita;;;;"
BAD_PHONE_ROW = "123;Sem DDD;sim;oferta_produto;;a;b;c;;"
NEW_PHONE_ROW = "21933332222;Nova;sim;oferta_produto;;Nova;b;c;;"


async def _upload_audits(session: AsyncSession, campaign_id: int) -> list[dict[str, Any]]:
    rows = await session.scalars(
        select(AuditLog.data)
        .where(AuditLog.action == "campaign.recipients_upload", AuditLog.entity_id == str(campaign_id))
        .order_by(AuditLog.id)
    )
    return list(rows)


@pytest.fixture(autouse=True)
def _shared_session(db_session: AsyncSession) -> None:
    global _session
    _session = db_session


_session: AsyncSession


async def _version(client: AsyncClient, headers: dict[str, str], campaign_id: int) -> int:
    # Só nos testes o client divide a sessão: o GET reaproveitaria o objeto com updated_at expirado.
    campaign = await _session.get(Campaign, campaign_id)
    assert campaign is not None
    await _session.refresh(campaign)
    response = await client.get(f"/campaigns/{campaign_id}", headers=headers)
    return int(response.json()["recipients_version"])


async def _config_version(client: AsyncClient, headers: dict[str, str], campaign_id: int) -> int:
    campaign = await _session.get(Campaign, campaign_id)
    assert campaign is not None
    await _session.refresh(campaign)
    response = await client.get(f"/campaigns/{campaign_id}", headers=headers)
    return int(response.json()["config_version"])


async def _start(client: AsyncClient, headers: dict[str, str], campaign_id: int, **body: Any) -> Response:
    """Start de quem revisou a lista atual. O teste da versão divergente monta o corpo à mão."""
    version = await _version(client, headers, campaign_id)
    return await client.post(
        f"/campaigns/{campaign_id}/start",
        headers=headers,
        json={
            "expected_recipients_version": version,
            "expected_config_version": await _config_version(client, headers, campaign_id),
            **body,
        },
    )


async def _snapshot(session: AsyncSession, campaign_id: int) -> list[tuple[Any, ...]]:
    return [
        (r.id, r.status, r.params, r.validation_errors, r.template_id)
        for r in await _recipients(session, campaign_id)
    ]


async def test_identical_upload_with_replace_changes_nothing(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    # Linha válida, inválida, repetida e sem contato: todas precisam sobreviver ao reenvio.
    lines = [VALID_ROW, HUGO_ROW, BAD_PHONE_ROW, HUGO_ROW, REATIVACAO_ROW]
    first = (await _upload(client, headers, campaign_id, lines, replace=True)).json()
    before = await _snapshot(db_session, campaign_id)
    campaign = await db_session.get(Campaign, campaign_id, populate_existing=True)
    assert campaign is not None
    fingerprints = dict(campaign.template_fingerprints)
    estimate = (await client.get(f"/campaigns/{campaign_id}/estimate", headers=headers)).json()

    for _ in range(2):
        again = (await _upload(client, headers, campaign_id, lines, replace=True)).json()
        assert again == first

    assert await _snapshot(db_session, campaign_id) == before
    campaign = await db_session.get(Campaign, campaign_id, populate_existing=True)
    assert campaign is not None and campaign.template_fingerprints == fingerprints
    assert (await client.get(f"/campaigns/{campaign_id}/estimate", headers=headers)).json() == estimate
    assert [a["removed"] for a in await _upload_audits(db_session, campaign_id)] == [0, 0, 0]


async def test_replace_rolls_back_everything_when_it_fails(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW, HUGO_ROW])
    before = await _snapshot(db_session, campaign_id)
    campaign = await db_session.get(Campaign, campaign_id, populate_existing=True)
    assert campaign is not None
    fingerprints = dict(campaign.template_fingerprints)

    # A auditoria roda depois do flush: DELETE, INSERT e contato novo já foram para o banco.
    async def failing_log_action(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("falha simulada depois de apagar as linhas")

    monkeypatch.setattr("app.api.routes.campaigns.log_action", failing_log_action)
    with pytest.raises(RuntimeError, match="falha simulada"):
        await _upload(client, headers, campaign_id, [NEW_PHONE_ROW], replace=True)

    assert await _snapshot(db_session, campaign_id) == before
    campaign = await db_session.get(Campaign, campaign_id, populate_existing=True)
    assert campaign is not None and campaign.template_fingerprints == fingerprints
    assert await db_session.scalar(select(func.count()).where(Contact.name == "Nova")) == 0
    assert len(await _upload_audits(db_session, campaign_id)) == 1


async def test_replace_with_refused_consent_is_idempotent(  # I
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [_opt_in_row("sim"), HUGO_ROW])
    lines = [_opt_in_row("talvez")]

    first = (await _upload(client, headers, campaign_id, lines, replace=True)).json()
    snapshot = await _snapshot(db_session, campaign_id)
    again = (await _upload(client, headers, campaign_id, lines, replace=True)).json()

    assert (first["valid"], first["skipped"], first["removed"]) == (0, 1, 1)
    assert again == {**first, "removed": 0}
    assert await _snapshot(db_session, campaign_id) == snapshot and len(snapshot) == 1
    contact = await _contact(db_session)
    assert contact is not None and contact.opt_in_status is OptInStatus.OPTED_IN
    await _assert_never_queued(client, headers, campaign_id)


async def test_replace_with_refused_consent_rolls_back_when_it_fails(  # I
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [_opt_in_row("sim"), HUGO_ROW])
    before = await _snapshot(db_session, campaign_id)

    async def failing_log_action(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("falha simulada")

    monkeypatch.setattr("app.api.routes.campaigns.log_action", failing_log_action)
    with pytest.raises(RuntimeError, match="falha simulada"):
        await _upload(client, headers, campaign_id, [_opt_in_row("não")], replace=True)

    assert await _snapshot(db_session, campaign_id) == before


async def test_replace_keeps_fingerprints_of_remaining_templates_and_audits_removal(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW, REATIVACAO_ROW])
    campaign = await db_session.get(Campaign, campaign_id, populate_existing=True)
    assert campaign is not None and len(campaign.template_fingerprints) == 2

    response = await _upload(client, headers, campaign_id, [REATIVACAO_ROW], replace=True)
    assert response.status_code == 200, response.text

    campaign = await db_session.get(Campaign, campaign_id, populate_existing=True)
    template = templates["reativacao_cliente"]
    assert campaign is not None
    assert campaign.template_fingerprints == {str(template.id): template_fingerprint(template)}
    audits = await _upload_audits(db_session, campaign_id)
    assert (audits[0]["removed"], audits[1]["removed"]) == (0, 1)
    assert (await _start(client, headers, campaign_id)).status_code == 200


async def _second_session_user(session: AsyncSession, user_id: int) -> User:
    user = await session.get(User, user_id)
    assert user is not None
    return user


async def test_replace_does_not_touch_the_queue_when_start_wins_the_race(
    client: AsyncClient,
    db_session: AsyncSession,
    engine: AsyncEngine,
    analyst: User,
    headers: dict[str, str],
    settings: Settings,
    templates: dict[str, Template],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """O start entra entre a checagem de draft da rota e a gravação do upload."""
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW, HUGO_ROW])
    analyst_id = analyst.id
    original = campaign_routes.import_recipients

    async def start_then_import(*args: Any, **kwargs: Any) -> Any:
        async with create_sessionmaker(engine)() as other:
            campaign = await other.get(Campaign, campaign_id)
            assert campaign is not None
            user = await _second_session_user(other, analyst_id)
            await campaign_service.start(
                other,
                campaign,
                user=user,
                settings=settings,
                expected_recipients_version=campaign.recipients_version,
                expected_config_version=0,
                scheduled_at=None,
            )
            await other.commit()
        return await original(*args, **kwargs)

    monkeypatch.setattr(campaign_routes, "import_recipients", start_then_import)

    response = await _upload(client, headers, campaign_id, [HUGO_ROW], replace=True)

    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "campaign_not_draft"
    assert [r.status for r in await _recipients(db_session, campaign_id)] == [
        RecipientStatus.QUEUED,
        RecipientStatus.QUEUED,
    ]


async def test_start_waits_for_replace_and_queues_only_the_new_list(
    client: AsyncClient,
    db_session: AsyncSession,
    engine: AsyncEngine,
    analyst: User,
    headers: dict[str, str],
    settings: Settings,
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW, HUGO_ROW])
    analyst_id = analyst.id
    sessions = create_sessionmaker(engine)
    table = read_csv(("\n".join([HEADER, HUGO_ROW]) + "\n").encode("latin-1"))
    mapping = RecipientMappingIn.model_validate(MAPPING)
    expected = await _version(client, headers, campaign_id) + 1  # a versão que a substituição vai gravar

    async def start() -> int:
        async with sessions() as session:
            campaign = await session.get(Campaign, campaign_id)
            assert campaign is not None
            user = await _second_session_user(session, analyst_id)
            count = await campaign_service.start(
                session,
                campaign,
                user=user,
                settings=settings,
                expected_recipients_version=expected,
                expected_config_version=0,
                scheduled_at=None,
            )
            await session.commit()
            return count

    async with sessions() as uploader:
        campaign = await uploader.get(Campaign, campaign_id)
        assert campaign is not None
        await import_recipients(
            uploader, campaign, table, mapping, settings=settings, source="teste", replace=True
        )
        pending = asyncio.create_task(start())
        done, _ = await asyncio.wait({pending}, timeout=0.3)
        assert not done, "o start não pode ver a lista no meio da substituição"
        await uploader.commit()

    assert await asyncio.wait_for(pending, timeout=5) == 1
    assert [r.status for r in await _recipients(db_session, campaign_id)] == [RecipientStatus.QUEUED]


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param(
            {"components": _oferta(body=OFERTA_BODY.replace("Cluster", "Cluster Leblon"))}, id="so_texto"
        ),
        pytest.param(
            {"components": _oferta(buttons={**OFERTA_BUTTONS, "buttons": OFERTA_BUTTONS["buttons"][:2]})},
            id="so_botoes",
        ),
        pytest.param({"category": TemplateCategory.UTILITY}, id="categoria"),
        pytest.param(
            {"components": _oferta(body=OFERTA_BODY + " Até {{4}}.")}, id="quantidade_de_parametros"
        ),
    ],
)
async def test_start_blocked_when_sync_changed_template_after_upload(
    changes: dict[str, Any],
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(
        client, headers, campaign_id, [VALID_ROW, "21955556666;Hugo;sim;oferta_produto;;Hugo;b;c;;"]
    )
    await _resync(db_session, **changes)

    response = await _start(client, headers, campaign_id)
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "template_changed"
    assert response.json()["error"]["details"] == {"templates": ["oferta_produto (pt_BR)"]}
    # Nada de início parcial: campanha e linhas intactas.
    campaign = await db_session.get(Campaign, campaign_id, populate_existing=True)
    assert campaign is not None and campaign.status is CampaignStatus.DRAFT and campaign.approved_by is None
    assert [(r.status, r.next_attempt_at) for r in await _recipients(db_session, campaign_id)] == [
        (RecipientStatus.DRAFT, None),
        (RecipientStatus.DRAFT, None),
    ]
    assert await _audit_transitions(db_session, campaign_id) == []

    # Reenviar o CSV revalida contra o template novo: libera, ou aponta o que não serve mais.
    lines = [VALID_ROW, "21955556666;Hugo;sim;oferta_produto;;Hugo;b;c;;"]
    revalidated = (await _upload(client, headers, campaign_id, lines)).json()
    start = await _start(client, headers, campaign_id)
    if "{{4}}" in str(changes):
        assert revalidated["by_reason"] == {"PARAM_COUNT_MISMATCH": 2}
        assert start.json()["error"]["code"] == "no_valid_recipients"
    else:
        assert revalidated["valid"] == 2 and start.status_code == 200


async def test_fingerprints_recorded_on_upload_and_kept_consistent(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    oferta, reativacao = templates["oferta_produto"], templates["reativacao_cliente"]
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW, "21988887777;Bia;não;nao_existe;;a;;;;"])

    campaign = await db_session.get(Campaign, campaign_id, populate_existing=True)
    assert campaign is not None
    first = dict(campaign.template_fingerprints)
    assert first == {str(oferta.id): template_fingerprint(oferta)}  # só templates de linhas válidas
    assert len(first[str(oferta.id)]) == 64

    # Sincronização sem mudança real de conteúdo (e status pausado → aprovado) não muda o fingerprint.
    await _resync(db_session, status=TemplateStatus.PAUSED)
    await _resync(db_session)
    await db_session.refresh(oferta)
    assert template_fingerprint(oferta) == first[str(oferta.id)]

    # O template muda; um 2º arquivo traz OUTRO contato do mesmo template, mas não a linha da Ana
    # (validada contra a versão antiga): o upload inteiro é recusado e nada é gravado.
    await _resync(db_session, components=_oferta(body=OFERTA_BODY.replace("Cluster", "Loja")))
    hugo = "21955556666;Hugo;sim;oferta_produto;;Hugo;b;c;;"
    lia = "21912342222;Lia;sim;reativacao_cliente;;Lia;;;;"
    partial = await _upload(client, headers, campaign_id, [hugo, lia])
    assert partial.status_code == 409 and partial.json()["error"]["code"] == "template_changed"
    assert partial.json()["error"]["details"] == {"templates": ["oferta_produto (pt_BR)"]}
    assert len(await _recipients(db_session, campaign_id)) == 2
    campaign = await db_session.get(Campaign, campaign_id, populate_existing=True)
    assert campaign is not None and campaign.template_fingerprints == first
    start = await _start(client, headers, campaign_id)
    assert start.json()["error"]["code"] == "template_changed"

    # Com todas as linhas do oferta no arquivo, tudo é revalidado contra a versão atual.
    full = await _upload(client, headers, campaign_id, [VALID_ROW, hugo, lia])
    assert full.status_code == 200, full.text
    await db_session.refresh(oferta)
    campaign = await db_session.get(Campaign, campaign_id, populate_existing=True)
    assert campaign is not None
    assert campaign.template_fingerprints == {
        str(oferta.id): template_fingerprint(oferta),
        str(reativacao.id): template_fingerprint(reativacao),
    }
    assert campaign.template_fingerprints[str(oferta.id)] != first[str(oferta.id)]
    started = await _start(client, headers, campaign_id)
    assert started.status_code == 200 and started.json()["counts"] == {"queued": 3, "skipped": 1}


async def test_start_without_recorded_fingerprint_is_blocked(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    """Linhas válidas sem fingerprint (ex.: dados anteriores ao B07.2) não começam no escuro."""
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    campaign = await db_session.get(Campaign, campaign_id)
    assert campaign is not None
    campaign.template_fingerprints = {}
    await db_session.commit()
    response = await _start(client, headers, campaign_id)
    assert response.status_code == 409 and response.json()["error"]["code"] == "template_changed"


async def test_authentication_category_is_blocked(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    body = (
        await _upload(client, headers, campaign_id, ["21987654101;Ana;sim;codigo_acesso;;123456;;;;"])
    ).json()
    assert body["valid"] == 0 and body["by_reason"] == {"TEMPLATE_CATEGORY_UNSUPPORTED": 1}
    message = body["sample_invalid"][0]["errors"][0]["message"]
    assert "AUTHENTICATION" in message and "não são suportados" in message

    fixed = {**MAPPING, "template": {"mode": "fixed", "template_id": templates["codigo_acesso"].id}}
    response = await _upload(client, headers, campaign_id, [VALID_ROW], fixed)
    assert response.status_code == 422 and response.json()["error"]["code"] == "template_category_unsupported"

    # A Meta recategorizou um template já validado: estimativa e início recusam com erro claro.
    await _upload(client, headers, campaign_id, [VALID_ROW])
    await sync_templates(
        db_session, _Source({"oferta_produto": {"category": TemplateCategory.AUTHENTICATION}})
    )
    await db_session.commit()
    estimate = await client.get(f"/campaigns/{campaign_id}/estimate", headers=headers)
    assert estimate.status_code == 409 and estimate.json()["error"]["code"] == "template_category_unsupported"
    start = await _start(client, headers, campaign_id)
    assert start.status_code == 409 and start.json()["error"]["code"] == "template_category_unsupported"
    assert start.json()["error"]["details"] == {"templates": {"oferta_produto (pt_BR)": "AUTHENTICATION"}}
    assert "AUTHENTICATION" in start.json()["error"]["message"]


# ---------------- versão da lista (D27) ----------------


async def _start_with(
    client: AsyncClient,
    headers: dict[str, str],
    campaign_id: int,
    version: int,
    config_version: int = 0,
    **body: Any,
) -> Response:
    """Start de uma aba que guardou as versões que revisou."""
    return await client.post(
        f"/campaigns/{campaign_id}/start",
        headers=headers,
        json={"expected_recipients_version": version, "expected_config_version": config_version, **body},
    )


async def _queued(session: AsyncSession, campaign_id: int) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(CampaignRecipient)
            .where(
                CampaignRecipient.campaign_id == campaign_id,
                CampaignRecipient.status == RecipientStatus.QUEUED,
            )
        )
        or 0
    )


def _assert_recipients_changed(response: Response) -> None:
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "recipients_changed"


async def test_upload_and_get_return_the_same_version(
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    assert await _version(client, headers, campaign_id) == 0

    body = (await _upload(client, headers, campaign_id, [VALID_ROW])).json()

    assert body["recipients_version"] == 1
    assert await _version(client, headers, campaign_id) == 1


@pytest.mark.parametrize(
    ("first", "second"),
    [
        pytest.param([VALID_ROW], [VALID_ROW, HUGO_ROW], id="mais_contatos"),
        pytest.param([VALID_ROW, HUGO_ROW], [VALID_ROW], id="menos_contatos"),
        pytest.param([VALID_ROW], [HUGO_ROW], id="mesma_quantidade_outros_contatos"),
        pytest.param(
            [VALID_ROW],
            ["21987654101;Ana;sim;oferta_produto;;Ana;JBL Boombox;sexta;;academia"],
            id="mesmo_contato_outra_mensagem",
        ),
        pytest.param(
            [VALID_ROW],
            ["21987654101;Ana;sim;reativacao_cliente;;Ana;;;;academia"],
            id="mesmo_contato_outro_template",
        ),
    ],
)
async def test_replace_with_another_list_changes_the_version(
    client: AsyncClient,
    headers: dict[str, str],
    templates: dict[str, Template],
    first: list[str],
    second: list[str],
) -> None:
    campaign_id = await _create(client, headers)
    before = (await _upload(client, headers, campaign_id, first)).json()["recipients_version"]

    after = (await _upload(client, headers, campaign_id, second, replace=True)).json()

    assert after["recipients_version"] == before + 1
    assert await _version(client, headers, campaign_id) == before + 1


@pytest.mark.parametrize(
    "second",
    [
        pytest.param([VALID_ROW, HUGO_ROW], id="arquivo_identico"),
        pytest.param([HUGO_ROW, VALID_ROW], id="outra_ordem"),
        pytest.param([VALID_ROW, HUGO_ROW, BAD_PHONE_ROW], id="so_mais_uma_linha_ignorada"),
        pytest.param(
            ["(21) 98765-4101;Ana;sim;oferta_produto;;Ana;JBL Flip;sexta;;academia", HUGO_ROW],
            id="mesmo_telefone_em_outro_formato",
        ),
    ],
)
async def test_replace_with_the_same_effective_list_keeps_the_version(
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template], second: list[str]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW, HUGO_ROW])

    after = (await _upload(client, headers, campaign_id, second, replace=True)).json()

    assert after["recipients_version"] == 1


async def test_upload_without_replace_counts_as_a_change(
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])

    body = (await _upload(client, headers, campaign_id, [HUGO_ROW])).json()

    assert body["recipients_version"] == 2


async def test_returning_to_a_previous_list_never_reuses_its_version(
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    await _upload(client, headers, campaign_id, [HUGO_ROW], replace=True)

    body = (await _upload(client, headers, campaign_id, [VALID_ROW], replace=True)).json()

    assert body["recipients_version"] == 3


async def test_template_content_change_counts_as_another_list(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    templates["oferta_produto"].components = _oferta(body=OFERTA_BODY.replace("Cluster", "Cluster Leblon"))
    await db_session.commit()

    body = (await _upload(client, headers, campaign_id, [VALID_ROW], replace=True)).json()

    assert body["recipients_version"] == 2


async def test_rollback_keeps_the_previous_version(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW, HUGO_ROW])
    before = await _snapshot(db_session, campaign_id)

    async def failing_log_action(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("falha simulada depois de gravar a lista e a versão")

    monkeypatch.setattr("app.api.routes.campaigns.log_action", failing_log_action)
    with pytest.raises(RuntimeError, match="falha simulada"):
        await _upload(client, headers, campaign_id, [NEW_PHONE_ROW], replace=True)
    monkeypatch.undo()

    assert await _version(client, headers, campaign_id) == 1
    assert await _snapshot(db_session, campaign_id) == before


async def test_invalid_file_keeps_the_version(
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])

    response = await client.post(
        f"/campaigns/{campaign_id}/recipients",
        headers=headers,
        files={"file": ("a.csv", b"coluna\nvalor\n", "text/csv")},
        data={"mapping": json.dumps(MAPPING), "replace": "true"},
    )

    assert response.status_code == 422
    assert await _version(client, headers, campaign_id) == 1


async def test_start_with_the_current_version_records_it(
    client: AsyncClient,
    db_session: AsyncSession,
    analyst: User,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW, HUGO_ROW])

    response = await _start_with(client, headers, campaign_id, 1)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "running"
    assert response.json()["approved_by"] == analyst.id
    assert response.json()["recipients_version"] == 1
    assert await _queued(db_session, campaign_id) == 2
    audits = await db_session.scalars(select(AuditLog.data).where(AuditLog.entity_id == str(campaign_id)))
    assert any((data or {}).get("queued") == 2 and data["recipients_version"] == 1 for data in audits)


async def test_start_with_an_old_version_changes_nothing(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    await _upload(client, headers, campaign_id, [HUGO_ROW], replace=True)

    response = await _start_with(client, headers, campaign_id, 1)

    _assert_recipients_changed(response)
    details = response.json()["error"]["details"]
    assert details == {"expected_recipients_version": 1, "recipients_version": 2}
    assert await _queued(db_session, campaign_id) == 0
    body = (await client.get(f"/campaigns/{campaign_id}", headers=headers)).json()
    assert (body["status"], body["approved_by"]) == ("draft", None)


@pytest.mark.parametrize(
    "request_body",
    [
        pytest.param({}, id="sem_corpo"),
        pytest.param({"json": {}}, id="corpo_vazio"),
        pytest.param({"json": {"scheduled_at": None}}, id="so_agendamento"),
        pytest.param({"json": {"expected_recipients_version": 1}}, id="sem_config"),
        pytest.param({"json": {"expected_config_version": 0}}, id="sem_lista"),
        pytest.param(
            {"json": {"expected_recipients_version": None, "expected_config_version": 0}}, id="nula"
        ),
        pytest.param(
            {"json": {"expected_recipients_version": "1", "expected_config_version": 0}}, id="texto"
        ),
        pytest.param(
            {"json": {"expected_recipients_version": True, "expected_config_version": 0}}, id="booleana"
        ),
        pytest.param(
            {"json": {"expected_recipients_version": -1, "expected_config_version": 0}}, id="negativa"
        ),
        pytest.param(
            {"json": {"expected_recipients_version": 1, "expected_config_version": None}}, id="config_nula"
        ),
        pytest.param(
            {"json": {"expected_recipients_version": 1, "expected_config_version": "0"}}, id="config_texto"
        ),
        pytest.param(
            {"json": {"expected_recipients_version": 1, "expected_config_version": 0.0}}, id="config_real"
        ),
        pytest.param(
            {"json": {"expected_recipients_version": 1, "expected_config_version": False}},
            id="config_booleana",
        ),
        pytest.param(
            {"json": {"expected_recipients_version": 1, "expected_config_version": -1}}, id="config_negativa"
        ),
    ],
)
async def test_start_without_a_valid_version_is_rejected(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
    request_body: dict[str, Any],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])

    response = await client.post(f"/campaigns/{campaign_id}/start", headers=headers, **request_body)

    assert response.status_code == 422, response.text
    assert await _queued(db_session, campaign_id) == 0
    body = (await client.get(f"/campaigns/{campaign_id}", headers=headers)).json()
    assert body["status"] == "draft"


async def test_operator_still_cannot_start_with_the_right_version(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    make_user: MakeUser,
    settings: Settings,
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    operator = auth_headers(await make_user(UserRole.OPERATOR), settings)

    response = await _start_with(client, operator, campaign_id, 1)

    assert response.status_code == 403
    assert await _queued(db_session, campaign_id) == 0


async def test_tab_a_cannot_start_the_list_tab_b_replaced(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    tab_a = (await _upload(client, headers, campaign_id, [VALID_ROW])).json()["recipients_version"]
    tab_b = (await _upload(client, headers, campaign_id, [HUGO_ROW], replace=True)).json()[
        "recipients_version"
    ]
    assert tab_a != tab_b

    _assert_recipients_changed(await _start_with(client, headers, campaign_id, tab_a))

    assert await _queued(db_session, campaign_id) == 0
    assert (await _start_with(client, headers, campaign_id, tab_b)).status_code == 200
    assert await _queued(db_session, campaign_id) == 1


async def test_start_waiting_for_a_replace_sees_the_new_version_and_stops(
    client: AsyncClient,
    db_session: AsyncSession,
    engine: AsyncEngine,
    analyst: User,
    headers: dict[str, str],
    settings: Settings,
    templates: dict[str, Template],
) -> None:
    """A aba A já passou pela rota quando a substituição da aba B ainda segura a trava."""
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW, HUGO_ROW])
    analyst_id = analyst.id
    sessions = create_sessionmaker(engine)
    table = read_csv(("\n".join([HEADER, HUGO_ROW]) + "\n").encode("latin-1"))
    mapping = RecipientMappingIn.model_validate(MAPPING)

    async def start() -> int:
        async with sessions() as session:
            campaign = await session.get(Campaign, campaign_id)
            assert campaign is not None
            user = await _second_session_user(session, analyst_id)
            return await campaign_service.start(
                session,
                campaign,
                user=user,
                settings=settings,
                expected_recipients_version=1,
                expected_config_version=0,
                scheduled_at=None,
            )

    async with sessions() as uploader:
        campaign = await uploader.get(Campaign, campaign_id)
        assert campaign is not None
        await import_recipients(
            uploader, campaign, table, mapping, settings=settings, source="teste", replace=True
        )
        pending = asyncio.create_task(start())
        done, _ = await asyncio.wait({pending}, timeout=0.3)
        assert not done, "o start não pode comparar a versão antes de a substituição terminar"
        await uploader.commit()

    with pytest.raises(AppError) as refused:
        await asyncio.wait_for(pending, timeout=5)

    assert refused.value.code == "recipients_changed"
    assert await _queued(db_session, campaign_id) == 0
    assert await _version(client, headers, campaign_id) == 2


@pytest.mark.parametrize("attempt", range(8))
async def test_replace_and_start_at_the_same_time_never_queue_an_unreviewed_list(
    client: AsyncClient,
    db_session: AsyncSession,
    engine: AsyncEngine,
    analyst: User,
    headers: dict[str, str],
    settings: Settings,
    templates: dict[str, Template],
    attempt: int,
) -> None:
    """Sessões separadas, como em produção: uma das duas transações sempre espera a outra."""
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW, HUGO_ROW])
    analyst_id = analyst.id
    sessions = create_sessionmaker(engine)
    table = read_csv(("\n".join([HEADER, NEW_PHONE_ROW]) + "\n").encode("latin-1"))
    mapping = RecipientMappingIn.model_validate(MAPPING)

    async def replace() -> str:
        async with sessions() as session:
            campaign = await session.get(Campaign, campaign_id)
            assert campaign is not None
            try:
                await import_recipients(
                    session, campaign, table, mapping, settings=settings, source="teste", replace=True
                )
            except AppError as exc:
                return exc.code
            await session.commit()
            return "replaced"

    async def start() -> str:
        async with sessions() as session:
            campaign = await session.get(Campaign, campaign_id)
            assert campaign is not None
            user = await _second_session_user(session, analyst_id)
            try:
                await campaign_service.start(
                    session,
                    campaign,
                    user=user,
                    settings=settings,
                    expected_recipients_version=1,
                    expected_config_version=0,
                    scheduled_at=None,
                )
            except AppError as exc:
                return exc.code
            await session.commit()
            return "started"

    if attempt % 2:
        started, replaced = await asyncio.gather(start(), replace())
    else:
        replaced, started = await asyncio.gather(replace(), start())

    if started == "started":
        assert replaced == "campaign_not_draft"
        assert await _queued(db_session, campaign_id) == 2
        assert await _version(client, headers, campaign_id) == 1
    else:
        assert (started, replaced) == ("recipients_changed", "replaced")
        assert await _queued(db_session, campaign_id) == 0
        assert await _version(client, headers, campaign_id) == 2


async def test_scheduling_respects_the_version_and_freezes_the_list(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    await _upload(client, headers, campaign_id, [HUGO_ROW], replace=True)
    when = (datetime.now(UTC) + timedelta(hours=2)).isoformat()

    _assert_recipients_changed(await _start_with(client, headers, campaign_id, 1, scheduled_at=when))

    assert await _queued(db_session, campaign_id) == 0
    body = (await client.get(f"/campaigns/{campaign_id}", headers=headers)).json()
    assert (body["status"], body["scheduled_at"]) == ("draft", None)

    scheduled = await _start_with(client, headers, campaign_id, 2, scheduled_at=when)
    assert scheduled.json()["status"] == "scheduled", scheduled.text
    late = await _upload(client, headers, campaign_id, [VALID_ROW], replace=True)
    assert late.json()["error"]["code"] == "campaign_not_draft"
    assert await _version(client, headers, campaign_id) == 2
    assert await _queued(db_session, campaign_id) == 1


async def test_no_other_route_takes_a_draft_to_the_queue(
    client: AsyncClient,
    db_session: AsyncSession,
    app: FastAPI,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    """Aprovar é iniciar: não há rota própria, e pausar ou retomar não saem de rascunho."""
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])

    assert not [path for path in app.openapi()["paths"] if "approve" in path]
    for action in ("pause", "resume"):
        response = await client.post(f"/campaigns/{campaign_id}/{action}", headers=headers)
        assert response.status_code == 409, response.text

    body = (await client.get(f"/campaigns/{campaign_id}", headers=headers)).json()
    assert (body["status"], body["approved_by"]) == ("draft", None)
    assert await _queued(db_session, campaign_id) == 0


# ---------------- versão da configuração de envio (D28) ----------------


async def _patch(client: AsyncClient, headers: dict[str, str], campaign_id: int, **body: Any) -> Response:
    if SEND_CONFIG_FIELDS & body.keys():
        body.setdefault("expected_config_version", await _config_version(client, headers, campaign_id))
    # Só nos testes o client divide a sessão: o PATCH deixa o objeto expirado para a próxima leitura.
    response = await client.patch(f"/campaigns/{campaign_id}", headers=headers, json=body)
    campaign = await _session.get(Campaign, campaign_id)
    assert campaign is not None
    await _session.refresh(campaign)
    return response


def _assert_config_changed(response: Response) -> None:
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "campaign_config_changed"


async def test_new_campaign_starts_at_config_version_zero(  # A
    client: AsyncClient, headers: dict[str, str]
) -> None:
    created = await client.post(
        "/campaigns",
        headers=_with_key(headers),
        json={"name": "Com configuração", "rate_per_second": "2", "budget_cap_usd": "5"},
    )

    assert created.status_code == 201 and created.json()["config_version"] == 0
    listed = (await client.get("/campaigns", headers=headers)).json()["items"]
    assert [item["config_version"] for item in listed] == [0]


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"rate_per_second": "3.5"}, id="ritmo"),
        pytest.param({"send_window_start": "10:00:00", "send_window_end": "18:00:00"}, id="janela"),
        pytest.param({"budget_cap_usd": "12.50"}, id="orcamento"),
        pytest.param({"button_outcomes": {"0": "interest"}}, id="desfechos"),
    ],
)
async def test_each_send_setting_increments_the_version_once(  # B, C, D, E
    client: AsyncClient, headers: dict[str, str], change: dict[str, Any]
) -> None:
    campaign_id = await _create(client, headers)

    response = await _patch(client, headers, campaign_id, name="Outro nome", **change)

    assert response.status_code == 200, response.text
    assert response.json()["config_version"] == 1


@pytest.mark.parametrize(
    "edge",
    [
        pytest.param({"send_window_start": "10:00:00"}, id="inicio"),
        pytest.param({"send_window_end": "17:00:00"}, id="fim"),
    ],
)
async def test_window_edge_alone_counts_as_a_change(
    client: AsyncClient, headers: dict[str, str], edge: dict[str, str]
) -> None:
    campaign_id = await _create(client, headers, send_window_start="09:00:00", send_window_end="18:00:00")

    response = await _patch(client, headers, campaign_id, **edge)

    assert response.json()["config_version"] == 1


async def test_clearing_a_setting_counts_as_a_change(client: AsyncClient, headers: dict[str, str]) -> None:
    campaign_id = await _create(client, headers, rate_per_second="2", button_outcomes={"0": "sale"})

    assert (await _patch(client, headers, campaign_id, rate_per_second=None)).json()["config_version"] == 1
    assert (await _patch(client, headers, campaign_id, button_outcomes=None)).json()["config_version"] == 2


async def test_several_settings_in_one_patch_increment_once(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    campaign_id = await _create(client, headers)

    response = await _patch(client, headers, campaign_id, rate_per_second="3", budget_cap_usd="1")

    assert response.json()["config_version"] == 1


@pytest.mark.parametrize(
    ("first", "again"),
    [
        pytest.param({"rate_per_second": "2.50"}, {"rate_per_second": 2.5}, id="ritmo"),
        pytest.param({"budget_cap_usd": "10"}, {"budget_cap_usd": "10.00"}, id="orcamento"),
        pytest.param(
            {"send_window_start": "09:00", "send_window_end": "18:00"},
            {"send_window_start": "09:00:00", "send_window_end": "18:00:00"},
            id="janela",
        ),
        pytest.param(
            {"button_outcomes": {"0": "sale", "1": "other"}},
            {"button_outcomes": {"1": "other", "0": "sale"}},
            id="desfechos_em_outra_ordem",
        ),
    ],
)
async def test_repeating_the_same_patch_keeps_the_version(  # F
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    first: dict[str, Any],
    again: dict[str, Any],
) -> None:
    campaign_id = await _create(client, headers)
    assert (await _patch(client, headers, campaign_id, **first)).json()["config_version"] == 1

    assert (await _patch(client, headers, campaign_id, **first)).json()["config_version"] == 1
    assert (await _patch(client, headers, campaign_id, **again)).json()["config_version"] == 1


async def test_clearing_what_is_already_empty_keeps_the_version(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    campaign_id = await _create(client, headers)

    response = await _patch(
        client, headers, campaign_id, rate_per_second=None, budget_cap_usd=None, button_outcomes=None
    )

    assert response.status_code == 200 and response.json()["config_version"] == 0


async def test_name_and_description_are_not_send_settings(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    campaign_id = await _create(client, headers)

    response = await _patch(client, headers, campaign_id, name="Outro", description="Outra")

    assert response.status_code == 200 and response.json()["config_version"] == 0


async def test_returning_to_a_previous_config_never_reuses_its_version(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    campaign_id = await _create(client, headers, rate_per_second="2")
    await _patch(client, headers, campaign_id, rate_per_second="3")

    response = await _patch(client, headers, campaign_id, rate_per_second="2")

    assert response.json()["config_version"] == 2


async def test_refused_patch_keeps_the_version(client: AsyncClient, headers: dict[str, str]) -> None:
    campaign_id = await _create(client, headers)

    response = await _patch(
        client, headers, campaign_id, send_window_start="18:00:00", send_window_end="09:00:00"
    )

    assert response.status_code == 422
    assert await _config_version(client, headers, campaign_id) == 0


async def test_recipients_never_touch_the_config_version(  # G
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)

    await _upload(client, headers, campaign_id, [VALID_ROW])
    await _upload(client, headers, campaign_id, [HUGO_ROW], replace=True)

    assert await _version(client, headers, campaign_id) == 2
    assert await _config_version(client, headers, campaign_id) == 0


async def test_config_never_touches_the_recipients_version(
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])

    await _patch(client, headers, campaign_id, rate_per_second="3")

    assert await _version(client, headers, campaign_id) == 1


async def test_start_with_both_current_versions_records_them(  # H, O
    client: AsyncClient,
    db_session: AsyncSession,
    analyst: User,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    await _patch(client, headers, campaign_id, rate_per_second="3")

    response = await _start_with(client, headers, campaign_id, 1, config_version=1)

    assert response.status_code == 200, response.text
    assert (response.json()["config_version"], response.json()["approved_by"]) == (1, analyst.id)
    assert await _queued(db_session, campaign_id) == 1
    audits = list(
        await db_session.scalars(select(AuditLog.data).where(AuditLog.entity_id == str(campaign_id)))
    )
    assert any((data or {}).get("queued") == 1 and data["config_version"] == 1 for data in audits)
    assert any((data or {}).get("rate_per_second") == "3" and data["config_version"] == 1 for data in audits)


async def test_start_with_an_old_config_changes_nothing(  # I
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    await _patch(client, headers, campaign_id, budget_cap_usd="100")

    response = await _start_with(client, headers, campaign_id, 1, config_version=0)

    _assert_config_changed(response)
    assert response.json()["error"]["details"] == {"expected_config_version": 0, "config_version": 1}
    assert await _queued(db_session, campaign_id) == 0
    body = (await client.get(f"/campaigns/{campaign_id}", headers=headers)).json()
    assert (body["status"], body["approved_by"], body["estimated_cost_usd"]) == ("draft", None, None)
    transitions = await _audit_transitions(db_session, campaign_id)
    assert transitions == []


async def test_list_divergence_is_reported_first_when_both_changed(  # P
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    await _upload(client, headers, campaign_id, [HUGO_ROW], replace=True)
    await _patch(client, headers, campaign_id, rate_per_second="3")

    _assert_recipients_changed(await _start_with(client, headers, campaign_id, 1, config_version=0))

    assert await _queued(db_session, campaign_id) == 0


async def test_operator_cannot_start_even_with_both_versions(  # O
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    make_user: MakeUser,
    settings: Settings,
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    operator = auth_headers(await make_user(role=UserRole.OPERATOR), settings)

    assert (await _start_with(client, operator, campaign_id, 1)).status_code == 403
    refused = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=operator,
        json={"rate_per_second": "3", "expected_config_version": 0},
    )

    assert refused.status_code == 403
    assert await _config_version(client, headers, campaign_id) == 0
    assert await _queued(db_session, campaign_id) == 0


async def test_rollback_keeps_the_config_and_its_version(  # M
    client: AsyncClient,
    headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    campaign_id = await _create(client, headers, rate_per_second="2")

    async def failing_log_action(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("falha simulada depois de aplicar a configuração")

    monkeypatch.setattr("app.api.routes.campaigns.log_action", failing_log_action)
    with pytest.raises(RuntimeError, match="falha simulada"):
        await client.patch(
            f"/campaigns/{campaign_id}",
            headers=headers,
            json={"rate_per_second": "3", "expected_config_version": 0},
        )
    monkeypatch.undo()

    await _session.rollback()
    assert await _config_version(client, headers, campaign_id) == 0
    body = (await client.get(f"/campaigns/{campaign_id}", headers=headers)).json()
    assert Decimal(body["rate_per_second"]) == 2


async def test_scheduling_respects_the_config_version_and_freezes_it(  # N
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    await _patch(client, headers, campaign_id, rate_per_second="3")
    when = (datetime.now(UTC) + timedelta(hours=2)).isoformat()

    _assert_config_changed(
        await _start_with(client, headers, campaign_id, 1, config_version=0, scheduled_at=when)
    )

    assert await _queued(db_session, campaign_id) == 0
    body = (await client.get(f"/campaigns/{campaign_id}", headers=headers)).json()
    assert (body["status"], body["scheduled_at"]) == ("draft", None)

    scheduled = await _start_with(client, headers, campaign_id, 1, config_version=1, scheduled_at=when)
    assert scheduled.json()["status"] == "scheduled", scheduled.text
    late = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"rate_per_second": "4", "expected_config_version": 1},
    )
    assert late.status_code == 409 and late.json()["error"]["code"] == "campaign_not_draft"
    assert await _config_version(client, headers, campaign_id) == 1


async def _start_in(
    sessions: Any, campaign_id: int, analyst_id: int, settings: Settings, config_version: int = 0
) -> str:
    """Start numa sessão própria, como uma requisição real. Devolve o código da recusa, se houver."""
    async with sessions() as session:
        campaign = await session.get(Campaign, campaign_id)
        assert campaign is not None
        user = await _second_session_user(session, analyst_id)
        try:
            await campaign_service.start(
                session,
                campaign,
                user=user,
                settings=settings,
                expected_recipients_version=1,
                expected_config_version=config_version,
                scheduled_at=None,
            )
        except AppError as exc:
            return exc.code
        await session.commit()
        return "started"


async def _patch_in(sessions: Any, campaign_id: int, expected: int = 0, **changes: Any) -> str:
    async with sessions() as session:
        campaign = await session.get(Campaign, campaign_id)
        assert campaign is not None
        try:
            await campaign_service.update_draft(session, campaign, changes, expected_config_version=expected)
        except AppError as exc:
            return exc.code
        await session.commit()
        return "patched"


async def _stored_config(sessions: Any, campaign_id: int) -> tuple[Decimal | None, int, CampaignStatus]:
    async with sessions() as session:
        campaign = await session.get(Campaign, campaign_id)
        assert campaign is not None
        return campaign.rate_per_second, campaign.config_version, campaign.status


async def test_start_waiting_for_a_patch_sees_the_new_version_and_stops(  # K
    client: AsyncClient,
    db_session: AsyncSession,
    engine: AsyncEngine,
    analyst: User,
    headers: dict[str, str],
    settings: Settings,
    templates: dict[str, Template],
) -> None:
    """A aba A já passou pela rota quando o PATCH da aba B ainda segura a trava."""
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    analyst_id = analyst.id
    sessions = create_sessionmaker(engine)

    async with sessions() as patcher:
        campaign = await patcher.get(Campaign, campaign_id)
        assert campaign is not None
        await campaign_service.update_draft(
            patcher, campaign, {"rate_per_second": Decimal("3")}, expected_config_version=0
        )
        pending = asyncio.create_task(_start_in(sessions, campaign_id, analyst_id, settings))
        done, _ = await asyncio.wait({pending}, timeout=0.3)
        assert not done, "o start não pode comparar a versão antes de o PATCH terminar"
        await patcher.commit()

    assert await asyncio.wait_for(pending, timeout=5) == "campaign_config_changed"
    assert await _queued(db_session, campaign_id) == 0
    assert await _stored_config(sessions, campaign_id) == (Decimal("3.00"), 1, CampaignStatus.DRAFT)


async def test_patch_waiting_for_a_start_never_changes_the_campaign(  # L
    client: AsyncClient,
    db_session: AsyncSession,
    engine: AsyncEngine,
    analyst: User,
    headers: dict[str, str],
    settings: Settings,
    templates: dict[str, Template],
) -> None:
    """O PATCH leu a campanha ainda em draft; quando consegue a trava, ela já saiu de rascunho."""
    campaign_id = await _create(client, headers, rate_per_second="2")
    await _upload(client, headers, campaign_id, [VALID_ROW])
    analyst_id = analyst.id
    sessions = create_sessionmaker(engine)

    async with sessions() as starter:
        campaign = await starter.get(Campaign, campaign_id)
        assert campaign is not None
        user = await _second_session_user(starter, analyst_id)
        await campaign_service.start(
            starter,
            campaign,
            user=user,
            settings=settings,
            expected_recipients_version=1,
            expected_config_version=0,
            scheduled_at=None,
        )
        pending = asyncio.create_task(_patch_in(sessions, campaign_id, rate_per_second=Decimal("3")))
        done, _ = await asyncio.wait({pending}, timeout=0.3)
        assert not done, "o PATCH não pode avaliar o status antes de o start terminar"
        await starter.commit()

    assert await asyncio.wait_for(pending, timeout=5) == "campaign_not_draft"
    assert await _queued(db_session, campaign_id) == 1
    assert await _stored_config(sessions, campaign_id) == (Decimal("2.00"), 0, CampaignStatus.RUNNING)


@pytest.mark.parametrize("attempt", range(8))
async def test_patch_and_start_at_the_same_time_never_mix_configurations(  # K, L
    client: AsyncClient,
    db_session: AsyncSession,
    engine: AsyncEngine,
    analyst: User,
    headers: dict[str, str],
    settings: Settings,
    templates: dict[str, Template],
    attempt: int,
) -> None:
    """Sessões separadas: só existem dois desfechos, e nenhum deles dispara o que não foi revisado."""
    campaign_id = await _create(client, headers, rate_per_second="2")
    await _upload(client, headers, campaign_id, [VALID_ROW])
    analyst_id = analyst.id
    sessions = create_sessionmaker(engine)
    start = _start_in(sessions, campaign_id, analyst_id, settings)
    patch = _patch_in(sessions, campaign_id, rate_per_second=Decimal("3"))

    if attempt % 2:
        started, patched = await asyncio.gather(start, patch)
    else:
        patched, started = await asyncio.gather(patch, start)

    if started == "started":
        assert patched == "campaign_not_draft"
        assert await _queued(db_session, campaign_id) == 1
        assert await _stored_config(sessions, campaign_id) == (Decimal("2.00"), 0, CampaignStatus.RUNNING)
    else:
        assert (started, patched) == ("campaign_config_changed", "patched")
        assert await _queued(db_session, campaign_id) == 0
        assert await _stored_config(sessions, campaign_id) == (Decimal("3.00"), 1, CampaignStatus.DRAFT)


# ---------------- janela local e agendamento (F03.4-B2) ----------------

FUTURE_UTC = datetime(2099, 7, 1, 12, 0, tzinfo=UTC)  # quarta-feira, 09:00 em São Paulo
NOT_LOCAL_TIMES = [
    pytest.param("09:00:00-03:00", id="offset_brasil"),
    pytest.param("12:00:00Z", id="z"),
    pytest.param("12:00:00z", id="z_minusculo"),
    pytest.param("09:00+02:00", id="outro_offset"),
    pytest.param("09:00:00+00:00", id="offset_zero"),
    pytest.param(32400, id="segundos"),
    pytest.param(32400.5, id="segundos_fracionados"),
    pytest.param("09:00:00.5", id="fracao_de_segundo"),
    pytest.param("9:00", id="sem_zero_a_esquerda"),
    pytest.param("0900", id="sem_separador"),
    pytest.param("24:00", id="hora_inexistente"),
    pytest.param("", id="vazio"),
]


def _window_errors(response: Response) -> list[dict[str, Any]]:
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    return list(error["details"])


async def _campaign_body(client: AsyncClient, headers: dict[str, str], campaign_id: int) -> dict[str, Any]:
    body = (await client.get(f"/campaigns/{campaign_id}", headers=headers)).json()
    return dict(body)


@pytest.mark.parametrize(
    ("start", "end"),
    [
        pytest.param("09:00", "18:30", id="hh_mm"),
        pytest.param("09:00:00", "18:30:00", id="hh_mm_ss"),
    ],
)
async def test_window_accepts_local_time(  # A, B
    client: AsyncClient, headers: dict[str, str], start: str, end: str
) -> None:
    created = await client.post(
        "/campaigns",
        headers=_with_key(headers),
        json={"name": "Janela", "send_window_start": start, "send_window_end": end},
    )
    assert created.status_code == 201, created.text
    assert created.json()["send_window_start"] == "09:00:00"
    assert created.json()["send_window_end"] == "18:30:00"

    campaign_id = await _create(client, headers)
    patched = await _patch(client, headers, campaign_id, send_window_start=start, send_window_end=end)

    assert patched.status_code == 200, patched.text
    assert (patched.json()["send_window_start"], patched.json()["config_version"]) == ("09:00:00", 1)


async def test_window_can_still_be_cleared(client: AsyncClient, headers: dict[str, str]) -> None:
    campaign_id = await _create(client, headers, send_window_start="09:00", send_window_end="18:00")

    response = await _patch(client, headers, campaign_id, send_window_start=None, send_window_end=None)

    assert response.status_code == 200, response.text
    assert response.json()["send_window_start"] is None and response.json()["config_version"] == 1


@pytest.mark.parametrize("value", NOT_LOCAL_TIMES)
@pytest.mark.parametrize("field", ["send_window_start", "send_window_end"])
async def test_create_rejects_a_window_that_is_not_local_time(  # C, D, E
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], field: str, value: Any
) -> None:
    body = {"name": "Janela", "send_window_start": "09:00", "send_window_end": "18:00", field: value}

    errors = _window_errors(await client.post("/campaigns", headers=_with_key(headers), json=body))

    assert any(error["loc"][-1] == field for error in errors)
    assert await db_session.scalar(select(func.count()).select_from(Campaign)) == 0


@pytest.mark.parametrize("value", NOT_LOCAL_TIMES)
@pytest.mark.parametrize("field", ["send_window_start", "send_window_end"])
async def test_patch_with_an_invalid_window_changes_nothing(  # C, D, E, F
    client: AsyncClient, headers: dict[str, str], field: str, value: Any
) -> None:
    campaign_id = await _create(client, headers, send_window_start="09:00", send_window_end="18:00")
    before = await _campaign_body(client, headers, campaign_id)
    body = {"name": "Outro nome", "budget_cap_usd": "99", field: value}

    errors = _window_errors(await _patch(client, headers, campaign_id, **body))

    assert any(error["loc"][-1] == field for error in errors)
    assert await _campaign_body(client, headers, campaign_id) == before


async def test_window_error_explains_the_format_in_portuguese(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    campaign_id = await _create(client, headers)

    errors = _window_errors(await _patch(client, headers, campaign_id, send_window_start="12:00:00Z"))

    assert "HH:MM" in errors[0]["message"] and "sem fuso" in errors[0]["message"]


@pytest.mark.parametrize(
    "scheduled_at",
    [
        pytest.param("2099-07-01T09:00:00-03:00", id="sao_paulo"),
        pytest.param("2099-07-01T12:00:00Z", id="z"),
        pytest.param("2099-07-01T14:00:00+02:00", id="outro_offset"),
    ],
)
async def test_scheduled_at_is_stored_as_the_same_instant(  # G, H
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
    scheduled_at: str,
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])

    response = await _start(client, headers, campaign_id, scheduled_at=scheduled_at)

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "scheduled"
    assert datetime.fromisoformat(response.json()["scheduled_at"]) == FUTURE_UTC
    stored = await db_session.scalar(
        select(func.to_char(func.timezone("UTC", Campaign.scheduled_at), "YYYY-MM-DD HH24:MI:SS")).where(
            Campaign.id == campaign_id
        )
    )
    assert stored == "2099-07-01 12:00:00"
    (recipient,) = await _recipients(db_session, campaign_id)
    assert recipient.status is RecipientStatus.QUEUED and recipient.next_attempt_at == FUTURE_UTC


async def _assert_start_had_no_effect(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    campaign_id: int,
    before: dict[str, Any],
) -> None:
    assert await _campaign_body(client, headers, campaign_id) == before
    assert before["status"] == "draft" and before["approved_by"] is None
    assert before["started_at"] is None and before["scheduled_at"] is None
    assert await _audit_transitions(db_session, campaign_id) == []
    (recipient,) = await _recipients(db_session, campaign_id)
    assert recipient.status is RecipientStatus.DRAFT and recipient.next_attempt_at is None


@pytest.mark.parametrize(
    "scheduled_at",
    [
        pytest.param("2099-07-01T09:00:00", id="sem_fuso"),
        pytest.param("2099-07-01", id="so_data"),
        pytest.param("09:00:00-03:00", id="so_hora"),
        pytest.param(4086792000, id="timestamp"),
        pytest.param("4086792000", id="timestamp_em_texto"),
        pytest.param("amanhã", id="texto"),
    ],
)
async def test_scheduled_at_without_an_explicit_timezone_is_rejected(  # I
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
    scheduled_at: Any,
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    before = await _campaign_body(client, headers, campaign_id)

    response = await _start(client, headers, campaign_id, scheduled_at=scheduled_at)

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"
    assert response.json()["error"]["details"][0]["loc"][-1] == "scheduled_at"
    await _assert_start_had_no_effect(client, db_session, headers, campaign_id, before)


@pytest.mark.parametrize(
    "scheduled_at",
    [
        pytest.param("2020-01-01T09:00:00-03:00", id="offset"),
        pytest.param("2020-01-01T12:00:00Z", id="z"),
    ],
)
async def test_scheduled_at_in_the_past_has_no_effect(  # J
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
    scheduled_at: str,
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    before = await _campaign_body(client, headers, campaign_id)

    response = await _start(client, headers, campaign_id, scheduled_at=scheduled_at)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "scheduled_in_past"
    await _assert_start_had_no_effect(client, db_session, headers, campaign_id, before)


async def test_past_and_future_are_decided_by_the_instant_not_the_wall_clock(  # J
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    """Instante passado escrito em +14:00 parece futuro; futuro escrito em -11:00 parece passado."""
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    now = datetime.now(UTC)
    ahead, behind = timezone(timedelta(hours=14)), timezone(timedelta(hours=-11))

    past = await _start(
        client, headers, campaign_id, scheduled_at=(now - timedelta(minutes=5)).astimezone(ahead).isoformat()
    )
    future = await _start(
        client, headers, campaign_id, scheduled_at=(now + timedelta(hours=1)).astimezone(behind).isoformat()
    )

    assert past.json()["error"]["code"] == "scheduled_in_past"
    assert future.status_code == 200, future.text


@pytest.mark.parametrize(
    "body", [pytest.param({}, id="omitido"), pytest.param({"scheduled_at": None}, id="nulo")]
)
async def test_start_without_scheduled_at_keeps_starting_now(  # K
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    templates: dict[str, Template],
    analyst: User,
    body: dict[str, Any],
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])

    response = await _start(client, headers, campaign_id, **body)

    assert response.status_code == 200, response.text
    started = response.json()
    assert (started["status"], started["scheduled_at"]) == ("running", None)
    assert started["started_at"] is not None and started["approved_by"] == analyst.id
    assert await _audit_transitions(db_session, campaign_id) == [("draft", "running")]
    (recipient,) = await _recipients(db_session, campaign_id)
    assert recipient.status is RecipientStatus.QUEUED


async def test_scheduling_outside_the_window_waits_for_it_to_open(  # L
    client: AsyncClient,
    db_session: AsyncSession,
    engine: AsyncEngine,
    headers: dict[str, str],
    settings: Settings,
    templates: dict[str, Template],
) -> None:
    """Agendada para 07:00 local com janela 10:00–18:00: começa na hora, envia só quando a janela abre."""
    campaign_id = await _create(client, headers, send_window_start="10:00", send_window_end="18:00")
    await _upload(client, headers, campaign_id, [VALID_ROW])
    response = await _start(client, headers, campaign_id, scheduled_at="2099-07-01T07:00:00-03:00")
    assert response.status_code == 200, response.text

    worker = settings.model_copy(
        update={"mock_emit_webhooks": False, "send_rate_per_second": 10_000.0, "worker_batch_size": 5}
    )
    sessionmaker = create_sessionmaker(engine)
    moment = {"now": FUTURE_UTC}
    scheduler = Scheduler(sessionmaker, worker, clock=lambda: moment["now"])
    sender = Sender(sessionmaker, MockProvider(worker), worker, clock=lambda: moment["now"])

    observed = []
    for now in (
        datetime(2099, 7, 1, 9, 59, 59, tzinfo=UTC),  # 06:59:59 local: ainda agendada
        datetime(2099, 7, 1, 10, 0, tzinfo=UTC),  # 07:00 local: em andamento, janela fechada
        datetime(2099, 7, 1, 12, 59, 59, tzinfo=UTC),  # 09:59:59 local: janela fechada
        datetime(2099, 7, 1, 13, 0, tzinfo=UTC),  # 10:00 local: janela aberta
    ):
        moment["now"] = now
        await scheduler.start_due(now)
        await sender.run_once()
        (recipient,) = await _recipients(db_session, campaign_id)
        campaign = await _campaign_body(client, headers, campaign_id)
        observed.append((campaign["status"], recipient.status.value))

    assert observed == [
        ("scheduled", "queued"),
        ("running", "queued"),
        ("running", "queued"),
        ("running", "sent"),
    ]


# ---------------- concorrência no PATCH da configuração ----------------

OPT_OUT_BY_HAND = {"0": "interest", "1": "opt_out"}
OLD_OUTCOMES = {"0": "interest", "1": "other"}


async def _campaign(client: AsyncClient, headers: dict[str, str], campaign_id: int) -> dict[str, Any]:
    body: dict[str, Any] = (await client.get(f"/campaigns/{campaign_id}", headers=headers)).json()
    return body


async def _updates(session: AsyncSession, campaign_id: int) -> list[dict[str, Any]]:
    rows = await session.scalars(
        select(AuditLog.data).where(
            AuditLog.action == "campaign.update", AuditLog.entity_id == str(campaign_id)
        )
    )
    return list(rows)


@pytest.mark.parametrize(
    "field",
    ["rate_per_second", "send_window_start", "send_window_end", "budget_cap_usd", "button_outcomes"],
)
@pytest.mark.parametrize("version", ["ausente", None])
async def test_protected_field_needs_the_version_even_as_null(
    client: AsyncClient,
    headers: dict[str, str],
    field: str,
    version: Any,
) -> None:
    campaign_id = await _create(client, headers, button_outcomes=OLD_OUTCOMES)
    body: dict[str, Any] = {field: None}
    if version != "ausente":
        body["expected_config_version"] = version

    response = await client.patch(f"/campaigns/{campaign_id}", headers=headers, json=body)

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "validation_error"
    assert (await _campaign(client, headers, campaign_id))["button_outcomes"] == OLD_OUTCOMES


@pytest.mark.parametrize("version", [-1, True, False, "0", 0.0, 1.5, [0]])
async def test_invalid_version_is_refused_with_or_without_protected_fields(
    client: AsyncClient, headers: dict[str, str], version: Any
) -> None:
    campaign_id = await _create(client, headers)

    for body in ({"rate_per_second": "3"}, {"name": "Novo"}):
        response = await client.patch(
            f"/campaigns/{campaign_id}", headers=headers, json={**body, "expected_config_version": version}
        )
        assert response.status_code == 422, response.text

    stored = await _campaign(client, headers, campaign_id)
    assert stored["config_version"] == 0 and stored["rate_per_second"] is None


async def test_version_zero_is_a_valid_version(client: AsyncClient, headers: dict[str, str]) -> None:
    campaign_id = await _create(client, headers)

    response = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"rate_per_second": "3", "expected_config_version": 0},
    )

    assert response.status_code == 200, response.text
    assert response.json()["config_version"] == 1


async def test_clearing_a_field_with_null_is_protected_too(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    campaign_id = await _create(client, headers, budget_cap_usd="10")
    other_tab = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"budget_cap_usd": "20", "expected_config_version": 0},
    )
    assert other_tab.status_code == 200

    stale = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"budget_cap_usd": None, "expected_config_version": 0},
    )
    current = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"budget_cap_usd": None, "expected_config_version": 1},
    )

    _assert_config_changed(stale)
    assert current.status_code == 200 and current.json()["budget_cap_usd"] is None
    assert current.json()["config_version"] == 2


async def test_name_and_description_do_not_need_a_version(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str]
) -> None:
    campaign_id = await _create(client, headers)
    await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"rate_per_second": "3", "expected_config_version": 0},
    )

    response = await client.patch(
        f"/campaigns/{campaign_id}", headers=headers, json={"name": "Novo", "description": "Texto"}
    )

    assert response.status_code == 200, response.text
    assert (response.json()["name"], response.json()["description"]) == ("Novo", "Texto")
    assert response.json()["config_version"] == 1


async def test_name_with_an_old_version_is_not_a_conflict(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    campaign_id = await _create(client, headers)
    await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"rate_per_second": "3", "expected_config_version": 0},
    )

    response = await client.patch(
        f"/campaigns/{campaign_id}", headers=headers, json={"name": "Novo", "expected_config_version": 0}
    )

    assert response.status_code == 200, response.text
    assert response.json()["config_version"] == 1


async def test_name_with_a_stale_config_field_writes_nothing(
    client: AsyncClient, headers: dict[str, str]
) -> None:
    campaign_id = await _create(client, headers)
    await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"rate_per_second": "3", "expected_config_version": 0},
    )

    response = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"name": "Novo", "rate_per_second": "4", "expected_config_version": 0},
    )

    _assert_config_changed(response)
    stored = await _campaign(client, headers, campaign_id)
    assert stored["name"] != "Novo" and stored["rate_per_second"] == "3.00"


async def test_conflict_has_the_same_format_as_start(
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"rate_per_second": "3", "expected_config_version": 0},
    )

    patched = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"rate_per_second": "4", "expected_config_version": 0},
    )
    started = await _start_with(client, headers, campaign_id, 1, config_version=0)

    assert patched.status_code == started.status_code == 409
    assert patched.json() == started.json()
    assert patched.json()["error"]["details"] == {"expected_config_version": 0, "config_version": 1}


@pytest.mark.parametrize(
    "body",
    [{"rate_per_second": "10.00"}, {"budget_cap_usd": "5"}, {"send_window_start": "09:00:00"}],
)
async def test_equivalent_value_does_not_bump_nor_audit(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    body: dict[str, Any],
) -> None:
    campaign_id = await _create(
        client,
        headers,
        rate_per_second="10",
        budget_cap_usd="5.00",
        send_window_start="09:00",
        send_window_end="18:00",
    )

    response = await client.patch(
        f"/campaigns/{campaign_id}", headers=headers, json={**body, "expected_config_version": 0}
    )

    assert response.status_code == 200, response.text
    assert response.json()["config_version"] == 0
    assert await _updates(db_session, campaign_id) == []


async def test_audit_records_only_what_was_written(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str]
) -> None:
    campaign_id = await _create(client, headers, rate_per_second="2")

    stale = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"rate_per_second": "9", "expected_config_version": 7},
    )
    written = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"rate_per_second": "2.00", "budget_cap_usd": "4", "expected_config_version": 0},
    )

    _assert_config_changed(stale)
    assert written.status_code == 200
    updates = await _updates(db_session, campaign_id)
    assert len(updates) == 1
    assert updates[0]["budget_cap_usd"] == "4" and "rate_per_second" not in updates[0]
    assert updates[0]["config_version"] == 1


async def test_outside_draft_keeps_campaign_not_draft_even_with_an_old_version(
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    assert (await _start_with(client, headers, campaign_id, 1)).status_code == 200

    response = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"rate_per_second": "3", "expected_config_version": 99},
    )

    assert response.status_code == 409 and response.json()["error"]["code"] == "campaign_not_draft"


async def test_stale_tab_cannot_remove_a_manual_opt_out(  # Casos A e D
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers, button_outcomes=OLD_OUTCOMES)
    await _upload(client, headers, campaign_id, [VALID_ROW])
    read_by_tab_a = (await _campaign(client, headers, campaign_id))["config_version"]
    tab_b = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"button_outcomes": OPT_OUT_BY_HAND, "expected_config_version": read_by_tab_a},
    )
    assert tab_b.status_code == 200

    tab_a = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"button_outcomes": OLD_OUTCOMES, "expected_config_version": read_by_tab_a},
    )

    _assert_config_changed(tab_a)
    stored = await _campaign(client, headers, campaign_id)
    assert stored["button_outcomes"] == OPT_OUT_BY_HAND
    assert stored["config_version"] == read_by_tab_a + 1
    assert stored["recipients_version"] == 1


async def test_upload_never_touches_the_configuration(  # Caso A
    client: AsyncClient, headers: dict[str, str], templates: dict[str, Template]
) -> None:
    campaign_id = await _create(client, headers, button_outcomes=OPT_OUT_BY_HAND)

    await _upload(client, headers, campaign_id, [VALID_ROW])

    stored = await _campaign(client, headers, campaign_id)
    assert stored["button_outcomes"] == OPT_OUT_BY_HAND
    assert (stored["config_version"], stored["recipients_version"]) == (0, 1)


async def test_intentional_change_is_saved_and_versioned(  # Caso B
    client: AsyncClient, headers: dict[str, str]
) -> None:
    campaign_id = await _create(client, headers, button_outcomes=OLD_OUTCOMES)

    changed = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"button_outcomes": OPT_OUT_BY_HAND, "expected_config_version": 0},
    )
    repeated = await client.patch(
        f"/campaigns/{campaign_id}",
        headers=headers,
        json={"button_outcomes": OPT_OUT_BY_HAND, "expected_config_version": 1},
    )

    assert changed.json()["button_outcomes"] == OPT_OUT_BY_HAND and changed.json()["config_version"] == 1
    assert repeated.json()["config_version"] == 1


async def _stored_outcomes(sessions: Any, campaign_id: int) -> tuple[dict[str, str], int, int]:
    async with sessions() as session:
        campaign = await session.get(Campaign, campaign_id)
        assert campaign is not None
        return campaign.button_outcomes, campaign.config_version, campaign.recipients_version


@pytest.mark.parametrize("attempt", range(12))
async def test_concurrent_patches_have_one_winner(  # Caso C
    client: AsyncClient,
    engine: AsyncEngine,
    headers: dict[str, str],
    templates: dict[str, Template],
    attempt: int,
) -> None:
    """Sessões separadas, com a mesma versão lida: uma grava e a outra recebe o conflito, sem mistura."""
    campaign_id = await _create(client, headers, button_outcomes={"0": "interest"})
    await _upload(client, headers, campaign_id, [VALID_ROW])
    sessions = create_sessionmaker(engine)
    first = _patch_in(sessions, campaign_id, button_outcomes=OPT_OUT_BY_HAND)
    second = _patch_in(sessions, campaign_id, button_outcomes=OLD_OUTCOMES)

    results = await asyncio.gather(first, second) if attempt % 2 else await asyncio.gather(second, first)

    assert sorted(results) == ["campaign_config_changed", "patched"]
    outcomes, config_version, recipients_version = await _stored_outcomes(sessions, campaign_id)
    assert config_version == 1 and recipients_version == 1
    assert outcomes in (OPT_OUT_BY_HAND, OLD_OUTCOMES)


async def test_patch_waits_for_the_lock_and_then_sees_the_new_version(  # Caso C
    client: AsyncClient, engine: AsyncEngine, headers: dict[str, str]
) -> None:
    """Determinístico: a segunda sessão só compara depois do commit da primeira."""
    campaign_id = await _create(client, headers, button_outcomes=OLD_OUTCOMES)
    sessions = create_sessionmaker(engine)

    async with sessions() as winner:
        campaign = await winner.get(Campaign, campaign_id)
        assert campaign is not None
        await campaign_service.update_draft(
            winner, campaign, {"button_outcomes": OPT_OUT_BY_HAND}, expected_config_version=0
        )
        pending = asyncio.create_task(_patch_in(sessions, campaign_id, button_outcomes={"0": "other"}))
        done, _ = await asyncio.wait({pending}, timeout=0.3)
        assert not done, "o PATCH não pode comparar a versão antes de a outra transação terminar"
        await winner.commit()

    assert await asyncio.wait_for(pending, timeout=5) == "campaign_config_changed"
    assert await _stored_outcomes(sessions, campaign_id) == (OPT_OUT_BY_HAND, 1, 0)


async def test_repeated_conflicts_resolve_one_at_a_time(  # Caso C
    client: AsyncClient, engine: AsyncEngine, headers: dict[str, str]
) -> None:
    """Quem perde relê a versão e tenta de novo: cada rodada tem um vencedor, e a versão sobe uma vez."""
    campaign_id = await _create(client, headers)
    sessions = create_sessionmaker(engine)

    for version in range(6):
        results = await asyncio.gather(
            _patch_in(
                sessions, campaign_id, expected=version, button_outcomes={"0": "interest", "1": f"{version}"}
            ),
            _patch_in(
                sessions, campaign_id, expected=version, button_outcomes={"0": "other", "1": f"{version}"}
            ),
        )
        assert sorted(results) == ["campaign_config_changed", "patched"]

    _, config_version, _ = await _stored_outcomes(sessions, campaign_id)
    assert config_version == 6
