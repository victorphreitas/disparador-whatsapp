from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import OptInStatus, SuppressionReason, SuppressionSource


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    phone_e164: str
    wa_id: str | None
    name: str | None
    attributes: dict[str, Any]
    opt_in_status: OptInStatus
    opt_in_source: str | None
    opt_in_at: datetime | None
    opted_out_at: datetime | None
    last_inbound_at: datetime | None
    last_marketing_sent_at: datetime | None
    created_at: datetime
    suppressed: bool = False


class ContactPage(BaseModel):
    items: list[ContactOut]
    total: int
    page: int
    page_size: int


class ContactPatch(BaseModel):
    """Campos omitidos não mudam. opt_in: true = opted_in; false = sem opt-in (unknown)."""

    name: str | None = Field(default=None, max_length=200)
    attributes: dict[str, Any] | None = Field(default=None, description="Substitui os atributos")
    opt_in: bool | None = None


class OptOutIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class ImportMappingIn(BaseModel):
    phone_col: str = Field(min_length=1)
    name_col: str | None = None
    opt_in_col: str | None = None
    attribute_cols: list[str] = Field(default_factory=list)


class ImportIssue(BaseModel):
    row: int
    phone: str
    reason: str


class ImportWarning(BaseModel):
    row: int
    phone: str
    message: str


class ImportOut(BaseModel):
    created: int
    updated: int
    skipped: int = Field(description="Linhas com telefone repetido no arquivo (vale a primeira)")
    opt_out_preserved: int = Field(description="Opt-in ignorado porque o contato fez opt-out")
    invalid: list[ImportIssue]
    warnings: list[ImportWarning]
    encoding: str
    delimiter: str


class SuppressionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    phone_e164: str
    reason: SuppressionReason
    source: SuppressionSource
    note: str | None
    created_at: datetime


class SuppressionPage(BaseModel):
    items: list[SuppressionOut]
    total: int
    page: int
    page_size: int


class SuppressionIn(BaseModel):
    phone: str = Field(min_length=1, description="Qualquer formato; é normalizado")
    reason: SuppressionReason = SuppressionReason.MANUAL
    note: str | None = Field(default=None, max_length=500)
