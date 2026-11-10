"""Envio único de TEXTO LIVRE (scripts/single_send.py --text): resposta na janela de 24 h ao remetente de uma
mensagem recebida, com autorização de uso único presa ao destinatário e ao texto exato.

Nenhuma chamada real: o envio é um stub (send_fn). Telefones sintéticos (bloco 98765-41xx).
"""

import argparse
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import Contact, Conversation, Message, Suppression, SystemStatus, WaEvent, WebhookEvent
from app.models.enums import (
    MessageDirection,
    MessageOrigin,
    MessageType,
    Provider,
    SendEndpoint,
    SuppressionReason,
    SuppressionSource,
    WaEventKind,
    WaEventResult,
)
from app.providers.types import ErrorKind, ProviderError, SendOutcome, SendResult
from scripts import send_test
from scripts.single_send import (
    CONFIRMATION,
    KEY_PREFIX,
    Refused,
    authorize,
    parse_args,
    send,
    show,
    text_digest,
)
from tests.helpers import D360_DIRECT, build_settings

PHONE = "5521987654120"  # sintético, com 9º dígito
WA_ID = "552187654120"  # como o webhook entrega (sem o 9º dígito)
OTHER = "5521987654121"
BODY = "Olá! Recebemos sua mensagem e já vamos te ajudar."


@pytest.fixture
def sessionmaker(engine: AsyncEngine, db_session: AsyncSession) -> async_sessionmaker[AsyncSession]:
    return create_sessionmaker(engine)


@pytest.fixture
def real() -> Settings:
    return build_settings(**D360_DIRECT)


def typed(*values: str) -> Callable[[str], str]:
    answers: Iterator[str] = iter(values)
    return lambda _prompt: next(answers)


async def inbound(
    sessionmaker: async_sessionmaker[AsyncSession], *, window_hours: float = 23, n: int = 1
) -> tuple[int, int]:
    """Uma mensagem recebida já processada: webhook_events → wa_events → messages (in), contato e conversa."""
    now = datetime.now(UTC)
    async with sessionmaker() as session, session.begin():
        contact = Contact(phone_e164=PHONE, wa_id=WA_ID, attributes={})
        session.add(contact)
        await session.flush()
        conversation = Conversation(
            contact_id=contact.id, last_inbound_at=now, window_expires_at=now + timedelta(hours=window_hours)
        )
        event = WebhookEvent(body_sha256=f"{n:064d}", provider=Provider.D360, payload={"entry": []})
        session.add_all([conversation, event])
        await session.flush()
        wa = WaEvent(
            webhook_event_id=event.id,
            event_key=f"in:wamid.IN.{n}",
            kind=WaEventKind.INBOUND,
            wamid=f"wamid.IN.{n}",
            result=WaEventResult.APPLIED,
            data={},
        )
        session.add(wa)
        await session.flush()
        session.add(
            Message(
                wamid=f"wamid.IN.{n}",
                conversation_id=conversation.id,
                contact_id=contact.id,
                direction=MessageDirection.IN,
                origin=MessageOrigin.API,
                type=MessageType.TEXT,
                wa_event_id=wa.id,
                wa_timestamp=now,
            )
        )
        return event.id, contact.id


async def make_text_authorization(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    event_id: int,
    *,
    phone: str = PHONE,
    body: str = BODY,
    minutes: int = 30,
) -> str:
    return await authorize(
        settings,
        sessionmaker,
        template=None,
        language=None,
        minutes=minutes,
        read_secret=typed(phone, phone),
        confirm=typed(CONFIRMATION),
        body=body,
        reply_to_event=event_id,
    )


def text_args(authorization: str, body: str = BODY) -> argparse.Namespace:
    return parse_args(["send", "--authorization", authorization, "--text", body])


