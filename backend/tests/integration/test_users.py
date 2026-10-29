from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import AuditLog, User
from app.models.enums import UserRole
from tests.conftest import MakeUser, auth_headers


async def test_only_admin_manages_users(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings
) -> None:
    for role in (UserRole.OPERATOR, UserRole.ANALYST):
        user = await make_user(role)
        response = await client.get("/users", headers=auth_headers(user, test_settings))
        assert response.status_code == 403


async def test_admin_creates_lists_and_updates_users(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, db_session: AsyncSession
) -> None:
    admin = await make_user(UserRole.ADMIN)
    headers = auth_headers(admin, test_settings)

    created = await client.post(
        "/users",
        headers=headers,
        json={"email": "Joao@Exemplo.com", "name": "João", "password": "senha-forte-123", "role": "analyst"},
    )
    assert created.status_code == 201
    body = created.json()
    assert body["email"] == "joao@exemplo.com"
    assert body["role"] == "analyst"
    assert "password" not in body and "password_hash" not in body

    duplicate = await client.post(
        "/users",
        headers=headers,
        json={"email": "joao@exemplo.com", "name": "Outro", "password": "senha-forte-123"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "email_taken"

    listed = await client.get("/users", headers=headers)
    assert [u["email"] for u in listed.json()] == [admin.email, "joao@exemplo.com"]

    patched = await client.patch(
        f"/users/{body['id']}", headers=headers, json={"is_active": False, "role": "operator"}
    )
    assert patched.status_code == 200
    assert patched.json()["is_active"] is False
    assert patched.json()["role"] == "operator"

    actions = (await db_session.scalars(select(AuditLog.action).order_by(AuditLog.id))).all()
    assert actions == ["user.create", "user.update"]
    update_log = (await db_session.scalars(select(AuditLog).where(AuditLog.action == "user.update"))).one()
    assert update_log.user_id == admin.id
    assert update_log.data["role"] == {"from": "analyst", "to": "operator"}


async def test_validation_errors(client: AsyncClient, make_user: MakeUser, test_settings: Settings) -> None:
    admin = await make_user(UserRole.ADMIN)
    response = await client.post(
        "/users",
        headers=auth_headers(admin, test_settings),
        json={"email": "sem-arroba", "name": "X", "password": "curta", "role": "chefe"},
    )
    assert response.status_code == 422
    fields = {tuple(err["loc"])[-1] for err in response.json()["error"]["details"]}
    assert {"email", "password", "role"} <= fields


async def test_admin_cannot_lock_themselves_out(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, db_session: AsyncSession
) -> None:
    admin = await make_user(UserRole.ADMIN)
    headers = auth_headers(admin, test_settings)
    for payload in ({"is_active": False}, {"role": "operator"}):
        response = await client.patch(f"/users/{admin.id}", headers=headers, json=payload)
        assert response.status_code == 409
    await db_session.refresh(admin)
    assert admin.is_active and admin.role is UserRole.ADMIN


async def test_patch_unknown_user(client: AsyncClient, make_user: MakeUser, test_settings: Settings) -> None:
    admin = await make_user(UserRole.ADMIN)
    response = await client.patch(
        "/users/999999", headers=auth_headers(admin, test_settings), json={"name": "X"}
    )
    assert response.status_code == 404


async def test_password_change_allows_new_login(
    client: AsyncClient, make_user: MakeUser, test_settings: Settings, db_session: AsyncSession
) -> None:
    admin = await make_user(UserRole.ADMIN)
    user = await make_user(email="op@exemplo.com")
    await client.patch(
        f"/users/{user.id}", headers=auth_headers(admin, test_settings), json={"password": "nova-senha-456"}
    )
    response = await client.post(
        "/auth/token", data={"username": "op@exemplo.com", "password": "nova-senha-456"}
    )
    assert response.status_code == 200
    assert (await db_session.scalars(select(User).where(User.email == "op@exemplo.com"))).one()
