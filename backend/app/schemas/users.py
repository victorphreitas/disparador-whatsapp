from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.models.enums import UserRole


def _validate_email(value: str) -> str:
    value = value.strip().lower()
    local, _, domain = value.partition("@")
    if not local or "." not in domain or " " in value:
        raise ValueError("e-mail inválido")
    return value


Email = Annotated[str, StringConstraints(max_length=254), AfterValidator(_validate_email)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Password = Annotated[str, StringConstraints(min_length=8, max_length=128)]


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str
    role: UserRole
    is_active: bool
    created_at: datetime


class UserCreate(BaseModel):
    email: Email
    name: Name
    password: Password
    role: UserRole = UserRole.OPERATOR


class UserUpdate(BaseModel):
    """Campos omitidos não mudam."""

    name: Name | None = None
    role: UserRole | None = None
    is_active: bool | None = None
    password: Password | None = Field(default=None, description="Nova senha (opcional)")
