"""Tipos da camada de provedores. Os mesmos para mock, Meta direta e 360dialog (D1)."""

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from app.models.enums import ParameterFormat, SendEndpoint, TemplateCategory, TemplateStatus

PHONE_PATTERN = r"^[0-9]{8,15}$"
# BSUID: país ISO alfa-2 + "." + até 128 alfanuméricos (ex.: BR.13491208655302741918).
BSUID_PATTERN = r"^[A-Z]{2}\.[A-Za-z0-9]{1,128}$"


def _phone() -> Any:
    return Field(
        default=None, pattern=PHONE_PATTERN, description="Somente dígitos, com DDI (ex.: 5521999998888)"
    )


def _bsuid() -> Any:
    return Field(default=None, pattern=BSUID_PATTERN, description="Business-scoped user ID (campo recipient)")


class ErrorKind(StrEnum):
    """Tipo de reação do sistema a um erro (Apêndice 13.1)."""

    RETRYABLE = "RETRYABLE"  # backoff exponencial
    DEFER_24H = "DEFER_24H"  # reagendar >= 24h, uma única vez (131049)
    SUPPRESS_CONTACT = "SUPPRESS_CONTACT"  # falha + supressão (preferência do usuário: 131050)
    # Falha técnica de entrega (131026): bloqueio temporário do contato, SEM supressão e sem mexer no
    # consentimento (services/delivery_blocks.py).
    BLOCK_DELIVERY = "BLOCK_DELIVERY"
    RECIPIENT_FATAL = "RECIPIENT_FATAL"  # falha só deste destinatário
    TEMPLATE_FATAL = "TEMPLATE_FATAL"  # falha; repetido pausa a campanha
    ACCOUNT_FATAL = "ACCOUNT_FATAL"  # pausar campanha + alerta
    UNKNOWN = "UNKNOWN"  # código não mapeado: o worker trata como RECIPIENT_FATAL e loga warning
    # A requisição pode ter sido aceita (timeout/queda DEPOIS do POST, 5xx de gateway, 2xx sem wamid).
    # O worker marca 'unknown' e NUNCA reenvia; o webhook reconcilia por biz_opaque_callback_data.
    OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"
    # O POST NÃO começou: a vaga de ritmo do número expirou antes da chamada (M1b.1, providers/permits.py).
    # A linha volta à fila sem gastar tentativa.
    RATE_DEFERRED = "RATE_DEFERRED"
    # O POST NÃO começou: a trava global de envio real está desligada (T11, WA_REAL_SEND_ENABLED). Como no
    # RATE_DEFERRED, a linha volta à fila sem gastar tentativa, sem supressão e sem virar 'unknown'.
    SEND_DISABLED = "SEND_DISABLED"


# Recusas que provam que NENHUM POST começou: a linha volta à fila sem gastar tentativa.
NOT_STARTED_KINDS = frozenset({ErrorKind.RATE_DEFERRED, ErrorKind.SEND_DISABLED})


class SendOutcome(StrEnum):
    ACCEPTED = "accepted"  # a API devolveu wamid
    REJECTED = "rejected"  # recusa comprovada: nada foi aceito (pode ser retentável, ver ErrorKind)
    UNKNOWN = "unknown"  # não dá para saber se foi aceito: NÃO reenviar automaticamente


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class _Addressed(_Frozen):
    """Destino por telefone (`to`), por BSUID (`recipient`) ou ambos (a Meta dá precedência ao telefone)."""

    to: str | None = _phone()
    recipient: str | None = _bsuid()

    @model_validator(mode="after")
    def _require_destination(self) -> "_Addressed":
        if not self.to and not self.recipient:
            raise ValueError("informe o destino: to (telefone) e/ou recipient (BSUID)")
        return self

    @property
    def destination(self) -> str:
        """Identificador usado em logs, mock e chaves de tentativa."""
        return self.to or self.recipient or ""


class HeaderParam(_Frozen):
    type: Literal["text", "image", "video", "document"]
    value: str = Field(min_length=1, description="Texto do header ou URL https da mídia")
    # Templates NAMED: nome da variável do header de texto (ex.: "nome" em "Oi {{nome}}").
    parameter_name: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_]+$")


class ButtonParam(_Frozen):
    index: int = Field(ge=0, le=9)
    payload: str = Field(min_length=1, max_length=256)


class SendTemplateRequest(_Addressed):
    template_name: str = Field(min_length=1, max_length=512)
    language: str = Field(min_length=2, max_length=15)
    category: TemplateCategory
    parameter_format: ParameterFormat = ParameterFormat.POSITIONAL
    body_params: list[str] | dict[str, str] = Field(default_factory=list)
    header: HeaderParam | None = None
    buttons: list[ButtonParam] = Field(default_factory=list)
    # Volta nos webhooks de status: é como reconciliamos envios "unknown" (CLAUDE.md, regra 4).
    callback_data: str | None = Field(default=None, max_length=512)


class SendTextRequest(_Addressed):
    body: str = Field(min_length=1, max_length=4096)
    reply_to_wamid: str | None = None


class ProviderError(_Frozen):
    code: int | None
    title: str | None = None
    message: str | None = None
    details: str | None = None
    http_status: int | None = None
    kind: ErrorKind


class SendResult(_Frozen):
    outcome: SendOutcome
    wamid: str | None = None
    wa_id: str | None = None
    user_id: str | None = None  # BSUID devolvido quando o envio foi por recipient
    http_status: int | None = None
    endpoint_used: SendEndpoint
    error: ProviderError | None = None
    raw: dict[str, Any] = Field(default_factory=dict)
    # Metadados seguros da resposta HTTP (Retry-After, ids de requisição). Nunca cabeçalhos de autenticação.
    diagnostics: dict[str, str] = Field(default_factory=dict)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def ok(self) -> bool:
        return self.outcome is SendOutcome.ACCEPTED


class ProviderTemplate(_Frozen):
    name: str
    language: str
    category: TemplateCategory
    status: TemplateStatus
    parameter_format: ParameterFormat = ParameterFormat.POSITIONAL
    components: list[dict[str, Any]] = Field(default_factory=list)
    provider_template_id: str | None = None
    quality: str | None = None
    rejected_reason: str | None = None


class ProviderRequestError(Exception):
    """Falha numa chamada que não é envio (listar templates, webhook, health)."""

    def __init__(self, error: ProviderError) -> None:
        super().__init__(error.message or error.title or f"erro {error.code}")
        self.error = error


class NotSupportedError(Exception):
    """Operação que este provedor não oferece por API."""


class InvalidProviderTemplate(ValueError):
    """Template vindo do provedor com dado que não dá para interpretar com segurança (ex.: categoria)."""
