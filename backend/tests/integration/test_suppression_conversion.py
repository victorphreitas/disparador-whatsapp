"""D22.2: conversão das supressões undeliverable antigas. Banco temporário de testes, dados sintéticos."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import (
    AuditLog,
    CampaignRecipient,
    Contact,
    Conversation,
    Message,
    Outcome,
    Suppression,
    SuppressionCandidate,
    Template,
    User,
)
from app.models.enums import (
    CandidateRule,
    CandidateStatus,
    MessageDirection,
    MessageOrigin,
    MessageType,
    OptInStatus,
    OutcomeSource,
    OutcomeType,
    RecipientStatus,
    SuppressionReason,
    SuppressionSource,
    UserRole,
)
from app.services.audit import log_action
from app.services.suppression_conversion import Verdict, convert_legacy_undeliverable
from app.services.templates import sync_templates
from scripts.convert_undeliverable_suppressions import parse_args
from scripts.convert_undeliverable_suppressions import run as run_script
from tests.conftest import MakeUser
from tests.integration.test_worker import _Source, make_campaign, recipients_by_phone

NOW = datetime(2026, 11, 6, 12, 0, tzinfo=UTC)
PHONE = "5521986000001"


@pytest.fixture
async def oferta(db_session: AsyncSession) -> Template:
    await sync_templates(db_session, _Source())
    await db_session.commit()
    return (await db_session.scalars(select(Template).where(Template.name == "oferta_produto"))).one()


@pytest.fixture
async def owner(make_user: MakeUser) -> User:
    return await make_user(UserRole.ANALYST)


async def legacy(
    session: AsyncSession, owner: User, template: Template, phone: str = PHONE, *, code: int = 131026
) -> tuple[CampaignRecipient, Contact, Suppression]:
    """Estado da regra anterior: recipient FAILED 131026 + supressão undeliverable com a nota antiga."""
    campaign = await make_campaign(session, owner, template, [phone])
    recipient = (await recipients_by_phone(session, campaign.id))[phone]
    await session.execute(
        update(CampaignRecipient)
        .where(CampaignRecipient.id == recipient.id)
        .values(status=RecipientStatus.FAILED, last_error_code=code)
    )
    suppression = Suppression(
        phone_e164=phone,
        reason=SuppressionReason.UNDELIVERABLE,
        source=SuppressionSource.WEBHOOK_ERROR,
        note=f"Erro {code} no envio (recipient {recipient.id})",
    )
    session.add(suppression)
    await session.commit()
    contact = await session.get(Contact, recipient.contact_id)
    assert contact is not None
    return recipient, contact, suppression


async def run(session: AsyncSession, settings: Settings, *, apply: bool) -> Any:
    report = await convert_legacy_undeliverable(session, settings, now=NOW, apply=apply)
    await session.commit()
    return report


async def test_dry_run_reports_and_changes_nothing(
    db_session: AsyncSession, test_settings: Settings, owner: User, oferta: Template
) -> None:
    _, contact, suppression = await legacy(db_session, owner, oferta)
    report = await run(db_session, test_settings, apply=False)
    assert report.counts == {"convertible": 1}
    assert [(item.suppression_id, item.contact_id) for item in report.items] == [(suppression.id, contact.id)]
    assert (await db_session.scalars(select(Suppression))).all() != []
    await db_session.refresh(contact)
    assert contact.delivery_blocked_until is None


async def test_apply_converts_to_delivery_block_with_restorable_audit(
    db_session: AsyncSession, test_settings: Settings, owner: User, oferta: Template
) -> None:
    _, contact, suppression = await legacy(db_session, owner, oferta)
    note = suppression.note
    report = await run(db_session, test_settings, apply=True)
    assert report.counts == {"convertible": 1} and report.applied
    assert (await db_session.scalars(select(Suppression))).all() == []
    await db_session.refresh(contact)
    assert contact.opt_in_status is OptInStatus.OPTED_IN  # consentimento intacto
    assert contact.delivery_block_code == 131026
    assert contact.delivery_blocked_until == NOW + timedelta(days=test_settings.undeliverable_block_days)
    [audit] = (
        await db_session.scalars(
            select(AuditLog).where(AuditLog.action == "suppression.convert_to_delivery_block")
        )
    ).all()
    assert audit.data["removed"]["note"] == note and audit.data["removed"]["phone_e164"] == PHONE
    assert audit.data["consent_changed"] is False
    # Repetir não faz nada.
    assert (await run(db_session, test_settings, apply=True)).items == []


async def _contact_opted_out(session: AsyncSession, contact: Contact, **_: Any) -> None:
    contact.opt_in_status = OptInStatus.OPTED_OUT
    contact.opted_out_at = NOW


async def _audit_opt_out(session: AsyncSession, contact: Contact, **_: Any) -> None:
    await log_action(session, None, "contact.opt_out", "contact", contact.id, {"source": "keyword"})


async def _conversation(session: AsyncSession, contact: Contact) -> int:
    conversation = Conversation(contact_id=contact.id)
    session.add(conversation)
    await session.flush()
    return conversation.id


async def _outcome_opt_out(session: AsyncSession, contact: Contact, **_: Any) -> None:
    conversation_id = await _conversation(session, contact)
    session.add(
        Outcome(
            conversation_id=conversation_id,
            contact_id=contact.id,
            type=OutcomeType.OPT_OUT,
            source=OutcomeSource.BUTTON,
        )
    )


async def _inbound_keyword(session: AsyncSession, contact: Contact, **_: Any) -> None:
    conversation_id = await _conversation(session, contact)
    session.add(
        Message(
            conversation_id=conversation_id,
            contact_id=contact.id,
            direction=MessageDirection.IN,
            origin=MessageOrigin.API,
            type=MessageType.TEXT,
            body="  sair! ",
        )
    )


async def _history_unknown_direction_keyword(session: AsyncSession, contact: Contact, **_: Any) -> None:
    # M8.0: "SAIR" do histórico sem prova de direção conta como evidência (o erro seguro é manter).
    conversation_id = await _conversation(session, contact)
    session.add(
        Message(
            conversation_id=conversation_id,
            contact_id=contact.id,
            direction=MessageDirection.UNKNOWN,
            origin=MessageOrigin.HISTORY,
            type=MessageType.TEXT,
            body="SAIR",
        )
    )


async def _history_candidate(session: AsyncSession, contact: Contact, **_: Any) -> None:
    # Mesmo descartado pelo analista: houve um pedido de saída no histórico, a linha fica para revisão humana.
    session.add(
        SuppressionCandidate(
            contact_id=contact.id, rule=CandidateRule.KEYWORD, status=CandidateStatus.DISMISSED
        )
    )


async def _error_131050(
    session: AsyncSession, contact: Contact, *, owner: User, template: Template, **_: Any
) -> None:
    await session.execute(
        update(CampaignRecipient)
        .where(CampaignRecipient.contact_id == contact.id)
        .values(last_error_code=131050)
    )


EVIDENCE = {
    "contact_opted_out": _contact_opted_out,
    "audit_contact_opt_out": _audit_opt_out,
    "outcome_opt_out": _outcome_opt_out,
    "inbound_opt_out_text": _inbound_keyword,
    "history_candidate": _history_candidate,
    "error_131050": _error_131050,
}


async def test_unknown_direction_history_opt_out_keeps_the_suppression(
    db_session: AsyncSession, test_settings: Settings, owner: User, oferta: Template
) -> None:
    _, contact, suppression = await legacy(db_session, owner, oferta)
    await _history_unknown_direction_keyword(db_session, contact)
    await db_session.commit()
    report = await run(db_session, test_settings, apply=True)
    [item] = report.items
    assert item.verdict is Verdict.KEEP_OPT_OUT_EVIDENCE and "inbound_opt_out_text" in item.evidence
    assert (await db_session.scalars(select(Suppression.id))).all() == [suppression.id]


@pytest.mark.parametrize("code", list(EVIDENCE))
async def test_suppression_with_opt_out_evidence_is_never_removed(
    code: str, db_session: AsyncSession, test_settings: Settings, owner: User, oferta: Template
) -> None:
    _, contact, suppression = await legacy(db_session, owner, oferta)
    await EVIDENCE[code](db_session, contact, owner=owner, template=oferta)
    await db_session.commit()
    report = await run(db_session, test_settings, apply=True)
    [item] = report.items
    assert item.verdict is Verdict.KEEP_OPT_OUT_EVIDENCE and code in item.evidence
    assert (await db_session.scalars(select(Suppression.id))).all() == [suppression.id]
    await db_session.refresh(contact)
    assert contact.delivery_blocked_until is None


@pytest.mark.parametrize("case", ["outra-nota", "outro-codigo", "recipient-de-outro-contato", "sem-contato"])
async def test_without_strict_131026_evidence_the_suppression_stays(
    case: str, db_session: AsyncSession, test_settings: Settings, owner: User, oferta: Template
) -> None:
    if case == "outro-codigo":
        await legacy(db_session, owner, oferta, code=131000)
        expected = Verdict.KEEP_NO_131026_EVIDENCE
    else:
        recipient, _contact, suppression = await legacy(db_session, owner, oferta)
        expected = Verdict.KEEP_NO_131026_EVIDENCE
        if case == "outra-nota":
            suppression.note = "Erro 131026 por motivo desconhecido"
        elif case == "recipient-de-outro-contato":
            other, _, _ = await legacy(db_session, owner, oferta, phone="5521986000002", code=131026)
            suppression.note = f"Erro 131026 no envio (recipient {other.id})"
        else:
            suppression.phone_e164 = "5521986000099"  # sem contato com esse telefone
            expected = Verdict.KEEP_NO_CONTACT
        await db_session.commit()
    report = await run(db_session, test_settings, apply=True)
    verdicts = {item.verdict for item in report.items if item.verdict is not Verdict.CONVERTIBLE}
    assert expected in verdicts
    remaining = (await db_session.scalars(select(Suppression.note))).all()
    assert len(remaining) >= 1


async def test_other_suppressions_are_never_considered(
    db_session: AsyncSession, test_settings: Settings, owner: User, oferta: Template
) -> None:
    db_session.add_all(
        [
            Suppression(
                phone_e164="5521986000010", reason=SuppressionReason.OPT_OUT, source=SuppressionSource.KEYWORD
            ),
            Suppression(
                phone_e164="5521986000011",
                reason=SuppressionReason.MARKETING_OPT_OUT,
                source=SuppressionSource.WEBHOOK_ERROR,
            ),
            Suppression(
                phone_e164="5521986000012",
                reason=SuppressionReason.UNDELIVERABLE,
                source=SuppressionSource.MANUAL,
            ),
        ]
    )
    await db_session.commit()
    report = await run(db_session, test_settings, apply=True)
    assert report.items == []
    assert len((await db_session.scalars(select(Suppression))).all()) == 3


async def test_script_is_dry_run_by_default_and_apply_needs_the_right_database(
    db_session: AsyncSession, test_settings: Settings, owner: User, oferta: Template, capsys: Any
) -> None:
    await legacy(db_session, owner, oferta)
    with pytest.raises(SystemExit):
        parse_args(["--apply"])  # sem --confirm-database
    assert await run_script(test_settings, parse_args([])) == 0
    out = capsys.readouterr().out
    assert '"mode": "dry-run"' in out and '"convertible": 1' in out and PHONE not in out
    assert len((await db_session.scalars(select(Suppression))).all()) == 1
    refused = await run_script(test_settings, parse_args(["--apply", "--confirm-database", "disparador"]))
    assert refused == 2 and "Recusado" in capsys.readouterr().err
    assert len((await db_session.scalars(select(Suppression))).all()) == 1
