"""M8.5: descrição da mídia lida da mensagem, sem inventar nada. Itens fictícios."""

from typing import Any

import pytest

from app.webhooks.parser import MediaRef, media_ref


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        ({"type": "text", "text": {"body": "oi"}}, None),
        ({"type": "reaction", "reaction": {"emoji": "+"}}, None),
        ({"type": "media_placeholder"}, MediaRef("unavailable", None, "placeholder")),
        ({"type": "image"}, MediaRef("unavailable", "image", "no_media_id")),
        (
            {"type": "audio", "audio": {"mime_type": "audio/ogg"}},
            MediaRef("unavailable", "audio", "no_media_id"),
        ),
        (
            {
                "type": "image",
                "image": {"id": "MID-1", "mime_type": "image/jpeg", "sha256": "abc", "caption": "x"},
            },
            MediaRef("referenced", "image", media_id="MID-1", mime_type="image/jpeg", sha256="abc"),
        ),
        (
            {"type": "document", "document": {"id": "MID-2", "filename": "catalogo.pdf"}},
            MediaRef("referenced", "document", media_id="MID-2", filename="catalogo.pdf"),
        ),
        # Nome de arquivo só existe em documento: nada é copiado de outro tipo.
        (
            {"type": "video", "video": {"id": "MID-3", "filename": "x.mp4"}},
            MediaRef("referenced", "video", media_id="MID-3"),
        ),
        ({"type": "unsupported"}, MediaRef("unknown", "unsupported", "unrecognized_type")),
        ({"type": "poll_v9"}, MediaRef("unknown", "poll_v9", "unrecognized_type")),
        ({}, MediaRef("unknown", "unknown", "unrecognized_type")),
        ({"type": "Tipo Estranho!"}, MediaRef("unknown", None, "unrecognized_type")),
    ],
)
def test_media_ref(item: dict[str, Any], expected: MediaRef | None) -> None:
    assert media_ref(item) == expected


def test_media_ref_never_keeps_content_or_urls() -> None:
    ref = media_ref(
        {
            "type": "image",
            "image": {"id": "MID-9", "link": "https://exemplo.invalid/a.jpg", "url": "https://x"},
        }
    )
    assert ref is not None and "https" not in repr(ref)
