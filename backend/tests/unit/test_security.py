from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest

from app.core.config import Settings
from app.core.security import create_access_token, decode_access_token, hash_password, verify_password
from app.models.enums import UserRole


@pytest.fixture
def settings() -> Settings:
    values: dict[str, Any] = {
        "database_url": "postgresql+asyncpg://u:p@h/db",
        "jwt_secret": "s" * 64,
        "jwt_expires_minutes": 30,
    }
    return Settings(_env_file=None, **values)


def test_hash_and_verify() -> None:
    hashed = hash_password("senha-forte-123")
    assert hashed.startswith("$argon2")
    assert verify_password("senha-forte-123", hashed)
    assert not verify_password("errada", hashed)
    assert not verify_password("qualquer", None)
    assert not verify_password("qualquer", "nao-e-um-hash")


def test_token_roundtrip(settings: Settings) -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    token = create_access_token(42, UserRole.ANALYST, settings, now=now)
    payload = decode_access_token(token, settings)
    assert payload.sub == 42
    assert payload.role is UserRole.ANALYST
    assert payload.exp == now + timedelta(minutes=30)
    assert jwt.get_unverified_header(token)["alg"] == "HS256"


def test_expired_token_is_rejected(settings: Settings) -> None:
    token = create_access_token(1, UserRole.ADMIN, settings, now=datetime.now(UTC) - timedelta(hours=1))
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(token, settings)


def test_token_signed_with_other_secret_is_rejected(settings: Settings) -> None:
    other = settings.model_copy(update={"jwt_secret": settings.jwt_secret.__class__("x" * 64)})
    token = create_access_token(1, UserRole.ADMIN, other)
    with pytest.raises(jwt.InvalidSignatureError):
        decode_access_token(token, settings)


def test_token_with_unknown_role_is_rejected(settings: Settings) -> None:
    token = jwt.encode(
        {
            "sub": "1",
            "role": "superuser",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(hours=1),
        },
        settings.jwt_secret.get_secret_value(),
        algorithm="HS256",
    )
    with pytest.raises(jwt.InvalidTokenError):
        decode_access_token(token, settings)
