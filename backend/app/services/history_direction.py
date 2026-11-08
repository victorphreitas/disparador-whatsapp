"""Direção de uma mensagem do histórico da coexistência (M8.0). Função pura: sem banco, sem I/O.

Regra: a direção só é definida com prova; na falta dela fica UNKNOWN e vai para revisão. Nunca se presume que
a mensagem foi enviada pela empresa (o erro antigo: item sem `from` virava saída, e um "SAIR" do cliente se
perdia).

Sinais (Meta, histórico da coexistência): `threads[].id` = o contato; `from` = quem escreveu; `to` aparece
só nas cópias de mensagens do negócio; `metadata.display_phone_number` = o número do negócio. Números BR casam
com e sem o 9º dígito.
"""

from dataclasses import dataclass

from app.models.enums import MessageDirection
from app.services.phone import br_variants

# Motivos (cabem em messages.review_reason, String(64)).
FROM_MISSING = "history_from_missing"
FROM_UNRECOGNIZED = "history_from_unrecognized"
AMBIGUOUS = "history_direction_ambiguous"
CONFLICT = "history_direction_conflict"


@dataclass(frozen=True)
class HistoryDirection:
    direction: MessageDirection
    reason: str | None = None  # preenchido só quando UNKNOWN


def _same(a: str | None, b: str | None) -> bool:
    return bool(a and b and br_variants(a) & br_variants(b))


def classify_history_direction(
    *, from_wa_id: str | None, to_wa_id: str | None, thread_wa_id: str, business_wa_id: str | None
) -> HistoryDirection:
    if not from_wa_id:
        return HistoryDirection(MessageDirection.UNKNOWN, FROM_MISSING)
    from_contact = _same(from_wa_id, thread_wa_id)
    from_business = _same(from_wa_id, business_wa_id)
    if from_contact and from_business:
        return HistoryDirection(MessageDirection.UNKNOWN, AMBIGUOUS)  # thread do próprio número do negócio
    if from_contact:
        if to_wa_id is not None:
            # `to` só existe em mensagem do negócio: contradiz um `from` igual ao contato.
            return HistoryDirection(MessageDirection.UNKNOWN, CONFLICT)
        return HistoryDirection(MessageDirection.IN)
    if from_business:
        if to_wa_id is not None and not _same(to_wa_id, thread_wa_id):
            # Mensagem do negócio para outro contato que não o da conversa.
            return HistoryDirection(MessageDirection.UNKNOWN, CONFLICT)
        return HistoryDirection(MessageDirection.OUT)
    # `from` que não é o contato nem o número do negócio (ou o envelope não informou o número do negócio).
    return HistoryDirection(MessageDirection.UNKNOWN, FROM_UNRECOGNIZED)
