"""Homologação local: override do compose, entrada do ngrok, modelos de config e script de operação.

Só leitura de arquivos: sem Docker, rede ou banco. A validação real (pilha descartável, eventos sintéticos
pela entrada do ngrok) é `make homolog-check` (infra/homolog/check_synthetic.py).
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[3]
HOMOLOG = ROOT / "infra" / "homolog"
OVERRIDE = HOMOLOG / "docker-compose.homolog.yml"
SYNTHETIC = HOMOLOG / "synthetic.override.yml"
COMPOSE_ENV = HOMOLOG / "compose.env.example"
APP_ENV = HOMOLOG / "app.env.example"
SCRIPT = HOMOLOG / "homolog.sh"
REHEARSAL = HOMOLOG / "luks_rehearsal.sh"
LUKS_CREATE = HOMOLOG / "luks_create.sh"
COMPOSE_READ_EXAMPLES = (
    ROOT / "backend" / ".env.production.example",
    ROOT / "infra" / "prod" / "compose.env.example",
    COMPOSE_ENV,
    APP_ENV,
)


@pytest.fixture(scope="module")
def override() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(OVERRIDE.read_text())
    return data


def test_override_only_adds_the_loopback_ingress(override: dict[str, Any]) -> None:
    assert set(override["services"]) == {"web"}  # T11, redes, papéis e limites vêm intactos da produção
    web = override["services"]["web"]
    assert web["ports"] == ["127.0.0.1:${PULSO_INGRESS_PORT:-28090}:8090"]
    assert (
        "environment" not in override["services"]["web"] or "WA_REAL_SEND_ENABLED" not in web["environment"]
    )
    assert web["command"][-3:] == ["/etc/caddy/Caddyfile.homolog", "--adapter", "caddyfile"]


def test_database_lives_in_the_chosen_directory(override: dict[str, Any]) -> None:
    pgdata = override["volumes"]["pgdata"]
    assert pgdata["driver_opts"] == {
        "type": "none",
        "o": "bind",
        "device": "${PULSO_HOMOLOG_PGDATA_DIR:?defina PULSO_HOMOLOG_PGDATA_DIR "
        "(diretório no volume cifrado)}",
    }


def test_ingress_accepts_only_the_webhook() -> None:
    text = (HOMOLOG / "Caddyfile.homolog").read_text()
    assert text.startswith("# ") and "import /etc/caddy/Caddyfile" in text
    block = text.split("http://:8090 {", 1)[1]
    assert "method POST" in block and "path /webhooks/whatsapp" in block
    assert block.count("reverse_proxy") == 1 and "respond 404" in block
    policy: dict[str, Any] = yaml.safe_load((HOMOLOG / "ngrok-policy.yml").read_text())
    rule = policy["on_http_request"][0]
    assert rule["expressions"] == ["!(req.method == 'POST' && req.url.path == '/webhooks/whatsapp')"]
    assert rule["actions"][0]["config"]["status_code"] == 404


def test_synthetic_override_blackholes_every_provider_host() -> None:
    data: dict[str, Any] = yaml.safe_load(SYNTHETIC.read_text())
    for name in ("api", "worker", "migrate", "tools"):
        hosts = dict(item.rsplit(":", 1) for item in data["services"][name]["extra_hosts"])
        assert hosts["waba-v2.360dialog.io"] == "0.0.0.0", name
        assert hosts["graph.facebook.com"] == "0.0.0.0", name
    assert (
        "synthetic.override.yml" in SCRIPT.read_text().split('PULSO_HOMOLOG_SYNTHETIC:-}" == "1"', 1)[1][:200]
    )


def test_homolog_compose_env_is_loopback_only_and_without_secrets() -> None:
    values = dotenv_values(COMPOSE_ENV)
    assert values["PULSO_BIND_ADDR"] == "127.0.0.1"
    assert values["PULSO_TLS"] == "internal"
    assert values["PULSO_PROJECT"] == "pulso-homolog"
    for key in (
        "POSTGRES_PASSWORD",
        "PULSO_OWNER_PASSWORD",
        "PULSO_APP_PASSWORD",
        "PULSO_IMAGE_TAG",
        "PULSO_NGROK_URL",
    ):
        assert values[key] in ("", None), key
    # Redes diferentes das padrões de produção (172.30.10/20): convivem na mesma máquina.
    assert values["PULSO_EDGE_SUBNET"] != "172.30.10.0/24"
    assert values["PULSO_BACKEND_SUBNET"] != "172.30.20.0/24"


def test_homolog_compose_env_documents_every_variable() -> None:
    referenced: set[str] = set()
    for path in (ROOT / "docker-compose.prod.yml", OVERRIDE):
        referenced |= set(re.findall(r"\$\{([A-Z0-9_]+)", path.read_text()))
    assert referenced <= set(dotenv_values(COMPOSE_ENV)), referenced - set(dotenv_values(COMPOSE_ENV))


def test_homolog_app_env_keeps_every_lock_closed() -> None:
    values = dotenv_values(APP_ENV)
    assert values["WA_PROVIDER"] == "mock"
    assert values["WA_REAL_SEND_ENABLED"] == "false"
    assert values["D360_DIRECT_WEBHOOK_CONFIRMED"] == "false"
    assert values["D360_API_KEY"] == ""
    assert values["WA_BUSINESS_PHONE"] == ""  # o número real nunca fica em arquivo versionado
    assert values["MOCK_EMIT_WEBHOOKS"] == "false"
    assert values["EVENT_PROCESSOR_ENABLED"] == "false"
    assert "DATABASE_URL" not in values


@pytest.mark.parametrize("path", COMPOSE_READ_EXAMPLES, ids=lambda p: p.name)
def test_empty_values_never_carry_an_inline_comment(path: Path) -> None:
    """O env_file do Compose lê `KEY=   # texto` como o valor "# texto" (senha, segredo HMAC, códigos)."""
    offending = [line for line in path.read_text().splitlines() if re.match(r"^[A-Z0-9_]+=\s+#", line)]
    assert offending == []


def test_operation_script_guards() -> None:
    text = SCRIPT.read_text()
    # Gate de criptografia: nunca pulado, nem com PULSO_HOMOLOG_SKIP_PREFLIGHT.
    skip = text.split('if [[ "${PULSO_HOMOLOG_SKIP_PREFLIGHT:-}" == "1" ]]; then', 1)[1].split("fi", 1)[0]
    assert "encryption_gate" in skip
    # Sem criptografia, só com mock ou na validação sintética.
    gate = text.split("encryption_gate() {", 1)[1].split("\n}\n", 1)[0]
    allowed = text.split("unencrypted_allowed() {", 1)[1].split("\n}\n", 1)[0]
    assert "elif unencrypted_allowed; then" in gate
    rule = 'PULSO_HOMOLOG_ALLOW_UNENCRYPTED:-}" == "1" && ("$provider" == "mock" || "$synthetic" == "1")'
    assert rule in allowed
    assert "up -d --no-build --wait" in text and " down --timeout 60" in text
    assert " down -v" not in text and "--volumes" not in text
    # A T11 só abre em contêiner descartável (envio único e executor da campanha restrita), nunca no up.
    assert text.count("-e WA_REAL_SEND_ENABLED=true") == 2  # o resto são mensagens ao operador
    assert "run --rm --no-deps -e WA_REAL_SEND_ENABLED=true worker python -m scripts.single_send send" in text
    assert 'run --rm --no-deps -e WA_REAL_SEND_ENABLED=true worker "${RC[@]}" run "$@"' in text
    assert "RC=(python -m scripts.restricted_campaign)" in text
    runner = _function(text, "cmd_campaign_run")
    assert 'read -r -p "Digite ABRIR T11 PARA A CAMPANHA RESTRITA' in runner
    for name in ("check", "authorize", "events", "show", "revoke"):
        assert f'run --rm --no-deps tools "${{RC[@]}}" {name} "$@"' in _function(text, f"cmd_campaign_{name}")
    # O restore nunca escreve dados restaurados em disco: Postgres descartável sem rede e em tmpfs.
    assert "--network none" in text and "type=tmpfs,destination=/var/lib/postgresql/data" in text
    # Backup só sai cifrado e conferido.
    assert "pg_dump -U pulso_admin" in text and "| encrypt_to" in text and "sha256sum -c" in text
    assert "source " not in text  # config nunca é executada


def _function(text: str, name: str) -> str:
    return text.split(f"{name}() {{", 1)[1].split("\n}\n", 1)[0]


def test_encryption_is_proven_by_the_mount_not_by_the_directory() -> None:
    text = SCRIPT.read_text()
    mount = _function(text, "encrypted_mount")
    assert "findmnt -no SOURCE --target" in mount and "/dm/uuid" in mount and "CRYPT-LUKS2-*" in mount
    gate = _function(text, "encryption_gate")
    assert "critical_paths" in gate  # config, banco, cofre, backups, logs e tmp na MESMA montagem cifrada
    paths = _function(text, "critical_paths")
    for item in ("PULSO_HOMOLOG_PGDATA_DIR", "$ROOT/config", "$ROOT/vault", "$ROOT/backups", "$ROOT/tmp"):
        assert item in paths, item
    # Dado decifrado (cofre, configuração) só vai para o volume cifrado.
    assert "require_encrypted_dest" in _function(text, "cmd_vault_restore")
    assert "require_encrypted_dest" in _function(text, "cmd_config_restore")


def test_backup_carries_the_config_for_two_people() -> None:
    text = SCRIPT.read_text()
    # Lista fechada: nada de cache, sessão ou temporário.
    assert "CONFIG_FILES=(config/compose.env config/app.env)\n" in text
    recipients = _function(text, "recipient_list")
    assert "^[0-9A-F]{40}$" in recipients and "n >= 2" in recipients
    backup = _function(text, "cmd_backup")
    assert "write_config_bundle" in backup and "verify_recipients" in backup and "sha256sum -c" in backup
    assert "--list-only" in _function(text, "verify_recipients")  # confere sem chave privada


def test_restore_never_overwrites_and_always_asks() -> None:
    text = SCRIPT.read_text()
    restore = _function(text, "cmd_restore")
    order = [
        "restore_target_gate",
        "verify_backup_file",
        'confirm "RESTAURAR $base"',
        "cmd_backup",
        "stop --timeout 60 api worker",
        "CREATE DATABASE",
        "pg_restore",
        "migrate heads",
        "RENAME TO",
        "up -d --no-build --wait",
    ]
    start = restore.index("RESTORE_TS")
    positions = [restore.index(step, start if i > 2 else 0) for i, step in enumerate(order)]
    assert positions == sorted(positions), order
    # O banco em uso nunca é apagado: só o temporário (antes da troca) e o anterior, com padrão e confirmação.
    assert text.count("DROP DATABASE") == 2
    assert 'DROP DATABASE IF EXISTS \\"$RESTORE_NEW\\"' in _function(text, "restore_abort")
    drop = _function(text, "cmd_restore_drop_previous")
    assert "_prev_[0-9]{14}$" in drop and 'confirm "APAGAR $name"' in drop
    # A confirmação vem do stdin do operador (fd 3); o Docker nunca a consome.
    assert "exec 3<&0 </dev/null" in restore and "exec 3<&0 </dev/null" in drop
    assert "read -r -u 3" in _function(text, "confirm")
    target = _function(text, "restore_target_gate")
    assert "encryption_gate" in target and '"pulso-homolog"' in target and "Options.device" in target
    assert "--network none --read-only" in _function(text, "verify_backup_file")


def test_luks_rehearsal_only_prints_without_run_and_stays_in_ram() -> None:
    text = REHEARSAL.read_text()
    _head, body = text.split('if [[ "${1:-}" != "--run" ]]; then', 1)
    assert "exit 0" in body.split("fi", 1)[0]  # sem --run: só imprime o roteiro
    assert "EUID == 0" in body
    commands = [line for line in body.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    assert "mktemp -d /dev/shm/pulso-luks-ensaio.XXXXXX" in body
    for forbidden in ("/mnt/", "/var/lib/", "swapoff", "docker ", "apt ", "/dev/nvme", "/dev/sd"):
        offending = [
            line for line in commands if forbidden in line and "say " not in line and "die " not in line
        ]
        assert offending == [], forbidden
    assert "--header-backup-file /dev/stdout" in body  # o comportamento é ensaiado, não presumido


def test_luks_create_only_creates_from_scratch_and_never_deletes() -> None:
    text = LUKS_CREATE.read_text()
    _head, body = text.split('if [[ "${1:-}" != "--run" ]]; then', 1)
    assert "exit 0" in body.split("fi", 1)[0]  # sem --run: só imprime o roteiro
    lines = [line.strip() for line in body.splitlines()]
    commands = [line for line in lines if line and not line.startswith("#")]
    executed = [line for line in commands if not line.startswith(("say ", "printf ", "[["))]
    # Nunca apaga nem sobrescreve sozinho: os comandos de desfazer só aparecem como texto (say).
    forbidden_words = ("rm ", "erase", "luksErase", "--batch-mode", "-q -F", "swapoff", "wipefs")
    for forbidden in forbidden_words:
        assert [line for line in executed if forbidden in line] == [], forbidden
    # Só cria do zero: os quatro caminhos precisam não existir antes de qualquer criação.
    first_creation = body.index('install -d -m 0700 -o root -g root "$DIR"')
    assert body.index('[[ ! -e "$path" && ! -L "$path" ]]') < first_creation
    # Formatação sempre depois das guardas.
    assert body.index("guard_img\ncryptsetup luksFormat") > 0
    assert body.index("guard_mapper\n") < body.index('mkfs.ext4 -q -m 0 -L pulso-homolog-fs "$MAPPER"')
    assert body.index('chattr +i "$MNT"') < body.index('mount -o nodev,nosuid,noexec "$MAPPER" "$MNT"')
    assert "cryptsetup open --test-passphrase" in body  # a frase guardada prova que abre
    # Dono: nunca $USER (no processo root é o root). SUDO_USER conferido contra SUDO_UID, uid >= 1000 e
    # dono do repositório.
    assert [line for line in commands if "$USER" in line] == []
    assert '"${SUDO_UID:-}" == "$OWNER_UID"' in body and '"$(stat -c %u "$REPO")"' in body
    assert 'chown "$OWNER_UID:$OWNER_GID" "$MNT"' in body
    # Qualquer falha mostra o estado e como desfazer.
    assert "trap on_exit EXIT" in body.split('say "-- 0.', 1)[0]
    assert "luksHeaderBackup" not in body and "homolog.sh init" not in executed  # A7 e A8 ficam à parte


GOLIVE = HOMOLOG / "golive.override.yml"


def test_golive_override_opens_t11_only_in_the_worker_and_only_with_a_campaign_scope() -> None:
    data: dict[str, Any] = yaml.safe_load(GOLIVE.read_text())
    assert set(data) == {"services"} and set(data["services"]) == {"worker"}  # api, web e tools intactos
    env = data["services"]["worker"]["environment"]
    assert set(data["services"]["worker"]) == {"environment"}
    assert env["WA_REAL_SEND_ENABLED"] == "true"
    assert env["WA_SEND_CAMPAIGN_IDS"].startswith("${PULSO_GOLIVE_CAMPAIGN_IDS:?")  # sem escopo, não sobe
    assert env["EVENT_PROCESSOR_ENABLED"] == "true"
    assert env["EVENT_PROCESSOR_INCLUDE_HISTORY"] == "false"  # histórico antigo nunca entra pelo go-live
    assert env["SEND_RATE_PER_SECOND"] == "${PULSO_GOLIVE_RATE:-1}"


def test_golive_commands_guard_and_rollback() -> None:
    text = SCRIPT.read_text()
    assert text.count('"$GOLIVE_OVERRIDE"') == 1  # só o golive-on usa o override
    on = _function(text, "cmd_golive_on")
    assert 'golive_check "$GOLIVE_ID" || die' in on
    assert 'read -r -p "Digite ABRIR T11 PARA A CAMPANHA $GOLIVE_ID para continuar: " phrase' in on
    assert '-f "$GOLIVE_OVERRIDE" up -d --no-build --no-deps --wait --wait-timeout 180 worker' in on
    off = _function(text, "cmd_golive_off")
    assert "GOLIVE_OVERRIDE" not in off
    assert "up -d --no-build --no-deps --wait --wait-timeout 180 worker" in off
    check = _function(text, "golive_check")
    assert "status IN ('scheduled','running','paused')" in check
    assert "r.status IN ('queued','sending','deferred','unknown')" in check