class FakeSend:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], result: SendResult) -> None:
        self.sessionmaker = sessionmaker
        self.result = result
        self.calls: list[argparse.Namespace] = []
        self.state_at_call: list[str] = []

    async def __call__(self, settings: Settings, args: argparse.Namespace) -> SendResult:
        assert settings.real_send_allowed
        async with self.sessionmaker() as session:
            row = (
                await session.scalars(select(SystemStatus).where(SystemStatus.key.startswith(KEY_PREFIX)))
            ).one()
            self.state_at_call.append(row.value["state"])
        self.calls.append(args)
        return self.result


ACCEPTED = SendResult(
    outcome=SendOutcome.ACCEPTED, endpoint_used=SendEndpoint.MESSAGES, wamid="wamid.OUT.1", wa_id=WA_ID
)
UNKNOWN = SendResult(
    outcome=SendOutcome.UNKNOWN,
    endpoint_used=SendEndpoint.MESSAGES,
    error=ProviderError(code=None, title="timeout depois do POST", kind=ErrorKind.OUTCOME_UNKNOWN),
)


async def state(sessionmaker: async_sessionmaker[AsyncSession], authorization: str) -> dict[str, Any]:
    async with sessionmaker() as session:
        row = await session.get(SystemStatus, f"{KEY_PREFIX}{authorization}")
        assert row is not None
        return row.value


async def outbound_count(sessionmaker: async_sessionmaker[AsyncSession]) -> int:
    async with sessionmaker() as session:
        count = await session.scalar(
            select(func.count()).select_from(Message).where(Message.direction == MessageDirection.OUT)
        )
        return int(count or 0)


# ---------------------------------------------------------------- autorização


async def test_text_authorization_binds_sender_and_exact_text_without_storing_them(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    event_id, contact_id = await inbound(sessionmaker)
    authorization = await make_text_authorization(real, sessionmaker, event_id)
    value = await state(sessionmaker, authorization)
    assert value["kind"] == "text" and value["state"] == "authorized"
    assert value["text_sha256"] == text_digest(BODY) and value["text_length"] == len(BODY)
    assert value["contact_id"] == contact_id and value["reply_to_event"] == event_id
    assert value["recipient_last4"] == PHONE[-4:] and value["template"] is None
    dumped = str(value)
    assert BODY not in dumped and PHONE not in dumped and WA_ID not in dumped
    # O prazo nunca passa do fim da janela.
    assert datetime.fromisoformat(value["expires_at"]) <= datetime.fromisoformat(value["window_expires_at"])
    assert await outbound_count(sessionmaker) == 0


async def test_expiry_is_capped_by_the_service_window(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    event_id, _ = await inbound(sessionmaker, window_hours=0.1)  # 6 min de janela
    authorization = await make_text_authorization(real, sessionmaker, event_id, minutes=60)
    value = await state(sessionmaker, authorization)
    assert value["expires_at"] == value["window_expires_at"]


@pytest.mark.parametrize(
    ("setup", "phone", "expected"),
    [
        ("ok", OTHER, "não é o remetente"),
        ("closed", PHONE, "janela de atendimento de 24 h fechada"),
        ("suppressed", PHONE, "suprimido"),
        ("opted_out", PHONE, "suprimido ou descadastrado"),
        ("no_event", PHONE, "não tem exatamente 1 mensagem recebida"),
    ],
)
async def test_text_authorization_refusals(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession], setup: str, phone: str, expected: str
) -> None:
    event_id, contact_id = await inbound(sessionmaker, window_hours=-1 if setup == "closed" else 23)
    async with sessionmaker() as session, session.begin():
        if setup == "suppressed":
            session.add(
                Suppression(
                    phone_e164=PHONE, reason=SuppressionReason.OPT_OUT, source=SuppressionSource.KEYWORD
                )
            )
        if setup == "opted_out":
            await session.execute(
                update(Contact).where(Contact.id == contact_id).values(opted_out_at=datetime.now(UTC))
            )
    target = event_id + 999 if setup == "no_event" else event_id
    with pytest.raises(Refused, match=expected):
        await make_text_authorization(real, sessionmaker, target, phone=phone)
    async with sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(SystemStatus)) == 0


