"""Envio único autorizado (homologação): UMA mensagem, para UM destinatário, com autorização de uso único.

Existe para o teste controlado do número real: um template aprovado para o WhatsApp pessoal do Victor, sem
abrir a trava T11 para workers, campanhas ou outros destinatários.

  python -m scripts.single_send authorize --template T --lang pt_BR [--minutes 30]
  python -m scripts.single_send authorize --text "MENSAGEM" --reply-to-event 906 [--minutes 30]
  python -m scripts.single_send send --authorization ID --template T --lang pt_BR [--param ...]
  python -m scripts.single_send send --authorization ID --text "MENSAGEM"
  python -m scripts.single_send show
  python -m scripts.single_send revoke --authorization ID

Regras (todas no banco, nenhuma em memória):
- `authorize` NÃO envia nada e roda com a T11 fechada. Grava em system_status (`single_send:<id>`) só o HMAC
  do número (chave: JWT_SECRET) e os 4 últimos dígitos, o template, o idioma, o provedor e o prazo (1 a 60
  min). Uma autorização ativa por vez. O número é digitado no prompt, sem eco, duas vezes (nunca na linha de
  comando nem no histórico do shell).
- `send` exige a T11 aberta SÓ no processo dele (WA_REAL_SEND_ENABLED=true no `docker compose run`; os
  serviços `api` e `worker` seguem com false fixo no compose) E a autorização válida. O número é digitado de
  novo e precisa bater com o HMAC; template, idioma e provedor também. Divergência não gasta a autorização.
- A autorização é CONSUMIDA com commit ANTES do POST (como o locked_at do sender: prova autorização, nunca
  envio). Qualquer desfecho (aceita, recusada, desconhecida, erro antes do POST) a encerra. Desconhecida
  NUNCA é repetida: um novo envio exige uma nova autorização.
- Toda ação vai para audit_logs, sem o número.

Texto livre (`--text`, resposta na janela de atendimento de 24 h):
- A autorização fica presa ao REMETENTE de uma mensagem recebida (`--reply-to-event <webhook_events.id>`, já
  processada) e ao SHA-256 do texto exato. O número digitado precisa ser o desse remetente (variantes BR).
- A janela (conversations.window_expires_at), a supressão e o opt-out são conferidos na autorização e de novo
  antes de gastá-la. Janela fechada não gasta a autorização. O prazo da autorização nunca passa do fim
  da janela.
- O destino do POST é o wa_id do remetente. Aceita → a mensagem de saída entra na conversa (messages, status
  pending); os status chegam pelos webhooks e aparecem no `show`, lidos de webhook_events sem processá-los.
"""

import argparse
import asyncio
import getpass
import hashlib
import hmac
import sys
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import create_engine, create_sessionmaker
from app.models import Contact, Conversation, Message, SystemStatus, WaEvent
from app.models.enums import (
    MessageDirection,
    MessageOrigin,
    MessageStatus,
    MessageType,
    TemplateCategory,
    WaEventKind,
)
from app.providers.types import ProviderRequestError, SendOutcome, SendResult
from app.services.audit import log_action
from app.services.contacts import is_suppressed
from app.services.conversations import upsert_conversation
from app.services.phone import InvalidPhone, canonical_br, normalize_phone
from scripts import send_test

KEY_PREFIX = "single_send:"
ENTITY = "single_send"
MAX_MINUTES = 60
CONFIRMATION = "AUTORIZO UM ENVIO"
TEXT_MAX = 4096

ReadSecret = Callable[[str], str]
SendFn = Callable[[Settings, argparse.Namespace], Awaitable[SendResult]]


class Refused(Exception):
    """Recusa com mensagem em português para o operador. Nada foi enviado."""


def recipient_digest(settings: Settings, digits: str) -> str:
    """HMAC do número: confere o destinatário sem guardá-lo (telefone tem pouca entropia para hash puro)."""
    key = settings.jwt_secret.get_secret_value().encode()
    return hmac.new(key, f"single_send:{digits}".encode(), hashlib.sha256).hexdigest()


def read_recipient(read_secret: ReadSecret) -> str:
    raw = read_secret("Número de destino (só nesta máquina, sem eco): ")
    try:
        return normalize_phone(raw).digits
    except InvalidPhone as exc:
        raise Refused(f"número inválido: {exc}") from exc


