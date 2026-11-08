"""M8.3: importa histórico em arquivo CANÔNICO sintético (`pulso.history.canonical/1`). Verifica por padrão.

Uso, dentro de backend/:
    python -m scripts.import_history --file F [--expect-sha256 H]    # só verifica: sem banco, nada gravado
    python -m scripts.import_history --file F --apply \\
        --database-url URL --confirm-database NOME [--batch-size 500] [--onboarded-at ISO]
    python -m scripts.import_history --resume ID --database-url URL --confirm-database NOME
    python -m scripts.import_history --report ID --database-url URL --confirm-database NOME
    python -m scripts.import_history --reconcile ID --database-url URL --confirm-database NOME   # HS5

Guarda do banco (qualquer modo que conecta):
- a URL vem SÓ de --database-url. Nunca do backend/.env: uma conexão herdada não é aceita em silêncio;
- servidor local, APP_ENV diferente de production, nome fora dos bancos protegidos (os do backend/.env,
  desenvolvimento, testes, sandbox, postgres) e no padrão de um descartável (testes `disparador_it_<hex>_test`
  ou E2E `disparador_e2e_tmp`);
- depois de conectar: current_database() = --confirm-database E o marcador de descartável gravado na criação
  (COMMENT ON DATABASE) confere. Qualquer dúvida → recusa, sem gravar nada.
Este script NÃO roda migrações e não importa em banco protegido. A importação real (M9) terá caminho próprio.

O arquivo do Hub NÃO é aceito: o leitor dele depende da amostra oficial (Q4/Q16).
Saída: relatório JSON sem telefone, wamid, texto ou nome. Código de saída 0 = ok; 2 = recusado/falhou.
"""

import argparse
import asyncio
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from app.core.config import BACKEND_DIR, Settings, get_settings
from app.core.db import create_engine
from app.services.history_apply import configured_channel
from app.services.history_import_runner import (
    DEFAULT_BATCH_SIZE,
    MAX_BATCH_SIZE,
    ImportRunner,
    RunResult,
    check_file,
)
from app.services.history_reconciliation import conversation_reconciliation
from scripts import e2e_db, test_db

LOCAL_HOSTS = {"localhost", "127.0.0.1"}
ALWAYS_PROTECTED = {
    "disparador",
    "disparador_test",
    "disparador_sandbox",
    "postgres",
    "template0",
    "template1",
}
# Marcador gravado na criação → padrão de nome do descartável correspondente.
DISPOSABLE: dict[str, re.Pattern[str]] = {
    test_db.MARKER: test_db.NAME_PATTERN,
    e2e_db.MARKER: re.compile(re.escape(e2e_db.DATABASE)),
}


class Refused(Exception):
    """O alvo não prova ser um banco descartável."""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Importa histórico canônico sintético (verificação por padrão)."
    )
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--file", type=Path, help="Arquivo canônico (pulso.history.canonical/1)")
    target.add_argument(
        "--resume", type=int, metavar="ID", help="Retoma a importação ID pelos bytes guardados"
    )
    target.add_argument("--report", type=int, metavar="ID", help="Relatório da importação ID (só leitura)")
    target.add_argument(
        "--reconcile", type=int, metavar="ID", help="Reconciliação por conversa da importação ID (só leitura)"
    )
    parser.add_argument("--apply", action="store_true", help="Grava a importação (sem isto, só verifica)")
    parser.add_argument("--database-url", help="Banco DESCARTÁVEL de destino (nunca lido do .env)")
    parser.add_argument("--confirm-database", help="Nome do banco; precisa ser o da conexão efetiva")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE, help="Mensagens por transação")
    parser.add_argument("--expect-sha256", help="SHA-256 esperado do arquivo (manifesto do download)")
    parser.add_argument("--onboarded-at", type=datetime.fromisoformat, help="T0 do onboarding (ISO 8601)")
    args = parser.parse_args(argv)
    if args.apply and args.file is None:
        parser.error("--apply só vale com --file")
    connects = args.apply or any(v is not None for v in (args.resume, args.report, args.reconcile))
    if connects and not (args.database_url and args.confirm_database):
        parser.error("este modo exige --database-url e --confirm-database (o .env nunca é usado)")
    if not connects and (args.database_url or args.confirm_database):
        parser.error("a verificação não usa banco: tire --database-url/--confirm-database ou use --apply")
    if not 1 <= args.batch_size <= MAX_BATCH_SIZE:
        parser.error(f"--batch-size fora de 1..{MAX_BATCH_SIZE}")
    if args.onboarded_at is not None and args.onboarded_at.tzinfo is None:
        parser.error("--onboarded-at precisa de fuso (ex.: 2026-11-20T13:05:00+00:00)")
    return args


