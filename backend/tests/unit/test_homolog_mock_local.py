"""Modo mock-local da homologação (`PULSO_HOMOLOG_MOCK_LOCAL=1`) e o atalho `PULSO_HOMOLOG_SKIP_PREFLIGHT`.

Testes negativos: toda tentativa de usar o mock-local com configuração real (provedor, credencial,
T11, volume, banco, porta, túnel, atalhos sintéticos, swap) precisa dar FALHA. Roda o `homolog.sh` com
`source` num bash isolado; a sondagem do volume, o swap, o ngrok e o `docker compose config` são
substituídos só dentro dele.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "infra" / "homolog" / "homolog.sh"
BASH = shutil.which("bash") or "/bin/bash"
UUID = "11111111-2222-3333-4444-555555555555"

HARNESS = r"""
set -euo pipefail
source "$HOMOLOG_SCRIPT"
REAL_ROOT=$FAKE_REAL_ROOT
volume_probe() {
  declare -gA VF=()
  local kv
  while IFS= read -r kv; do [[ -z "$kv" ]] || VF[${kv%%=*}]=${kv#*=}; done <<<"${FAKE_VOLUME:-}"
  [[ "${VF[target]:-}" != "@ROOT" ]] || VF[target]=$1
}
swap_active() { [[ "${FAKE_SWAP:-0}" == 1 ]]; }
ngrok_running() { [[ "${FAKE_NGROK:-0}" == 1 ]]; }
load
DC=("$FAKE_COMPOSE")
case "$1" in
  gate) FAILURES=0; MOCK_LOCAL_MODE=1; mock_local_gate; echo "FAILURES=$FAILURES" ;;
  tolerable) FAILURES=0; MOCK_LOCAL_MODE=$2; tolerable "teste"; echo "FAILURES=$FAILURES" ;;
  strict) strict_preflight ;;
  ngrok) cmd_ngrok ;;
