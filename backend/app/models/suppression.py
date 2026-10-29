from sqlalchemy import CheckConstraint, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin, str_enum
from app.models.contact import PHONE_DIGITS_CHECK
from app.models.enums import SuppressionReason, SuppressionSource


class Suppression(IdMixin, TimestampMixin, Base):
    """Lista global de supressão: número aqui nunca recebe marketing."""

    __tablename__ = "suppressions"
    __table_args__ = (CheckConstraint(PHONE_DIGITS_CHECK, name="phone_e164_digits"),)

    phone_e164: Mapped[str] = mapped_column(String(15), unique=True)
    reason: Mapped[SuppressionReason] = mapped_column(str_enum(SuppressionReason, "reason"))
    source: Mapped[SuppressionSource] = mapped_column(str_enum(SuppressionSource, "source"))
    note: Mapped[str | None] = mapped_column(Text)
