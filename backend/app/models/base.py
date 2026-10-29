"""Peças comuns dos modelos: PK identity, timestamps e enums como texto + CHECK."""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, DateTime, Enum, Identity, func
from sqlalchemy.orm import Mapped, mapped_column


def str_enum[E: StrEnum](enum_cls: type[E], name: str) -> Enum:
    """VARCHAR(32) + CHECK com os VALORES do enum (não os nomes dos membros).

    `name` vira o nome do CHECK pela naming convention: ck_<tabela>_<name>.
    """
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda cls: [member.value for member in cls],
        validate_strings=True,
    )


class IdMixin:
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True, sort_order=-100)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, sort_order=100
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
        sort_order=101,
    )