esac
"""

GOOD_VOLUME = {
    "target": "@ROOT",
    "source": "/dev/mapper/pulso-teste",
    "fstype": "ext4",
    "options": "rw,nosuid,nodev,noexec",
    "dm_name": "pulso-teste",
    "dm_uuid": f"CRYPT-LUKS2-{UUID.replace('-', '')}-pulso-teste",
    "slaves": "loop7",
    "backing": "/var/lib/pulso-teste/teste.luks",
}

APP_ENV = """WA_PROVIDER=mock                               # mock
WA_BUSINESS_PHONE=
WA_REAL_SEND_ENABLED=false
D360_API_KEY=
D360_WEBHOOK_SIGNING_SECRET=
D360_PHONE_NUMBER_ID=
D360_WABA_ID=
D360_DIRECT_WEBHOOK_CONFIRMED=false
EVENT_PROCESSOR_ENABLED=false
"""


def good_config(root: Path) -> dict[str, Any]:
    env = {
        "WA_PROVIDER": "mock",
        "WA_REAL_SEND_ENABLED": "false",
        "APP_ENV": "production",
        "D360_API_KEY": "",
        "DATABASE_URL": "postgresql+asyncpg://pulso_app:x@postgres:5432/pulso",
    }
    services: dict[str, Any] = {n: {"environment": dict(env)} for n in ("api", "worker", "migrate", "tools")}
    services["postgres"] = {}
    services["web"] = {"ports": [{"published": "28443", "host_ip": "127.0.0.1", "target": 443}]}
    return {
        "name": "pulso-homolog",
        "services": services,
        "volumes": {"pgdata": {"driver_opts": {"device": f"{root}/pgdata"}}},
    }


@pytest.fixture
def stack(tmp_path: Path) -> dict[str, Path]:
    root = tmp_path / "mnt" / "pulso-homolog"
    (root / "config").mkdir(parents=True)
    (root / "pgdata").mkdir()
    (root / "config" / "app.env").write_text(APP_ENV)
    (root / "config" / "compose.env").write_text(
        f"PULSO_PROJECT=pulso-homolog\nPULSO_HOMOLOG_ROOT={root}\nPULSO_APP_ENV_FILE={root}/config/app.env\n"
        f"PULSO_HOMOLOG_PGDATA_DIR={root}/pgdata\nPULSO_BIND_ADDR=127.0.0.1\nPULSO_NGROK_URL=https://x.ngrok-free.app\n"
    )
    config = tmp_path / "config.json"
    config.write_text(json.dumps(good_config(root)))
    compose = tmp_path / "fake-compose"
    compose.write_text(f'#!{BASH}\ncat "{config}"\n')
    compose.chmod(0o755)
    return {"root": root, "config": config, "compose": compose}


def run(
    stack: dict[str, Path], *args: str, volume: dict[str, str] | None = None, **extra: str
) -> tuple[int, str]:
    root = stack["root"]
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/tmp"),
        "HOMOLOG_SCRIPT": str(SCRIPT),
        "PULSO_HOMOLOG_ENV": str(root / "config" / "compose.env"),
        "PULSO_HOMOLOG_LUKS_UUID": UUID,
        "PULSO_HOMOLOG_LUKS_MAPPER": "pulso-teste",
        "PULSO_HOMOLOG_LUKS_FILE": "/var/lib/pulso-teste/teste.luks",
        "FAKE_REAL_ROOT": str(root),
        "FAKE_COMPOSE": str(stack["compose"]),
        "FAKE_VOLUME": "\n".join(f"{k}={v}" for k, v in (volume or GOOD_VOLUME).items()),
        **extra,
    }
    proc = subprocess.run(
        [BASH, "-c", HARNESS, "harness", *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return proc.returncode, proc.stdout + proc.stderr


def failures(out: str) -> int:
    return int(next(line for line in out.splitlines() if line.startswith("FAILURES=")).split("=")[1])


def set_app_env(stack: dict[str, Path], text: str) -> None:
    (stack["root"] / "config" / "app.env").write_text(text)


def test_good_mock_local_configuration_passes(stack: dict[str, Path]) -> None:
    rc, out = run(stack, "gate")
    assert rc == 0 and failures(out) == 0, out
    assert "ambiente efetivo de 4 serviços" in out


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("WA_PROVIDER=mock ", "WA_PROVIDER=d360 "), "WA_PROVIDER precisa ser só mock"),
        (("WA_PROVIDER=mock ", "WA_PROVIDER=meta "), "WA_PROVIDER precisa ser só mock"),
        (("EVENT_PROCESSOR_ENABLED=false\n", "EVENT_PROCESSOR_ENABLED=false\nWA_PROVIDER=d360\n"), "só mock"),
        (("D360_API_KEY=\n", "D360_API_KEY=chave-real\n"), "D360_API_KEY preenchido"),
        (("D360_API_KEY=\n", 'D360_API_KEY="chave-real"\n'), "D360_API_KEY preenchido"),
        (("D360_API_KEY=\n", "export D360_API_KEY=chave-real\n"), "D360_API_KEY preenchido"),
        (("D360_API_KEY=\n", "  D360_API_KEY = chave-real\n"), "D360_API_KEY preenchido"),
        (
            ("D360_PHONE_NUMBER_ID=\n", "D360_PHONE_NUMBER_ID=123456789012\n"),
            "D360_PHONE_NUMBER_ID preenchido",
        ),
        (("D360_WABA_ID=\n", "D360_WABA_ID=123456789012\n"), "D360_WABA_ID preenchido"),
        (("D360_WEBHOOK_SIGNING_SECRET=\n", "D360_WEBHOOK_SIGNING_SECRET=s\n"), "SIGNING_SECRET preenchido"),
        (("WA_BUSINESS_PHONE=\n", "WA_BUSINESS_PHONE=5521987654101\n"), "WA_BUSINESS_PHONE preenchido"),
        (("EVENT_PROCESSOR_ENABLED=false\n", "META_ACCESS_TOKEN=EAAB\n"), "META_ACCESS_TOKEN preenchido"),
        (("EVENT_PROCESSOR_ENABLED=false\n", "META_APP_SECRET=s\n"), "META_APP_SECRET preenchido"),
        (("WA_REAL_SEND_ENABLED=false\n", "WA_REAL_SEND_ENABLED=true\n"), "WA_REAL_SEND_ENABLED=true"),
        (("D360_DIRECT_WEBHOOK_CONFIRMED=false", "D360_DIRECT_WEBHOOK_CONFIRMED=true"), "CONFIRMED=true"),
    ],
)
def test_real_provider_credentials_or_locks_in_app_env_fail(
    stack: dict[str, Path], change: tuple[str, str], message: str
) -> None:
    set_app_env(stack, APP_ENV.replace(*change))
    rc, out = run(stack, "gate")
    assert failures(out) >= 1 and message in out, out


@pytest.mark.parametrize(
    "flag", ["PULSO_HOMOLOG_SYNTHETIC", "PULSO_HOMOLOG_ALLOW_UNENCRYPTED", "PULSO_HOMOLOG_SKIP_PREFLIGHT"]
)
def test_synthetic_shortcuts_never_combine_with_mock_local(stack: dict[str, Path], flag: str) -> None:
    _, out = run(stack, "gate", **{flag: "1"})  # type: ignore[arg-type]
    assert failures(out) >= 1 and f"{flag} definido" in out


@pytest.mark.parametrize(
    ("volume", "message"),
    [
        ({**GOOD_VOLUME, "target": ""}, "não é um ponto de montagem"),
        ({**GOOD_VOLUME, "dm_uuid": "CRYPT-LUKS2-" + "0" * 32 + "-pulso-teste"}, "não é o LUKS2 da A6"),
        ({**GOOD_VOLUME, "backing": "/tmp/outro.luks"}, "esperado /var/lib/pulso-teste/teste.luks"),
        ({**GOOD_VOLUME, "options": "rw,relatime"}, "sem nodev,nosuid,noexec"),
    ],
)
def test_wrong_or_missing_luks_volume_fails(
    stack: dict[str, Path], volume: dict[str, str], message: str
) -> None:
    _, out = run(stack, "gate", volume=volume)
    assert failures(out) >= 1 and message in out, out


def test_other_root_project_or_pgdata_fail(stack: dict[str, Path], tmp_path: Path) -> None:
    compose = stack["root"] / "config" / "compose.env"
    original = compose.read_text()
    compose.write_text(original.replace("PULSO_PROJECT=pulso-homolog", "PULSO_PROJECT=disparador-whatsapp"))
    _, out = run(stack, "gate")
    assert "PULSO_PROJECT precisa ser pulso-homolog" in out
    compose.write_text(original.replace(f"{stack['root']}/pgdata", "/var/lib/docker/volumes/x/_data"))
    _, out = run(stack, "gate")
    assert "PULSO_HOMOLOG_PGDATA_DIR precisa ser" in out
    compose.write_text(original)
    _, out = run(stack, "gate", FAKE_REAL_ROOT=str(tmp_path / "outro"))
    assert "o mock-local só roda em" in out


def test_swap_or_ngrok_fail(stack: dict[str, Path]) -> None:
    _, out = run(stack, "gate", FAKE_SWAP="1")
    assert failures(out) >= 1 and "swap ativo" in out
    _, out = run(stack, "gate", FAKE_NGROK="1")
    assert failures(out) >= 1 and "ngrok em execução" in out


def mutate(cfg: dict[str, Any], what: str) -> None:
    worker = cfg["services"]["worker"]["environment"]
    if what == "provider":
        worker["WA_PROVIDER"] = "d360"
    elif what == "t11":
        worker["WA_REAL_SEND_ENABLED"] = "true"
    elif what == "app_env":
        worker["APP_ENV"] = "development"
    elif what == "credential":
        cfg["services"]["api"]["environment"]["D360_API_KEY"] = "chave"
    elif what == "other_db":
        worker["DATABASE_URL"] = "postgresql+asyncpg://u:p@disparador-db:5432/disparador"
    elif what == "host_db":
        worker["DATABASE_URL"] = "postgresql+asyncpg://u:p@host.docker.internal:5433/x"
    elif what == "pgdata":
        cfg["volumes"]["pgdata"]["driver_opts"]["device"] = "/var/lib/docker/volumes/x"
    elif what == "port":
        cfg["services"]["web"]["ports"][0]["host_ip"] = "0.0.0.0"
    elif what == "project":
        cfg["name"] = "disparador-whatsapp"


@pytest.mark.parametrize(
    ("what", "message"),
    [
        ("provider", "WA_PROVIDER efetivo não é mock"),
        ("t11", "WA_REAL_SEND_ENABLED efetivo não é false"),
        ("app_env", "APP_ENV efetivo não é production"),
        ("credential", "credencial de canal real no ambiente efetivo"),
        ("other_db", "DATABASE_URL não aponta para o postgres do projeto"),
        ("host_db", "DATABASE_URL não aponta para o postgres do projeto"),
        ("pgdata", "volume pgdata não é o bind"),
        ("port", "porta publicada fora do 127.0.0.1"),
        ("project", "projeto do compose não é pulso-homolog"),
    ],
)
def test_effective_compose_environment_must_be_mock_only(
    stack: dict[str, Path], what: str, message: str
) -> None:
    cfg = good_config(stack["root"])
    mutate(cfg, what)
    stack["config"].write_text(json.dumps(cfg))
    _, out = run(stack, "gate")
    assert failures(out) >= 1 and message in out, out


def test_unreadable_effective_config_fails(stack: dict[str, Path]) -> None:
    stack["config"].write_text("não é json")
    _, out = run(stack, "gate")
    assert failures(out) >= 1 and "ilegível" in out


def test_effective_check_never_prints_values(stack: dict[str, Path]) -> None:
    cfg = good_config(stack["root"])
    cfg["services"]["api"]["environment"]["D360_API_KEY"] = "VALOR-SECRETO-XYZ"
    cfg["services"]["api"]["environment"]["DATABASE_URL"] = "postgresql://u:SENHA-XYZ@outro:5432/x"
    stack["config"].write_text(json.dumps(cfg))
    _, out = run(stack, "gate")
    assert "VALOR-SECRETO-XYZ" not in out and "SENHA-XYZ" not in out


def test_only_three_preflight_failures_are_tolerated_and_only_in_mock_local() -> None:
    body = SCRIPT.read_text()
    pre = body[body.index("cmd_preflight() {") : body.index("strict_preflight() {")]
    marks = ('tolerable "', 'tolerable_copy "')
    tolerated = [line.strip() for line in pre.splitlines() if any(m in line for m in marks)]
    assert len(tolerated) == 4  # hold, GPG e as duas formas do destino de fora
    assert all(
        any(k in t for k in ("apt-mark hold", "destinatários GPG", "destino fora", "OFFSITE"))
        for t in tolerated
    )
    assert 'bad "swap ativo' in pre and 'bad "PULSO_IMAGE_TAG vazio' in pre
    assert "WA_REAL_SEND_ENABLED=true no app.env: remova (T11)" in pre


def test_tolerable_is_a_failure_outside_mock_local(stack: dict[str, Path]) -> None:
    _, out = run(stack, "tolerable", "0")
    assert failures(out) == 1 and "FALHA" in out
    _, out = run(stack, "tolerable", "1")
    assert failures(out) == 0 and "tolerado só no mock-local" in out


def test_skip_preflight_is_refused_outside_the_synthetic_check(stack: dict[str, Path]) -> None:
    rc, out = run(stack, "strict", PULSO_HOMOLOG_SKIP_PREFLIGHT="1")
    assert rc != 0 and "só vale na validação sintética" in out
    rc, out = run(stack, "strict", PULSO_HOMOLOG_SKIP_PREFLIGHT="1", PULSO_HOMOLOG_SYNTHETIC="1")
    assert rc != 0 and "só vale na validação sintética" in out
    rc, out = run(
        stack,
        "strict",
        PULSO_HOMOLOG_SKIP_PREFLIGHT="1",
        PULSO_HOMOLOG_SYNTHETIC="1",
        PULSO_HOMOLOG_ALLOW_UNENCRYPTED="1",
        PULSO_HOMOLOG_MOCK_LOCAL="1",
    )
    assert rc != 0 and "não se combinam" in out


def test_ngrok_is_refused_with_mock(stack: dict[str, Path]) -> None:
    rc, out = run(stack, "ngrok")
    assert rc != 0 and "WA_PROVIDER=mock" in out
    rc, out = run(stack, "ngrok", PULSO_HOMOLOG_MOCK_LOCAL="1")
    assert rc != 0 and "nenhum túnel público" in out
