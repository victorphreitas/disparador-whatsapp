"""Campanha restrita da homologação: UMA campanha, só para os números da allowlist, no máximo 3 POSTs.

Fluxo (docs/HOMOLOGACAO_LOCAL.md §6.2):
1. A campanha é criada, validada e iniciada pela interface. Com a T11 fechada, nada sai: o worker permanente
   não reivindica nenhuma linha.
2. `check --campaign ID`: relatório só de leitura (dry-run). Destinatários, consentimento, template, outras
   campanhas executáveis e T11 deste processo.
3. `authorize --campaign ID`: com a T11 fechada. O operador digita cada número duas vezes, sem eco, e
   confirma. O banco guarda só o HMAC dos números (chave JWT_SECRET), os finais, o teto e o corte de eventos.
4. `run --campaign ID`: num contêiner descartável com a T11 aberta SÓ nele. Consome a autorização com commit
   antes de qualquer POST, envia só as linhas desta campanha cujos contatos estão na allowlist e conta cada
   POST no Postgres, na própria porta do sender e na mesma transação do locked_at. O teto nunca passa de 3.
5. `events --campaign ID`: processa só eventos NOVOS (id acima do corte da autorização), do campo `messages`,
   em que todo evento lógico é de um número da allowlist: mensagens recebidas (opt-out incluso) e status.
   Histórico, smb_app_state_sync, ecos, eventos antigos e outros clientes ficam pendentes, sem toque.

O que não muda: a idempotência (único por campanha e contato), 'unknown' nunca reenviado, opt-in, supressão e
template conferidos de novo na porta antes de cada POST. Descadastro recebido vira supressão global.

Saída: só ids, finais de 4 dígitos, contagens e estados. Nunca telefone inteiro, nome ou texto.
"""

import argparse
import asyncio
import getpass
import hashlib
import hmac
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import ColumnElement, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.db import create_engine, create_sessionmaker
from app.models import Campaign, CampaignRecipient, Contact, SystemStatus, Template, WebhookEvent
from app.models.enums import QUEUE_STATUSES, CampaignStatus, OptInStatus, RecipientStatus, WaEventKind
from app.providers.base import WhatsAppProvider, new_http_client
from app.providers.factory import get_provider
from app.services.audit import log_action
from app.services.contacts import is_suppressed
from app.services.history_canonical import has_meta_history, is_partner_history
from app.services.phone import InvalidPhone, canonical_br, mask_phone, normalize_phone
from app.services.templates import template_issues
from app.webhooks.parser import InboundInfo, InvalidEnvelope, StatusInfo, parse
from app.webhooks.processor import EventProcessor, pending_filter
from app.workers.sender import Claimed, Sender, _Skip
from app.workers.window import is_open
from scripts import send_test

KEY_PREFIX = "restricted_campaign:"
ENTITY = "restricted_campaign"
MAX_SENDS = 3  # teto absoluto, no código: nenhuma autorização passa disso
MAX_MINUTES = 120
EVENTS_VALID_HOURS = 72  # por quanto tempo depois da autorização o `events` aceita processar
CONFIRMATION = "AUTORIZO A CAMPANHA RESTRITA"
EXECUTABLE = (CampaignStatus.SCHEDULED, CampaignStatus.RUNNING, CampaignStatus.PAUSED)
LIVE_EXCLUDED = (RecipientStatus.SKIPPED, RecipientStatus.CANCELLED)
OUT_OF_SCOPE_TITLE = "Fora da allowlist da campanha restrita: nada foi enviado"

ReadSecret = Callable[[str], str]
Confirm = Callable[[str], str]


class Refused(Exception):
    """Recusa com mensagem em português para o operador. Nada foi enviado."""


def _now() -> datetime:
    return datetime.now(UTC)


def key_of(campaign_id: int) -> str:
    return f"{KEY_PREFIX}{campaign_id}"


