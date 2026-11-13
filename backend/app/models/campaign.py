import uuid
from datetime import datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin, str_enum
from app.models.enums import (
    QUEUE_STATUSES,
    CampaignStatus,
    OutcomeType,
    Provider,
    RecipientStatus,
    SendEndpoint,
)

_QUEUE_STATUSES_SQL = ", ".join(f"'{status.value}'" for status in QUEUE_STATUSES)


class Campaign(IdMixin, TimestampMixin, Base):
    __tablename__ = "campaigns"
    __table_args__ = (
        CheckConstraint("rate_per_second IS NULL OR rate_per_second > 0", name="rate_per_second_positive"),
        CheckConstraint(
            "send_window_start IS NULL OR send_window_end IS NULL OR send_window_start < send_window_end",
            name="send_window_order",
        ),
        CheckConstraint("budget_cap_usd IS NULL OR budget_cap_usd >= 0", name="budget_cap_non_negative"),
        CheckConstraint("recipients_version >= 0", name="recipients_version_non_negative"),
        CheckConstraint("config_version >= 0", name="config_version_non_negative"),
        CheckConstraint(
            "rate_ceiling_per_second IS NULL OR rate_ceiling_per_second > 0", name="rate_ceiling_positive"
        ),
        # Idempotência da criação (D38): por usuário. Campanhas anteriores ficam com NULL, fora do índice.
        Index(
            "uq_campaigns_created_by_creation_key",
            "created_by",
            "creation_key",
            unique=True,
            postgresql_where=text("creation_key IS NOT NULL"),
        ),
    )

    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[CampaignStatus] = mapped_column(
        str_enum(CampaignStatus, "status"),
        default=CampaignStatus.DRAFT,
        server_default=CampaignStatus.DRAFT.value,
    )
    wa_provider: Mapped[Provider] = mapped_column(str_enum(Provider, "wa_provider"))
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # NULL = usa SEND_RATE_PER_SECOND / SEND_WINDOW_* do .env.
    rate_per_second: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    # Teto do ritmo, gravado no start com o ritmo revisado: o ajuste do admin em campanha iniciada
    # (rate_change) nunca passa dele. NULL = rascunho (o teto é o próprio rate_per_second da revisão).
    rate_ceiling_per_second: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    # Prazo final de envio: depois dele nenhum POST sai e o agendador encerra o que ficou na fila como
    # 'expired'. Em campanha iniciada só pode ser definido ou antecipado, nunca adiado (conteúdo com data).
    send_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    send_window_start: Mapped[time | None] = mapped_column(Time)
    send_window_end: Mapped[time | None] = mapped_column(Time)
    # Índice do botão (texto) → desfecho, ex.: {"0": "interest", "1": "rejection", "2": "opt_out"} (D13).
    button_outcomes: Mapped[dict[str, str]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    budget_cap_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    # {template_id: sha256} dos templates validados no upload (B07.2). O start e o envio (B08) comparam com o
    # template atual: divergência = o conteúdo aprovado na campanha não é mais o que a Meta vai renderizar.
    template_fingerprints: Mapped[dict[str, str]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    # Sobe quando a lista efetiva muda (D27). Nunca volta: A → B → A dá uma terceira versão, porque quem
    # revisou a primeira não viu o que aconteceu depois. O start compara com a versão apresentada na revisão.
    recipients_version: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    # Sobe quando a configuração de envio muda (D28), na mesma transação da mudança. Também nunca volta.
    config_version: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    created_by: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="RESTRICT"))
    approved_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="SET NULL"))
    # Idempotency-Key do POST que criou a campanha e o SHA-256 do payload daquele POST. Gravados uma vez:
    # o PATCH muda a campanha, não a intenção que a criou.
    creation_key: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    creation_fingerprint: Mapped[str | None] = mapped_column(String(64))
    pause_reason: Mapped[str | None] = mapped_column(Text)

    recipients: Mapped[list["CampaignRecipient"]] = relationship(
        back_populates="campaign", lazy="raise", passive_deletes=True
    )


