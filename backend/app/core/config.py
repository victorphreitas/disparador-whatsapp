"""Configuração tipada da aplicação.

Toda configuração vem daqui (CLAUDE.md, regra 1). O Settings valida tudo no boot:
um .env inválido derruba a API/worker na inicialização, nunca no meio de uma campanha.
"""

import hashlib
import re
from datetime import time
from decimal import Decimal
from enum import StrEnum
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

D360_SANDBOX_HOST = "waba-sandbox.360dialog.io"
D360_PRODUCTION_HOST = "waba-v2.360dialog.io"
_D360_BASE_URLS = {f"https://{host}": host for host in (D360_SANDBOX_HOST, D360_PRODUCTION_HOST)}
WEBHOOK_BASIC_PASS_MIN_LENGTH = 32
WEBHOOK_PASS_PLACEHOLDER_PREFIX = "gere-"
# Ids da Meta são numéricos. O padrão recusa vazio, exemplo e espaço: com o canal errado, nada autentica.
_META_ID = re.compile(r"[0-9]{5,32}")
# Teto oficial da Meta para número em coexistência (WhatsApp Business app + API): mensagens por segundo.
COEXISTENCE_MAX_RATE = 20.0
# Padrão do limite do número: 1 msg/s abaixo do teto. A vaga é exata, mas o POST sai alguns ms depois dela
# (porta do sender); com 19/s, mesmo com essa variação (< 52 ms), nenhuma janela de 1 s passa de 20 POSTs.
DEFAULT_NUMBER_RATE = 19.0
D360ClientType = Literal["partner", "direct"]


class WebhookAuthProfile(StrEnum):
    """Exigência do receptor. Sempre derivada da configuração; nenhuma variável escolhe o perfil."""

    MOCK = "mock"
    D360_SANDBOX = "d360_sandbox"
    D360_PRODUCTION = "d360_production"
    # Cliente direto (sem integration partner): Basic do cadastro do webhook + vínculo com o canal.
    D360_PRODUCTION_DIRECT = "d360_production_direct"
    DISABLED = "disabled"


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


