"""Envelope → eventos lógicos (parser puro). Fixtures sintéticas de tests/fixtures/webhooks."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from app.models.enums import WaEventKind
from app.providers.mock import meta_envelope
from app.webhooks.parser import (
    EchoInfo,
    InboundInfo,
    InvalidEnvelope,
    StatusInfo,
    canonical_hash,
    parse,
    parse_timestamp,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "webhooks"


def fixture(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / f"{name}.json").read_text())
    return data


def status(**fields: Any) -> dict[str, Any]:
    return meta_envelope(
        {"statuses": [{"id": "wamid.X", "status": "sent", "timestamp": "1761750000", **fields}]}
    )


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("status_sent", WaEventKind.STATUS),
        ("status_delivered", WaEventKind.STATUS),
        ("status_read", WaEventKind.STATUS),
        ("status_failed_131026", WaEventKind.STATUS),
        ("status_failed_131049", WaEventKind.STATUS),
        ("inbound_text", WaEventKind.INBOUND),
        ("inbound_text_optout", WaEventKind.INBOUND),
        ("inbound_button_reply", WaEventKind.INBOUND),
        ("inbound_reply_with_context", WaEventKind.INBOUND),
        ("smb_message_echo", WaEventKind.ECHO),
        ("template_status_update", WaEventKind.TEMPLATE_STATUS),
    ],
)
def test_fixtures_parse_to_the_expected_kind(name: str, kind: WaEventKind) -> None:
    events = parse(fixture(name))
    assert [event.kind for event in events] == [kind]


def test_non_meta_envelope_is_invalid() -> None:
    with pytest.raises(InvalidEnvelope) as error:
        parse(fixture("event_envelope_history"))
    assert error.value.code == "unexpected_object"


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"object": "whatsapp_business_account", "entry": []}, "no_entries"),
        ({"object": "whatsapp_business_account", "entry": ["x"]}, "malformed_entry"),
        (
            {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages"}]}]},
            "malformed_change",
        ),
    ],
)
def test_unrecognizable_envelope_raises(payload: dict[str, Any], code: str) -> None:
    with pytest.raises(InvalidEnvelope) as error:
        parse(payload)
    assert error.value.code == code


def test_status_key_and_info() -> None:
    [event] = parse(
        status(
            recipient_id="5521900000001",
            biz_opaque_callback_data="r:7",
            pricing={"billable": True, "category": "marketing"},
        )
    )
    assert event.key == "st:wamid.X:sent"
    assert isinstance(event.info, StatusInfo)
    assert event.info.callback_data == "r:7" and event.info.billable is True
    assert event.occurred_at == datetime.fromtimestamp(1761750000, tz=UTC)


def test_failed_key_carries_the_error_code() -> None:
    [event] = parse(status(status="failed", errors=[{"code": 131049}]))
    assert event.key == "st:wamid.X:failed:131049"
    [no_code] = parse(status(status="failed"))
    assert no_code.key == "st:wamid.X:failed:none"


def test_same_event_in_other_envelope_has_the_same_key() -> None:
    item = {"id": "wamid.R", "status": "delivered", "timestamp": "1761750000"}
    first = parse(meta_envelope({"statuses": [item]}))
    second = parse(
        meta_envelope({"statuses": [{"id": "wamid.O", "status": "sent", "timestamp": "1761750000"}, item]})
    )
    assert first[0].key == second[1].key


@pytest.mark.parametrize(
    ("fields", "detail"),
    [
        ({"id": None}, "status_without_id"),
        ({"status": "lido"}, "status_unknown_value"),
        ({"timestamp": "abc"}, "status_without_timestamp"),
        ({"timestamp": "99999999999"}, "status_without_timestamp"),
    ],
)
def test_malformed_item_becomes_invalid_without_breaking_the_rest(
    fields: dict[str, Any], detail: str
) -> None:
    good = {"id": "wamid.OK", "status": "sent", "timestamp": "1761750000"}
    bad = {"id": "wamid.X", "status": "sent", "timestamp": "1761750000", **fields}
    events = parse(meta_envelope({"statuses": [bad, good]}))
    assert [event.kind for event in events] == [WaEventKind.INVALID, WaEventKind.STATUS]
    assert events[0].detail == detail


def test_button_reply_keeps_payload_text_and_context() -> None:
    [event] = parse(fixture("inbound_button_reply"))
    assert isinstance(event.info, InboundInfo)
    assert event.key == "in:wamid.SYNTHETIC.IN.BUTTON"
    assert event.info.button_payload == "r1234|b0"
    assert event.info.button_text == "Quero minhas fotos"
    assert event.info.context_id == "wamid.SYNTHETIC.SENT"
    assert event.info.profile_name == "Contato Sintético"


def test_interactive_reply_is_read_like_a_button() -> None:
    message = {
        "from": "5521900000001",
        "id": "wamid.IN.I",
        "timestamp": "1761750000",
        "type": "interactive",
        "context": {"id": "wamid.S"},
        "interactive": {"type": "button_reply", "button_reply": {"id": "r1|b2", "title": "Parar"}},
    }
    [event] = parse(meta_envelope({"messages": [message]}))
    assert isinstance(event.info, InboundInfo)
    assert (event.info.interactive_id, event.info.interactive_title) == ("r1|b2", "Parar")


@pytest.mark.parametrize(
    ("reaction", "target", "emoji"),
    [
        ({"message_id": "wamid.SENT", "emoji": "👍"}, "wamid.SENT", "👍"),
        ({"message_id": "wamid.SENT", "emoji": ""}, "wamid.SENT", None),  # reação removida
        ({"emoji": "❤️"}, None, "❤️"),
    ],
)
def test_reaction_keeps_the_target_and_the_emoji(
    reaction: dict[str, Any], target: str | None, emoji: str | None
) -> None:
    message = {
        "from": "5521900000001",
        "id": "wamid.IN.R",
        "timestamp": "1761750000",
        "type": "reaction",
        "reaction": reaction,
    }
    [event] = parse(meta_envelope({"messages": [message]}))
    assert isinstance(event.info, InboundInfo)
    assert (event.info.reaction_message_id, event.info.reaction_emoji) == (target, emoji)
    assert event.info.context_id is None and event.info.text is None


def test_reaction_fields_are_only_read_from_reactions() -> None:
    message = {
        "from": "5521900000001",
        "id": "wamid.IN.T",
        "timestamp": "1761750000",
        "type": "text",
        "text": {"body": "oi"},
        "reaction": {"message_id": "wamid.SENT", "emoji": "👍"},
    }
    [event] = parse(meta_envelope({"messages": [message]}))
    assert isinstance(event.info, InboundInfo)
    assert event.info.reaction_message_id is None and event.info.reaction_emoji is None


def test_bsuid_only_sender_is_kept() -> None:
    message = {
        "id": "wamid.IN.B",
        "timestamp": "1761750000",
        "type": "text",
        "from_user_id": "BR.123",
        "text": {"body": "oi"},
    }
    [event] = parse(meta_envelope({"messages": [message]}))
    assert isinstance(event.info, InboundInfo)
    assert event.info.from_wa_id is None and event.info.from_user_id == "BR.123"


def test_echo_is_not_inbound() -> None:
    [event] = parse(fixture("smb_message_echo"))
    assert isinstance(event.info, EchoInfo)
    assert event.key == f"ec:wamid.SYNTHETIC.ECHO:{canonical_hash(event.data)[:16]}"
    assert event.info.to_wa_id == "5521900000001"


def test_history_threads_become_history_events() -> None:
    value = {
        "messaging_product": "whatsapp",
        "history": [
            {
                "threads": [
                    {
                        "id": "5521900000001",
                        "messages": [
                            {
                                "from": "5521900000001",
                                "id": "wamid.H1",
                                "timestamp": "1761750000",
                                "type": "text",
                                "text": {"body": "SAIR"},
                            },
                            {
                                "from": "5521900000000",
                                "id": "wamid.H2",
                                "timestamp": "1761750001",
                                "type": "text",
                                "text": {"body": "ok"},
                            },
                        ],
                    }
                ]
            }
        ],
    }
    envelope = meta_envelope(value)
    envelope["entry"][0]["changes"][0]["field"] = "history"
    events = parse(envelope)
    assert [event.key for event in events] == ["hi:wamid.H1", "hi:wamid.H2"]
    assert all(event.kind is WaEventKind.HISTORY for event in events)


def test_unknown_field_is_recorded_as_unknown() -> None:
    envelope = meta_envelope({"x": 1})
    envelope["entry"][0]["changes"][0]["field"] = "account_update"
    [event] = parse(envelope)
    assert event.kind is WaEventKind.UNKNOWN and event.detail == "account_update"


def test_canonical_hash_ignores_key_order() -> None:
    assert canonical_hash({"a": 1, "b": 2}) == canonical_hash({"b": 2, "a": 1})


@pytest.mark.parametrize("value", [None, "", "x", 1.5, -1, 10**12])
def test_untrusted_timestamps_are_rejected(value: Any) -> None:
    assert parse_timestamp(value) is None
