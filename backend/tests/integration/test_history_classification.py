"""M8.0: classificação segura do histórico e idempotência histórico × ao vivo.

Banco temporário, dados fictícios.

- Mensagem do histórico sem `from` (ou com sinais ambíguos) fica com direção desconhecida, em revisão;
  nunca vira saída do negócio.
- Opt-out do contato ou de direção desconhecida → candidato pendente; mensagem do negócio nunca gera
  candidato;
  nada cria consentimento nem supressão.
- Histórico não produz efeito comercial: funil, desfecho, janela, last_inbound_at, bloqueio técnico,
  consentimento.
- Mesmo wamid pelo histórico e ao vivo: uma linha só. Ao vivo depois → a linha é promovida e o efeito ao vivo
  acontece uma vez. Histórico depois → nada muda.
"""

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import (
    CampaignRecipient,
    Contact,
    Conversation,
    Message,
    Outcome,
    Suppression,
    SuppressionCandidate,
    Template,
    User,
    WaEvent,
)
from app.models.enums import (
    CandidateStatus,
    MessageDirection,
    MessageOrigin,
    OptInStatus,
    UserRole,
    WaEventResult,
)
from app.services.history_direction import CONFLICT, FROM_MISSING, FROM_UNRECOGNIZED
from app.services.templates import sync_templates
from tests.conftest import MakeUser
from tests.integration.test_event_processor import (
    LATER,
    NOW,
    PHONE,
    count,
    echo_env,
    get,
    history_env,
    message_by_wamid,
    processor,
    reply_env,
    run_all,
    sent_campaign,
    store,
    ts,
)
from tests.integration.test_worker import _Source

BUSINESS = "5521900000000"  # MOCK_DISPLAY_NUMBER, o display_phone_number dos envelopes sintéticos
OLD = NOW - timedelta(days=40)


@pytest.fixture
def settings(test_settings: Settings) -> Settings:
    return test_settings.model_copy(
        update={
            "wa_provider": "mock",
            "mock_emit_webhooks": False,
            "send_rate_per_second": 10_000.0,
            "messaging_limit_24h": 10_000,
            "send_window_days": ["mon", "tue", "wed", "thu", "fri", "sat"],
            "marketing_frequency_cap_days": 0,
            "event_processor_enabled": True,
        }
    )


@pytest.fixture
def sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return create_sessionmaker(engine)


@pytest.fixture
async def oferta(db_session: AsyncSession) -> Template:
    await sync_templates(db_session, _Source())
    await db_session.commit()
    return (await db_session.scalars(select(Template).where(Template.name == "oferta_produto"))).one()


@pytest.fixture
async def owner(make_user: MakeUser) -> User:
    return await make_user(UserRole.ANALYST)