class CampaignRecipient(IdMixin, TimestampMixin, Base):
    """Um destinatário de uma campanha. ESTA TABELA É A FILA (D2): o worker usa FOR UPDATE SKIP LOCKED."""

    __tablename__ = "campaign_recipients"
    __table_args__ = (
        # Idempotência no banco: no máximo 1 envio por (campanha, contato).
        UniqueConstraint("campaign_id", "contact_id"),
        Index(
            "ix_campaign_recipients_queue",
            "next_attempt_at",
            "id",
            postgresql_where=text(f"status IN ({_QUEUE_STATUSES_SQL})"),
        ),
        Index("ix_campaign_recipients_campaign_id_status", "campaign_id", "status"),
        Index("ix_campaign_recipients_contact_id_sent_at", "contact_id", "sent_at"),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        CheckConstraint("deferred_count >= 0", name="deferred_count_non_negative"),
        CheckConstraint("rate_limited_count >= 0", name="rate_limited_count_non_negative"),
        CheckConstraint("cost_usd IS NULL OR cost_usd >= 0", name="cost_usd_non_negative"),
        # Quem está na fila sempre tem quando sair (o worker ordena e filtra por next_attempt_at).
        CheckConstraint(
            f"status NOT IN ({_QUEUE_STATUSES_SQL}) OR next_attempt_at IS NOT NULL",
            name="queue_has_next_attempt",
        ),
        # Linha sem contato (telefone inválido) ou sem template só existe como 'skipped' (relatório/export).
        CheckConstraint(
            "status = 'skipped' OR (contact_id IS NOT NULL AND template_id IS NOT NULL)",
            name="valid_refs",
        ),
        # Reenvio idempotente das linhas sem contato: casadas pelo telefone como veio no CSV.
        Index(
            "uq_campaign_recipients_campaign_id_raw_phone",
            "campaign_id",
            "raw_phone",
            unique=True,
            postgresql_where=text("contact_id IS NULL"),
        ),
    )

    campaign_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("campaigns.id", ondelete="CASCADE"))
    # NULL só em linhas 'skipped' (INVALID_PHONE / TEMPLATE_NOT_FOUND).
    contact_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("contacts.id", ondelete="RESTRICT"))
    template_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("templates.id", ondelete="RESTRICT")
    )
    row_number: Mapped[int | None] = mapped_column(Integer)  # linha do CSV de origem
    raw_phone: Mapped[str | None] = mapped_column(Text)  # telefone como veio no CSV
    # Lista para POSITIONAL, dict para NAMED.
    params: Mapped[list[Any] | dict[str, Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    header_media_url: Mapped[str | None] = mapped_column(Text)
    status: Mapped[RecipientStatus] = mapped_column(
        str_enum(RecipientStatus, "status"),
        default=RecipientStatus.DRAFT,
        server_default=RecipientStatus.DRAFT.value,
    )
    validation_errors: Mapped[list[Any]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    wamid: Mapped[str | None] = mapped_column(String(255), unique=True)
    wa_id: Mapped[str | None] = mapped_column(String(20))
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    deferred_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Recusas por ritmo (HTTP 429 / 130429) sem aceitação: não gastam tentativa (a linha volta à fila); só
    # contam aqui, para diagnóstico. Quem limita a linha é o prazo final da campanha.
    rate_limited_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # POST autorizado pela porta do worker: o envio PODE ter saído, nunca é prova de envio. Nulo em 'sending'
    # é reserva, com início em updated_at, e prova que o POST não começou.
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[int | None] = mapped_column(Integer)
    last_error_title: Mapped[str | None] = mapped_column(Text)
    last_error_detail: Mapped[str | None] = mapped_column(Text)
    endpoint_used: Mapped[SendEndpoint | None] = mapped_column(str_enum(SendEndpoint, "endpoint_used"))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[OutcomeType | None] = mapped_column(str_enum(OutcomeType, "outcome"))
    pricing_category: Mapped[str | None] = mapped_column(String(32))
    billable: Mapped[bool | None] = mapped_column(Boolean)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    # Entrega INFERIDA por resposta com correlação forte (D15): nunca preenche delivered_at nem muda status.
    delivery_inferred: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    delivery_inferred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Horário (do evento) do desfecho automático atual: o último clique válido vence (decisão 2a).
    outcome_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Snapshot da tentativa autorizada mais recente (D13): gravado na porta, antes do POST. Cada mensagem
    # aceita leva uma cópia imutável em messages.send_snapshot; uma nova tentativa nunca altera a anterior.
    send_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    campaign: Mapped[Campaign] = relationship(back_populates="recipients", lazy="raise")
