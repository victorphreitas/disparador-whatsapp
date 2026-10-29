from app.core.logging import MASK, mask_secrets, mask_text


def test_masks_sensitive_keys_and_nested_values() -> None:
    event = mask_secrets(
        None,
        "info",
        {
            "event": "x",
            "access_token": "abc",
            "headers": {"Authorization": "Bearer abc", "Accept": "json"},
            "url": "postgresql+asyncpg://user:senha@localhost/db",
        },
    )
    assert event["access_token"] == MASK
    assert event["headers"] == {"Authorization": MASK, "Accept": "json"}
    assert "senha" not in event["url"]


def test_masks_patterns_in_free_text() -> None:
    text = mask_text("GET /v24.0/x?access_token=EAAB123&fields=id header Bearer EAAB123 D360-API-KEY: k1")
    assert "EAAB123" not in text
    assert "k1" not in text
    assert "fields=id" in text
