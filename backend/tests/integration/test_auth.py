from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import AnalystUser
from app.core.config import Settings
from app.core.security import create_access_token
from app.models import AuditLog
from app.models.enums import UserRole
from tests.conftest import DEFAULT_PASSWORD, MakeUser, auth_headers


async def login(
    client: AsyncClient, email: str, password: str = DEFAULT_PASSWORD
) -> tuple[int, dict[str, Any]]:
    response = await client.post("/auth/token", data={"username": email, "password": password})
    return response.status_code, response.json()


async def test_login_ok_and_me(client: AsyncClient, make_user: MakeUser, db_session: AsyncSession) -> None:
    user = await make_user(UserRole.ANALYST, email="ana@exemplo.com")
    status, body = await login(client, "  ANA@exemplo.com ")
    assert status == 200
    assert body["token_type"] == "bearer"
    assert body["expires_in"] > 0

    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["email"] == "ana@exemplo.com"
    assert me.json()["role"] == "analyst"

    audit = (await db_session.scalars(select(AuditLog).where(AuditLog.action == "auth.login"))).one()
    assert audit.user_id == user.id


async def test_login_wrong_password_and_unknown_email(client: AsyncClient, make_user: MakeUser) -> None:
    await make_user(email="ana@exemplo.com")
    for email, password in (("ana@exemplo.com", "errada-123"), ("ninguem@exemplo.com", DEFAULT_PASSWORD)):
        status, body = await login(client, email, password)
        assert status == 401
        assert body["error"]["message"] == "E-mail ou senha inválidos."


async def test_login_inactive_user(client: AsyncClient, make_user: MakeUser) -> None:
    await make_user(email="inativo@exemplo.com", is_active=False)
    status, body = await login(client, "inativo@exemplo.com")
    assert status == 403
    assert body["error"]["message"] == "Usuário desativado."


async def test_login_rate_limit(client: AsyncClient, make_user: MakeUser) -> None:
    await make_user(email="ana@exemplo.com")
    for _ in range(5):
        status, _body = await login(client, "ana@exemplo.com", "errada-123")
        assert status == 401
    response = await client.post(
        "/auth/token", data={"username": "ana@exemplo.com", "password": DEFAULT_PASSWORD}
    )
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "too_many_requests"
    assert int(response.headers["retry-after"]) > 0


async def test_me_requires_token(client: AsyncClient) -> None:
    response = await client.get("/auth/me")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["error"]["message"] == "Não autenticado."

    response = await client.get("/auth/me", headers={"Authorization": "Bearer lixo"})
    assert response.status_code == 401
    assert response.json()["error"]["message"] == "Token inválido."


async def test_expired_token(client: AsyncClient, make_user: MakeUser, test_settings: Settings) -> None:
    user = await make_user()
    token = create_access_token(
        user.id,
        user.role,
        test_settings,
        expires_delta=timedelta(minutes=5),
        now=datetime.now(UTC) - timedelta(hours=1),
    )
    response = await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    assert response.json()["error"]["message"] == "Sessão expirada. Faça login novamente."


async def test_deactivated_user_token_stops_working(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, db_session: AsyncSession
) -> None:
    user = await make_user()
    headers = auth_headers(user, test_settings)
    assert (await client.get("/auth/me", headers=headers)).status_code == 200
    user.is_active = False
    await db_session.commit()
    assert (await client.get("/auth/me", headers=headers)).status_code == 401


async def test_require_roles_blocks_operator_on_analyst_route(
    app: FastAPI, client: AsyncClient, make_user: MakeUser, test_settings: Settings
) -> None:
    @app.post("/_test/analyst-only")
    async def analyst_only(user: AnalystUser) -> dict[str, str]:
        return {"role": user.role}

    operator = await make_user(UserRole.OPERATOR)
    analyst = await make_user(UserRole.ANALYST)
    admin = await make_user(UserRole.ADMIN)

    denied = await client.post("/_test/analyst-only", headers=auth_headers(operator, test_settings))
    assert denied.status_code == 403
    assert denied.json()["error"] == {
        "code": "forbidden",
        "message": "Você não tem permissão para esta ação.",
        "details": None,
    }
    for user in (analyst, admin):
        allowed = await client.post("/_test/analyst-only", headers=auth_headers(user, test_settings))
        assert allowed.status_code == 200


async def test_openapi_has_oauth2_password_flow(client: AsyncClient) -> None:
    schema = (await client.get("/openapi.json")).json()
    scheme = schema["components"]["securitySchemes"]["OAuth2PasswordBearer"]
    assert scheme["flows"]["password"]["tokenUrl"] == "/auth/token"
    assert schema["paths"]["/users"]["get"]["security"] == [{"OAuth2PasswordBearer": []}]
