"""Modo receive-only da homologação (`PULSO_HOMOLOG_RECEIVE_ONLY=1`) e a entrada segura `receive_config.sh`.

Testes negativos: toda configuração fora do contrato (outro provedor, sandbox, partner/HMAC, trava D10, chave
ausente ou repetida, ids trocados ou com cara de telefone, credencial Meta, T11, URL do webhook diferente do
túnel, volume, swap, ambiente efetivo do Compose) precisa dar FALHA. Só a falta dos destinatários GPG e do
destino de fora vira AVISO; o hold do Docker continua FALHA. Roda os scripts com `source` num bash isolado,
com as sondagens substituídas só dentro dele. Nenhum dado real: chave, ids e domínio são sintéticos.
"""

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "infra" / "homolog" / "homolog.sh"
CONFIG_SCRIPT = REPO / "infra" / "homolog" / "receive_config.sh"
BASH = shutil.which("bash") or "/bin/bash"
UUID = "11111111-2222-3333-4444-555555555555"
FAKE_KEY = "sintetica" + "K" * 23  # 32 caracteres, nunca uma chave real
PHONE_ID = "100000000000001"
WABA_ID = "200000000000002"
DOMAIN = "pulso-teste.ngrok-free.app"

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
cmd_preflight() { echo "PREFLIGHT_CHAMADO"; return "${FAKE_PREFLIGHT_RC:-1}"; }
load
DC=("$FAKE_COMPOSE")
case "$1" in
  gate) FAILURES=0; RECEIVE_ONLY_MODE=1; receive_only_gate; echo "FAILURES=$FAILURES" ;;
  copy) FAILURES=0; MOCK_LOCAL_MODE=$2; RECEIVE_ONLY_MODE=$3; tolerable_copy "teste"
        echo "FAILURES=$FAILURES" ;;
  hold) FAILURES=0; MOCK_LOCAL_MODE=0; RECEIVE_ONLY_MODE=1; tolerable "hold"; echo "FAILURES=$FAILURES" ;;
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

GOOD_APP = {
    "WA_PROVIDER": "d360",
    "WA_REAL_SEND_ENABLED": "false",
    "D360_BASE_URL": "https://waba-v2.360dialog.io",
    "D360_CLIENT_TYPE": "direct",
    "D360_API_KEY": FAKE_KEY,
    "D360_WEBHOOK_SIGNING_SECRET": "",
    "D360_PHONE_NUMBER_ID": PHONE_ID,
    "D360_WABA_ID": WABA_ID,
    "D360_DIRECT_WEBHOOK_CONFIRMED": "true",
    "WEBHOOK_BASIC_USER": "pulso",
    "WEBHOOK_PUBLIC_URL": f"https://{DOMAIN}/webhooks/whatsapp",
    "META_ACCESS_TOKEN": "",
    "EVENT_PROCESSOR_ENABLED": "false",
}


def app_text(**changes: str | None) -> str:
    values: dict[str, str | None] = {**GOOD_APP, **changes}
    return "".join(f"{k}={v}\n" for k, v in values.items() if v is not None)


