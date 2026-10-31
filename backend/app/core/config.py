"""Configuração tipada da aplicação.

Toda configuração vem daqui (CLAUDE.md, regra 1). O Settings valida tudo no boot:
um .env inválido derruba a API/worker na inicialização, nunca no meio de uma campanha.
"""

import re
from datetime import time
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]

AppEnv = Literal["development", "test", "production"]
WaProvider = Literal["mock", "meta", "d360"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
Rate = Annotated[float, Field(ge=0, le=1)]
CommaList = Annotated[list[str], NoDecode]
CommaIntList = Annotated[list[int], NoDecode]

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_LOCAL_TIME = re.compile(r"\d{2}:\d{2}(:\d{2})?")


def local_time_input(value: object) -> object:
    """Janela de envio: hora do dia em APP_TIMEZONE, HH:MM ou HH:MM:SS.

    Recusa offset em vez de descartá-lo: 12:00:00Z viraria 12:00 local, outro horário. Recusa também o que o
    Pydantic aceitaria como `time` por conta própria, como número de segundos (que ele lê em UTC).
    """
    if value is None or (isinstance(value, time) and value.tzinfo is None):
        return value
    if isinstance(value, str) and _LOCAL_TIME.fullmatch(value):
        return value
    raise ValueError("use a hora local como HH:MM ou HH:MM:SS, sem fuso horário nem offset")


def _is_blank(value: str | SecretStr | None) -> bool:
    if value is None:
        return True
    raw = value.get_secret_value() if isinstance(value, SecretStr) else value
    return not raw.strip()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ================= APLICAÇÃO =================
    app_env: AppEnv = "development"
    app_name: str = "disparador-whatsapp"
    app_base_url: str = "http://localhost:8000"
    frontend_origin: str = "http://localhost:5173"
    log_level: LogLevel = "INFO"
    app_timezone: str = "America/Sao_Paulo"

    # ================= BANCO =================
    postgres_user: str = "disparador"
    postgres_password: SecretStr = SecretStr("")
    postgres_db: str = "disparador"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    database_url: SecretStr
    test_database_url: SecretStr | None = None

    # ================= SEGURANÇA =================
    jwt_secret: SecretStr
    jwt_expires_minutes: int = Field(default=720, gt=0)
    admin_email: str = ""
    admin_password: SecretStr = SecretStr("")
    admin_name: str = ""

    # ================= PROVEDOR WHATSAPP =================
    wa_provider: WaProvider = "mock"
    wa_business_phone: str = ""

    # --- Meta Cloud API ---
    meta_graph_base_url: str = "https://graph.facebook.com"
    meta_graph_version: str = "v24.0"
    meta_app_id: str = ""
    meta_app_secret: SecretStr = SecretStr("")
    meta_access_token: SecretStr = SecretStr("")
    meta_phone_number_id: str = ""
    meta_waba_id: str = ""
    meta_webhook_verify_token: SecretStr = SecretStr("")
    meta_use_marketing_messages_api: bool = False
    meta_is_test_number: bool = True

    # --- 360dialog ---
    d360_base_url: str = "https://waba-sandbox.360dialog.io"
    d360_messages_path: str = "/v1/messages"
    d360_api_key: SecretStr = SecretStr("")
    d360_use_marketing_messages_api: bool = True
    d360_mm_fallback_to_messages: bool = True
    # Códigos de erro do /marketing_messages que autorizam UM reenvio por /messages. Vazio = nunca.
    d360_mm_fallback_error_codes: CommaIntList = []

    # ================= WEBHOOK =================
    webhook_public_url: str = ""
    webhook_basic_user: str = ""
    webhook_basic_pass: SecretStr = SecretStr("")
    webhook_max_body_bytes: int = Field(default=1_048_576, gt=0)
    ngrok_authtoken: SecretStr = SecretStr("")

    # ================= MOCK =================
    mock_emit_webhooks: bool = False
    mock_webhook_target: str = "http://localhost:8000/webhooks/whatsapp"
    mock_webhook_delay_seconds: float = Field(default=2, ge=0)
    mock_delivery_rate: Rate = 0.79
    mock_read_rate: Rate = 0.29
    mock_reply_rate: Rate = 0.19
    mock_fail_131049_rate: Rate = 0.03
    mock_fail_131026_rate: Rate = 0.05

    # ================= ENVIO =================
    send_rate_per_second: float = Field(default=2, gt=0)
    send_window_start: time = time(9, 0)
    send_window_end: time = time(20, 0)
    send_window_days: CommaList = ["mon", "tue", "wed", "thu", "fri", "sat"]
    messaging_limit_24h: int = Field(default=250, gt=0)
    marketing_frequency_cap_days: int = Field(default=7, ge=0)
    max_send_attempts: int = Field(default=5, ge=1)
    retry_base_seconds: int = Field(default=30, gt=0)
    defer_131049_hours: int = Field(default=24, ge=24)
    stale_sending_minutes: int = Field(default=10, gt=0)
    attribution_window_days: int = Field(default=7, gt=0)
    worker_batch_size: int = Field(default=20, gt=0)
    worker_poll_seconds: float = Field(default=2, gt=0)
    opt_out_keywords: CommaList = ["SAIR", "PARAR", "STOP", "CANCELAR", "DESCADASTRAR"]

    # ================= PREÇOS (USD) =================
    price_marketing_usd: Decimal = Field(default=Decimal("0.0625"), ge=0)
    price_utility_usd: Decimal = Field(default=Decimal("0.0068"), ge=0)
    price_service_usd: Decimal = Field(default=Decimal("0.0068"), ge=0)
    free_service_messages_per_month: int = Field(default=1000, ge=0)
    d360_marketing_surcharge_pct: Decimal = Field(default=Decimal("7"), ge=0)
    usd_brl_rate: Decimal = Field(default=Decimal("5.30"), gt=0)
    expected_delivery_rate: Decimal = Field(default=Decimal("0.79"), ge=0, le=1)

    # ================= FASE 2 =================
    anthropic_api_key: SecretStr = SecretStr("")
    llm_model: str = ""

    # ---------------- validadores de campo ----------------
    @field_validator("send_window_days", "opt_out_keywords", "d360_mm_fallback_error_codes", mode="before")
    @classmethod
    def _split_comma_list(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("send_window_start", "send_window_end", mode="before")
    @classmethod
    def _local_time(cls, value: object) -> object:
        return local_time_input(value)

    @field_validator("send_window_days")
    @classmethod
    def _validate_weekdays(cls, value: list[str]) -> list[str]:
        days = [day.lower() for day in value]
        invalid = [day for day in days if day not in WEEKDAYS]
        if invalid:
            raise ValueError(f"dias inválidos em SEND_WINDOW_DAYS: {invalid}; use {','.join(WEEKDAYS)}")
        if not days:
            raise ValueError("SEND_WINDOW_DAYS precisa de pelo menos um dia")
        return days

    @field_validator("opt_out_keywords")
    @classmethod
    def _upper_keywords(cls, value: list[str]) -> list[str]:
        return [keyword.upper() for keyword in value]

    @field_validator("app_timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"APP_TIMEZONE inválido: {value!r}") from exc
        return value

    @field_validator("database_url", "test_database_url")
    @classmethod
    def _validate_async_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().startswith("postgresql+asyncpg://"):
            raise ValueError("a URL do banco deve começar com postgresql+asyncpg://")
        return value

    @field_validator("test_database_url", mode="before")
    @classmethod
    def _blank_as_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    # ---------------- validações cruzadas ----------------
    @model_validator(mode="after")
    def _validate_cross_fields(self) -> Self:
        if self.send_window_start >= self.send_window_end:
            raise ValueError("SEND_WINDOW_START deve ser anterior a SEND_WINDOW_END")

        required: dict[str, str | SecretStr] = {}
        if self.wa_provider == "meta":
            required = {
                "META_ACCESS_TOKEN": self.meta_access_token,
                "META_PHONE_NUMBER_ID": self.meta_phone_number_id,
                "META_WABA_ID": self.meta_waba_id,
                "META_APP_SECRET": self.meta_app_secret,
                "META_WEBHOOK_VERIFY_TOKEN": self.meta_webhook_verify_token,
            }
        elif self.wa_provider == "d360":
            required = {"D360_API_KEY": self.d360_api_key}
        missing = [name for name, value in required.items() if _is_blank(value)]
        if missing:
            raise ValueError(f"WA_PROVIDER={self.wa_provider} exige: {', '.join(missing)}")

        if self.app_env == "production":
            secret = self.jwt_secret.get_secret_value()
            if len(secret) < 32 or secret.startswith("gere-com"):
                raise ValueError("em produção, JWT_SECRET precisa ser aleatório com 32+ caracteres")
        return self

    # ---------------- propriedades derivadas ----------------
    @property
    def is_d360_sandbox(self) -> bool:
        return "sandbox" in self.d360_base_url

    @property
    def is_sandbox(self) -> bool:
        """True quando nenhuma mensagem real sai para clientes."""
        if self.wa_provider == "mock":
            return True
        if self.wa_provider == "d360":
            return self.is_d360_sandbox
        return self.meta_is_test_number

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.app_timezone)


@lru_cache
def get_settings() -> Settings:
    return Settings()  # campos obrigatórios (DATABASE_URL, JWT_SECRET) vêm do ambiente/.env
