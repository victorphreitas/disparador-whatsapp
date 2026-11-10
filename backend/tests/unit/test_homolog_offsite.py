"""A9 (disco externo), independência do destino de fora e A8 (cópia do cabeçalho LUKS).

Sem root, sem disco, sem rede. A9: `offsite_create.sh` carregado com `source`, com a sondagem dos discos
substituída dentro do bash do teste. A8: `homolog.sh luks-header-backup` com `sudo` e `cryptsetup` falsos
no PATH (o cabeçalho é um arquivo sintético) e GPG de verdade, com duas chaves sintéticas em chaveiros
separados: a 2ª pessoa decifra sem a chave da 1ª.
"""

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
HOMOLOG = REPO / "infra" / "homolog" / "homolog.sh"
OFFSITE_CREATE = REPO / "infra" / "homolog" / "offsite_create.sh"
BASH = shutil.which("bash") or "/bin/bash"
GPG = shutil.which("gpg")
GIB = 1073741824

# ---------------------------------------------------------------- A9: escolha do disco

A9_HARNESS = r"""
set -euo pipefail
source "$OFFSITE_SCRIPT"
BYID=$FAKE_BYID
declare -A F=()
while IFS= read -r kv; do [[ -z "$kv" ]] || F[${kv%%=*}]=${kv#*=}; done <<<"${FAKE_DEV:-}"
dev_field() { printf '%s\n' "${F[$2]:-}"; }
dev_children() { [[ -z "${F[CHILDREN]:-}" ]] || tr ',' '\n' <<<"${F[CHILDREN]}"; }
dev_mounts() { [[ -z "${F[MOUNTS]:-}" ]] || printf '%s\n' "${F[MOUNTS]}"; }
dev_holders() { [[ -z "${F[HOLDERS]:-}" ]] || printf '%s\n' "${F[HOLDERS]}"; }
swap_devices() { [[ -z "${F[SWAP]:-}" ]] || printf '%s\n' "${F[SWAP]}"; }
system_disks() { printf '%s\n' "${F[SYSTEM]:-/dev/nvme0n1}"; }
evaluate "$1"
printf 'DEV=%s\n' "$DEV"
printf 'REFUSE=%s\n' "${REFUSE[@]}"
"""

USB_ID = "usb-SanDisk_Extreme_55AE_4C530001230000000001-0:0"
GOOD_USB = {
    "TYPE": "disk",
    "TRAN": "usb",
    "RM": "1",
    "HOTPLUG": "1",
    "RO": "0",
    "SIZE": str(128 * GIB),
    "SERIAL": "4C530001230000000001",
    "TARGET": "/dev/sdz",
}


