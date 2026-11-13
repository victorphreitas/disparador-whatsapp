"""Atribuição de respostas (revisão da D15, 13/11/2026) com cópias SINTÉTICAS dos casos da campanha 8.

Envio só pelo MockProvider, eventos gravados como o receptor grava e processados pelo processador real. Nenhum
dado real: telefones, wamids e textos são sintéticos. Casos:
- texto sem citação 3 min depois do lembrete (caso real 1 da campanha 8) → inferida, nunca confirmada;
- reação com reaction.message_id = wamid da campanha → vínculo comprovado, só em "Reagiram";
- dois envios de campanhas diferentes ao mesmo contato → ambígua, aguarda revisão;
- mensagem anterior à campanha, fora da janela, citando outro assunto, ou com outra mensagem nossa no meio;
- duas mensagens do mesmo contato e webhook repetido → o contato conta uma vez;
- revisão pelo usuário (confirmar, rejeitar), com auditoria e sem dupla contagem.
"""

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
import respx
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.db import create_sessionmaker
from app.models import AuditLog, Campaign, CampaignRecipient, Contact, Message, Template, User
from app.models.enums import (
    AttributionSource,
    CampaignStatus,
    Correlation,
    Provider,
    RecipientStatus,
    UserRole,
)
from app.providers.mock import meta_envelope
from app.schemas.funnel import FunnelOut
from app.services.funnel import compute_funnel
from app.services.templates import sync_templates, template_fingerprint
from app.workers.sender import Sender
from tests.conftest import MakeUser, auth_headers
from tests.integration.test_event_processor import PHONE as EP_PHONE
from tests.integration.test_event_processor import (
    count,
    echo_env,
    get,
    loaded,
    message_by_wamid,
    processor,
    reply_env,
    run_all,
    sent_campaign,
    status_env,
    store,
    ts,
)
from tests.integration.test_worker import NOW, OFERTA_PARAMS, Clock, CountingProvider, _Source, drain

PHONE = EP_PHONE  # o mesmo dos envelopes sintéticos (reply_env, status_env)
OTHER = "5521987000002"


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
            "event_max_attempts": 3,
            "event_retry_base_seconds": 15,
            "event_rematch_seconds": 60,
            "event_rematch_hours": 48,
            "attribution_window_days": 7,
            "inferred_reply_window_hours": 24,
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


@pytest.fixture(autouse=True)
def no_real_http() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        yield router


# ---------------- montagem ----------------


def reaction_env(
    message_id: str, at: Any, target: str | None, emoji: str = "👍", wa_id: str = PHONE
) -> dict[str, Any]:
    reaction: dict[str, Any] = {"emoji": emoji}
    if target is not None:
        reaction["message_id"] = target
    message = {"from": wa_id, "id": message_id, "timestamp": ts(at), "type": "reaction", "reaction": reaction}
    contact = {"profile": {"name": "Contato Sintético"}, "wa_id": wa_id}
    return meta_envelope({"contacts": [contact], "messages": [message]})


async def second_campaign(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    template: Template,
    phone: str,
    *,
    sent_at: Any = NOW,
) -> CampaignRecipient:
    """Outra campanha ao MESMO contato (o contato já existe), enviada pelo sender real."""
    contact = (await db_session.scalars(select(Contact).where(Contact.phone_e164 == phone))).one()
    campaign = Campaign(
        name="Segunda",
        wa_provider=Provider.MOCK,
        created_by=owner.id,
        status=CampaignStatus.RUNNING,
        template_fingerprints={str(template.id): template_fingerprint(template)},
    )
    db_session.add(campaign)
    await db_session.flush()
    db_session.add(
        CampaignRecipient(
            campaign_id=campaign.id,
            contact_id=contact.id,
            template_id=template.id,
            params=OFERTA_PARAMS,
            status=RecipientStatus.QUEUED,
            next_attempt_at=sent_at,
        )
    )
    await db_session.commit()
    await drain(Sender(sessionmaker, CountingProvider(settings), settings, clock=Clock(sent_at)))
    (row,) = (await loaded(db_session, campaign.id)).values()
    return row