def number_digest(settings: Settings, digits: str) -> str:
    """HMAC da forma canônica BR (com o 9º dígito): o wa_id sem o 9º dígito casa com o mesmo número."""
    key = settings.jwt_secret.get_secret_value().encode()
    return hmac.new(key, f"{ENTITY}:{canonical_br(digits)}".encode(), hashlib.sha256).hexdigest()


def contact_digests(settings: Settings, contact: Contact) -> set[str]:
    found = set()
    for raw in (contact.phone_e164, contact.wa_id):
        if raw:
            try:
                found.add(number_digest(settings, normalize_phone(raw).digits))
            except InvalidPhone:
                continue
    return found


def wa_digest(settings: Settings, wa_id: str | None) -> str | None:
    if not wa_id or not wa_id.isdigit():
        return None
    return number_digest(settings, wa_id)


def read_number(read_secret: ReadSecret, index: int) -> str:
    first = read_secret(f"Número {index} (só nesta máquina, sem eco): ")
    again = read_secret(f"Número {index} de novo: ")
    try:
        digits, check = normalize_phone(first).digits, normalize_phone(again).digits
    except InvalidPhone as exc:
        raise Refused(f"número {index} inválido: {exc}") from exc
    if canonical_br(digits) != canonical_br(check):
        raise Refused(f"o número {index} digitado duas vezes não confere")
    return digits


# ---------------- leitura da campanha (check, authorize e run usam a mesma) ----------------


@dataclass
class Row:
    recipient: CampaignRecipient
    contact: Contact | None
    template: Template | None
    suppressed: bool
    problems: list[str] = field(default_factory=list)

    @property
    def last4(self) -> str:
        return mask_phone(self.contact.phone_e164)[-4:] if self.contact else "????"


@dataclass
class Snapshot:
    campaign: Campaign
    rows: list[Row]  # só as linhas vivas (fora skipped/cancelled)
    skipped: int
    others: list[tuple[int, str]]  # outras campanhas executáveis (id, status)
    problems: list[str]


async def snapshot(session: AsyncSession, settings: Settings, campaign_id: int) -> Snapshot:
    campaign = await session.get(Campaign, campaign_id, populate_existing=True)
    if campaign is None:
        raise Refused(f"campanha {campaign_id} não existe")
    recipients = list(
        await session.scalars(
            select(CampaignRecipient)
            .where(CampaignRecipient.campaign_id == campaign_id)
            .order_by(CampaignRecipient.id)
            .execution_options(populate_existing=True)
        )
    )
    live = [r for r in recipients if r.status not in LIVE_EXCLUDED]
    rows: list[Row] = []
    for recipient in live:
        contact = await session.get(Contact, recipient.contact_id) if recipient.contact_id else None
        template = await session.get(Template, recipient.template_id) if recipient.template_id else None
        suppressed = await is_suppressed(session, contact.phone_e164) if contact else False
        row = Row(recipient, contact, template, suppressed)
        if contact is None or template is None:
            row.problems.append("linha sem contato ou template")
        else:
            if contact.opt_in_status is not OptInStatus.OPTED_IN or not contact.opt_in_at:
                row.problems.append("sem opt-in registrado com data")
            if contact.opted_out_at is not None or suppressed:
                row.problems.append("contato descadastrado ou suprimido")
            row.problems.extend(template_issues(template))
        rows.append(row)
    others = [
        (c.id, c.status.value)
        for c in await session.scalars(
            select(Campaign).where(Campaign.id != campaign_id, Campaign.status.in_(EXECUTABLE))
        )
    ]
    problems: list[str] = []
    if campaign.wa_provider != settings.wa_provider:
        problems.append(f"campanha do provedor {campaign.wa_provider}, config usa {settings.wa_provider}")
    if campaign.status is not CampaignStatus.RUNNING:
        problems.append(f"campanha em '{campaign.status.value}': inicie pela interface antes (T11 fechada)")
    if not 1 <= len(rows) <= MAX_SENDS:
        problems.append(f"{len(rows)} destinatário(s) válido(s): o teste aceita de 1 a {MAX_SENDS}")
    if others:
        problems.append(f"outras campanhas executáveis: {others}")
    return Snapshot(campaign, rows, len(recipients) - len(live), others, problems)


