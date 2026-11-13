"""Estado compartilhado do limitador de ritmo de envio (M1b, D21)."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class SendRateSlot(Base):
    """Uma linha por chave de ritmo: `number:<provedor>:<id>` (agregado do número) ou `campaign:<id>`.

    `next_slot_at` é o primeiro instante em que a próxima vaga pode sair, no relógio do Postgres. Só guarda
    agenda, não dados pessoais: apagar a tabela inteira é seguro (no pior caso a próxima vaga sai na hora).

    Ritmo adaptativo (só na chave do número): `adaptive_rate` é o ritmo reduzido depois de HTTP 429/130429
    (NULL = sem redução, vale o autorizado); `penalty_level` conta recusas seguidas sem nenhum aceite (base do
    backoff exponencial); `success_streak` conta aceites desde a última recusa (para subir de novo);
    `last_limited_at` é a última recusa; `limited_since` é a primeira recusa desde o último aceite (disjuntor
    sem progresso). Tudo no relógio do Postgres.
    """

    __tablename__ = "send_rate_slots"
    __table_args__ = (
        CheckConstraint("last_rate > 0", name="last_rate_positive"),
        CheckConstraint("adaptive_rate IS NULL OR adaptive_rate > 0", name="adaptive_rate_positive"),
        CheckConstraint("penalty_level >= 0 AND success_streak >= 0", name="adaptive_counters_non_negative"),
    )

    key: Mapped[str] = mapped_column(String(96), primary_key=True)
    next_slot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_rate: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    adaptive_rate: Mapped[float | None] = mapped_column(Float)
    penalty_level: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    success_streak: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_limited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    limited_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
