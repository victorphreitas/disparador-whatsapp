"""Senhas (argon2 via pwdlib) e tokens de acesso (JWT HS256 via PyJWT)."""

from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from pydantic import BaseModel

from app.core.config import Settings
from app.models.enums import UserRole

JWT_ALGORITHM = "HS256"

_password_hash = PasswordHash((Argon2Hasher(),))
# Hash descartável: usado para gastar o mesmo tempo quando o e-mail não existe (evita enumeração).
_DUMMY_HASH = _password_hash.hash("senha-que-nunca-sera-usada")


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    if password_hash is None:
        _password_hash.verify(password, _DUMMY_HASH)
        return False
    try:
        return _password_hash.verify(password, password_hash)
    except Exception:
        return False


class TokenPayload(BaseModel):
    sub: int
    role: UserRole
    exp: datetime
    iat: datetime


def create_access_token(
    user_id: int,
    role: UserRole,
    settings: Settings,
    *,
    expires_delta: timedelta | None = None,
    now: datetime | None = None,
) -> str:
    issued_at = now or datetime.now(UTC)
    expires_at = issued_at + (expires_delta or timedelta(minutes=settings.jwt_expires_minutes))
    claims = {"sub": str(user_id), "role": role.value, "iat": issued_at, "exp": expires_at}
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(), algorithm=JWT_ALGORITHM)


def decode_access_token(token: str, settings: Settings) -> TokenPayload:
    """Valida assinatura e expiração. Levanta jwt.InvalidTokenError (inclui ExpiredSignatureError)."""
    claims = jwt.decode(
        token,
        settings.jwt_secret.get_secret_value(),
        algorithms=[JWT_ALGORITHM],
        options={"require": ["sub", "role", "exp", "iat"]},
    )
    try:
        return TokenPayload.model_validate(claims)
    except ValueError as exc:
        raise jwt.InvalidTokenError("claims inválidas") from exc
