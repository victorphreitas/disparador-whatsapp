"""Mídia de uma mensagem como REFERÊNCIA (M8.5, PLANO_M8 §3.6). Nenhum arquivo, URL ou miniatura é guardado.

Uma linha por mensagem. Os CHECKs garantem no banco que nada é inventado: só `referenced` tem `media_id`, e
`mime_type`, `sha256` e `filename` só existem junto com o identificador que veio do provedor.
"""

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.models.base import IdMixin, TimestampMixin, str_enum
from app.models.enums import MediaAvailability, MediaReason, MediaSource


class MessageMedia(IdMixin, TimestampMixin, Base):
    __tablename__ = "message_media"
    __table_args__ = (
        CheckConstraint("(availability = 'referenced') = (media_id IS NOT NULL)", name="id_iff_referenced"),
        CheckConstraint(
            "availability = 'referenced' OR (mime_type IS NULL AND sha256 IS NULL AND filename IS NULL)",
            name="details_only_with_id",
        ),
        CheckConstraint(
            "(availability = 'referenced' AND reason IS NULL)"
            " OR (availability = 'unavailable' AND reason IN ('placeholder', 'no_media_id'))"
            " OR (availability = 'unknown' AND reason = 'unrecognized_type')",
            name="reason_matches_availability",
        ),
    )

    message_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("messages.id", ondelete="CASCADE"), unique=True
    )
    # Tipo original da mídia quando conhecido (image, audio…); no tipo não reconhecido, o valor recebido.
    kind: Mapped[str | None] = mapped_column(String(32))
    availability: Mapped[MediaAvailability] = mapped_column(str_enum(MediaAvailability, "availability"))
    reason: Mapped[MediaReason | None] = mapped_column(str_enum(MediaReason, "reason"), nullable=True)
    media_id: Mapped[str | None] = mapped_column(String(255))
    mime_type: Mapped[str | None] = mapped_column(String(128))
    sha256: Mapped[str | None] = mapped_column(String(128))  # como veio, sem conferir
    filename: Mapped[str | None] = mapped_column(String(255))  # documento; nunca exposto em relatório
    source: Mapped[MediaSource] = mapped_column(str_enum(MediaSource, "source"))