def good_config(root: Path) -> dict[str, Any]:
    env = {
        "WA_PROVIDER": "d360",
        "WA_REAL_SEND_ENABLED": "false",
        "APP_ENV": "production",
        "D360_CLIENT_TYPE": "direct",
        "D360_BASE_URL": "https://waba-v2.360dialog.io",
        "D360_DIRECT_WEBHOOK_CONFIRMED": "true",
        "D360_API_KEY": FAKE_KEY,
        "META_ACCESS_TOKEN": "",
        "DATABASE_URL": "postgresql+asyncpg://pulso_app:x@postgres:5432/pulso",
    }
    services: dict[str, Any] = {n: {"environment": dict(env)} for n in ("api", "worker", "migrate", "tools")}
    services["postgres"] = {}
    services["web"] = {"ports": [{"published": "28090", "host_ip": "127.0.0.1", "target": 8090}]}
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
    (root / "config" / "app.env").write_text(app_text())
    (root / "config" / "compose.env").write_text(
        f"PULSO_PROJECT=pulso-homolog\nPULSO_HOMOLOG_ROOT={root}\nPULSO_APP_ENV_FILE={root}/config/app.env\n"
        f"PULSO_HOMOLOG_PGDATA_DIR={root}/pgdata\nPULSO_BIND_ADDR=127.0.0.1\nPULSO_NGROK_URL=https://{DOMAIN}\n"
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


def set_app(stack: dict[str, Path], text: str) -> None:
    (stack["root"] / "config" / "app.env").write_text(text)


def set_effective(stack: dict[str, Path], **env: str) -> None:
    cfg = good_config(stack["root"])
    cfg["services"]["worker"]["environment"].update(env)
    stack["config"].write_text(json.dumps(cfg))


# ---------------------------------------------------------------- gate


def test_good_receive_only_configuration_passes(stack: dict[str, Path]) -> None:
    rc, out = run(stack, "gate")
    assert rc == 0 and failures(out) == 0, out
    assert "D360_API_KEY preenchida" in out and "numéricos e distintos" in out
    assert "d360 direct produção, T11 false" in out


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("WA_PROVIDER", "meta", "WA_PROVIDER precisa ser d360"),
        ("WA_PROVIDER", "mock", "WA_PROVIDER precisa ser d360"),
        ("D360_BASE_URL", "https://waba-sandbox.360dialog.io", "D360_BASE_URL precisa"),
        ("D360_CLIENT_TYPE", "partner", "D360_CLIENT_TYPE precisa"),
        ("D360_DIRECT_WEBHOOK_CONFIRMED", "false", "D360_DIRECT_WEBHOOK_CONFIRMED precisa"),
        ("WEBHOOK_BASIC_USER", "outro", "WEBHOOK_BASIC_USER precisa"),
        ("D360_API_KEY", "", "D360_API_KEY vazia"),
        ("D360_API_KEY", "curta", "D360_API_KEY vazia, curta"),
        ("D360_WEBHOOK_SIGNING_SECRET", "x" * 40, "não usa HMAC"),
        ("WA_REAL_SEND_ENABLED", "true", "WA_REAL_SEND_ENABLED=true"),
        ("META_ACCESS_TOKEN", "EAAteste", "META_ACCESS_TOKEN preenchido"),
        (
            "WEBHOOK_PUBLIC_URL",
            "https://outro.ngrok-free.app/webhooks/whatsapp",
            "WEBHOOK_PUBLIC_URL precisa",
        ),
        ("WEBHOOK_PUBLIC_URL", f"https://{DOMAIN}/webhooks/outro", "WEBHOOK_PUBLIC_URL precisa"),
    ],
)
def test_out_of_contract_app_env_fails(stack: dict[str, Path], key: str, value: str, expected: str) -> None:
    set_app(stack, app_text(**{key: value}))
    _, out = run(stack, "gate")
    assert failures(out) >= 1 and expected in out, out


@pytest.mark.parametrize(
    "key", ["WA_PROVIDER", "D360_API_KEY", "D360_PHONE_NUMBER_ID", "D360_DIRECT_WEBHOOK_CONFIRMED"]
)
def test_repeated_assignment_is_ambiguous_and_fails(stack: dict[str, Path], key: str) -> None:
    set_app(stack, app_text() + f"{key}={GOOD_APP[key]}\n")
    _, out = run(stack, "gate")
    assert failures(out) >= 1, out


@pytest.mark.parametrize(
    ("phone", "waba", "expected"),
    [
        (PHONE_ID, PHONE_ID, "igual a D360_WABA_ID"),
        ("5521987654101", WABA_ID, "parece um telefone"),
        (PHONE_ID, "552187654101", "parece um telefone"),
        ("abc123", WABA_ID, "precisam ser numéricos"),
        ("", WABA_ID, "precisam ser numéricos"),
        (PHONE_ID, None, "precisam ser numéricos"),
    ],
)
def test_channel_ids_are_not_interchangeable(
    stack: dict[str, Path], phone: str, waba: str | None, expected: str
) -> None:
    set_app(stack, app_text(D360_PHONE_NUMBER_ID=phone, D360_WABA_ID=waba))
    _, out = run(stack, "gate")
    assert failures(out) >= 1 and expected in out, out


def test_ngrok_url_must_be_a_bare_https_domain(stack: dict[str, Path]) -> None:
    compose = stack["root"] / "config" / "compose.env"
    compose.write_text(compose.read_text().replace(f"https://{DOMAIN}", f"http://{DOMAIN}"))
    set_app(stack, app_text(WEBHOOK_PUBLIC_URL=f"http://{DOMAIN}/webhooks/whatsapp"))
    _, out = run(stack, "gate")
    assert failures(out) >= 1 and "PULSO_NGROK_URL precisa ser https" in out


@pytest.mark.parametrize(
    "flag",
    [
        "PULSO_HOMOLOG_SYNTHETIC",
        "PULSO_HOMOLOG_ALLOW_UNENCRYPTED",
        "PULSO_HOMOLOG_SKIP_PREFLIGHT",
        "PULSO_HOMOLOG_MOCK_LOCAL",
    ],
)
def test_other_modes_never_combine_with_receive_only(stack: dict[str, Path], flag: str) -> None:
    _, out = run(stack, "gate", **{flag: "1"})  # type: ignore[arg-type]
    assert failures(out) >= 1 and f"{flag} definido" in out


