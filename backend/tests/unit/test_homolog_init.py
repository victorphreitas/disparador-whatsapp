"""`homolog.sh init` (A7): gate do volume LUKS2 da A6 e geração dos segredos sem exposição.

Roda o próprio `infra/homolog/homolog.sh` com `source` num bash isolado, em diretórios temporários. A
sondagem do volume (`volume_probe`, `mount_target_of`, `swap_active`) é substituída SÓ dentro desse bash: o
script real não tem variável que finja um volume. Sem root, Docker, rede ou banco. A sondagem real é conferida
no volume da A6 com `homolog.sh init --check` (B3 §7.4).
"""

import hashlib
import os
import re
import shutil
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "infra" / "homolog" / "homolog.sh"
BASH = shutil.which("bash") or "/bin/bash"

LUKS_UUID = "11111111-2222-3333-4444-555555555555"
MAPPER = "pulso-teste"
LUKS_FILE = "/var/lib/pulso-teste/teste.luks"
GOOD_DM_UUID = f"CRYPT-LUKS2-{LUKS_UUID.replace('-', '')}-{MAPPER}"
DIRS = (
    "config",
    "pgdata",
    "vault",
    "vault/incoming",
    "vault/originals",
    "vault/encrypted",
    "backups",
    "logs",
    "tmp",
)
COMPOSE_SECRETS = ("POSTGRES_PASSWORD", "PULSO_OWNER_PASSWORD", "PULSO_APP_PASSWORD")
APP_SECRETS = {"JWT_SECRET": 64, "WEBHOOK_BASIC_PASS": 64, "ADMIN_PASSWORD": 24}

# Comandos externos que o init pode chamar. No teste G, o PATH só tem estes, cada um embrulhado por um
# registrador de argv: um comando fora da lista falha (e o teste acusa), e todo argv fica gravado para a busca
# de segredos.
ALLOWED = ("realpath", "stat", "od", "tr", "mkdir", "chmod", "mktemp", "sync", "ln", "rm", "dirname")

# O harness carrega as funções e troca só a sondagem do volume, a partir de variáveis do próprio teste.
HARNESS = r"""
set -euo pipefail
source "$HOMOLOG_SCRIPT"
volume_probe() {
  declare -gA VF=()
  local kv
  while IFS= read -r kv; do [[ -z "$kv" ]] || VF[${kv%%=*}]=${kv#*=}; done <<<"${FAKE_VOLUME:-}"
  [[ "${VF[target]:-}" != "@ROOT" ]] || VF[target]=$1
}
mount_target_of() {
  printf '%s\n' "${FAKE_MOUNT_OF:-$PULSO_HOMOLOG_ROOT}"
}
swap_active() { [[ "${FAKE_SWAP:-0}" == 1 ]]; }
[[ "${HARNESS_XTRACE:-0}" != 1 ]] || set -x
cmd_init "$@"
"""


def good_volume(**changes: str) -> dict[str, str]:
    facts = {
        "target": "@ROOT",
        "source": f"/dev/mapper/{MAPPER}",
        "fstype": "ext4",
        "options": "rw,nosuid,nodev,noexec,relatime",
        "dm_name": MAPPER,
        "dm_uuid": GOOD_DM_UUID,
        "slaves": "loop7",
        "backing": LUKS_FILE,
    }
    facts.update(changes)
    return {k: v for k, v in facts.items() if v != ""}


@dataclass
class Result:
    rc: int
    out: str
    err: str


