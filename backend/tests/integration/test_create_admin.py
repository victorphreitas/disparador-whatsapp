import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import verify_password
from app.models import AuditLog, User
from app.models.enums import UserRole
from app.services.users import upsert_admin
from scripts.create_admin import run, validate_admin_settings


async def _count_users(session: AsyncSession) -> int:
    return (await session.scalar(select(func.count()).select_from(User))) or 0


async def test_upsert_admin_is_idempotent(db_session: AsyncSession) -> None:
    kwargs = {"email": "Admin@Exemplo.com", "password": "senha-forte-123", "name": "Victor"}
    user, result = await upsert_admin(db_session, **kwargs)
    await db_session.commit()
    assert result == "created"
    assert user.email == "admin@exemplo.com"
    assert user.role is UserRole.ADMIN

    again, result = await upsert_admin(db_session, **kwargs)
    await db_session.commit()
    assert result == "unchanged"
    assert again.id == user.id
    assert await _count_users(db_session) == 1


async def test_upsert_admin_repairs_existing_user(db_session: AsyncSession) -> None:
    user, _ = await upsert_admin(
        db_session, email="admin@exemplo.com", password="senha-forte-123", name="Victor"
    )
    user.role = UserRole.OPERATOR
    user.is_active = False
    await db_session.commit()

    updated, result = await upsert_admin(
        db_session, email="admin@exemplo.com", password="nova-senha-456", name="Victor Freitas"
    )
    await db_session.commit()
    assert result == "updated"
    assert updated.role is UserRole.ADMIN and updated.is_active
    assert updated.name == "Victor Freitas"
    assert verify_password("nova-senha-456", updated.password_hash)
    assert await _count_users(db_session) == 1
    logs = (await db_session.scalars(select(AuditLog).order_by(AuditLog.id))).all()
    assert [log.data["result"] for log in logs] == ["created", "updated"]
    assert set(logs[1].data["changes"]) == {"name", "role", "is_active", "password"}


async def test_script_run_twice(test_settings: Settings, db_session: AsyncSession) -> None:
    settings = test_settings.model_copy(
        update={
            "admin_email": "boot@exemplo.com",
            "admin_name": "Boot",
            "admin_password": test_settings.admin_password,
        }
    )
    if validate_admin_settings(settings):
        pytest.skip("ADMIN_* do .env inválidos para este teste")
    assert await run(settings) == "created"
    assert await run(settings) == "unchanged"
    assert await _count_users(db_session) == 1


def test_validate_admin_settings(test_settings: Settings) -> None:
    bad = test_settings.model_copy(
        update={
            "admin_email": "",
            "admin_name": " ",
            "admin_password": test_settings.admin_password.__class__("123"),
        }
    )
    assert len(validate_admin_settings(bad)) == 3
