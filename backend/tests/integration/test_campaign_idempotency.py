"""D38: a mesma intenção de criação produz no máximo uma campanha, mesmo com a resposta perdida."""

import asyncio
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.api.routes import campaigns as campaign_routes
from app.core.config import Settings
from app.core.db import create_sessionmaker, get_session
from app.models import AuditLog, Campaign, User
from app.models.enums import CampaignStatus, UserRole
from app.schemas.campaigns import CampaignCreate
from app.services import campaigns as campaign_service
from app.services.campaigns import CreationOutcome, creation_fingerprint
from tests.conftest import MakeUser, auth_headers

FINGERPRINT = "3c9e365997f06cf1b1f96abe85ff6ab46266a47496a9bbf55c3b790ca49b6ee4"
BODY: dict[str, Any] = {"name": "Campanha de maio", "rate_per_second": "1.50", "budget_cap_usd": "10.00"}


@pytest.fixture
def settings(test_settings: Settings, app: FastAPI) -> Settings:
    custom = test_settings.model_copy(update={"wa_provider": "mock"})
    app.state.settings = custom
    return custom


@pytest.fixture
async def analyst(make_user: MakeUser) -> User:
    return await make_user(UserRole.ANALYST)


@pytest.fixture
def headers(analyst: User, settings: Settings) -> dict[str, str]:
    return auth_headers(analyst, settings)


@pytest.fixture
async def parallel_client(app: FastAPI, engine: AsyncEngine) -> AsyncIterator[AsyncClient]:
    """Uma sessão por requisição, como em produção: é o banco que resolve a disputa."""
    sessions = create_sessionmaker(engine)

    async def _own_session() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = _own_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http_client:
        yield http_client


async def _post(
    client: AsyncClient,
    headers: dict[str, str],
    key: UUID | str,
    body: dict[str, Any] | None = None,
) -> Response:
    return await client.post(
        "/campaigns",
        headers={**headers, "Idempotency-Key": str(key)},
        json=BODY if body is None else body,
    )


async def _campaign_count(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(Campaign)) or 0


async def _audit_actions(session: AsyncSession) -> list[str]:
    return list(await session.scalars(select(AuditLog.action).order_by(AuditLog.id)))


# ---------------- contrato ----------------


async def test_first_creation_is_201_and_the_repetition_is_200_with_the_same_campaign(  # R4
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str]
) -> None:
    key = uuid4()

    first = await _post(client, headers, key)
    second = await _post(client, headers, key)

    assert (first.status_code, second.status_code) == (201, 200), second.text
    assert first.json()["id"] == second.json()["id"]
    assert await _campaign_count(db_session) == 1
    assert await _audit_actions(db_session) == ["campaign.create", "campaign.create_replayed"]


async def test_the_key_and_the_fingerprint_do_not_leave_the_api(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str]
) -> None:
    key = uuid4()

    body = (await _post(client, headers, key)).json()

    assert not {"creation_key", "creation_fingerprint"} & body.keys()
    stored = await db_session.get_one(Campaign, body["id"])
    assert stored.creation_key == key and stored.creation_fingerprint is not None
    assert len(stored.creation_fingerprint) == 64


