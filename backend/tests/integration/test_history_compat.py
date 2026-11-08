"""Compatibilidade de versões (M8.2 §5): o que o código ANTERIOR faz com os dados novos. Banco temporário.

Revisão da afirmação do M8.1 ("rollback só do código é seguro"): NÃO é sempre seguro. O código anterior ao
M8.0 não conhece `direction = 'unknown'` e falha ao LER essas linhas (o enum do SQLAlchemy recusa o valor).
"""

from enum import StrEnum

import pytest
from sqlalchemy import select, text, type_coerce
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Message, WaEvent
from app.models.base import str_enum


class DirectionBeforeM80(StrEnum):
    IN = "in"
    OUT = "out"


SEED = """
WITH c AS (
    INSERT INTO contacts (phone_e164, attributes, opt_in_status) VALUES ('5521987000001', '{}', 'unknown')
    RETURNING id
), conv AS (
    INSERT INTO conversations (contact_id) SELECT id FROM c RETURNING id, contact_id
)
INSERT INTO messages (conversation_id, contact_id, direction, origin, type)
SELECT conv.id, conv.contact_id, :direction, 'history', 'text' FROM conv
"""


async def test_code_before_m80_cannot_read_unknown_direction(db_session: AsyncSession) -> None:
    await db_session.execute(text(SEED), {"direction": "unknown"})
    await db_session.commit()
    old_type = str_enum(DirectionBeforeM80, "direction")
    with pytest.raises(LookupError):
        (await db_session.execute(select(type_coerce(Message.__table__.c.direction, old_type)))).all()
    await db_session.rollback()
    # O código atual lê normalmente.
    assert (await db_session.scalars(select(Message.direction))).one().value == "unknown"


async def test_older_writers_still_satisfy_the_new_constraints(db_session: AsyncSession) -> None:
    """O processador do M8.0/M8.1 grava wa_events só com webhook_event_id: o CHECK one_source aceita."""
    webhook_event_id = await db_session.scalar(
        text(
            "INSERT INTO webhook_events (body_sha256, provider, payload)"
            " VALUES (:s, 'mock', '{}') RETURNING id"
        ),
        {"s": "b" * 64},
    )
    await db_session.execute(
        text(
            "INSERT INTO wa_events (webhook_event_id, event_key, kind, result, data)"
            " VALUES (:w, 'in:SINTETICO', 'inbound', 'applied', '{}')"
        ),
        {"w": webhook_event_id},
    )
    await db_session.commit()
    assert (await db_session.scalars(select(WaEvent.history_chunk_id))).one() is None
