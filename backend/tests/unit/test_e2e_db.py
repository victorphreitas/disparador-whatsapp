"""Regras do guarda do banco descartável. Nenhum destes testes abre conexão: _connect é substituído."""

import json
import shlex
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy.engine import make_url

from scripts import e2e_db
from scripts.e2e_db import DATABASE, Refused, heartbeat_problem, main, target_problems

SAFE_URL = f"postgresql+asyncpg://u:segredo@localhost:5433/{DATABASE}"
DEV_URL = "postgresql+asyncpg://u:segredo@localhost:5433/disparador"


def problems(**overrides: Any) -> list[str]:
    arguments: dict[str, Any] = {
        "url": SAFE_URL,
        "environment_url": SAFE_URL,
        "protected": {"disparador", "disparador_test"},
        "app_env": "development",
        "wa_provider": "mock",
        "mock_emit_webhooks": False,
        "provider_keys_loaded": False,
    }
    return target_problems(**{**arguments, **overrides})


def test_accepts_the_disposable_database() -> None:
    assert problems() == []


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"environment_url": None}, id="variavel_ausente"),
        pytest.param({"environment_url": "  "}, id="variavel_vazia"),
        pytest.param({"url": "", "environment_url": ""}, id="url_vazia"),
        pytest.param({"url": DEV_URL, "environment_url": DEV_URL}, id="desenvolvimento"),
        pytest.param({"environment_url": DEV_URL}, id="ambiente_difere_do_settings"),
        pytest.param({"url": "nao-e-url", "environment_url": "nao-e-url"}, id="url_invalida"),
        pytest.param({"protected": set()}, id="dev_desconhecido"),
        pytest.param({"protected": {DATABASE}}, id="nome_protegido"),
        pytest.param({"app_env": "production"}, id="producao"),
        pytest.param({"wa_provider": "meta"}, id="provedor_real"),
        pytest.param({"wa_provider": "d360"}, id="provedor_360dialog"),
        pytest.param({"mock_emit_webhooks": True}, id="webhook_do_mock_ligado"),
        pytest.param({"provider_keys_loaded": True}, id="chave_real_carregada"),
        pytest.param(
            {
                "url": SAFE_URL.replace("localhost", "db.exemplo.com"),
                "environment_url": SAFE_URL.replace("localhost", "db.exemplo.com"),
            },
            id="servidor_remoto",
        ),
        pytest.param(
            {
                "url": SAFE_URL.replace(DATABASE, "disparador_outro_tmp"),
                "environment_url": SAFE_URL.replace(DATABASE, "disparador_outro_tmp"),
            },
            id="outro_descartavel",
        ),
    ],
)
def test_refuses_anything_else(overrides: dict[str, Any]) -> None:
    found = problems(**overrides)

    assert found
    assert "segredo" not in " ".join(found)


# ---------------- env ----------------


