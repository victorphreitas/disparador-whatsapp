"""Backup local excepcional da homologação (`backup-local`, `restore-check-local` e a exceção do `migrate`).

Decisão do Victor (13/11/2026): sem o disco externo e sem as chaves GPG, a migration pode usar um backup SÓ no
LUKS, desde que restaurado de verdade num Postgres isolado, comparado com o banco em uso, recente e confirmado
por frase. Estes testes provam que cada falta impede a migration e que o padrão (backup oficial) não muda.

Roda o homolog.sh com `source` num bash isolado. Docker, Compose, as sondagens do volume e o psql são
substituídos só dentro dele; nenhum contêiner, banco ou dado real é tocado. O "dump" é um texto sintético.
"""

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "infra" / "homolog" / "homolog.sh"
BASH = shutil.which("bash") or "/bin/bash"
UUID = "11111111-2222-3333-4444-555555555555"
DUMP_BYTES = "PGDMP-sintetico-conteudo-do-banco"
RESTORE_SECRET = "valor-de-linha-sintetico"  # o pg_restore "cita" um valor: nunca pode aparecer na saída
LIVE_TABLES = "campaign_recipients 110\ncampaigns 9\nwebhook_events 50"
LIVE_COUNTS = "a3e8c5f1b7d2 50 50 0 443"