def d360_known_host(url: str) -> str | None:
    """Host da 360dialog só para a URL-base exata. Comparação literal: parser de URL tolera variações."""
    return _D360_BASE_URLS.get(url.rstrip("/").lower())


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
        # O texto do ValidationError vai para o traceback do boot; sem isto, ele traz trechos de segredos.
        hide_input_in_errors=True,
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
    # T11: trava global de envio real. Com qualquer provedor que faz HTTP (Meta ou 360dialog, inclusive o
    # sandbox), nada sai sem WA_REAL_SEND_ENABLED=true. Ausente/vazio = false; outro valor recusa o boot.
    wa_real_send_enabled: bool = False
    # Escopo do envio real (go-live controlado): IDs de campanha, separados por vírgula, que o sender pode
    # reivindicar e autorizar. Vazio = todas as campanhas em andamento (operação normal). Com IDs, qualquer
    # outra campanha fica na fila, intacta. Valor que não seja lista de inteiros positivos recusa o boot.
    wa_send_campaign_ids: CommaList = []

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
    # Verifica x-360dialog-signature no perfil de produção de parceiro.
    d360_webhook_signing_secret: SecretStr = SecretStr("")
    # Tipo da conta na 360dialog. É um fato da conta, não uma escolha de segurança: "partner" exige HMAC em
    # produção; "direct" usa o Basic do cadastro do webhook (doc Client) com o canal vinculado abaixo.
    d360_client_type: D360ClientType = "partner"
    # Canal dono da credencial do webhook (perfil direct): envelope de outro canal vai para quarentena.
    d360_phone_number_id: str = ""
    d360_waba_id: str = ""
    # Trava explícita: o perfil direct em produção só sobe depois da confirmação do suporte da 360dialog.
    d360_direct_webhook_confirmed: bool = False

    # ================= WEBHOOK =================
    webhook_public_url: str = ""
    webhook_basic_user: str = ""
    webhook_basic_pass: SecretStr = SecretStr("")
    webhook_max_body_bytes: int = Field(default=1_048_576, gt=0)
    # Bytes originais (D11): por quantos dias ficam depois de recebidos. Provisório, a validar pelo
    # controlador (D19). Só são apagados depois de vencidos E com o envelope processado ou descartado.
    webhook_raw_retention_days: int = Field(default=30, ge=1)
    # 131026 (falha técnica de entrega): dias de bloqueio de novos envios ao contato. Não é supressão nem
    # opt-out; mensagem recebida ou entrega confirmada depois do bloqueio liberam antes.
    undeliverable_block_days: int = Field(default=30, ge=1)

    # ================= PROCESSADOR DE EVENTOS (M2) =================
    # Desligado por padrão: ligar só em teste ou E2E isolado. Desligado, os eventos acumulam sem perda.
    event_processor_enabled: bool = False
    event_poll_seconds: float = Field(default=2, gt=0)
    event_batch_size: int = Field(default=50, ge=1, le=500)
    # Falha de processamento: backoff exponencial a partir da base; depois do máximo, quarentena.
    event_max_attempts: int = Field(default=8, ge=1)
    event_retry_base_seconds: float = Field(default=15, gt=0)
    # Status sem mensagem conhecida (ex.: o sender ainda não gravou o wamid): re-casamento até virar órfão.
    event_rematch_seconds: float = Field(default=60, gt=0)
    event_rematch_hours: float = Field(default=48, gt=0)
    # Envelopes de histórico (field "history" da Meta e evento "history" da 360dialog) só são processados com
    # true. Com false (padrão) o processador cuida só dos eventos operacionais (mensagens, status, echoes,
    # sincronização de agenda) e o histórico fica pendente, intacto, para a importação controlada.
    event_processor_include_history: bool = False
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
    # Limite agregado do NÚMERO remetente (M1b): somado sobre todas as campanhas e todos os workers,
    # coordenado no Postgres (send_rate_slots). Em coexistência, nunca acima de 20 msg/s.
    wa_coexistence: bool = True
    wa_number_rate_limit: float = Field(default=DEFAULT_NUMBER_RATE, gt=0)
    # Cerca de ritmo (M1b.1): tempo máximo entre o início da autorização de uma vaga do número e a chamada
    # HTTP ao provedor. Passou disso, o POST não sai (a linha volta à fila sem gastar tentativa). As vagas
    # são espaçadas por (1 + cerca) / limite: é o que garante ≤ limite chamadas em qualquer janela de 1 s.
    wa_rate_max_start_lag_ms: float = Field(default=25, gt=0, le=200)
    send_window_start: time = time(9, 0)
    send_window_end: time = time(20, 0)
    send_window_days: CommaList = ["mon", "tue", "wed", "thu", "fri", "sat"]
    messaging_limit_24h: int = Field(default=250, gt=0)
    marketing_frequency_cap_days: int = Field(default=7, ge=0)
    max_send_attempts: int = Field(default=5, ge=1)
    retry_base_seconds: int = Field(default=30, gt=0)
    # HTTP 429 ou erro 130429: o NÚMERO para de autorizar POSTs, em todos os workers. Com Retry-After, vale
    # o tempo pedido pelo provedor (acima de 15 min, a campanha pausa). Sem ele, backoff exponencial com
    # jitter sobre esta base: base × 2^(recusas seguidas − 1), entre 50% e 100% do valor, até 15 min.
    wa_rate_limit_cooldown_seconds: float = Field(default=60, ge=1, le=900)
    # Ritmo adaptativo do NÚMERO (send_rate_slots): cada recusa por ritmo multiplica o ritmo efetivo por
    # WA_ADAPTIVE_DECREASE_FACTOR, nunca abaixo de WA_ADAPTIVE_MIN_RATE; depois de
    # WA_ADAPTIVE_INCREASE_AFTER aceites seguidos, e WA_ADAPTIVE_INCREASE_QUIET_SECONDS sem recusa, multiplica
    # por WA_ADAPTIVE_INCREASE_FACTOR. Nunca passa do autorizado (SEND_RATE_PER_SECOND/WA_NUMBER_RATE_LIMIT).
    wa_adaptive_min_rate: float = Field(default=0.02, gt=0, le=20)
    wa_adaptive_decrease_factor: float = Field(default=0.5, gt=0, lt=1)
    wa_adaptive_increase_factor: float = Field(default=1.25, gt=1, le=2)
    wa_adaptive_increase_after: int = Field(default=10, ge=1)
    wa_adaptive_increase_quiet_seconds: float = Field(default=300, ge=0)
    # Disjuntor: a campanha só pausa sozinha por ritmo se o número ficar este tempo recusando sem nenhum
    # aceite (com progresso, o ritmo só se ajusta e o alerta sai uma vez por janela).
    wa_rate_limit_no_progress_minutes: float = Field(default=15, gt=0, le=240)
    defer_131049_hours: int = Field(default=24, ge=24)
    stale_sending_minutes: int = Field(default=10, gt=0)
    attribution_window_days: int = Field(default=7, gt=0)
    # Resposta sem citação, candidata única nesta janela após o envio: atribuição INFERIDA (nunca confirmada).
    inferred_reply_window_hours: int = Field(default=24, gt=0, le=168)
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

    @field_validator("wa_send_campaign_ids", mode="before")
    @classmethod
    def _split_campaign_ids(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("wa_send_campaign_ids")
    @classmethod
    def _validate_campaign_ids(cls, value: list[str]) -> list[str]:
        invalid = [item for item in value if not item.isdigit() or int(item) <= 0]
        if invalid:
            raise ValueError(
                f"WA_SEND_CAMPAIGN_IDS aceita só IDs inteiros positivos separados por vírgula: {invalid}"
            )
        return [str(int(item)) for item in value]

    @field_validator("send_window_start", "send_window_end", mode="before")
    @classmethod
    def _local_time(cls, value: object) -> object:
        return local_time_input(value)

    @field_validator("wa_real_send_enabled", mode="before")
    @classmethod
    def _strict_real_send(cls, value: object) -> object:
        """Só "true" liga (T11). "1", "yes", "on" e erros de digitação NÃO viram true: recusam o boot."""
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            folded = value.strip().lower()
            if folded in ("", "false"):
                return False
            if folded == "true":
                return True
        raise ValueError(
            "WA_REAL_SEND_ENABLED aceita só true ou false (ausente ou vazio = false). "
            "Valor recusado: o envio real NÃO foi habilitado."
        )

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
        if self.wa_coexistence:
            for name, value in (
                ("WA_NUMBER_RATE_LIMIT", self.wa_number_rate_limit),
                ("SEND_RATE_PER_SECOND", self.send_rate_per_second),
            ):
                if value > COEXISTENCE_MAX_RATE:
                    raise ValueError(
                        f"com WA_COEXISTENCE=true, {name} não pode passar de "
                        f"{COEXISTENCE_MAX_RATE:g} mensagens por segundo (limite da Meta por número)"
                    )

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
        if self.wa_provider == "d360":
            self._validate_d360_webhook()

        if self.app_env == "production":
            secret = self.jwt_secret.get_secret_value()
            if len(secret) < 32 or secret.startswith("gere-com"):
                raise ValueError("em produção, JWT_SECRET precisa ser aleatório com 32+ caracteres")
        return self

    def _validate_d360_webhook(self) -> None:
        """Fail-closed: com 360dialog, nenhum boot sobe com o receptor sem o perfil completo."""
        host = d360_known_host(self.d360_base_url)
        if host is None:
            raise ValueError(
                f"D360_BASE_URL deve ser exatamente https://{D360_SANDBOX_HOST} ou https://{D360_PRODUCTION_HOST}"
            )
        if host == D360_SANDBOX_HOST and self.app_env == "production":
            raise ValueError("APP_ENV=production não aceita o sandbox da 360dialog")
        if _is_blank(self.webhook_basic_user) or ":" in self.webhook_basic_user:
            raise ValueError("WA_PROVIDER=d360 exige WEBHOOK_BASIC_USER preenchido e sem ':'")
        password = self.webhook_basic_pass.get_secret_value().strip()
        if len(password) < WEBHOOK_BASIC_PASS_MIN_LENGTH or not self.webhook_pass_is_usable:
            raise ValueError(
                f"WA_PROVIDER=d360 exige WEBHOOK_BASIC_PASS aleatório com "
                f"{WEBHOOK_BASIC_PASS_MIN_LENGTH}+ caracteres"
            )
        if host != D360_PRODUCTION_HOST:
            return
        if self.d360_client_type == "direct":
            self._validate_d360_direct()
        elif _is_blank(self.d360_webhook_signing_secret):
            raise ValueError("a 360dialog em produção exige D360_WEBHOOK_SIGNING_SECRET")

    def _validate_d360_direct(self) -> None:
        """Cliente direto em produção: sem HMAC, a credencial forte e o canal vinculado são obrigatórios."""
        if not _is_blank(self.d360_webhook_signing_secret):
            raise ValueError(
                "D360_CLIENT_TYPE=direct não usa D360_WEBHOOK_SIGNING_SECRET: deixe vazio ou use "
                "D360_CLIENT_TYPE=partner (as duas modalidades não se misturam)"
            )
        channel = (("D360_PHONE_NUMBER_ID", self.d360_phone_number_id), ("D360_WABA_ID", self.d360_waba_id))
        for name, value in channel:
            if not _META_ID.fullmatch(value):
                raise ValueError(f"D360_CLIENT_TYPE=direct exige {name} numérico do canal cadastrado")
        if not self.d360_direct_webhook_confirmed:
            raise ValueError(
                "D360_CLIENT_TYPE=direct em produção exige D360_DIRECT_WEBHOOK_CONFIRMED=true, "
                "só depois da confirmação do suporte da 360dialog"
            )

    # ---------------- propriedades derivadas ----------------
    @property
    def number_rate_per_second(self) -> float:
        """Ritmo agregado do número. Fail-closed: mesmo um Settings sem validadores respeita os 20 msg/s."""
        rate = min(self.wa_number_rate_limit, self.send_rate_per_second)
        return min(rate, COEXISTENCE_MAX_RATE) if self.wa_coexistence else rate

    @property
    def number_slot_interval(self) -> float:
        """Espaço mínimo entre vagas do número (s). Chamadas caem em [autorização, autorização + cerca]; com
        vagas espaçadas por mais que (1 + cerca)/N, qualquer janela de 1 s tem no máximo N. +2 µs cobrem o
        arredondamento do timestamptz (microssegundos)."""
        lag = self.wa_rate_max_start_lag_ms / 1000
        return (1 + lag) / self.number_rate_per_second + 2e-6

    @property
    def sender_number_key(self) -> str:
        """Identidade do número remetente para o limitador, sem segredo (chave da API só como hash)."""
        if self.wa_provider == "meta":
            return f"number:meta:{self.meta_phone_number_id or 'sem-id'}"
        if self.wa_provider == "d360":
            if self.d360_phone_number_id:
                return f"number:d360:{self.d360_phone_number_id}"
            # Na 360dialog a chave da API é do canal (um número): o hash a identifica sem expô-la.
            digest = hashlib.sha256(self.d360_api_key.get_secret_value().encode()).hexdigest()[:16]
            return f"number:d360:key-{digest}"
        return f"number:mock:{self.wa_business_phone or 'padrao'}"

    @property
    def is_d360_sandbox(self) -> bool:
        return d360_known_host(self.d360_base_url) == D360_SANDBOX_HOST

    @property
    def webhook_pass_is_usable(self) -> bool:
        """Vazio, só espaços ou o valor de exemplo do .env.example nunca autenticam."""
        password = self.webhook_basic_pass.get_secret_value()
        return bool(password.strip()) and not password.startswith(WEBHOOK_PASS_PLACEHOLDER_PREFIX)

    @property
    def d360_direct_is_complete(self) -> bool:
        """As regras do boot, repetidas: Settings montado sem validadores não liga o perfil direct."""
        return (
            self.d360_client_type == "direct"
            and self.d360_direct_webhook_confirmed
            and _is_blank(self.d360_webhook_signing_secret)
            and bool(_META_ID.fullmatch(self.d360_phone_number_id))
            and bool(_META_ID.fullmatch(self.d360_waba_id))
        )

    @property
    def webhook_auth_profile(self) -> WebhookAuthProfile:
        """Combinação fora do contrato nunca aceita evento, mesmo com Settings montado sem validadores."""
        if self.wa_provider == "mock":
            return WebhookAuthProfile.DISABLED if self.app_env == "production" else WebhookAuthProfile.MOCK
        if self.wa_provider == "d360":
            host = d360_known_host(self.d360_base_url)
            if host == D360_PRODUCTION_HOST and self.d360_client_type == "direct":
                if self.d360_direct_is_complete:
                    return WebhookAuthProfile.D360_PRODUCTION_DIRECT
                return WebhookAuthProfile.DISABLED
            if host == D360_PRODUCTION_HOST:
                return WebhookAuthProfile.D360_PRODUCTION
            if host == D360_SANDBOX_HOST and self.app_env != "production":
                return WebhookAuthProfile.D360_SANDBOX
        return WebhookAuthProfile.DISABLED

    @property
    def sends_real_messages(self) -> bool:
        """O provedor faz HTTP de envio ao WhatsApp (Meta ou 360dialog, inclusive o sandbox). Só o mock não.

        Não usa `is_sandbox`: META_IS_TEST_NUMBER vem true por padrão, e um Meta de produção mal configurado
        passaria pela trava (T11).
        """
        return self.wa_provider != "mock"

    @property
    def real_send_allowed(self) -> bool:
        """T11: pode sair POST de envio? Mock sempre; provedor real só com WA_REAL_SEND_ENABLED=true.

        `is True`: um Settings montado sem validadores com um valor qualquer (ex.: a string "1") não libera.
        """
        return not self.sends_real_messages or self.wa_real_send_enabled is True

    @property
    def send_campaign_scope(self) -> frozenset[int] | None:
        """Campanhas que o sender pode enviar; None = todas (WA_SEND_CAMPAIGN_IDS vazio)."""
        return frozenset(int(item) for item in self.wa_send_campaign_ids) or None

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
