"""Núcleo canônico do histórico da coexistência (M8.2). Funções puras: sem I/O, sem banco, sem log.

Todo histórico, venha de onde vier, vira o mesmo CHUNK CANÔNICO antes de qualquer efeito: o elemento de
`history[]` documentado pela Meta e pela 360dialog (PLANO_M8 §5.1), `{metadata:{phase, chunk_order, progress},
threads:[{id, messages:[…]}]}` ou a variante `{errors:[…]}` (2593109 = a empresa recusou o compartilhamento).

Entradas suportadas (só formatos DOCUMENTADOS):
- webhook Meta (`object=whatsapp_business_account`, `entry[].changes[]` com `field=history`): canal em
  `entry.id` (WABA) e `value.metadata` (phone_number_id, display_phone_number);
- webhook da 360dialog para parceiros, `{id, event:"history", data:{id, metadata, history:[…]}}` (F2):
  canal em `data.id` e `data.metadata`;
- arquivo sintético no formato canônico do Pulso (`CANONICAL_FILE_FORMAT`), para testes e ensaio.

NÃO suportado de propósito: o arquivo exportado pelo Hub (sem amostra oficial, Q4/Q16) e o exemplo
ilustrativo do suporte (`{event, data:{phone_number_id, messages}}`): não há prova de que sejam o formato
real. Continuam na quarentena, preservados, até existir contrato.

Nada é descartado sem rastro: o elemento original vai inteiro para o chunk (o SHA-256 dele é a identidade do
chunk); cada mensagem vai inteira para `wa_events.data`; os NOMES dos campos não reconhecidos (nunca os
valores) ficam em `unknown_fields`. Os bytes originais ficam em webhook_raw_bodies ou history_import_raw.
"""

import json
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings
from app.providers.mock import MOCK_DISPLAY_NUMBER, MOCK_PHONE_NUMBER_ID, MOCK_WABA_ID
from app.services.phone import br_variants
from app.webhooks.parser import (
    EXPECTED_OBJECT,
    InvalidEnvelope,
    ParsedEvent,
    canonical_hash,
    parse_error_item,
    parse_history_message,
)

CANONICAL_FILE_FORMAT = "pulso.history.canonical/1"
DECLINED_CODE = 2593109

META_WEBHOOK = "meta_webhook"
PARTNER_WEBHOOK = "partner_webhook"
CANONICAL_FILE = "canonical_file"

_CHUNK_KEYS = frozenset({"metadata", "threads", "errors"})
_METADATA_KEYS = frozenset({"phase", "chunk_order", "progress"})
_THREAD_KEYS = frozenset({"id", "messages"})
_META_VALUE_KEYS = frozenset({"messaging_product", "metadata", "history", "errors"})
_PARTNER_DATA_KEYS = frozenset({"id", "messaging_product", "metadata", "history", "errors"})
_CHANNEL_METADATA_KEYS = frozenset({"display_phone_number", "phone_number_id"})
_FILE_KEYS = frozenset({"format", "channel", "history"})
_FILE_CHANNEL_KEYS = frozenset({"phone_number_id", "waba_id", "display_phone_number"})


@dataclass(frozen=True)
class ChannelEvidence:
    """O canal que o PAYLOAD declara. Nulo = não declarado (não prova nada)."""

    phone_number_id: str | None
    waba_id: str | None
    display_number: str | None


@dataclass(frozen=True)
class ExpectedChannel:
    """O canal configurado (ou o da importação), contra o qual o payload é conferido."""

    phone_number_id: str
    waba_id: str | None = None
    display_number: str | None = None


@dataclass(frozen=True)
class CanonicalChunk:
    element: dict[str, Any]
    channel: ChannelEvidence
    source_format: str
    phase: int | None
    chunk_order: int | None
    progress: int | None
    declined: bool
    errors: tuple[dict[str, Any], ...]
    unknown_fields: tuple[str, ...]
    sha256: str

    @property
    def item_count(self) -> int:
        return sum(len(thread["messages"]) for thread in self.element.get("threads") or [])


@dataclass(frozen=True)
class IdentityProblem:
    code: str
    proven_mismatch: bool  # True: o payload declara OUTRO canal; False: não dá para provar o canal


def _text(value: Any, limit: int = 64) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()[:limit]
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return None


def _bounded(value: Any, high: int | None = None) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | str):
        return None
    try:
        number = int(value)
    except ValueError:
        return None
    if number < 0 or (high is not None and number > high):
        return None
    return number


def _unknown(keys: Any, known: frozenset[str], prefix: str) -> list[str]:
    if not isinstance(keys, dict):
        return []
    return [f"{prefix}{key}"[:128] for key in keys if key not in known]


