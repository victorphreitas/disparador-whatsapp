from typing import Any

import httpx
import pytest
import respx
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import AuditLog, Template
from app.models.enums import Provider, TemplateCategory, TemplateStatus, UserRole
from app.providers.errors import error_from_exception
from app.providers.factory import get_whatsapp_provider
from app.providers.meta_cloud import MetaCloudProvider
from app.providers.mock import MOCK_TEMPLATES, MockProvider
from app.providers.types import ProviderRequestError, ProviderTemplate
from app.services.templates import seed_mock_templates, sync_templates
from tests.conftest import MakeUser, auth_headers
from tests.helpers import META_SETTINGS, build_settings


class FakeProvider:
    """Provedor com lista de templates controlada pelo teste."""

    name = "mock"

    def __init__(self, templates: list[ProviderTemplate]) -> None:
        self.templates = list(templates)
        self.fail = False

    async def list_templates(self) -> list[ProviderTemplate]:
        if self.fail:
            raise ProviderRequestError(error_from_exception(httpx.ConnectError("fora do ar")))
        return list(self.templates)


async def _count(session: AsyncSession) -> int:
    return (await session.scalar(select(func.count()).select_from(Template))) or 0


async def _by_name(session: AsyncSession) -> dict[str, Template]:
    rows = await session.scalars(select(Template).execution_options(populate_existing=True))
    return {t.name: t for t in rows}


# ---------------- serviço ----------------


async def test_sync_creates_parses_and_is_idempotent(db_session: AsyncSession) -> None:
    provider = FakeProvider(MOCK_TEMPLATES)
    first = await sync_templates(db_session, provider)
    await db_session.commit()
    assert len(first.created) == 3 and first.updated == [] and first.missing == []

    templates = await _by_name(db_session)
    convite = templates["convite_evento_fotos"]
    assert convite.header_type == "IMAGE"
    assert (convite.header_param_count, convite.body_param_count) == (1, 3)
    assert [b["text"] for b in convite.buttons] == ["Quero minhas fotos", "Agora não", "Parar promoções"]
    assert convite.synced_at is not None
    first_synced = convite.synced_at

    second = await sync_templates(db_session, provider)
    await db_session.commit()
    assert second.created == [] and len(second.updated) == 3 and second.missing == []
    assert await _count(db_session) == 3
    assert (await _by_name(db_session))["convite_evento_fotos"].synced_at >= first_synced  # type: ignore[operator]


async def test_removed_template_becomes_unknown_and_comes_back(db_session: AsyncSession) -> None:
    provider = FakeProvider(MOCK_TEMPLATES)
    await sync_templates(db_session, provider)
    await db_session.commit()

    provider.templates = MOCK_TEMPLATES[:2]
    result = await sync_templates(db_session, provider)
    await db_session.commit()
    assert result.missing == ["reativacao_cliente (pt_BR)"]
    templates = await _by_name(db_session)
    assert templates["reativacao_cliente"].status is TemplateStatus.UNKNOWN  # não apagado
    assert await _count(db_session) == 3

    # rodar de novo não "some" outra vez
    assert (await sync_templates(db_session, provider)).missing == []

    provider.templates = list(MOCK_TEMPLATES)
    await sync_templates(db_session, provider)
    await db_session.commit()
    assert (await _by_name(db_session))["reativacao_cliente"].status is TemplateStatus.APPROVED


async def test_sync_updates_changed_fields(db_session: AsyncSession) -> None:
    provider = FakeProvider(MOCK_TEMPLATES)
    await sync_templates(db_session, provider)
    provider.templates[1] = MOCK_TEMPLATES[1].model_copy(
        update={"status": TemplateStatus.PAUSED, "quality": "RED", "category": TemplateCategory.UTILITY}
    )
    await sync_templates(db_session, provider)
    await db_session.commit()
    oferta = (await _by_name(db_session))["oferta_produto"]
    assert (oferta.status, oferta.quality, oferta.category) == ("PAUSED", "RED", "UTILITY")


async def test_sync_only_touches_its_own_provider(db_session: AsyncSession) -> None:
    db_session.add(
        Template(
            provider=Provider.META,
            name="hello_world",
            language="en_US",
            category=TemplateCategory.UTILITY,
            status=TemplateStatus.APPROVED,
        )
    )
    await db_session.commit()
    result = await sync_templates(db_session, FakeProvider([]))
    await db_session.commit()
    assert result.missing == []
    assert (await _by_name(db_session))["hello_world"].status is TemplateStatus.APPROVED


async def test_seed_mock_templates_only_when_empty(db_session: AsyncSession) -> None:
    provider = MockProvider(build_settings())
    seeded = await seed_mock_templates(db_session, provider)
    assert seeded is not None and len(seeded.created) == 3
    assert await seed_mock_templates(db_session, provider) is None
    assert await _count(db_session) == 3


# ---------------- rotas ----------------


