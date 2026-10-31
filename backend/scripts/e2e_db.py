"""Guarda do banco descartável da validação E2E manual. Quem chama é scripts/e2e_stack.sh.

Nenhuma escrita acontece sem passar por aqui. Uma variável presente não prova nada: as regras olham a URL
que o Settings resolveu e depois perguntam ao próprio servidor em qual banco a conexão caiu, exigindo o
marcador gravado na criação. Qualquer dúvida interrompe.

Uso, dentro de backend/: python -m scripts.e2e_db env|create|check|api-check URL|drop
"""

import asyncio
import os
import re
import secrets
import shlex
import sys
from typing import Any

import asyncpg  # type: ignore[import-untyped]
import httpx
from dotenv import dotenv_values
from pydantic import ValidationError
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from app.core.config import BACKEND_DIR, Settings

DATABASE = "disparador_e2e_tmp"
MARKER = "disparador-e2e-descartavel"
ADMIN_EMAIL = "e2e@exemplo.com"
LOCAL_HOSTS = {"localhost", "127.0.0.1"}
NAME_PATTERN = re.compile(r"disparador_[a-z0-9_]+_tmp")


class Refused(Exception):
    """A configuração não prova que o alvo é o banco descartável."""


def target_problems(
    *,
    url: str,
    environment_url: str | None,
    protected: set[str],
    app_env: str,
    wa_provider: str,
) -> list[str]:
    """Regras que não precisam de conexão. Devolve mensagens sem credenciais."""
    if not url.strip() or not environment_url or not environment_url.strip():
        return ["DATABASE_URL vazia: exporte a URL do banco descartável."]
    if url != environment_url:
        return ["DATABASE_URL do ambiente difere da URL efetiva do Settings."]
    try:
        parsed = make_url(url)
    except ArgumentError:
        return ["DATABASE_URL inválida."]

    problems: list[str] = []
    name = parsed.database or ""
    if name != DATABASE or not NAME_PATTERN.fullmatch(name):
        problems.append(f"banco {name!r} não é o descartável esperado ({DATABASE}).")
    if name in protected:
        problems.append(f"banco {name!r} é de desenvolvimento ou de testes.")
    if not protected:
        problems.append("não foi possível identificar o banco de desenvolvimento no backend/.env.")
    if parsed.host not in LOCAL_HOSTS:
        problems.append(f"servidor {parsed.host!r} não é local.")
    if app_env == "production":
        problems.append("APP_ENV=production.")
    if wa_provider != "mock":
        problems.append(f"WA_PROVIDER={wa_provider}: a validação só roda com o mock.")
    return problems


def _database_name(url: str | None) -> str | None:
    if not url:
        return None
    try:
        return make_url(url).database
    except ArgumentError:
        return None


def _protected_databases(settings: Settings) -> set[str]:
    """Lê o .env direto: o DATABASE_URL exportado encobre o valor de desenvolvimento no Settings."""
    test_url = settings.test_database_url
    names = {
        _database_name(dotenv_values(BACKEND_DIR / ".env").get("DATABASE_URL")),
        _database_name(test_url.get_secret_value() if test_url else None),
    }
    return {name for name in names if name}


def _settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        # A mensagem do pydantic repete os valores recebidos, que podem conter a senha.
        fields = ", ".join(str(error["loc"][0]) for error in exc.errors() if error["loc"])
        raise Refused(f"configuração inválida ({fields or 'geral'}).") from None


def _validated_target() -> URL:
    settings = _settings()
    url = settings.database_url.get_secret_value()
    problems = target_problems(
        url=url,
        environment_url=os.environ.get("DATABASE_URL"),
        protected=_protected_databases(settings),
        app_env=settings.app_env,
        wa_provider=settings.wa_provider,
    )
    if problems:
        raise Refused(" ".join(problems))
    return make_url(url)


async def _connect(url: URL, database: str) -> Any:
    return await asyncpg.connect(
        host=url.host, port=url.port, user=url.username, password=url.password, database=database
    )


async def _check(url: URL) -> None:
    try:
        connection = await _connect(url, url.database or "")
    except (OSError, asyncpg.PostgresError) as exc:
        raise Refused(f"sem conexão com o banco descartável ({type(exc).__name__}).") from None
    try:
        row = await connection.fetchrow(
            "SELECT current_database() AS name, shobj_description(oid, 'pg_database') AS marker "
            "FROM pg_database WHERE datname = current_database()"
        )
    finally:
        await connection.close()
    if row is None or row["name"] != DATABASE:
        raise Refused("a conexão efetiva caiu em outro banco.")
    if row["marker"] != MARKER:
        raise Refused(f"o banco {row['name']!r} não tem o marcador de descartável.")


async def _create(url: URL) -> None:
    connection = await _connect(url, "postgres")
    try:
        if await connection.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", DATABASE):
            raise Refused(f"{DATABASE} já existe: rode make e2e-down.")
        await connection.execute(f'CREATE DATABASE "{DATABASE}"')
        await connection.execute(f"COMMENT ON DATABASE \"{DATABASE}\" IS '{MARKER}'")
    finally:
        await connection.close()


async def _drop(url: URL) -> None:
    await _check(url)
    connection = await _connect(url, "postgres")
    try:
        await connection.execute(f'DROP DATABASE "{DATABASE}" WITH (FORCE)')
    finally:
        await connection.close()


def _print_env() -> None:
    """Deriva o alvo do servidor de desenvolvimento. A saída vai para arquivo, nunca para o terminal."""
    if os.environ.get("DATABASE_URL"):
        raise Refused("DATABASE_URL já exportada: abra um shell limpo.")
    url = make_url(_settings().database_url.get_secret_value()).set(database=DATABASE)
    variables = {
        "DATABASE_URL": url.render_as_string(hide_password=False),
        "WA_PROVIDER": "mock",
        "APP_ENV": "development",
        "FRONTEND_ORIGIN": "http://localhost:5174",
        "ADMIN_EMAIL": ADMIN_EMAIL,
        "ADMIN_NAME": "E2E",
        "ADMIN_PASSWORD": secrets.token_urlsafe(18),
    }
    for name, value in variables.items():
        print(f"export {name}={shlex.quote(value)}")


def _check_api(api_url: str) -> None:
    """O admin tem senha aleatória e só existe no banco descartável: o login prova onde a API está."""
    response = httpx.post(
        f"{api_url}/auth/token",
        data={"username": ADMIN_EMAIL, "password": _settings().admin_password.get_secret_value()},
    )
    if response.status_code != 200:
        raise Refused(f"a API não reconhece o admin descartável (HTTP {response.status_code}).")


def main(argv: list[str]) -> int:
    command = argv[0] if argv else ""
    try:
        if command == "env":
            _print_env()
        elif command == "create":
            asyncio.run(_create(_validated_target()))
        elif command == "check":
            url = _validated_target()
            asyncio.run(_check(url))
            print(f"OK: conexão efetiva em {url.database}, com marcador, provedor mock.")
        elif command == "api-check" and len(argv) == 2:
            asyncio.run(_check(_validated_target()))
            _check_api(argv[1])
            print("OK: a API em execução usa o banco descartável.")
        elif command == "drop":
            asyncio.run(_drop(_validated_target()))
            print(f"OK: {DATABASE} apagado.")
        else:
            print(__doc__, file=sys.stderr)
            return 64
    except Refused as exc:
        print(f"INTERROMPIDO: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
