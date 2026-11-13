"""Fixtures globais. Os testes usam SEMPRE o banco de TEST_DATABASE_URL (CLAUDE.md, regra 2)."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

import pytest
from alembic.config import Config
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from alembic import command
from app import models  # noqa: F401  # registra as tabelas no Base.metadata (TRUNCATE)
from app.core.config import BACKEND_DIR, Settings, get_settings
from app.core.db import Base, create_engine, create_sessionmaker, get_session
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models import User
from app.models.enums import UserRole
from scripts import test_db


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
    # O fixture `engine` apaga o schema public: só roda no banco temporário criado por scripts/test_db.py.
    problems = test_db.name_problems(database, test_db.protected_databases())
    if problems:
        pytest.exit(
            "Banco de testes recusado: "
            + " ".join(problems)
            + " Rode `make test` (banco temporário isolado).",
            returncode=2,
        )
    # Ritmo do número (M1b) liberado nos testes em geral, para a suíte não ficar lenta: os testes do limitador
    # (test_throughput.py) ligam a coexistência e os limites reais explicitamente.
    return settings.model_copy(
        update={
            "app_env": "test",
            "database_url": settings.test_database_url,
            "wa_coexistence": False,
            "wa_number_rate_limit": 100_000.0,
            # Cerca de ritmo (M1b.1) larga nos testes em geral: hooks lentos de teste não viram RATE_DEFERRED.
            "wa_rate_max_start_lag_ms": 60_000.0,
            # Os testes de histórico processam envelopes `history` pelo processador; a separação operacional
            # (padrão false) é testada à parte, em test_event_processor_history_split.py.
            "event_processor_include_history": True,
            # Sem pausa do número no 429 nos testes em geral (o limitador usa o relógio real do Postgres);
            # test_go_live_controls.py liga a pausa explicitamente.
            "wa_rate_limit_cooldown_seconds": 0.0,
        }
    )


@pytest.fixture(scope="session")
def alembic_config(test_settings: Settings) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    # "%" precisa ser escapado no ConfigParser.
    config.set_main_option("sqlalchemy.url", test_settings.database_url.get_secret_value().replace("%", "%%"))
    config.attributes["configure_logger"] = False
    return config


async def run_alembic(config: Config, action: str, revision: str) -> None:
    """O env.py usa asyncio.run(); por isso roda numa thread, fora do loop dos testes."""
    func = command.upgrade if action == "upgrade" else command.downgrade
    await asyncio.to_thread(func, config, revision)


@pytest.fixture(scope="session")
async def engine(test_settings: Settings, alembic_config: Config) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(test_settings.database_url.get_secret_value())
    expected = make_url(test_settings.database_url.get_secret_value()).database
    # Schema sempre do zero, aplicado pelas migrações (o mesmo caminho da produção).
    async with engine.begin() as conn:
        # A conexão efetiva, não a URL, decide: o banco precisa ser o esperado e ter o marcador da criação.
        row = (
            await conn.execute(
                text(
                    "SELECT current_database() AS name, shobj_description(oid, 'pg_database') AS marker "
                    "FROM pg_database WHERE datname = current_database()"
                )
            )
        ).one()
        if row.name != expected or row.marker != test_db.MARKER:
            pytest.exit(
                f"Banco {row.name!r} sem o marcador de banco temporário: nada foi apagado.", returncode=2
            )
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
    await run_alembic(alembic_config, "upgrade", "head")
    yield engine
    await engine.dispose()


async def truncate_all(engine: AsyncEngine) -> None:
    tables = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
async def db_session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """Sessão real (pode dar commit); as tabelas são limpas ao final de cada teste."""
    async with create_sessionmaker(engine)() as session:
        try:
            yield session
        finally:
            await session.rollback()
    await truncate_all(engine)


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


# ---------------- usuários e autenticação ----------------

DEFAULT_PASSWORD = "senha-forte-123"

MakeUser = Callable[..., Awaitable[User]]


@pytest.fixture
def make_user(db_session: AsyncSession) -> MakeUser:
    counter = 0

    async def _make(
        role: UserRole = UserRole.OPERATOR,
        *,
        email: str | None = None,
        password: str = DEFAULT_PASSWORD,
        is_active: bool = True,
    ) -> User:
        nonlocal counter
        counter += 1
        user = User(
            email=email or f"{role.value}{counter}@exemplo.com",
            name=f"{role.value.title()} {counter}",
            password_hash=hash_password(password),
            role=role,
            is_active=is_active,
        )
        db_session.add(user)
        await db_session.commit()
        return user

    return _make


def auth_headers(user: User, settings: Settings) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role, settings)}"}