@pytest.fixture
def fake_provider(app: FastAPI) -> FakeProvider:
    provider = FakeProvider(MOCK_TEMPLATES)
    app.dependency_overrides[get_whatsapp_provider] = lambda: provider
    return provider


async def test_sync_route_requires_analyst(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, fake_provider: FakeProvider
) -> None:
    operator = await make_user(UserRole.OPERATOR)
    response = await client.post("/templates/sync", headers=auth_headers(operator, test_settings))
    assert response.status_code == 403


async def test_sync_list_get_and_filters(
    client: AsyncClient,
    make_user: MakeUser,
    test_settings: Settings,
    fake_provider: FakeProvider,
    db_session: AsyncSession,
) -> None:
    analyst = await make_user(UserRole.ANALYST)
    headers = auth_headers(analyst, test_settings)

    synced = await client.post("/templates/sync", headers=headers)
    assert synced.status_code == 200
    assert synced.json()["provider"] == "mock" and len(synced.json()["created"]) == 3
    audit = (await db_session.scalars(select(AuditLog).where(AuditLog.action == "templates.sync"))).one()
    assert audit.user_id == analyst.id

    operator = await make_user(UserRole.OPERATOR)
    op_headers = auth_headers(operator, test_settings)
    listed = (await client.get("/templates", headers=op_headers)).json()
    assert [t["name"] for t in listed] == ["convite_evento_fotos", "oferta_produto", "reativacao_cliente"]
    assert listed[0]["header_type"] == "IMAGE" and listed[0]["body_param_count"] == 3

    for query, expected in (
        ({"status": "APPROVED"}, 3),
        ({"status": "PAUSED"}, 0),
        ({"category": "MARKETING", "provider": "mock"}, 3),
        ({"provider": "meta"}, 0),
    ):
        assert len((await client.get("/templates", headers=op_headers, params=query)).json()) == expected
    assert (await client.get("/templates", headers=op_headers, params={"status": "XYZ"})).status_code == 422

    detail = await client.get(f"/templates/{listed[0]['id']}", headers=op_headers)
    assert detail.status_code == 200
    assert detail.json()["issues"] == []
    assert detail.json()["components"][0]["format"] == "IMAGE"
    assert (await client.get("/templates/999999", headers=op_headers)).status_code == 404


async def test_sync_route_provider_error(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, fake_provider: FakeProvider
) -> None:
    fake_provider.fail = True
    analyst = await make_user(UserRole.ANALYST)
    response = await client.post("/templates/sync", headers=auth_headers(analyst, test_settings))
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "provider_error"


async def test_preview_route(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, db_session: AsyncSession
) -> None:
    await sync_templates(db_session, FakeProvider(MOCK_TEMPLATES))
    await db_session.commit()
    convite = (await _by_name(db_session))["convite_evento_fotos"]
    headers = auth_headers(await make_user(UserRole.OPERATOR), test_settings)

    ok: dict[str, Any] = (
        await client.post(
            f"/templates/{convite.id}/preview",
            headers=headers,
            json={"params": ["Ana", "Bodytech", "sábado"], "header_value": "https://exemplo.com/f.jpg"},
        )
    ).json()
    assert ok["valid"] is True and ok["errors"] == [] and ok["issues"] == []
    assert ok["preview"]["body"].startswith("Oi, Ana! Separamos as fotos do evento na Bodytech")
    assert ok["preview"]["header"] == {"type": "IMAGE", "value": "https://exemplo.com/f.jpg"}

    bad = (
        await client.post(f"/templates/{convite.id}/preview", headers=headers, json={"params": ["Ana"]})
    ).json()
    assert bad["valid"] is False
    assert "O template espera 3 parâmetro(s) no texto, mas recebeu 1." in bad["errors"]
    assert "O header de imagem precisa de uma URL." in bad["errors"]

    convite.status = TemplateStatus.PAUSED
    await db_session.commit()
    paused = (
        await client.post(
            f"/templates/{convite.id}/preview",
            headers=headers,
            json={"params": ["Ana", "B", "C"], "header_value": "https://exemplo.com/f.jpg"},
        )
    ).json()
    assert paused["errors"] == [] and paused["valid"] is False
    assert paused["issues"] == ["Template não está aprovado (status PAUSED)."]
    assert (await client.post("/templates/999999/preview", headers=headers, json={})).status_code == 404


async def test_templates_require_authentication(client: AsyncClient) -> None:
    assert (await client.get("/templates")).status_code == 401


# ---------------- paginação e transação ----------------

GRAPH = "https://graph.facebook.com/v24.0/WABA_ID/message_templates"


def _graph_template(name: str, status: str = "APPROVED") -> dict[str, Any]:
    return {"name": name, "language": "pt_BR", "category": "MARKETING", "status": status, "components": []}


