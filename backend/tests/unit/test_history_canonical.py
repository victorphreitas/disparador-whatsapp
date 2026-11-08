"""M8.2: núcleo canônico do histórico (funções puras). Todos os ids, números e textos são fictícios."""

import copy
import json
from typing import Any

import pytest

from app.models.enums import QuarantineReason, WaEventKind
from app.providers.mock import MOCK_DISPLAY_NUMBER, MOCK_PHONE_NUMBER_ID, MOCK_WABA_ID
from app.services.history_canonical import (
    CANONICAL_FILE,
    CANONICAL_FILE_FORMAT,
    META_WEBHOOK,
    PARTNER_WEBHOOK,
    ChannelEvidence,
    ExpectedChannel,
    canonical_file_chunks,
    has_meta_history,
    identity_problem,
    is_partner_history,
    message_events,
    meta_history_chunks,
    partner_history_chunks,
)
from app.webhooks.channel import channel_verdict
from app.webhooks.parser import InvalidEnvelope, parse

THREAD = "5521900000011"
EXPECTED = ExpectedChannel(MOCK_PHONE_NUMBER_ID, MOCK_WABA_ID, MOCK_DISPLAY_NUMBER)


def chunk(order: int = 2, progress: int = 60, **extra: Any) -> dict[str, Any]:
    """O chunk canônico do PLANO_M8 §5.1 (fictício)."""
    return {
        "metadata": {"phase": 1, "chunk_order": order, "progress": progress},
        "threads": [
            {
                "id": THREAD,
                "messages": [
                    {
                        "from": THREAD,
                        "id": "wamid.SYNTH.H1",
                        "timestamp": "1754000000",
                        "type": "text",
                        "text": {"body": "Vocês têm o tamanho M?"},
                        "history_context": {"status": "read"},
                    },
                    {
                        "from": MOCK_DISPLAY_NUMBER,
                        "to": THREAD,
                        "id": "wamid.SYNTH.H2",
                        "timestamp": "1754000300",
                        "type": "text",
                        "text": {"body": "Temos sim!"},
                        "history_context": {"status": "delivered"},
                    },
                ],
            }
        ],
        **extra,
    }


def meta(
    *elements: dict[str, Any], waba: str = MOCK_WABA_ID, phone: str = MOCK_PHONE_NUMBER_ID
) -> dict[str, Any]:
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": waba,
                "changes": [
                    {
                        "field": "history",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": MOCK_DISPLAY_NUMBER,
                                "phone_number_id": phone,
                            },
                            "history": list(elements),
                        },
                    }
                ],
            }
        ],
    }


def partner(
    *elements: dict[str, Any], waba: str = MOCK_WABA_ID, phone: str = MOCK_PHONE_NUMBER_ID
) -> dict[str, Any]:
    return {
        "id": "SYNTH-EVT-1",
        "event": "history",
        "data": {
            "id": waba,
            "messaging_product": "whatsapp",
            "metadata": {"display_phone_number": MOCK_DISPLAY_NUMBER, "phone_number_id": phone},
            "history": list(elements),
        },
    }


def canonical_file(*elements: dict[str, Any], **channel: Any) -> bytes:
    declared = {
        "phone_number_id": MOCK_PHONE_NUMBER_ID,
        "waba_id": MOCK_WABA_ID,
        "display_phone_number": MOCK_DISPLAY_NUMBER,
    } | channel
    return json.dumps(
        {"format": CANONICAL_FILE_FORMAT, "channel": declared, "history": list(elements)}
    ).encode()


# ---------------- um contrato, três entradas ----------------


def test_meta_partner_and_file_normalize_to_the_same_chunk() -> None:
    [from_meta] = meta_history_chunks(meta(chunk()))
    [from_partner] = partner_history_chunks(partner(chunk()))
    _, [from_file] = canonical_file_chunks(canonical_file(chunk()))
    assert (from_meta.source_format, from_partner.source_format, from_file.source_format) == (
        META_WEBHOOK,
        PARTNER_WEBHOOK,
        CANONICAL_FILE,
    )
    # Mesma identidade e mesmas mensagens, qualquer que seja o envelope.
    assert from_meta.sha256 == from_partner.sha256 == from_file.sha256
    assert (from_meta.phase, from_meta.chunk_order, from_meta.progress, from_meta.item_count) == (1, 2, 60, 2)
    for normalized in (from_meta, from_partner, from_file):
        assert normalized.channel == ChannelEvidence(MOCK_PHONE_NUMBER_ID, MOCK_WABA_ID, MOCK_DISPLAY_NUMBER)
        events = message_events(normalized)
        assert [(e.kind, e.key) for e in events] == [
            (WaEventKind.HISTORY, "hi:wamid.SYNTH.H1"),
            (WaEventKind.HISTORY, "hi:wamid.SYNTH.H2"),
        ]
        assert [e.info.history_status for e in events if e.info] == ["read", "delivered"]  # type: ignore[union-attr]
        assert events[0].data["chunk"] == {
            "sha256": normalized.sha256,
            "phase": 1,
            "chunk_order": 2,
            "progress": 60,
        }


