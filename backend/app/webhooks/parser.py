"""Envelope do webhook (formato Meta) → eventos lógicos tipados. Função pura: sem I/O, sem banco, sem log.

Cada evento tem uma `key` de idempotência: o mesmo evento em envelopes diferentes (bytes diferentes, reenvio
da Meta, lote reagrupado) tem a mesma chave e é aplicado uma vez só (wa_events.event_key UNIQUE).

Não presume ordem: o horário de cada evento vem do próprio evento (`timestamp` unix → UTC).
Envelope fora do formato → InvalidEnvelope (quarentena invalid_format). Item malformado dentro de um envelope
válido → evento INVALID (registrado, sem efeito), sem derrubar os demais itens.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.models.enums import WaEventKind

EXPECTED_OBJECT = "whatsapp_business_account"
STATUS_VALUES = frozenset({"sent", "delivered", "read", "failed", "deleted"})
# Unix em segundos entre 2000 e 2100: fora disso o timestamp não é confiável.
_MIN_TS, _MAX_TS = 946_684_800, 4_102_444_800


class InvalidEnvelope(Exception):
    """O envelope inteiro não é reconhecível. `code` é um motivo curto, sem valores recebidos."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class StatusInfo:
    wamid: str
    status: str
    occurred_at: datetime
    recipient_wa_id: str | None
    recipient_user_id: str | None
    callback_data: str | None
    billable: bool | None
    pricing_category: str | None
    errors: list[dict[str, Any]]


MEDIA_KINDS = frozenset({"image", "video", "audio", "document", "sticker"})
MEDIA_PLACEHOLDER = "media_placeholder"
# Tipos sem conteúdo de mídia (texto ou estrutura conhecida): não geram descrição de mídia.
NON_MEDIA_TYPES = frozenset(
    {"text", "template", "button", "interactive", "location", "contacts", "reaction", "order", "system"}
)
_KIND = re.compile(r"[a-z0-9_]{1,32}")


@dataclass(frozen=True)
class MediaRef:
    """M8.5: o que a mensagem diz sobre a própria mídia, sem inventar nada. `availability` = referenced |
    unavailable | unknown; `reason` = placeholder | no_media_id | unrecognized_type (nulo se referenced)."""

    availability: str
    kind: str | None
    reason: str | None = None
    media_id: str | None = None
    mime_type: str | None = None
    sha256: str | None = None
    filename: str | None = None


def media_ref(item: dict[str, Any]) -> MediaRef | None:
    """Descrição da mídia da mensagem, só com o que veio nela. None = não é mídia nem tipo desconhecido."""
    kind = _str(item.get("type"), 64) or "unknown"
    if kind in NON_MEDIA_TYPES:
        return None
    if kind == MEDIA_PLACEHOLDER:
        # O marcador não traz o tipo original nem identificador: nada é presumido.
        return MediaRef("unavailable", None, "placeholder")
    if kind in MEDIA_KINDS:
        media = _dict(item.get(kind))
        media_id = _str(media.get("id"), 255)
        if media_id is None:
            return MediaRef("unavailable", kind, "no_media_id")
        return MediaRef(
            "referenced",
            kind,
            media_id=media_id,
            mime_type=_str(media.get("mime_type"), 128),
            sha256=_str(media.get("sha256"), 128),
            filename=_str(media.get("filename"), 255) if kind == "document" else None,
        )
    # `unsupported`, `unknown` ou tipo novo: guarda o valor recebido (se tiver forma de identificador).
    return MediaRef("unknown", kind if _KIND.fullmatch(kind) else None, "unrecognized_type")


@dataclass(frozen=True)
class InboundInfo:
    id: str
    from_wa_id: str | None
    from_user_id: str | None
    profile_name: str | None
    occurred_at: datetime
    type: str
    text: str | None
    button_payload: str | None
    button_text: str | None
    interactive_id: str | None
    interactive_title: str | None
    context_id: str | None
    media: MediaRef | None = None
    # Reação: a mensagem reagida (reaction.message_id) e o emoji (vazio = reação removida → None).
    reaction_message_id: str | None = None
    reaction_emoji: str | None = None


