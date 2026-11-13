import re
from datetime import datetime, time
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.config import local_time_input
from app.models.enums import (
    CampaignStatus,
    OutcomeType,
    Provider,
    RecipientStatus,
    SendEndpoint,
    TemplateCategory,
)

DEFAULT_LANGUAGE = "pt_BR"
RatePerSecond = Annotated[Decimal, Field(gt=0, le=Decimal("80"), decimal_places=2)]
BudgetUsd = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
_ISO_DATETIME = re.compile(r"\d{4}-\d{2}-\d{2}[Tt]")
_SCHEDULED_AT_FORMAT = "use data, hora e fuso em ISO 8601 (ex.: 2026-11-01T09:00:00-03:00)"
# O que define como a campanha sai: mudar qualquer um invalida a revisão (D28), e gravar exige dizer qual
# versão o cliente leu. Nome e descrição não.
SEND_CONFIG_FIELDS = frozenset(
    {"rate_per_second", "send_window_start", "send_window_end", "budget_cap_usd", "button_outcomes"}
)


# ---------------- campanha ----------------


class _CampaignFields(BaseModel):
    @field_validator("button_outcomes", check_fields=False)
    @classmethod
    def _button_keys(cls, value: dict[str, OutcomeType] | None) -> dict[str, OutcomeType] | None:
        # Índice do botão do template (0..9, D13).
        if value is not None and any(not (key.isdigit() and 0 <= int(key) <= 9) for key in value):
            raise ValueError("as chaves de button_outcomes são índices de botão de 0 a 9")
        return value

    @field_validator("send_window_start", "send_window_end", check_fields=False, mode="before")
    @classmethod
    def _local_time(cls, value: object) -> object:
        return local_time_input(value)


def _check_window(start: time | None, end: time | None) -> None:
    if (start is None) != (end is None):
        raise ValueError("informe send_window_start e send_window_end juntos (ou nenhum dos dois)")
    if start is not None and end is not None and start >= end:
        raise ValueError("send_window_start deve ser anterior a send_window_end")


class CampaignCreate(_CampaignFields):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    rate_per_second: RatePerSecond | None = None
    send_window_start: time | None = None
    send_window_end: time | None = None
    budget_cap_usd: BudgetUsd | None = None
    button_outcomes: dict[str, OutcomeType] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _window(self) -> Self:
        _check_window(self.send_window_start, self.send_window_end)
        return self


class CampaignPatch(_CampaignFields):
    """Campos omitidos não mudam; null limpa (volta ao padrão do .env)."""

    expected_config_version: int | None = Field(
        default=None,
        strict=True,
        ge=0,
        description="config_version lida pelo cliente: obrigatória ao enviar campo de configuração",
    )
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    rate_per_second: RatePerSecond | None = None
    send_window_start: time | None = None
    send_window_end: time | None = None
    budget_cap_usd: BudgetUsd | None = None
    button_outcomes: dict[str, OutcomeType] | None = None

    @model_validator(mode="after")
    def _config_needs_version(self) -> Self:
        # Pelos campos enviados, não pelo valor: null também grava.
        if self.expected_config_version is None and self.model_fields_set & SEND_CONFIG_FIELDS:
            raise ValueError("informe expected_config_version para alterar a configuração de envio")
        return self


class CampaignOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    status: CampaignStatus
    wa_provider: Provider
    scheduled_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    rate_per_second: Decimal | None
    rate_ceiling_per_second: Decimal | None = Field(
        default=None, description="Teto do ajuste de ritmo do admin (ritmo aprovado no início)"
    )
    send_deadline: datetime | None = Field(
        default=None, description="Prazo final de envio: depois dele nada sai e a fila vira 'expired'"
    )
    send_window_start: time | None
    send_window_end: time | None
    button_outcomes: dict[str, str]
    budget_cap_usd: Decimal | None
    estimated_cost_usd: Decimal | None
    recipients_version: int
    config_version: int
    created_by: int
    approved_by: int | None
    approved_by_name: str | None = None
    approved_at: datetime | None = None
    pause_reason: str | None
    created_at: datetime
    updated_at: datetime
    counts: dict[str, int] = Field(default_factory=dict, description="Destinatários por status")


class CampaignPage(BaseModel):
    items: list[CampaignOut]
    total: int
    page: int
    page_size: int


class StartIn(BaseModel):
    expected_recipients_version: int = Field(
        strict=True, ge=0, description="recipients_version da lista apresentada na revisão"
    )
    expected_config_version: int = Field(
        strict=True, ge=0, description="config_version da configuração apresentada na revisão"
    )
    scheduled_at: datetime | None = Field(default=None, description="Vazio = começar agora")

    @field_validator("scheduled_at", mode="before")
    @classmethod
    def _iso(cls, value: object) -> object:
        # Sem isto o Pydantic leria um número como timestamp Unix, e uma data sem hora como meia-noite.
        if value is None or isinstance(value, datetime):
            return value
        if isinstance(value, str) and _ISO_DATETIME.match(value):
            return value
        raise ValueError(_SCHEDULED_AT_FORMAT)

    @field_validator("scheduled_at")
    @classmethod
    def _aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError(_SCHEDULED_AT_FORMAT)
        return value


class PauseIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class RateChangeIn(BaseModel):
    """Ajuste do ritmo de uma campanha agendada, em andamento ou pausada (só admin, auditado)."""

    rate_per_second: RatePerSecond
    reason: str | None = Field(default=None, max_length=500)


_DEADLINE_FORMAT = "use data, hora e fuso em ISO 8601 (ex.: 2026-11-13T20:00:00-03:00)"


class DeadlineIn(BaseModel):
    """Prazo final de envio (só admin, auditado). Campanha iniciada: só definir ou antecipar."""

    send_deadline: datetime
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("send_deadline", mode="before")
    @classmethod
    def _iso(cls, value: object) -> object:
        if isinstance(value, datetime) or (isinstance(value, str) and _ISO_DATETIME.match(value)):
            return value
        raise ValueError(_DEADLINE_FORMAT)

    @field_validator("send_deadline")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError(_DEADLINE_FORMAT)
        return value


# ---------------- mapeamento do CSV (Apêndice 13.3) ----------------


class FixedTemplate(BaseModel):
    mode: Literal["fixed"]
    template_id: int


class ColumnTemplate(BaseModel):
    mode: Literal["column"]
    column: str = Field(min_length=1)
    language_column: str | None = None
    template_id: int | None = Field(default=None, description="Usado quando a célula do template está vazia")


class PositionalParams(BaseModel):
    mode: Literal["positional"]
    columns: list[str] = Field(default_factory=list, description="Ordem = {{1}}, {{2}}…")


class NamedParams(BaseModel):
    mode: Literal["named"]
    map: dict[str, str] = Field(default_factory=dict, description="{nome_da_variável: coluna}")


class RecipientMappingIn(BaseModel):
    phone_col: str = Field(min_length=1)
    name_col: str | None = None
    opt_in_col: str | None = None
    template: Annotated[FixedTemplate | ColumnTemplate, Field(discriminator="mode")]
    params: Annotated[PositionalParams | NamedParams, Field(discriminator="mode")] | None = None
    fixed_params: dict[str, str] = Field(
        default_factory=dict, description='Valor fixo por índice ("1") ou nome da variável'
    )
    header_media_col: str | None = None
    header_media_fixed: str | None = None
    attribute_cols: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_header_source(self) -> Self:
        if self.header_media_col and self.header_media_fixed:
            raise ValueError("use header_media_col ou header_media_fixed, não os dois")
        return self

    def columns(self) -> list[str]:
        cols: list[str | None] = [self.phone_col, self.name_col, self.opt_in_col, self.header_media_col]
        if isinstance(self.template, ColumnTemplate):
            cols += [self.template.column, self.template.language_column]
        if isinstance(self.params, PositionalParams):
            cols += self.params.columns
        elif isinstance(self.params, NamedParams):
            cols += list(self.params.map.values())
        cols += self.attribute_cols
        return list(dict.fromkeys(c for c in cols if c))


# ---------------- destinatários ----------------


class ValidationIssue(BaseModel):
    code: str
    message: str
    level: Literal["error", "warning"] = "error"


class InvalidRow(BaseModel):
    row: int
    phone: str
    errors: list[ValidationIssue]


class UploadOut(BaseModel):
    total: int
    valid: int
    skipped: int
    removed: int  # linhas de uploads anteriores apagadas por replace
    recipients_version: int
    by_reason: dict[str, int]
    sample_invalid: list[InvalidRow]


class RecipientContact(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str | None
    phone_e164: str
    attributes: dict[str, Any]


class RecipientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    contact_id: int | None
    template_id: int | None
    status: RecipientStatus
    row_number: int | None
    raw_phone: str | None
    params: list[Any] | dict[str, Any]
    header_media_url: str | None
    validation_errors: list[ValidationIssue]
    next_attempt_at: datetime | None
    attempts: int
    deferred_count: int
    last_error_code: int | None
    error_title_pt: str | None = None
    error_action_pt: str | None = None
    sent_at: datetime | None
    delivered_at: datetime | None
    read_at: datetime | None
    failed_at: datetime | None
    contact: RecipientContact | None = None


class FailureGroupOut(BaseModel):
    code: int | None
    title_pt: str
    kind: str
    count: int
    recommended_action_pt: str


class RecipientPage(BaseModel):
    items: list[RecipientOut]
    total: int
    page: int
    page_size: int


class CampaignPreviewOut(BaseModel):
    recipient_id: int
    status: RecipientStatus
    template_id: int
    template_name: str
    language: str
    preview: dict[str, Any]
    contact: RecipientContact
    validation_errors: list[ValidationIssue]


# ---------------- estimativa ----------------


class CategoryEstimate(BaseModel):
    count: int
    endpoint: SendEndpoint
    unit_price_usd: Decimal
    cost_usd_expected: Decimal
    cost_usd_max: Decimal


class MessagingLimitOut(BaseModel):
    limit: int
    used_last_24h: int
    available_now: int
    days_needed: int


class EstimateOut(BaseModel):
    valid: int
    by_category: dict[TemplateCategory, CategoryEstimate]
    expected_delivered: int
    cost_usd_expected: Decimal
    cost_usd_max: Decimal
    cost_brl_expected: Decimal
    surcharge_note: str | None
    messaging_limit: MessagingLimitOut
    budget_cap_usd: Decimal | None
    budget_ok: bool
