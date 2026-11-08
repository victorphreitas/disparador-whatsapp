"""Reenvia ao webhook LOCAL um evento já gravado (0 requisições externas). Uso: replay_event.py <webhook_event_id>
(a) bytes idênticos; (b) mesmo JSON com outra formatação. Não imprime corpo, telefone nem wamid."""
import asyncio, base64, json, os, sys
import asyncpg, httpx
from sqlalchemy.engine import make_url

async def main(event_id: int) -> None:
    url = make_url(os.environ["DATABASE_URL"]).set(drivername="postgresql").render_as_string(hide_password=False)
    conn = await asyncpg.connect(url)
    try:
        assert await conn.fetchval("select current_database()") == "disparador_sbx_20261106_tmp"
        body = await conn.fetchval("select body from webhook_raw_bodies where webhook_event_id=$1", event_id)
    finally:
        await conn.close()
    if body is None:
        sys.exit("evento sem bytes crus")
    user, pw = os.environ["WEBHOOK_BASIC_USER"], os.environ["WEBHOOK_BASIC_PASS"]
    h = {"Content-Type": "application/json",
         "Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()}
    variant = json.dumps(json.loads(body), indent=2, sort_keys=True).encode()
    async with httpx.AsyncClient(timeout=10) as c:
        for name, data in (("a) bytes idênticos", bytes(body)), ("b) outra formatação", variant)):
            r = await c.post("http://127.0.0.1:8003/webhooks/whatsapp", content=data, headers=h)
            print(f"{name}: HTTP {r.status_code}")

asyncio.run(main(int(sys.argv[1])))