def _now() -> datetime:
    return datetime.now(UTC)


async def _active(session: AsyncSession) -> list[SystemStatus]:
    rows = await session.scalars(
        select(SystemStatus).where(
            SystemStatus.key.startswith(KEY_PREFIX),
            SystemStatus.value["state"].astext == "authorized",
        )
    )
    return [row for row in rows if datetime.fromisoformat(row.value["expires_at"]) > _now()]


def text_digest(body: str) -> str:
    return hashlib.sha256(body.encode()).hexdigest()


async def _reply_target(session: AsyncSession, event_id: int) -> tuple[Contact, Conversation]:
    """Remetente da ÚNICA mensagem recebida do webhook_events informado (já processado) e a conversa dele."""
    rows = (
        await session.execute(
            select(Message.contact_id)
            .join(WaEvent, Message.wa_event_id == WaEvent.id)
            .where(
                WaEvent.webhook_event_id == event_id,
                WaEvent.kind == WaEventKind.INBOUND,
                Message.direction == MessageDirection.IN,
            )
        )
    ).all()
    if len(rows) != 1:
        raise Refused(f"o evento {event_id} não tem exatamente 1 mensagem recebida processada ({len(rows)})")
    contact_id = rows[0].contact_id
    conversation = await session.scalar(select(Conversation).where(Conversation.contact_id == contact_id))
    contact = await session.get(Contact, contact_id)
    if contact is None or conversation is None:
        raise Refused(f"contato ou conversa do evento {event_id} não encontrados")
    return contact, conversation


async def _check_reply(
    session: AsyncSession, contact: Contact, conversation: Conversation, digits: str
) -> None:
    """Número = remetente; janela aberta; sem supressão nem opt-out. Recusa não gasta a autorização."""
    known = {canonical_br(v) for v in (contact.wa_id, contact.phone_e164.lstrip("+")) if v}
    if canonical_br(digits) not in known:
        raise Refused("o número digitado não é o remetente da mensagem respondida")
    if conversation.window_expires_at is None or conversation.window_expires_at <= _now():
        raise Refused("janela de atendimento de 24 h fechada: texto livre não sai (só template aprovado)")
    if contact.opted_out_at is not None or await is_suppressed(session, contact.phone_e164):
        raise Refused("contato suprimido ou descadastrado: nada é enviado")


async def authorize(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    *,
    template: str | None,
    language: str | None,
    minutes: int,
    read_secret: ReadSecret,
    confirm: Callable[[str], str],
    body: str | None = None,
    reply_to_event: int | None = None,
) -> str:
    if not 1 <= minutes <= MAX_MINUTES:
        raise Refused(f"prazo entre 1 e {MAX_MINUTES} minutos")
    is_text = body is not None
    if is_text:
        if template is not None or language is not None or reply_to_event is None:
            raise Refused("texto livre exige --reply-to-event e não aceita --template/--lang")
        if not body or not body.strip() or len(body) > TEXT_MAX:
            raise Refused(f"texto vazio ou maior que {TEXT_MAX} caracteres")
    elif not template or not language:
        raise Refused("informe --template e --lang, ou --text com --reply-to-event")
    digits = read_recipient(read_secret)
    if read_recipient(read_secret) != digits:
        raise Refused("os dois números digitados não conferem")
    async with sessionmaker() as session:
        target = await _reply_target(session, reply_to_event) if reply_to_event is not None else None
        if target is not None:
            await _check_reply(session, *target, digits)
    what = (
        f"o TEXTO abaixo ({len(body or '')} caracteres), em resposta ao evento {reply_to_event},"
        if is_text
        else f"o template {template!r} ({language})"
    )
    preview = f"\n---\n{body}\n---\n" if is_text else " "
    phrase = confirm(
        f"Autorizar UM envio de {what} para o número final {digits[-4:]}, válido por até {minutes} min?"
        f"{preview}Digite {CONFIRMATION!r}: "
    )
    if phrase.strip() != CONFIRMATION:
        raise Refused("confirmação não digitada: nada foi autorizado")
    authorization = uuid.uuid4().hex[:12]
    async with sessionmaker() as session, session.begin():
        # Uma autorização ativa por vez: trava a fileira lógica com um advisory lock da transação.
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('single_send'))"))
        if await _active(session):
            raise Refused("já existe uma autorização ativa: use-a, espere vencer ou revogue (revoke)")
        expires_at = _now() + timedelta(minutes=minutes)
        value: dict[str, Any] = {
            "state": "authorized",
            "kind": "text" if is_text else "template",
            "recipient_hmac": recipient_digest(settings, digits),
            "recipient_last4": digits[-4:],
            "template": template,
            "language": language,
            "provider": settings.wa_provider,
            "authorized_at": _now().isoformat(),
        }
        if target is not None and body is not None:
            contact, conversation = target
            assert conversation.window_expires_at is not None  # conferido em _check_reply
            # O prazo nunca passa do fim da janela de atendimento.
            expires_at = min(expires_at, conversation.window_expires_at)
            value |= {
                "text_sha256": text_digest(body),
                "text_length": len(body),
                "reply_to_event": reply_to_event,
                "contact_id": contact.id,
                "window_expires_at": conversation.window_expires_at.isoformat(),
            }
        value["expires_at"] = expires_at.isoformat()
        session.add(SystemStatus(key=f"{KEY_PREFIX}{authorization}", value=value))
        audit_keys: tuple[str, ...] = (
            "kind",
            "recipient_last4",
            "template",
            "language",
            "provider",
            "expires_at",
        )
        audit_keys += ("text_sha256", "text_length", "reply_to_event") if is_text else ()
        await log_action(
            session, None, "single_send.authorized", ENTITY, authorization, {k: value[k] for k in audit_keys}
        )
    return authorization