async def test_second_request_creates_nothing_when_the_first_response_is_lost_after_commit(  # R1
    app: FastAPI,
    db_session: AsyncSession,
    headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A primeira resposta quebra depois do commit: o cliente só sabe que falhou, e repete."""
    render = campaign_routes._campaign_out
    calls = 0

    async def fail_first(session: AsyncSession, campaign: Campaign) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ConnectionResetError("resposta perdida")
        return await render(session, campaign)

    monkeypatch.setattr(campaign_routes, "_campaign_out", fail_first)
    key = uuid4()
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        lost = await _post(client, headers, key)
        retried = await _post(client, headers, key)

    assert lost.status_code == 500
    assert retried.status_code == 200, retried.text
    assert await _campaign_count(db_session) == 1
    assert (await _audit_actions(db_session)).count("campaign.create") == 1


async def test_different_payload_is_refused_and_changes_nothing(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str]
) -> None:
    key = uuid4()
    original = (await _post(client, headers, key)).json()

    refused = await _post(client, headers, key, {**BODY, "name": "Outro nome"})

    assert refused.status_code == 409
    error = refused.json()["error"]
    assert error["code"] == "idempotency_key_conflict"
    assert error["details"] == {"campaign_id": original["id"]}
    assert await _campaign_count(db_session) == 1
    current = (await client.get(f"/campaigns/{original['id']}", headers=headers)).json()
    assert current["name"] == BODY["name"]
    assert current["config_version"] == original["config_version"]
    assert current["updated_at"] == original["updated_at"]
    assert await _audit_actions(db_session) == ["campaign.create", "campaign.create_conflict"]


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ({"rate_per_second": "1.50"}, {"rate_per_second": "1.5"}),
        ({"rate_per_second": "1.5"}, {"rate_per_second": 1.5}),
        ({"budget_cap_usd": "10"}, {"budget_cap_usd": "10.00"}),
        ({"budget_cap_usd": "0"}, {"budget_cap_usd": "0.00"}),
        ({"budget_cap_usd": "20"}, {"budget_cap_usd": 20}),
        (
            {"send_window_start": "09:00", "send_window_end": "18:00"},
            {"send_window_start": "09:00:00", "send_window_end": "18:00:00"},
        ),
        ({"description": None}, {}),
        ({"button_outcomes": {}}, {}),
        (
            {"button_outcomes": {"0": "interest", "1": "rejection"}},
            {"button_outcomes": {"1": "rejection", "0": "interest"}},
        ),
    ],
)
async def test_equivalent_payloads_are_the_same_creation(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    first: dict[str, Any],
    second: dict[str, Any],
) -> None:
    key = uuid4()

    created = await _post(client, headers, key, {"name": "x", **first})
    repeated = await _post(client, headers, key, {"name": "x", **second})

    assert (created.status_code, repeated.status_code) == (201, 200), repeated.text
    assert await _campaign_count(db_session) == 1


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ({"rate_per_second": "1.5"}, {"rate_per_second": "1.51"}),
        ({"rate_per_second": "1.5"}, {}),
        ({"description": ""}, {}),
        ({"description": "a"}, {"description": "a "}),
        ({"budget_cap_usd": "0"}, {}),
        ({"button_outcomes": {"0": "interest"}}, {"button_outcomes": {"0": "rejection"}}),
    ],
)
def test_fingerprint_keeps_what_changes_the_campaign(first: dict[str, Any], second: dict[str, Any]) -> None:
    assert creation_fingerprint(CampaignCreate(name="x", **first)) != creation_fingerprint(
        CampaignCreate(name="x", **second)
    )


def test_fingerprint_is_stable_across_processes() -> None:
    """Valor fixo: uma mudança de representação não pode passar despercebida (ver creation_fingerprint)."""
    body = CampaignCreate(
        name="Coração",
        rate_per_second=Decimal("1.50"),
        budget_cap_usd=Decimal("10.00"),
        send_window_start="09:00",  # type: ignore[arg-type]
        send_window_end="18:00",  # type: ignore[arg-type]
    )
    assert creation_fingerprint(body) == FINGERPRINT


NIL_KEYS = ["00000000-0000-0000-0000-000000000000", "00000000000000000000000000000000"]


@pytest.mark.parametrize("key", [None, "", "abc", "123", "00000000-0000-0000-0000", *NIL_KEYS])
async def test_missing_or_invalid_key_is_422(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str], key: str | None
) -> None:
    sent = headers if key is None else {**headers, "Idempotency-Key": key}

    response = await client.post("/campaigns", headers=sent, json=BODY)

    assert response.status_code == 422
    assert any(error["loc"] == ["header", "Idempotency-Key"] for error in response.json()["error"]["details"])
    assert await _campaign_count(db_session) == 0


async def test_user_without_permission_gets_403_before_the_key_is_looked_at(
    client: AsyncClient, db_session: AsyncSession, make_user: MakeUser, settings: Settings
) -> None:
    operator = auth_headers(await make_user(UserRole.OPERATOR), settings)

    assert (await client.post("/campaigns", headers=operator, json=BODY)).status_code == 403
    assert (await _post(client, operator, uuid4())).status_code == 403
    assert (await client.post("/campaigns", json=BODY)).status_code == 401
    assert await _campaign_count(db_session) == 0


@pytest.mark.parametrize("key", NIL_KEYS)
async def test_nil_uuid_says_why_and_does_not_outrank_the_permission_check(
    client: AsyncClient,
    db_session: AsyncSession,
    make_user: MakeUser,
    headers: dict[str, str],
    settings: Settings,
    key: str,
) -> None:
    operator = auth_headers(await make_user(UserRole.OPERATOR), settings)

    refused = await _post(client, headers, key)

    assert refused.status_code == 422
    assert "UUID nulo" in refused.json()["error"]["details"][0]["message"]
    assert (await _post(client, operator, key)).status_code == 403
    assert await _campaign_count(db_session) == 0


async def test_the_smallest_valid_key_is_still_accepted(client: AsyncClient, headers: dict[str, str]) -> None:
    response = await _post(client, headers, "00000000-0000-0000-0000-000000000001")

    assert response.status_code == 201, response.text


async def test_demoted_user_learns_nothing_about_their_old_key(
    client: AsyncClient, db_session: AsyncSession, analyst: User, headers: dict[str, str]
) -> None:
    key = uuid4()
    await _post(client, headers, key)
    analyst.role = UserRole.OPERATOR
    await db_session.commit()

    response = await _post(client, headers, key, {**BODY, "name": "Outro"})

    assert response.status_code == 403
    assert "campaign_id" not in response.text


async def test_two_users_with_the_same_key_never_see_each_other(
    client: AsyncClient,
    db_session: AsyncSession,
    make_user: MakeUser,
    headers: dict[str, str],
    settings: Settings,
) -> None:
    other = auth_headers(await make_user(UserRole.ANALYST), settings)
    key = uuid4()

    mine = await _post(client, headers, key)
    theirs = await _post(client, other, key, {**BODY, "name": "De outra pessoa"})

    assert (mine.status_code, theirs.status_code) == (201, 201), theirs.text
    assert mine.json()["id"] != theirs.json()["id"]
    assert await _campaign_count(db_session) == 2


# ---------------- estado atual ----------------


async def test_repetition_returns_the_current_state_and_keeps_the_original_fingerprint(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str]
) -> None:
    key = uuid4()
    campaign_id = (await _post(client, headers, key)).json()["id"]
    original = await db_session.scalar(
        select(Campaign.creation_fingerprint).where(Campaign.id == campaign_id)
    )
    edited = {"name": "Editada", "rate_per_second": "3", "expected_config_version": 0}
    assert (await client.patch(f"/campaigns/{campaign_id}", headers=headers, json=edited)).status_code == 200

    repeated = await _post(client, headers, key)
    # O payload editado continua sendo outro: a impressão digital é da criação, não da campanha de agora.
    refused = await _post(client, headers, key, {**BODY, "name": "Editada", "rate_per_second": "3"})

    assert repeated.status_code == 200
    assert (repeated.json()["name"], repeated.json()["config_version"]) == ("Editada", 1)
    assert refused.status_code == 409
    assert original == await db_session.scalar(
        select(Campaign.creation_fingerprint).where(Campaign.id == campaign_id)
    )


async def test_repetition_after_cancelling_does_not_recreate_or_change_anything(
    client: AsyncClient, db_session: AsyncSession, headers: dict[str, str]
) -> None:
    key = uuid4()
    campaign_id = (await _post(client, headers, key)).json()["id"]
    cancelled = await client.post(f"/campaigns/{campaign_id}/cancel", headers=headers)
    assert cancelled.status_code == 200, cancelled.text

    repeated = await _post(client, headers, key)

    assert repeated.status_code == 200
    assert repeated.json()["status"] == "cancelled"
    assert repeated.json()["updated_at"] == cancelled.json()["updated_at"]
    assert await _campaign_count(db_session) == 1


@pytest.mark.parametrize("status", [CampaignStatus.RUNNING, CampaignStatus.SCHEDULED, CampaignStatus.PAUSED])
async def test_repetition_outside_draft_returns_the_real_state(
    client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    status: CampaignStatus,
) -> None:
    key = uuid4()
    campaign_id = (await _post(client, headers, key)).json()["id"]
    await db_session.execute(update(Campaign).where(Campaign.id == campaign_id).values(status=status))
    await db_session.commit()

    repeated = await _post(client, headers, key)

    assert repeated.status_code == 200
    assert repeated.json()["id"] == campaign_id and repeated.json()["status"] == status.value
    assert await _campaign_count(db_session) == 1


# ---------------- transação ----------------


async def test_audit_failure_rolls_the_creation_back_and_the_key_stays_usable(
    engine: AsyncEngine,
    db_session: AsyncSession,
    analyst: User,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sessions = create_sessionmaker(engine)
    key = uuid4()
    body = CampaignCreate.model_validate(BODY)
    audit = campaign_service.log_action

    async def failing_audit(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("auditoria indisponível")

    monkeypatch.setattr(campaign_service, "log_action", failing_audit)
    async with sessions() as session:
        with pytest.raises(RuntimeError):
            await campaign_service.create_idempotent(session, body, user=analyst, settings=settings, key=key)
        await session.rollback()
    assert await _campaign_count(db_session) == 0

    monkeypatch.setattr(campaign_service, "log_action", audit)
    async with sessions() as session:
        _, outcome = await campaign_service.create_idempotent(
            session, body, user=analyst, settings=settings, key=key
        )
        await session.commit()

    assert outcome is CreationOutcome.CREATED
    assert await _campaign_count(db_session) == 1
    assert await _audit_actions(db_session) == ["campaign.create"]


async def test_the_conflict_targets_only_the_key_index(
    engine: AsyncEngine, analyst: User, settings: Settings
) -> None:
    """Sem alvo, DO NOTHING esconderia qualquer constraint única; a violação de outra regra precisa subir."""
    invalid = CampaignCreate.model_construct(
        name="x",
        description=None,
        rate_per_second=None,
        send_window_start=None,
        send_window_end=None,
        budget_cap_usd=Decimal("-1"),
        button_outcomes={},
    )
    async with create_sessionmaker(engine)() as session:
        with pytest.raises(IntegrityError, match="budget_cap_non_negative"):
            await campaign_service.create_idempotent(
                session, invalid, user=analyst, settings=settings, key=uuid4()
            )
        await session.rollback()


@pytest.mark.parametrize("winner_commits", [True, False])
async def test_second_insert_waits_for_the_first_transaction(
    engine: AsyncEngine,
    db_session: AsyncSession,
    analyst: User,
    settings: Settings,
    winner_commits: bool,
) -> None:
    """Sessões independentes: quem chega depois só decide quando a transação do primeiro termina."""
    sessions = create_sessionmaker(engine)
    key = uuid4()
    body = CampaignCreate.model_validate(BODY)

    async def second() -> CreationOutcome:
        async with sessions() as session:
            _, outcome = await campaign_service.create_idempotent(
                session, body, user=analyst, settings=settings, key=key
            )
            await session.commit()
            return outcome

    async with sessions() as winner:
        await campaign_service.create_idempotent(winner, body, user=analyst, settings=settings, key=key)
        pending = asyncio.create_task(second())
        done, _ = await asyncio.wait({pending}, timeout=0.3)
        assert not done, "a segunda inserção não pode decidir antes de a primeira terminar"
        await (winner.commit() if winner_commits else winner.rollback())

    outcome = await asyncio.wait_for(pending, timeout=5)

    assert outcome is (CreationOutcome.REPLAYED if winner_commits else CreationOutcome.CREATED)
    assert await _campaign_count(db_session) == 1
    assert (await _audit_actions(db_session)).count("campaign.create") == 1


@pytest.mark.parametrize("attempt", range(5))
async def test_simultaneous_requests_create_exactly_one_campaign(  # R3
    parallel_client: AsyncClient,
    db_session: AsyncSession,
    headers: dict[str, str],
    attempt: int,
) -> None:
    key = uuid4()

    responses = await asyncio.gather(*(_post(parallel_client, headers, key) for _ in range(10)))

    assert sorted(response.status_code for response in responses) == [200] * 9 + [201]
    assert len({response.json()["id"] for response in responses}) == 1
    assert await _campaign_count(db_session) == 1
    actions = await _audit_actions(db_session)
    assert actions.count("campaign.create") == 1
    assert actions.count("campaign.create_replayed") == 9


async def test_simultaneous_different_payloads_never_create_a_second_campaign(
    parallel_client: AsyncClient, db_session: AsyncSession, headers: dict[str, str]
) -> None:
    key = uuid4()
    names = [f"Nome {index}" for index in range(6)]

    responses = await asyncio.gather(
        *(_post(parallel_client, headers, key, {**BODY, "name": name}) for name in names)
    )

    assert sorted(response.status_code for response in responses) == [201] + [409] * 5
    winner = next(response for response in responses if response.status_code == 201).json()
    assert all(
        response.json()["error"]["details"]["campaign_id"] == winner["id"]
        for response in responses
        if response.status_code == 409
    )
    assert await _campaign_count(db_session) == 1
