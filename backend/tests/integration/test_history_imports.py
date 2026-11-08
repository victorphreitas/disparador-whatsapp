"""M8.1: metadados e ciclo de vida da importação de histórico. Banco temporário, dados sintéticos.

- Identidade da importação e do canal: o mesmo arquivo no mesmo canal é a mesma importação; em outro canal é
  recusado. Chunk de outro canal é recusado pelo serviço E pelo banco (FK composta).
- Bytes originais com SHA-256 provado pelo banco e sem expurgo agendado (D19 aberta).
- Chunks fora de ordem e reentregues; checkpoints que somam; interrupção no meio; retomada.
- Status técnico × status do provedor.
- Candidato de opt-out: a resolução automática reaproveita os estados existentes.
- Nada de telefone, texto, token ou wamid em auditoria, log ou erro.
"""

import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AuditLog,
    Contact,
    HistoryImport,
    HistoryImportChunk,
    HistoryImportRaw,
    SuppressionCandidate,
)
from app.models.enums import (
    CandidateAutoResolution,
    CandidateRule,
    CandidateStatus,
    HistoryChunkStatus,
    HistoryImportStatus,
    HistoryProviderStatus,
    HistorySource,
    OptInStatus,
    Provider,
    UserRole,
)
from app.services import history_imports as hi
from app.services.history_imports import Channel, ChunkCounts, HistoryImportError
from tests.conftest import MakeUser

CHANNEL = Channel(Provider.D360, "pnid-sintetico-1", "waba-sintetica-1", "5521900000000")
OTHER = Channel(Provider.D360, "pnid-sintetico-2", "waba-sintetica-1", "5521900000009")
PHONE = "5521987000001"  # fictício
TEXT = "SAIR por favor"
WAMID = "wamid.SINTETICO-HISTORICO-0001"


def _file(*chunks: dict[str, Any]) -> bytes:
    """Arquivo canônico sintético (§5.1): lista de elementos `history[]`."""
    return json.dumps({"history": list(chunks)}, sort_keys=True).encode()


def _chunk(phase: int, order: int, progress: int, wamid: str = WAMID) -> dict[str, Any]:
    return {
        "metadata": {"phase": phase, "chunk_order": order, "progress": progress},
        "threads": [
            {
                "id": PHONE,
                "messages": [{"from": PHONE, "id": wamid, "type": "text", "text": {"body": TEXT}}],
            }
        ],
    }


BODY = _file(_chunk(0, 1, 50), _chunk(0, 2, 100))


async def _code(coro: Any) -> str:
    with pytest.raises(HistoryImportError) as caught:
        await coro
    return caught.value.code


async def _ready(
    session: AsyncSession, channel: Channel = CHANNEL, *, items: tuple[int, ...] = (3, 2)
) -> int:
    """Importação de arquivo com chunks registrados e validada."""
    body = _file(
        *(
            _chunk(0, i, 100 if i == len(items) else 50, f"wamid.S-{channel.channel_id}-{i}")
            for i in range(1, len(items) + 1)
        )
    )
    imp = (
        await hi.register_file(session, channel=channel, source=HistorySource.SYNTHETIC_FILE, body=body)
    ).row
    for i, count in enumerate(items, start=1):
        await hi.add_chunk(
            session,
            imp.id,
            channel_id=channel.channel_id,
            sha256=hashlib.sha256(f"{channel.channel_id}-{i}".encode()).hexdigest(),
            item_count=count,
            phase=0,
            chunk_order=i,
            progress=100 if i == len(items) else 50,
        )
    await hi.mark_validated(session, imp.id, chunk_count=len(items), message_count=sum(items))
    return imp.id


def _sha(label: str) -> str:
    return hashlib.sha256(label.encode()).hexdigest()


# ---------------- identidade e bytes ----------------


