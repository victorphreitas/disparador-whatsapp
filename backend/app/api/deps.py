"""Dependências comuns das rotas: sessão, settings, usuário autenticado e controle por papel."""

from collections.abc import Awaitable, Callable
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import get_session
from app.core.security import decode_access_token
from app.models import User
from app.models.enums import UserRole

# auto_error=False: devolvemos nós o 401, com mensagem em português.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token", auto_error=False)

SessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated[Settings, Depends(get_app_settings)]


def _unauthorized(message: str = "Não autenticado.") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=message,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    token: Annotated[str | None, Depends(oauth2_scheme)],
    session: SessionDep,
    settings: SettingsDep,
) -> User:
    if not token:
        raise _unauthorized()
    try:
        payload = decode_access_token(token, settings)
    except jwt.ExpiredSignatureError as exc:
        raise _unauthorized("Sessão expirada. Faça login novamente.") from exc
    except jwt.InvalidTokenError as exc:
        raise _unauthorized("Token inválido.") from exc

    user = await session.get(User, payload.sub)
    if user is None or not user.is_active:
        raise _unauthorized("Usuário inexistente ou desativado.")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(*roles: UserRole) -> Callable[[User], Awaitable[User]]:
    """Libera os papéis informados. admin sempre passa (tem acesso a tudo).

    O papel vem do banco, não do token: rebaixar ou desativar alguém vale na hora.
    """
    allowed = {UserRole.ADMIN, *roles}

    async def _checker(user: CurrentUser) -> User:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Você não tem permissão para esta ação.")
        return user

    return _checker


# Papéis por capacidade (PROMPTS B03):
# - admin: tudo
# - analyst: cria/aprova/inicia campanha, importa contatos, sincroniza templates
# - operator: inbox e desfechos; campanhas só leitura
AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
AnalystUser = Annotated[User, Depends(require_roles(UserRole.ANALYST))]
OperatorUser = Annotated[User, Depends(require_roles(UserRole.ANALYST, UserRole.OPERATOR))]