def test_the_parser_leaves_history_to_the_canonical_core() -> None:
    envelope = meta(chunk())
    assert has_meta_history(envelope) and not is_partner_history(envelope)
    assert parse(envelope, include_history=False) == []
    assert [e.kind for e in parse(envelope)] == [WaEventKind.HISTORY, WaEventKind.HISTORY]  # compatível


def test_unknown_fields_are_traced_by_name_never_dropped() -> None:
    element = chunk(novo_campo={"x": 1})
    element["metadata"]["fase_extra"] = 9
    element["threads"][0]["rotulo"] = "VIP"
    element["threads"][0]["messages"][0]["campo_da_mensagem"] = True
    envelope = partner(element)
    envelope["data"]["extra_data"] = 1
    [normalized] = partner_history_chunks(envelope)
    assert normalized.unknown_fields == (
        "data.extra_data",
        "metadata.fase_extra",
        "novo_campo",
        "threads[].rotulo",
    )
    # O elemento original fica inteiro (entra no SHA-256), e a mensagem também, em wa_events.data.
    assert normalized.element["novo_campo"] == {"x": 1}
    event = message_events(normalized)[0]
    assert event.data["message"]["campo_da_mensagem"] is True
    assert event.data["unknown_fields"] == list(normalized.unknown_fields)
    assert partner_history_chunks(partner(chunk()))[0].sha256 != normalized.sha256


def test_declined_variant_in_the_element_or_in_the_value() -> None:
    declined = {"errors": [{"code": 2593109, "title": "History sync is turned off"}]}
    [in_element] = meta_history_chunks(meta(declined))
    envelope = meta()
    envelope["entry"][0]["changes"][0]["value"]["errors"] = declined["errors"]
    [in_value] = meta_history_chunks(envelope)
    for normalized in (in_element, in_value):
        assert normalized.declined and normalized.item_count == 0 and normalized.sha256 == in_element.sha256
    [other_error] = meta_history_chunks(meta({"errors": [{"code": 131000}]}))
    assert not other_error.declined


@pytest.mark.parametrize(
    ("element", "code"),
    [
        ("texto", "history_chunk_not_object"),
        ({"metadata": {"phase": 0}}, "history_chunk_unrecognized"),
        ({"threads": {"id": THREAD}}, "history_threads_malformed"),
        ({"threads": [{"id": THREAD}]}, "history_thread_malformed"),
        ({"threads": [], "metadata": "x"}, "history_metadata_malformed"),
        (
            {"errors": [{"code": 2593109}], "threads": [{"id": THREAD, "messages": [{}]}]},
            "history_declined_with_threads",
        ),
    ],
)
def test_unrecognizable_shapes_are_quarantined_not_guessed(element: Any, code: str) -> None:
    with pytest.raises(InvalidEnvelope) as caught:
        meta_history_chunks(meta(element))
    assert caught.value.code == code


def test_malformed_message_is_an_invalid_item_not_a_lost_one() -> None:
    element = chunk()
    element["threads"][0]["messages"].append({"from": THREAD, "type": "text"})  # sem id nem timestamp
    [normalized] = meta_history_chunks(meta(element))
    events = message_events(normalized)
    assert normalized.item_count == 3 and len(events) == 3
    assert events[-1].kind is WaEventKind.INVALID and events[-1].detail == "history_incomplete"


def test_undocumented_history_status_is_kept_only_in_the_payload() -> None:
    element = chunk()
    element["threads"][0]["messages"][0]["history_context"] = {"status": "lido_no_app"}
    event = message_events(meta_history_chunks(meta(element))[0])[0]
    assert event.info.history_status is None  # type: ignore[union-attr]
    assert event.data["message"]["history_context"]["status"] == "lido_no_app"


# ---------------- formatos NÃO suportados ----------------