async def test_register_file_is_idempotent_and_keeps_the_original_bytes(db_session: AsyncSession) -> None:
    first = await hi.register_file(
        db_session, channel=CHANNEL, source=HistorySource.SYNTHETIC_FILE, body=BODY
    )
    await db_session.commit()
    again = await hi.register_file(
        db_session, channel=CHANNEL, source=HistorySource.SYNTHETIC_FILE, body=BODY
    )
    await db_session.commit()

    assert first.created and not again.created and again.row.id == first.row.id
    imp = first.row
    assert imp.status is HistoryImportStatus.RECEIVED
    assert imp.provider_status is HistoryProviderStatus.UNKNOWN
    assert imp.file_sha256 == hashlib.sha256(BODY).hexdigest() and imp.file_bytes == len(BODY)
    raw = await db_session.get(HistoryImportRaw, imp.id)
    assert raw is not None and raw.body == BODY and raw.sha256 == imp.file_sha256
    assert raw.expires_at is None  # D19 aberta: nenhum expurgo nem retenção definitiva agendados
    assert await db_session.scalar(select(func.count()).select_from(HistoryImport)) == 1


async def test_the_same_file_on_another_channel_is_refused(db_session: AsyncSession) -> None:
    await hi.register_file(db_session, channel=CHANNEL, source=HistorySource.SYNTHETIC_FILE, body=BODY)
    await db_session.commit()
    code = await _code(
        hi.register_file(db_session, channel=OTHER, source=HistorySource.SYNTHETIC_FILE, body=BODY)
    )
    assert code == "history_file_other_channel"
    await db_session.rollback()
    rows = (await db_session.scalars(select(HistoryImport))).all()
    assert [row.channel_id for row in rows] == [CHANNEL.channel_id]


async def test_webhook_is_not_a_file_source(db_session: AsyncSession) -> None:
    code = await _code(hi.register_file(db_session, channel=CHANNEL, source=HistorySource.WEBHOOK, body=BODY))
    assert code == "history_import_source_not_file"


async def test_the_database_proves_the_raw_bytes_sha(db_session: AsyncSession) -> None:
    imp = (await hi.register_file(db_session, channel=CHANNEL, source=HistorySource.HUB_FILE, body=BODY)).row
    import_id = imp.id
    await db_session.commit()
    # Corpo trocado: o SHA declarado não é o do corpo.
    with pytest.raises(IntegrityError, match="sha256_matches_body"):
        await db_session.execute(
            update(HistoryImportRaw).where(HistoryImportRaw.import_id == import_id).values(body=b"adulterado")
        )
    await db_session.rollback()
    # SHA coerente com o corpo, mas diferente do arquivo da importação: a FK composta recusa.
    other = b"outro arquivo"
    with pytest.raises(IntegrityError, match="fk_history_import_raw"):
        await db_session.execute(
            update(HistoryImportRaw)
            .where(HistoryImportRaw.import_id == import_id)
            .values(body=other, sha256=hashlib.sha256(other).hexdigest())
        )
    await db_session.rollback()


async def test_webhook_import_has_no_file_and_is_one_per_channel(db_session: AsyncSession) -> None:
    first = await hi.open_webhook_import(db_session, channel=CHANNEL)
    again = await hi.open_webhook_import(db_session, channel=CHANNEL)
    other = await hi.open_webhook_import(db_session, channel=OTHER)
    await db_session.commit()
    assert first.created and not again.created and again.row.id == first.row.id
    assert other.created and other.row.id != first.row.id
    assert first.row.file_sha256 is None and first.row.file_bytes is None
    # Fonte webhook com arquivo, ou arquivo sem SHA: o banco recusa.
    with pytest.raises(IntegrityError, match="file_iff_not_webhook"):
        await db_session.execute(
            update(HistoryImport)
            .where(HistoryImport.id == first.row.id)
            .values(file_sha256=_sha("x"), file_bytes=1)
        )
    await db_session.rollback()


# ---------------- chunks: canal, ordem, reentrega ----------------