_CONSUME = text(
    """
    UPDATE system_status
       SET value = value || jsonb_build_object('state', 'consumed', 'consumed_at', clock_timestamp()),
           updated_at = clock_timestamp()
     WHERE key = :key
       AND value->>'state' = 'authorized'
       AND (value->>'expires_at')::timestamptz > clock_timestamp()
       AND value->>'recipient_hmac' = :digest
       AND coalesce(value->>'kind', 'template') = :kind
       AND coalesce(value->>'template', '') = :template
       AND coalesce(value->>'language', '') = :language
       AND coalesce(value->>'text_sha256', '') = :text_sha256
       AND value->>'provider' = :provider
    RETURNING key
    """
)


async def _why_refused(session: AsyncSession, key: str, digest: str, provider: str) -> str:
    row = await session.get(SystemStatus, key)
    if row is None:
        return "autorização inexistente"
    value = row.value
    if value.get("state") != "authorized":
        return f"autorização já encerrada (estado {value.get('state')}): peça uma nova"
    if datetime.fromisoformat(value["expires_at"]) <= _now():
        return "autorização vencida: peça uma nova"
    if not hmac.compare_digest(value.get("recipient_hmac", ""), digest):
        return "o número digitado não é o autorizado (a autorização continua válida)"
    if value.get("provider") != provider:
        return f"autorização dada para o provedor {value.get('provider')}, não para {provider}"
    return "template, idioma ou texto diferente do autorizado (a autorização continua válida)"


async def _finish(
    sessionmaker: async_sessionmaker[AsyncSession],
    key: str,
    authorization: str,
    state: str,
    extra: dict[str, Any],
    outbound: Message | None = None,
) -> None:
    async with sessionmaker() as session, session.begin():
        row = await session.get(SystemStatus, key, with_for_update=True)
        if row is None:  # consumida neste mesmo processo: só some se alguém apagar a linha à mão
            raise Refused(f"autorização {authorization} sumiu do banco depois de consumida")
        row.value = {**row.value, "state": state, "finished_at": _now().isoformat(), **extra}
        if outbound is not None:
            # Texto aceito: a resposta entra na conversa; os status (sent/delivered/read) chegam pelo webhook.
            outbound.conversation_id = await upsert_conversation(
                session, outbound.contact_id, last_message_at=outbound.wa_timestamp
            )
            session.add(outbound)
        await log_action(session, None, f"single_send.{state}", ENTITY, authorization, extra)


