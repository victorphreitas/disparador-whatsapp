"""Fixtures globais. Os testes usam SEMPRE o banco de TEST_DATABASE_URL (CLAUDE.md, regra 2)."""

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app import models  # noqa: F401  # registra os modelos no Base.metadata
from app.core.config import Settings, get_settings
from app.core.db import Base, create_engine, get_session
from app.main import create_app


@pytest.fixture(scope="session")
def test_settings() -> Settings:
    settings = get_settings()
    if settings.test_database_url is None:
        pytest.exit("TEST_DATABASE_URL não configurada no backend/.env", returncode=2)
    url = settings.test_database_url.get_secret_value()
    database = make_url(url).database or ""
    if not database.endswith("_test"):
        pytest.exit(
            f"TEST_DATABASE_URL deve apontar para um banco *_test (atual: {database!r})", returncode=2
        )
    return settings.model_copy(update={"app_env": "test", "database_url": settings.test_database_url})


@pytest.fixture(scope="session")
async def engine(test_settings: Settings) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(test_settings.database_url.get_secret_value())
    # Por enquanto o schema vem do metadata; o B02 troca para `alembic upgrade head`.
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
async def db_session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Sessão dentro de uma transação desfeita ao final: cada teste começa com o banco limpo."""
    async with engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            await session.close()
            await trans.rollback()


@pytest.fixture
def app(test_settings: Settings, db_session: AsyncSession) -> FastAPI:
    application = create_app(test_settings)

    async def _override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    application.dependency_overrides[get_session] = _override_session
    return application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http_client:
        yield http_client