def exported(output: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in output.splitlines():
        name, _, value = line.removeprefix("export ").partition("=")
        values[name] = shlex.split(value)[0] if value else ""
    return values


def test_env_pins_the_disposable_target_and_disables_external_traffic(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(e2e_db, "_settings", lambda: SimpleNamespace(database_url=SecretStr(DEV_URL)))

    assert main(["env"]) == 0
    values = exported(capsys.readouterr().out)

    assert make_url(values["DATABASE_URL"]).database == DATABASE
    assert values["WA_PROVIDER"] == "mock"
    assert values["MOCK_EMIT_WEBHOOKS"] == "false"
    assert values["MOCK_WEBHOOK_TARGET"] == "http://127.0.0.1:8002/webhooks/whatsapp"
    assert values["D360_API_KEY"] == ""
    assert values["META_ACCESS_TOKEN"] == ""
    assert values["FRONTEND_ORIGIN"] == "http://localhost:5174"
    assert not any("8001" in value for value in values.values())


def test_env_refuses_an_already_exported_database_url(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", DEV_URL)

    assert main(["env"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "segredo" not in captured.err


# ---------------- conexões falsas ----------------


class FakeConnection:
    def __init__(self, log: list[str], heartbeat: str | None = None) -> None:
        self.log = log
        self.heartbeat = heartbeat

    async def execute(self, sql: str) -> None:
        self.log.append(sql)

    async def fetchval(self, sql: str, *args: Any) -> str | None:
        self.log.append(sql)
        return self.heartbeat

    async def close(self) -> None:
        pass


def fake_database(
    monkeypatch: pytest.MonkeyPatch, *, check_ok: bool = True, heartbeat: str | None = None
) -> list[str]:
    """Substitui alvo, verificação e conexão. Devolve o registro do que foi executado."""
    log: list[str] = []

    async def check(url: Any) -> None:
        log.append("check")
        if not check_ok:
            raise Refused("a conexão efetiva caiu em outro banco.")

    async def connect(url: Any, database: str) -> FakeConnection:
        log.append(f"connect {database}")
        return FakeConnection(log, heartbeat)

    monkeypatch.setattr(e2e_db, "_validated_target", lambda: make_url(SAFE_URL))
    monkeypatch.setattr(e2e_db, "_check", check)
    monkeypatch.setattr(e2e_db, "_connect", connect)
    monkeypatch.setattr(e2e_db, "WORKER_CHECK_SECONDS", 0.0)
    return log


def heartbeat(pid: Any, at: datetime | str | None = None) -> str:
    moment = at if at is not None else datetime.now(UTC)
    return json.dumps({"pid": pid, "at": moment if isinstance(moment, str) else moment.isoformat()})


# ---------------- drop ----------------


def test_drop_checks_the_database_before_removing_it(monkeypatch: pytest.MonkeyPatch) -> None:
    log = fake_database(monkeypatch)

    assert main(["drop"]) == 0

    assert log[0] == "check"
    assert log[1:] == ["connect postgres", f'DROP DATABASE "{DATABASE}" WITH (FORCE)']


def test_drop_never_runs_when_the_check_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    log = fake_database(monkeypatch, check_ok=False)

    assert main(["drop"]) == 2

    assert log == ["check"]


def test_drop_never_runs_on_a_refused_target(monkeypatch: pytest.MonkeyPatch) -> None:
    log = fake_database(monkeypatch)

    def refuse() -> Any:
        raise Refused("banco 'disparador' não é o descartável esperado.")

    monkeypatch.setattr(e2e_db, "_validated_target", refuse)

    assert main(["drop"]) == 2
    assert log == []


# ---------------- worker-check ----------------


def test_worker_check_accepts_its_own_recent_heartbeat(monkeypatch: pytest.MonkeyPatch) -> None:
    log = fake_database(monkeypatch, heartbeat=heartbeat(4321))

    assert main(["worker-check", "4321"]) == 0
    assert log[:2] == ["check", f"connect {DATABASE}"]


def test_worker_check_reads_only_the_disposable_database(monkeypatch: pytest.MonkeyPatch) -> None:
    log = fake_database(monkeypatch, check_ok=False, heartbeat=heartbeat(4321))

    assert main(["worker-check", "4321"]) == 2
    assert log == ["check"]


@pytest.mark.parametrize(
    "stored",
    [
        pytest.param(None, id="sem_heartbeat"),
        pytest.param(heartbeat(9999), id="outro_pid"),
        pytest.param(heartbeat(4321, datetime.now(UTC) - timedelta(minutes=5)), id="antigo"),
    ],
)
def test_worker_check_refuses_after_the_deadline(monkeypatch: pytest.MonkeyPatch, stored: str | None) -> None:
    fake_database(monkeypatch, heartbeat=stored)

    assert main(["worker-check", "4321"]) == 2


@pytest.mark.parametrize("argument", [[], ["abc"], ["-1"], ["12", "34"]])
def test_worker_check_requires_a_numeric_pid(argument: list[str]) -> None:
    assert main(["worker-check", *argument]) == 64


NOW = datetime(2026, 11, 2, 18, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        pytest.param(None, "nenhum heartbeat", id="ausente"),
        pytest.param("{", "ilegível", id="json_invalido"),
        pytest.param("[1]", "ilegível", id="nao_e_objeto"),
        pytest.param(heartbeat(1, NOW), "outro processo", id="outro_pid"),
        pytest.param(heartbeat("4321", NOW), "outro processo", id="pid_texto"),
        pytest.param(heartbeat(4321, "ontem"), "horário", id="horario_invalido"),
        pytest.param(heartbeat(4321, "2026-11-02T18:00:00"), "fuso", id="sem_fuso"),
        pytest.param(heartbeat(4321, NOW - timedelta(seconds=61)), "antigo", id="antigo"),
        pytest.param(heartbeat(4321, NOW + timedelta(seconds=61)), "antigo", id="futuro"),
    ],
)
def test_heartbeat_problem_explains_the_refusal(stored: str | None, expected: str) -> None:
    problem = heartbeat_problem(stored, 4321, NOW)

    assert problem is not None
    assert expected in problem


def test_heartbeat_problem_accepts_a_fresh_heartbeat_of_the_same_pid() -> None:
    assert heartbeat_problem(heartbeat(4321, NOW - timedelta(seconds=30)), 4321, NOW) is None


# ---------------- modo --webhooks (M2) ----------------

WEBHOOKS = {
    "mock_emit_webhooks": True,
    "event_processor_enabled": True,
    "webhooks_mode": True,
    "webhook_target": "http://127.0.0.1:8002/webhooks/whatsapp",
}


def test_webhooks_mode_accepts_simulated_webhooks_to_the_disposable_api() -> None:
    assert problems(**WEBHOOKS) == []


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"event_processor_enabled": True}, id="processador_sem_modo"),
        pytest.param({**WEBHOOKS, "webhooks_mode": False}, id="webhooks_sem_modo"),
        pytest.param(
            {**WEBHOOKS, "webhook_target": "http://127.0.0.1:8001/webhooks/whatsapp"}, id="sandbox_8001"
        ),
        pytest.param(
            {**WEBHOOKS, "webhook_target": "https://exemplo.ngrok.app/webhooks/whatsapp"}, id="tunel"
        ),
        pytest.param({**WEBHOOKS, "wa_provider": "d360"}, id="modo_com_provedor_real"),
        pytest.param({**WEBHOOKS, "provider_keys_loaded": True}, id="modo_com_chave_real"),
        pytest.param({**WEBHOOKS, "url": DEV_URL, "environment_url": DEV_URL}, id="modo_no_desenvolvimento"),
    ],
)
def test_webhooks_mode_never_relaxes_the_other_rules(overrides: dict[str, Any]) -> None:
    assert problems(**overrides)