async def send(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    args: argparse.Namespace,
    *,
    read_secret: ReadSecret,
    send_fn: SendFn = send_test.run,
) -> SendResult:
    if not settings.real_send_allowed:
        raise Refused(
            "T11 fechada neste processo (WA_REAL_SEND_ENABLED=false): nada foi enviado. "
            "Use infra/homolog/homolog.sh single-send, que abre a trava só neste contêiner."
        )
    body: str | None = getattr(args, "text", None)
    if body is None and (not args.template or not args.lang):
        raise Refused("informe --template e --lang, ou --text")
    if body is not None and (args.template or args.lang):
        raise Refused("--text não aceita --template/--lang")
    digits = read_recipient(read_secret)
    digest = recipient_digest(settings, digits)
    key = f"{KEY_PREFIX}{args.authorization}"
    reason = ""
    contact: Contact | None = None
    async with sessionmaker() as session, session.begin():
        if body is not None:
            row = await session.get(SystemStatus, key, with_for_update=True)
            if row is not None and row.value.get("kind") == "text" and row.value.get("state") == "authorized":
                # Janela, remetente e supressão de novo, ANTES de gastar: recusa aqui não consome.
                try:
                    contact, conversation = await _reply_target(session, int(row.value["reply_to_event"]))
                    await _check_reply(session, contact, conversation, digits)
                except Refused as exc:
                    reason = str(exc)
        consumed = None
        if not reason:
            consumed = await session.scalar(
                _CONSUME,
                {
                    "key": key,
                    "digest": digest,
                    "kind": "text" if body is not None else "template",
                    "template": args.template or "",
                    "language": args.lang or "",
                    "text_sha256": text_digest(body) if body is not None else "",
                    "provider": settings.wa_provider,
                },
            )
            if consumed is None:
                reason = await _why_refused(session, key, digest, settings.wa_provider)
        if consumed is None:
            await log_action(
                session, None, "single_send.refused", ENTITY, args.authorization, {"reason": reason}
            )
    if consumed is None:
        raise Refused(reason)
    # A partir daqui a autorização está gasta (commit feito): qualquer desfecho a encerra.
    request = argparse.Namespace(
        # Texto: o wa_id do remetente (como chegou no webhook); template: o número digitado.
        to=(contact.wa_id or digits) if contact is not None else digits,
        recipient=None,
        template=args.template,
        lang=args.lang,
        category=args.category,
        param=list(args.param),
        named_param=[],
        header_text=None,
        header_image=None,
        header_video=None,
        header_document=None,
        button_payload=[],
        callback=f"single_send:{args.authorization}",
        text=body,
    )
    try:
        result = await send_fn(settings, request)
    except (send_test.UsageError, ProviderRequestError) as exc:
        await _finish(sessionmaker, key, args.authorization, "not_sent", {"error": type(exc).__name__})
        raise Refused(f"erro antes do envio ({exc}); a autorização foi encerrada") from exc
    state = {SendOutcome.ACCEPTED: "sent", SendOutcome.UNKNOWN: "unknown"}.get(result.outcome, "rejected")
    extra: dict[str, Any] = {"outcome": result.outcome.value, "endpoint": result.endpoint_used.value}
    if result.wamid:
        extra["wamid"] = result.wamid
    if result.error is not None:
        extra["error_kind"] = result.error.kind.value
        extra["error_code"] = result.error.code
    outbound = None
    if body is not None and contact is not None and result.outcome is SendOutcome.ACCEPTED and result.wamid:
        outbound = Message(
            wamid=result.wamid,
            contact_id=contact.id,
            direction=MessageDirection.OUT,
            origin=MessageOrigin.API,
            type=MessageType.TEXT,
            body=body,
            status=MessageStatus.PENDING,
            status_updated_at=_now(),
            wa_timestamp=_now(),
        )
    await _finish(sessionmaker, key, args.authorization, state, extra, outbound)
    return result


async def revoke(sessionmaker: async_sessionmaker[AsyncSession], authorization: str) -> None:
    key = f"{KEY_PREFIX}{authorization}"
    async with sessionmaker() as session, session.begin():
        row = await session.get(SystemStatus, key, with_for_update=True)
        if row is None or row.value.get("state") != "authorized":
            raise Refused("nenhuma autorização ativa com esse id")
        row.value = {**row.value, "state": "revoked", "finished_at": _now().isoformat()}
        await log_action(session, None, "single_send.revoked", ENTITY, authorization, {})