# Linhas reais do schema (só metadados), como o Postgres em uso as serializa e como as reescreve depois do
# pg_restore (13/11/2026). A única diferença é o cast do array inteiro → cast de cada elemento.
_V = "::character varying"
STATUSES = ("queued", "deferred", "unknown")
CHECK_LIVE = (
    "con|campaign_recipients|ck_campaign_recipients_status|c|CHECK (((status)::text = ANY ((ARRAY["
    + ", ".join(f"'{v}'{_V}" for v in STATUSES)
    + "])::text[])))"
)
CHECK_RESTORED = (
    "con|campaign_recipients|ck_campaign_recipients_status|c|CHECK (((status)::text = ANY (ARRAY["
    + ", ".join(f"('{v}'{_V})::text" for v in STATUSES)
    + "])))"
)
QUEUE_LIVE = (
    "con|campaign_recipients|ck_campaign_recipients_queue_has_next_attempt|c|CHECK ((((status)::text <> ALL "
    f"((ARRAY['queued'{_V}, 'deferred'{_V}])::text[])) OR (next_attempt_at IS NOT NULL)))"
)
QUEUE_RESTORED = (
    "con|campaign_recipients|ck_campaign_recipients_queue_has_next_attempt|c|CHECK ((((status)::text <> ALL "
    f"(ARRAY[('queued'{_V})::text, ('deferred'{_V})::text])) OR (next_attempt_at IS NOT NULL)))"
)
INDEX_HEAD = (
    "idx|campaign_recipients|CREATE INDEX ix_campaign_recipients_queue ON public.campaign_recipients "
    "USING btree (next_attempt_at, id) WHERE "
)
INDEX_LIVE = INDEX_HEAD + f"((status)::text = ANY ((ARRAY['queued'{_V}, 'deferred'{_V}])::text[]))"
INDEX_RESTORED = INDEX_HEAD + f"((status)::text = ANY (ARRAY[('queued'{_V})::text, ('deferred'{_V})::text]))"
COMMON = (
    "col|campaign_recipients|status|character varying|NO|\n"
    "con|campaign_recipients|campaign_recipients_pkey|p|PRIMARY KEY (id)"
)
SCHEMA_LIVE = "\n".join([COMMON, CHECK_LIVE, QUEUE_LIVE, INDEX_LIVE])
SCHEMA_RESTORED = "\n".join([INDEX_RESTORED, COMMON, QUEUE_RESTORED, CHECK_RESTORED])  # outra ordem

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
encrypted_mount() {
  [[ "${FAKE_LUKS:-1}" == 1 ]] || return 1
  case "$(realpath -m -- "$1")" in
    "$REAL_ROOT" | "$REAL_ROOT"/*) printf '%s\n' "$REAL_ROOT" ;;
    *) return 1 ;;
  esac
}
container_send_env() { [[ -z "${FAKE_CONTAINERS:-}" ]] || printf '%s\n' "$FAKE_CONTAINERS"; }
strict_preflight() {
  # Só o trecho do cmd_preflight que decide o modo e as cópias, com o tolerable_copy REAL.
  # FAKE_NO_COPY=1 (padrão) = a máquina de hoje: sem PULSO_VAULT_RECIPIENTS e sem PULSO_OFFSITE_DIR.
  load
  FAILURES=0 MOCK_LOCAL_MODE=0 RECEIVE_ONLY_MODE=0
  [[ "${PULSO_HOMOLOG_RECEIVE_ONLY:-}" != "1" ]] || RECEIVE_ONLY_MODE=1
  if [[ "${FAKE_NO_COPY:-1}" == 1 ]]; then
    tolerable_copy "destinatários GPG: PULSO_VAULT_RECIPIENTS vazio."
    tolerable_copy "PULSO_OFFSITE_DIR vazio ou indisponível"
  fi
  if ((FAILURES > 0)); then
    echo "Pré-verificação: ${FAILURES} falhas."
    die "pré-verificação falhou: nada foi iniciado"
  fi
  echo "PREFLIGHT_OK"
}
psql_admin() {
  case "$1" in
    "$SEND_IDLE_SQL") echo "${FAKE_IDLE:-0 0}" ;;
    "$COUNTS_SQL") echo "${FAKE_LIVE_COUNTS}" ;;
    "$TABLE_TOTAL_SQL") echo "${FAKE_LIVE_NTABLES:-3}" ;;
    "$TABLE_COUNTS_SQL") printf '%s\n' "${FAKE_LIVE_TABLES}" ;;
    "$SCHEMA_LINES_SQL") printf '%s\n' "${FAKE_LIVE_SCHEMA-$SCHEMA_LIVE}" ;;
    "$RECIPIENTS_MD5_SQL") echo "${FAKE_LIVE_REC:-rec-1}" ;;
    *to_regclass*) [[ "${FAKE_EAT_STDIN:-0}" != 1 ]] || cat >/dev/null; echo t ;;
    *"count(*) FROM webhook_events"*) echo 50 ;;
    *) echo "psql inesperado" >&2; return 1 ;;
  esac
}
fake_dc() {
  case "$*" in
    *pg_dump*)
      [[ "${FAKE_DUMP_RC:-0}" == 0 ]] || { echo "pg_dump: falha sintética" >&2; return 1; }
      printf '%s' "${FAKE_DUMP_BYTES-$DUMP_BYTES}" ;;
    "up -d --no-build --wait postgres") [[ "${FAKE_EAT_STDIN:-0}" != 1 ]] || cat >/dev/null; return 0 ;;
    "run --rm migrate") echo "MIGRATE_RAN" ;;
    "run --rm migrate current") echo "b8d4f1a6c3e9 (head)" ;;
    *) echo "compose inesperado: $*" >&2; return 1 ;;
  esac
}
docker() {
  local last=${!#}
  case "$1" in
    ps) [[ " $* " == *"service=worker"* ]] && printf '%s' "${FAKE_RUNNING_WORKERS:-}" ;;
    run)
      echo "$*" >>"$FAKE_DOCKER_LOG"
      if [[ " $* " == *" -d "* ]]; then [[ "${FAKE_RESTORE_UP:-1}" == 1 ]]; return; fi
      [[ "${FAKE_LIST_RC:-0}" == 0 ]] || return 1
      local i
      for ((i = 0; i < ${FAKE_TOC_TABLES:-3}; i++)); do
        echo "$((i + 1)); 0 1 TABLE DATA public t$i pulso_owner"
      done ;;
    exec)
      case "$3" in
        pg_isready) return 0 ;;
        pg_restore)
          [[ "${FAKE_RESTORE_RC:-0}" == 0 ]] ||
            { echo "ERROR: violates constraint: ($RESTORE_SECRET)" >&2; return 1; } ;;
        psql)
          case "$last" in
            "SELECT version_num FROM alembic_version") echo "${FAKE_R_REV:-a3e8c5f1b7d2}" ;;
            "$COUNTS_SQL") echo "${FAKE_R_COUNTS:-$FAKE_LIVE_COUNTS}" ;;
            "$TABLE_COUNTS_SQL") printf '%s\n' "${FAKE_R_TABLES:-$FAKE_LIVE_TABLES}" ;;
            "$SCHEMA_LINES_SQL") printf '%s\n' "${FAKE_R_SCHEMA-$SCHEMA_RESTORED}" ;;
            "$RECIPIENTS_MD5_SQL") echo "${FAKE_R_REC:-rec-1}" ;;
            *) return 1 ;;
          esac ;;
        *) return 1 ;;
      esac ;;
    rm) return 0 ;;
    *) echo "docker inesperado: $1" >&2; return 1 ;;
  esac
}
eval "$(declare -f load | sed '1s/^load/real_load/')"
load() { real_load; DC=(fake_dc); }
case "$1" in
  backup-local) cmd_backup_local ;;
  restore-check-local) cmd_restore_check_local "$2" ;;
  migrate) cmd_migrate ;;
  age) load; echo "$(latest_backup_age_min)" ;;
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
GOOD_CONTAINERS = (
    "pulso-homolog-api-1 WA_REAL_SEND_ENABLED=false\n"
    "pulso-homolog-worker-1 WA_REAL_SEND_ENABLED=false\n"
    "pulso-homolog-worker-1 WA_SEND_CAMPAIGN_IDS="
)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "mnt" / "pulso-homolog"
    for sub in ("config", "pgdata", "vault", "backups", "logs", "tmp"):
        (root / sub).mkdir(parents=True)
    (root / "config" / "app.env").write_text("WA_PROVIDER=d360\nWA_REAL_SEND_ENABLED=false\n")
    (root / "config" / "compose.env").write_text(
        f"PULSO_PROJECT=pulso-homolog\nPULSO_HOMOLOG_ROOT={root}\nPULSO_APP_ENV_FILE={root}/config/app.env\n"
        f"PULSO_HOMOLOG_PGDATA_DIR={root}/pgdata\nPOSTGRES_DB=pulso\n"
    )
    return root


def fingerprint(lines: str) -> str:
    """O SCHEMA_FINGERPRINT_PY do próprio homolog.sh, sobre as linhas dadas."""
    proc = subprocess.run(
        [BASH, "-c", 'source "$1"; schema_fingerprint', "fp", str(SCRIPT)],
        input=lines,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def run(root: Path, *args: str, stdin: str = "", **extra: str | None) -> tuple[int, str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/tmp"),
        "HOMOLOG_SCRIPT": str(SCRIPT),
        "PULSO_HOMOLOG_ENV": str(root / "config" / "compose.env"),
        "PULSO_HOMOLOG_LUKS_UUID": UUID,
        "PULSO_HOMOLOG_LUKS_MAPPER": "pulso-teste",
        "PULSO_HOMOLOG_LUKS_FILE": "/var/lib/pulso-teste/teste.luks",
        "PULSO_HOMOLOG_RECEIVE_ONLY": "1",
        "FAKE_REAL_ROOT": str(root),
        "FAKE_VOLUME": "\n".join(f"{k}={v}" for k, v in GOOD_VOLUME.items()),
        "FAKE_CONTAINERS": GOOD_CONTAINERS,
        "FAKE_RUNNING_WORKERS": "pulso-homolog-worker-1",
        "FAKE_DOCKER_LOG": str(root.parent / "docker.log"),
        "FAKE_LIVE_COUNTS": LIVE_COUNTS,
        "FAKE_LIVE_TABLES": LIVE_TABLES,
        "DUMP_BYTES": DUMP_BYTES,
        "RESTORE_SECRET": RESTORE_SECRET,
        "SCHEMA_LIVE": SCHEMA_LIVE,
        "SCHEMA_RESTORED": SCHEMA_RESTORED,
        **extra,
    }
    clean: dict[str, str] = {k: v for k, v in env.items() if v is not None}
    proc = subprocess.run(
        [BASH, "-c", HARNESS, "harness", *args],
        env=clean,
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return proc.returncode, proc.stdout + proc.stderr


def local_dir(root: Path) -> Path:
    return root / "backups-local"


def dumps(root: Path) -> list[Path]:
    return sorted(local_dir(root).glob("pulso-*.local.dump"))


def make_backup(root: Path, **extra: str) -> Path:
    rc, out = run(root, "backup-local", **extra)
    assert rc == 0, out
    (dump,) = dumps(root)
    return dump


def make_verified(root: Path, **extra: str) -> Path:
    dump = make_backup(root, **extra)
    rc, out = run(root, "restore-check-local", str(dump), **extra)
    assert rc == 0, out
    return dump


def phrase(dump: Path) -> str:
    return f"MIGRAR SEM COPIA FORA DA MAQUINA {dump.name}\n"


def migrate(root: Path, dump: Path | str | None, stdin: str = "", **extra: str | None) -> tuple[int, str]:
    if dump is not None:
        extra["PULSO_HOMOLOG_LOCAL_BACKUP_EXCEPTION"] = str(dump)
    return run(root, "migrate", stdin=stdin, **extra)


def assert_never_leaks(out: str) -> None:
    assert DUMP_BYTES not in out and RESTORE_SECRET not in out


# ---------------------------------------------------------------- backup-local


def test_backup_local_writes_only_inside_the_volume_with_tight_permissions(root: Path) -> None:
    rc, out = run(root, "backup-local")
    assert rc == 0, out
    (dump,) = dumps(root)
    sha = dump.with_name(dump.name + ".sha256")
    assert dump.read_text() == DUMP_BYTES and sha.read_text().split()[1] == dump.name
    assert oct(local_dir(root).stat().st_mode & 0o777) == "0o700"
    assert oct(dump.stat().st_mode & 0o777) == oct(sha.stat().st_mode & 0o777) == "0o400"
    assert "NÃO há proteção fora da máquina" in out and "T11 fechada" in out and "fila parada" in out
    assert_never_leaks(out)
    assert not list(local_dir(root).glob("*.partial"))
    # O índice é lido num contêiner sem rede, só leitura e sem log do Docker.
    listing = (root.parent / "docker.log").read_text()
    assert "--network none" in listing and "--read-only" in listing and "--log-driver none" in listing


def test_local_backup_never_counts_as_the_official_backup(root: Path) -> None:
    make_backup(root)
    rc, out = run(root, "age")
    assert rc == 0 and out.strip() == "999999"


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ({"FAKE_LUKS": "0"}, "volume cifrado"),
        ({"FAKE_VOLUME": "target=@ROOT\nsource=/dev/sda1"}, "esperado /dev/mapper/pulso-teste"),
        ({"FAKE_VOLUME": ""}, "não é um ponto de montagem"),
        ({"PULSO_HOMOLOG_RECEIVE_ONLY": "0"}, "exceção do receive-only"),
        ({"PULSO_HOMOLOG_MOCK_LOCAL": "1"}, "não se combina"),
        ({"FAKE_CONTAINERS": "pulso-homolog-worker-1 WA_REAL_SEND_ENABLED=true"}, "T11 aberta"),
        ({"FAKE_CONTAINERS": "pulso-homolog-tools-run-1 WA_REAL_SEND_ENABLED=true"}, "T11 aberta"),
        (
            {"FAKE_CONTAINERS": GOOD_CONTAINERS.replace("WA_SEND_CAMPAIGN_IDS=", "WA_SEND_CAMPAIGN_IDS=8")},
            "go-live ativo",
        ),
        ({"FAKE_CONTAINERS": "pulso-homolog-api-1 WA_REAL_SEND_ENABLED=false"}, "T11 não comprovada"),
        ({"FAKE_IDLE": "1 0"}, "fila não está parada"),
        ({"FAKE_IDLE": "0 1"}, "fila não está parada"),
        ({"FAKE_DUMP_RC": "1"}, "pg_dump falhou"),
        ({"FAKE_DUMP_BYTES": ""}, "pg_dump vazio"),
        ({"FAKE_LIST_RC": "1"}, "ilegível ou truncado"),
        ({"FAKE_TOC_TABLES": "2"}, "dump incompleto"),
    ],
)
def test_backup_local_refuses_and_leaves_no_dump(root: Path, extra: dict[str, str], expected: str) -> None:
    rc, out = run(root, "backup-local", **extra)
    assert rc != 0 and expected in out, out
    assert (
        dumps(root) == [] and not list(local_dir(root).glob("*.partial"))
        if local_dir(root).exists()
        else True
    )
    assert_never_leaks(out)


def test_backup_local_refuses_a_symlinked_directory(root: Path, tmp_path: Path) -> None:
    outside = tmp_path / "fora"
    outside.mkdir()
    local_dir(root).symlink_to(outside)
    rc, out = run(root, "backup-local")
    assert rc != 0 and "link simbólico" in out
    assert list(outside.iterdir()) == []


# ---------------------------------------------------------------- restore-check-local


def test_restore_check_local_restores_compares_and_certifies(root: Path) -> None:
    dump = make_backup(root)
    rc, out = run(root, "restore-check-local", str(dump))
    assert rc == 0, out
    cert = dump.with_name(dump.name + ".verified").read_text().splitlines()
    sha = dump.with_name(dump.name + ".sha256").read_text().split()[0]
    assert "atestado=restore-check-local" in cert and f"sha256={sha}" in cert
    assert (
        "fora_da_maquina=NAO" in cert
        and "destinatarios_md5=rec-1" in cert
        and f"schema_sha256={fingerprint(SCHEMA_LIVE)}" in cert
    )
    run_line = next(
        line for line in (root.parent / "docker.log").read_text().splitlines() if " -d " in f" {line} "
    )
    for flag in ("--network none", "--log-driver none", "type=tmpfs", "readonly"):
        assert flag in run_line
    assert_never_leaks(out)


def test_restore_check_accepts_more_webhook_rows_in_use_but_never_fewer(root: Path) -> None:
    dump = make_backup(root)
    more = LIVE_TABLES.replace("webhook_events 50", "webhook_events 52")
    rc, out = run(root, "restore-check-local", str(dump), FAKE_LIVE_TABLES=more, FAKE_R_TABLES=LIVE_TABLES)
    assert rc == 0, out
    dump.with_name(dump.name + ".verified").chmod(0o600)
    dump.with_name(dump.name + ".verified").unlink()
    fewer = LIVE_TABLES.replace("webhook_events 50", "webhook_events 49")
    rc, out = run(root, "restore-check-local", str(dump), FAKE_LIVE_TABLES=fewer, FAKE_R_TABLES=LIVE_TABLES)
    assert rc != 0 and "menos em uso" in out


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ({"FAKE_RESTORE_RC": "1"}, "NÃO serve para recuperação"),
        ({"FAKE_RESTORE_UP": "0"}, "Postgres descartável não subiu"),
        ({"FAKE_R_REV": "outra"}, "revisão do backup"),
        ({"FAKE_R_COUNTS": "a3e8c5f1b7d2 50 50 3 443"}, "SHA-256 divergente"),
        ({"FAKE_R_SCHEMA": SCHEMA_RESTORED.replace("'unknown'", "'outro'")}, "schema restaurado diferente"),
        ({"FAKE_R_SCHEMA": ""}, "impressão digital do schema restaurado"),
        ({"FAKE_R_REC": "rec-2"}, "destinatários de campanha diferentes"),
        ({"FAKE_R_TABLES": LIVE_TABLES.replace("campaigns 9", "campaigns 8")}, "contagens por tabela"),
        ({"FAKE_R_TABLES": LIVE_TABLES + "\nextra 1"}, "contagens por tabela"),
        ({"FAKE_CONTAINERS": "pulso-homolog-worker-1 WA_REAL_SEND_ENABLED=true"}, "T11 aberta"),
    ],
)
def test_restore_check_local_failures_never_certify(root: Path, extra: dict[str, str], expected: str) -> None:
    dump = make_backup(root)
    rc, out = run(root, "restore-check-local", str(dump), **extra)
    assert rc != 0 and expected in out, out
    assert not dump.with_name(dump.name + ".verified").exists()
    assert_never_leaks(out)
    if extra.get("FAKE_RESTORE_RC"):
        (err,) = (root / "logs").glob("restore-check-local-*.err")  # a mensagem fica no LUKS, 0600
        assert RESTORE_SECRET in err.read_text() and oct(err.stat().st_mode & 0o777) == "0o600"


def test_restore_check_local_refuses_tampered_or_misplaced_files(root: Path, tmp_path: Path) -> None:
    dump = make_backup(root)
    dump.chmod(0o600)
    dump.write_text(DUMP_BYTES + "x")
    rc, out = run(root, "restore-check-local", str(dump))
    assert rc != 0 and "SHA-256 não confere" in out
    outside = tmp_path / dump.name
    shutil.copy(dump, outside)
    rc, out = run(root, "restore-check-local", str(outside))
    assert rc != 0 and "esperado um pulso-<UTC>.local.dump" in out


# ---------------------------------------------------------------- migrate: padrão e exceção


def test_default_migrate_still_requires_the_official_backup(root: Path) -> None:
    make_verified(root)  # um backup local atestado não muda o padrão sem a exceção nomeada
    rc, out = migrate(root, None)
    assert rc != 0 and "rode homolog.sh backup antes" in out and "MIGRATE_RAN" not in out


def test_migrate_with_the_certified_exception_runs_and_is_audited(root: Path) -> None:
    dump = make_verified(root)
    rc, out = migrate(root, dump, stdin=phrase(dump))
    assert rc == 0 and "MIGRATE_RAN" in out, out
    assert "NÃO há cópia fora da máquina" in out
    log = (root / "logs" / "exceptions.log").read_text().splitlines()
    assert len(log) == 1 and f"arquivo={dump.name}" in log[0] and "exceção=backup-local" in log[0]
    assert_never_leaks(out)


def _expire(path: Path, seconds: int) -> None:
    old = time.time() - seconds
    os.utime(path, (old, old))


@pytest.mark.parametrize(
    "case",
    [
        "luks_not_mounted",
        "t11_open",
        "golive_scope",
        "queue_busy",
        "checksum_divergent",
        "corrupted_restore",
        "old_backup",
        "missing_certificate",
        "certificate_for_other_file",
        "path_outside",
        "symlink_outside",
        "wrong_confirmation",
        "no_confirmation",
        "recipients_changed",
        "schema_changed",
        "not_receive_only",
    ],
)
def test_every_missing_guarantee_blocks_the_migration(root: Path, tmp_path: Path, case: str) -> None:
    extra: dict[str, str] = {}
    if case == "corrupted_restore":
        dump = make_backup(root)
        rc, _ = run(root, "restore-check-local", str(dump), FAKE_RESTORE_RC="1")
        assert rc != 0
    else:
        dump = make_verified(root)
    target: Path | str = dump
    stdin = phrase(dump)
    match case:
        case "luks_not_mounted":
            extra["FAKE_LUKS"] = "0"
        case "t11_open":
            extra["FAKE_CONTAINERS"] = "pulso-homolog-worker-1 WA_REAL_SEND_ENABLED=true"
        case "golive_scope":
            extra["FAKE_CONTAINERS"] = GOOD_CONTAINERS.replace(
                "WA_SEND_CAMPAIGN_IDS=", "WA_SEND_CAMPAIGN_IDS=8"
            )
        case "queue_busy":
            extra["FAKE_IDLE"] = "1 0"
        case "checksum_divergent":
            dump.chmod(0o600)
            dump.write_text(DUMP_BYTES + "alterado")
        case "old_backup":
            _expire(dump, 61 * 60)
        case "missing_certificate":
            dump.with_name(dump.name + ".verified").unlink()
        case "certificate_for_other_file":
            cert = dump.with_name(dump.name + ".verified")
            cert.chmod(0o600)
            cert.write_text(cert.read_text().replace("sha256=", "sha256=0"))
        case "path_outside":
            target = tmp_path / dump.name
            for suffix in ("", ".sha256", ".verified"):
                shutil.copy(dump.with_name(dump.name + suffix), tmp_path / (dump.name + suffix))
        case "symlink_outside":
            outside = tmp_path / "fora"
            outside.mkdir()
            moved = outside / dump.name
            for suffix in ("", ".sha256", ".verified"):
                shutil.copy(dump.with_name(dump.name + suffix), outside / (dump.name + suffix))
            link = local_dir(root) / "pulso-20990101T000000Z.local.dump"
            link.symlink_to(moved)
            target = link
        case "wrong_confirmation":
            stdin = "MIGRAR\n"
        case "no_confirmation":
            stdin = ""
        case "recipients_changed":
            extra["FAKE_LIVE_REC"] = "rec-2"
        case "schema_changed":
            extra["FAKE_LIVE_SCHEMA"] = SCHEMA_LIVE.replace("'deferred'", "'adiada'")
        case "not_receive_only":
            extra["PULSO_HOMOLOG_RECEIVE_ONLY"] = "0"
    rc, out = migrate(root, target, stdin=stdin, **extra)
    assert rc != 0, out
    assert "MIGRATE_RAN" not in out
    assert not (root / "logs" / "exceptions.log").exists()
    assert_never_leaks(out)


# ---------------------------------------------------------------- estático


def test_local_backup_code_never_prints_the_dump_nor_uses_unencrypted_temp_dirs() -> None:
    body = SCRIPT.read_text()
    block = body[
        body.index("# ---------- Exceção operacional: backup só no LUKS") : body.index("cmd_migrate() {")
    ]
    assert "/tmp" not in block and "mktemp" not in block and "tee " not in block
    assert 'cat "$file"' not in block and 'cat "$out' not in block
    assert block.count("--log-driver none \\\n") == 2  # índice do dump e Postgres descartável
    assert "pg_dump -U pulso_admin" in block and '>"$out.partial" 2>"$err"' in block
    assert "--single-transaction /backup.dump" in block
    dispatch = body[body.index('    backup) cmd_backup "$@" ;;') :]
    assert (
        "backup-local) cmd_backup_local" in dispatch
        and "restore-check-local) cmd_restore_check_local" in dispatch
    )


# ---------------------------------------------------------------- impressão digital do schema


def test_postgres_reserialization_after_restore_is_equivalent() -> None:
    assert fingerprint(SCHEMA_LIVE) == fingerprint(SCHEMA_RESTORED)
    for live, restored in (
        (CHECK_LIVE, CHECK_RESTORED),
        (QUEUE_LIVE, QUEUE_RESTORED),
        (INDEX_LIVE, INDEX_RESTORED),
    ):
        assert live != restored and fingerprint(live) == fingerprint(restored)


def test_the_rule_never_touches_what_is_already_canonical() -> None:
    # A forma restaurada e qualquer linha sem o padrão passam intactas: só a reescrita comprovada é desfeita.
    assert fingerprint(CHECK_RESTORED) != fingerprint(CHECK_RESTORED.replace("::text])", "::text, NULL])"))
    assert fingerprint(COMMON) != fingerprint(COMMON.replace("PRIMARY KEY (id)", "PRIMARY KEY (id, status)"))


def _swap(text: str, old: str, new: str) -> str:
    assert old in text, old
    return text.replace(old, new)


@pytest.mark.parametrize(
    ("original", "changed"),
    [
        # CHECK: constante trocada, removida ou acrescentada
        (CHECK_LIVE, _swap(CHECK_LIVE, "'unknown'", "'unknowN'")),
        (CHECK_LIVE, _swap(CHECK_LIVE, f", 'unknown'{_V}", "")),
        (CHECK_LIVE, _swap(CHECK_LIVE, f"'unknown'{_V}", f"'unknown'{_V}, 'expired'{_V}")),
        # CHECK: operador e quantificador
        (CHECK_LIVE, _swap(CHECK_LIVE, "= ANY", "<> ANY")),
        (CHECK_LIVE, _swap(CHECK_LIVE, "= ANY", "= ALL")),
        # CHECK: tipos (do elemento, do array e da coluna)
        (CHECK_LIVE, _swap(CHECK_LIVE, f"'queued'{_V}", "'queued'::text")),
        (CHECK_LIVE, _swap(CHECK_LIVE, "])::text[]", "])::character varying[]")),
        (CHECK_LIVE, _swap(CHECK_LIVE, "((status)::text", "((status)::character varying")),
        # CHECK: conectivo e predicado
        (QUEUE_LIVE, _swap(QUEUE_LIVE, ") OR (next_attempt_at", ") AND (next_attempt_at")),
        (QUEUE_LIVE, _swap(QUEUE_LIVE, "IS NOT NULL", "IS NULL")),
        # Índice parcial: predicado, colunas e método
        (INDEX_LIVE, _swap(INDEX_LIVE, "'deferred'", "'sending'")),
        (INDEX_LIVE, _swap(INDEX_LIVE, f", 'deferred'{_V}", "")),
        (INDEX_LIVE, _swap(INDEX_LIVE, "= ANY", "<> ALL")),
        (INDEX_LIVE, _swap(INDEX_LIVE, "(next_attempt_at, id)", "(id, next_attempt_at)")),
        (INDEX_LIVE, _swap(INDEX_LIVE, "USING btree", "USING hash")),
        (INDEX_LIVE, INDEX_LIVE.split(" WHERE ")[0]),
    ],
)
def test_real_differences_are_never_normalized_away(original: str, changed: str) -> None:
    assert fingerprint(original) != fingerprint(changed)
    # Também contra a forma restaurada: a mudança nunca "casa" com a serialização do Postgres.
    restored = {CHECK_LIVE: CHECK_RESTORED, QUEUE_LIVE: QUEUE_RESTORED, INDEX_LIVE: INDEX_RESTORED}[original]
    assert fingerprint(restored) != fingerprint(changed)


def test_logical_precedence_is_never_normalized_away() -> None:
    in_list = f"((status)::text = ANY ((ARRAY['a'{_V}, 'b'{_V}])::text[]))"
    grouped_or = f"con|t|ck_t|c|CHECK (((({in_list} OR (x IS NULL)) AND (y IS NULL))))"
    grouped_and = f"con|t|ck_t|c|CHECK ((({in_list} OR ((x IS NULL) AND (y IS NULL)))))"
    assert fingerprint(grouped_or) != fingerprint(grouped_and)


def test_an_empty_schema_never_yields_a_fingerprint() -> None:
    proc = subprocess.run(
        [BASH, "-c", 'source "$1"; schema_fingerprint', "fp", str(SCRIPT)],
        input="",
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode != 0 and proc.stdout == ""


def test_tables_and_recipients_comparison_stays_mandatory() -> None:
    body = SCRIPT.read_text()
    check = body[body.index("cmd_restore_check_local() {") : body.index("local_backup_exception() {")]
    for required in (
        '[[ "$v_rec" == "$l_rec" ]]',
        'compare_table_counts "$v_tables" "$l_tables"',
        '[[ "$v_schema" == "$l_schema" ]]',
        '"$(cut -d\' \' -f4 <<<"$v_counts")" == "0"',
    ):
        assert required in check, required
    exc = body[body.index("local_backup_exception() {") : body.index("cmd_migrate() {")]
    assert '"destinatarios_md5=$l_rec"' in exc and '"schema_sha256=$l_schema"' in exc


def test_confirmation_survives_docker_commands_that_read_stdin(root: Path) -> None:
    # O docker real (compose up, exec -T) consome o stdin: a frase tem de vir do fd 3 guardado antes deles.
    dump = make_verified(root)
    rc, out = migrate(root, dump, stdin=phrase(dump), FAKE_EAT_STDIN="1")
    assert rc == 0 and "MIGRATE_RAN" in out, out
    rc, out = migrate(root, dump, stdin="MIGRAR\n", FAKE_EAT_STDIN="1")
    assert rc != 0 and "MIGRATE_RAN" not in out


# ------------------------------------- preflight × exceção (13/11/2026, falha vista no terminal do Victor)


def test_exception_without_receive_only_is_refused_before_any_docker(root: Path) -> None:
    # O comando que falhou: exceção definida, sem PULSO_HOMOLOG_RECEIVE_ONLY=1, sem GPG nem offsite.
    dump = make_verified(root)
    for value in (None, "0"):
        rc, out = migrate(
            root, dump, stdin=phrase(dump), FAKE_EAT_STDIN="1", PULSO_HOMOLOG_RECEIVE_ONLY=value
        )
        assert rc != 0 and "só vale no receive-only" in out and "PULSO_HOMOLOG_RECEIVE_ONLY=1" in out, out
        assert "PREFLIGHT_OK" not in out and "MIGRATE_RAN" not in out
        assert "Pré-verificação" not in out  # recusa antes do preflight e de qualquer comando Docker
    assert not (root / "logs" / "exceptions.log").exists()


def test_official_path_without_gpg_or_offsite_is_still_refused(root: Path) -> None:
    # Sem a exceção e fora do receive-only, o preflight oficial continua exigindo GPG e destino fora.
    rc, out = run(root, "migrate", PULSO_HOMOLOG_RECEIVE_ONLY=None)
    assert rc != 0 and "Pré-verificação: 2 falhas." in out and "pré-verificação falhou" in out, out
    assert "FALHA   destinatários GPG" in out and "FALHA   PULSO_OFFSITE_DIR" in out
    assert "MIGRATE_RAN" not in out


def test_valid_exception_passes_the_receive_only_preflight_only_as_accepted_risk(root: Path) -> None:
    dump = make_verified(root)
    rc, out = migrate(root, dump, stdin=phrase(dump), FAKE_EAT_STDIN="1")
    assert rc == 0 and "PREFLIGHT_OK" in out and "MIGRATE_RAN" in out, out
    assert out.count("RISCO ACEITO no receive-only") == 2 and "FALHA" not in out


def test_receive_only_preflight_alone_never_replaces_the_backup(root: Path) -> None:
    # O preflight passar não basta: sem exceção (ou com uma inválida) e sem backup oficial, nada migra.
    rc, out = migrate(root, None)
    assert rc != 0 and "PREFLIGHT_OK" in out and "MIGRATE_RAN" not in out
    rc, out = migrate(root, root / "backups-local" / "pulso-20261113T000000Z.local.dump", stdin="x\n")
    assert rc != 0 and "MIGRATE_RAN" not in out
