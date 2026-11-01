"""Envio da fila (campaign_recipients). Regras 4, 6 e 7 do CLAUDE.md; reações do Apêndice 13.1.

Idempotência: UNIQUE (campanha, contato) + reivindicação com SKIP LOCKED + estado 'sending'. A chamada HTTP
nunca acontece com transação aberta: reivindicar, preparar e gravar o resultado são transações curtas
separadas.

Autorização do POST: 'sending' com locked_at nulo é só reserva (updated_at marca a reivindicação) e prova que
o POST não começou. locked_at é gravado pela porta, com a linha travada, e o POST só começa depois do commit:
uma linha com locked_at preenchido PODE ter saído, mesmo que a queda tenha sido antes do HTTP. Marcador e HTTP
não são atômicos, então toda falha nesse intervalo cai no lado seguro: 'unknown', que NUNCA é reenviado.
Enquanto locked_at estiver preenchido, nenhuma outra porta autoriza a linha e nada a devolve à fila; só o
resultado do próprio POST o limpa, quando o provedor recusa com prova. Por isso um lote antigo em memória
(reserva expirada e reivindicada por outro worker) não gera segundo POST nem desfaz uma autorização mais
recente, em qualquer ordem.

Porta final (_prepare): imediatamente antes de cada POST, numa transação curta, a campanha é lida com FOR
SHARE e a linha com FOR UPDATE; status da campanha, janela, provedor, consentimento (supressão e opt-in),
frequency cap, template (categoria, status e fingerprint) e limite de custo são conferidos de novo e locked_at
é gravado. Uma pausa
ou cancelamento (UPDATE em campaigns) ou é vista pela porta ou espera ela terminar: depois que a mudança é
observada nenhum POST novo começa; no máximo o POST que já passou pela porta termina e é gravado.

Frequency cap entre campanhas: a porta enxerga o que já foi aceito ou ficou 'unknown', mas não o POST de outra
campanha em andamento, e contar 'sending' ali faria duas linhas se bloquearem. Por isso a reivindicação, que é
serializada, não pega marketing de um contato que já tem marketing em 'sending' noutra campanha: a linha fica
na fila e passa pela porta depois que o resultado da outra for conhecido.

MVP: um único processo worker. O token bucket e o contador de TEMPLATE_FATAL ficam em memória; dois
processos não duplicam envios (SKIP LOCKED + porta), mas somam o ritmo.
"""

import asyncio
import random
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

from sqlalchemy import ColumnElement, Row, exists, or_, select, text, true, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.core.config import Settings
from app.core.errors import AppError
from app.core.logging import get_logger
from app.models import Campaign, CampaignRecipient, Contact, Conversation, Message, Template
from app.models.enums import (
    QUEUE_STATUSES,
    CampaignStatus,
    HeaderType,
    MessageDirection,
    MessageOrigin,
    MessageStatus,
    MessageType,
    OptInStatus,
    RecipientStatus,
    SendEndpoint,
    SuppressionReason,
    SuppressionSource,
    TemplateCategory,
)
from app.providers.base import WhatsAppProvider
from app.providers.errors import ERROR_TABLE
from app.providers.types import (
    ButtonParam,
    ErrorKind,
    HeaderParam,
    ProviderError,
    SendOutcome,
    SendResult,
    SendTemplateRequest,
)
from app.services.campaign_recipients import (
    FREQUENCY_CAP,
    frequency_cap_message,
    issue,
    recently_marketed,
)
from app.services.campaign_state import campaign_is_cancelled, transition
from app.services.campaigns import check_budget_for_send, check_templates_for_send
from app.services.contacts import add_suppression, find_suppression
from app.services.messaging_limit import next_slot_at, used_last_24h
from app.services.phone import mask_phone
from app.services.templates import header_parameter_name, render_preview
from app.workers.rate import TokenBucket
from app.workers.status import MESSAGING_LIMIT, add_alert, set_status
from app.workers.window import is_open

logger = get_logger(__name__)

# Advisory lock da reivindicação: dois workers não leem o mesmo "available" ao mesmo tempo.
CLAIM_LOCK_KEY = 8_000_801
TEMPLATE_FATAL_PAUSE_AFTER = 3
ALERT_ON_FIRST = {132015, 132016}  # template pausado/desativado pela Meta por qualidade
JITTER_MAX_SECONDS = 10.0
_MEDIA = {HeaderType.IMAGE: "image", HeaderType.VIDEO: "video", HeaderType.DOCUMENT: "document"}