async def show(sessionmaker: async_sessionmaker[AsyncSession]) -> list[tuple[str, dict[str, Any]]]:
    async with sessionmaker() as session:
        rows = await session.scalars(
            select(SystemStatus)
            .where(SystemStatus.key.startswith(KEY_PREFIX))
            .order_by(SystemStatus.updated_at)
        )
        out = []
        for row in rows:
            value = {k: v for k, v in row.value.items() if k != "recipient_hmac"}
            if value.get("wamid"):
                value["statuses_webhook"] = await _webhook_statuses(session, value["wamid"])
            out.append((row.key.removeprefix(KEY_PREFIX), value))
        return out


_STATUSES = text(
    """
    SELECT s->>'status' AS status, count(*) AS n
      FROM webhook_events e,
           jsonb_array_elements(e.payload->'entry') en,
           jsonb_array_elements(en->'changes') c,
           jsonb_array_elements(coalesce(c->'value'->'statuses', '[]'::jsonb)) s
     WHERE s->>'id' = :wamid
     GROUP BY 1
    """
)


async def _webhook_statuses(session: AsyncSession, wamid: str) -> dict[str, int]:
    """Status do wamid lidos dos webhooks gravados (só leitura: nada é processado)."""
    return {r.status: int(r.n) for r in (await session.execute(_STATUSES, {"wamid": wamid})).all()}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Envio único autorizado (homologação).")
    sub = parser.add_subparsers(dest="command", required=True)
    auth = sub.add_parser("authorize", help="autoriza UM envio (não envia nada)")
    what = auth.add_mutually_exclusive_group(required=True)
    what.add_argument("--template")
    what.add_argument("--text", help="texto livre exato (janela de 24 h); exige --reply-to-event")
    auth.add_argument("--lang")
    auth.add_argument("--reply-to-event", type=int, help="webhook_events.id da mensagem recebida respondida")
    auth.add_argument("--minutes", type=int, default=30)
    snd = sub.add_parser("send", help="faz o envio autorizado (exige a T11 aberta só neste processo)")
    snd.add_argument("--authorization", required=True)
    what = snd.add_mutually_exclusive_group(required=True)
    what.add_argument("--template")
    what.add_argument("--text", help="o MESMO texto autorizado")
    snd.add_argument("--lang")
    snd.add_argument("--category", choices=[c.value for c in TemplateCategory])
    snd.add_argument("--param", action="append", default=[])
    rev = sub.add_parser("revoke", help="revoga a autorização ativa")
    rev.add_argument("--authorization", required=True)
    sub.add_parser("show", help="lista as autorizações (sem o número)")
    return parser.parse_args(argv)


async def _main(settings: Settings, args: argparse.Namespace) -> int:
    engine = create_engine(settings.database_url.get_secret_value())
    sessionmaker = create_sessionmaker(engine)
    try:
        if args.command == "authorize":
            authorization = await authorize(
                settings,
                sessionmaker,
                template=args.template,
                language=args.lang,
                minutes=args.minutes,
                read_secret=getpass.getpass,
                confirm=input,
                body=args.text,
                reply_to_event=args.reply_to_event,
            )
            print(f"Autorização {authorization} criada. Nada foi enviado.")
            return 0
        if args.command == "send":
            result = await send(settings, sessionmaker, args, read_secret=getpass.getpass)
            print(f"Desfecho: {result.outcome.value} wamid={result.wamid or '-'} (autorização encerrada)")
            if result.outcome is SendOutcome.UNKNOWN:
                print("DESCONHECIDO: não dá para saber se foi aceita. NÃO repita; confira o webhook.")
            return 0 if result.outcome is SendOutcome.ACCEPTED else 1
        if args.command == "revoke":
            await revoke(sessionmaker, args.authorization)
            print(f"Autorização {args.authorization} revogada.")
            return 0
        for authorization, value in await show(sessionmaker):
            print(authorization, value)
        return 0
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return asyncio.run(_main(get_settings(), args))
    except ValidationError as exc:
        print(f"Configuração inválida:\n{send_test._validation_messages(exc)}", file=sys.stderr)
        return 2
    except Refused as exc:
        print(f"RECUSADO: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
