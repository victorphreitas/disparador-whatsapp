"""Reconciliação técnica POR CONVERSA de uma importação de histórico (M8.7, checklist HS5, PLANO_M8 §3.7).

Compara o que o ARQUIVO diz (bytes guardados, relidos e conferidos pelo SHA) com o que o BANCO tem, conversa a
conversa (thread do arquivo). Três coisas ficam separadas, e nunca se misturam:

1. `technical`: integridade demonstrada pelo Pulso. `consistent` só se TODA mensagem válida do arquivo tem
   exatamente uma linha em `messages` (o UNIQUE de `messages.wamid` impede duplicata), no contato da thread.
2. `provider`: completude informada pelo provedor. É da IMPORTAÇÃO inteira (`assess_provider`); o provedor
   não informa completude por conversa, e isso é dito (`scope = "import"`).
3. `unprovable`: o que não dá para comprovar com as evidências disponíveis (direção desconhecida, mídia sem
   conteúdo, itens inválidos, fronteira histórico × ao vivo sem sobreposição, revisão pendente, provedor sem
   conclusão, bytes do arquivo indisponíveis).

Uma conversa só é `complete_by_evidence` com a técnica consistente E nada em `unprovable`. Caso contrário é
`not_proven` (ou `inconsistent`, se a técnica falhou). O Pulso nunca declara uma conversa completa por
ausência de sinal.

Sem telefone, texto, nome ou wamid: a conversa é identificada por `contact_id`/`conversation_id` internos e
por `thread_ref` (12 hex do SHA-256 de SHA do arquivo + número), só para cruzar linhas do mesmo relatório.
"""

import hashlib
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Text, any_, bindparam, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import HistoryImport, HistoryImportChunk, HistoryImportRaw, Message, MessageMedia, WaEvent
from app.models.enums import MessageDirection, MessageOrigin, WaEventKind
from app.services.history_apply import HISTORY_MAX_FUTURE
from app.services.history_canonical import canonical_file_chunks
from app.services.history_completeness import assess_provider
from app.services.history_import_runner import MEDIA_BUCKETS, TERMINAL_STATUSES, media_bucket
from app.services.history_imports import HistoryImportError, chunk_facts
from app.webhooks.parser import HistoryInfo, InvalidEnvelope, parse_history_message

COMPLETE_BY_EVIDENCE = "complete_by_evidence"
NOT_PROVEN = "not_proven"
INCONSISTENT = "inconsistent"


@dataclass
class _Thread:
    phone: str
    items: int = 0
    invalid: int = 0
    repeated_in_file: int = 0
    wamids: dict[str, datetime] = field(default_factory=dict)  # válidos, com o horário


@dataclass(frozen=True)
class _Row:
    wamid: str
    contact_id: int
    conversation_id: int
    origin: MessageOrigin
    direction: MessageDirection
    needs_review: bool
    review_reason: str | None
    history_import_id: int | None
    media: str | None  # balde de mídia (MEDIA_BUCKETS) ou None