async def delivered(sessionmaker: async_sessionmaker[AsyncSession], recipient: CampaignRecipient) -> None:
    await store(sessionmaker, status_env(recipient.wamid, "delivered", NOW + timedelta(seconds=6)))


async def funnel(session: AsyncSession, campaign_id: int, settings: Settings) -> FunnelOut:
    campaign = await get(session, Campaign, campaign_id)
    return await compute_funnel(session, campaign, settings, now=NOW + timedelta(days=1))


def run(settings: Settings, sessionmaker: async_sessionmaker[AsyncSession], days: int = 9) -> Any:
    return run_all(processor(sessionmaker, settings, now=NOW + timedelta(days=days)))


# ---------------- casos ----------------


async def test_unquoted_text_minutes_after_the_reminder_is_inferred_never_confirmed(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    # Caso real 1 da campanha 8 (cópia sintética): lembrete entregue, texto sem citação 3 min depois.
    campaign, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    await delivered(sessionmaker, recipient)
    await store(sessionmaker, reply_env("wamid.IN.N", NOW + timedelta(minutes=3), body="Sessão de fotos??"))
    await run(settings, sessionmaker)

    message = await message_by_wamid(db_session, "wamid.IN.N")
    assert message.correlation is Correlation.INFERRED
    assert message.attribution_source is AttributionSource.TIME_WINDOW
    assert message.candidate_recipient_id == recipient.id and message.campaign_recipient_id is None
    assert not message.needs_review
    row = await get(db_session, CampaignRecipient, recipient.id)
    assert row.replied_at is None and row.outcome is None and not row.delivery_inferred

    result = await funnel(db_session, campaign.id, settings)
    assert result.stages.replied.count == 0  # nunca como confirmação direta
    replies = result.replies
    assert replies.confirmed.count == 0 and replies.inferred.count == 1 and replies.identified.count == 1
    assert replies.inferred.of == "delivered" and replies.inferred.rate == 1.0
    assert replies.ambiguous.messages == 0 and replies.reacted.count == 0
    assert result.stages.interest.count == 0 and result.stages.photos.count == 0  # resposta não é interesse
    assert result.weakly_related_replies.count == 0


async def test_reaction_to_the_campaign_message_is_proven_and_counts_only_as_reacted(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    assert recipient.wamid is not None
    await store(sessionmaker, reaction_env("wamid.IN.R", NOW + timedelta(minutes=13), recipient.wamid))
    await store(sessionmaker, reaction_env("wamid.IN.R2", NOW + timedelta(minutes=14), "wamid.DO.APP"))
    await run(settings, sessionmaker)

    reaction = await message_by_wamid(db_session, "wamid.IN.R")
    assert reaction.correlation is Correlation.STRONG
    assert reaction.attribution_source is AttributionSource.REACTION
    assert reaction.campaign_recipient_id == recipient.id
    assert reaction.body == "👍" and reaction.context_wamid == recipient.wamid
    # Reação a uma mensagem que não é de campanha: guardada, sem atribuição.
    other = await message_by_wamid(db_session, "wamid.IN.R2")
    assert other.correlation is Correlation.NONE and other.campaign_recipient_id is None
    assert other.context_wamid == "wamid.DO.APP"

    row = await get(db_session, CampaignRecipient, recipient.id)
    # Reação prova que viu (entrega inferida), mas não é resposta nem desfecho.
    assert row.replied_at is None and row.outcome is None and row.delivery_inferred
    await delivered(sessionmaker, recipient)
    await run(settings, sessionmaker)
    result = await funnel(db_session, campaign.id, settings)
    assert result.replies.reacted.count == 1 and result.replies.reacted.rate == 1.0
    assert result.stages.replied.count == 0 and result.replies.inferred.count == 0
    assert result.stages.interest.count == 0


async def test_removed_reaction_keeps_the_emoji_empty_and_the_contact_counted_once(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    await delivered(sessionmaker, recipient)
    await store(sessionmaker, reaction_env("wamid.IN.R1", NOW + timedelta(minutes=1), recipient.wamid, "❤️"))
    await store(sessionmaker, reaction_env("wamid.IN.R3", NOW + timedelta(minutes=2), recipient.wamid, "😂"))
    await store(sessionmaker, reaction_env("wamid.IN.R4", NOW + timedelta(minutes=3), recipient.wamid, ""))
    await run(settings, sessionmaker)
    removed = await message_by_wamid(db_session, "wamid.IN.R4")
    assert removed.body is None and removed.correlation is Correlation.STRONG
    assert (await funnel(db_session, campaign.id, settings)).replies.reacted.count == 1


async def test_two_campaigns_to_the_same_contact_make_the_reply_ambiguous(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    first_campaign, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    first = recipients[PHONE]
    second = await second_campaign(
        db_session, sessionmaker, settings, owner, oferta, PHONE, sent_at=NOW + timedelta(minutes=30)
    )
    await store(sessionmaker, reply_env("wamid.IN.AMB", NOW + timedelta(hours=1), body="quanto custa?"))
    await run(settings, sessionmaker)

    message = await message_by_wamid(db_session, "wamid.IN.AMB")
    assert message.correlation is Correlation.AMBIGUOUS and message.needs_review
    assert message.review_reason == "multiple_campaigns"
    assert sorted(message.candidate_recipient_ids or []) == sorted([first.id, second.id])
    assert message.candidate_recipient_id is None and message.campaign_recipient_id is None
    for campaign_id in (first_campaign.id, second.campaign_id):
        result = await funnel(db_session, campaign_id, settings)
        assert result.replies.ambiguous.messages == 1 and result.replies.ambiguous.contacts == 1
        assert result.replies.inferred.count == 0 and result.stages.replied.count == 0


async def test_message_before_the_campaign_out_of_window_or_quoting_another_subject_is_not_attributed(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    campaign, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    await store(sessionmaker, reply_env("wamid.IN.BEFORE", NOW - timedelta(hours=1), body="oi"))
    await store(sessionmaker, reply_env("wamid.IN.30H", NOW + timedelta(hours=30), body="e aí?"))
    await store(sessionmaker, reply_env("wamid.IN.8D", NOW + timedelta(days=8), body="oi de novo"))
    await store(sessionmaker, echo_env("wamid.ECHO.OLD", NOW - timedelta(days=1)))
    await store(
        sessionmaker,
        reply_env(
            "wamid.IN.CTX", NOW + timedelta(minutes=5), context="wamid.ECHO.OLD", body="sobre o boleto"
        ),
    )
    await run(settings, sessionmaker)

    before = await message_by_wamid(db_session, "wamid.IN.BEFORE")
    assert before.correlation is Correlation.NONE and before.candidate_recipient_id is None
    late = await message_by_wamid(db_session, "wamid.IN.30H")
    assert late.correlation is Correlation.WEAK and late.candidate_recipient_id == recipient.id
    far = await message_by_wamid(db_session, "wamid.IN.8D")
    assert far.correlation is Correlation.NONE
    quoted = await message_by_wamid(db_session, "wamid.IN.CTX")
    assert quoted.correlation is Correlation.NONE and quoted.review_reason == "context_not_campaign"
    assert quoted.candidate_recipient_id is None
    result = await funnel(db_session, campaign.id, settings)
    assert result.replies.inferred.count == 0 and result.replies.ambiguous.messages == 0
    assert result.weakly_related_replies.count == 1


async def test_our_own_message_between_send_and_reply_makes_it_ambiguous(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    await store(sessionmaker, echo_env("wamid.ECHO.MID", NOW + timedelta(minutes=10)))
    await run(settings, sessionmaker)
    await store(sessionmaker, reply_env("wamid.IN.MID", NOW + timedelta(minutes=20), body="pode ser amanhã"))
    await run(settings, sessionmaker)
    message = await message_by_wamid(db_session, "wamid.IN.MID")
    assert message.correlation is Correlation.AMBIGUOUS and message.review_reason == "outbound_after_campaign"
    assert message.candidate_recipient_ids == [recipient.id] and message.needs_review


async def test_two_messages_and_a_repeated_webhook_count_the_contact_once(
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    owner: User,
    oferta: Template,
) -> None:
    phones = [PHONE, OTHER]
    campaign, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta, phones)
    for phone in phones:
        await store(sessionmaker, status_env(recipients[phone].wamid, "delivered", NOW, wa_id=phone))
    first = reply_env("wamid.IN.M1", NOW + timedelta(minutes=3), body="Sessão de fotos??")
    await store(sessionmaker, first)
    await store(sessionmaker, first, variant=2)  # mesmo JSON, outros bytes: retransmissão
    await store(sessionmaker, reply_env("wamid.IN.M2", NOW + timedelta(minutes=4), body="que horas?"))
    await run(settings, sessionmaker)

    assert await count(db_session, Message, Message.wamid == "wamid.IN.M1") == 1
    result = await funnel(db_session, campaign.id, settings)
    assert result.replies.inferred.count == 1 and result.replies.identified.count == 1
    assert result.replies.inferred.rate == 0.5


# ---------------- revisão pelo usuário (API) ----------------


async def test_inbox_shows_the_attribution_and_a_user_confirms_with_audit(
    client: AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    test_settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    campaign, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    await delivered(sessionmaker, recipient)
    await store(sessionmaker, reply_env("wamid.IN.OK", NOW + timedelta(minutes=3), body="Sessão de fotos??"))
    await run(settings, sessionmaker)
    message = await message_by_wamid(db_session, "wamid.IN.OK")
    operator = await make_user(UserRole.OPERATOR)
    headers = auth_headers(operator, test_settings)

    page = await client.get(f"/conversations/{message.conversation_id}/messages", headers=headers)
    assert page.status_code == 200
    item = next(m for m in page.json()["items"] if m["id"] == message.id)
    attribution = item["attribution"]
    assert attribution["state"] == "inferred" and attribution["reviewable"] is True
    assert attribution["source"] == "time_window"
    assert attribution["campaign"]["campaign_id"] == campaign.id
    assert [c["campaign_recipient_id"] for c in attribution["candidates"]] == [recipient.id]
    sent = next(m for m in page.json()["items"] if m["direction"] == "out")
    assert sent["attribution"] is None

    url = f"/messages/{message.id}/attribution"
    assert (await client.post(url, json={"decision": "confirm"})).status_code == 401
    response = await client.post(
        url, json={"decision": "confirm", "reason": "pergunta do lembrete"}, headers=headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["correlation"] == "manual" and body["attribution"]["state"] == "confirmed_by_user"
    assert body["attribution"]["source"] == "operator" and body["attribution"]["reviewable"] is False

    stored = await message_by_wamid(db_session, "wamid.IN.OK")
    assert stored.campaign_recipient_id == recipient.id and stored.attribution_reviewed_by_id == operator.id
    row = await get(db_session, CampaignRecipient, recipient.id)
    assert row.replied_at == NOW + timedelta(minutes=3) and row.outcome is None
    audit = (
        await db_session.scalars(select(AuditLog).where(AuditLog.action == "message.attribution_confirmed"))
    ).one()
    assert audit.user_id == operator.id and audit.data["campaign_id"] == campaign.id
    assert audit.data["from"] == "inferred" and audit.data["reason"] == "pergunta do lembrete"

    result = await funnel(db_session, campaign.id, settings)
    assert result.stages.replied.count == 1 and result.replies.confirmed_by_user == 1
    assert result.replies.confirmed_direct == 0 and result.replies.inferred.count == 0
    assert result.replies.identified.count == 1 and result.stages.no_outcome.count == 1

    # Idempotente: repetir a confirmação (duplo clique) devolve o mesmo estado, sem nova auditoria nem
    # dupla contagem; decisão diferente da tomada é recusada.
    again = await client.post(url, json={"decision": "confirm"}, headers=headers)
    assert again.status_code == 200 and again.json()["attribution"]["state"] == "confirmed_by_user"
    same = await client.post(
        url, json={"decision": "confirm", "campaign_recipient_id": recipient.id}, headers=headers
    )
    assert same.status_code == 200
    assert await count(db_session, AuditLog, AuditLog.action == "message.attribution_confirmed") == 1
    flip = await client.post(url, json={"decision": "reject"}, headers=headers)
    assert flip.status_code == 409 and flip.json()["error"]["code"] == "attribution_already_reviewed"
    assert (await funnel(db_session, campaign.id, settings)).stages.replied.count == 1


async def test_user_picks_the_campaign_of_an_ambiguous_reply_or_rejects_an_inferred_one(
    client: AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    test_settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    first_campaign, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    first = recipients[PHONE]
    second = await second_campaign(
        db_session, sessionmaker, settings, owner, oferta, PHONE, sent_at=NOW + timedelta(minutes=30)
    )
    for row in (first, second):
        await store(sessionmaker, status_env(row.wamid, "delivered", NOW + timedelta(minutes=31)))
    await store(sessionmaker, reply_env("wamid.IN.AMB2", NOW + timedelta(hours=1), body="quanto custa?"))
    await run(settings, sessionmaker)
    message = await message_by_wamid(db_session, "wamid.IN.AMB2")
    headers = auth_headers(await make_user(UserRole.ANALYST), test_settings)
    url = f"/messages/{message.id}/attribution"

    missing = await client.post(url, json={"decision": "confirm"}, headers=headers)
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "attribution_recipient_required"
    stranger = await client.post(
        url, json={"decision": "confirm", "campaign_recipient_id": 999999}, headers=headers
    )
    assert stranger.status_code == 409
    chosen = await client.post(
        url, json={"decision": "confirm", "campaign_recipient_id": second.id}, headers=headers
    )
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["attribution"]["campaign"]["campaign_id"] == second.campaign_id

    picked = await funnel(db_session, second.campaign_id, settings)
    assert picked.stages.replied.count == 1 and picked.replies.ambiguous.messages == 0
    other = await funnel(db_session, first_campaign.id, settings)
    assert other.stages.replied.count == 0 and other.replies.ambiguous.messages == 0

    # Rejeitar uma inferida: sai das métricas e fica registrada.
    await store(sessionmaker, reply_env("wamid.IN.REJ", NOW + timedelta(days=3), wa_id=PHONE, body="engano"))
    await run(settings, sessionmaker)
    # Duas candidatas só na janela longa: fica como possível, sem candidata única e sem revisão obrigatória;
    # um usuário pode escolher uma delas ou rejeitar.
    weak = await message_by_wamid(db_session, "wamid.IN.REJ")
    assert weak.correlation is Correlation.WEAK and weak.candidate_recipient_id is None
    assert weak.candidate_recipient_ids == [second.id, first.id] and not weak.needs_review
    assert weak.review_reason == "multiple_campaigns_long_window"
    page = await client.get(f"/conversations/{weak.conversation_id}/messages", headers=headers)
    item = next(m for m in page.json()["items"] if m["id"] == weak.id)["attribution"]
    assert item["state"] == "possible" and item["campaign"] is None and item["reviewable"] is True
    assert [c["campaign_recipient_id"] for c in item["candidates"]] == [second.id, first.id]
    third = await second_campaign(
        db_session, sessionmaker, settings, owner, oferta, PHONE, sent_at=NOW + timedelta(days=5)
    )
    await store(sessionmaker, reply_env("wamid.IN.REJ2", NOW + timedelta(days=5, minutes=2), body="não era"))
    await run(settings, sessionmaker)
    inferred = await message_by_wamid(db_session, "wamid.IN.REJ2")
    assert inferred.correlation is Correlation.INFERRED and inferred.candidate_recipient_id == third.id
    rejected = await client.post(
        f"/messages/{inferred.id}/attribution",
        json={"decision": "reject", "reason": "outro assunto"},
        headers=headers,
    )
    assert rejected.status_code == 200 and rejected.json()["attribution"]["state"] == "rejected"
    repeated = await client.post(
        f"/messages/{inferred.id}/attribution", json={"decision": "reject"}, headers=headers
    )
    assert repeated.status_code == 200
    assert (await funnel(db_session, third.campaign_id, settings)).replies.inferred.count == 0
    assert await count(db_session, AuditLog, AuditLog.action == "message.attribution_rejected") == 1


async def test_proven_replies_and_reactions_are_not_reviewable(
    client: AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    test_settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    _, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    await store(sessionmaker, reply_env("wamid.IN.Q", NOW + timedelta(minutes=1), context=recipient.wamid))
    await store(sessionmaker, reaction_env("wamid.IN.RX", NOW + timedelta(minutes=2), recipient.wamid))
    await run(settings, sessionmaker)
    headers = auth_headers(await make_user(UserRole.OPERATOR), test_settings)
    for wamid, state in (("wamid.IN.Q", "confirmed"), ("wamid.IN.RX", "reaction")):
        message = await message_by_wamid(db_session, wamid)
        page = await client.get(f"/conversations/{message.conversation_id}/messages", headers=headers)
        item = next(m for m in page.json()["items"] if m["id"] == message.id)
        assert item["attribution"]["state"] == state and item["attribution"]["reviewable"] is False
        response = await client.post(
            f"/messages/{message.id}/attribution", json={"decision": "reject"}, headers=headers
        )
        assert response.status_code == 409
    assert (
        await client.post("/messages/999999/attribution", json={"decision": "reject"}, headers=headers)
    ).status_code == 404


async def test_messages_classified_before_the_migration_keep_their_level_and_remain_reviewable(
    client: AsyncClient,
    db_session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    test_settings: Settings,
    owner: User,
    oferta: Template,
    make_user: MakeUser,
) -> None:
    # Como as linhas antigas da campanha 8 ficam depois da migration (só schema): fraca com
    # candidate_recipient_id, sem candidate_recipient_ids nem attribution_source; reação antiga como fraca,
    # com body vazio.
    campaign, recipients = await sent_campaign(db_session, sessionmaker, settings, owner, oferta)
    recipient = recipients[PHONE]
    await delivered(sessionmaker, recipient)
    await store(sessionmaker, reply_env("wamid.IN.OLD", NOW + timedelta(minutes=3), body="Sessão de fotos??"))
    await store(sessionmaker, reaction_env("wamid.IN.OLDRX", NOW + timedelta(minutes=4), recipient.wamid))
    await run(settings, sessionmaker)
    for wamid in ("wamid.IN.OLD", "wamid.IN.OLDRX"):
        legacy = await message_by_wamid(db_session, wamid)
        legacy.correlation = Correlation.WEAK
        legacy.candidate_recipient_id = recipient.id
        legacy.campaign_recipient_id = None
        legacy.candidate_recipient_ids = None
        legacy.attribution_source = None
        legacy.review_reason = None
        if wamid == "wamid.IN.OLDRX":
            legacy.body = None
            legacy.context_wamid = None
    await db_session.commit()

    result = await funnel(db_session, campaign.id, settings)
    assert result.replies.inferred.count == 0 and result.replies.reacted.count == 0  # nada reclassificado
    assert result.weakly_related_replies.count == 2 and result.stages.replied.count == 0

    headers = auth_headers(await make_user(UserRole.OPERATOR), test_settings)
    old_text = await message_by_wamid(db_session, "wamid.IN.OLD")
    page = await client.get(f"/conversations/{old_text.conversation_id}/messages", headers=headers)
    old_reaction = await message_by_wamid(db_session, "wamid.IN.OLDRX")
    items = {m["id"]: m for m in page.json()["items"]}
    text_attr = items[old_text.id]["attribution"]
    assert (
        text_attr["state"] == "possible" and text_attr["source"] is None and text_attr["reviewable"] is True
    )
    assert text_attr["campaign"]["campaign_recipient_id"] == recipient.id
    assert [c["campaign_recipient_id"] for c in text_attr["candidates"]] == [recipient.id]
    reaction = items[old_reaction.id]
    assert reaction["body"] == "👍"  # emoji lido do evento guardado, só para exibição
    assert reaction["attribution"]["reviewable"] is False

    refused = await client.post(
        f"/messages/{reaction['id']}/attribution", json={"decision": "confirm"}, headers=headers
    )
    assert refused.status_code == 409  # reação nunca é confirmada como resposta
    stored = await message_by_wamid(db_session, "wamid.IN.OLDRX")
    assert stored.body is None and stored.correlation is Correlation.WEAK  # exibição não regrava

    confirmed = await client.post(
        f"/messages/{old_text.id}/attribution", json={"decision": "confirm"}, headers=headers
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["attribution"]["state"] == "confirmed_by_user"
    after = await funnel(db_session, campaign.id, settings)
    assert after.stages.replied.count == 1 and after.replies.confirmed_by_user == 1
    assert after.weakly_related_replies.count == 1