def _channel_from(metadata: Any, waba_id: Any) -> ChannelEvidence:
    metadata = metadata if isinstance(metadata, dict) else {}
    return ChannelEvidence(
        phone_number_id=_text(metadata.get("phone_number_id")),
        waba_id=_text(waba_id),
        display_number=_text(metadata.get("display_phone_number"), 20),
    )


def canonical_chunk(
    element: Any, channel: ChannelEvidence, source_format: str, envelope_unknown: list[str] | None = None
) -> CanonicalChunk:
    """Valida a FORMA do elemento `history[]`. Forma irreconhecível → InvalidEnvelope (quarentena)."""
    if not isinstance(element, dict):
        raise InvalidEnvelope("history_chunk_not_object")
    threads = element.get("threads")
    errors = element.get("errors")
    if threads is None and errors is None:
        raise InvalidEnvelope("history_chunk_unrecognized")
    if threads is not None and not isinstance(threads, list):
        raise InvalidEnvelope("history_threads_malformed")
    if errors is not None and not isinstance(errors, list):
        raise InvalidEnvelope("history_errors_malformed")
    unknown = list(envelope_unknown or [])
    unknown += _unknown(element, _CHUNK_KEYS, "")
    metadata = element.get("metadata")
    if metadata is not None and not isinstance(metadata, dict):
        raise InvalidEnvelope("history_metadata_malformed")
    unknown += _unknown(metadata, _METADATA_KEYS, "metadata.")
    for thread in threads or []:
        if not isinstance(thread, dict) or not isinstance(thread.get("messages"), list):
            raise InvalidEnvelope("history_thread_malformed")
        unknown += _unknown(thread, _THREAD_KEYS, "threads[].")
    error_items = tuple(item if isinstance(item, dict) else {"value": item} for item in errors or [])
    declined = any(item.get("code") == DECLINED_CODE for item in error_items)
    if declined and threads:
        raise InvalidEnvelope("history_declined_with_threads")
    metadata = metadata or {}
    return CanonicalChunk(
        element=element,
        channel=channel,
        source_format=source_format,
        phase=_bounded(metadata.get("phase")),
        chunk_order=_bounded(metadata.get("chunk_order")),
        progress=_bounded(metadata.get("progress"), 100),
        declined=declined,
        errors=error_items,
        unknown_fields=tuple(sorted(set(unknown))),
        sha256=canonical_hash(element),
    )


# ---------------- entradas ----------------


def has_meta_history(payload: dict[str, Any]) -> bool:
    if payload.get("object") != EXPECTED_OBJECT or not isinstance(payload.get("entry"), list):
        return False
    return any(
        isinstance(change, dict) and change.get("field") == "history"
        for entry in payload["entry"]
        if isinstance(entry, dict) and isinstance(entry.get("changes"), list)
        for change in entry["changes"]
    )


def is_partner_history(payload: dict[str, Any]) -> bool:
    """Envelope F2 da 360dialog com `data.history[]`. Só o evento `history`: nada mais entra por aqui."""
    data = payload.get("data")
    return (
        "object" not in payload
        and payload.get("event") == "history"
        and isinstance(data, dict)
        and isinstance(data.get("history"), list)
    )


def _errors_chunk(errors: Any) -> list[dict[str, Any]]:
    """`errors` no nível do value/data vira um chunk `{errors}` (mesma variante do elemento)."""
    return [{"errors": errors}] if isinstance(errors, list) and errors else []


def meta_history_chunks(payload: dict[str, Any]) -> list[CanonicalChunk]:
    """Chunks das mudanças `history` de um envelope Meta (o envelope já passou pelo parser)."""
    chunks: list[CanonicalChunk] = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            if change.get("field") != "history":
                continue
            value = change.get("value")
            if not isinstance(value, dict) or not isinstance(value.get("history", []), list):
                raise InvalidEnvelope("history_value_malformed")
            channel = _channel_from(value.get("metadata"), entry.get("id"))
            unknown = _unknown(value, _META_VALUE_KEYS, "value.")
            unknown += _unknown(value.get("metadata"), _CHANNEL_METADATA_KEYS, "value.metadata.")
            elements = list(value.get("history") or []) + _errors_chunk(value.get("errors"))
            if not elements:
                raise InvalidEnvelope("history_without_chunks")
            chunks += [canonical_chunk(element, channel, META_WEBHOOK, unknown) for element in elements]
    return chunks


def partner_history_chunks(payload: dict[str, Any]) -> list[CanonicalChunk]:
    data = payload["data"]
    channel = _channel_from(data.get("metadata"), data.get("id"))
    unknown = _unknown(payload, frozenset({"id", "event", "data"}), "")
    unknown += _unknown(data, _PARTNER_DATA_KEYS, "data.")
    unknown += _unknown(data.get("metadata"), _CHANNEL_METADATA_KEYS, "data.metadata.")
    elements = list(data["history"]) + _errors_chunk(data.get("errors"))
    if not elements:
        raise InvalidEnvelope("history_without_chunks")
    return [canonical_chunk(element, channel, PARTNER_WEBHOOK, unknown) for element in elements]