@dataclass(frozen=True)
class EchoInfo:
    id: str
    to_wa_id: str | None
    occurred_at: datetime
    type: str
    text: str | None
    media: MediaRef | None = None
    # M8.6 (lacuna E2): quem enviou e o canal do envelope, para conferir que o echo é do NOSSO número.
    from_wa_id: str | None = None
    business_wa_id: str | None = None
    channel_id: str | None = None


@dataclass(frozen=True)
class HistoryInfo:
    id: str
    thread_wa_id: str
    from_wa_id: str | None
    occurred_at: datetime
    type: str
    text: str | None
    button_text: str | None
    # M8.0: sinais de direção, sem presumir nada. `to` só existe em cópias de mensagens do negócio (Meta);
    # `business_wa_id` é o display_phone_number do envelope (nulo se o envelope não trouxer).
    to_wa_id: str | None = None
    business_wa_id: str | None = None
    # M8.2: `history_context.status` (último status no app), só se for um valor documentado. Nunca vira
    # `messages.status`.
    history_status: str | None = None
    media: MediaRef | None = None  # M8.5


STATE_SYNC_ACTIONS = frozenset({"add", "remove"})
_STATE_SYNC_CONTACT_KEYS = frozenset({"full_name", "first_name", "phone_number"})
_STATE_SYNC_ITEM_KEYS = frozenset({"type", "contact", "action", "metadata"})
_PHONE_PUNCTUATION = re.compile(r"[\s().+-]")


@dataclass(frozen=True)
class StateSyncInfo:
    """M8.6: um item de `smb_app_state_sync` (agenda do app). Forma da Meta, ainda sem amostra real:
    `{type: "contact", contact: {full_name, first_name, phone_number}, action: add|remove,
    metadata: {timestamp}}`. Nada aqui é consentimento."""

    item_type: str
    action: str | None
    phone: str | None  # só dígitos; nulo se ausente ou fora do formato
    full_name: str | None
    first_name: str | None
    occurred_at: datetime | None
    channel_id: str | None
    unknown_fields: tuple[str, ...] = ()


Info = StatusInfo | InboundInfo | EchoInfo | HistoryInfo | StateSyncInfo


@dataclass(frozen=True)
class ParsedEvent:
    kind: WaEventKind
    key: str
    data: dict[str, Any]
    wamid: str | None = None
    occurred_at: datetime | None = None
    info: Info | None = None
    # Motivo curto para INVALID / UNKNOWN (ex.: status_without_id).
    detail: str | None = None


def canonical_hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def parse_timestamp(value: Any) -> datetime | None:
    try:
        seconds = int(str(value))
    except (TypeError, ValueError):
        return None
    if not _MIN_TS <= seconds <= _MAX_TS:
        return None
    return datetime.fromtimestamp(seconds, tz=UTC)


def _str(value: Any, limit: int = 255) -> str | None:
    if isinstance(value, str) and value.strip():
        return value[:limit]
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _invalid(item: Any, detail: str) -> ParsedEvent:
    data = item if isinstance(item, dict) else {"value": item}
    return ParsedEvent(WaEventKind.INVALID, f"iv:{canonical_hash(data)}", data, detail=detail)