def test_the_illustrative_support_format_is_not_the_contract() -> None:
    illustrative = {
        "id": "synthetic-event-1",
        "event": "history",
        "data": {"phone_number_id": MOCK_PHONE_NUMBER_ID, "messages": [{"id": "wamid.SYNTH.X"}]},
    }
    assert not is_partner_history(illustrative)
    with pytest.raises(InvalidEnvelope, match="unexpected_object"):
        parse(illustrative)
    # Outros eventos no envelope {event, data} também não ganham caminho novo.
    assert not is_partner_history({"event": "messages", "data": {"history": []}})
    assert not is_partner_history({"object": "x", "event": "history", "data": {"history": []}})


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (b"\xff\xfe", "history_file_not_json"),
        (b"[1, 2]", "history_file_format_unsupported"),
        (json.dumps({"history": [chunk()]}).encode(), "history_file_format_unsupported"),  # lista Meta "crua"
        (
            json.dumps([meta(chunk())]).encode(),
            "history_file_format_unsupported",
        ),  # hipótese do arquivo do Hub
        (json.dumps({"format": CANONICAL_FILE_FORMAT, "history": []}).encode(), "history_file_malformed"),
    ],
)
def test_files_outside_the_canonical_format_are_refused(body: bytes, code: str) -> None:
    with pytest.raises(InvalidEnvelope) as caught:
        canonical_file_chunks(body)
    assert caught.value.code == code


# ---------------- identidade do canal ----------------


@pytest.mark.parametrize(
    ("evidence", "expected"),
    [
        (ChannelEvidence(MOCK_PHONE_NUMBER_ID, MOCK_WABA_ID, MOCK_DISPLAY_NUMBER), None),
        (
            ChannelEvidence(MOCK_PHONE_NUMBER_ID, None, None),
            None,
        ),  # WABA e número ausentes: o id do número basta
        (
            ChannelEvidence("OUTRO_NUMERO", MOCK_WABA_ID, MOCK_DISPLAY_NUMBER),
            ("history_phone_number_mismatch", True),
        ),
        (
            ChannelEvidence(MOCK_PHONE_NUMBER_ID, "OUTRA_WABA", MOCK_DISPLAY_NUMBER),
            ("history_waba_mismatch", True),
        ),
        (
            ChannelEvidence(MOCK_PHONE_NUMBER_ID, MOCK_WABA_ID, "5521900000099"),
            ("history_display_number_mismatch", True),
        ),
        (ChannelEvidence(None, MOCK_WABA_ID, MOCK_DISPLAY_NUMBER), ("history_phone_number_missing", False)),
        (ChannelEvidence(None, "OUTRA_WABA", None), ("history_waba_mismatch", True)),  # divergência vence
    ],
)
def test_identity_requires_proof_and_any_divergence_refuses(
    evidence: ChannelEvidence, expected: tuple[str, bool] | None
) -> None:
    problem = identity_problem(evidence, EXPECTED)
    assert (None if problem is None else (problem.code, problem.proven_mismatch)) == expected


def test_display_number_compares_digits_and_br_variants() -> None:
    expected = ExpectedChannel("PN", None, "+55 21 98765-4321")
    assert identity_problem(ChannelEvidence("PN", None, "552187654321"), expected) is None


# ---------------- perfil direct: o F2 passa pela mesma conferência de canal ----------------


@pytest.mark.parametrize(
    ("mutate", "verdict"),
    [
        (lambda e: e, None),
        (lambda e: e["data"].update(id="OUTRA_WABA"), (QuarantineReason.CHANNEL_MISMATCH, "waba_mismatch")),
        (
            lambda e: e["data"]["metadata"].update(phone_number_id="OUTRO"),
            (QuarantineReason.CHANNEL_MISMATCH, "phone_number_mismatch"),
        ),
        (lambda e: e["data"].pop("id"), (QuarantineReason.INVALID_FORMAT, "waba_id_missing")),
        (lambda e: e["data"].pop("metadata"), (QuarantineReason.INVALID_FORMAT, "metadata_missing")),
    ],
)
def test_partner_envelope_channel_verdict(mutate: Any, verdict: Any) -> None:
    envelope = copy.deepcopy(partner(chunk()))
    mutate(envelope)
    assert channel_verdict(envelope, phone_number_id=MOCK_PHONE_NUMBER_ID, waba_id=MOCK_WABA_ID) == verdict


def test_illustrative_format_stays_unverifiable_in_direct_profile() -> None:
    illustrative = {
        "id": "x",
        "event": "history",
        "data": {"phone_number_id": MOCK_PHONE_NUMBER_ID, "messages": []},
    }
    assert channel_verdict(illustrative, phone_number_id=MOCK_PHONE_NUMBER_ID, waba_id=MOCK_WABA_ID) == (
        QuarantineReason.INVALID_FORMAT,
        "unexpected_object",
    )