async def test_chunks_follow_arrival_order_and_redelivery_is_idempotent(db_session: AsyncSession) -> None:
    imp = await hi.open_webhook_import(db_session, channel=CHANNEL)
    # Meta entrega fora de ordem: chunk 3, depois 1, depois o 3 de novo (reentrega), depois 2.
    arrivals = [(3, 100, "c3"), (1, 30, "c1"), (3, 100, "c3"), (2, 60, "c2")]
    results = [
        await hi.add_chunk(
            db_session,
            imp.row.id,
            channel_id=CHANNEL.channel_id,
            sha256=_sha(label),
            item_count=1,
            phase=0,
            chunk_order=order,
            progress=progress,
        )
        for order, progress, label in arrivals
    ]
    await db_session.commit()
    assert [r.created for r in results] == [True, True, False, True]
    assert results[2].row.id == results[0].row.id
    chunks = (
        await db_session.scalars(
            select(HistoryImportChunk)
            .where(HistoryImportChunk.import_id == imp.row.id)
            .order_by(HistoryImportChunk.ordinal)
        )
    ).all()
    assert [(c.ordinal, c.chunk_order) for c in chunks] == [(0, 3), (1, 1), (2, 2)]
    await db_session.refresh(imp.row)
    assert imp.row.progress_max == 100  # o maior visto, não o último


async def test_chunk_from_another_channel_is_refused_by_service_and_database(
    db_session: AsyncSession,
) -> None:
    imp = (
        await hi.register_file(db_session, channel=CHANNEL, source=HistorySource.SYNTHETIC_FILE, body=BODY)
    ).row
    import_id = imp.id
    await db_session.commit()
    code = await _code(
        hi.add_chunk(db_session, import_id, channel_id=OTHER.channel_id, sha256=_sha("a"), item_count=1)
    )
    assert code == "history_channel_mismatch"
    await db_session.rollback()
    # Mesmo escrevendo direto no banco, sem o serviço: a FK composta (import_id, channel_id) recusa.
    db_session.add(
        HistoryImportChunk(
            import_id=import_id, channel_id=OTHER.channel_id, ordinal=0, sha256=_sha("a"), item_count=1
        )
    )
    with pytest.raises(IntegrityError, match="fk_history_import_chunks"):
        await db_session.flush()
    await db_session.rollback()
    # Nem trocando o canal da importação com chunks já ligados a ela.
    await hi.add_chunk(db_session, import_id, channel_id=CHANNEL.channel_id, sha256=_sha("b"), item_count=1)
    await db_session.commit()
    with pytest.raises(IntegrityError):
        await db_session.execute(
            update(HistoryImport).where(HistoryImport.id == import_id).values(channel_id=OTHER.channel_id)
        )
    await db_session.rollback()
    assert await db_session.scalar(select(func.count()).select_from(HistoryImportChunk)) == 1


async def test_file_import_takes_chunks_only_before_validation(db_session: AsyncSession) -> None:
    import_id = await _ready(db_session)
    await db_session.commit()
    code = await _code(
        hi.add_chunk(db_session, import_id, channel_id=CHANNEL.channel_id, sha256=_sha("late"), item_count=1)
    )
    assert code == "history_import_closed"


async def test_webhook_import_takes_chunks_while_applying(db_session: AsyncSession) -> None:
    imp = (await hi.open_webhook_import(db_session, channel=CHANNEL)).row
    await hi.add_chunk(db_session, imp.id, channel_id=CHANNEL.channel_id, sha256=_sha("w1"), item_count=1)
    await hi.mark_validated(db_session, imp.id, chunk_count=1, message_count=1)
    await hi.begin_apply(db_session, imp.id)
    late = await hi.add_chunk(
        db_session, imp.id, channel_id=CHANNEL.channel_id, sha256=_sha("w2"), item_count=2
    )
    await db_session.commit()
    assert late.created and late.row.ordinal == 1


async def test_validation_requires_matching_counts(db_session: AsyncSession) -> None:
    imp = (
        await hi.register_file(db_session, channel=CHANNEL, source=HistorySource.SYNTHETIC_FILE, body=BODY)
    ).row
    await hi.add_chunk(db_session, imp.id, channel_id=CHANNEL.channel_id, sha256=_sha("a"), item_count=2)
    assert await _code(hi.mark_validated(db_session, imp.id, chunk_count=2, message_count=2)) == (
        "history_counts_mismatch"
    )
    assert await _code(hi.mark_validated(db_session, imp.id, chunk_count=1, message_count=3)) == (
        "history_counts_mismatch"
    )
    await hi.mark_validated(db_session, imp.id, chunk_count=1, message_count=2)
    assert imp.status is HistoryImportStatus.VALIDATED and imp.chunk_count == 1 and imp.message_count == 2


