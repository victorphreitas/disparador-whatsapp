from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin, str_enum
from app.models.enums import Provider, QuarantineReason


class WebhookEvent(IdMixin, TimestampMixin, Base):
    """Log imutável do evento recebido no webhook; o worker processa depois (CLAUDE.md, regra 5).

    `payload` é o JSON para o processador. Os bytes originais ficam em `webhook_raw_bodies` (D11), gravados na
    mesma transação e com retenção própria. O evento só recebe HTTP 200 após commit durável.

    Estados (M2): pendente (processed_at e quarantined_at nulos); processado (processed_at); em quarentena
    (quarantined_at, com motivo); quarentena descartada (dismissed_at + processed_at).
    """

    __tablename__ = "webhook_events"
    __table_args__ = (
        Index("ix_webhook_events_unprocessed", "id", postgresql_where=text("processed_at IS NULL")),
        Index(
            "ix_webhook_events_quarantined",
            "quarantined_at",
            postgresql_where=text("quarantined_at IS NOT NULL AND dismissed_at IS NULL"),
        ),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        CheckConstraint(
            "(quarantined_at IS NULL) = (quarantine_reason IS NULL)", name="quarantine_has_reason"
        ),
    )

    # sha256 dos bytes recebidos: deduplica só requisições byte a byte idênticas, não eventos individuais.
    body_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    provider: Mapped[Provider] = mapped_column(str_enum(Provider, "provider"))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Sem Authorization nem assinatura.
    headers: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default=text("'{}'::jsonb"))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Tipo e mensagem curta do último erro do processador, nunca o payload.
    error: Mapped[str | None] = mapped_column(Text)
    # Backoff: o processador só pega a linha depois deste instante.
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    quarantined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    quarantine_reason: Mapped[QuarantineReason | None] = mapped_column(
        str_enum(QuarantineReason, "quarantine_reason")
    )
    # Código curto do motivo (ex.: phone_number_mismatch). Nunca um valor recebido.
    quarantine_detail: Mapped[str | None] = mapped_column(String(64))
    # Perfil de autenticação com que o receptor aceitou o envelope. Envelope do perfil direct só é processado
    # ou reenfileirado com o canal conferido de novo, mesmo que o perfil atual seja outro.
    auth_profile: Mapped[str | None] = mapped_column(String(32))
    # Quarentena encerrada sem processar, por decisão auditada de um admin.
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WebhookRawBody(Base):
    """Bytes originais do webhook (D11), separados do JSON e sem acesso pela API.

    O CHECK garante no banco que `sha256` é o hash de `body`: integridade verificável sem confiar no código.
    Nenhum header é guardado aqui, só o corpo. A retenção é por `expires_at` (WEBHOOK_RAW_RETENTION_DAYS).
    """

    __tablename__ = "webhook_raw_bodies"
    __table_args__ = (CheckConstraint("sha256 = encode(sha256(body), 'hex')", name="sha256_matches_body"),)

    webhook_event_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("webhook_events.id", ondelete="CASCADE"), primary_key=True
    )
    body: Mapped[bytes] = mapped_column(LargeBinary)
    sha256: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