def tree(path: Path) -> dict[str, str]:
    """Snapshot (caminho → tipo e conteúdo) de tudo sob `path`, sem seguir links."""
    snap: dict[str, str] = {}
    for p in sorted(path.rglob("*")):
        rel = str(p.relative_to(path))
        if p.is_symlink():
            snap[rel] = "link:" + os.readlink(p)
        elif p.is_dir():
            snap[rel] = "dir"
        else:
            snap[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return snap


@pytest.fixture
def env_root(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    root = tmp_path / "mnt" / "pulso"
    root.mkdir(parents=True, mode=0o700)
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(tmp_path / "home"),
        "LANG": "C.UTF-8",
        "HOMOLOG_SCRIPT": str(SCRIPT),
        "PULSO_HOMOLOG_ROOT": str(root),
        "PULSO_HOMOLOG_LUKS_UUID": LUKS_UUID,
        "PULSO_HOMOLOG_LUKS_MAPPER": MAPPER,
        "PULSO_HOMOLOG_LUKS_FILE": LUKS_FILE,
    }
    return root, env


def run_init(env: dict[str, str], volume: dict[str, str] | None, *args: str, **extra: str) -> Result:
    full = dict(env)
    if volume is not None:
        full["FAKE_VOLUME"] = "\n".join(f"{k}={v}" for k, v in volume.items())
    full.update(extra)
    cmd = (
        [BASH, "-c", HARNESS, "harness", *args] if volume is not None else [BASH, str(SCRIPT), "init", *args]
    )
    proc = subprocess.run(cmd, env=full, capture_output=True, text=True, timeout=60, check=False)
    return Result(proc.returncode, proc.stdout, proc.stderr)


def secrets_of(root: Path) -> list[str]:
    values = []
    for name, keys in (("compose.env", COMPOSE_SECRETS), ("app.env", tuple(APP_SECRETS))):
        text = (root / "config" / name).read_text()
        for key in keys:
            match = re.search(rf"^{key}=([0-9a-f]+)$", text, re.MULTILINE)
            assert match, f"{key} sem segredo hexadecimal em {name}"
            values.append(match.group(1))
    return values


def assert_nothing_created(root: Path, before: dict[str, str]) -> None:
    assert tree(root) == before
    assert not (root / "config" / "compose.env").exists() and not (root / "config" / "app.env").exists()


# ---------------------------------------------------------------- A e B: sem volume


def test_a_unmounted_volume_is_refused_without_creating_anything(
    env_root: tuple[Path, dict[str, str]],
) -> None:
    root, env = env_root
    before = tree(root)
    # Volume desmontado: o diretório existe (é o ponto imutável por baixo), mas não é ponto de montagem.
    res = run_init(env, {})
    assert res.rc != 0 and "não é um ponto de montagem" in res.err
    assert_nothing_created(root, before)


def test_b_plain_directory_is_refused_by_the_real_probe(env_root: tuple[Path, dict[str, str]]) -> None:
    root, env = env_root
    before = tree(root)
    res = run_init(env, None)  # o homolog.sh de verdade, sem nada substituído
    assert res.rc != 0 and "não é um ponto de montagem" in res.err
    assert_nothing_created(root, before)
    res = run_init(env, None, "--check")
    assert res.rc != 0
    assert tree(root) == before


def test_b_synthetic_bypass_is_refused_on_the_real_mount_path(env_root: tuple[Path, dict[str, str]]) -> None:
    _, env = env_root
    res = run_init(
        {**env, "PULSO_HOMOLOG_ROOT": "/mnt/pulso-homolog/"},
        None,
        PULSO_HOMOLOG_SYNTHETIC="1",
        PULSO_HOMOLOG_ALLOW_UNENCRYPTED="1",
    )
    assert res.rc != 0 and "modo sintético recusado em /mnt/pulso-homolog" in res.err


def test_b_only_one_bypass_flag_does_not_skip_the_volume_gate(env_root: tuple[Path, dict[str, str]]) -> None:
    root, env = env_root
    before = tree(root)
    for flag in ("PULSO_HOMOLOG_SYNTHETIC", "PULSO_HOMOLOG_ALLOW_UNENCRYPTED"):
        res = run_init(env, None, **{flag: "1"})
        assert res.rc != 0 and "não é um ponto de montagem" in res.err
    assert_nothing_created(root, before)


# ---------------------------------------------------------------- C: volume errado


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"source": "/dev/nvme0n1p2"}, "esperado /dev/mapper/pulso-teste"),
        ({"source": "/dev/mapper/outro"}, "esperado /dev/mapper/pulso-teste"),
        ({"dm_name": "outro"}, "esperado pulso-teste"),
        ({"dm_uuid": f"CRYPT-LUKS2-{'0' * 32}-{MAPPER}"}, "não é o LUKS2 da A6"),
        ({"dm_uuid": f"CRYPT-PLAIN-{MAPPER}"}, "não é o LUKS2 da A6"),
        ({"dm_uuid": f"CRYPT-LUKS1-{LUKS_UUID.replace('-', '')}-{MAPPER}"}, "não é o LUKS2 da A6"),
        ({"dm_uuid": ""}, "não é o LUKS2 da A6"),
        ({"backing": "/home/victor/outro.luks"}, "esperado /var/lib/pulso-teste/teste.luks"),
        ({"slaves": "loop7 loop8"}, "único loop"),
        ({"slaves": "nvme0n1p3"}, "único loop"),
        ({"options": "rw,nosuid,nodev,relatime"}, "sem nodev,nosuid,noexec"),
        ({"fstype": "tmpfs"}, "esperado ext4"),
        ({"target": "/mnt"}, "não é um ponto de montagem"),
    ],
)
def test_c_wrong_mapper_uuid_or_container_is_refused(
    env_root: tuple[Path, dict[str, str]], changes: dict[str, str], message: str
) -> None:
    root, env = env_root
    before = tree(root)
    res = run_init(env, good_volume(**changes))
    assert res.rc != 0 and message in res.err, res.err
    assert_nothing_created(root, before)


