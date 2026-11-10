"""Envio manual de teste com o provedor do .env (WA_PROVIDER pode ser sobrescrito na linha de comando).

Exemplos (dentro de backend/):
  python -m scripts.send_test --to 5521999990000 --template oferta_produto --lang pt_BR \\
      --param Ana --param "JBL Flip" --param sexta
  WA_PROVIDER=meta python -m scripts.send_test --to 55219XXXXXXXX --template hello_world --lang en_US
  WA_PROVIDER=d360 python -m scripts.send_test --to 55219XXXXXXXX --template disclaimer --lang en
  python -m scripts.send_test --to 55219XXXXXXXX --text "Oi! Teste de texto livre"   # só com janela de 24h
  python -m scripts.send_test --recipient BR.1234567890 --template hello_world --lang en_US  # por BSUID

Sem --category, a categoria é descoberta na lista de templates do provedor (nunca presumida).

Ritmo (M1b.1): com provedor real (meta ou d360), cada POST toma uma vaga do NÚMERO no Postgres, a mesma agenda
dos workers, no último ponto antes do HTTP. Sem o banco, nada é enviado. No mock não há número real nem vaga.
"""

import argparse
import asyncio
import json
import sys
import time
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from functools import partial
from typing import Any

from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.db import create_engine, create_sessionmaker
from app.core.logging import mask_secrets
from app.models.enums import ParameterFormat, SendEndpoint, TemplateCategory
from app.providers.base import WhatsAppProvider, new_http_client
from app.providers.factory import get_provider
from app.providers.mock import MockProvider
from app.providers.payload import build_marketing_messages_payload, build_template_payload, build_text_payload
from app.providers.permits import CURRENT_PERMIT, SendPermit, send_disabled
from app.providers.types import (
    ButtonParam,
    ErrorKind,
    HeaderParam,
    ProviderRequestError,
    SendOutcome,
    SendResult,
    SendTemplateRequest,
    SendTextRequest,
)
from app.workers.throughput import SharedRateLimiter

Permits = Callable[[Settings], AbstractAsyncContextManager[SendPermit | None]]


@asynccontextmanager
async def number_permit(settings: Settings) -> AsyncIterator[SendPermit | None]:
    """Permissão de POST na mesma agenda dos workers (send_rate_slots). Mock: sem número real, sem controle.

    A vaga é tomada só no último ponto antes do HTTP (providers/permits.py), com a mesma cerca do sender.
    """
    if settings.wa_provider == "mock":
        yield None
        return
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        limiter = SharedRateLimiter(create_sessionmaker(engine))
        max_lag = settings.wa_rate_max_start_lag_ms / 1000
        yield SendPermit(
            max_lag_seconds=max_lag,
            acquire=partial(
                limiter.authorize,
                settings.sender_number_key,
                settings.number_slot_interval,
                settings.number_rate_per_second,
                max_lag,
            ),
        )
    finally:
        await engine.dispose()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Envia uma mensagem de teste pelo provedor configurado.")
    parser.add_argument("--to", help="Destino, só dígitos com DDI (ex.: 5521999998888)")
    parser.add_argument("--recipient", help="Destino por BSUID (ex.: BR.13491208655302741918)")
    parser.add_argument("--template", help="Nome do template (ex.: hello_world)")
    parser.add_argument("--lang", default="pt_BR", help="Código do idioma (ex.: pt_BR, en_US, en)")
    parser.add_argument(
        "--category",
        choices=[c.value for c in TemplateCategory],
        help="Categoria do template (padrão: descobrir na lista de templates do provedor)",
    )
    parser.add_argument("--param", action="append", default=[], help="Parâmetro posicional do body (repita)")
    parser.add_argument(
        "--named-param", action="append", default=[], metavar="NOME=VALOR", help="Parâmetro nomeado"
    )
    header = parser.add_mutually_exclusive_group()
    header.add_argument("--header-text")
    header.add_argument("--header-image", metavar="URL")
    header.add_argument("--header-video", metavar="URL")
    header.add_argument("--header-document", metavar="URL")
    parser.add_argument(
        "--button-payload",
        action="append",
        default=[],
        help="Payload do botão quick reply (índices 0, 1, ...)",
    )
    parser.add_argument("--callback", help="biz_opaque_callback_data (padrão: test:<timestamp>)")
    parser.add_argument("--text", help="Envia texto livre em vez de template")
    args = parser.parse_args(argv)
    if not args.text and not args.template:
        parser.error("informe --template ou --text")
    if not args.to and not args.recipient:
        parser.error("informe --to (telefone) e/ou --recipient (BSUID)")
    return args


def _header(args: argparse.Namespace) -> HeaderParam | None:
    for kind in ("text", "image", "video", "document"):
        value = getattr(args, f"header_{kind}")
        if value:
            return HeaderParam(type=kind, value=value)
    return None


REAL_SEND_REFUSED = (
    "NÃO ENVIADO: envio real desabilitado (WA_REAL_SEND_ENABLED=false). Nada foi enviado. "
    "Para um teste autorizado, passe WA_REAL_SEND_ENABLED=true só no ambiente deste comando."
)


PRODUCTION_REFUSED = (
    "NÃO ENVIADO: com APP_ENV=production e provedor real, o envio manual só sai pelo envio único autorizado "
    "(python -m scripts.single_send; infra/homolog/homolog.sh single-send). Nada foi enviado."
)