async def test_invalid_transitions_are_refused(db_session: AsyncSession, make_user: MakeUser) -> None:
    admin = await make_user(UserRole.ADMIN)
    imp = (
        await hi.register_file(db_session, channel=CHANNEL, source=HistorySource.SYNTHETIC_FILE, body=BODY)
    ).row
    assert await _code(hi.begin_apply(db_session, imp.id)) == "history_import_invalid_transition"
    assert await _code(hi.finish_apply(db_session, imp.id)) == "history_import_invalid_transition"
    await hi.abort_import(db_session, imp.id, user=admin)
    assert imp.status is HistoryImportStatus.ABORTED and imp.finished_at is not None
    assert await _code(hi.fail_import(db_session, imp.id, "x")) == "history_import_invalid_transition"
    # Terminal sem finished_at (ou o contrário): o banco recusa.
    await db_session.commit()
    with pytest.raises(IntegrityError, match="finished_iff_terminal"):
        await db_session.execute(
            update(HistoryImport).where(HistoryImport.id == imp.id).values(finished_at=None)
        )
    await db_session.rollback()


# ---------------- aplicação, checkpoints, interrupção e retomada ----------------


async def test_only_one_import_applies_per_channel(db_session: AsyncSession) -> None:
    first = await _ready(db_session)
    second_body = _file(_chunk(1, 1, 100, "wamid.S-outro"))
    second = (
        await hi.register_file(
            db_session, channel=CHANNEL, source=HistorySource.SYNTHETIC_FILE, body=second_body
        )
    ).row
    await hi.add_chunk(db_session, second.id, channel_id=CHANNEL.channel_id, sha256=_sha("s"), item_count=1)
    await hi.mark_validated(db_session, second.id, chunk_count=1, message_count=1)
    other_channel = await _ready(db_session, OTHER)
    await hi.begin_apply(db_session, first)
    await db_session.commit()

    assert await _code(hi.begin_apply(db_session, second.id)) == "history_import_busy"
    await db_session.commit()  # a recusa não desfaz a transação do chamador
    await db_session.refresh(second)
    assert second.status is HistoryImportStatus.VALIDATED and second.started_at is None
    await hi.begin_apply(db_session, other_channel)  # outro canal: livre
    again = await hi.begin_apply(db_session, first)  # retomada do mesmo: segue
    await db_session.commit()
    assert again.status is HistoryImportStatus.APPLYING


async def test_checkpoints_add_up_and_survive_an_interruption(db_session: AsyncSession) -> None:
    import_id = await _ready(db_session, items=(5, 2))
    await hi.begin_apply(db_session, import_id)
    await db_session.commit()

    chunk = await hi.next_pending_chunk(db_session, import_id)
    assert chunk is not None and chunk.ordinal == 0
    chunk_id = chunk.id
    await hi.checkpoint(db_session, chunk_id, ChunkCounts(new=2, duplicate_live=1, unknown_direction=1))
    await db_session.commit()

    # Queda no meio do sub-lote seguinte: nada do que não teve commit fica.
    await hi.checkpoint(db_session, chunk_id, ChunkCounts(new=1, invalid=1))
    await db_session.rollback()
    point = await hi.resume_point(db_session, import_id)
    assert point is not None and (point.chunk_id, point.ordinal, point.item_offset) == (chunk_id, 0, 3)
    await db_session.refresh(chunk)
    assert (
        chunk.new_count,
        chunk.duplicate_live_count,
        chunk.invalid_count,
        chunk.unknown_direction_count,
    ) == (
        2,
        1,
        0,
        1,
    )

    # Checkpoint além dos itens, ou desconhecidas fora das novas: recusa.
    assert (
        await _code(hi.checkpoint(db_session, chunk_id, ChunkCounts(new=3))) == "history_checkpoint_overflow"
    )
    assert await _code(hi.checkpoint(db_session, chunk_id, ChunkCounts(invalid=1, unknown_direction=1))) == (
        "history_checkpoint_overflow"
    )
    # Contadores que não somam o offset: o banco recusa mesmo sem o serviço.
    with pytest.raises(IntegrityError, match="counts_add_up"):
        await db_session.execute(
            update(HistoryImportChunk).where(HistoryImportChunk.id == chunk_id).values(new_count=9)
        )
    await db_session.rollback()

    done = await hi.checkpoint(db_session, chunk_id, ChunkCounts(new=1, duplicate_import=1))
    assert done.status is HistoryChunkStatus.APPLIED and done.applied_at is not None
    assert await _code(hi.checkpoint(db_session, chunk_id, ChunkCounts())) == "history_chunk_not_pending"
    nxt = await hi.next_pending_chunk(db_session, import_id)
    assert nxt is not None and nxt.ordinal == 1