def test_env_webhooks_enables_processor_with_a_fresh_token(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(e2e_db, "_settings", lambda: SimpleNamespace(database_url=SecretStr(DEV_URL)))

    assert main(["env", "--webhooks"]) == 0
    first = exported(capsys.readouterr().out)
    assert main(["env", "--webhooks"]) == 0
    second = exported(capsys.readouterr().out)

    assert make_url(first["DATABASE_URL"]).database == DATABASE
    assert (first["MOCK_EMIT_WEBHOOKS"], first["EVENT_PROCESSOR_ENABLED"], first["E2E_WEBHOOKS"]) == (
        "true",
    ) * 3
    assert first["MOCK_WEBHOOK_TARGET"] == "http://127.0.0.1:8002/webhooks/whatsapp"
    assert first["WA_PROVIDER"] == "mock" and first["D360_API_KEY"] == ""
    assert len(first["WEBHOOK_BASIC_PASS"]) >= 32
    assert first["WEBHOOK_BASIC_PASS"] != second["WEBHOOK_BASIC_PASS"]


def test_env_without_flag_keeps_processor_off(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(e2e_db, "_settings", lambda: SimpleNamespace(database_url=SecretStr(DEV_URL)))
    assert main(["env"]) == 0
    values = exported(capsys.readouterr().out)
    assert (values["MOCK_EMIT_WEBHOOKS"], values["EVENT_PROCESSOR_ENABLED"], values["E2E_WEBHOOKS"]) == (
        "false",
    ) * 3


@pytest.mark.parametrize("argv", [["env", "--webhook"], ["env", "--webhooks", "x"]])
def test_env_rejects_unknown_options(argv: list[str]) -> None:
    assert main(argv) == 64