def test_wrong_volume_root_or_swap_fail(stack: dict[str, Path], tmp_path: Path) -> None:
    _, out = run(stack, "gate", volume={**GOOD_VOLUME, "fstype": "tmpfs"})
    assert failures(out) >= 1
    _, out = run(stack, "gate", volume={**GOOD_VOLUME, "dm_uuid": "CRYPT-LUKS2-outro-pulso-teste"})
    assert failures(out) >= 1
    _, out = run(stack, "gate", FAKE_SWAP="1")
    assert failures(out) >= 1 and "swap ativo" in out
    _, out = run(stack, "gate", FAKE_REAL_ROOT=str(tmp_path / "outro"))
    assert failures(out) >= 1 and "só roda em" in out


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({"WA_PROVIDER": "mock"}, "WA_PROVIDER efetivo não é d360"),
        ({"WA_REAL_SEND_ENABLED": "true"}, "WA_REAL_SEND_ENABLED efetivo não é false"),
        ({"APP_ENV": "development"}, "APP_ENV efetivo não é production"),
        ({"D360_BASE_URL": "https://waba-sandbox.360dialog.io"}, "D360_BASE_URL efetivo"),
        ({"D360_DIRECT_WEBHOOK_CONFIRMED": "false"}, "D360_DIRECT_WEBHOOK_CONFIRMED efetivo"),
        ({"D360_API_KEY": ""}, "D360_API_KEY efetiva vazia"),
        ({"META_ACCESS_TOKEN": "EAAteste"}, "credencial Meta"),
        ({"DATABASE_URL": "postgresql+asyncpg://u:p@disparador-db:5432/x"}, "DATABASE_URL não aponta"),
    ],
)
def test_effective_compose_environment_is_checked(
    stack: dict[str, Path], env: dict[str, str], expected: str
) -> None:
    set_effective(stack, **env)
    _, out = run(stack, "gate")
    assert failures(out) >= 1 and expected in out, out


def test_effective_port_outside_loopback_fails(stack: dict[str, Path]) -> None:
    cfg = good_config(stack["root"])
    cfg["services"]["web"]["ports"][0]["host_ip"] = "0.0.0.0"
    stack["config"].write_text(json.dumps(cfg))
    _, out = run(stack, "gate")
    assert failures(out) >= 1 and "fora do 127.0.0.1" in out


def test_gate_never_prints_secrets_or_ids(stack: dict[str, Path]) -> None:
    _, out = run(stack, "gate")
    assert FAKE_KEY not in out and PHONE_ID not in out and WABA_ID not in out


# ---------------------------------------------------------------- tolerâncias e túnel


def test_only_copy_checks_are_tolerated_in_receive_only(stack: dict[str, Path]) -> None:
    _, out = run(stack, "copy", "0", "1")
    assert failures(out) == 0 and "RISCO ACEITO no receive-only" in out
    _, out = run(stack, "copy", "0", "0")
    assert failures(out) == 1
    _, out = run(stack, "hold")  # o hold do Docker continua FALHA no receive-only
    assert failures(out) == 1


def test_preflight_tolerates_only_gpg_and_offsite_in_receive_only() -> None:
    body = SCRIPT.read_text()
    pre = body[body.index("cmd_preflight() {") : body.index("strict_preflight() {")]
    copy = [line for line in pre.splitlines() if 'tolerable_copy "' in line]
    hold = [line for line in pre.splitlines() if 'tolerable "' in line]
    assert len(copy) == 3 and all(("GPG" in t) or ("destino fora" in t) or ("OFFSITE" in t) for t in copy)
    assert len(hold) == 1 and "apt-mark hold" in hold[0]


def test_ngrok_requires_the_full_preflight(stack: dict[str, Path]) -> None:
    rc, out = run(stack, "ngrok", FAKE_PREFLIGHT_RC="1")
    assert rc != 0 and "PREFLIGHT_CHAMADO" in out and "nada foi iniciado" in out
    rc, out = run(stack, "ngrok", PULSO_HOMOLOG_SKIP_PREFLIGHT="1")
    assert rc != 0 and "nenhum túnel público" in out


# ---------------------------------------------------------------- receive_config.sh

CONFIG_HARNESS = r"""
set -euo pipefail
source "$CONFIG_SCRIPT"
mount_source() { printf '%s' "$FAKE_SOURCE"; }
main
"""


