from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin, str_enum
from app.models.enums import HeaderType, ParameterFormat, Provider, TemplateCategory, TemplateStatus


class Template(IdMixin, TimestampMixin, Base):
    """Cópia local de um template criado no WhatsApp Manager/Hub (só sincronizamos, D6)."""

    __tablename__ = "templates"
    __table_args__ = (
        UniqueConstraint("provider", "name", "language"),
        CheckConstraint("header_param_count >= 0", name="header_param_count_non_negative"),
        CheckConstraint("body_param_count >= 0", name="body_param_count_non_negative"),
    )

    provider: Mapped[Provider] = mapped_column(str_enum(Provider, "provider"))
    name: Mapped[str] = mapped_column(String(512))
    language: Mapped[str] = mapped_column(String(15))
    category: Mapped[TemplateCategory] = mapped_column(str_enum(TemplateCategory, "category"))
    status: Mapped[TemplateStatus] = mapped_column(
        str_enum(TemplateStatus, "status"),
        default=TemplateStatus.UNKNOWN,
        server_default=TemplateStatus.UNKNOWN.value,
    )
    parameter_format: Mapped[ParameterFormat] = mapped_column(
        str_enum(ParameterFormat, "parameter_format"),
        default=ParameterFormat.POSITIONAL,
        server_default=ParameterFormat.POSITIONAL.value,
    )
    components: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    body_text: Mapped[str | None] = mapped_column(Text)
    header_type: Mapped[HeaderType] = mapped_column(
        str_enum(HeaderType, "header_type"), default=HeaderType.NONE, server_default=HeaderType.NONE.value
    )
    header_param_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    body_param_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    body_param_names: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    # Lista de {"index": int, "type": str, "text": str}.
    buttons: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb")
    )
    provider_template_id: Mapped[str | None] = mapped_column(String(64))
    quality: Mapped[str | None] = mapped_column(String(32))
    rejected_reason: Mapped[str | None] = mapped_column(Text)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
