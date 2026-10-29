from datetime import UTC, datetime, timedelta

import pytest
from alembic.config import Config
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.models import Campaign, CampaignRecipient, Contact, Template, User, WebhookEvent
from app.models.enums import (
    CampaignStatus,
    OptInStatus,
    Provider,
    RecipientStatus,
    TemplateCategory,
    TemplateStatus,
)
from tests.conftest import run_alembic


async def _seed(session: AsyncSession) -> tuple[Campaign, Contact, Template]:
    user = User(email="admin@exemplo.com", password_hash="x", name="Admin")
    contact = Contact(phone_e164="5521999998888", name="Maria")
    template = Template(
        provider=Provider.MOCK,
        name="promo_outubro",
        language="pt_BR",
        category=TemplateCategory.MARKETING,
        status=TemplateStatus.APPROVED,
    )
    session.add_all([user, contact, template])
    await session.flush()
    campaign = Campaign(name="Outubro", wa_provider=Provider.MOCK, created_by=user.id)
    session.add(campaign)
    await session.flush()
    return campaign, contact, template


async def test_defaults_are_applied(db_session: AsyncSession) -> None:
    campaign, contact, template = await _seed(db_session)
    recipient = CampaignRecipient(campaign_id=campaign.id, contact_id=contact.id, template_id=template.id)
    db_session.add(recipient)
    await db_session.commit()
    await db_session.refresh(recipient)
    await db_session.refresh(contact)

    assert campaign.status is CampaignStatus.DRAFT
    assert contact.opt_in_status is OptInStatus.UNKNOWN
    assert contact.attributes == {}
    assert recipient.status is RecipientStatus.DRAFT
    assert recipient.attempts == 0
    assert recipient.params == []
    assert recipient.created_at.tzinfo is not None


async def test_unique_campaign_contact_prevents_duplicate(db_session: AsyncSession) -> None:
    campaign, contact, template = await _seed(db_session)
    db_session.add(CampaignRecipient(campaign_id=campaign.id, contact_id=contact.id, template_id=template.id))
    await db_session.flush()

    db_session.add(CampaignRecipient(campaign_id=campaign.id, contact_id=contact.id, template_id=template.id))
    with pytest.raises(IntegrityError, match="uq_campaign_recipients_campaign_id_contact_id"):
        await db_session.flush()


async def test_unique_wamid(db_session: AsyncSession) -> None:
    campaign, contact, template = await _seed(db_session)
    other = Contact(phone_e164="5521988887777")
    db_session.add(other)
    await db_session.flush()
    for contact_id in (contact.id, other.id):
        db_session.add(
            CampaignRecipient(
                campaign_id=campaign.id, contact_id=contact_id, template_id=template.id, wamid="wamid.ABC"
            )
        )
    with pytest.raises(IntegrityError, match="uq_campaign_recipients_wamid"):
        await db_session.flush()


@pytest.mark.parametrize(
    ("table", "column", "constraint"),
    [
        ("campaign_recipients", "status", "ck_campaign_recipients_status"),
        ("campaigns", "status", "ck_campaigns_status"),
        ("templates", "category", "ck_templates_category"),
        ("contacts", "opt_in_status", "ck_contacts_opt_in_status"),
    ],
)
async def test_invalid_enum_is_rejected_by_check(
    db_session: AsyncSession, table: str, column: str, constraint: str
) -> None:
    campaign, contact, template = await _seed(db_session)
    db_session.add(CampaignRecipient(campaign_id=campaign.id, contact_id=contact.id, template_id=template.id))
    await db_session.flush()
    # SQL cru: passa por cima da validação do Python e prova que o CHECK do banco barra o valor.
    with pytest.raises(IntegrityError, match=constraint):
        await db_session.execute(text(f"UPDATE {table} SET {column} = 'banana'"))


async def test_phone_must_be_digits_only(db_session: AsyncSession) -> None:
    db_session.add(Contact(phone_e164="+5521999998888"))
    with pytest.raises(IntegrityError, match="ck_contacts_phone_e164_digits"):
        await db_session.flush()


async def test_user_email_must_be_lowercase(db_session: AsyncSession) -> None:
    db_session.add(User(email="Admin@Exemplo.com", password_hash="x", name="A"))
    with pytest.raises(IntegrityError, match="ck_users_email_lowercase"):
        await db_session.flush()


async def test_webhook_event_body_hash_is_unique(db_session: AsyncSession) -> None:
    for _ in range(2):
        db_session.add(WebhookEvent(body_sha256="a" * 64, provider=Provider.MOCK, payload={}))
    with pytest.raises(IntegrityError, match="uq_webhook_events_body_sha256"):
        await db_session.flush()


async def test_queue_query_uses_partial_index(db_session: AsyncSession) -> None:
    campaign, contact, template = await _seed(db_session)
    db_session.add(
        CampaignRecipient(
            campaign_id=campaign.id,
            contact_id=contact.id,
            template_id=template.id,
            status=RecipientStatus.QUEUED,
            next_attempt_at=datetime.now(UTC) - timedelta(seconds=1),
        )
    )
    await db_session.flush()
    await db_session.execute(text("SET LOCAL enable_seqscan = off"))
    plan = (
        await db_session.execute(
            text(
                "EXPLAIN SELECT id FROM campaign_recipients "
                "WHERE status IN ('queued', 'deferred') AND next_attempt_at <= now() "
                "ORDER BY next_attempt_at, id LIMIT 20 FOR UPDATE SKIP LOCKED"
            )
        )
    ).scalars()
    assert any("ix_campaign_recipients_queue" in line for line in plan)

    rows = await db_session.scalars(
        select(CampaignRecipient.id)
        .where(CampaignRecipient.status.in_([RecipientStatus.QUEUED, RecipientStatus.DEFERRED]))
        .with_for_update(skip_locked=True)
    )
    assert len(rows.all()) == 1


async def test_upgrade_downgrade_upgrade(engine: AsyncEngine, alembic_config: Config) -> None:
    async def table_names() -> set[str]:
        async with engine.connect() as conn:
            return set(await conn.run_sync(lambda sync_conn: inspect(sync_conn).get_table_names()))

    expected = {
        "users", "contacts", "suppressions", "templates", "campaigns", "campaign_recipients",
        "conversations", "messages", "outcomes", "webhook_events", "system_status", "audit_logs",
    }  # fmt: skip
    assert expected <= await table_names()

    await run_alembic(alembic_config, "downgrade", "base")
    assert await table_names() == {"alembic_version"}

    await run_alembic(alembic_config, "upgrade", "head")
    assert expected <= await table_names()
