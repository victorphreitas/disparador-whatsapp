from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin, str_enum
from app.models.enums import OptInStatus

# Telefone normalizado: só dígitos, com DDI (ex.: 5521999998888).
PHONE_DIGITS_CHECK = "phone_e164 ~ '^[0-9]{8,15}$'"


class Contact(IdMixin, TimestampMixin, Base):
    __tablename__ = "contacts"
    __table_args__ = (
        CheckConstraint(PHONE_DIGITS_CHECK, name="phone_e164_digits"),
        Index(
            "uq_contacts_wa_user_id",
            "wa_user_id",
            unique=True,
            postgresql_where=text("wa_user_id IS NOT NULL"),
        ),
    )

    phone_e164: Mapped[str] = mapped_column(String(15), unique=True)
    # wa_id devolvido pela API no envio (pode vir sem o 9º dígito no Brasil).
    wa_id: Mapped[str | None] = mapped_column(String(20), index=True)
    # BSUID (user_id) da Meta: depois da GA dos usernames, eventos podem vir sem wa_id.
    wa_user_id: Mapped[str | None] = mapped_column(String(64))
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
    # Bloqueio técnico de entrega (131026), distinto da supressão: não é opt-out e expira
    # (services/delivery_blocks.py).
    delivery_blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivery_block_code: Mapped[int | None] = mapped_column(Integer)
    delivery_blocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
