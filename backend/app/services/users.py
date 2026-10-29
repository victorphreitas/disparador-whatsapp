"""Regras de usuários: criação, busca e bootstrap idempotente do admin."""

from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.security import hash_password, verify_password
from app.models import User
from app.models.enums import UserRole
from app.services.audit import log_action


def normalize_email(email: str) -> str:
    return email.strip().lower()


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    result = await session.scalars(select(User).where(User.email == normalize_email(email)))
    return result.one_or_none()


async def create_user(
    session: AsyncSession,
    *,
    email: str,
    name: str,
    password: str,
    role: UserRole,
    created_by: User | None,
) -> User:
    if await get_user_by_email(session, email) is not None:
        raise AppError("email_taken", "Já existe um usuário com este e-mail.", status_code=409)
    user = User(
        email=normalize_email(email), name=name.strip(), password_hash=hash_password(password), role=role
    )
    session.add(user)
    await session.flush()
    await log_action(session, created_by, "user.create", "user", user.id, {"email": user.email, "role": role})
    return user


AdminResult = Literal["created", "updated", "unchanged"]


async def upsert_admin(
    session: AsyncSession, *, email: str, password: str, name: str
) -> tuple[User, AdminResult]:
    """Cria o admin ou o deixa igual ao .env (papel admin, ativo, senha e nome). Rodar 2x não duplica."""
    user = await get_user_by_email(session, email)
    if user is None:
        user = User(
            email=normalize_email(email),
            name=name.strip(),
            password_hash=hash_password(password),
            role=UserRole.ADMIN,
            is_active=True,
        )
        session.add(user)
        await session.flush()
        await log_action(session, None, "user.admin_bootstrap", "user", user.id, {"result": "created"})
        return user, "created"

    changes: list[str] = []
    if user.name != name.strip():
        user.name = name.strip()
        changes.append("name")
    if user.role is not UserRole.ADMIN:
        user.role = UserRole.ADMIN
        changes.append("role")
    if not user.is_active:
        user.is_active = True
        changes.append("is_active")
    if not verify_password(password, user.password_hash):
        user.password_hash = hash_password(password)
        changes.append("password")
    if not changes:
        return user, "unchanged"
    await session.flush()
    await log_action(
        session, None, "user.admin_bootstrap", "user", user.id, {"result": "updated", "changes": changes}
    )
    return user, "updated"
