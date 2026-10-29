from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin, str_enum
from app.models.enums import OptInStatus

# Telefone normalizado: só dígitos, com DDI (ex.: 5521999998888).
PHONE_DIGITS_CHECK = "phone_e164 ~ '^[0-9]{8,15}$'"


class Contact(IdMixin, TimestampMixin, Base):
    __tablename__ = "contacts"
    __table_args__ = (CheckConstraint(PHONE_DIGITS_CHECK, name="phone_e164_digits"),)

    phone_e164: Mapped[str] = mapped_column(String(15), unique=True)
    # wa_id devolvido pela API no envio (pode vir sem o 9º dígito no Brasil).
    wa_id: Mapped[str | None] = mapped_column(String(20), index=True)
    name: Mapped[str | None] = mapped_column(String(200))
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    opt_in_status: Mapped[OptInStatus] = mapped_column(
        str_enum(OptInStatus, "opt_in_status"),
        default=OptInStatus.UNKNOWN,
        server_default=OptInStatus.UNKNOWN.value,
    )
    opt_in_source: Mapped[str | None] = mapped_column(Text)
    opt_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opted_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_inbound_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_marketing_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