@pytest.fixture
def cfgdir(tmp_path: Path) -> Path:
    d = tmp_path / "config"
    d.mkdir()
    (d / "app.env").write_text(
        "WA_PROVIDER=mock                               # comentário\nD360_API_KEY=\nD360_API_KEY=\n"
        "D360_DIRECT_WEBHOOK_CONFIRMED=false            # D10\nWEBHOOK_BASIC_PASS=" + "a" * 64 + "\n"
        "EVENT_PROCESSOR_ENABLED=false\n"
    )
    (d / "compose.env").write_text("PULSO_PROJECT=pulso-homolog\nPULSO_NGROK_URL=\n")
    for f in ("app.env", "compose.env"):
        (d / f).chmod(0o600)
    return d


def configure(cfgdir: Path, answers: list[str], source: str = "/dev/mapper/pulso-homolog") -> tuple[int, str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "CONFIG_SCRIPT": str(CONFIG_SCRIPT),
        "PULSO_RC_CONFIG_DIR": str(cfgdir),
        "FAKE_SOURCE": source,
    }
    proc = subprocess.run(
        [BASH, "-c", CONFIG_HARNESS],
        env=env,
        input="".join(a + "\n" for a in answers),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return proc.returncode, proc.stdout + proc.stderr


def parse(path: Path) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out.setdefault(k, []).append(v)
    return out


def test_receive_config_writes_the_contract_without_echoing_the_key(cfgdir: Path) -> None:
    rc, out = configure(cfgdir, [f"https://{DOMAIN}/", PHONE_ID, WABA_ID, FAKE_KEY, FAKE_KEY])
    assert rc == 0, out
    assert FAKE_KEY not in out and f"{len(FAKE_KEY)} caracteres" in out
    app = parse(cfgdir / "app.env")
    assert app["D360_API_KEY"] == [FAKE_KEY]  # a repetida some: uma única atribuição
    assert app["WA_PROVIDER"] == ["d360"] and app["D360_DIRECT_WEBHOOK_CONFIRMED"] == ["true"]
    assert app["D360_PHONE_NUMBER_ID"] == [PHONE_ID] and app["D360_WABA_ID"] == [WABA_ID]
    assert app["WEBHOOK_PUBLIC_URL"] == [f"https://{DOMAIN}/webhooks/whatsapp"]
    assert app["WEBHOOK_BASIC_PASS"] == ["a" * 64] and app["EVENT_PROCESSOR_ENABLED"] == ["false"]
    assert parse(cfgdir / "compose.env")["PULSO_NGROK_URL"] == [f"https://{DOMAIN}"]
    for f in cfgdir.iterdir():
        assert stat.S_IMODE(f.stat().st_mode) == 0o600, f
    assert len(list(cfgdir.glob("app.env.pre-receive.*"))) == 1
    assert not list(cfgdir.glob(".receive.*"))


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        (["dominio invalido!", PHONE_ID, WABA_ID, FAKE_KEY, FAKE_KEY], "domínio inválido"),
        ([DOMAIN, PHONE_ID, PHONE_ID, FAKE_KEY, FAKE_KEY], "identificadores diferentes"),
        ([DOMAIN, "5521987654101", WABA_ID, FAKE_KEY, FAKE_KEY], "parece o telefone"),
        ([DOMAIN, PHONE_ID, WABA_ID, FAKE_KEY, FAKE_KEY + "x"], "não conferem"),
        ([DOMAIN, PHONE_ID, WABA_ID, "curta", "curta"], "chave recusada"),
        ([DOMAIN, PHONE_ID, WABA_ID, FAKE_KEY + " #x", FAKE_KEY + " #x"], "chave recusada"),
    ],
)
def test_receive_config_refuses_and_writes_nothing(cfgdir: Path, answers: list[str], expected: str) -> None:
    before = (cfgdir / "app.env").read_text()
    rc, out = configure(cfgdir, answers)
    assert rc != 0 and expected in out, out
    assert (cfgdir / "app.env").read_text() == before
    assert not list(cfgdir.glob("*.pre-receive.*")) and FAKE_KEY not in out


def test_receive_config_refuses_outside_the_luks_volume(cfgdir: Path) -> None:
    rc, out = configure(cfgdir, [DOMAIN, PHONE_ID, WABA_ID, FAKE_KEY, FAKE_KEY], source="/dev/nvme0n1p2")
    assert rc != 0 and "volume da A6" in out


def test_receive_config_refuses_loose_permissions(cfgdir: Path) -> None:
    (cfgdir / "app.env").chmod(0o644)
    rc, out = configure(cfgdir, [DOMAIN, PHONE_ID, WABA_ID, FAKE_KEY, FAKE_KEY])
    assert rc != 0 and "modo 0600" in out


def test_receive_config_never_puts_the_key_in_argv() -> None:
    body = CONFIG_SCRIPT.read_text()
    assert "set +x" in body and "read -r -s" in body
    for forbidden in ("sed ", 'echo "$key', "python", "awk "):
        assert forbidden not in body, forbidden
