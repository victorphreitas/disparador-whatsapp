"""Envio único autorizado (scripts/single_send.py): uso único, destinatário fixo, T11 só no processo.

Nenhuma chamada real: o envio é um stub (send_fn) que registra o pedido. Telefones sintéticos.
"""

import argparse
import asyncio
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import AuditLog, SystemStatus
from app.models.enums import SendEndpoint
from app.providers.types import ErrorKind, ProviderError, ProviderRequestError, SendOutcome, SendResult
from scripts import single_send
from scripts.single_send import CONFIRMATION, KEY_PREFIX, Refused, authorize, parse_args, revoke, send, show
from tests.helpers import D360_DIRECT, build_settings

PHONE = "5521987650001"  # sintético
OTHER = "5521987650002"
TEMPLATE = "hello_world"
LANG = "en_US"


@pytest.fixture
def sessionmaker(engine: AsyncEngine, db_session: AsyncSession) -> async_sessionmaker[AsyncSession]:
    return create_sessionmaker(engine)  # db_session: as tabelas são limpas ao fim de cada teste


@pytest.fixture
def real() -> Settings:
    """360dialog de produção (cliente direto) com a T11 aberta: o que o contêiner do envio único recebe."""
    return build_settings(**D360_DIRECT)


@pytest.fixture
def closed() -> Settings:
    return build_settings(**{**D360_DIRECT, "wa_real_send_enabled": False})


def typed(*values: str) -> Callable[[str], str]:
    answers: Iterator[str] = iter(values)
    return lambda _prompt: next(answers)


async def make_authorization(
    settings: Settings, sessionmaker: async_sessionmaker[AsyncSession], minutes: int = 30, phone: str = PHONE
) -> str:
    return await authorize(
        settings,
        sessionmaker,
        template=TEMPLATE,
        language=LANG,
        minutes=minutes,
        read_secret=typed(phone, phone),
        confirm=typed(CONFIRMATION),
    )


def send_args(authorization: str, *extra: str) -> argparse.Namespace:
    return parse_args(
        ["send", "--authorization", authorization, "--template", TEMPLATE, "--lang", LANG, *extra]
    )


class FakeSend:
    def __init__(
        self, sessionmaker: async_sessionmaker[AsyncSession], result: SendResult | Exception
    ) -> None:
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
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