def _mock_pages(page1: list[dict[str, Any]], page2: Any) -> None:
    page2_url = f"{GRAPH}?after=P2"
    respx.get(GRAPH, params={"limit": "100"}).respond(
        200, json={"data": page1, "paging": {"cursors": {"after": "P2"}, "next": page2_url}}
    )
    if isinstance(page2, Exception):
        respx.get(page2_url).mock(side_effect=page2)
    else:
        respx.get(page2_url).respond(**page2)


@respx.mock
async def test_failure_in_the_middle_of_pagination_changes_nothing(db_session: AsyncSession) -> None:
    async with httpx.AsyncClient() as http:
        meta = MetaCloudProvider(build_settings(**META_SETTINGS), http)
        _mock_pages(
            [_graph_template("a"), _graph_template("b")],
            {"status_code": 200, "json": {"data": [_graph_template("c")]}},
        )
        first = await sync_templates(db_session, meta)
        await db_session.commit()
        assert len(first.created) == 3

        # 2ª sincronização: a página 1 traz "a" PAUSED (e não traz "b"/"c"); a página 2 falha.
        respx.routes.clear()
        _mock_pages(
            [_graph_template("a", "PAUSED")], {"status_code": 500, "json": {"error": {"code": 131000}}}
        )
        with pytest.raises(ProviderRequestError):
            await sync_templates(db_session, meta)
        await db_session.rollback()

        respx.routes.clear()
        _mock_pages([_graph_template("a", "PAUSED")], httpx.ReadTimeout("lento"))
        with pytest.raises(ProviderRequestError):
            await sync_templates(db_session, meta)
        await db_session.rollback()

    templates = await _by_name(db_session)
    # Nada foi marcado UNKNOWN e a página 1 (parcial) não foi aplicada.
    assert {name: t.status for name, t in templates.items()} == {
        "a": "APPROVED",
        "b": "APPROVED",
        "c": "APPROVED",
    }


@respx.mock
async def test_pagination_beyond_limit_aborts_instead_of_truncating(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.providers.meta_cloud.MAX_TEMPLATE_PAGES", 1)
    async with httpx.AsyncClient() as http:
        meta = MetaCloudProvider(build_settings(**META_SETTINGS), http)
        _mock_pages([_graph_template("a")], {"status_code": 200, "json": {"data": [_graph_template("b")]}})
        with pytest.raises(ProviderRequestError, match="páginas"):
            await sync_templates(db_session, meta)
    await db_session.rollback()
    assert await _count(db_session) == 0


async def test_sync_route_is_all_or_nothing(
    app: FastAPI, make_user: MakeUser, test_settings: Settings, db_session: AsyncSession
) -> None:
    provider = FakeProvider(MOCK_TEMPLATES)
    app.dependency_overrides[get_whatsapp_provider] = lambda: provider
    headers = auth_headers(await make_user(UserRole.ANALYST), test_settings)
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.post("/templates/sync", headers=headers)).status_code == 200

        # Lista nova: muda status de um, omite outro (viraria UNKNOWN) e traz um que o banco recusa
        # (idioma maior que a coluna). Nada disso pode ficar gravado.
        broken = ProviderTemplate(
            name="novo",
            language="x" * 40,
            category=TemplateCategory.MARKETING,
            status=TemplateStatus.APPROVED,
        )
        provider.templates = [
            MOCK_TEMPLATES[0].model_copy(update={"status": TemplateStatus.PAUSED}),
            MOCK_TEMPLATES[1],
            broken,
        ]
        response = await client.post("/templates/sync", headers=headers)
        assert response.status_code == 500
        assert response.json()["error"]["code"] == "internal_error"

    templates = await _by_name(db_session)
    assert set(templates) == {"convite_evento_fotos", "oferta_produto", "reativacao_cliente"}
    assert all(t.status is TemplateStatus.APPROVED for t in templates.values())
    sync_logs = (await db_session.scalars(select(AuditLog).where(AuditLog.action == "templates.sync"))).all()
    assert len(sync_logs) == 1  # só a sincronização que deu certo


async def test_preview_of_unsupported_template_is_not_valid(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, db_session: AsyncSession
) -> None:
    flow = ProviderTemplate(
        name="com_flow",
        language="pt_BR",
        category=TemplateCategory.MARKETING,
        status=TemplateStatus.APPROVED,
        components=[
            {"type": "BODY", "text": "Oi {{1}}"},
            {"type": "BUTTONS", "buttons": [{"type": "FLOW", "text": "Abrir"}]},
        ],
    )
    await sync_templates(db_session, FakeProvider([flow]))
    await db_session.commit()
    template_id = (await _by_name(db_session))["com_flow"].id
    headers = auth_headers(await make_user(), test_settings)
    body = (
        await client.post(f"/templates/{template_id}/preview", headers=headers, json={"params": ["Ana"]})
    ).json()
    assert body["errors"] == []
    assert body["valid"] is False
    assert body["issues"] == ["Recurso não suportado pelo disparador: botão 0 do tipo FLOW."]
