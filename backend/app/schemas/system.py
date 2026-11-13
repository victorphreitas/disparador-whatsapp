"""GET /system/status (M3): estado operacional GLOBAL, lido do banco, válido com vários workers.

Nada aqui é estado da memória de um processo. Onde o valor é a configuração deste processo da API (e não dos
workers), o campo diz isso (`api_config`); a configuração de cada worker vem do heartbeat dele.
"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

WorkerState = Literal["active", "silent", "stopped"]


class WorkerRate(BaseModel):
    number_key: str | None = None
    per_second: float | None = None
    coexistence: bool | None = None
    max_start_lag_ms: float | None = None


class WorkerRealSend(BaseModel):
    """T11, do heartbeat do worker. Tudo None = worker antigo, sem o campo (tratado como desconhecido)."""

    real_provider: bool | None = None  # provedor que faz HTTP de envio (Meta ou 360dialog)
    enabled: bool | None = None  # WA_REAL_SEND_ENABLED deste worker
    allowed: bool | None = None  # pode fazer POST de envio agora


class WorkerOut(BaseModel):
    worker_id: str
    host: str | None
    pid: int | None
    version: str | None
    provider: str | None
    event_processor: bool | None
    rate: WorkerRate
    real_send: WorkerRealSend
    last_seen_at: datetime | None
    age_seconds: float | None
    state: WorkerState


class WorkersOut(BaseModel):
    active: int
    silent_after_seconds: int
    rate_config_consistent: bool  # todos os workers ativos com o mesmo número e o mesmo ritmo
    items: list[WorkerOut]


class WebhookOut(BaseModel):
    last_received_at: datetime | None
    age_seconds: float | None


class QueueOut(BaseModel):
    ready: int  # na fila, já liberadas para sair
    scheduled: int  # na fila, com horário futuro (retentativa, 131049)
    reserved: int  # 'sending' sem locked_at: o POST comprovadamente não começou
    authorized: int  # 'sending' com locked_at: POST autorizado (pode ter saído)
    unknown: int  # aceitação desconhecida: nunca reenviada automaticamente
    oldest_ready_seconds: float | None


class NumberSlotOut(BaseModel):
    key: str
    next_slot_at: datetime
    last_rate: float
    # Ritmo adaptativo (recusas por ritmo): None = sem redução, vale o autorizado.
    adaptive_rate: float | None = None
    penalty_level: int = 0  # recusas seguidas sem nenhum aceite
    last_limited_at: datetime | None = None
    limited_since: datetime | None = None  # primeira recusa desde o último aceite (disjuntor)


class RateLimitHitsOut(BaseModel):
    key: str
    count: int
    window_start: str | None
    last_at: str | None
    alerted: bool


class RateApiConfig(BaseModel):
    number_key: str
    per_second: float
    coexistence: bool
    coexistence_max_per_second: float
    max_start_lag_ms: float
    slot_interval_ms: float
    max_effective_per_second: float  # N/(1+L): teto real de chamadas com a cerca


class RateOut(BaseModel):
    api_config: RateApiConfig
    number_slots: list[NumberSlotOut]
    rate_limit_hits: list[RateLimitHitsOut]


class RealSendApiConfig(BaseModel):
    """Configuração deste processo da API: não prova o que os workers fazem (ver `workers`)."""

    provider: str
    real_provider: bool
    enabled: bool
    allowed: bool


class RealSendWorkers(BaseModel):
    """Configuração EFETIVA dos workers ativos, do heartbeat de cada um."""

    active: int
    allowed: int  # ativos que podem fazer POST de envio
    blocked: int  # ativos com provedor real e a trava fechada
    unknown: int  # ativos sem a informação (versão anterior à T11)
    consistent: bool  # todos os ativos concordam (e nenhum desconhecido)


class RealSendOut(BaseModel):
    api_config: RealSendApiConfig
    workers: RealSendWorkers
    held_ready: int  # linhas prontas paradas porque nenhum worker ativo pode enviar
    warning: str | None  # texto em português quando há algo a fazer


class TemplateFatalOut(BaseModel):
    campaign_id: int
    count: int
    last_at: str | None


class MessagingLimitOut(BaseModel):
    used_last_24h: int  # calculado agora, sobre todos os envios
    limit: int  # configuração deste processo da API
    last_worker_check: dict[str, Any] | None  # último cálculo gravado por um worker


class AlertOut(BaseModel):
    at: str | None
    campaign_id: int | None
    code: int | None
    message: str


class SystemStatusOut(BaseModel):
    as_of: datetime
    scope: Literal["global"] = "global"
    workers: WorkersOut
    webhook: WebhookOut
    queue: QueueOut
    events: dict[str, Any]
    messaging_limit: MessagingLimitOut
    rate: RateOut
    real_send: RealSendOut
    template_fatal: list[TemplateFatalOut]
    alerts: list[AlertOut]  # mais recente primeiro