async def test_failure_then_resume_then_finish(db_session: AsyncSession) -> None:
    import_id = await _ready(db_session, items=(2, 1))
    await hi.begin_apply(db_session, import_id)
    first = await hi.next_pending_chunk(db_session, import_id)
    assert first is not None
    await hi.checkpoint(db_session, first.id, ChunkCounts(new=2))
    await db_session.commit()

    await hi.fail_import(db_session, import_id, "db_timeout")
    await db_session.commit()
    imp = await db_session.get(HistoryImport, import_id)
    assert imp is not None and imp.status is HistoryImportStatus.FAILED and imp.error_code == "db_timeout"
    assert await _code(hi.finish_apply(db_session, import_id)) == "history_import_invalid_transition"

    await hi.begin_apply(db_session, import_id)  # FAILED → APPLYING
    assert imp.error_code is None
    assert await _code(hi.finish_apply(db_session, import_id)) == "history_import_incomplete"
    point = await hi.resume_point(db_session, import_id)
    assert point is not None and point.ordinal == 1 and point.item_offset == 0
    await hi.mark_chunk_invalid(db_session, point.chunk_id, "unsupported_shape")
    assert await hi.resume_point(db_session, import_id) is None
    await hi.finish_apply(db_session, import_id)
    await db_session.commit()
    assert imp.status is HistoryImportStatus.APPLIED and imp.finished_at is not None
    assert imp.provider_status is HistoryProviderStatus.COMPLETE


async def test_pending_chunks_are_skipped_by_concurrent_appliers(
    db_session: AsyncSession, engine: Any
) -> None:
    from app.core.db import create_sessionmaker

    import_id = await _ready(db_session, items=(1, 1))
    await hi.begin_apply(db_session, import_id)
    await db_session.commit()
    mine = await hi.next_pending_chunk(db_session, import_id)
    async with create_sessionmaker(engine)() as other:
        theirs = await hi.next_pending_chunk(other, import_id)
        their_ordinal = None if theirs is None else theirs.ordinal
        await other.rollback()
    assert mine is not None and (mine.ordinal, their_ordinal) == (0, 1)
    await db_session.rollback()


# ---------------- completude do provedor ----------------


@pytest.mark.parametrize(
    ("progresses", "declined", "expected", "errors"),
    [
        ((30, 100), False, HistoryProviderStatus.COMPLETE, 0),
        ((30, 60), False, HistoryProviderStatus.INCOMPLETE, 0),
        # M8.4: sem nenhum progresso informado é progresso DESCONHECIDO (no M8.1 era `incomplete`).
        ((None,), False, HistoryProviderStatus.UNKNOWN, 0),
        ((30,), True, HistoryProviderStatus.DECLINED, 0),
        ((30, 100), False, HistoryProviderStatus.INCOMPLETE, 1),  # 100 com erro do provedor
        ((), False, HistoryProviderStatus.UNAVAILABLE, 1),  # só erro do provedor
    ],
)
async def test_provider_status_is_separate_from_technical_status(
    db_session: AsyncSession,
    progresses: tuple[int | None, ...],
    declined: bool,
    expected: HistoryProviderStatus,
    errors: int,
) -> None:
    imp = (await hi.open_webhook_import(db_session, channel=CHANNEL)).row
    for i, progress in enumerate(progresses):
        await hi.add_chunk(
            db_session,
            imp.id,
            channel_id=CHANNEL.channel_id,
            sha256=_sha(f"p{i}"),
            item_count=0,
            progress=progress,
        )
    if declined:
        await hi.add_chunk(
            db_session, imp.id, channel_id=CHANNEL.channel_id, sha256=_sha("d"), item_count=0, declined=True
        )
    if errors:
        await hi.add_chunk(
            db_session,
            imp.id,
            channel_id=CHANNEL.channel_id,
            sha256=_sha("e"),
            item_count=0,
            provider_errors=errors,
        )
    await hi.mark_validated(
        db_session, imp.id, chunk_count=len(progresses) + declined + bool(errors), message_count=0
    )
    await hi.begin_apply(db_session, imp.id)
    while (chunk := await hi.next_pending_chunk(db_session, imp.id)) is not None:
        await hi.checkpoint(db_session, chunk.id, ChunkCounts())
    await hi.finish_apply(db_session, imp.id)
    await db_session.commit()
    # Tecnicamente aplicada em todos os casos; o que muda é o que o provedor entregou.
    assert imp.status is HistoryImportStatus.APPLIED and imp.provider_status is expected