def _thread_id(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()[:20]
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return None


def _threads_from_file(body: bytes, display_number: str | None, horizon: datetime) -> dict[str, _Thread]:
    """Threads do arquivo, só pelos chunks DISTINTOS (chunk repetido é registrado uma vez, como na
    importação). Item sem thread identificável conta sob a chave vazia."""
    _, chunks = canonical_file_chunks(body)
    seen_chunks: set[str] = set()
    threads: dict[str, _Thread] = {}
    for chunk in chunks:
        if chunk.sha256 in seen_chunks:
            continue
        seen_chunks.add(chunk.sha256)
        for thread in chunk.element.get("threads") or []:
            phone = _thread_id(thread.get("id"))
            entry = threads.setdefault(phone or "", _Thread(phone or ""))
            for item in thread["messages"]:
                entry.items += 1
                parsed = parse_history_message(item, phone, display_number, None)
                info = parsed.info
                if (
                    parsed.kind is not WaEventKind.HISTORY
                    or not isinstance(info, HistoryInfo)
                    or info.occurred_at > horizon
                ):
                    entry.invalid += 1
                    continue
                if info.id in entry.wamids:
                    entry.repeated_in_file += 1
                    continue
                entry.wamids[info.id] = info.occurred_at
    return threads


async def _threads_from_events(session: AsyncSession, chunks: list[HistoryImportChunk]) -> dict[str, _Thread]:
    """Sem os bytes (importação por webhook, ou bytes expurgados): só os eventos gravados. Itens repetidos e
    inválidos sem thread não são recuperáveis por este caminho (vira `file_bytes_unavailable`)."""
    chunk_ids = [c.id for c in chunks]
    by_webhook = [c.webhook_event_id for c in chunks if c.webhook_event_id is not None]
    shas = [c.sha256 for c in chunks]
    origin = WaEvent.history_chunk_id.in_(chunk_ids)
    if by_webhook:
        origin = origin | (
            WaEvent.webhook_event_id.in_(by_webhook) & WaEvent.data["chunk"]["sha256"].astext.in_(shas)
        )
    rows = await session.execute(
        select(WaEvent.kind, WaEvent.wamid, WaEvent.occurred_at, WaEvent.data["thread_wa_id"].astext).where(
            origin, WaEvent.kind.in_([WaEventKind.HISTORY, WaEventKind.INVALID])
        )
    )
    threads: dict[str, _Thread] = {}
    for kind, wamid, occurred_at, thread in rows.all():
        entry = threads.setdefault(thread or "", _Thread(thread or ""))
        entry.items += 1
        if kind is WaEventKind.INVALID or wamid is None or occurred_at is None:
            entry.invalid += 1
        else:
            entry.wamids[wamid] = occurred_at
    return threads


async def _rows(session: AsyncSession, wamids: list[str]) -> dict[str, _Row]:
    if not wamids:
        return {}
    param = bindparam("wamids", wamids, type_=ARRAY(Text))
    result = await session.execute(
        select(
            Message.wamid,
            Message.contact_id,
            Message.conversation_id,
            Message.origin,
            Message.direction,
            Message.needs_review,
            Message.review_reason,
            Message.history_import_id,
            MessageMedia.availability,
            MessageMedia.reason,
        )
        .outerjoin(MessageMedia, MessageMedia.message_id == Message.id)
        .where(Message.wamid == any_(param))
    )
    rows: dict[str, _Row] = {}
    for r in result.all():
        media = (
            None
            if r.availability is None
            else media_bucket(r.availability.value, r.reason and r.reason.value)
        )
        rows[r.wamid] = _Row(
            r.wamid,
            r.contact_id,
            r.conversation_id,
            r.origin,
            r.direction,
            r.needs_review,
            r.review_reason,
            r.history_import_id,
            media,
        )
    return rows


async def _first_live_after(
    session: AsyncSession, last_history: dict[int, datetime], file_wamids: set[str]
) -> dict[int, datetime]:
    """Por contato: a primeira mensagem AO VIVO (fora do arquivo) depois da última do histórico."""
    if not last_history:
        return {}
    param = bindparam("contacts", list(last_history), type_=ARRAY(Message.contact_id.type))
    result = await session.execute(
        select(Message.contact_id, Message.wamid, Message.wa_timestamp).where(
            Message.contact_id == any_(param),
            Message.origin != MessageOrigin.HISTORY,
            Message.wa_timestamp.is_not(None),
        )
    )
    first: dict[int, datetime] = {}
    for contact_id, wamid, at in result.all():
        if at is None or wamid in file_wamids or at < last_history[contact_id]:
            continue
        if contact_id not in first or at < first[contact_id]:
            first[contact_id] = at
    return first


def _thread_ref(file_sha: str, phone: str) -> str:
    return "t:" + hashlib.sha256(f"{file_sha}:{phone}".encode()).hexdigest()[:12]


async def conversation_reconciliation(
    session: AsyncSession, import_id: int, *, now: datetime | None = None
) -> dict[str, Any]:
    """Relatório por conversa + resumo. Só leitura; não faz commit."""
    imp = await session.get(HistoryImport, import_id, populate_existing=True)
    if imp is None:
        raise HistoryImportError("history_import_not_found", "Importação de histórico não encontrada.")
    chunks = list(
        await session.scalars(
            select(HistoryImportChunk)
            .where(HistoryImportChunk.import_id == import_id)
            .order_by(HistoryImportChunk.ordinal)
        )
    )
    provider = assess_provider(chunk_facts(chunks), final=imp.status in TERMINAL_STATUSES)
    raw = await session.get(HistoryImportRaw, import_id)
    horizon = (now or datetime.now(UTC)) + HISTORY_MAX_FUTURE
    source = "file"
    threads: dict[str, _Thread] = {}
    if raw is not None and hashlib.sha256(raw.body).hexdigest() == imp.file_sha256:
        try:
            threads = _threads_from_file(raw.body, imp.channel_display_number, horizon)
        except InvalidEnvelope:
            source = "events"
    else:
        source = "events"
    if source == "events":
        threads = await _threads_from_events(session, chunks)
    file_sha = imp.file_sha256 or f"import:{imp.id}"

    all_wamids = {w for t in threads.values() for w in t.wamids}
    rows = await _rows(session, sorted(all_wamids))
    last_history: dict[int, datetime] = {}
    for thread in threads.values():
        contacts = {rows[w].contact_id for w in thread.wamids if w in rows}
        if len(contacts) == 1 and thread.wamids:
            (contact_id,) = contacts
            last = max(thread.wamids.values())
            last_history[contact_id] = max(last, last_history.get(contact_id, last))
    first_live = await _first_live_after(session, last_history, all_wamids)

    conversations: list[dict[str, Any]] = []
    for phone, thread in sorted(threads.items()):
        conversations.append(
            _conversation(imp, provider.state, source, file_sha, phone, thread, rows, first_live)
        )
    states = Counter(c["assessment"] for c in conversations)
    reasons: Counter[str] = Counter(r for c in conversations for r in c["unprovable"])
    return {
        "import_id": imp.id,
        "status": imp.status.value,
        "source": source,
        "provider": {"scope": "import", "state": provider.state, "final": provider.final},
        "summary": {
            "conversations": len(conversations),
            "assessment": {
                key: states.get(key, 0) for key in (COMPLETE_BY_EVIDENCE, NOT_PROVEN, INCONSISTENT)
            },
            "technical_consistent": sum(c["technical"]["consistent"] for c in conversations),
            "unprovable": dict(sorted(reasons.items())),
            "messages": {
                key: sum(c["file"][key] for c in conversations)
                for key in ("items", "valid", "invalid", "repeated_in_file")
            },
            "rows_missing": sum(c["rows"]["missing"] for c in conversations),
        },
        "conversations": conversations,
    }


def _conversation(
    imp: HistoryImport,
    provider_state: str,
    source: str,
    file_sha: str,
    phone: str,
    thread: _Thread,
    rows: dict[str, _Row],
    first_live: dict[int, datetime],
) -> dict[str, Any]:
    found = [rows[w] for w in thread.wamids if w in rows]
    contacts = {r.contact_id for r in found}
    conversations = {r.conversation_id for r in found}
    origins = Counter(r.origin.value for r in found)
    media = dict.fromkeys(MEDIA_BUCKETS, 0)
    for r in found:
        if r.media is not None:
            media[r.media] += 1
    review = Counter(r.review_reason or "unspecified" for r in found if r.needs_review)
    unknown_direction = sum(r.direction is MessageDirection.UNKNOWN for r in found)
    # Linhas que o histórico encontrou já ao vivo (API/echo), ou que o ao vivo promoveu depois.
    overlap = sum(r.origin is not MessageOrigin.HISTORY for r in found)
    from_other_import = sum(
        r.origin is MessageOrigin.HISTORY and r.history_import_id not in (None, imp.id) for r in found
    )
    missing = len(thread.wamids) - len(found)
    contact_id = next(iter(contacts)) if len(contacts) == 1 else None
    last_at = max(thread.wamids.values()) if thread.wamids else None
    first_at = min(thread.wamids.values()) if thread.wamids else None
    live_at = first_live.get(contact_id) if contact_id is not None else None

    technical_problems: list[str] = []
    if not phone:
        technical_problems.append("thread_unidentified")
    if missing:
        technical_problems.append("rows_missing")
    if len(contacts) > 1:
        technical_problems.append("thread_spans_contacts")
    consistent = not technical_problems

    unprovable: list[str] = []
    if source != "file":
        unprovable.append("file_bytes_unavailable")
    if provider_state != "complete":
        unprovable.append("provider_not_complete")
    if thread.invalid:
        unprovable.append("invalid_items")
    if unknown_direction:
        unprovable.append("direction_unknown")
    if media["unavailable_placeholder"] or media["unavailable_no_media_id"] or media["unknown_type"]:
        unprovable.append("media_unavailable")
    if review:
        unprovable.append("pending_review")
    if thread.wamids and not overlap:
        # Sem nenhuma mensagem em comum com o ao vivo, nada prova que o histórico chega até o T0.
        unprovable.append("history_live_boundary_unverified")
    assessment = INCONSISTENT if not consistent else (COMPLETE_BY_EVIDENCE if not unprovable else NOT_PROVEN)
    return {
        "thread_ref": _thread_ref(file_sha, phone),
        "contact_id": contact_id,
        "conversation_id": next(iter(conversations)) if len(conversations) == 1 else None,
        "assessment": assessment,
        "technical": {"consistent": consistent, "problems": technical_problems},
        "unprovable": unprovable,
        "file": {
            "items": thread.items,
            "valid": len(thread.wamids),
            "invalid": thread.invalid,
            "repeated_in_file": thread.repeated_in_file,
            "first_at": first_at.isoformat() if first_at else None,
            "last_at": last_at.isoformat() if last_at else None,
        },
        "rows": {
            "found": len(found),
            "missing": missing,
            "by_origin": dict(sorted(origins.items())),
            "imported_here": sum(r.history_import_id == imp.id for r in found),
            "from_other_import": from_other_import,
            "overlap_with_live": overlap,
            "direction_unknown": unknown_direction,
            "needs_review": dict(sorted(review.items())),
        },
        "media": media,
        "boundary": {
            "first_live_after_at": live_at.isoformat() if live_at else None,
            "gap_seconds": int((live_at - last_at).total_seconds()) if live_at and last_at else None,
        },
    }