def _database_name(raw: str | None) -> str | None:
    if not raw:
        return None
    try:
        return make_url(raw).database
    except ArgumentError:
        return None


def protected_databases() -> set[str]:
    """Bancos declarados no backend/.env (lido direto do arquivo, só os NOMES) e os fixos."""
    values = dotenv_values(BACKEND_DIR / ".env")
    names = {_database_name(values.get("DATABASE_URL")), _database_name(values.get("TEST_DATABASE_URL"))}
    return {name for name in names if name} | ALWAYS_PROTECTED


def target_problems(raw_url: str, *, protected: set[str], app_env: str, confirm: str) -> list[str]:
    """Regras sem conexão. Mensagens sem senha nem URL."""
    try:
        url = make_url(raw_url)
    except ArgumentError:
        return ["--database-url inválida."]
    problems: list[str] = []
    name = url.database or ""
    if not url.drivername.startswith("postgresql"):
        problems.append("só PostgreSQL.")
    if url.host not in LOCAL_HOSTS:
        problems.append("servidor não é local.")
    if app_env == "production":
        problems.append("APP_ENV=production.")
    if name in protected:
        problems.append(f"banco {name!r} é protegido.")
    if not any(pattern.fullmatch(name) for pattern in DISPOSABLE.values()):
        problems.append(f"banco {name!r} não tem nome de banco descartável.")
    if name != confirm:
        problems.append(f"--confirm-database {confirm!r} não é o banco da URL ({name!r}).")
    return problems


def marker_problems(*, current: str, marker: str | None, confirm: str) -> list[str]:
    """Regras depois de conectar: onde a conexão REALMENTE caiu e se o marcador confere com o nome."""
    problems: list[str] = []
    if current != confirm:
        problems.append(f"a conexão caiu no banco {current!r}, não em {confirm!r}.")
    pattern = DISPOSABLE.get(marker or "")
    if pattern is None or not pattern.fullmatch(current):
        problems.append(f"o banco {current!r} não tem o marcador de banco descartável.")
    return problems


async def guarded_engine(raw_url: str, confirm: str, settings: Settings) -> Any:
    problems = target_problems(
        raw_url, protected=protected_databases(), app_env=settings.app_env, confirm=confirm
    )
    if problems:
        raise Refused(" ".join(problems))
    url: URL = make_url(raw_url)
    engine = create_engine(url.render_as_string(hide_password=False))
    try:
        async with engine.connect() as connection:
            row = (
                await connection.execute(
                    text(
                        "SELECT current_database() AS name, shobj_description(oid, 'pg_database') AS marker "
                        "FROM pg_database WHERE datname = current_database()"
                    )
                )
            ).one()
    except Exception as exc:
        await engine.dispose()
        raise Refused(f"sem conexão com o banco ({type(exc).__name__}).") from None
    problems = marker_problems(current=str(row.name), marker=row.marker, confirm=confirm)
    if problems:
        await engine.dispose()
        raise Refused(" ".join(problems))
    return engine


def _print(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


async def run(settings: Settings, args: argparse.Namespace) -> int:
    if args.file is not None and not args.apply:
        body = args.file.read_bytes()
        check, _ = check_file(body, configured_channel(settings), expect_sha256=args.expect_sha256)
        _print({"mode": "verify", "file": check.as_report()})
        return 0 if check.ok else 2
    try:
        engine = await guarded_engine(args.database_url, args.confirm_database, settings)
    except Refused as exc:
        print(f"Recusado: {exc}", file=sys.stderr)
        return 2
    try:
        runner = ImportRunner(engine, settings, batch_size=args.batch_size)
        if args.reconcile is not None:
            async with runner.session() as session:
                data = await conversation_reconciliation(session, args.reconcile)
            _print({"mode": "reconcile", "database": args.confirm_database, **data})
            return 0
        if args.report is not None:
            _print({"mode": "report", "database": args.confirm_database, **await runner.report(args.report)})
            return 0
        result: RunResult
        if args.resume is not None:
            result = await runner.resume(args.resume)
        else:
            body = args.file.read_bytes()
            result = await runner.apply_file(
                body, onboarded_at=args.onboarded_at, expect_sha256=args.expect_sha256
            )
        _print(
            {
                "mode": "resume" if args.resume is not None else "apply",
                "database": args.confirm_database,
                "outcome": result.outcome,
                "code": result.code,
                "import_id": result.import_id,
                "batches": result.batches,
                **result.report,
            }
        )
        return result.exit_code
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    return asyncio.run(run(get_settings(), args))


if __name__ == "__main__":
    sys.exit(main())