async def test_text_authorization_argument_rules(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    event_id, _ = await inbound(sessionmaker)
    with pytest.raises(Refused, match="exige --reply-to-event"):
        await authorize(
            real, sessionmaker, template=None, language=None, minutes=5,
            read_secret=typed(PHONE, PHONE), confirm=typed(CONFIRMATION), body=BODY, reply_to_event=None,
        )  # fmt: skip
    with pytest.raises(Refused, match="texto vazio"):
        await make_text_authorization(real, sessionmaker, event_id, body="   ")
    with pytest.raises(Refused, match="texto vazio ou maior"):
        await make_text_authorization(real, sessionmaker, event_id, body="x" * 4097)
    with pytest.raises(SystemExit):  # --template e --text juntos: o argparse recusa
        parse_args(["authorize", "--template", "t", "--text", BODY, "--reply-to-event", "1"])


# ---------------------------------------------------------------- envio


async def test_exactly_one_text_reply_to_the_sender_wa_id(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    event_id, contact_id = await inbound(sessionmaker)
    authorization = await make_text_authorization(real, sessionmaker, event_id)
    fake = FakeSend(sessionmaker, ACCEPTED)
    result = await send(real, sessionmaker, text_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert result.outcome is SendOutcome.ACCEPTED
    call = fake.calls[0]
    assert call.to == WA_ID and call.text == BODY and call.template is None  # destino = wa_id do remetente
    assert fake.state_at_call == ["consumed"]  # autorização gasta (commit) ANTES do POST
    value = await state(sessionmaker, authorization)
    assert value["state"] == "sent" and value["wamid"] == "wamid.OUT.1"
    async with sessionmaker() as session:
        out = (await session.scalars(select(Message).where(Message.direction == MessageDirection.OUT))).one()
        conversation = await session.scalar(select(Conversation).where(Conversation.contact_id == contact_id))
    assert out.wamid == "wamid.OUT.1" and out.type is MessageType.TEXT and out.body == BODY
    assert (
        out.contact_id == contact_id and conversation is not None and out.conversation_id == conversation.id
    )
    assert out.status is not None and out.status.value == "pending"
    with pytest.raises(Refused, match="já encerrada"):
        await send(real, sessionmaker, text_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert len(fake.calls) == 1 and await outbound_count(sessionmaker) == 1


async def test_other_text_number_or_mode_never_consumes(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    event_id, _ = await inbound(sessionmaker)
    authorization = await make_text_authorization(real, sessionmaker, event_id)
    fake = FakeSend(sessionmaker, ACCEPTED)
    with pytest.raises(Refused, match="texto diferente"):
        await send(
            real, sessionmaker, text_args(authorization, BODY + "!"), read_secret=typed(PHONE), send_fn=fake
        )
    with pytest.raises(Refused, match="não é o remetente"):
        await send(real, sessionmaker, text_args(authorization), read_secret=typed(OTHER), send_fn=fake)
    template_mode = parse_args(
        ["send", "--authorization", authorization, "--template", "t", "--lang", "pt_BR"]
    )
    with pytest.raises(Refused, match="texto diferente"):
        await send(real, sessionmaker, template_mode, read_secret=typed(PHONE), send_fn=fake)
    assert fake.calls == [] and (await state(sessionmaker, authorization))["state"] == "authorized"
    await send(real, sessionmaker, text_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert len(fake.calls) == 1


async def test_window_closed_before_send_refuses_without_consuming(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    event_id, contact_id = await inbound(sessionmaker)
    authorization = await make_text_authorization(real, sessionmaker, event_id)
    async with sessionmaker() as session, session.begin():
        await session.execute(
            update(Conversation)
            .where(Conversation.contact_id == contact_id)
            .values(window_expires_at=datetime.now(UTC) - timedelta(minutes=1))
        )
    fake = FakeSend(sessionmaker, ACCEPTED)
    with pytest.raises(Refused, match="janela de atendimento"):
        await send(real, sessionmaker, text_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert fake.calls == [] and (await state(sessionmaker, authorization))["state"] == "authorized"


async def test_suppression_after_authorization_refuses_without_consuming(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    event_id, _ = await inbound(sessionmaker)
    authorization = await make_text_authorization(real, sessionmaker, event_id)
    async with sessionmaker() as session, session.begin():
        session.add(
            Suppression(phone_e164=PHONE, reason=SuppressionReason.OPT_OUT, source=SuppressionSource.KEYWORD)
        )
    fake = FakeSend(sessionmaker, ACCEPTED)
    with pytest.raises(Refused, match="suprimido"):
        await send(real, sessionmaker, text_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert fake.calls == []


async def test_unknown_outcome_is_never_repeated_and_records_no_message(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    event_id, _ = await inbound(sessionmaker)
    authorization = await make_text_authorization(real, sessionmaker, event_id)
    fake = FakeSend(sessionmaker, UNKNOWN)
    result = await send(real, sessionmaker, text_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert result.outcome is SendOutcome.UNKNOWN
    assert (await state(sessionmaker, authorization))["state"] == "unknown"
    with pytest.raises(Refused, match="já encerrada"):
        await send(real, sessionmaker, text_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert len(fake.calls) == 1 and await outbound_count(sessionmaker) == 0


async def test_text_send_refused_with_real_send_lock_closed(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    event_id, _ = await inbound(sessionmaker)
    closed = build_settings(**{**D360_DIRECT, "wa_real_send_enabled": False})
    authorization = await make_text_authorization(closed, sessionmaker, event_id)
    fake = FakeSend(sessionmaker, ACCEPTED)
    with pytest.raises(Refused, match="T11 fechada"):
        await send(closed, sessionmaker, text_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert fake.calls == [] and (await state(sessionmaker, authorization))["state"] == "authorized"


async def test_real_text_send_path_honours_t11_without_http(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    """send_test.run (o caminho real do envio) com a T11 fechada devolve SEND_DISABLED sem criar provedor."""
    closed = build_settings(**{**D360_DIRECT, "wa_real_send_enabled": False})
    args = argparse.Namespace(text=BODY, to=WA_ID, recipient=None, template=None)
    result = await send_test.run(closed, args)
    assert result.error is not None and result.error.kind is ErrorKind.SEND_DISABLED


async def test_show_reports_webhook_statuses_without_processing(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    event_id, _ = await inbound(sessionmaker)
    authorization = await make_text_authorization(real, sessionmaker, event_id)
    await send(
        real,
        sessionmaker,
        text_args(authorization),
        read_secret=typed(PHONE),
        send_fn=FakeSend(sessionmaker, ACCEPTED),
    )
    statuses = [{"id": "wamid.OUT.1", "status": s} for s in ("sent", "delivered")]
    async with sessionmaker() as session, session.begin():
        session.add(
            WebhookEvent(
                body_sha256="f" * 64,
                provider=Provider.D360,
                payload={"entry": [{"changes": [{"field": "messages", "value": {"statuses": statuses}}]}]},
            )
        )
    listed = dict(await show(sessionmaker))
    assert listed[authorization]["statuses_webhook"] == {"sent": 1, "delivered": 1}
    assert "recipient_hmac" not in listed[authorization]
    async with sessionmaker() as session:
        pending = await session.scalar(
            select(func.count()).select_from(WebhookEvent).where(WebhookEvent.processed_at.is_(None))
        )
    assert pending == 2  # show só lê: nada foi processado


# ---------------------------------------------------------------- send_test não contorna a autorização


def test_send_test_refuses_real_provider_in_production(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    prod = build_settings(**{**D360_DIRECT, "app_env": "production", "jwt_secret": "s" * 64})

    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("provedor não pode ser criado")

    monkeypatch.setattr(send_test, "get_settings", lambda: prod)
    monkeypatch.setattr(send_test, "run", boom)
    assert send_test.main(["--to", PHONE, "--text", BODY]) == 2
    assert "envio único autorizado" in capsys.readouterr().err