def report(snap: Snapshot, settings: Settings, record: dict[str, Any] | None) -> list[str]:
    c = snap.campaign
    t11_open = settings.real_send_allowed and settings.sends_real_messages
    lines = [
        f"campanha {c.id} status={c.status.value} provedor={c.wa_provider} "
        f"válidas={len(snap.rows)} puladas={snap.skipped}",
        f"T11 neste processo: {'ABERTA' if t11_open else 'fechada'}",
    ]
    for row in snap.rows:
        contact, template = row.contact, row.template
        lines.append(
            f"  linha {row.recipient.id} final {row.last4} status={row.recipient.status.value} "
            f"tentativas={row.recipient.attempts} template={template.name if template else '-'}"
            f"({template.status.value if template else '-'}) "
            f"opt_in={contact.opt_in_status.value if contact else '-'} "
            f"origem={(contact.opt_in_source or '-') if contact else '-'} "
            f"em={contact.opt_in_at.date().isoformat() if contact and contact.opt_in_at else '-'} "
            f"problemas={row.problems or 'nenhum'}"
        )
    lines.append(f"outras campanhas executáveis: {snap.others or 'nenhuma'}")
    if record:
        lines.append(
            f"autorização: estado={record['state']} finais={record['allowlist_last4']} "
            f"envios={record['sends_used']}/{record['max_sends']} expira={record['expires_at']}"
        )
    problems = snap.problems + [p for r in snap.rows for p in r.problems]
    lines.append(f"NÃO PRONTA: {problems}" if problems else "PRONTA para autorizar")
    return lines


async def _record(session: AsyncSession, campaign_id: int, *, lock: bool = False) -> SystemStatus | None:
    query = select(SystemStatus).where(SystemStatus.key == key_of(campaign_id))
    if lock:
        query = query.with_for_update()
    return await session.scalar(query.execution_options(populate_existing=True))


async def _active_elsewhere(session: AsyncSession, campaign_id: int) -> list[str]:
    rows = await session.scalars(
        select(SystemStatus).where(
            SystemStatus.key.startswith(KEY_PREFIX),
            SystemStatus.key != key_of(campaign_id),
            SystemStatus.value["state"].astext.in_(("authorized", "running")),
        )
    )
    return [r.key for r in rows if datetime.fromisoformat(r.value["expires_at"]) > _now()]


def _ensure_ready(snap: Snapshot) -> None:
    problems = snap.problems + [f"final {r.last4}: {p}" for r in snap.rows for p in r.problems]
    if problems:
        raise Refused("; ".join(problems))


def _match(settings: Settings, snap: Snapshot, allowlist: set[str]) -> None:
    """Cada linha viva casa com exatamente um número autorizado, e cada número com exatamente uma linha."""
    used: set[str] = set()
    for row in snap.rows:
        assert row.contact is not None
        hits = contact_digests(settings, row.contact) & allowlist
        if len(hits) != 1:
            raise Refused(f"o destinatário de final {row.last4} não está entre os números autorizados")
        used |= hits
    if used != allowlist:
        raise Refused("há número autorizado sem destinatário correspondente na campanha")


# ---------------- comandos ----------------


async def check(
    settings: Settings, sessionmaker: async_sessionmaker[AsyncSession], campaign_id: int
) -> list[str]:
    """Dry-run: só leitura. Nada é gravado."""
    async with sessionmaker() as session:
        snap = await snapshot(session, settings, campaign_id)
        record = await _record(session, campaign_id)
        return report(snap, settings, record.value if record else None)


