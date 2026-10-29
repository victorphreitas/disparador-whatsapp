"""Gestão de usuários (somente admin)."""

from fastapi import APIRouter, status
from sqlalchemy import select

from app.api.deps import AdminUser, SessionDep
from app.core.errors import AppError
from app.core.security import hash_password
from app.models import User
from app.schemas.users import UserCreate, UserOut, UserUpdate
from app.services.audit import log_action
from app.services.users import create_user

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=list[UserOut])
async def list_users(_admin: AdminUser, session: SessionDep) -> list[UserOut]:
    users = await session.scalars(select(User).order_by(User.id))
    return [UserOut.model_validate(user) for user in users]


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create(body: UserCreate, admin: AdminUser, session: SessionDep) -> UserOut:
    user = await create_user(
        session, email=body.email, name=body.name, password=body.password, role=body.role, created_by=admin
    )
    await session.commit()
    return UserOut.model_validate(user)


@router.patch("/{user_id}", response_model=UserOut)
async def update(user_id: int, body: UserUpdate, admin: AdminUser, session: SessionDep) -> UserOut:
    user = await session.get(User, user_id)
    if user is None:
        raise AppError("user_not_found", "Usuário não encontrado.", status_code=404)

    # Evita o admin se trancar para fora do sistema.
    if user.id == admin.id and (
        body.is_active is False or (body.role is not None and body.role != admin.role)
    ):
        raise AppError(
            "cannot_change_self", "Você não pode desativar nem mudar o próprio papel.", status_code=409
        )

    changes: dict[str, object] = {}
    if body.name is not None and body.name != user.name:
        changes["name"] = body.name
        user.name = body.name
    if body.role is not None and body.role != user.role:
        changes["role"] = {"from": user.role, "to": body.role}
        user.role = body.role
    if body.is_active is not None and body.is_active != user.is_active:
        changes["is_active"] = body.is_active
        user.is_active = body.is_active
    if body.password is not None:
        changes["password"] = "changed"
        user.password_hash = hash_password(body.password)

    if changes:
        await log_action(session, admin, "user.update", "user", user.id, changes)
        await session.commit()
        await session.refresh(user)
    return UserOut.model_validate(user)