def _utcnow() -> datetime:
    return datetime.now(UTC)


def retry_delay(settings: Settings, attempts: int, code: int | None, jitter: float) -> timedelta:
    """RETRY_BASE_SECONDS × 2^(tentativas−1) × fator do código (131056 = 4) + jitter."""
    rule = ERROR_TABLE.get(code) if code is not None else None
    factor = rule.backoff_factor if rule is not None else 1.0
    seconds = settings.retry_base_seconds * 2 ** max(attempts - 1, 0) * factor + jitter
    return timedelta(seconds=seconds)


@dataclass(frozen=True)
class Claimed:
    id: int
    campaign_id: int
    attempts: int
    deferred_count: int
    rate: float  # envios/s da campanha, já limitado por SEND_RATE_PER_SECOND


@dataclass
class _Prepared:
    request: SendTemplateRequest
    phone: str
    template_name: str
    # Lidos sob a trava da porta: a cópia em Claimed pode ser de uma reserva antiga.
    attempts: int
    deferred_count: int


# Desfecho da porta quando a linha não deve ser enviada: ação executada depois que a transação fecha.
_Skip = Callable[[], Awaitable[None]]


def _no_marketing_in_flight() -> ColumnElement[bool]:
    """Falso para marketing de um contato que já tem marketing em 'sending' em outra campanha."""
    in_flight = aliased(CampaignRecipient)
    in_flight_template = aliased(Template)
    return or_(
        Template.category != TemplateCategory.MARKETING,
        ~exists().where(
            in_flight.contact_id == CampaignRecipient.contact_id,
            in_flight.campaign_id != CampaignRecipient.campaign_id,
            in_flight.status == RecipientStatus.SENDING,
            in_flight_template.id == in_flight.template_id,
            in_flight_template.category == TemplateCategory.MARKETING,
        ),
    )


def _one_marketing_per_contact(rows: Sequence[Row[int, int | None, TemplateCategory]]) -> list[int]:
    """Duas campanhas podem cair no mesmo lote: fica a primeira, a outra espera o resultado dela na fila."""
    ids: list[int] = []
    seen: set[int | None] = set()
    for recipient_id, contact_id, category in rows:
        if category is TemplateCategory.MARKETING:
            if contact_id in seen:
                continue
            seen.add(contact_id)
        ids.append(recipient_id)
    return ids


