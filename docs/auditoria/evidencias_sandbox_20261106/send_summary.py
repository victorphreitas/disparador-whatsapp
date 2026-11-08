"""Resume a saída do send_test sem dados pessoais (não imprime to, wa_id, user_id nem raw)."""

import json
import re
import sys

text = open(sys.argv[1], encoding="utf-8").read()
for line in text.splitlines():
    if line.startswith(("[sbx-guard]", "Provedor:", "Categoria descoberta", "exit=")):
        print(line if "destino autorizado" not in line else "[sbx-guard] destino autorizado confere")
m = re.search(r"== SendResult ==\n(\{.*?\n\})", text, re.S)
if not m:
    print("SendResult: AUSENTE")
    tail = [l for l in text.splitlines() if l.strip()][-5:]
    print("últimas linhas (filtradas de dígitos longos):")
    for l in tail:
        print("  " + re.sub(r"\d{8,}", "<num>", l)[:200])
    sys.exit(0)
r = json.loads(m.group(1))
w = r.get("wamid") or ""
print("outcome:", r.get("outcome"), "| ok:", r.get("ok"), "| http_status:", r.get("http_status"))
print("endpoint_used:", r.get("endpoint_used"))
print("wamid presente:", bool(w), "| prefixo:", w[:12], "| tamanho:", len(w), "| formato wamid.*:", w.startswith("wamid."))
print("wa_id devolvido:", bool(r.get("wa_id")), "| user_id devolvido:", bool(r.get("user_id")))
err = r.get("error")
print("error:", None if not err else {k: err.get(k) for k in ("code", "kind", "title")})
print("raw keys:", sorted((r.get("raw") or {}).keys()))
m2 = re.search(r"== payload enviado \(([^)]*)\) ==\n(\{.*?\n\})", text, re.S)
if m2:
    p = json.loads(m2.group(2))
    t = p.get("template", {})
    print("payload:", m2.group(1), "| type:", p.get("type"), "| template:", t.get("name"), t.get("language", {}).get("code"), "| campos:", sorted(p.keys()))