class UsageError(Exception):
    """Argumento que impede o envio com segurança (ex.: categoria indeterminada)."""


async def resolve_category(provider: WhatsAppProvider, name: str, language: str) -> TemplateCategory:
    """A categoria decide o endpoint (e o custo): vem do provedor, nunca é presumida."""
    for template in await provider.list_templates():
        if template.name == name and template.language == language:
            return template.category
    raise UsageError(
        f"Template {name!r} ({language}) não encontrado em {provider.name}; "
        "informe --category explicitamente."
    )


def build_request(
    args: argparse.Namespace, category: TemplateCategory | None = None
) -> SendTemplateRequest | SendTextRequest:
    if args.text:
        return SendTextRequest(to=args.to, recipient=args.recipient, body=args.text)
    if category is None:
        raise UsageError("categoria do template indefinida")
    body_params: list[str] | dict[str, str] = list(args.param)
    parameter_format = ParameterFormat.POSITIONAL
    if args.named_param:
        body_params = dict(item.split("=", 1) for item in args.named_param)
        parameter_format = ParameterFormat.NAMED
    return SendTemplateRequest(
        to=args.to,
        recipient=args.recipient,
        template_name=args.template,
        language=args.lang,
        category=category,
        parameter_format=parameter_format,
        body_params=body_params,
        header=_header(args),
        buttons=[ButtonParam(index=i, payload=p) for i, p in enumerate(args.button_payload)],
        callback_data=args.callback or f"test:{int(time.time())}",
    )


def _print_json(title: str, data: dict[str, Any]) -> None:
    print(f"\n== {title} ==")
    print(json.dumps(mask_secrets(None, "", dict(data)), ensure_ascii=False, indent=2, default=str))


def _sent_payload(req: SendTemplateRequest | SendTextRequest, result: SendResult) -> dict[str, Any]:
    if isinstance(req, SendTextRequest):
        return build_text_payload(req)
    if result.endpoint_used is SendEndpoint.MARKETING_MESSAGES:
        return build_marketing_messages_payload(req)
    return build_template_payload(req)


async def run(settings: Settings, args: argparse.Namespace, permits: Permits | None = None) -> SendResult:
    if not settings.real_send_allowed:
        # T11, também para quem chama run() direto: nem o provedor é criado.
        return send_disabled(SendEndpoint.MESSAGES)
    async with new_http_client() as client:
        provider = get_provider(settings, client)
        category: TemplateCategory | None = None
        if not args.text:
            if args.category:
                category = TemplateCategory(args.category)
            else:
                category = await resolve_category(provider, args.template, args.lang)
                print(f"Categoria descoberta no provedor: {category}")
        req = build_request(args, category)
        async with (permits or number_permit)(settings) as permit:
            token = CURRENT_PERMIT.set(permit)
            try:
                if isinstance(req, SendTemplateRequest):
                    result = await provider.send_template(req)
                else:
                    result = await provider.send_text(req)
            finally:
                CURRENT_PERMIT.reset(token)
        _print_json(f"payload enviado ({provider.name}, {result.endpoint_used})", _sent_payload(req, result))
        _print_json("SendResult", result.model_dump(mode="json"))
        if isinstance(provider, MockProvider):
            await provider.drain()  # espera os webhooks simulados, se MOCK_EMIT_WEBHOOKS=true
        return result


def _validation_messages(exc: ValidationError) -> str:
    # Só as mensagens: o repr completo do erro inclui os valores brutos (possíveis segredos).
    return "\n".join(f"- {err['msg']}" for err in exc.errors(include_input=False))


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        settings = get_settings()
        print(f"Provedor: {settings.wa_provider} (sandbox={settings.is_sandbox})")
        if settings.app_env == "production" and settings.sends_real_messages:
            # Em produção (inclusive a homologação local), envio real só pelo scripts.single_send: autorização
            # de uso único, destinatário e mensagem fixos. Este atalho não pode contorná-la.
            print(PRODUCTION_REFUSED, file=sys.stderr)
            return 2
        if not settings.real_send_allowed:
            # T11: recusa antes de criar o provedor; nenhuma chamada HTTP sai (nem a lista de templates).
            print(REAL_SEND_REFUSED, file=sys.stderr)
            return 2
        result = asyncio.run(run(settings, args))
    except ValidationError as exc:
        print(f"Configuração ou argumentos inválidos:\n{_validation_messages(exc)}", file=sys.stderr)
        return 2
    except (UsageError, ProviderRequestError) as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 2

    destination = f"wa_id={result.wa_id}" if result.wa_id else f"user_id={result.user_id}"
    if result.outcome is SendOutcome.ACCEPTED:
        print(f"\nOK: wamid={result.wamid} {destination} endpoint={result.endpoint_used}")
        return 0
    error = result.error
    detail = f"{error.kind} código={error.code} {error.message or ''}" if error else "sem detalhe de erro"
    if error is not None and error.kind is ErrorKind.SEND_DISABLED:
        print(f"\n{REAL_SEND_REFUSED}")
        return 2
    if error is not None and error.kind is ErrorKind.RATE_DEFERRED:
        print("\nNÃO ENVIADO: sem vaga de ritmo do número (banco indisponível ou parado). Nada foi enviado.")
        return 2
    if result.outcome is SendOutcome.UNKNOWN:
        print(f"\nDESCONHECIDO: não dá para saber se foi aceita; NÃO reenvie. {detail}")
    else:
        print(f"\nFALHOU: {detail}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