def canonical_file_chunks(body: bytes) -> tuple[ChannelEvidence, list[CanonicalChunk]]:
    """Arquivo sintético do Pulso: `{format, channel:{phone_number_id, waba_id, display_phone_number},
    history:[…]}`. Qualquer outro formato (inclusive o do Hub, ainda sem amostra) → recusa."""
    try:
        document = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise InvalidEnvelope("history_file_not_json") from None
    if not isinstance(document, dict) or document.get("format") != CANONICAL_FILE_FORMAT:
        raise InvalidEnvelope("history_file_format_unsupported")
    declared = document.get("channel")
    if not isinstance(declared, dict) or not isinstance(document.get("history"), list):
        raise InvalidEnvelope("history_file_malformed")
    channel = ChannelEvidence(
        phone_number_id=_text(declared.get("phone_number_id")),
        waba_id=_text(declared.get("waba_id")),
        display_number=_text(declared.get("display_phone_number"), 20),
    )
    # M8.4: `history: []` é um documento VÁLIDO sem nenhum chunk (não é arquivo vazio nem formato inválido). O
    # relatório o separa: técnica completa sem nada a aplicar e provedor `unknown` (`no_provider_evidence`).
    # Como o arquivo do Hub representa "sem mensagens" não está definido: decide o leitor do Hub (amostra).
    unknown = _unknown(document, _FILE_KEYS, "") + _unknown(declared, _FILE_CHANNEL_KEYS, "channel.")
    return channel, [
        canonical_chunk(element, channel, CANONICAL_FILE, unknown) for element in document["history"]
    ]


# ---------------- identidade do canal ----------------


def configured_channel(settings: Settings) -> ExpectedChannel | None:
    """O canal do número configurado. Nulo = não dá para provar a origem de nenhum histórico."""
    display = settings.wa_business_phone or None
    if settings.wa_provider == "mock":
        return ExpectedChannel(MOCK_PHONE_NUMBER_ID, MOCK_WABA_ID, MOCK_DISPLAY_NUMBER)
    if settings.wa_provider == "meta" and settings.meta_phone_number_id:
        return ExpectedChannel(settings.meta_phone_number_id, settings.meta_waba_id or None, display)
    if settings.wa_provider == "d360" and settings.d360_phone_number_id:
        return ExpectedChannel(settings.d360_phone_number_id, settings.d360_waba_id or None, display)
    return None


def _digits(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())


def identity_problem(evidence: ChannelEvidence, expected: ExpectedChannel) -> IdentityProblem | None:
    """None só com PROVA: o phone_number_id declarado é o esperado, e WABA e número do negócio, quando os
    dois lados os têm, também batem. Divergência em qualquer ponto vence; sem phone_number_id = sem prova."""
    if evidence.waba_id and expected.waba_id and evidence.waba_id != expected.waba_id:
        return IdentityProblem("history_waba_mismatch", True)
    if evidence.phone_number_id and evidence.phone_number_id != expected.phone_number_id:
        return IdentityProblem("history_phone_number_mismatch", True)
    if (
        evidence.display_number
        and expected.display_number
        and not br_variants(_digits(evidence.display_number)) & br_variants(_digits(expected.display_number))
    ):
        return IdentityProblem("history_display_number_mismatch", True)
    if not evidence.phone_number_id:
        return IdentityProblem("history_phone_number_missing", False)
    return None


# ---------------- mensagens ----------------


def message_events(chunk: CanonicalChunk) -> list[ParsedEvent]:
    """Eventos lógicos das mensagens do chunk, na ordem do chunk. Item malformado → evento INVALID."""
    extra: dict[str, Any] = {
        "source_format": chunk.source_format,
        "chunk": {
            "sha256": chunk.sha256,
            "phase": chunk.phase,
            "chunk_order": chunk.chunk_order,
            "progress": chunk.progress,
        },
    }
    if chunk.unknown_fields:
        extra["unknown_fields"] = list(chunk.unknown_fields)
    events: list[ParsedEvent] = []
    for thread in chunk.element.get("threads") or []:
        thread_wa_id = _text(thread.get("id"), 20)
        for item in thread["messages"]:
            events.append(parse_history_message(item, thread_wa_id, chunk.channel.display_number, extra))
    return events


def error_events(chunk: CanonicalChunk) -> list[ParsedEvent]:
    return [parse_error_item(item) for item in chunk.errors]
