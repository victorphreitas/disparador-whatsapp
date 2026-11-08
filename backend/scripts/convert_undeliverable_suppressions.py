"""D22.2: converte supressões `undeliverable` antigas (131026) em bloqueio técnico. DRY-RUN por padrão.

Uso, dentro de backend/:
    python -m scripts.convert_undeliverable_suppressions                 # só relatório, nada é gravado
    python -m scripts.convert_undeliverable_suppressions --apply --confirm-database NOME_DO_BANCO

- Dry-run: classifica numa transação desfeita no fim (somente leitura na prática). Mostra contagens e, por
  supressão, id, veredito, id do contato e códigos de evidência. Nunca telefone, nome ou texto de mensagem.
- --apply: exige --confirm-database igual ao banco em que a conexão realmente caiu (current_database()). Antes
  de aplicar em produção: backup verificado, dry-run revisado e aprovação do lote (plano em
  docs/auditoria/DECISOES.md, D22.2).
- Uma supressão com evidência de opt-out nunca é removida. Critérios em
  app/services/suppression_conversion.py.
"""

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime

from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.core.db import create_engine, create_sessionmaker
from app.services.suppression_conversion import Report, convert_legacy_undeliverable


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Converte supressões 131026 antigas (dry-run por padrão).")
    parser.add_argument("--apply", action="store_true", help="Grava a conversão (sem isto, só relatório)")
    parser.add_argument("--confirm-database", help="Nome do banco; obrigatório com --apply")
    args = parser.parse_args(argv)
    if args.apply and not args.confirm_database:
        parser.error("--apply exige --confirm-database com o nome do banco")
    return args


def render(report: Report, database: str) -> str:
    return json.dumps(
        {
            "database": database,
            "mode": "apply" if report.applied else "dry-run",
            "counts": report.counts,
            "opt_out_evidence": report.evidence_counts,
            "items": [
                {
                    "suppression_id": item.suppression_id,
                    "verdict": item.verdict.value,
                    "contact_id": item.contact_id,
                    "evidence": item.evidence,
                }
                for item in report.items
            ],
        },
        ensure_ascii=False,
        indent=2,
    )


async def run(settings: Settings, args: argparse.Namespace) -> int:
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        async with create_sessionmaker(engine)() as session:
            database = str(await session.scalar(text("SELECT current_database()")))
            if args.apply and database != args.confirm_database:
                print(
                    f"Recusado: a conexão caiu no banco {database!r}, não em {args.confirm_database!r}.",
                    file=sys.stderr,
                )
                return 2
            report = await convert_legacy_undeliverable(
                session, settings, now=datetime.now(UTC), apply=args.apply
            )
            if args.apply:
                await session.commit()
            else:
                await session.rollback()
            print(render(report, database))
            return 0
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    return asyncio.run(run(get_settings(), args))


if __name__ == "__main__":
    raise SystemExit(main())
