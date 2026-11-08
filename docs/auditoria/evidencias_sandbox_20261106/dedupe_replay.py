"""Teste local do delivered duplicado (0 requisições à 360dialog).

Reenvia ao webhook LOCAL (127.0.0.1:8003), com Basic, o delivered da campanha:
  (a) bytes idênticos  -> esperado: 200, receptor deduplica (is_new=False), nenhum evento novo;
  (b) envelope diferente, mesmo status -> esperado: 200, evento novo, mas wa_event duplicado (mesma event_key);
Em ambos: delivered da campanha continua 1 no funil. Não imprime corpo, telefone nem wamid.
"""
import asyncio, base64, json, os, sys
import asyncpg, httpx
from sqlalchemy.engine import make_url

async def main() -> None:
    url = make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql").render_as_string(hide_password=False)
    conn = await asyncpg.connect(url)
    try:
        assert await conn.fetchval("select current_database()") == "disparador_sbx_20261106_tmp"
        body = await conn.fetchval(
            """select r.body from wa_events w join campaign_recipients cr on w.wamid = cr.wamid
               join webhook_raw_bodies r on r.webhook_event_id = w.webhook_event_id
               where w.event_key like '%:delivered' order by w.id limit 1""")
    finally:
        await conn.close()
    if body is None:
        sys.exit("sem delivered da campanha com bytes crus")
    user, pw = os.environ["WEBHOOK_BASIC_USER"], os.environ["WEBHOOK_BASIC_PASS"]
    h = {"Content-Type": "application/json",
         "Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()}
    variant = json.dumps(json.loads(body), indent=2, sort_keys=True)  # mesmo conteúdo, outros bytes
    async with httpx.AsyncClient(timeout=10) as c:
        for name, data in (("a) bytes idênticos", bytes(body)), ("b) envelope diferente", variant.encode())):
            r = await c.post("http://127.0.0.1:8003/webhooks/whatsapp", content=data, headers=h)
            print(f"{name}: HTTP {r.status_code}")

asyncio.run(main())
