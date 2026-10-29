from decimal import Decimal

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Numeric, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin, str_enum
from app.models.enums import OutcomeSource, OutcomeType


class Outcome(IdMixin, TimestampMixin, Base):
    """Desfecho de uma conversa (interesse, rejeição, venda...), atribuído à campanha quando houver."""

    __tablename__ = "outcomes"
    __table_args__ = (CheckConstraint("value_brl IS NULL OR value_brl >= 0", name="value_brl_non_negative"),)

    campaign_recipient_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("campaign_recipients.id", ondelete="SET NULL"), index=True
    )
    conversation_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("conversations.id", ondelete="CASCADE"), index=True
    )
    contact_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("contacts.id", ondelete="CASCADE"), index=True
    )
    type: Mapped[OutcomeType] = mapped_column(str_enum(OutcomeType, "type"))
    source: Mapped[OutcomeSource] = mapped_column(str_enum(OutcomeSource, "source"))
    value_brl: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="SET NULL"))