def evaluate(tmp_path: Path, link: str, target: str, **changes: str) -> tuple[str, list[str]]:
    byid = tmp_path / "by-id"
    byid.mkdir(exist_ok=True)
    if link and not (byid / link).is_symlink():
        (byid / link).symlink_to(target)
    facts = {**GOOD_USB, **changes}
    arg = str(byid / link) if link else target
    proc = subprocess.run(
        [BASH, "-c", A9_HARNESS, "harness", arg],
        env={
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "OFFSITE_SCRIPT": str(OFFSITE_CREATE),
            "FAKE_BYID": str(byid),
            "FAKE_DEV": "\n".join(f"{k}={v}" for k, v in facts.items() if v != ""),
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    dev = next(line[4:] for line in proc.stdout.splitlines() if line.startswith("DEV="))
    refuse = [line[7:] for line in proc.stdout.splitlines() if line.startswith("REFUSE=") and line[7:]]
    return dev, refuse


def test_a9_dedicated_usb_disk_is_eligible(tmp_path: Path) -> None:
    dev, refuse = evaluate(tmp_path, USB_ID, "/dev/sdz")
    assert dev == "/dev/sdz" and refuse == []


@pytest.mark.parametrize(
    ("link", "target", "changes", "reason"),
    [
        ("", "/dev/sdz", {}, "caminho estável"),  # nunca /dev/sdX
        ("", "/dev/nvme0n1", {}, "caminho estável"),
        (
            "nvme-2550_Micron_512GB_X",
            "/dev/nvme0n1",
            {"TRAN": "nvme", "RM": "0", "HOTPLUG": "0"},
            "não é um disco USB",
        ),
        ("nvme-2550_Micron_512GB_X", "/dev/nvme0n1", {"TRAN": "nvme"}, "interno ou virtual"),
        ("ata-WDC_WD10_X", "/dev/sdz", {"TRAN": "sata", "RM": "0", "HOTPLUG": "0"}, "só usb"),
        ("ata-WDC_WD10_X", "/dev/sdz", {"TRAN": "sata", "RM": "0", "HOTPLUG": "0"}, "não é removível"),
        (USB_ID + "-part1", "/dev/sdz1", {"TYPE": "part"}, "é uma partição"),
        (USB_ID, "/dev/sdz", {"TYPE": "part"}, "não um disco inteiro"),
        (USB_ID, "/dev/sdz", {"RM": "0", "HOTPLUG": "0"}, "não é removível"),
        (USB_ID, "/dev/sdz", {"RO": "1"}, "só leitura"),
        (USB_ID, "/dev/sdz", {"SERIAL": ""}, "sem número de série"),
        (USB_ID, "/dev/sdz", {"SIZE": str(16 * GIB)}, "< 32 GiB"),
        (USB_ID, "/dev/sdz", {"SYSTEM": "/dev/sdz"}, "disco do sistema"),
        (USB_ID, "/dev/sdz", {"MOUNTS": "/media/victor/FOTOS"}, "montado em"),
        (USB_ID, "/dev/sdz", {"HOLDERS": "dm-3"}, "em uso por dm"),
        (USB_ID, "/dev/sdz", {"CHILDREN": "/dev/sdz1", "SWAP": "/dev/sdz1"}, "swap ativo"),
        (USB_ID, "/dev/sdz", {"TRAN": "", "RM": "", "SERIAL": ""}, "só usb"),
    ],
)
def test_a9_internal_busy_or_ambiguous_disks_are_refused(
    tmp_path: Path, link: str, target: str, changes: dict[str, str], reason: str
) -> None:
    _, refuse = evaluate(tmp_path, link, target, **changes)
    assert any(reason in r for r in refuse), refuse


def test_a9_missing_link_is_refused(tmp_path: Path) -> None:
    (tmp_path / "by-id").mkdir()
    proc = subprocess.run(
        [BASH, "-c", A9_HARNESS, "harness", str(tmp_path / "by-id" / USB_ID)],
        env={
            "PATH": os.environ["PATH"],
            "OFFSITE_SCRIPT": str(OFFSITE_CREATE),
            "FAKE_BYID": str(tmp_path / "by-id"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert "não existe" in proc.stdout


def test_a9_script_never_formats_without_root_serial_and_phrase() -> None:
    body = OFFSITE_CREATE.read_text()
    run = body[body.index("run() {") : body.index("main() {")]
    # Roteiro: root, inspeção, série, FORMATAR <série>, identidade refeita; só então wipefs e luksFormat.
    order = [
        "((EUID == 0))",
        'inspect "$id"',
        '[[ "$answer" == "$serial" ]]',
        '[[ "$answer" == "FORMATAR $serial" ]]',
        'evaluate "$id"',
        "wipefs --all",
        "cryptsetup luksFormat",
        "--test-passphrase",
        "chattr +i",
        "mount -o nodev,nosuid,noexec",
    ]
    positions = [run.index(marker) for marker in order]
    assert positions == sorted(positions)
    assert "/dev/sd" not in run  # nenhum dispositivo escolhido no código
    # Sem argumento, só lista (nenhuma escrita).
    listing = body[body.index("cmd_list() {") : body.index("# Só leitura, com root")]
    assert "cryptsetup" not in listing and "wipefs" not in listing
    proc = subprocess.run(
        [BASH, str(OFFSITE_CREATE)], capture_output=True, text=True, timeout=30, check=False
    )
    assert proc.returncode == 0 and "Nenhum é escolhido automaticamente" in proc.stdout
    proc = subprocess.run(
        [BASH, str(OFFSITE_CREATE), "--run", "/dev/sdz"], capture_output=True, text=True, check=False
    )
    assert proc.returncode != 0 and "sudo" in proc.stderr


# ---------------------------------------------------------------- independência do destino de fora

INDEP_HARNESS = r"""
set -euo pipefail
source "$HOMOLOG_SCRIPT"
OFFSITE=/x/offsite
ROOT=/mnt/pulso-homolog
encrypted_mount() {
  case "$1" in
    /mnt/pulso-homolog*) echo /mnt/pulso-homolog ;;
    *) [[ -n "$FAKE_OFF_MOUNT" ]] || return 1; echo "$FAKE_OFF_MOUNT" ;;
  esac
}
findmnt() { if [[ "${*: -1}" == / ]]; then echo /dev/nvme0n1p2; else echo /dev/mapper/off; fi; }
base_disk() { if [[ "$1" == /dev/nvme0n1p2 ]]; then echo /dev/nvme0n1; else echo "$FAKE_OFF_DISK"; fi; }
offsite_independence
"""


@pytest.mark.parametrize(
    ("mount", "disk", "ok", "reason"),
    [
        ("/mnt/pulso-offsite", "/dev/sdz", True, "/mnt/pulso-offsite em /dev/sdz"),
        ("", "/dev/sdz", False, "não está num volume dm-crypt LUKS2"),
        ("/mnt/pulso-homolog", "/dev/sdz", False, "próprio volume da homologação"),
        ("/mnt/outro", "", False, "arquivo-contêiner"),
        ("/mnt/outro", "/dev/nvme0n1", False, "disco do sistema"),
    ],
)
def test_offsite_must_be_another_luks_volume_on_another_disk(
    mount: str, disk: str, ok: bool, reason: str
) -> None:
    proc = subprocess.run(
        [BASH, "-c", INDEP_HARNESS],
        env={
            "PATH": os.environ["PATH"],
            "HOMOLOG_SCRIPT": str(HOMOLOG),
            "FAKE_OFF_MOUNT": mount,
            "FAKE_OFF_DISK": disk,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert (proc.returncode == 0) is ok
    assert reason in proc.stdout


# ---------------------------------------------------------------- A8: cópia do cabeçalho

UUID = "11111111-2222-3333-4444-555555555555"

FAKE_SUDO = """#!{bash}
printf '%s\\0' sudo "$@" >>"$ARGV_LOG"; printf '\\n' >>"$ARGV_LOG"
exec "$@"
"""

# cryptsetup falso: o "contêiner" e o "cabeçalho" são arquivos cuja 1ª linha é o UUID.
FAKE_CRYPTSETUP = """#!{bash}
printf '%s\\0' cryptsetup "$@" >>"$ARGV_LOG"; printf '\\n' >>"$ARGV_LOG"
case "$1" in
  luksUUID) head -1 "$2" ;;
  luksHeaderBackup)
    [[ "$3" == --header-backup-file && ! -e "$4" ]] || {{ echo "$4 already exists." >&2; exit 1; }}
    {{ head -1 "$2"; head -c 65536 /dev/urandom | base64 -w0; echo; }} >"$4"; chmod 0400 "$4" ;;
  open)
    [[ "$2 $3 $4" == "--test-passphrase --readonly --header" ]] || exit 9
    [[ "${{FAKE_WRONG_PASSPHRASE:-0}}" != 1 ]] || exit 2
    [[ "$(head -1 "$5")" == "$(head -1 "$6")" ]] ;;
  *) exit 9 ;;
esac
"""

A8_HARNESS = r"""
set -euo pipefail
source "$HOMOLOG_SCRIPT"
swap_active() { [[ "${FAKE_SWAP:-0}" == 1 ]]; }
cmd_luks_header_backup
"""


def gen_key(home: Path, uid: str) -> str:
    assert GPG
    home.mkdir(mode=0o700)
    env = {**os.environ, "GNUPGHOME": str(home)}
    subprocess.run(
        [GPG, "--batch", "--passphrase", "", "--quick-gen-key", uid, "default", "default", "never"],
        env=env,
        check=True,
        capture_output=True,
    )
    out = subprocess.run(
        [GPG, "--batch", "--with-colons", "--list-keys"], env=env, check=True, capture_output=True
    )
    return next(line.split(":")[9] for line in out.stdout.decode().splitlines() if line.startswith("fpr:"))


@pytest.fixture(scope="module")
def keyrings(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    if GPG is None:
        pytest.skip("gpg ausente")
    base = tmp_path_factory.mktemp("gpg")
    victor, arede = base / "victor", base / "arede"
    fpr_v = gen_key(victor, "Pulso Teste V <v@example.invalid>")
    fpr_a = gen_key(arede, "Pulso Teste A <a@example.invalid>")
    public = subprocess.run(
        [GPG, "--homedir", str(arede), "--batch", "--armor", "--export", fpr_a],
        check=True,
        capture_output=True,
    ).stdout
    subprocess.run(
        [GPG, "--homedir", str(victor), "--batch", "--import"], input=public, check=True, capture_output=True
    )
    return {"victor": str(victor), "arede": str(arede), "fpr_v": fpr_v, "fpr_a": fpr_a}


@pytest.fixture
def a8(tmp_path: Path, keyrings: dict[str, str]) -> dict[str, Path | str]:
    root, offsite, shims = tmp_path / "root", tmp_path / "offsite", tmp_path / "shims"
    for d in (
        root / "config",
        root / "pgdata",
        root / "vault",
        root / "backups",
        root / "logs",
        root / "tmp",
        offsite,
    ):
        d.mkdir(parents=True)
    shims.mkdir()
    for name, body in (("sudo", FAKE_SUDO), ("cryptsetup", FAKE_CRYPTSETUP)):
        (shims / name).write_text(body.format(bash=BASH))
        (shims / name).chmod(0o755)
    container = tmp_path / "pulso-homolog.luks"
    container.write_text(UUID + "\n" + "x" * 1000 + "\n")
    (root / "config" / "app.env").write_text("WA_PROVIDER=mock\n")
    (root / "config" / "compose.env").write_text(
        f"PULSO_HOMOLOG_ROOT={root}\nPULSO_APP_ENV_FILE={root}/config/app.env\n"
        f"PULSO_HOMOLOG_PGDATA_DIR={root}/pgdata\nPULSO_OFFSITE_DIR={offsite}\n"
        f"PULSO_VAULT_RECIPIENTS={keyrings['fpr_v']},{keyrings['fpr_a']}\n"
    )
    return {
        "root": root,
        "offsite": offsite,
        "shims": shims,
        "container": container,
        "argv": tmp_path / "argv.log",
    }


def run_a8(
    a8: dict[str, Path | str], keyrings: dict[str, str], **extra: str
) -> subprocess.CompletedProcess[str]:
    root = Path(a8["root"])
    env = {
        "PATH": f"{a8['shims']}:{os.environ['PATH']}",
        "HOME": os.environ.get("HOME", "/tmp"),
        "GNUPGHOME": keyrings["victor"],
        "HOMOLOG_SCRIPT": str(HOMOLOG),
        "PULSO_HOMOLOG_ENV": str(root / "config" / "compose.env"),
        "PULSO_HOMOLOG_SYNTHETIC": "1",
        "PULSO_HOMOLOG_ALLOW_UNENCRYPTED": "1",
        "PULSO_HOMOLOG_LUKS_FILE": str(a8["container"]),
        "PULSO_HOMOLOG_LUKS_UUID": UUID,
        "ARGV_LOG": str(a8["argv"]),
        **extra,
    }
    return subprocess.run(
        [BASH, "-c", A8_HARNESS], env=env, capture_output=True, text=True, timeout=120, check=False
    )


def shm_leftovers() -> set[str]:
    return {p.name for p in Path("/dev/shm").glob("pulso-luks-header.*")}


def test_a8_header_copy_is_encrypted_for_both_and_verified(
    a8: dict[str, Path | str], keyrings: dict[str, str]
) -> None:
    before = shm_leftovers()
    res = run_a8(a8, keyrings)
    assert res.returncode == 0, res.stderr
    luks = Path(a8["offsite"]) / "luks"
    copies = sorted(luks.glob("pulso-homolog.luksheader.*.gpg"))
    assert len(copies) == 1 and not list(luks.glob("*.partial"))
    copy = copies[0]
    digest = hashlib.sha256(copy.read_bytes()).hexdigest()
    assert (luks / f"{copy.name}.sha256").read_text().split()[0] == digest
    assert (luks / "INDEX.tsv").read_text().strip().split("\t")[1:] == [copy.name, digest, UUID]
    assert "abre o contêiner" in res.stdout and "ida e volta" in res.stdout
    # A 2ª pessoa decifra no chaveiro DELA (sem a chave do Victor) e recebe um cabeçalho do volume certo.
    plain = subprocess.run(
        [str(GPG), "--homedir", keyrings["arede"], "--batch", "--quiet", "--decrypt", str(copy)],
        check=True,
        capture_output=True,
    ).stdout
    assert plain.split(b"\n", 1)[0].decode() == UUID
    assert plain not in copy.read_bytes()
    body = plain.split(b"\n")[1]
    assert body.decode() not in res.stdout + res.stderr  # nada do cabeçalho na saída
    assert body not in Path(a8["argv"]).read_bytes()  # nem em argumentos de processo
    assert shm_leftovers() == before  # temporário em RAM apagado


@pytest.mark.parametrize(
    ("setup", "extra", "message"),
    [
        ("swap", {"FAKE_SWAP": "1"}, "swap ativo"),
        ("uuid", {"PULSO_HOMOLOG_LUKS_UUID": "99999999-2222-3333-4444-555555555555"}, "esperado 9999"),
        ("one_key", {}, "pelo menos 2 fingerprints"),
        ("no_offsite", {}, "destino fora da máquina indisponível"),
        ("passphrase", {"FAKE_WRONG_PASSPHRASE": "1"}, "NÃO abre o contêiner"),
    ],
)
def test_a8_refuses_and_leaves_nothing_in_the_offsite(
    a8: dict[str, Path | str], keyrings: dict[str, str], setup: str, extra: dict[str, str], message: str
) -> None:
    compose = Path(a8["root"]) / "config" / "compose.env"
    if setup == "one_key":
        compose.write_text(compose.read_text().replace(f",{keyrings['fpr_a']}", ""))
    if setup == "no_offsite":
        Path(a8["offsite"]).rmdir()
    before = shm_leftovers()
    res = run_a8(a8, keyrings, **extra)
    assert res.returncode != 0 and message in res.stderr, res.stderr
    luks = Path(a8["offsite"]) / "luks"
    assert not luks.exists() or not any(luks.iterdir())
    assert shm_leftovers() == before
    if setup == "swap":  # recusado antes de qualquer sudo
        assert not Path(a8["argv"]).exists()


def test_a8_never_uses_stdout_tee_or_plain_header_on_disk() -> None:
    body = HOMOLOG.read_text()
    cmd = body[body.index("cmd_luks_header_backup() {") : body.index("cmd_encryption_check() {")]
    assert "/dev/stdout" not in cmd and "tee" not in cmd
    assert "mktemp -d /dev/shm/" in cmd and "set +x" in cmd
    assert cmd.index("swap_active") < cmd.index("mktemp")
    assert cmd.index("--test-passphrase") < cmd.index("encrypt_to")  # prova a recuperação antes de copiar