async def authorize(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    campaign_id: int,
    *,
    minutes: int,
    read_secret: ReadSecret,
    confirm: Confirm,
) -> dict[str, Any]:
    if not 1 <= minutes <= MAX_MINUTES:
        raise Refused(f"--minutes entre 1 e {MAX_MINUTES}")
    async with sessionmaker() as session:
        snap = await snapshot(session, settings, campaign_id)
        _ensure_ready(snap)
        if any(r.recipient.status is not RecipientStatus.QUEUED or r.recipient.locked_at for r in snap.rows):
            raise Refused(
                "há linha que já saiu da fila (envio já tentado): a campanha restrita é de uso único"
            )
        if elsewhere := await _active_elsewhere(session, campaign_id):
            raise Refused(f"outra campanha restrita está autorizada: {elsewhere}")
        existing = await _record(session, campaign_id)
        if existing is not None:
            raise Refused(f"esta campanha já teve autorização restrita (estado {existing.value['state']})")
    for line in report(snap, settings, None):
        print(line)
    numbers = [read_number(read_secret, i) for i in range(1, len(snap.rows) + 1)]
    allowlist = {number_digest(settings, d) for d in numbers}
    if len(allowlist) != len(numbers):
        raise Refused("os números autorizados precisam ser diferentes entre si")
    _match(settings, snap, allowlist)
    finals = sorted(d[-4:] for d in numbers)
    prompt = (
        f"Campanha {campaign_id}: no máximo {len(numbers)} envio(s) real(is), só para os finais {finals}. "
        f"Digite {CONFIRMATION}: "
    )
    if confirm(prompt).strip() != CONFIRMATION:
        raise Refused("confirmação não digitada: nada foi autorizado")
    now = _now()
    async with sessionmaker() as session, session.begin():
        cutoff = int(await session.scalar(select(func.coalesce(func.max(WebhookEvent.id), 0))) or 0)
        value: dict[str, Any] = {
            "state": "authorized",
            "campaign_id": campaign_id,
            "provider": settings.wa_provider,
            "allowlist": sorted(allowlist),
            "allowlist_last4": finals,
            "max_sends": min(len(numbers), MAX_SENDS),
            "sends_used": 0,
            "authorized_at": now.isoformat(),
            "expires_at": (now + timedelta(minutes=minutes)).isoformat(),
            "event_cutoff_id": cutoff,
        }
        session.add(SystemStatus(key=key_of(campaign_id), value=value))
        audit = {k: value[k] for k in ("allowlist_last4", "max_sends", "expires_at", "event_cutoff_id")}
        await log_action(session, None, f"{ENTITY}.authorized", ENTITY, campaign_id, audit)
    return value


