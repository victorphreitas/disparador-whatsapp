from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin, str_enum
from app.models.enums import Provider


class WebhookEvent(IdMixin, TimestampMixin, Base):
    """Log imutável do evento recebido no webhook; o worker processa depois (CLAUDE.md, regra 5).

    Limitação temporária: `payload` preserva o conteúdo JSON para reprocessamento, mas não a representação
    original em bytes. `body_sha256` é calculado sobre esses bytes, e não é possível recalcular depois o HMAC
    sobre eles. O evento só recebe HTTP 200 após commit durável.
    """

    __tablename__ = "webhook_events"
    __table_args__ = (
        Index("ix_webhook_events_unprocessed", "id", postgresql_where=text("processed_at IS NULL")),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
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
    error: Mapped[str | None] = mapped_column(Text)
