"""Estado compartilhado do limitador de ritmo de envio (M1b, D21)."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Float, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class SendRateSlot(Base):
    """Uma linha por chave de ritmo: `number:<provedor>:<id>` (agregado do número) ou `campaign:<id>`.

    `next_slot_at` é o primeiro instante em que a próxima vaga pode sair, no relógio do Postgres. Só guarda
    agenda, não dados pessoais: apagar a tabela inteira é seguro (no pior caso a próxima vaga sai na hora).
    """

    __tablename__ = "send_rate_slots"
    __table_args__ = (CheckConstraint("last_rate > 0", name="last_rate_positive"),)

    key: Mapped[str] = mapped_column(String(96), primary_key=True)
    next_slot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_rate: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
