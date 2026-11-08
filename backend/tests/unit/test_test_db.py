"""Guarda do banco temporário de testes (scripts/test_db.py). Sem conexão real: o Postgres é simulado."""

from typing import Any

import pytest
from sqlalchemy.engine import make_url

from scripts import test_db
from scripts.test_db import MARKER, Refused, name_problems, new_database_name, server_problems

LOCAL = make_url("postgresql+asyncpg://u:p@127.0.0.1:5433/qualquer")


def test_new_name_follows_pattern_and_is_random() -> None:
    names = {new_database_name() for _ in range(50)}
    assert len(names) == 50
    assert all(not name_problems(name, set()) for name in names)
    assert all(name.endswith("_test") for name in names)


@pytest.mark.parametrize(
    "name",
    [
        "disparador",
        "disparador_test",
        "disparador_sandbox",
        "disparador_e2e_tmp",
        "postgres",
        "disparador_it_test",
        "disparador_it_ABCDEF123456_test",
        "disparador_it_abcdef12345_test",
        "disparador_it_abcdef123456_test2",
        "xdisparador_it_abcdef123456_test",
        "disparador_it_abcdef123456_test; DROP DATABASE disparador",
    ],
)
def test_name_rejected(name: str) -> None:
    assert name_problems(name, set())


def test_name_listed_in_env_is_protected_even_if_it_matches() -> None:
    name = "disparador_it_abcdef123456_test"
    assert not name_problems(name, set())
    assert name_problems(name, {name})


def test_protected_always_includes_fixed_names() -> None:
    assert test_db.protected_databases() >= test_db.ALWAYS_PROTECTED


@pytest.mark.parametrize("host", ["db.exemplo.com", "10.0.0.5", "0.0.0.0"])
def test_remote_server_refused(host: str) -> None:
    assert server_problems(LOCAL.set(host=host), "development")


def test_production_refused() -> None:
    assert server_problems(LOCAL, "production")
    assert not server_problems(LOCAL, "test")


def test_exported_test_url_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1/disparador_test")
    with pytest.raises(Refused, match="já exportada"):
        test_db._base_url()


class FakeConnection:
    def __init__(self, databases: dict[str, str | None]) -> None:
        self.databases = databases
        self.executed: list[str] = []

    async def fetchval(self, sql: str, name: str) -> Any:
        if sql.startswith("SELECT 1"):
            return 1 if name in self.databases else None
        return self.databases.get(name)

    async def execute(self, sql: str) -> None:
        self.executed.append(sql)

    async def close(self) -> None:
        return None


def _fake(monkeypatch: pytest.MonkeyPatch, databases: dict[str, str | None]) -> FakeConnection:
    connection = FakeConnection(databases)

    async def _connect(_url: Any, _database: str) -> FakeConnection:
        return connection

    monkeypatch.setattr(test_db, "_connect", _connect)
    return connection


NAME = "disparador_it_abcdef123456_test"


async def test_drop_requires_marker(monkeypatch: pytest.MonkeyPatch) -> None:
    connection = _fake(monkeypatch, {NAME: None})
    with pytest.raises(Refused, match="marcador"):
        await test_db._drop(LOCAL, NAME)
    connection.databases[NAME] = "outro-marcador"
    with pytest.raises(Refused, match="marcador"):
        await test_db._drop(LOCAL, NAME)
    assert connection.executed == []


async def test_drop_with_marker(monkeypatch: pytest.MonkeyPatch) -> None:
    connection = _fake(monkeypatch, {NAME: MARKER})
    await test_db._drop(LOCAL, NAME)
    assert connection.executed == [f'DROP DATABASE "{NAME}" WITH (FORCE)']


async def test_drop_missing_database_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    connection = _fake(monkeypatch, {})
    await test_db._drop(LOCAL, NAME)
    assert connection.executed == []


@pytest.mark.parametrize("name", ["disparador_test", "disparador", "disparador_e2e_tmp"])
async def test_drop_never_touches_protected_even_with_marker(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    connection = _fake(monkeypatch, {name: MARKER})
    with pytest.raises(Refused):
        await test_db._drop(LOCAL, name)
    assert connection.executed == []


async def test_create_writes_marker(monkeypatch: pytest.MonkeyPatch) -> None:
    connection = _fake(monkeypatch, {})
    await test_db._create(LOCAL, NAME)
    assert connection.executed == [
        f'CREATE DATABASE "{NAME}"',
        f"COMMENT ON DATABASE \"{NAME}\" IS '{MARKER}'",
    ]


async def test_create_refuses_existing_and_protected(monkeypatch: pytest.MonkeyPatch) -> None:
    connection = _fake(monkeypatch, {NAME: MARKER})
    with pytest.raises(Refused, match="já existe"):
        await test_db._create(LOCAL, NAME)
    with pytest.raises(Refused):
        await test_db._create(LOCAL, "disparador_test")
    assert connection.executed == []


def test_run_drops_database_even_when_pytest_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def _create(_url: Any, name: str) -> None:
        calls.append(f"create {name}")

    async def _drop(_url: Any, name: str) -> None:
        calls.append(f"drop {name}")

    class FailingProcess:
        def __init__(self, args: list[str], env: dict[str, str], cwd: Any) -> None:
            calls.append("pytest " + make_url(env["TEST_DATABASE_URL"]).database)  # type: ignore[operator]

        def wait(self) -> int:
            raise KeyboardInterrupt

        def poll(self) -> int | None:
            return None

    monkeypatch.setattr(test_db, "_base_url", lambda: LOCAL)
    monkeypatch.setattr(test_db, "_create", _create)
    monkeypatch.setattr(test_db, "_drop", _drop)
    monkeypatch.setattr(test_db.subprocess, "Popen", FailingProcess)
    with pytest.raises(KeyboardInterrupt):
        test_db._run([])
    created, ran, dropped = calls
    name = created.removeprefix("create ")
    assert ran == f"pytest {name}"
    assert dropped == f"drop {name}"
    assert not name_problems(name, set())


def test_usage_without_command() -> None:
    assert test_db.main([]) == 64