async def test_declined_chunk_carries_no_messages(db_session: AsyncSession) -> None:
    imp = (await hi.open_webhook_import(db_session, channel=CHANNEL)).row
    with pytest.raises(IntegrityError, match="declined_has_no_items"):
        await hi.add_chunk(
            db_session, imp.id, channel_id=CHANNEL.channel_id, sha256=_sha("d"), item_count=1, declined=True
        )
    await db_session.rollback()


# ---------------- wa_events: origem única ----------------


async def test_wa_event_has_exactly_one_source(db_session: AsyncSession) -> None:
    imp = (await hi.open_webhook_import(db_session, channel=CHANNEL)).row
    chunk = (
        await hi.add_chunk(db_session, imp.id, channel_id=CHANNEL.channel_id, sha256=_sha("e"), item_count=1)
    ).row
    chunk_id = chunk.id
    webhook_event_id = await db_session.scalar(
        text(
            "INSERT INTO webhook_events (body_sha256, provider, payload)"
            " VALUES (:sha, 'd360', '{}') RETURNING id"
        ),
        {"sha": _sha("envelope")},
    )
    await db_session.commit()
    insert = text(
        "INSERT INTO wa_events (webhook_event_id, history_chunk_id, event_key, kind, result, data)"
        " VALUES (:w, :h, :k, 'history', 'recorded', '{}')"
    )
    await db_session.execute(insert, {"w": None, "h": chunk_id, "k": "hi:a"})
    await db_session.execute(insert, {"w": webhook_event_id, "h": None, "k": "hi:b"})
    await db_session.commit()
    for key, (w, h) in {"hi:c": (None, None), "hi:d": (webhook_event_id, chunk_id)}.items():
        with pytest.raises(IntegrityError, match="one_source"):
            await db_session.execute(insert, {"w": w, "h": h, "k": key})
        await db_session.rollback()
    # O chunk com eventos não some (RESTRICT): a trilha do histórico não é apagada por cascata.
    with pytest.raises(IntegrityError):
        await db_session.execute(text("DELETE FROM history_import_chunks WHERE id = :id"), {"id": chunk_id})
    await db_session.rollback()


# ---------------- candidato de opt-out: estados reaproveitados ----------------


async def _candidate(session: AsyncSession, **values: Any) -> None:
    contact = Contact(phone_e164=PHONE, attributes={}, opt_in_status=OptInStatus.UNKNOWN)
    session.add(contact)
    await session.flush()
    session.add(SuppressionCandidate(contact_id=contact.id, rule=CandidateRule.KEYWORD, **values))
    await session.flush()


NOW = datetime(2026, 11, 6, 12, tzinfo=UTC)
SYSTEM = {"decided_at": NOW, "reason": "auto"}


