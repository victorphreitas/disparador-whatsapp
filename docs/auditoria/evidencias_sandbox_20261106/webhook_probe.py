"""Sonda do webhook (local e via túnel) sem imprimir credenciais.

Uso: dotenv -f .env.sandbox run -- python webhook_probe.py local|public
Imprime só o destino (host + caminho), o caso e o HTTP devolvido.
"""

import base64
import json
import os
import sys
from urllib.parse import urlsplit

import httpx

SBX_ID = os.environ.get("PROBE_WAMID", "wamid.SBX.PREFLIGHT")

BODY = json.dumps(
    {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "SYNTHETIC_WABA_ID",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "5521900000000",
                                "phone_number_id": "SYNTHETIC_PHONE_NUMBER_ID",
                            },
                            "statuses": [
                                {
                                    "id": SBX_ID,
                                    "status": "sent",
                                    "timestamp": "1762470000",
                                    "recipient_id": "5521900000001",
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }
).encode()


def auth(user: str, pw: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()}


def main() -> None:
    mode = sys.argv[1]
    user = os.environ["WEBHOOK_BASIC_USER"]
    pw = os.environ["WEBHOOK_BASIC_PASS"]
    if mode == "local":
        url = "http://127.0.0.1:8003/webhooks/whatsapp"
    else:
        public = os.environ["WEBHOOK_PUBLIC_URL"].rstrip("/")
        url = public if public.endswith("/webhooks/whatsapp") else public + "/webhooks/whatsapp"
    parts = urlsplit(url)
    print(f"destino: {parts.scheme}://{parts.hostname}{parts.path}")
    cases = [("sem Authorization", {}, False)]
    cases.append(("senha errada", auth(user, pw + "x"), False))
    if "--with-valid" in sys.argv:
        cases.append(("Basic correto", auth(user, pw), True))
    with httpx.Client(timeout=15) as c:
        for name, headers, _ in cases:
            r = c.post(url, content=BODY, headers={"Content-Type": "application/json", **headers})
            print(f"{name}: HTTP {r.status_code}")


if __name__ == "__main__":
    main()
