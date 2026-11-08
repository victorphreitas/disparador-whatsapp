"""M8.6: leitura de `smb_app_state_sync` e da prova de canal do echo. Itens fictícios."""

from typing import Any

from app.models.enums import WaEventKind
from app.providers.mock import MOCK_DISPLAY_NUMBER, MOCK_PHONE_NUMBER_ID, meta_envelope
from app.webhooks.parser import EchoInfo, StateSyncInfo, parse


def envelope(field: str, value: dict[str, Any]) -> dict[str, Any]:
    payload = meta_envelope(value)
    payload["entry"][0]["changes"][0]["field"] = field
    return payload


def test_state_sync_item_is_read_without_putting_names_or_phone_in_the_key() -> None:
    item = {
        "type": "contact",
        "contact": {
            "full_name": "Cliente Sintético",
            "first_name": "Cliente",
            "phone_number": "+55 (21) 99444-0001",
        },
        "action": "add",
        "metadata": {"timestamp": "1754000000"},
        "campo_novo": 1,
    }
    [event] = parse(envelope("smb_app_state_sync", {"state_sync": [item]}))
    assert event.kind is WaEventKind.STATE_SYNC and isinstance(event.info, StateSyncInfo)
    info = event.info
    assert (info.phone, info.action, info.full_name, info.channel_id) == (
        "5521994440001",
        "add",
        "Cliente Sintético",
        MOCK_PHONE_NUMBER_ID,
    )
    assert info.occurred_at is not None and info.unknown_fields == ("item.campo_novo",)
    assert "5521994440001" not in event.key and "Cliente" not in event.key


def test_state_sync_phone_outside_the_format_is_dropped() -> None:
    item = {"type": "contact", "contact": {"phone_number": "abc123"}, "action": "add"}
    [event] = parse(envelope("smb_app_state_sync", {"state_sync": [item]}))
    assert (
        isinstance(event.info, StateSyncInfo) and event.info.phone is None and event.info.occurred_at is None
    )


def test_echo_carries_sender_and_channel_evidence() -> None:
    item = {"from": MOCK_DISPLAY_NUMBER, "to": "5521994440001", "id": "wamid.E", "timestamp": "1754000000"}
    [event] = parse(envelope("smb_message_echoes", {"message_echoes": [item]}))
    assert isinstance(event.info, EchoInfo)
    assert (event.info.from_wa_id, event.info.business_wa_id, event.info.channel_id) == (
        MOCK_DISPLAY_NUMBER,
        MOCK_DISPLAY_NUMBER,
        MOCK_PHONE_NUMBER_ID,
    )