def msg(message_id: str, body: str, *, sender: str | None, to: str | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {"id": message_id, "timestamp": ts(OLD), "type": "text", "text": {"body": body}}
    if sender is not None:
        item["from"] = sender
    if to is not None:
        item["to"] = to
    return item


def without_business_number(envelope: dict[str, Any]) -> dict[str, Any]:
    # Só o número do negócio some; o phone_number_id fica (sem ele o canal não tem prova, M8.2: quarentena).
    del envelope["entry"][0]["changes"][0]["value"]["metadata"]["display_phone_number"]
    return envelope


async def results(session: AsyncSession) -> dict[str, tuple[WaEventResult, str | None]]:
    rows = await session.execute(select(WaEvent.wamid, WaEvent.result, WaEvent.detail))
    return {wamid: (result, detail) for wamid, result, detail in rows.all() if wamid}


async def candidates(session: AsyncSession) -> list[SuppressionCandidate]:
    statement = select(SuppressionCandidate).execution_options(populate_existing=True)
    return list((await session.scalars(statement)).all())


# ---------------- direção ----------------


async def test_history_without_from_is_unknown_and_its_opt_out_is_kept(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await store(sessionmaker, history_env(PHONE, [msg("wamid.H.NOFROM", "SAIR", sender=None)]))
    await run_all(processor(sessionmaker, settings))

    message = await message_by_wamid(db_session, "wamid.H.NOFROM")
    assert message.direction is MessageDirection.UNKNOWN  # antes: virava saída do negócio
    assert message.needs_review and message.review_reason == FROM_MISSING
    [candidate] = await candidates(db_session)
    assert candidate.status is CandidateStatus.PENDING and candidate.message_id == message.id
    contact = await get(db_session, Contact, candidate.contact_id)
    assert contact.opt_in_status is OptInStatus.UNKNOWN  # nenhum consentimento criado
    assert await count(db_session, Suppression) == 0  # candidato não é supressão
    assert (await results(db_session))["wamid.H.NOFROM"] == (
        WaEventResult.NEEDS_REVIEW,
        "history_opt_out_candidate_unknown_direction",
    )


async def test_direction_is_set_only_with_proof(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await store(
        sessionmaker,
        history_env(
            PHONE,
            [
                msg("wamid.H.IN", "Tem o tamanho M?", sender=PHONE),
                msg("wamid.H.OUT", "Temos sim!", sender=BUSINESS),
                msg("wamid.H.OUT_TO", "Separei para você", sender=BUSINESS, to=PHONE),
                msg("wamid.H.OUT_SAIR", "Responda SAIR para não receber", sender=BUSINESS),
                msg("wamid.H.OUT_SAIR2", "SAIR", sender=BUSINESS, to=PHONE),
                msg("wamid.H.OTHER", "Oi", sender="5521987000099"),
                msg("wamid.H.CONFLICT", "Oi", sender=PHONE, to=PHONE),
                msg("wamid.H.NOFROM", "Obrigado", sender=None),
            ],
        ),
    )
    await run_all(processor(sessionmaker, settings))

    expected = {
        "wamid.H.IN": (MessageDirection.IN, None),
        "wamid.H.OUT": (MessageDirection.OUT, None),
        "wamid.H.OUT_TO": (MessageDirection.OUT, None),
        "wamid.H.OUT_SAIR": (MessageDirection.OUT, None),
        "wamid.H.OUT_SAIR2": (MessageDirection.OUT, None),
        "wamid.H.OTHER": (MessageDirection.UNKNOWN, FROM_UNRECOGNIZED),
        "wamid.H.CONFLICT": (MessageDirection.UNKNOWN, CONFLICT),
        "wamid.H.NOFROM": (MessageDirection.UNKNOWN, FROM_MISSING),
    }
    for wamid, (direction, reason) in expected.items():
        message = await message_by_wamid(db_session, wamid)
        assert (message.direction, message.review_reason, message.needs_review) == (
            direction,
            reason,
            reason is not None,
        ), wamid
        assert message.origin is MessageOrigin.HISTORY
    assert await candidates(db_session) == []  # "SAIR" do negócio nunca é opt-out do contato
    by_wamid = await results(db_session)
    assert by_wamid["wamid.H.NOFROM"] == (WaEventResult.NEEDS_REVIEW, FROM_MISSING)
    assert by_wamid["wamid.H.OUT_SAIR2"] == (WaEventResult.RECORDED, "history_out")


async def test_without_the_business_number_nothing_is_assumed_outbound(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await store(
        sessionmaker,
        without_business_number(
            history_env(
                PHONE, [msg("wamid.H.B", "SAIR", sender=BUSINESS), msg("wamid.H.C", "Oi", sender=PHONE)]
            )
        ),
    )
    await run_all(processor(sessionmaker, settings))

    business = await message_by_wamid(db_session, "wamid.H.B")
    assert business.direction is MessageDirection.UNKNOWN and business.review_reason == FROM_UNRECOGNIZED
    assert (await message_by_wamid(db_session, "wamid.H.C")).direction is MessageDirection.IN
    [candidate] = await candidates(db_session)  # na dúvida, o "SAIR" segura o marketing até a conciliação
    assert candidate.status is CandidateStatus.PENDING


# ---------------- sem efeito comercial ----------------


async def test_history_has_no_commercial_effect(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    blocked_until = NOW + timedelta(days=20)
    await db_session.execute(
        update(Contact).where(Contact.id == recipient.contact_id).values(delivery_blocked_until=blocked_until)
    )
    await db_session.commit()
    before = await get(db_session, Contact, recipient.contact_id)
    consent = (before.opt_in_status, before.opt_in_at)
    # Datas DEPOIS do envio: mesmo assim o histórico não é resposta à campanha.
    after_send = ts(LATER)
    await store(
        sessionmaker,
        history_env(
            PHONE,
            [
                {"from": PHONE, "id": "wamid.H.R1", "timestamp": after_send, "type": "text",
                 "text": {"body": "Quero comprar"}},
                {"from": PHONE, "id": "wamid.H.R2", "timestamp": after_send, "type": "button",
                 "button": {"payload": "x", "text": "Parar promoções"}},
                {"id": "wamid.H.R3", "timestamp": after_send, "type": "text", "text": {"body": "PARAR"}},
            ],
        ),
    )  # fmt: skip
    await run_all(processor(sessionmaker, settings))

    row = await get(db_session, CampaignRecipient, recipient.id)
    assert row.replied_at is None and row.outcome is None and not row.delivery_inferred
    assert await count(db_session, Outcome) == 0
    contact = await get(db_session, Contact, recipient.contact_id)
    assert contact.last_inbound_at is None
    assert contact.delivery_blocked_until == blocked_until  # mensagem antiga não libera o bloqueio técnico
    assert (contact.opt_in_status, contact.opt_in_at) == consent
    conversation = (await db_session.scalars(select(Conversation))).one()
    assert conversation.window_expires_at is None and conversation.unread_count == 0
    assert await count(db_session, Suppression) == 0
    pending = await candidates(db_session)
    assert len(pending) == 2 and {c.status for c in pending} == {CandidateStatus.PENDING}  # botão e "PARAR"
    assert all(
        m.campaign_recipient_id is None and m.candidate_recipient_id is None and m.correlation is None
        for m in (await db_session.scalars(select(Message).where(Message.origin == MessageOrigin.HISTORY)))
    )


# ---------------- idempotência histórico × ao vivo ----------------


async def test_live_first_then_history_changes_nothing(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await store(sessionmaker, reply_env("wamid.SAME.1", OLD, body="SAIR"))
    await run_all(processor(sessionmaker, settings))
    await store(sessionmaker, history_env(PHONE, [msg("wamid.SAME.1", "SAIR", sender=None)]))
    await run_all(processor(sessionmaker, settings))

    message = await message_by_wamid(db_session, "wamid.SAME.1")
    assert (message.origin, message.direction, message.needs_review) == (
        MessageOrigin.API,
        MessageDirection.IN,
        False,
    )
    assert await count(db_session, Message) == 1
    assert await count(db_session, Suppression) == 1
    assert await candidates(db_session) == []
    history_event = (
        await db_session.scalars(select(WaEvent).where(WaEvent.event_key == "hi:wamid.SAME.1"))
    ).one()
    assert history_event.detail == "history_duplicate_of_live"


async def test_history_first_then_live_promotes_and_applies_once(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    await store(sessionmaker, history_env(PHONE, [msg("wamid.SAME.2", "SAIR", sender=None)]))
    await run_all(processor(sessionmaker, settings))
    history_row = await message_by_wamid(db_session, "wamid.SAME.2")
    assert history_row.direction is MessageDirection.UNKNOWN

    for variant in (0, 1):  # o mesmo evento ao vivo em bytes diferentes
        await store(sessionmaker, reply_env("wamid.SAME.2", OLD, body="SAIR"), variant=variant)
    await run_all(processor(sessionmaker, settings))

    message = await message_by_wamid(db_session, "wamid.SAME.2")
    assert message.id == history_row.id  # mesma linha, promovida
    assert (message.origin, message.direction, message.needs_review, message.review_reason) == (
        MessageOrigin.API,
        MessageDirection.IN,
        False,
        None,
    )
    live_event = (
        await db_session.scalars(select(WaEvent).where(WaEvent.event_key == "in:wamid.SAME.2"))
    ).one()
    assert message.wa_event_id == live_event.id
    assert await count(db_session, Message) == 1
    assert await count(db_session, Suppression) == 1  # o opt-out ao vivo vale, uma vez
    conversation = (await db_session.scalars(select(Conversation))).one()
    assert conversation.unread_count == 1
    [candidate] = await candidates(db_session)
    assert candidate.message_id == message.id  # a prova continua ligada à linha


async def test_echo_and_history_share_one_row(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    # echo antes do histórico
    await store(sessionmaker, echo_env("wamid.SAME.E1", OLD))
    await run_all(processor(sessionmaker, settings))
    await store(sessionmaker, history_env(PHONE, [msg("wamid.SAME.E1", "x", sender=BUSINESS, to=PHONE)]))
    # histórico antes do echo (sem `from`: desconhecida até o echo provar que é do negócio)
    await store(sessionmaker, history_env(PHONE, [msg("wamid.SAME.E2", "Oi, separei", sender=None)]))
    await run_all(processor(sessionmaker, settings))
    await store(sessionmaker, echo_env("wamid.SAME.E2", OLD))
    await run_all(processor(sessionmaker, settings))

    first = await message_by_wamid(db_session, "wamid.SAME.E1")
    second = await message_by_wamid(db_session, "wamid.SAME.E2")
    for message in (first, second):
        assert (message.origin, message.direction, message.needs_review) == (
            MessageOrigin.APP_ECHO,
            MessageDirection.OUT,
            False,
        )
    assert await count(db_session, Message) == 2


async def test_history_replays_are_applied_once(
    db_session: AsyncSession, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> None:
    item = msg("wamid.H.REPLAY", "STOP", sender=PHONE)
    await store(sessionmaker, history_env(PHONE, [item]))
    await store(sessionmaker, history_env(PHONE, [item]), variant=1)  # reentrega com bytes diferentes
    await store(
        sessionmaker, history_env(PHONE, [msg("wamid.H.OTHER2", "oi", sender=PHONE), item])
    )  # outro lote
    await run_all(processor(sessionmaker, settings))

    assert await count(db_session, Message, Message.wamid == "wamid.H.REPLAY") == 1
    assert await count(db_session, WaEvent, WaEvent.event_key == "hi:wamid.H.REPLAY") == 1
    assert len(await candidates(db_session)) == 1
