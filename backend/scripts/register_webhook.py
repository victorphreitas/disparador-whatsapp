"""Confere o alvo da S1 e, só com --confirm, cadastra o webhook no sandbox da 360dialog.

  python -m scripts.register_webhook             # só confere; nunca chama o provedor
  python -m scripts.register_webhook --confirm   # confere e faz um único POST de cadastro

Recusa produção nesta fase. Imprime só nomes e contagens, nunca segredos. Cadastro aceito NÃO prova que a
360dialog enviará o header: a prova é o primeiro evento real autenticar.
"""

import argparse
import asyncio
import re
import sys
from dataclasses import dataclass
from urllib.parse import urlsplit

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.core.config import Settings, WebhookAuthProfile, get_settings
from app.core.db import create_engine
from app.providers.base import new_http_client
from app.providers.factory import get_provider
from app.providers.types import ProviderRequestError

DATABASE = "disparador_sandbox"
LOCAL_HOSTS = {"localhost", "127.0.0.1"}
WEBHOOK_PATH = "/webhooks/whatsapp"
PLACEHOLDER_HOST = "seu-dominio"
# Conferência literal: urlsplit descarta caracteres de controle e tolera "?", "#" e credenciais vazias.
_PUBLIC_BASE_URL = re.compile(r"https://[a-z0-9]([a-z0-9.-]*[a-z0-9])?/?", re.IGNORECASE)


@dataclass(frozen=True)
class DatabaseState:
    name: str
    webhook_events: int | None  # None: tabela ausente, migração ainda não aplicada


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Confere e cadastra o webhook no sandbox da 360dialog.")
    parser.add_argument("--check", action="store_true", help="Só confere (padrão); não chama o provedor")
    parser.add_argument("--confirm", action="store_true", help="Faz o único POST de cadastro")
    args = parser.parse_args(argv)
    if args.check and args.confirm:
        parser.error("use --check ou --confirm, não os dois")
    return args


def public_url_problems(url: str) -> list[str]:
    """Exigências documentadas pela 360dialog para a URL do webhook."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return ["WEBHOOK_PUBLIC_URL inválida."]
    problems: list[str] = []
    if parts.scheme != "https" or not parts.hostname:
        problems.append("WEBHOOK_PUBLIC_URL precisa ser HTTPS.")
    if port is not None:
        problems.append("WEBHOOK_PUBLIC_URL não pode ter porta explícita.")
    if "_" in url:
        problems.append("WEBHOOK_PUBLIC_URL não pode ter underscore.")
    if parts.username or parts.password or parts.query or parts.fragment or parts.path.strip("/"):
        problems.append("WEBHOOK_PUBLIC_URL guarda só a base, sem credenciais, caminho ou query.")
    if PLACEHOLDER_HOST in url:
        problems.append("WEBHOOK_PUBLIC_URL ainda é o valor de exemplo.")
    if not problems and not _PUBLIC_BASE_URL.fullmatch(url):
        problems.append("WEBHOOK_PUBLIC_URL inválida.")
    return problems


def target_problems(settings: Settings) -> list[str]:
    """Regras que não precisam de conexão. Devolve mensagens sem credenciais."""
    if settings.wa_provider == "mock":
        return ["WA_PROVIDER=mock não precisa de cadastro; este script só atua no sandbox da 360dialog."]
    if settings.webhook_auth_profile is not WebhookAuthProfile.D360_SANDBOX:
        return ["só o sandbox da 360dialog é aceito nesta fase; produção e Meta são recusadas."]
    problems = public_url_problems(settings.webhook_public_url)
    try:
        parsed = make_url(settings.database_url.get_secret_value())
    except ArgumentError:
        return [*problems, "DATABASE_URL inválida."]
    if parsed.database != DATABASE:
        problems.append(f"banco {parsed.database!r} não é o descartável esperado ({DATABASE}).")
    if parsed.host not in LOCAL_HOSTS:
        problems.append(f"servidor {parsed.host!r} não é local.")
    return problems


async def inspect_database(settings: Settings) -> DatabaseState:
    """A conexão efetiva decide: o nome na URL não prova em que banco a sessão entrou."""
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        async with engine.connect() as connection:
            name = await connection.scalar(text("SELECT current_database()"))
            table = await connection.scalar(text("SELECT to_regclass('public.webhook_events')::text"))
            count = await connection.scalar(text("SELECT count(*) FROM webhook_events")) if table else None
    finally:
        await engine.dispose()
    return DatabaseState(name=name, webhook_events=count)


async def run(settings: Settings, *, confirm: bool) -> int:
    problems = target_problems(settings)
    if problems:
        print("Recusado:\n" + "\n".join(f"- {problem}" for problem in problems), file=sys.stderr)
        return 2
    try:
        state = await inspect_database(settings)
    except Exception as exc:
        print(f"Recusado: não foi possível conectar ao banco ({type(exc).__name__}).", file=sys.stderr)
        return 2
    if state.name != DATABASE:
        print(f"Recusado: a conexão efetiva entrou em {state.name!r}, não em {DATABASE}.", file=sys.stderr)
        return 2

    target = settings.webhook_public_url.rstrip("/") + WEBHOOK_PATH
    print(f"Banco efetivo: {state.name}")
    print(f"Perfil: {settings.webhook_auth_profile}")
    print(f"Alvo: {target}")
    events = "tabela ausente" if state.webhook_events is None else state.webhook_events
    print(f"webhook_events: {events}")
    if not confirm:
        print("Conferência concluída. Nenhuma chamada ao provedor.")
        return 0
    if state.webhook_events is None:
        print("Recusado: aplique as migrações antes do cadastro.", file=sys.stderr)
        return 2

    async with new_http_client() as client:
        provider = get_provider(settings, client)
        try:
            await provider.set_webhook(
                target, settings.webhook_basic_user, settings.webhook_basic_pass.get_secret_value()
            )
        except ProviderRequestError as exc:
            print(
                f"Cadastro recusado: HTTP {exc.error.http_status}. Não repita sem analisar.", file=sys.stderr
            )
            return 1
    print("Cadastro aceito. Isso não prova o envio do header: a prova é o primeiro evento real autenticar.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        settings = get_settings()
    except ValidationError as exc:
        messages = "\n".join(f"- {err['msg']}" for err in exc.errors(include_input=False))
        print(f"Configuração inválida:\n{messages}", file=sys.stderr)
        return 2
    return asyncio.run(run(settings, confirm=args.confirm))


if __name__ == "__main__":
    sys.exit(main())