# ---------------------------------------------------------------- D: links simbólicos


@pytest.mark.parametrize("link", ["config", "pgdata", "vault", "vault/incoming", "backups", "logs", "tmp"])
def test_d_preexisting_symlink_to_outside_is_refused(
    env_root: tuple[Path, dict[str, str]], tmp_path: Path, link: str
) -> None:
    root, env = env_root
    outside = tmp_path / "fora"
    outside.mkdir()
    (outside / "incoming").mkdir()
    if "/" in link:
        (root / "vault").mkdir(mode=0o700)
        (root / link).symlink_to(outside / "incoming")
    else:
        (root / link).symlink_to(outside)
    before_root, before_outside = tree(root), tree(outside)
    res = run_init(env, good_volume())
    assert res.rc != 0 and "link simbólico" in res.err, res.err
    assert tree(root) == before_root and tree(outside) == before_outside


def test_d_symlink_in_an_intermediate_component_of_the_root_is_refused(
    env_root: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    root, env = env_root
    alias = tmp_path / "atalho"
    alias.symlink_to(root.parent)
    res = run_init({**env, "PULSO_HOMOLOG_ROOT": str(alias / root.name)}, good_volume())
    assert res.rc != 0 and "link simbólico" in res.err
    assert tree(root) == {}


def test_d_root_itself_as_symlink_is_refused(env_root: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    root, env = env_root
    alias = tmp_path / "raiz-link"
    alias.symlink_to(root)
    res = run_init({**env, "PULSO_HOMOLOG_ROOT": str(alias)}, good_volume())
    assert res.rc != 0 and "link simbólico" in res.err
    assert tree(root) == {}


def test_d_subdirectory_mounted_elsewhere_never_receives_config(
    env_root: tuple[Path, dict[str, str]],
) -> None:
    root, env = env_root
    res = run_init(env, good_volume(), FAKE_MOUNT_OF="/")
    assert res.rc != 0 and "fora da montagem cifrada" in res.err
    assert not (root / "config" / "compose.env").exists() and not (root / "config" / "app.env").exists()


# ---------------------------------------------------------------- E: volume certo


def test_e_correct_mount_creates_the_structure_and_fresh_secrets(
    env_root: tuple[Path, dict[str, str]],
) -> None:
    root, env = env_root
    res = run_init(env, good_volume())
    assert res.rc == 0, res.err
    assert f"dm-crypt LUKS2 {LUKS_UUID}" in res.out
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    for rel in DIRS:
        path = root / rel
        assert path.is_dir() and not path.is_symlink()
        assert stat.S_IMODE(path.stat().st_mode) == 0o700, rel
    assert sorted(p.name for p in (root / "config").iterdir()) == [
        "app.env",
        "compose.env",
    ]  # rascunho apagado
    for name in ("compose.env", "app.env"):
        assert stat.S_IMODE((root / "config" / name).stat().st_mode) == 0o600
        assert (root / "config" / name).stat().st_nlink == 1
    compose = (root / "config" / "compose.env").read_text()
    app = (root / "config" / "app.env").read_text()
    assert "/mnt/pulso-homolog" not in compose
    assert f"PULSO_HOMOLOG_ROOT={root}" in compose and f"PULSO_APP_ENV_FILE={root}/config/app.env" in compose
    for key, size in APP_SECRETS.items():
        assert re.search(rf"^{key}=[0-9a-f]{{{size}}}$", app, re.MULTILINE), key
    values = secrets_of(root)
    assert len(set(values)) == len(values)
    assert re.search(r"^WA_PROVIDER=mock\b", app, re.MULTILINE)
    assert re.search(r"^WA_REAL_SEND_ENABLED=false\b", app, re.MULTILINE)
    assert re.search(r"^D360_API_KEY=$", app, re.MULTILINE)
    assert re.search(r"^D360_DIRECT_WEBHOOK_CONFIRMED=false\b", app, re.MULTILINE)
    assert re.search(r"^EVENT_PROCESSOR_ENABLED=false\b", app, re.MULTILINE)
    assert not any(v in res.out + res.err for v in values)
    # O resto do modelo fica idêntico (só as linhas de segredo e o caminho mudam).
    template = (REPO / "infra" / "homolog" / "app.env.example").read_text().splitlines()
    assert len(app.splitlines()) == len(template)


def test_e_check_mode_never_writes(env_root: tuple[Path, dict[str, str]]) -> None:
    root, env = env_root
    res = run_init(env, good_volume(), "--check")
    assert res.rc == 0 and "Nada foi criado" in res.out
    assert tree(root) == {}


def test_e_active_swap_blocks_the_real_init(env_root: tuple[Path, dict[str, str]]) -> None:
    root, env = env_root
    res = run_init(env, good_volume(), FAKE_SWAP="1")
    assert res.rc != 0 and "swap ativo" in res.err
    assert tree(root) == {}
    res = run_init(env, good_volume(), "--check", FAKE_SWAP="1")
    assert res.rc != 0 and "swap ativo" in res.out
    assert tree(root) == {}


def test_e_non_empty_pgdata_is_refused(env_root: tuple[Path, dict[str, str]]) -> None:
    root, env = env_root
    (root / "pgdata").mkdir(mode=0o700)
    (root / "pgdata" / "PG_VERSION").write_text("16\n")
    before = tree(root)
    res = run_init(env, good_volume())
    assert res.rc != 0 and "pgdata não está vazio" in res.err
    assert tree(root) == before


# ---------------------------------------------------------------- F: falha parcial


def make_shims(tmp_path: Path, fail_ln_on: str = "", fail_sync: bool = False) -> tuple[str, Path]:
    shims = tmp_path / "shims"
    shims.mkdir()
    log = tmp_path / "argv.log"
    for name in ALLOWED:
        real = shutil.which(name)
        assert real, name
        guard = ""
        if name == "ln" and fail_ln_on:
            guard = f'[[ "${{@: -1}}" != *{fail_ln_on} ]] || {{ echo "falha injetada" >&2; exit 1; }}\n'
        if name == "sync" and fail_sync:
            guard = 'echo "falha injetada" >&2; exit 1\n'
        shim = shims / name
        shim.write_text(
            f'#!{BASH}\nprintf \'%s\\0\' "$0" "$@" >>{log}\nprintf \'\\n\' >>{log}\n{guard}exec {real} "$@"\n'
        )
        shim.chmod(0o755)
    return str(shims), log


@pytest.mark.parametrize(
    ("fail_ln_on", "fail_sync"), [("compose.env", False), ("app.env", False), ("", True)]
)
def test_f_partial_failure_leaves_no_usable_config(
    env_root: tuple[Path, dict[str, str]], tmp_path: Path, fail_ln_on: str, fail_sync: bool
) -> None:
    root, env = env_root
    path, _ = make_shims(tmp_path, fail_ln_on=fail_ln_on, fail_sync=fail_sync)
    res = run_init({**env, "PATH": path}, good_volume())
    assert res.rc != 0 and "init interrompido" in res.err, res.err
    config = root / "config"
    assert list(config.iterdir()) == []  # nem app.env, nem compose.env, nem rascunho
    # E a recuperação é só rodar de novo.
    res = run_init(env, good_volume())
    assert res.rc == 0, res.err
    assert sorted(p.name for p in config.iterdir()) == ["app.env", "compose.env"]


# ---------------------------------------------------------------- G: segredos fora de argv, logs e xtrace


def test_g_secrets_never_reach_argv_output_or_xtrace(
    env_root: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    root, env = env_root
    path, log = make_shims(tmp_path)
    res = run_init({**env, "PATH": path}, good_volume(), HARNESS_XTRACE="1")
    assert res.rc == 0, res.err
    assert "command not found" not in res.err
    argv = log.read_bytes()
    assert argv  # os comandos externos foram mesmo registrados
    called = {Path(line.split(b"\0", 1)[0].decode()).name for line in argv.split(b"\n") if line}
    assert called <= set(ALLOWED)
    assert {"od", "ln", "mktemp"} <= called
    for value in secrets_of(root):
        assert value.encode() not in argv, "segredo em argv de processo externo"
        assert value not in res.out and value not in res.err, "segredo na saída ou no xtrace"
    assert "+ cmd_init" in res.err  # o xtrace estava ligado até o init desligá-lo


def test_g_no_secret_substitution_through_external_tools() -> None:
    body = SCRIPT.read_text()
    init = body[
        body.index(
            "# ---------------------------------------------------------------- init (A7)"
        ) : body.index("# ---------------------------------------------------------------- mock-local")
    ]
    assert "sed" not in init and "awk" not in init
    assert "set +x" in init
    assert "/dev/urandom" in init  # gerado por od; o valor só volta por stdout


# ---------------------------------------------------------------- H e I


def test_h_rerun_never_overwrites_existing_credentials(env_root: tuple[Path, dict[str, str]]) -> None:
    root, env = env_root
    assert run_init(env, good_volume()).rc == 0
    before = tree(root)
    res = run_init(env, good_volume())
    assert res.rc != 0 and "config já existe" in res.err
    assert tree(root) == before
    (root / "config" / "compose.env").unlink()  # sobrou só o app.env: também não sobrescreve
    before = tree(root)
    res = run_init(env, good_volume())
    assert res.rc != 0 and "config já existe" in res.err
    assert tree(root) == before


def test_i_other_projects_and_dev_env_stay_untouched(
    env_root: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    root, env = env_root
    other = tmp_path / "outro-projeto"
    other.mkdir()
    (other / ".env").write_text("SEGREDO=nao-mexer\n")
    dev_envs = [p for p in (REPO / "backend" / ".env", REPO / "frontend" / ".env") if p.exists()]
    dev_before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in dev_envs}
    path, log = make_shims(tmp_path)
    outside_before = {k: v for k, v in tree(tmp_path).items() if not k.startswith("mnt/")}
    assert run_init({**env, "PATH": path}, good_volume()).rc == 0
    outside_after = {k: v for k, v in tree(tmp_path).items() if not k.startswith("mnt/")}
    outside_after.pop("argv.log", None)
    assert outside_after == outside_before
    assert {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in dev_envs} == dev_before
    called = {Path(line.split(b"\0", 1)[0].decode()).name for line in log.read_bytes().split(b"\n") if line}
    assert not called & {"docker", "git", "curl", "wget", "ngrok", "gpg", "psql"}
