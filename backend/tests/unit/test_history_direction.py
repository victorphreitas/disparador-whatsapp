"""M8.0: direção do histórico só com prova. Números fictícios."""

import pytest

from app.models.enums import MessageDirection, WaEventKind
from app.services.history_direction import (
    AMBIGUOUS,
    CONFLICT,
    FROM_MISSING,
    FROM_UNRECOGNIZED,
    classify_history_direction,
)
from app.webhooks.parser import HistoryInfo, parse

CONTACT = "5521987000001"
CONTACT_WITHOUT_9 = "552187000001"
BUSINESS = "5521900000000"
OTHER = "5521987000099"

IN, OUT, UNKNOWN = MessageDirection.IN, MessageDirection.OUT, MessageDirection.UNKNOWN


@pytest.mark.parametrize(
    ("from_wa_id", "to_wa_id", "business", "expected", "reason"),
    [
        (CONTACT, None, BUSINESS, IN, None),
        (CONTACT_WITHOUT_9, None, BUSINESS, IN, None),  # wa_id sem o 9º dígito casa com o thread
        (BUSINESS, None, BUSINESS, OUT, None),
        (BUSINESS, CONTACT, BUSINESS, OUT, None),
        (BUSINESS, CONTACT_WITHOUT_9, BUSINESS, OUT, None),
        # Sem prova: nunca vira saída.
        (None, None, BUSINESS, UNKNOWN, FROM_MISSING),
        (None, CONTACT, BUSINESS, UNKNOWN, FROM_MISSING),  # `to` sozinho não prova quem enviou
        ("", None, BUSINESS, UNKNOWN, FROM_MISSING),
        (OTHER, None, BUSINESS, UNKNOWN, FROM_UNRECOGNIZED),
        (BUSINESS, None, None, UNKNOWN, FROM_UNRECOGNIZED),  # envelope sem o número do negócio
        ("BR.abc123", None, BUSINESS, UNKNOWN, FROM_UNRECOGNIZED),
        (CONTACT, CONTACT, BUSINESS, UNKNOWN, CONFLICT),  # `to` só existe em mensagem do negócio
        (BUSINESS, OTHER, BUSINESS, UNKNOWN, CONFLICT),  # negócio para outro contato
    ],
)
def test_direction_needs_proof(
    from_wa_id: str | None,
    to_wa_id: str | None,
    business: str | None,
    expected: MessageDirection,
    reason: str | None,
) -> None:
    verdict = classify_history_direction(
        from_wa_id=from_wa_id, to_wa_id=to_wa_id, thread_wa_id=CONTACT, business_wa_id=business
    )
    assert (verdict.direction, verdict.reason) == (expected, reason)


def test_thread_of_the_business_itself_is_ambiguous() -> None:
    verdict = classify_history_direction(
        from_wa_id=BUSINESS, to_wa_id=None, thread_wa_id=BUSINESS, business_wa_id=BUSINESS
    )
    assert (verdict.direction, verdict.reason) == (UNKNOWN, AMBIGUOUS)


def test_reasons_fit_the_review_column() -> None:
    assert all(len(r) <= 64 for r in (FROM_MISSING, FROM_UNRECOGNIZED, AMBIGUOUS, CONFLICT))


def _history(messages: list[dict[str, object]], metadata: dict[str, str] | None) -> dict[str, object]:
    value: dict[str, object] = {
        "messaging_product": "whatsapp",
        "history": [
            {"metadata": {"phase": 0, "chunk_order": 1, "progress": 100}, "threads": [
                {"id": CONTACT, "messages": messages}
            ]}
        ],
    }  # fmt: skip
    if metadata is not None:
        value["metadata"] = metadata
    return {
        "object": "whatsapp_business_account",
        "entry": [{"id": "SYNTH_WABA", "changes": [{"field": "history", "value": value}]}],
    }


def test_parser_carries_direction_signals_without_deciding() -> None:
    envelope = _history(
        [
            {"from": BUSINESS, "to": CONTACT, "id": "wamid.SYNTH.1", "timestamp": "1754000000",
             "type": "text", "text": {"body": "Temos sim!"}},
            {"id": "wamid.SYNTH.2", "timestamp": "1754000300", "type": "text", "text": {"body": "SAIR"}},
        ],
        {"display_phone_number": BUSINESS, "phone_number_id": "SYNTH_PHONE"},
    )  # fmt: skip
    first, second = parse(envelope)
    assert first.kind is WaEventKind.HISTORY and isinstance(first.info, HistoryInfo)
    assert (first.info.from_wa_id, first.info.to_wa_id, first.info.business_wa_id) == (
        BUSINESS,
        CONTACT,
        BUSINESS,
    )
    assert first.key == "hi:wamid.SYNTH.1"  # a chave de idempotência não muda
    assert isinstance(second.info, HistoryInfo)
    assert second.info.from_wa_id is None and second.info.business_wa_id == BUSINESS
    assert second.data["business_wa_id"] == BUSINESS


def test_parser_without_envelope_metadata_has_no_business_number() -> None:
    [event] = parse(
        _history([{"from": BUSINESS, "id": "wamid.SYNTH.3", "timestamp": "1754000000", "type": "text"}], None)
    )
    assert isinstance(event.info, HistoryInfo) and event.info.business_wa_id is None
