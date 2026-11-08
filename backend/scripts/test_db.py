"""Banco temporário e isolado para a suíte de testes (D16). Quem chama é `make test` / `make test-isolated`.

O conftest apaga o schema public do banco de testes antes de aplicar as migrações. Por isso a suíte nunca roda
num banco reaproveitado: este script cria `disparador_it_<hex>_test`, grava o marcador na criação, roda o
pytest num subprocesso com TEST_DATABASE_URL apontando só para ele e apaga o banco ao final, mesmo com falha
ou interrupção. O conftest recusa qualquer banco sem o nome e o marcador (dupla guarda).

Uso, dentro de backend/:
  python -m scripts.test_db run [-- argumentos do pytest]   cria, roda o pytest, apaga
  python -m scripts.test_db list                            lista bancos temporários que sobraram
  python -m scripts.test_db cleanup                         apaga os que sobraram (só com nome e marcador)
"""

import asyncio
import os
import re
import secrets
import signal
import subprocess
import sys
from types import FrameType
from typing import Any

import asyncpg  # type: ignore[import-untyped]
from dotenv import dotenv_values
from pydantic import ValidationError
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from app.core.config import BACKEND_DIR, Settings

MARKER = "disparador-testes-descartavel"
NAME_PATTERN = re.compile(r"disparador_it_[0-9a-f]{12}_test")
LOCAL_HOSTS = {"localhost", "127.0.0.1"}
# Nomes que nunca podem ser criados nem apagados por aqui, mesmo que o padrão mude.
ALWAYS_PROTECTED = {"disparador", "disparador_test", "disparador_sandbox", "disparador_e2e_tmp", "postgres"}


class Refused(Exception):
    """A configuração não prova que o alvo é um banco temporário de testes."""


def new_database_name() -> str:
    return f"disparador_it_{secrets.token_hex(6)}_test"


def name_problems(name: str, protected: set[str]) -> list[str]:
    """Regras do nome, sem conexão. Usadas pelo script e pelo conftest."""
    problems: list[str] = []
    if not NAME_PATTERN.fullmatch(name):
        problems.append(f"banco {name!r} não segue o padrão disparador_it_<hex>_test.")
    if name in protected or name in ALWAYS_PROTECTED:
        problems.append(f"banco {name!r} é protegido (desenvolvimento, testes, sandbox ou E2E).")
    return problems


def server_problems(url: URL, app_env: str) -> list[str]:
    problems: list[str] = []
    if url.host not in LOCAL_HOSTS:
        problems.append(f"servidor {url.host!r} não é local.")
    if app_env == "production":
        problems.append("APP_ENV=production.")
    return problems