ACCEPTED = SendResult(
    outcome=SendOutcome.ACCEPTED, endpoint_used=SendEndpoint.MESSAGES, wamid="wamid.SYNTH.1", wa_id=PHONE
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


async def test_authorization_stores_no_phone_and_sends_nothing(
    closed: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    authorization = await make_authorization(closed, sessionmaker)  # T11 fechada: autorizar nunca envia
    value = await state(sessionmaker, authorization)
    assert value["state"] == "authorized" and value["recipient_last4"] == PHONE[-4:]
    assert PHONE not in str(value) and PHONE[2:] not in str(value)
    async with sessionmaker() as session:
        audit = (await session.scalars(select(AuditLog))).one()
    assert audit.action == "single_send.authorized" and PHONE not in str(audit.data)


async def test_authorization_requires_confirmation_and_matching_numbers(
    closed: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    with pytest.raises(Refused, match="confirmação"):
        await authorize(
            closed, sessionmaker, template=TEMPLATE, language=LANG, minutes=30,
            read_secret=typed(PHONE, PHONE), confirm=typed("sim"),
        )  # fmt: skip
    with pytest.raises(Refused, match="não conferem"):
        await authorize(
            closed, sessionmaker, template=TEMPLATE, language=LANG, minutes=30,
            read_secret=typed(PHONE, OTHER), confirm=typed(CONFIRMATION),
        )  # fmt: skip
    with pytest.raises(Refused, match="prazo"):
        await make_authorization(closed, sessionmaker, minutes=61)
    assert await show(sessionmaker) == []


async def test_only_one_active_authorization(
    closed: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    first = await make_authorization(closed, sessionmaker)
    with pytest.raises(Refused, match="já existe"):
        await make_authorization(closed, sessionmaker)
    await revoke(sessionmaker, first)
    await make_authorization(closed, sessionmaker)


async def test_send_refused_with_real_send_lock_closed(
    closed: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    authorization = await make_authorization(closed, sessionmaker)
    fake = FakeSend(sessionmaker, ACCEPTED)
    with pytest.raises(Refused, match="T11 fechada"):
        await send(closed, sessionmaker, send_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert fake.calls == [] and (await state(sessionmaker, authorization))["state"] == "authorized"


async def test_exactly_one_send_to_the_authorized_number(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    authorization = await make_authorization(real, sessionmaker)
    fake = FakeSend(sessionmaker, ACCEPTED)
    result = await send(real, sessionmaker, send_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert result.outcome is SendOutcome.ACCEPTED
    assert [call.to for call in fake.calls] == [PHONE]
    assert fake.calls[0].template == TEMPLATE and fake.calls[0].callback == f"single_send:{authorization}"
    assert fake.state_at_call == ["consumed"]  # commit da autorização gasta ANTES do POST
    value = await state(sessionmaker, authorization)
    assert value["state"] == "sent" and value["wamid"] == "wamid.SYNTH.1"
    with pytest.raises(Refused, match="já encerrada"):
        await send(real, sessionmaker, send_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert len(fake.calls) == 1


async def test_other_number_or_template_never_consumes(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    authorization = await make_authorization(real, sessionmaker)
    fake = FakeSend(sessionmaker, ACCEPTED)
    with pytest.raises(Refused, match="não é o autorizado"):
        await send(real, sessionmaker, send_args(authorization), read_secret=typed(OTHER), send_fn=fake)
    other_template = parse_args(
        ["send", "--authorization", authorization, "--template", "outro", "--lang", LANG]
    )
    with pytest.raises(Refused, match="template, idioma ou texto"):
        await send(real, sessionmaker, other_template, read_secret=typed(PHONE), send_fn=fake)
    assert fake.calls == [] and (await state(sessionmaker, authorization))["state"] == "authorized"
    await send(real, sessionmaker, send_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert len(fake.calls) == 1


async def test_authorization_for_another_provider_is_refused(
    sessionmaker: async_sessionmaker[AsyncSession], real: Settings
) -> None:
    authorization = await make_authorization(build_settings(), sessionmaker)  # dada com mock
    fake = FakeSend(sessionmaker, ACCEPTED)
    with pytest.raises(Refused, match="provedor mock"):
        await send(real, sessionmaker, send_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert fake.calls == []


async def test_expired_unknown_and_missing_authorizations(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeSend(sessionmaker, UNKNOWN)
    with pytest.raises(Refused, match="inexistente"):
        await send(real, sessionmaker, send_args("naoexiste"), read_secret=typed(PHONE), send_fn=fake)

    authorization = await make_authorization(real, sessionmaker)
    result = await send(real, sessionmaker, send_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert result.outcome is SendOutcome.UNKNOWN
    assert (await state(sessionmaker, authorization))["state"] == "unknown"
    with pytest.raises(Refused, match="já encerrada"):  # desconhecida nunca é repetida
        await send(real, sessionmaker, send_args(authorization), read_secret=typed(PHONE), send_fn=fake)

    expiring = await make_authorization(real, sessionmaker, minutes=1)
    async with sessionmaker() as session, session.begin():
        row = await session.get(SystemStatus, f"{KEY_PREFIX}{expiring}")
        assert row is not None
        row.value = {**row.value, "expires_at": "2026-01-01T00:00:00+00:00"}
    with pytest.raises(Refused, match="vencida"):
        await send(real, sessionmaker, send_args(expiring), read_secret=typed(PHONE), send_fn=fake)
    assert len(fake.calls) == 1


async def test_error_before_post_closes_the_authorization(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    authorization = await make_authorization(real, sessionmaker)
    fake = FakeSend(
        sessionmaker,
        ProviderRequestError(
            ProviderError(code=None, title="lista de templates indisponível", kind=ErrorKind.RETRYABLE)
        ),
    )
    with pytest.raises(Refused, match="erro antes do envio"):
        await send(real, sessionmaker, send_args(authorization), read_secret=typed(PHONE), send_fn=fake)
    assert (await state(sessionmaker, authorization))["state"] == "not_sent"


async def test_concurrent_sends_use_the_authorization_once(
    real: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    authorization = await make_authorization(real, sessionmaker)
    fake = FakeSend(sessionmaker, ACCEPTED)

    async def attempt() -> str:
        try:
            await send(real, sessionmaker, send_args(authorization), read_secret=typed(PHONE), send_fn=fake)
            return "sent"
        except Refused:
            return "refused"

    outcomes = await asyncio.gather(*(attempt() for _ in range(5)))
    assert sorted(outcomes) == ["refused"] * 4 + ["sent"]
    assert len(fake.calls) == 1


def test_main_refuses_with_lock_closed_without_touching_the_provider(
    monkeypatch: pytest.MonkeyPatch, closed: Settings
) -> None:
    monkeypatch.setattr(single_send, "get_settings", lambda: closed)

    async def never(*_args: Any, **_kwargs: Any) -> int:
        raise Refused("T11 fechada neste processo")

    monkeypatch.setattr(single_send, "_main", never)
    assert single_send.main(["send", "--authorization", "x", "--template", TEMPLATE, "--lang", LANG]) == 2