def parse(payload: dict[str, Any], *, include_history: bool = True) -> list[ParsedEvent]:
    """Lista de eventos na ordem do envelope. Levanta InvalidEnvelope se o envelope não for reconhecível.

    `include_history=False` (processador, M8.2): as mudanças `history` ficam para o núcleo canônico
    (services/history_canonical), que as agrupa por chunk e confere o canal antes de qualquer efeito.
    """
    if payload.get("object") != EXPECTED_OBJECT:
        raise InvalidEnvelope("unexpected_object")
    entries = payload.get("entry")
    if not isinstance(entries, list) or not entries:
        raise InvalidEnvelope("no_entries")
    events: list[ParsedEvent] = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("changes"), list):
            raise InvalidEnvelope("malformed_entry")
        for change in entry["changes"]:
            if not isinstance(change, dict) or not isinstance(change.get("field"), str):
                raise InvalidEnvelope("malformed_change")
            value = change.get("value")
            if not isinstance(value, dict):
                raise InvalidEnvelope("malformed_change")
            if change["field"] == "history" and not include_history:
                continue
            events.extend(_parse_change(change["field"], value))
    return events


def _parse_change(field_name: str, value: dict[str, Any]) -> list[ParsedEvent]:
    if field_name == "messages":
        contacts = _contacts(value)
        events = [_parse_status(item) for item in _list(value.get("statuses"))]
        events += [_parse_inbound(item, contacts) for item in _list(value.get("messages"))]
        events += [_parse_error(item) for item in _list(value.get("errors"))]
        if not events:
            events.append(_unknown(field_name, value))
        return events
    if field_name == "smb_message_echoes":
        metadata = _dict(value.get("metadata"))
        echoes = [
            _parse_echo(
                item,
                _str(metadata.get("display_phone_number"), 20),
                _str(metadata.get("phone_number_id"), 64),
            )
            for item in _list(value.get("message_echoes"))
        ]
        return echoes or [_unknown(field_name, value)]
    if field_name == "history":
        return _parse_history(value) or [_unknown(field_name, value)]
    if field_name == "message_template_status_update":
        return [ParsedEvent(WaEventKind.TEMPLATE_STATUS, f"tp:{canonical_hash(value)}", value)]
    if field_name == "smb_app_state_sync":
        channel_id = _str(_dict(value.get("metadata")).get("phone_number_id"), 64)
        return [_parse_state_sync(item, channel_id) for item in _list(value.get("state_sync"))] or [
            _unknown(field_name, value)
        ]
    return [_unknown(field_name, value)]


def _unknown(field_name: str, value: dict[str, Any]) -> ParsedEvent:
    data = {"field": field_name, "value": value}
    return ParsedEvent(WaEventKind.UNKNOWN, f"un:{canonical_hash(data)}", data, detail=field_name[:64])


def _contacts(value: dict[str, Any]) -> dict[str, dict[str, Any]]:
    by_wa_id: dict[str, dict[str, Any]] = {}
    for contact in _list(value.get("contacts")):
        contact = _dict(contact)
        wa_id = _str(contact.get("wa_id"))
        if wa_id:
            by_wa_id[wa_id] = contact
    return by_wa_id


def parse_status_item(item: Any) -> ParsedEvent:
    """Um item de `statuses` (usado pelo re-casador sobre wa_events.data)."""
    return _parse_status(item)


def _parse_status(item: Any) -> ParsedEvent:
    if not isinstance(item, dict):
        return _invalid(item, "status_not_object")
    wamid = _str(item.get("id"))
    status = _str(item.get("status"), 32)
    occurred_at = parse_timestamp(item.get("timestamp"))
    if wamid is None:
        return _invalid(item, "status_without_id")
    if status not in STATUS_VALUES:
        return _invalid(item, "status_unknown_value")
    if occurred_at is None:
        return _invalid(item, "status_without_timestamp")
    errors = [_dict(error) for error in _list(item.get("errors"))]
    pricing = _dict(item.get("pricing"))
    billable = pricing.get("billable")
    key = f"st:{wamid}:{status}"
    if status == "failed":
        code = _dict(errors[0]).get("code") if errors else None
        key += f":{code if isinstance(code, int) else 'none'}"
    info = StatusInfo(
        wamid=wamid,
        status=status,
        occurred_at=occurred_at,
        recipient_wa_id=_str(item.get("recipient_id"), 20),
        recipient_user_id=_str(item.get("recipient_user_id"), 64),
        callback_data=_str(item.get("biz_opaque_callback_data"), 512),
        billable=billable if isinstance(billable, bool) else None,
        pricing_category=_str(pricing.get("category"), 32),
        errors=errors,
    )
    return ParsedEvent(WaEventKind.STATUS, key, item, wamid, occurred_at, info)


