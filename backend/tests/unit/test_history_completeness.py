"""M8.4: completude do provedor (regras puras) e classificação do arquivo na verificação. Tudo fictício."""

import json
from typing import Any

import pytest

from app.models.enums import HistoryProviderStatus as P
from app.providers.mock import MOCK_DISPLAY_NUMBER, MOCK_PHONE_NUMBER_ID, MOCK_WABA_ID
from app.services.history_canonical import CANONICAL_FILE_FORMAT, ExpectedChannel
from app.services.history_completeness import ChunkFacts, assess_provider
from app.services.history_import_runner import check_file

EXPECTED = ExpectedChannel(MOCK_PHONE_NUMBER_ID, MOCK_WABA_ID, MOCK_DISPLAY_NUMBER)


def fact(
    name: str,
    *,
    phase: int | None = 0,
    order: int | None = 1,
    progress: int | None = None,
    declined: bool = False,
    errors: int = 0,
    items: int = 1,
) -> ChunkFacts:
    return ChunkFacts(name.ljust(64, "0"), phase, order, progress, declined, errors, items)


@pytest.mark.parametrize(
    ("facts", "state"),
    [
        ([fact("a", progress=40), fact("b", order=2, progress=100)], P.COMPLETE),
        ([fact("a", progress=40), fact("b", order=2, progress=70)], P.INCOMPLETE),
        ([fact("a"), fact("b", order=2)], P.UNKNOWN),  # nenhum progresso informado
        ([], P.UNKNOWN),  # nenhum chunk
        ([fact("a", progress=100), fact("e", phase=None, order=None, errors=1, items=0)], P.INCOMPLETE),
        ([fact("e", phase=None, order=None, errors=2, items=0)], P.UNAVAILABLE),
        ([fact("d", phase=None, order=None, declined=True, errors=1, items=0)], P.DECLINED),
        # Recusa prevalece sobre o que já tinha chegado.
        (
            [fact("a", progress=100), fact("d", phase=None, order=None, declined=True, errors=1, items=0)],
            P.DECLINED,
        ),
        # Sincronização válida sem nenhuma mensagem: o provedor disse 100.
        ([fact("a", progress=100, items=0)], P.COMPLETE),
    ],
)
def test_provider_state(facts: list[ChunkFacts], state: P) -> None:
    assert assess_provider(facts, final=True).state is state


def test_absent_phase_is_not_loss_and_gaps_are_only_alerts() -> None:
    result = assess_provider([fact("a", order=1, progress=30), fact("b", order=3, progress=100)], final=True)
    assert result.state is P.COMPLETE  # o alerta nunca muda o estado
    assert result.phases_without_chunks == [1, 2] and "phase_absent" not in " ".join(result.alerts)
    assert result.phases[0].gaps_suspected == [2]
    assert result.alerts == ["chunk_order_gap_suspected"]


def test_conflicts_regression_and_duplicates() -> None:
    same = fact("a", order=1, progress=50)
    result = assess_provider(
        [same, same, fact("b", order=1, progress=40), fact("c", phase=1, order=1, progress=20)], final=False
    )
    assert result.chunks == 3  # o mesmo SHA conta uma vez
    assert result.phases[0].order_conflicts == [1]
    assert "chunk_order_conflict" in result.alerts and "progress_regression_suspected" in result.alerts
    assert result.final is False and result.state is P.INCOMPLETE


def test_chunks_without_phase_and_unknown_phase_are_flagged() -> None:
    result = assess_provider([fact("a", phase=None, order=None), fact("b", phase=7)], final=True)
    assert result.chunks_without_phase == 1
    assert {"chunks_without_phase", "unknown_phase"} <= set(result.alerts)
    errors_only = assess_provider([fact("e", phase=None, order=None, errors=1, items=0)], final=True)
    assert errors_only.chunks_without_phase == 0  # chunk só de erros não tem metadata, e tudo bem


def document(*elements: Any) -> bytes:
    channel = {
        "phone_number_id": MOCK_PHONE_NUMBER_ID,
        "waba_id": MOCK_WABA_ID,
        "display_phone_number": MOCK_DISPLAY_NUMBER,
    }
    return json.dumps(
        {"format": CANONICAL_FILE_FORMAT, "channel": channel, "history": list(elements)}
    ).encode()


def test_file_check_tells_empty_file_invalid_format_and_sync_without_messages_apart() -> None:
    empty, _ = check_file(b"", EXPECTED)
    assert (empty.ok, empty.code, empty.content) == (False, "history_file_empty", None)
    malformed, _ = check_file(b'{"format": "outra"}', EXPECTED)
    assert (malformed.ok, malformed.code) == (False, "history_file_format_unsupported")

    no_chunks, _ = check_file(document(), EXPECTED)
    assert (no_chunks.ok, no_chunks.content) == (True, "no_chunks")
    assert no_chunks.provider is not None and no_chunks.provider.state is P.UNKNOWN
    assert no_chunks.provider.alerts == ["no_provider_evidence"]

    synced, _ = check_file(
        document({"metadata": {"phase": 0, "chunk_order": 1, "progress": 100}, "threads": []}), EXPECTED
    )
    assert (synced.ok, synced.content, synced.messages) == (True, "no_messages", 0)
    assert synced.provider is not None and synced.provider.state is P.COMPLETE


def test_file_check_counts_repeated_chunks_once() -> None:
    chunk = {
        "metadata": {"phase": 0, "chunk_order": 1, "progress": 100},
        "threads": [{"id": "5521990000001", "messages": [{"id": "wamid.R.1", "timestamp": "1754000000"}]}],
    }
    check, _ = check_file(document(chunk, chunk), EXPECTED)
    report = check.as_report()
    assert report["chunks"] == {"in_file": 2, "distinct": 1, "repeated_items": 1}
    assert report["messages"]["in_file"] == 1 and report["provider"]["chunks"] == 1