@pytest.mark.parametrize(
    "values",
    [
        {},  # pendente
        {
            "status": CandidateStatus.DISMISSED,
            "auto_resolution": CandidateAutoResolution.DIRECTION_OUT,
            **SYSTEM,
        },
        {
            "status": CandidateStatus.CONFIRMED,
            "auto_resolution": CandidateAutoResolution.ALREADY_SUPPRESSED,
            **SYSTEM,
        },
        {"status": CandidateStatus.CONFIRMED, "decided_at": NOW},  # decisão humana: auto_resolution nulo
    ],
)
async def test_candidate_auto_resolution_valid_states(
    db_session: AsyncSession, values: dict[str, Any]
) -> None:
    await _candidate(db_session, **values)
    await db_session.commit()


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        # Saída confirmada como descadastramento: incoerente.
        (
            {
                "status": CandidateStatus.CONFIRMED,
                "auto_resolution": CandidateAutoResolution.DIRECTION_OUT,
                **SYSTEM,
            },
            "auto_resolution_matches_status",
        ),
        # Supressão já existente não "descarta" o pedido.
        (
            {
                "status": CandidateStatus.DISMISSED,
                "auto_resolution": CandidateAutoResolution.ALREADY_SUPPRESSED,
                **SYSTEM,
            },
            "auto_resolution_matches_status",
        ),
        # Resolução automática pendente.
        (
            {"auto_resolution": CandidateAutoResolution.DIRECTION_OUT, **SYSTEM},
            "auto_resolution_matches_status",
        ),
        # Resolução automática sem motivo ou sem data.
        (
            {
                "status": CandidateStatus.DISMISSED,
                "auto_resolution": CandidateAutoResolution.DIRECTION_OUT,
                "decided_at": NOW,
            },
            "auto_resolution_by_system",
        ),
    ],
)
async def test_candidate_auto_resolution_invalid_states(
    db_session: AsyncSession, values: dict[str, Any], constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        await _candidate(db_session, **values)
    await db_session.rollback()


async def test_auto_resolution_is_never_attributed_to_a_person(
    db_session: AsyncSession, make_user: MakeUser
) -> None:
    analyst = await make_user(UserRole.ANALYST)
    with pytest.raises(IntegrityError, match="auto_resolution_by_system"):
        await _candidate(
            db_session,
            status=CandidateStatus.DISMISSED,
            auto_resolution=CandidateAutoResolution.DIRECTION_OUT,
            decided_by=analyst.id,
            **SYSTEM,
        )
    await db_session.rollback()


# ---------------- privacidade ----------------


async def test_audit_logs_and_errors_carry_no_personal_data(
    db_session: AsyncSession, make_user: MakeUser
) -> None:
    admin = await make_user(UserRole.ADMIN)
    logger = MagicMock()
    errors: list[str] = []
    with patch.object(hi, "logger", logger):
        imp = (
            await hi.register_file(
                db_session, channel=CHANNEL, source=HistorySource.SYNTHETIC_FILE, body=BODY, user=admin
            )
        ).row
        await hi.add_chunk(db_session, imp.id, channel_id=CHANNEL.channel_id, sha256=_sha("a"), item_count=2)
        for coro in (
            hi.add_chunk(db_session, imp.id, channel_id=OTHER.channel_id, sha256=_sha("b"), item_count=1),
            hi.mark_validated(db_session, imp.id, chunk_count=9, message_count=9),
            hi.register_file(db_session, channel=OTHER, source=HistorySource.SYNTHETIC_FILE, body=BODY),
        ):
            with pytest.raises(HistoryImportError) as caught:
                await coro
            errors.append(f"{caught.value.code} {caught.value}")
        await hi.mark_validated(db_session, imp.id, chunk_count=1, message_count=2)
        await hi.begin_apply(db_session, imp.id, user=admin)
        await db_session.commit()

    audits = (await db_session.scalars(select(AuditLog).where(AuditLog.entity == "history_import"))).all()
    assert {a.action for a in audits} == {"history_import.register", "history_import.transition"}
    logged = [repr(call) for call in logger.mock_calls]
    haystack = " ".join([json.dumps([a.data for a in audits]), *logged, *errors])
    forbidden = [PHONE, TEXT, "SAIR", WAMID, "wamid.", CHANNEL.display_number, OTHER.channel_id]
    assert not [value for value in forbidden if value and value in haystack]
    assert all(set(a.data) <= {"source", "from", "to", "file_bytes"} for a in audits)