def _message_text(item: dict[str, Any]) -> str | None:
    kind = item.get("type")
    if kind == "text":
        return _str(_dict(item.get("text")).get("body"), 4096)
    if kind in {"image", "video", "document"}:
        return _str(_dict(item.get(kind)).get("caption"), 4096)
    return None


def _parse_inbound(item: Any, contacts: dict[str, dict[str, Any]]) -> ParsedEvent:
    if not isinstance(item, dict):
        return _invalid(item, "message_not_object")
    message_id = _str(item.get("id"))
    occurred_at = parse_timestamp(item.get("timestamp"))
    if message_id is None:
        return _invalid(item, "message_without_id")
    if occurred_at is None:
        return _invalid(item, "message_without_timestamp")
    from_wa_id = _str(item.get("from"), 20)
    contact = contacts.get(from_wa_id or "") or (next(iter(contacts.values())) if len(contacts) == 1 else {})
    if from_wa_id is None and not (contact.get("user_id") or item.get("from_user_id")):
        return _invalid(item, "message_without_sender")
    button = _dict(item.get("button"))
    interactive = _dict(item.get("interactive"))
    reaction = _dict(item.get("reaction")) if item.get("type") == "reaction" else {}
    reply = _dict(interactive.get("button_reply")) or _dict(interactive.get("list_reply"))
    info = InboundInfo(
        id=message_id,
        from_wa_id=from_wa_id,
        from_user_id=_str(item.get("from_user_id") or contact.get("user_id"), 64),
        profile_name=_str(_dict(contact.get("profile")).get("name"), 200),
        occurred_at=occurred_at,
        type=_str(item.get("type"), 32) or "unknown",
        text=_message_text(item),
        button_payload=_str(button.get("payload"), 512),
        button_text=_str(button.get("text"), 256),
        interactive_id=_str(reply.get("id"), 256),
        interactive_title=_str(reply.get("title"), 256),
        context_id=_str(_dict(item.get("context")).get("id")),
        media=media_ref(item),
        reaction_message_id=_str(reaction.get("message_id")),
        reaction_emoji=_str(reaction.get("emoji"), 32),
    )
    data = {"message": item, "contact": contact}
    return ParsedEvent(WaEventKind.INBOUND, f"in:{message_id}", data, message_id, occurred_at, info)


def parse_error_item(item: Any) -> ParsedEvent:
    return _parse_error(item)


def _parse_error(item: Any) -> ParsedEvent:
    data = _dict(item) or {"value": item}
    return ParsedEvent(WaEventKind.PROVIDER_ERROR, f"er:{canonical_hash(data)}", data)


def _parse_state_sync(item: Any, channel_id: str | None) -> ParsedEvent:
    if not isinstance(item, dict):
        return _invalid(item, "state_sync_not_object")
    contact = _dict(item.get("contact"))
    raw_phone = _str(contact.get("phone_number"), 32)
    phone = _PHONE_PUNCTUATION.sub("", raw_phone) if raw_phone else None
    unknown = sorted(
        [f"item.{key}" for key in item if key not in _STATE_SYNC_ITEM_KEYS]
        + [f"contact.{key}" for key in contact if key not in _STATE_SYNC_CONTACT_KEYS]
    )
    info = StateSyncInfo(
        item_type=_str(item.get("type"), 32) or "unknown",
        action=_str(item.get("action"), 32),
        phone=phone if phone and re.fullmatch(r"[0-9]{8,15}", phone) else None,
        full_name=_str(contact.get("full_name"), 200),
        first_name=_str(contact.get("first_name"), 200),
        occurred_at=parse_timestamp(_dict(item.get("metadata")).get("timestamp")),
        channel_id=channel_id,
        unknown_fields=tuple(unknown),
    )
    return ParsedEvent(
        WaEventKind.STATE_SYNC, f"ss:{canonical_hash(item)}", item, occurred_at=info.occurred_at, info=info
    )