class Sender:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        provider: WhatsAppProvider,
        settings: Settings,
        *,
        clock: Callable[[], datetime] = _utcnow,
        jitter: Callable[[], float] = lambda: random.uniform(0, JITTER_MAX_SECONDS),
        stop: asyncio.Event | None = None,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._provider = provider
        self._settings = settings
        self._clock = clock
        self._jitter = jitter
        self._stop = stop or asyncio.Event()
        self._buckets: dict[int, TokenBucket] = {}
        self._template_fatal: dict[int, int] = {}
        self._limit_blocked = False
        self._post_started = False  # o POST da linha corrente já começou?

    # ---------------- ciclo ----------------

    async def run_once(self) -> int:
        """Um ciclo: reivindica um lote e processa linha a linha. Devolve quantas linhas foram processadas."""
        if self._stop.is_set():
            return 0
        claimed = await self.claim()
        processed = 0
        try:
            for row in claimed:
                if self._stop.is_set():
                    await self._release_many(claimed[processed:], reason="encerramento")
                    break
                self._post_started = False
                await self._process(row)
                processed += 1
        except BaseException:
            # Erro inesperado: o que não foi autorizado volta para a fila; a linha autorizada fica 'sending'
            # (o provedor pode ter aceitado) e o agendador a transforma em 'unknown'.
            first_unsent = processed + 1 if self._post_started else processed
            await self._release_many(claimed[first_unsent:], reason="erro no worker")
            raise
        return processed

    async def claim(self) -> list[Claimed]:
        now = self._clock()
        settings = self._settings
        async with self._sessionmaker() as session, session.begin():
            campaigns = list(
                await session.scalars(select(Campaign).where(Campaign.status == CampaignStatus.RUNNING))
            )
            rates = {
                c.id: min(
                    float(c.rate_per_second or settings.send_rate_per_second), settings.send_rate_per_second
                )
                for c in campaigns
                if is_open(now, settings, c.send_window_start, c.send_window_end)
            }
            open_ids = list(rates)
            if not open_ids:
                return []
            await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": CLAIM_LOCK_KEY})
            used = await used_last_24h(session, now, include_in_flight=True)
            available = settings.messaging_limit_24h - used
            if available <= 0:
                await self._record_limit(session, now, used, blocked=True)
                return []
            if self._limit_blocked:
                await self._record_limit(session, now, used, blocked=False)

            candidates = (
                select(CampaignRecipient.id, CampaignRecipient.contact_id, Template.category)
                .join(Template, Template.id == CampaignRecipient.template_id)
                .where(
                    CampaignRecipient.campaign_id.in_(open_ids),
                    CampaignRecipient.status.in_(QUEUE_STATUSES),
                    CampaignRecipient.next_attempt_at <= now,
                )
                .order_by(CampaignRecipient.next_attempt_at, CampaignRecipient.id)
                .limit(min(settings.worker_batch_size, available))
                .with_for_update(of=CampaignRecipient, skip_locked=True)
            )
            frequency_cap = settings.marketing_frequency_cap_days > 0
            if frequency_cap:
                candidates = candidates.where(_no_marketing_in_flight())
            found = (await session.execute(candidates)).all()
            ids = _one_marketing_per_contact(found) if frequency_cap else [r.id for r in found]
            result = await session.execute(
                update(CampaignRecipient)
                .where(CampaignRecipient.id.in_(ids))
                .values(
                    status=RecipientStatus.SENDING,
                    locked_at=None,  # reserva: só a porta autoriza o POST
                    updated_at=now,  # início da reserva, no relógio que recover_stale compara
                    attempts=CampaignRecipient.attempts + 1,
                )
                .returning(
                    CampaignRecipient.id,
                    CampaignRecipient.campaign_id,
                    CampaignRecipient.attempts,
                    CampaignRecipient.deferred_count,
                )
                .execution_options(synchronize_session=False)
            )
            rows = [
                Claimed(id=r[0], campaign_id=r[1], attempts=r[2], deferred_count=r[3], rate=rates[r[1]])
                for r in result.all()
            ]
        return sorted(rows, key=lambda r: r.id)

    async def _record_limit(self, session: AsyncSession, now: datetime, used: int, *, blocked: bool) -> None:
        next_at = await next_slot_at(session, now) if blocked else None
        await set_status(
            session,
            MESSAGING_LIMIT,
            {
                "blocked": blocked,
                "limit": self._settings.messaging_limit_24h,
                "used_last_24h": used,
                "next_available_at": next_at.isoformat() if next_at else None,
                "checked_at": now.isoformat(),
            },
        )
        if blocked and not self._limit_blocked:
            logger.warning("messaging_limit_reached", used=used, next_available_at=str(next_at))
        self._limit_blocked = blocked

    # ---------------- uma linha ----------------

    async def _process(self, row: Claimed) -> None:
        # O ritmo vem antes da porta: depois da espera do bucket, tudo é conferido de novo e o POST sai já.
        await self._bucket(row.campaign_id, row.rate).acquire()
        if self._stop.is_set():
            await self._release_many([row], reason="encerramento")
            return
        prepared = await self._prepare(row)
        if prepared is None:
            return
        started = time.monotonic()
        self._post_started = True
        try:
            result = await self._provider.send_template(prepared.request)
        except Exception as exc:  # bug no provedor: pode ter saído → tratar como desconhecido, nunca reenviar
            logger.exception("provider_crashed", recipient_id=row.id)
            result = SendResult(
                outcome=SendOutcome.UNKNOWN,
                endpoint_used=self._fallback_endpoint(),
                error=ProviderError(
                    code=None,
                    title="Falha inesperada no envio",
                    message=str(exc)[:500],
                    kind=ErrorKind.OUTCOME_UNKNOWN,
                ),
            )
        latency_ms = int((time.monotonic() - started) * 1000)
        outcome = await self._record(row, prepared, result)
        code = result.error.code if result.error else None
        logger.info(
            "send_result",
            campaign_id=row.campaign_id,
            recipient_id=row.id,
            to=mask_phone(prepared.phone),
            result=outcome,
            code=code,
            latency_ms=latency_ms,
        )

    def _fallback_endpoint(self) -> SendEndpoint:
        return SendEndpoint.MOCK if self._provider.name == "mock" else SendEndpoint.MESSAGES

    def _bucket(self, campaign_id: int, rate: float) -> TokenBucket:
        bucket = self._buckets.get(campaign_id)
        if bucket is None:
            bucket = self._buckets[campaign_id] = TokenBucket(rate)
        bucket.rate = rate
        return bucket

    async def _prepare(self, row: Claimed) -> _Prepared | None:
        """Porta final antes do POST. None = a linha não sai agora (já resolvida ou devolvida à fila)."""
        now = self._clock()
        async with self._sessionmaker() as session, session.begin():
            verdict = await self._gate(session, row, now)
        if isinstance(verdict, _Prepared):
            return verdict
        if verdict is not None:
            await verdict()  # fora da transação da porta (que segura os locks da linha e da campanha)
        return None

    async def _gate(self, session: AsyncSession, row: Claimed, now: datetime) -> _Prepared | _Skip | None:
        settings = self._settings
        # FOR SHARE: um UPDATE concorrente em campaigns (pausa/cancelamento pela API) espera esta transação
        # curta terminar, ou já terminou e o novo status é visto aqui.
        campaign = await session.get(Campaign, row.campaign_id, with_for_update={"read": True})
        recipient = await session.get(CampaignRecipient, row.id, with_for_update=True)
        if recipient is None or campaign is None:
            return None
        if recipient.status is not RecipientStatus.SENDING:
            # Ex.: a reserva expirou durante uma espera longa e a linha voltou à fila. Nunca enviar.
            logger.warning("recipient_changed_before_send", recipient_id=row.id, status=str(recipient.status))
            return None
        if recipient.locked_at is not None:
            # Lote antigo em memória: outro worker reivindicou a linha depois e já autorizou o POST.
            logger.warning("recipient_post_already_authorized", recipient_id=row.id)
            return None
        if campaign.status is not CampaignStatus.RUNNING or not is_open(
            now, settings, campaign.send_window_start, campaign.send_window_end
        ):
            return partial(self._release_many, [row], reason="campanha pausada, cancelada ou fora da janela")
        if campaign.wa_provider != self._provider.name:
            # Campanha de simulação nunca sai pelo provedor real porque o WA_PROVIDER mudou, nem o contrário.
            mismatch = AppError(
                "provider_mismatch",
                f"Campanha do provedor {campaign.wa_provider}, mas o worker usa {self._provider.name}. "
                "Nada foi enviado: alinhe o WA_PROVIDER e retome, ou cancele a campanha.",
                status_code=409,
            )
            return partial(self._release_and_pause, row, mismatch)
        contact = (
            await session.get(Contact, recipient.contact_id, with_for_update={"read": True})
            if recipient.contact_id
            else None
        )
        template = (
            await session.get(Template, recipient.template_id, with_for_update={"read": True})
            if recipient.template_id
            else None
        )
        refuse = partial(self._finish, row, before_post=True)
        if contact is None or template is None:
            return partial(refuse, RecipientStatus.FAILED, title="Destinatário sem contato ou template")

        if await find_suppression(session, contact.phone_e164) is not None:
            return partial(refuse, RecipientStatus.SUPPRESSED, title="Número na lista de supressão")
        if contact.opt_in_status is not OptInStatus.OPTED_IN:
            return partial(refuse, RecipientStatus.SUPPRESSED, title="Contato sem opt-in no momento do envio")
        try:
            check_templates_for_send(campaign, {template.id: template})
        except AppError as exc:
            return partial(self._release_and_pause, row, exc)
        days = settings.marketing_frequency_cap_days
        if template.category is TemplateCategory.MARKETING and days > 0:
            recent = await recently_marketed(session, campaign.id, [contact], now - timedelta(days=days))
            if contact.id in recent:
                message = frequency_cap_message(days)
                return partial(
                    refuse,
                    RecipientStatus.SKIPPED,
                    title=message,
                    validation_issue=issue(FREQUENCY_CAP, message),
                )

        try:
            await check_budget_for_send(session, campaign, settings)
        except AppError as exc:
            return partial(self._release_and_pause, row, exc)

        try:
            request = self._build_request(recipient, contact, template)
        except ValueError as exc:
            return partial(
                refuse,
                RecipientStatus.FAILED,
                title="Requisição de envio inválida",
                detail=str(exc)[:1000],
            )
        recipient.locked_at = now  # autoriza o POST: precisa estar no banco antes de o HTTP começar
        return _Prepared(
            request=request,
            phone=contact.phone_e164,
            template_name=template.name,
            attempts=recipient.attempts,
            deferred_count=recipient.deferred_count,
        )

    async def _release_and_pause(self, row: Claimed, exc: AppError) -> None:
        # Nesta ordem: uma queda entre as duas deixa a linha na fila, e a porta repete a recusa. Na ordem
        # inversa, ela ficaria em 'sending' e viraria 'unknown' sem POST.
        await self._release_many([row], reason=exc.code)
        await self._pause(row.campaign_id, exc.message, code=None, reason_code=exc.code)

    def _build_request(
        self, recipient: CampaignRecipient, contact: Contact, template: Template
    ) -> SendTemplateRequest:
        header: HeaderParam | None = None
        value = recipient.header_media_url
        if template.header_type in _MEDIA and value:
            header = HeaderParam(type=_MEDIA[template.header_type], value=value)  # type: ignore[arg-type]
        elif template.header_type is HeaderType.TEXT and template.header_param_count and value:
            header = HeaderParam(type="text", value=value, parameter_name=header_parameter_name(template))
        buttons = [
            ButtonParam(index=int(b["index"]), payload=f"r{recipient.id}|b{b['index']}")
            for b in template.buttons
            if str(b.get("type", "")).upper() == "QUICK_REPLY"
        ]
        return SendTemplateRequest(
            to=contact.phone_e164,
            template_name=template.name,
            language=template.language,
            category=template.category,
            parameter_format=template.parameter_format,
            body_params=recipient.params,
            header=header,
            buttons=buttons,
            callback_data=f"r:{recipient.id}",
        )

    # ---------------- resultado ----------------

    async def _record(self, row: Claimed, prepared: _Prepared, result: SendResult) -> str:
        """Grava o resultado conforme o ErrorKind. Devolve o rótulo para o log."""
        error = result.error
        if result.outcome is SendOutcome.ACCEPTED:
            await self._mark_sent(row, prepared, result)
            self._template_fatal.pop(row.campaign_id, None)
            return "sent"
        if result.outcome is SendOutcome.UNKNOWN or (error and error.kind is ErrorKind.OUTCOME_UNKNOWN):
            await self._finish(row, RecipientStatus.UNKNOWN, error=error, endpoint=result)
            return "unknown"

        kind = error.kind if error else ErrorKind.UNKNOWN
        code = error.code if error else None
        settings = self._settings
        now = self._clock()
        if kind is ErrorKind.RETRYABLE:
            if prepared.attempts >= settings.max_send_attempts:
                await self._finish(row, RecipientStatus.FAILED, error=error, endpoint=result)
                return "failed_max_attempts"
            next_at = now + retry_delay(settings, prepared.attempts, code, self._jitter())
            await self._finish(
                row, RecipientStatus.QUEUED, error=error, endpoint=result, next_attempt_at=next_at
            )
            return "retry"
        if kind is ErrorKind.DEFER_24H:
            if prepared.deferred_count == 0:
                next_at = now + timedelta(hours=settings.defer_131049_hours)
                await self._finish(
                    row,
                    RecipientStatus.DEFERRED,
                    error=error,
                    endpoint=result,
                    next_attempt_at=next_at,
                    defer=True,
                )
                return "deferred"
            await self._finish(row, RecipientStatus.FAILED, error=error, endpoint=result)
            return "failed_deferred_twice"
        if kind is ErrorKind.SUPPRESS_CONTACT:
            await self._finish(row, RecipientStatus.FAILED, error=error, endpoint=result, suppress=True)
            return "failed_suppressed"
        if kind is ErrorKind.TEMPLATE_FATAL:
            await self._finish(row, RecipientStatus.FAILED, error=error, endpoint=result)
            count = self._template_fatal.get(row.campaign_id, 0) + 1
            self._template_fatal[row.campaign_id] = count
            if code in ALERT_ON_FIRST:
                await self._alert(
                    row.campaign_id, f"Template {prepared.template_name}: {_describe(error)}", code
                )
            if count >= TEMPLATE_FATAL_PAUSE_AFTER:
                self._template_fatal.pop(row.campaign_id, None)
                await self._pause(
                    row.campaign_id,
                    f"{count} erros de template seguidos ({_describe(error)}). Revise o template e retome.",
                    code=code,
                )
            return "failed_template"
        if kind is ErrorKind.ACCOUNT_FATAL:
            await self._release_many([row], reason="erro de conta", error=error)
            await self._pause(row.campaign_id, f"Erro de conta: {_describe(error)}", code=code)
            return "account_paused"
        if kind is ErrorKind.UNKNOWN:
            logger.warning(
                "unmapped_error_code", code=code, recipient_id=row.id, http_status=result.http_status
            )
        await self._finish(row, RecipientStatus.FAILED, error=error, endpoint=result)
        return "failed"

    async def _mark_sent(self, row: Claimed, prepared: _Prepared, result: SendResult) -> None:
        now = self._clock()
        async with self._sessionmaker() as session, session.begin():
            recipient = await session.get(CampaignRecipient, row.id, with_for_update=True)
            if recipient is None or recipient.status not in (
                RecipientStatus.SENDING,
                RecipientStatus.UNKNOWN,
            ):
                logger.warning("recipient_changed_during_send", recipient_id=row.id)
                return
            if recipient.status is RecipientStatus.UNKNOWN:
                # O agendador desistiu da linha durante um POST lento; o provedor confirmou: grava o envio.
                logger.warning("unknown_recipient_confirmed_sent", recipient_id=row.id)
            contact = await session.get(Contact, recipient.contact_id)
            template = await session.get(Template, recipient.template_id)
            assert contact is not None and template is not None
            recipient.status = RecipientStatus.SENT
            recipient.wamid = result.wamid
            recipient.wa_id = result.wa_id
            recipient.sent_at = now
            recipient.endpoint_used = result.endpoint_used
            recipient.locked_at = None
            recipient.last_error_code = recipient.last_error_title = recipient.last_error_detail = None
            if result.wa_id:
                contact.wa_id = result.wa_id
            if template.category is TemplateCategory.MARKETING:
                contact.last_marketing_sent_at = now

            conversation_id = await self._conversation_id(session, contact.id, now)
            session.add(
                Message(
                    wamid=result.wamid,
                    conversation_id=conversation_id,
                    contact_id=contact.id,
                    campaign_recipient_id=recipient.id,
                    direction=MessageDirection.OUT,
                    origin=MessageOrigin.MOCK if self._provider.name == "mock" else MessageOrigin.API,
                    type=MessageType.TEMPLATE,
                    body=render_preview(template, recipient.params, recipient.header_media_url)["body"],
                    payload=prepared.request.model_dump(mode="json"),
                    # Aceita pela API; sent/delivered/read chegam pelos webhooks (B10) e só avançam (regra 6).
                    status=MessageStatus.PENDING,
                    status_updated_at=now,
                    wa_timestamp=now,
                )
            )

    async def _conversation_id(self, session: AsyncSession, contact_id: int, now: datetime) -> int:
        stmt = insert(Conversation).values(contact_id=contact_id, last_message_at=now)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[Conversation.contact_id],
                set_={"last_message_at": stmt.excluded.last_message_at},
            )
        )
        conversation_id = await session.scalar(
            select(Conversation.id).where(Conversation.contact_id == contact_id)
        )
        assert conversation_id is not None
        return conversation_id

    async def _finish(
        self,
        row: Claimed,
        status: RecipientStatus,
        *,
        error: ProviderError | None = None,
        endpoint: SendResult | None = None,
        title: str | None = None,
        detail: str | None = None,
        code: int | None = None,
        next_attempt_at: datetime | None = None,
        defer: bool = False,
        suppress: bool = False,
        validation_issue: dict[str, str] | None = None,
        before_post: bool = False,
    ) -> None:
        """Grava o desfecho de uma linha numa transação curta (só se ela ainda estiver 'sending').

        before_post: desfecho decidido pela porta, sem POST. A transação da porta já fechou, então outro
        worker pode ter autorizado a linha nesse meio-tempo; esse desfecho não sobrescreve a autorização.
        """
        async with self._sessionmaker() as session, session.begin():
            recipient = await session.get(CampaignRecipient, row.id, with_for_update=True)
            if (
                recipient is None
                or recipient.status is not RecipientStatus.SENDING
                or (before_post and recipient.locked_at is not None)
            ):
                logger.warning("recipient_changed_during_send", recipient_id=row.id)
                return
            if status in QUEUE_STATUSES and await campaign_is_cancelled(session, row.campaign_id):
                status = RecipientStatus.CANCELLED  # nunca reenfileira em campanha cancelada
            recipient.status = status
            if validation_issue is not None:
                recipient.validation_errors = [*recipient.validation_errors, validation_issue]
            recipient.locked_at = None
            if error is not None:
                recipient.last_error_code = error.code
                recipient.last_error_title = (error.title or error.message or "")[:1000] or None
                recipient.last_error_detail = (error.details or error.message or "")[:2000] or None
            else:
                recipient.last_error_code = code
                recipient.last_error_title = title
                recipient.last_error_detail = detail
            if endpoint is not None:
                recipient.endpoint_used = endpoint.endpoint_used
            if next_attempt_at is not None:
                recipient.next_attempt_at = next_attempt_at
            if defer:
                recipient.deferred_count += 1
            if status is RecipientStatus.FAILED:
                recipient.failed_at = self._clock()
            if suppress and recipient.contact_id is not None:
                contact = await session.get(Contact, recipient.contact_id)
                if contact is not None:
                    reason = (
                        SuppressionReason.MARKETING_OPT_OUT
                        if error is not None and error.code == 131050
                        else SuppressionReason.UNDELIVERABLE
                    )
                    await add_suppression(
                        session,
                        contact.phone_e164,
                        reason=reason,
                        source=SuppressionSource.WEBHOOK_ERROR,
                        note=f"Erro {error.code if error else '?'} no envio (recipient {recipient.id})",
                    )

    async def _release_many(
        self, rows: list[Claimed], *, reason: str, error: ProviderError | None = None
    ) -> None:
        """Devolve à fila, sem gastar tentativa, linhas que comprovadamente não saíram.

        Sem `error`, são reservas: linha com o POST autorizado fica de fora, mesmo que seja a cópia antiga de
        um lote que outro worker reivindicou. Com `error`, o chamador é o dono do POST e o provedor recusou
        com prova.
        """
        if not rows:
            return
        values: dict[str, Any] = {
            "status": RecipientStatus.QUEUED,
            "locked_at": None,
            "attempts": CampaignRecipient.attempts - 1,
        }
        if error is not None:
            values |= {
                "last_error_code": error.code,
                "last_error_title": error.title,
                "last_error_detail": error.details or error.message,
            }
        released = 0
        async with self._sessionmaker() as session, session.begin():
            for campaign_id in sorted({r.campaign_id for r in rows}):
                cancelled = await campaign_is_cancelled(session, campaign_id)
                result = await session.execute(
                    update(CampaignRecipient)
                    .where(
                        CampaignRecipient.id.in_([r.id for r in rows if r.campaign_id == campaign_id]),
                        CampaignRecipient.status == RecipientStatus.SENDING,
                        true() if error is not None else CampaignRecipient.locked_at.is_(None),
                    )
                    # Campanha cancelada: a linha não volta para a fila, vira 'cancelled' como as demais.
                    .values(**(values | {"status": RecipientStatus.CANCELLED} if cancelled else values))
                    .execution_options(synchronize_session=False)
                )
                released += int(getattr(result, "rowcount", 0) or 0)
        logger.info("recipients_released", count=released, reason=reason)

    async def _pause(
        self, campaign_id: int, reason: str, *, code: int | None, reason_code: str | None = None
    ) -> None:
        async with self._sessionmaker() as session, session.begin():
            campaign = await session.get(Campaign, campaign_id, with_for_update=True, populate_existing=True)
            if campaign is not None and campaign.status is CampaignStatus.RUNNING:
                await transition(
                    session,
                    campaign,
                    CampaignStatus.PAUSED,
                    user=None,
                    reason=reason[:500],
                    data={"reason_code": reason_code} if reason_code else None,
                )
            await add_alert(session, at=self._clock(), message=reason, campaign_id=campaign_id, code=code)
        logger.warning(
            "campaign_paused_by_worker",
            campaign_id=campaign_id,
            reason=reason,
            code=code,
            reason_code=reason_code,
        )

    async def _alert(self, campaign_id: int, message: str, code: int | None) -> None:
        async with self._sessionmaker() as session, session.begin():
            await add_alert(session, at=self._clock(), message=message, campaign_id=campaign_id, code=code)


def _describe(error: ProviderError | None) -> str:
    if error is None:
        return "erro desconhecido"
    meaning = ERROR_TABLE[error.code].meaning if error.code in ERROR_TABLE else (error.title or error.message)
    return f"{error.code}: {meaning}" if error.code is not None else str(meaning or "erro desconhecido")
