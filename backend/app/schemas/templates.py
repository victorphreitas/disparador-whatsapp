from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import HeaderType, ParameterFormat, Provider, TemplateCategory, TemplateStatus


class TemplateButtonOut(BaseModel):
    index: int
    type: str
    text: str


class TemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    provider: Provider
    name: str
    language: str
    category: TemplateCategory
    status: TemplateStatus
    parameter_format: ParameterFormat
    body_text: str | None
    header_type: HeaderType
    header_param_count: int
    body_param_count: int
    body_param_names: list[str]
    buttons: list[TemplateButtonOut]
    quality: str | None
    rejected_reason: str | None
    synced_at: datetime | None


class TemplateDetailOut(TemplateOut):
    components: list[dict[str, Any]]
    provider_template_id: str | None
    issues: list[str] = Field(description="Problemas que impedem o envio (status, recursos não suportados)")


class TemplateSyncOut(BaseModel):
    provider: Provider
    created: list[str]
    updated: list[str]
    missing: list[str] = Field(description="Sumiram do provedor e ficaram com status UNKNOWN")


class PreviewIn(BaseModel):
    params: list[str] | dict[str, str] = Field(
        default_factory=list, description="Lista para POSITIONAL ({{1}}, {{2}}...) ou objeto para NAMED"
    )
    header_value: str | None = Field(
        default=None, description="Texto da variável do header ou URL https da mídia"
    )


class PreviewHeader(BaseModel):
    type: str
    value: str | None


class PreviewOut(BaseModel):
    header: PreviewHeader | None
    body: str
    footer: str | None
    buttons: list[str]


class PreviewResponse(BaseModel):
    preview: PreviewOut
    errors: list[str] = Field(description="Problemas nos parâmetros enviados")
    issues: list[str] = Field(description="Problemas do template que impedem o envio")
    valid: bool
