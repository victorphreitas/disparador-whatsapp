from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from alembic.config import Config
from sqlalchemy import Connection, inspect, select, text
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
    UserRole,
)
from tests.conftest import run_alembic

INDEX = "uq_campaigns_created_by_creation_key"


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


async def test_creation_key_migration_keeps_existing_campaigns(
    db_session: AsyncSession, engine: AsyncEngine, alembic_config: Config
) -> None:
    """Sobe sem backfill, desce sem perder a campanha, e o índice só existe enquanto a chave existir."""
    user = User(email="ana@exemplo.com", name="Ana", password_hash="x", role=UserRole.ANALYST)
    db_session.add(user)
    await db_session.commit()
    user_id = user.id

    async def inspect_campaigns() -> tuple[set[str], dict[str, Any]]:
        async with engine.connect() as conn:

            def read(sync_conn: Connection) -> tuple[set[str], dict[str, Any]]:
                inspector = inspect(sync_conn)
                columns = {column["name"] for column in inspector.get_columns("campaigns")}
                indexes = {str(index["name"]): index for index in inspector.get_indexes("campaigns")}
                return columns, indexes

            return await conn.run_sync(read)

    await run_alembic(alembic_config, "downgrade", "e8f3a1b94c72")
    try:
        columns, indexes = await inspect_campaigns()
        assert not {"creation_key", "creation_fingerprint"} & columns
        assert INDEX not in indexes
        async with engine.begin() as conn:
            for name in ("Antiga 1", "Antiga 2"):
                await conn.execute(
                    text(
                        "INSERT INTO campaigns (name, wa_provider, created_by) VALUES (:name, 'mock', :user)"
                    ),
                    {"name": name, "user": user_id},
                )
    finally:
        await run_alembic(alembic_config, "upgrade", "head")

    columns, indexes = await inspect_campaigns()
    assert {"creation_key", "creation_fingerprint"} <= columns
    assert indexes[INDEX]["unique"] and indexes[INDEX]["column_names"] == ["created_by", "creation_key"]
    async with engine.connect() as conn:
        definition = await conn.scalar(
            text("SELECT pg_get_indexdef(CAST(:name AS regclass))"), {"name": INDEX}
        )
        rows = (await conn.execute(text("SELECT creation_key, creation_fingerprint FROM campaigns"))).all()
    assert "WHERE (creation_key IS NOT NULL)" in str(definition)
    assert rows == [(None, None), (None, None)]  # sem backfill, e NULL repetido não colide


# ---------------- B07.2: fila sempre com next_attempt_at ----------------

QUEUE_CHECK = "ck_campaign_recipients_queue_has_next_attempt"


@pytest.mark.parametrize("status", [RecipientStatus.QUEUED, RecipientStatus.DEFERRED])
async def test_queue_rows_require_next_attempt_at(db_session: AsyncSession, status: RecipientStatus) -> None:
    campaign, contact, template = await _seed(db_session)
    db_session.add(
        CampaignRecipient(
            campaign_id=campaign.id, contact_id=contact.id, template_id=template.id, status=status
        )
    )
    with pytest.raises(IntegrityError, match=QUEUE_CHECK):
        await db_session.flush()


@pytest.mark.parametrize(
    ("status", "next_attempt"),
    [
        (RecipientStatus.QUEUED, True),
        (RecipientStatus.DEFERRED, True),
        (RecipientStatus.DRAFT, False),
        (RecipientStatus.SENT, False),
        (RecipientStatus.CANCELLED, False),
    ],
)
async def test_queue_check_accepts_valid_rows(
    db_session: AsyncSession, status: RecipientStatus, next_attempt: bool
) -> None:
    campaign, contact, template = await _seed(db_session)
    db_session.add(
        CampaignRecipient(
            campaign_id=campaign.id,
            contact_id=contact.id,
            template_id=template.id,
            status=status,
            next_attempt_at=datetime.now(UTC) if next_attempt else None,
        )
    )
    await db_session.flush()


async def test_queue_check_cannot_be_bypassed_by_update(db_session: AsyncSession) -> None:
    campaign, contact, template = await _seed(db_session)
    recipient = CampaignRecipient(campaign_id=campaign.id, contact_id=contact.id, template_id=template.id)
    db_session.add(recipient)
    await db_session.flush()
    with pytest.raises(IntegrityError, match=QUEUE_CHECK):
        await db_session.execute(
            text("UPDATE campaign_recipients SET status = 'queued' WHERE id = :id"), {"id": recipient.id}
        )


async def test_queue_check_migration_refuses_incompatible_data_without_deleting(
    db_session: AsyncSession, engine: AsyncEngine, alembic_config: Config
) -> None:
    campaign, contact, template = await _seed(db_session)
    await db_session.commit()
    ids = {"c": campaign.id, "k": contact.id, "t": template.id}
    await run_alembic(alembic_config, "downgrade", "b07a1c2d3e4f")
    try:
        async with engine.begin() as conn:  # sem a CHECK, uma linha incompatível entra
            await conn.execute(
                text(
                    "INSERT INTO campaign_recipients (campaign_id, contact_id, template_id, status) "
                    "VALUES (:c, :k, :t, 'queued')"
                ),
                ids,
            )
        with pytest.raises(RuntimeError, match="1 linha"):
            await run_alembic(alembic_config, "upgrade", "head")

        async with engine.connect() as conn:  # nada foi apagado e a migração não ficou pela metade
            assert await conn.scalar(text("SELECT count(*) FROM campaign_recipients")) == 1
            assert await conn.scalar(text("SELECT version_num FROM alembic_version")) == "b07a1c2d3e4f"
        async with engine.begin() as conn:
            await conn.execute(text("UPDATE campaign_recipients SET next_attempt_at = now()"))
    finally:
        await run_alembic(alembic_config, "upgrade", "head")

    async with engine.connect() as conn:
        constraints = set(
            await conn.scalars(
                text("SELECT conname FROM pg_constraint WHERE conrelid = 'campaign_recipients'::regclass")
            )
        )
        indexes = set(
            await conn.scalars(
                text("SELECT indexname FROM pg_indexes WHERE tablename = 'campaign_recipients'")
            )
        )
    assert QUEUE_CHECK in constraints and "ck_campaign_recipients_valid_refs" in constraints
    assert {
        "ix_campaign_recipients_queue",
        "ix_campaign_recipients_campaign_id_status",
        "ix_campaign_recipients_contact_id_sent_at",
        "uq_campaign_recipients_campaign_id_contact_id",
        "uq_campaign_recipients_campaign_id_raw_phone",
        "uq_campaign_recipients_wamid",
    } <= indexes
