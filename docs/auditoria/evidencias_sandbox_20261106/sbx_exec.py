"""Executa um comando do teste de sandbox contra o banco temporário, com guarda.

Uso (a partir de backend/):
  .venv/bin/dotenv -f .env.sandbox run -- .venv/bin/python <este arquivo> [--no-guard] -- <comando...>

- Troca só o nome do banco do DATABASE_URL carregado (credenciais nunca são impressas).
- Aplica MAX_SEND_ATTEMPTS=1 e EVENT_PROCESSOR_ENABLED=true só neste processo (C4).
- Guarda: o banco efetivo precisa ser SBX_DB, ter o marcador e o Settings resultante precisa
  ser d360 + sandbox + perfil d360_sandbox + direct desligado. Qualquer divergência: aborta.
"""

import asyncio
import os
import sys

SBX_DB = "disparador_sbx_20261106_tmp"
MARKER = "disparador-sandbox-descartavel"
SANDBOX_BASE = "https://waba-sandbox.360dialog.io"
PROTECTED = {"disparador", "disparador_test", "disparador_sandbox", "disparador_e2e_tmp", "postgres"}


def fail(msg: str) -> None:
    print(f"[sbx-guard] RECUSADO: {msg}", file=sys.stderr)
    sys.exit(2)


async def check_db(url: str) -> None:
    import asyncpg

    conn = await asyncpg.connect(url)
    try:
        name = await conn.fetchval("select current_database()")
        comment = await conn.fetchval(
            "select shobj_description(oid, 'pg_database') from pg_database where datname = current_database()"
        )
    finally:
        await conn.close()
    if name != SBX_DB or name in PROTECTED:
        fail(f"banco efetivo {name!r}")
    if comment != MARKER:
        fail(f"marcador ausente ou diferente em {name!r}")
    print(f"[sbx-guard] banco efetivo={name} marcador=ok", flush=True)


async def inbound_senders(url: str) -> list[str]:
    import asyncpg

    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch(
            "select distinct c.wa_id from contacts c join messages m on m.contact_id = c.id "
            "where m.direction = 'in' and c.wa_id is not null"
        )
    finally:
        await conn.close()
    return [r["wa_id"] for r in rows]


def br_variants(num: str) -> set[str]:
    d = "".join(ch for ch in num if ch.isdigit())
    out = {d}
    if d.startswith("55") and len(d) == 13 and d[4] == "9":
        out.add(d[:4] + d[5:])
    if d.startswith("55") and len(d) == 12:
        out.add(d[:4] + "9" + d[4:])
    return out


def br_same(a: str, b: str) -> bool:
    return bool(br_variants(a) & br_variants(b))


def main() -> None:
    argv = sys.argv[1:]
    guard = True
    if argv and argv[0] == "--no-guard":
        guard = False
        argv = argv[1:]
    if not argv or argv[0] != "--":
        fail("uso: [--no-guard] -- <comando>")
    cmd = argv[1:]

    from sqlalchemy.engine import make_url

    raw = os.environ.get("DATABASE_URL", "")
    if not raw:
        fail("DATABASE_URL não carregado (o .env.sandbox foi passado ao dotenv?)")
    url = make_url(raw).set(database=SBX_DB)
    os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
    os.environ["MAX_SEND_ATTEMPTS"] = "1"
    os.environ["EVENT_PROCESSOR_ENABLED"] = "true"

    sys.path.insert(0, os.getcwd())
    from app.core.config import Settings

    s = Settings()
    eff = make_url(s.database_url.get_secret_value())
    checks = {
        "database": eff.database == SBX_DB,
        "wa_provider=d360": s.wa_provider == "d360",
        "is_sandbox": bool(s.is_sandbox),
        "d360_base_url=sandbox": s.d360_base_url.rstrip("/") == SANDBOX_BASE,
        "auth_profile=d360_sandbox": s.webhook_auth_profile == "d360_sandbox",
        "direct_confirmed=false": s.d360_direct_webhook_confirmed is False,
        "max_send_attempts=1": s.max_send_attempts == 1,
        "event_processor_enabled": s.event_processor_enabled is True,
        "mm_fallback_codes=vazio": list(s.d360_mm_fallback_error_codes) == [],
    }
    bad = [k for k, ok in checks.items() if not ok]
    if bad:
        fail("config divergente: " + ", ".join(bad))
    print("[sbx-guard] config ok: " + ", ".join(checks), flush=True)

    if guard:
        pg = url.set(drivername="postgresql").render_as_string(hide_password=False)
        asyncio.run(check_db(pg))

    # Trava de destinatário: qualquer envio exige SBX_ALLOWED_TO e um único destino igual a ele.
    if "scripts.send_test" in cmd:
        allowed = os.environ.get("SBX_ALLOWED_TO", "").strip()
        if not allowed:
            fail("send_test sem SBX_ALLOWED_TO")
        targets = [cmd[i + 1] for i, a in enumerate(cmd[:-1]) if a in ("--to", "--recipient")]
        if len(targets) != 1 or targets[0] != allowed:
            fail("destino diferente do autorizado (ou mais de um destino)")
        if "--text" in cmd:
            fail("texto livre fora do escopo autorizado")
        if "--recipient" in cmd:
            fail("envio por BSUID fora do escopo autorizado (use --to)")
        pg = url.set(drivername="postgresql").render_as_string(hide_password=False)
        senders = asyncio.run(inbound_senders(pg))
        if len(senders) != 1 or not br_same(allowed, senders[0]):
            fail("destino não é o remetente do 'oi' (único contato do banco temporário)")
        print("[sbx-guard] destino autorizado confere com o remetente do 'oi'", flush=True)

    os.execvp(cmd[0], cmd)


if __name__ == "__main__":
    main()
