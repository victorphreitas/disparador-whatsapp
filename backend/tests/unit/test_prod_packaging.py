"""Empacotamento de produção (M7.1): regras do compose, imagens, modelos de config e Caddy.

Só leitura de arquivos do repositório: sem Docker, rede ou banco. O smoke real (subir a pilha) é
`make prod-smoke` (infra/prod/smoke_local.sh).
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from dotenv import dotenv_values
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.core.schema_guard import EXIT_SCHEMA_MISMATCH, code_heads, compare

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = ROOT / "docker-compose.prod.yml"
APP_ENV_EXAMPLE = ROOT / "backend" / ".env.production.example"
COMPOSE_ENV_EXAMPLE = ROOT / "infra" / "prod" / "compose.env.example"
BACKEND_DOCKERFILE = ROOT / "backend" / "Dockerfile"
FRONTEND_DOCKERFILE = ROOT / "frontend" / "Dockerfile"
CADDYFILE = ROOT / "infra" / "caddy" / "Caddyfile"
ROLES = ROOT / "infra" / "postgres" / "prod-init" / "10-roles.sh"

BACKEND_SERVICES = ("migrate", "api", "worker", "tools")
LONG_RUNNING = ("postgres", "api", "worker", "web")


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(COMPOSE.read_text())
    return data


@pytest.fixture(scope="module")
def services(compose: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = compose["services"]
    return result


# ---------------- compose ----------------


def test_only_web_publishes_ports(services: dict[str, dict[str, Any]]) -> None:
    published = {name for name, svc in services.items() if svc.get("ports")}
    assert published == {"web"}
    assert all(":80" in port or ":443" in port for port in services["web"]["ports"])


def test_postgres_is_private(compose: dict[str, Any], services: dict[str, dict[str, Any]]) -> None:
    postgres = services["postgres"]
    assert "ports" not in postgres and "expose" not in postgres
    assert postgres["networks"] == ["backend"]
    assert compose["networks"]["backend"]["internal"] is True
    assert "@sha256:" in postgres["image"]
    assert "--auth-host=scram-sha-256" in postgres["environment"]["POSTGRES_INITDB_ARGS"]


def test_real_send_lock_is_fixed_closed_in_every_backend_process(services: dict[str, dict[str, Any]]) -> None:
    for name in BACKEND_SERVICES:
        env = services[name]["environment"]
        assert env["WA_REAL_SEND_ENABLED"] == "false", name
        assert env["APP_ENV"] == "production", name


def test_database_roles_per_service(services: dict[str, dict[str, Any]]) -> None:
    for name in ("api", "worker", "tools"):
        assert services[name]["environment"]["DATABASE_URL"].startswith("postgresql+asyncpg://pulso_app:"), (
            name
        )
    assert services["migrate"]["environment"]["DATABASE_URL"].startswith("postgresql+asyncpg://pulso_owner:")
    assert all(
        "pulso_admin" not in services[name]["environment"]["DATABASE_URL"] for name in BACKEND_SERVICES
    )


def test_migration_and_tools_never_start_with_up(services: dict[str, dict[str, Any]]) -> None:
    assert services["migrate"]["profiles"] == ["release"]
    assert services["migrate"]["entrypoint"] == ["alembic"]
    assert services["migrate"]["command"] == ["upgrade", "head"]
    assert services["tools"]["profiles"] == ["tools"]
    for name in LONG_RUNNING:
        assert "profiles" not in services[name], name
        assert "depends_on" not in services[name] or "migrate" not in services[name]["depends_on"], name


def test_up_never_builds_or_pulls_app_images(services: dict[str, dict[str, Any]]) -> None:
    """Rollback = tag anterior: o `up` usa a imagem já construída da tag e nunca reconstrói o checkout."""
    for name in (*BACKEND_SERVICES, "web"):
        assert services[name]["pull_policy"] == "never", name
    makefile = (ROOT / "Makefile").read_text()
    recipe = makefile.split("\nprod-up:", 1)[1].split("\n\n", 1)[0]
    assert " up -d --no-build " in recipe
    smoke = (ROOT / "infra" / "prod" / "smoke_local.sh").read_text()
    assert " up -d --wait" not in smoke  # todo `up` do smoke também é --no-build
    assert "Rollback por tag" in smoke


def test_long_running_services_are_supervised_and_limited(services: dict[str, dict[str, Any]]) -> None:
    for name in LONG_RUNNING:
        svc = services[name]
        assert svc["restart"] == "unless-stopped", name
        assert svc["healthcheck"]["test"], name
        assert svc["mem_limit"], name
        assert svc["cpus"], name
        assert svc["logging"]["options"]["max-size"] == "20m", name
        assert "no-new-privileges:true" in svc["security_opt"], name
    assert services["worker"]["healthcheck"]["test"] == ["CMD", "python", "-m", "app.workers.healthcheck"]
    assert int(services["worker"]["stop_grace_period"].rstrip("s")) >= 30


def test_app_containers_are_hardened(services: dict[str, dict[str, Any]]) -> None:
    for name in (*BACKEND_SERVICES, "web"):
        svc = services[name]
        assert svc["read_only"] is True, name
        assert svc["cap_drop"] == ["ALL"], name


def test_postgres_writes_only_to_its_data_volume(services: dict[str, dict[str, Any]]) -> None:
    """Fora do volume de dados só há tmpfs (RAM): nada de banco na camada do contêiner (data-root)."""
    postgres = services["postgres"]
    assert postgres["read_only"] is True
    assert {entry.split(":")[0] for entry in postgres["tmpfs"]} == {"/var/run/postgresql", "/tmp"}
    assert postgres["volumes"][0] == "pgdata:/var/lib/postgresql/data"
    assert postgres["environment"]["PSQL_HISTORY"] == "/dev/null"


def test_no_service_dumps_core(services: dict[str, dict[str, Any]]) -> None:
    """Core dump é a memória do processo (texto, telefone, segredos) gravada em disco: desligado em todos."""
    for name in (*LONG_RUNNING, "migrate", "tools"):
        assert services[name]["ulimits"]["core"] == {"soft": 0, "hard": 0}, name


def test_api_trusts_forwarded_headers_only_from_edge(services: dict[str, dict[str, Any]]) -> None:
    api = services["api"]
    assert "--proxy-headers" in api["command"]
    assert api["environment"]["FORWARDED_ALLOW_IPS"] == "${PULSO_EDGE_SUBNET:-172.30.10.0/24}"
    assert api["environment"]["WEB_CONCURRENCY"] == "1"  # limite de login em memória (um processo)
    assert "postgres" not in services["web"].get("depends_on", {})
    assert services["web"]["networks"] == ["edge"]


def test_compose_variables_are_documented() -> None:
    referenced = set(re.findall(r"\$\{([A-Z0-9_]+)", COMPOSE.read_text()))
    documented = set(dotenv_values(COMPOSE_ENV_EXAMPLE))
    assert referenced <= documented, referenced - documented


def test_compose_env_example_has_no_secrets() -> None:
    values = dotenv_values(COMPOSE_ENV_EXAMPLE)
    for key in ("POSTGRES_PASSWORD", "PULSO_OWNER_PASSWORD", "PULSO_APP_PASSWORD", "PULSO_IMAGE_TAG"):
        assert values[key] in ("", None), key


# ---------------- imagens ----------------


def test_base_images_are_pinned_by_digest() -> None:
    for dockerfile in (BACKEND_DOCKERFILE, FRONTEND_DOCKERFILE):
        images = re.findall(r"^ARG \w+_IMAGE=(\S+)$", dockerfile.read_text(), re.MULTILINE)
        assert images, dockerfile
        assert all(re.search(r"@sha256:[0-9a-f]{64}$", image) for image in images), images


def test_backend_image_is_reproducible_and_unprivileged() -> None:
    text = BACKEND_DOCKERFILE.read_text()
    assert "-r /tmp/req/requirements.txt -c /tmp/req/requirements.lock.txt" in text
    assert "pip check" in text
    users = [line for line in text.splitlines() if line.startswith("USER ")]
    assert users[-1] == "USER 10001:10001"
    assert 'ENTRYPOINT ["/app/docker/entrypoint.sh"]' in text
    entrypoint = (ROOT / "backend" / "docker" / "entrypoint.sh").read_text()
    assert "python -m app.core.schema_guard" in entrypoint and 'exec "$@"' in entrypoint


def test_frontend_image_runs_unprivileged() -> None:
    text = FRONTEND_DOCKERFILE.read_text()
    assert "npm ci" in text
    assert text.strip().splitlines()[-1] == "USER 10002:10002"
    assert "caddy adapt" in text


def test_build_contexts_exclude_secrets_and_local_artifacts() -> None:
    backend = (ROOT / "backend" / ".dockerignore").read_text().splitlines()
    assert backend[1] == "*"  # lista de permissão: só o que roda em produção entra
    assert "!tests/" not in backend and "!.venv/" not in backend
    assert {"**/.env", "**/.env.*"} <= set(backend)
    frontend = set((ROOT / "frontend" / ".dockerignore").read_text().splitlines())
    assert {"node_modules", "dist", ".env", ".env.*"} <= frontend


# ---------------- configuração da aplicação ----------------


def test_production_app_example_keeps_every_lock_closed() -> None:
    values = dotenv_values(APP_ENV_EXAMPLE)
    assert values["WA_PROVIDER"] == "mock"
    assert values["WA_REAL_SEND_ENABLED"] == "false"
    assert values["D360_DIRECT_WEBHOOK_CONFIRMED"] == "false"
    assert values["EVENT_PROCESSOR_ENABLED"] == "false"
    assert values["MOCK_EMIT_WEBHOOKS"] == "false"
    assert values["D360_API_KEY"] == ""
    assert "DATABASE_URL" not in values  # vem do compose, com a senha do pulso_app


def test_production_app_example_is_refused_until_filled() -> None:
    """O modelo não sobe em produção: o JWT_SECRET de exemplo é recusado no boot (falha fechada)."""
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(
            _env_file=APP_ENV_EXAMPLE,
            app_env="production",
            database_url=SecretStr("postgresql+asyncpg://pulso_app:x@postgres:5432/pulso"),
        )


def test_dev_env_example_points_to_production_examples() -> None:
    text = (ROOT / "backend" / ".env.example").read_text()
    assert "backend/.env.production.example" in text and "infra/prod/compose.env.example" in text


# ---------------- Caddy, papéis e Makefile ----------------


def test_caddyfile_limits_and_hides_internals() -> None:
    text = CADDYFILE.read_text()
    assert "admin off" in text
    assert "max_size {$PULSO_MAX_BODY:10MB}" in text
    assert "respond @interno 404" in text and "/openapi.json" in text
    assert text.count("tls {$PULSO_TLS}") == 2
    assert "frame-ancestors 'none'" in text and "Strict-Transport-Security" in text
    assert "bind 127.0.0.1" in text  # healthcheck só no loopback
    # O navegador nunca guarda respostas da API (contatos, conversas) no cache em disco.
    api_block = text.split("{$PULSO_API_HOST} {", 1)[1].split("\n}\n", 1)[0]
    assert 'header Cache-Control "no-store"' in api_block


def test_database_roles_are_least_privilege() -> None:
    text = ROLES.read_text()
    assert text.count("NOSUPERUSER NOCREATEDB NOCREATEROLE") == 2
    assert "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO pulso_app" in text
    assert "REVOKE CREATE ON SCHEMA public FROM PUBLIC" in text
    assert 'ALTER DATABASE :"db" OWNER TO pulso_owner' in text


def test_prod_down_never_removes_volumes() -> None:
    makefile = (ROOT / "Makefile").read_text()
    recipe = makefile.split("prod-down:", 1)[1].split("\n\n", 1)[0]
    assert " down " in recipe
    assert "-v" not in recipe.split() and "--volumes" not in recipe


# ---------------- guarda de schema (sem banco) ----------------


def test_schema_guard_compares_exact_heads() -> None:
    heads = code_heads()
    assert len(heads) == 1
    assert compare(heads, heads).ok
    behind = compare(frozenset({"0000"}), heads)
    assert not behind.ok and behind.exit_code == EXIT_SCHEMA_MISMATCH
    assert "make prod-migrate" in behind.message
    empty = compare(frozenset(), heads)
    assert not empty.ok and "nenhuma migração aplicada" in empty.message