class RestrictedSender(Sender):
    """Sender do executor descartável: uma campanha, só a allowlist, POSTs contados na porta."""

    def __init__(self, *args: Any, campaign_id: int, allowlist: set[str], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._campaign_id = campaign_id
        self._allowlist = allowlist

    def _campaign_scope(self) -> ColumnElement[bool]:
        return Campaign.id == self._campaign_id

    def _recipient_scope(self) -> ColumnElement[bool]:
        return CampaignRecipient.campaign_id == self._campaign_id

    async def _scope_refusal(
        self,
        session: AsyncSession,
        row: Claimed,
        campaign: Campaign,
        recipient: CampaignRecipient,
        contact: Contact,
    ) -> _Skip | None:
        if campaign.id != self._campaign_id:
            return self._skip_release(row)
        if not contact_digests(self._settings, contact) & self._allowlist:
            # Nunca deveria acontecer (a autorização confere 1:1), mas a porta não confia: a linha é pulada.
            return self._skip_out_of_scope(row)
        return None

    def _skip_release(self, row: Claimed) -> _Skip:
        async def release() -> None:
            await self._release_many([row], reason="fora da campanha restrita")

        return release

    def _skip_out_of_scope(self, row: Claimed) -> _Skip:
        async def skip() -> None:
            await self._finish(row, RecipientStatus.SKIPPED, title=OUT_OF_SCOPE_TITLE, before_post=True)

        return skip

    async def _take_post_budget(self, session: AsyncSession, campaign: Campaign) -> bool:
        taken = await session.execute(_TAKE_BUDGET, {"key": key_of(self._campaign_id), "max": MAX_SENDS})
        return taken.first() is not None


# Teto persistente: só conta com a autorização em 'running', abaixo do teto dela e do teto absoluto do código.
_TAKE_BUDGET = text(
    """
    UPDATE system_status
       SET value = jsonb_set(value, '{sends_used}', to_jsonb((value->>'sends_used')::int + 1)),
           updated_at = now()
     WHERE key = :key
       AND value->>'state' = 'running'
       AND (value->>'sends_used')::int < (value->>'max_sends')::int
       AND (value->>'max_sends')::int <= :max
     RETURNING key
    """
)


async def _start(
    settings: Settings, sessionmaker: async_sessionmaker[AsyncSession], campaign_id: int
) -> set[str]:
    """Confere tudo de novo e consome a autorização (commit) antes de qualquer POST."""
    now = _now()
    async with sessionmaker() as session, session.begin():
        record = await _record(session, campaign_id, lock=True)
        if record is None or record.value.get("state") != "authorized":
            raise Refused("não há autorização restrita pendente para esta campanha")
        value = dict(record.value)
        if datetime.fromisoformat(value["expires_at"]) <= now:
            raise Refused("a autorização restrita venceu: autorize de novo")
        if value["provider"] != settings.wa_provider:
            raise Refused("o provedor mudou desde a autorização")
        snap = await snapshot(session, settings, campaign_id)
        _ensure_ready(snap)
        allowlist = set(value["allowlist"])
        _match(settings, snap, allowlist)
        if len(snap.rows) > int(value["max_sends"]):
            raise Refused("a campanha tem mais destinatários do que o autorizado")
        if elsewhere := await _active_elsewhere(session, campaign_id):
            raise Refused(f"outra campanha restrita está autorizada: {elsewhere}")
        value |= {"state": "running", "started_at": now.isoformat()}
        record.value = value
        await log_action(session, None, f"{ENTITY}.started", ENTITY, campaign_id, {"max": value["max_sends"]})
    return allowlist


async def _remaining(
    sessionmaker: async_sessionmaker[AsyncSession], campaign_id: int, now: datetime
) -> tuple[int, int]:
    """(prontas agora, em retentativa futura) desta campanha."""
    async with sessionmaker() as session:
        rows = (
            await session.execute(
                select(CampaignRecipient.status, CampaignRecipient.next_attempt_at).where(
                    CampaignRecipient.campaign_id == campaign_id,
                    CampaignRecipient.status.in_((*QUEUE_STATUSES, RecipientStatus.SENDING)),
                )
            )
        ).all()
    ready = sum(1 for s, at in rows if s is RecipientStatus.SENDING or (at is not None and at <= now))
    return ready, len(rows) - ready


async def run(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    provider: WhatsAppProvider,
    campaign_id: int,
    *,
    max_minutes: int = 10,
    clock: Callable[[], datetime] = _now,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    if settings.sends_real_messages and not settings.real_send_allowed:
        raise Refused("T11 fechada neste processo: use homolog.sh campaign-run (contêiner descartável)")
    async with sessionmaker() as session:
        campaign = await session.get(Campaign, campaign_id)
        if campaign is None:
            raise Refused(f"campanha {campaign_id} não existe")
        if not is_open(clock(), settings, campaign.send_window_start, campaign.send_window_end):
            raise Refused("fora da janela de envio da campanha: nada foi consumido")
    allowlist = await _start(settings, sessionmaker, campaign_id)
    sender = RestrictedSender(
        sessionmaker, provider, settings, clock=clock, campaign_id=campaign_id, allowlist=allowlist
    )
    deadline = clock() + timedelta(minutes=max_minutes)
    events = 0
    try:
        while clock() < deadline:
            sent = await sender.run_once()
            events += (await process_events(settings, sessionmaker, campaign_id, clock=clock))["processed"]
            ready, later = await _remaining(sessionmaker, campaign_id, clock())
            if (not ready and not later) or await _budget_spent(sessionmaker, campaign_id):
                break
            if not sent:
                await sleep(5)
    finally:
        summary = await _close(sessionmaker, campaign_id, events)
    return summary


async def _budget_spent(sessionmaker: async_sessionmaker[AsyncSession], campaign_id: int) -> bool:
    async with sessionmaker() as session:
        record = await _record(session, campaign_id)
    return record is None or int(record.value["sends_used"]) >= int(record.value["max_sends"])


async def _close(
    sessionmaker: async_sessionmaker[AsyncSession], campaign_id: int, events: int
) -> dict[str, Any]:
    async with sessionmaker() as session, session.begin():
        record = await _record(session, campaign_id, lock=True)
        assert record is not None
        rows = (
            await session.execute(
                select(CampaignRecipient.status, func.count())
                .where(CampaignRecipient.campaign_id == campaign_id)
                .group_by(CampaignRecipient.status)
            )
        ).all()
        by_status = {status.value: int(n) for status, n in rows}
        value = dict(record.value)
        if value.get("state") == "running":
            value["state"] = "finished"
        value |= {"finished_at": _now().isoformat(), "by_status": by_status, "events_processed": events}
        record.value = value
        await log_action(
            session, None, f"{ENTITY}.finished", ENTITY, campaign_id,
            {"sends_used": value["sends_used"], "by_status": by_status},
        )  # fmt: skip
    return value


# ---------------- eventos restritos ----------------


def eligible(settings: Settings, payload: dict[str, Any], allowlist: set[str]) -> bool:
    """Só `messages`, sem histórico, e todo evento lógico (recebida ou status) de um número autorizado."""
    if is_partner_history(payload) or has_meta_history(payload):
        return False
    entries = payload.get("entry")
    if not isinstance(entries, list) or not entries:
        return False
    for entry in entries:
        changes = entry.get("changes") if isinstance(entry, dict) else None
        if not isinstance(changes, list) or not changes:
            return False
        if any(not isinstance(c, dict) or c.get("field") != "messages" for c in changes):
            return False
    try:
        events = parse(payload, include_history=False)
    except InvalidEnvelope:
        return False
    if not events:
        return False
    for event in events:
        info = event.info
        if event.kind is WaEventKind.INBOUND and isinstance(info, InboundInfo):
            who = wa_digest(settings, info.from_wa_id)
        elif event.kind is WaEventKind.STATUS and isinstance(info, StatusInfo):
            who = wa_digest(settings, info.recipient_wa_id)
        else:
            return False
        if who is None or who not in allowlist:
            return False
    return True


async def process_events(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    campaign_id: int,
    *,
    clock: Callable[[], datetime] = _now,
) -> dict[str, int]:
    """Uma passada: processa os eventos elegíveis, um por vez, com o processador normal (idempotente)."""
    now = clock()
    async with sessionmaker() as session:
        record = await _record(session, campaign_id)
        if record is None or record.value.get("state") not in ("running", "finished"):
            raise Refused("sem campanha restrita iniciada: nada a processar")
        value = record.value
        if datetime.fromisoformat(value["authorized_at"]) + timedelta(hours=EVENTS_VALID_HOURS) <= now:
            raise Refused(f"passaram {EVENTS_VALID_HOURS} h da autorização: processamento restrito encerrado")
        allowlist = set(value["allowlist"])
        candidates = list(
            (
                await session.execute(
                    select(WebhookEvent.id, WebhookEvent.payload)
                    .where(WebhookEvent.id > int(value["event_cutoff_id"]), pending_filter(now))
                    .order_by(WebhookEvent.id)
                    .limit(500)
                )
            ).all()
        )
    chosen = [event_id for event_id, payload in candidates if eligible(settings, payload, allowlist)]
    processor = EventProcessor(sessionmaker, settings, clock=clock)
    processed = 0
    for event_id in chosen:
        processed += int(await processor.process_one(only_id=event_id))
    if processed:
        await processor.rematch_once()  # status que chegou antes do wamid gravado (só eventos já aplicados)
    return {"processed": processed, "ignored": len(candidates) - len(chosen)}


async def revoke(sessionmaker: async_sessionmaker[AsyncSession], campaign_id: int) -> None:
    async with sessionmaker() as session, session.begin():
        record = await _record(session, campaign_id, lock=True)
        if record is None or record.value.get("state") not in ("authorized", "running"):
            raise Refused("não há autorização restrita ativa para esta campanha")
        record.value = dict(record.value) | {"state": "revoked", "revoked_at": _now().isoformat()}
        await log_action(session, None, f"{ENTITY}.revoked", ENTITY, campaign_id, {})


def public(value: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in value.items() if k != "allowlist"}


# ---------------- CLI ----------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Campanha restrita (homologação): allowlist e no máximo 2 envios."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_ in (
        ("check", "relatório só de leitura (dry-run)"),
        ("authorize", "autoriza a campanha (T11 fechada; nada é enviado)"),
        ("run", "executa a campanha autorizada (T11 aberta SÓ neste processo)"),
        ("events", "processa só os eventos novos dos números autorizados"),
        ("show", "mostra a autorização (sem os HMAC)"),
        ("revoke", "revoga a autorização ativa"),
    ):
        cmd = sub.add_parser(name, help=help_)
        cmd.add_argument("--campaign", type=int, required=True)
        if name == "authorize":
            cmd.add_argument("--minutes", type=int, default=60)
        if name == "run":
            cmd.add_argument("--max-minutes", type=int, default=10)
        if name == "events":
            cmd.add_argument("--follow-minutes", type=int, default=0, help="repete a cada 10 s por N minutos")
    return parser.parse_args(argv)


async def _main(settings: Settings, args: argparse.Namespace) -> int:
    engine = create_engine(settings.database_url.get_secret_value())
    sessionmaker = create_sessionmaker(engine)
    try:
        if args.command == "check":
            for line in await check(settings, sessionmaker, args.campaign):
                print(line)
            return 0
        if args.command == "authorize":
            value = await authorize(
                settings, sessionmaker, args.campaign, minutes=args.minutes, read_secret=getpass.getpass,
                confirm=input,
            )  # fmt: skip
            print(f"Campanha {args.campaign} autorizada até {value['expires_at']}. Nada foi enviado.")
            return 0
        if args.command == "run":
            if settings.wa_provider == "mock":
                raise Refused("WA_PROVIDER=mock: o executor restrito é só para o provedor real")
            async with new_http_client() as client:
                summary = await run(
                    settings, sessionmaker, get_provider(settings, client), args.campaign,
                    max_minutes=args.max_minutes,
                )  # fmt: skip
            used, top = summary["sends_used"], summary["max_sends"]
            print(f"Encerrada: envios autorizados {used}/{top}, linhas {summary['by_status']}, "
                  f"eventos processados {summary['events_processed']}")  # fmt: skip
            print("Linha 'unknown' NUNCA é repetida: confira o webhook com o comando events.")
            return 0
        if args.command == "events":
            deadline = _now() + timedelta(minutes=args.follow_minutes)
            while True:
                result = await process_events(settings, sessionmaker, args.campaign)
                print(f"eventos: processados {result['processed']}, ignorados {result['ignored']}")
                if _now() >= deadline:
                    return 0
                await asyncio.sleep(10)
        if args.command == "revoke":
            await revoke(sessionmaker, args.campaign)
            print(f"Autorização restrita da campanha {args.campaign} revogada.")
            return 0
        async with sessionmaker() as session:
            record = await _record(session, args.campaign)
        print(public(record.value) if record else "sem autorização restrita")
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
    sys.exit(main())
