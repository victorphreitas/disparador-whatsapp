"""Agenda do app WhatsApp Business (M8.6, `smb_app_state_sync`), separada do cadastro do Pulso.

O que vem do app fica AQUI e nunca sobrescreve `contacts.name`, consentimento ou supressão: o cadastro manual
(CSV, tela) e o do app são distinguíveis. Uma linha por (canal, telefone canônico). `contact_id` nulo = só uma
remoção chegou para um número que o Pulso não conhece (marca de remoção, para a ordem de chegada não
importar).
"""

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin, str_enum
from app.models.contact import PHONE_DIGITS_CHECK
from app.models.enums import AppContactState


class ContactAppEntry(IdMixin, TimestampMixin, Base):
    __tablename__ = "contact_app_entries"
    __table_args__ = (
        UniqueConstraint("channel_id", "phone_e164"),
        CheckConstraint(PHONE_DIGITS_CHECK, name="phone_e164_digits"),
        CheckConstraint("state <> 'present' OR contact_id IS NOT NULL", name="present_has_contact"),
        CheckConstraint("(state = 'removed') = (removed_at IS NOT NULL)", name="removed_at_iff_removed"),
    )

    channel_id: Mapped[str] = mapped_column(String(64))  # phone_number_id do canal
    phone_e164: Mapped[str] = mapped_column(String(15))
    contact_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("contacts.id", ondelete="CASCADE"), index=True
    )
    state: Mapped[AppContactState] = mapped_column(str_enum(AppContactState, "state"))
    full_name: Mapped[str | None] = mapped_column(String(200))  # nunca em log nem relatório
    first_name: Mapped[str | None] = mapped_column(String(200))
    # Horário do provedor da última ação aplicada: só uma ação mais nova muda o estado.
    last_action_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