def _database_name(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        return make_url(raw).database
    except ArgumentError:
        return None


def protected_databases() -> set[str]:
    """Bancos declarados no backend/.env (desenvolvimento e testes antigo), lidos direto do arquivo."""
    values = dotenv_values(BACKEND_DIR / ".env")
    names = {_database_name(values.get("DATABASE_URL")), _database_name(values.get("TEST_DATABASE_URL"))}
    return {name for name in names if name} | ALWAYS_PROTECTED


def _base_url() -> URL:
    """Servidor e credenciais vêm da TEST_DATABASE_URL do .env; o nome do banco é sempre substituído."""
    if os.environ.get("TEST_DATABASE_URL"):
        raise Refused("TEST_DATABASE_URL já exportada: abra um shell limpo.")
    try:
        settings = Settings()
    except ValidationError as exc:
        fields = ", ".join(str(error["loc"][0]) for error in exc.errors() if error["loc"])
        raise Refused(f"configuração inválida ({fields or 'geral'}).") from None
    if settings.test_database_url is None:
        raise Refused("TEST_DATABASE_URL não configurada no backend/.env.")
    try:
        url = make_url(settings.test_database_url.get_secret_value())
    except ArgumentError:
        raise Refused("TEST_DATABASE_URL inválida.") from None
    problems = server_problems(url, settings.app_env)
    if problems:
        raise Refused(" ".join(problems))
    return url


async def _connect(url: URL, database: str) -> Any:
    return await asyncpg.connect(
        host=url.host, port=url.port, user=url.username, password=url.password, database=database
    )


async def _create(url: URL, name: str) -> None:
    problems = name_problems(name, protected_databases())
    if problems:
        raise Refused(" ".join(problems))
    connection = await _connect(url, "postgres")
    try:
        if await connection.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", name):
            raise Refused(f"{name} já existe.")
        await connection.execute(f'CREATE DATABASE "{name}"')
        await connection.execute(f"COMMENT ON DATABASE \"{name}\" IS '{MARKER}'")
    finally:
        await connection.close()


async def _marked_databases(url: URL) -> list[str]:
    connection = await _connect(url, "postgres")
    try:
        rows = await connection.fetch(
            "SELECT datname FROM pg_database WHERE shobj_description(oid, 'pg_database') = $1 ORDER BY 1",
            MARKER,
        )
    finally:
        await connection.close()
    protected = protected_databases()
    return [row["datname"] for row in rows if not name_problems(row["datname"], protected)]


async def _drop(url: URL, name: str) -> None:
    """Só apaga com nome válido e marcador conferido no próprio servidor."""
    problems = name_problems(name, protected_databases())
    if problems:
        raise Refused(" ".join(problems))
    connection = await _connect(url, "postgres")
    try:
        marker = await connection.fetchval(
            "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = $1", name
        )
        if not await connection.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", name):
            return
        if marker != MARKER:
            raise Refused(f"{name} não tem o marcador de banco temporário: não foi apagado.")
        await connection.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
    finally:
        await connection.close()


def _run(pytest_args: list[str]) -> int:
    url = _base_url()
    name = new_database_name()
    asyncio.run(_create(url, name))
    print(f"Banco temporário criado: {name} (marcador {MARKER}).", flush=True)
    env = dict(os.environ)
    env["TEST_DATABASE_URL"] = url.set(database=name).render_as_string(hide_password=False)
    process: subprocess.Popen[bytes] | None = None

    def _forward(signum: int, _frame: FrameType | None) -> None:
        # Ctrl+C já chega ao pytest pelo grupo de processos do terminal; repassar de novo interromperia a
        # finalização dele. SIGTERM (kill no runner) é repassado. Nos dois casos o runner espera o pytest
        # sair e só então apaga o banco.
        if signum == signal.SIGTERM and process is not None and process.poll() is None:
            process.send_signal(signum)

    previous = {sig: signal.signal(sig, _forward) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        process = subprocess.Popen([sys.executable, "-m", "pytest", *pytest_args], env=env, cwd=BACKEND_DIR)
        returncode = process.wait()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        asyncio.run(_drop(url, name))
        print(f"Banco temporário apagado: {name}.", flush=True)
    # Encerrado por sinal: o Popen devolve -N; a convenção do shell é 128 + N.
    return 128 - returncode if returncode < 0 else returncode


def main(argv: list[str]) -> int:
    command = argv[0] if argv else ""
    try:
        if command == "run":
            rest = argv[1:]
            if rest and rest[0] == "--":
                rest = rest[1:]
            return _run(rest)
        if command == "list":
            for name in asyncio.run(_marked_databases(_base_url())):
                print(name)
            return 0
        if command == "cleanup":
            url = _base_url()
            for name in asyncio.run(_marked_databases(url)):
                asyncio.run(_drop(url, name))
                print(f"Apagado: {name}.")
            return 0
        print(__doc__, file=sys.stderr)
        return 64
    except Refused as exc:
        print(f"INTERROMPIDO: {exc}", file=sys.stderr)
        return 2
    except (OSError, asyncpg.PostgresError) as exc:
        print(f"INTERROMPIDO: sem conexão com o Postgres ({type(exc).__name__}).", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