def _parse_echo(item: Any, business_wa_id: str | None = None, channel_id: str | None = None) -> ParsedEvent:
    if not isinstance(item, dict):
        return _invalid(item, "echo_not_object")
    echo_id = _str(item.get("id"))
    occurred_at = parse_timestamp(item.get("timestamp"))
    if echo_id is None or occurred_at is None:
        return _invalid(item, "echo_without_id_or_timestamp")
    info = EchoInfo(
        id=echo_id,
        to_wa_id=_str(item.get("to"), 20),
        occurred_at=occurred_at,
        type=_str(item.get("type"), 32) or "unknown",
        text=_message_text(item),
        media=media_ref(item),
        from_wa_id=_str(item.get("from"), 20),
        business_wa_id=business_wa_id,
        channel_id=channel_id,
    )
    # M8.7: a chave inclui o SHA do item. Reentrega idêntica continua deduplicada; o MESMO id com conteúdo
    # diferente (edição ou revogação, se o provedor reaproveitar o id) vira evento próprio, nunca descartado.
    return ParsedEvent(
        WaEventKind.ECHO, f"ec:{echo_id}:{canonical_hash(item)[:16]}", item, echo_id, occurred_at, info
    )


def _parse_history(value: dict[str, Any]) -> list[ParsedEvent]:
    events: list[ParsedEvent] = []
    business_wa_id = _str(_dict(value.get("metadata")).get("display_phone_number"), 20)
    for chunk in _list(value.get("history")):
        for thread in _list(_dict(chunk).get("threads")):
            thread = _dict(thread)
            thread_wa_id = _str(thread.get("id"), 20)
            for item in _list(thread.get("messages")):
                events.append(_parse_history_message(item, thread_wa_id, business_wa_id))
    events += [_parse_error(item) for item in _list(value.get("errors"))]
    return events


HISTORY_STATUS_VALUES = frozenset({"sent", "delivered", "read", "played", "error", "pending"})


def parse_history_message(
    item: Any,
    thread_wa_id: str | None,
    business_wa_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> ParsedEvent:
    """Uma mensagem do histórico. `extra` (M8.2) vai junto em `data`: origem, fase, chunk, campos novos."""
    return _parse_history_message(item, thread_wa_id, business_wa_id, extra)


def _parse_history_message(
    item: Any,
    thread_wa_id: str | None,
    business_wa_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> ParsedEvent:
    if not isinstance(item, dict):
        return _invalid(item, "history_not_object")
    message_id = _str(item.get("id"))
    occurred_at = parse_timestamp(item.get("timestamp"))
    if message_id is None or occurred_at is None or thread_wa_id is None:
        return _invalid(item, "history_incomplete")
    info = HistoryInfo(
        id=message_id,
        thread_wa_id=thread_wa_id,
        from_wa_id=_str(item.get("from"), 20),
        occurred_at=occurred_at,
        type=_str(item.get("type"), 32) or "unknown",
        text=_message_text(item),
        button_text=_str(_dict(item.get("button")).get("text"), 256),
        to_wa_id=_str(item.get("to"), 20),
        business_wa_id=business_wa_id,
        history_status=_history_status(item),
        media=media_ref(item),
    )
    data = {"message": item, "thread_wa_id": thread_wa_id, "business_wa_id": business_wa_id, **(extra or {})}
    return ParsedEvent(WaEventKind.HISTORY, f"hi:{message_id}", data, message_id, occurred_at, info)


def _history_status(item: dict[str, Any]) -> str | None:
    status = _str(_dict(item.get("history_context")).get("status"), 32)
    return status if status in HISTORY_STATUS_VALUES else None
