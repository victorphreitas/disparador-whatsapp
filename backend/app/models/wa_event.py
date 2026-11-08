"""Eventos lógicos extraídos dos envelopes (M2) e candidatos a supressão vindos do histórico (D17)."""

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin, str_enum
from app.models.enums import (
    CandidateAutoResolution,
    CandidateRule,
    CandidateStatus,
    WaEventKind,
    WaEventResult,
)


class WaEvent(IdMixin, TimestampMixin, Base):
    """Um evento lógico (status, mensagem, echo...). `event_key` UNIQUE é a idempotência do processador.

    O mesmo evento em envelopes diferentes (bytes diferentes) vira uma linha só e é aplicado uma vez.
    """

    __tablename__ = "wa_events"
    __table_args__ = (
        Index(
            "ix_wa_events_rematch",
            "next_rematch_at",
            postgresql_where=text("result = 'unmatched'"),
        ),
        Index("ix_wa_events_kind_occurred_at", "kind", "occurred_at"),
        # M8.1: a origem é um envelope de webhook OU um chunk de importação de histórico, nunca as duas.
        CheckConstraint("num_nonnulls(webhook_event_id, history_chunk_id) = 1", name="one_source"),
    )

    webhook_event_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("webhook_events.id", ondelete="CASCADE"), index=True
    )
    history_chunk_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("history_import_chunks.id", ondelete="RESTRICT"), index=True
    )
    event_key: Mapped[str] = mapped_column(Text, unique=True)
    kind: Mapped[WaEventKind] = mapped_column(str_enum(WaEventKind, "kind"))
    wamid: Mapped[str | None] = mapped_column(String(255), index=True)
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    campaign_recipient_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("campaign_recipients.id", ondelete="SET NULL"), index=True
    )
    result: Mapped[WaEventResult] = mapped_column(str_enum(WaEventResult, "result"))
    # Código curto do resultado (ex.: callback_in_flight, payload_context_mismatch). Nunca PII.
    detail: Mapped[str | None] = mapped_column(String(64))
    # Só o sub-objeto do evento (contém PII como o envelope): nunca vai para log.
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)
    rematch_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_rematch_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SuppressionCandidate(IdMixin, TimestampMixin, Base):
    """Pedido de saída encontrado no histórico (D17): bloqueio provisório de marketing até a conciliação."""

    __tablename__ = "suppression_candidates"
    __table_args__ = (
        # M8.1: resolução automática reaproveita os estados existentes, sempre como decisão do sistema.
        CheckConstraint(
            "auto_resolution IS NULL"
            " OR (decided_by IS NULL AND decided_at IS NOT NULL AND reason IS NOT NULL)",
            name="auto_resolution_by_system",
        ),
        CheckConstraint(
            "auto_resolution IS NULL"
            " OR (auto_resolution = 'direction_out' AND status = 'dismissed')"
            " OR (auto_resolution = 'already_suppressed' AND status = 'confirmed')",
            name="auto_resolution_matches_status",
        ),
    )

    contact_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("contacts.id", ondelete="CASCADE"), index=True
    )
    message_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("messages.id", ondelete="SET NULL"))
    wa_event_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("wa_events.id", ondelete="SET NULL"), unique=True
    )
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rule: Mapped[CandidateRule] = mapped_column(str_enum(CandidateRule, "rule"))
    status: Mapped[CandidateStatus] = mapped_column(
        str_enum(CandidateStatus, "status"),
        default=CandidateStatus.PENDING,
        server_default=CandidateStatus.PENDING.value,
        index=True,
    )
    decided_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text)
    # M8.1 (aplicado no M8.2): nulo = pendente ou decisão humana.
    auto_resolution: Mapped[CandidateAutoResolution | None] = mapped_column(
        str_enum(CandidateAutoResolution, "auto_resolution")
    )
    history_import_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("history_imports.id", ondelete="SET NULL"), index=True
    )
