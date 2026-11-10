#!/usr/bin/env python3
"""Validação sintética da homologação local: a pilha REAL (docker-compose.prod.yml + override da homologação),
descartável, com o perfil de webhook de produção do cliente direto (Basic + vínculo de canal) e eventos
sintéticos enviados pela ENTRADA DO NGROK (127.0.0.1:<porta>), exatamente o caminho que o ngrok usaria.

Isolamento: projeto, portas, redes, banco (diretório temporário), chaves GPG e "destino fora da máquina" próprios
desta execução, apagados no fim (KEEP=1 mantém). Os hosts da 360dialog e da Meta resolvem para 0.0.0.0 dentro dos
contêineres (infra/homolog/synthetic.override.yml): nenhuma chamada externa é possível. Nenhum .env real é lido.
D360_DIRECT_WEBHOOK_CONFIRMED=true SÓ aqui, com ids e chave fictícios.

Uso: make homolog-check   (ou python3 infra/homolog/check_synthetic.py). Só biblioteca padrão.
"""

import base64
import hashlib
import http.client
import json
import os
import secrets
import shutil
import socket
import ssl
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.parse
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
HOMOLOG = REPO / "infra" / "homolog" / "homolog.sh"
PG_IMAGE = "postgres:16-alpine@sha256:aa6cb33cf4c19c765cefcf48d96176258800870a9a1e930ad126200f9d825139"

PNID = "100000000000001"  # canal fictício (mesmos ids dos testes)
WABA = "200000000000002"
WRONG_PNID = "100000000000009"
CONTACT = "5521987650101"  # sintéticos
CONTACT_2 = "5521987650102"
SINGLE_SEND_TO = "5521987650199"
BUSINESS = "5521900000000"
JUSTIFY = {"reason": "validação sintética: id do canal corrigido no app.env"}

RUN = secrets.token_hex(4)
PROJECT = f"pulso-hcheck-{RUN}"
TAG = f"hcheck-{RUN}"
NET = 40 + secrets.randbelow(150)
PORTS = {"http": int(os.environ.get("CHECK_HTTP_PORT", 38080)), "https": int(os.environ.get("CHECK_HTTPS_PORT", 38443))}
PORTS["ingress"] = int(os.environ.get("CHECK_INGRESS_PORT", 38090))

passed = 0
latencies: list[float] = []


class Failed(Exception):
    pass


def step(title: str) -> None:
    print(f"\n== {title}", flush=True)


def ok(message: str) -> None:
    global passed
    passed += 1
    print(f"  OK  {message}", flush=True)


def check(condition: bool, message: str) -> None:
    if not condition:
        raise Failed(message)


def sh(*cmd: str, env: dict[str, str] | None = None, stdin: str | None = None, check_rc: bool = True) -> str:
    result = subprocess.run(cmd, env=env, input=stdin, capture_output=True, text=True)
    if check_rc and result.returncode != 0:
        tail = "\n".join((result.stdout + result.stderr).strip().splitlines()[-15:])
        raise Failed(f"comando falhou ({result.returncode}): {' '.join(cmd[:6])}...\n{tail}")
    return result.stdout


def run_rc(*cmd: str, env: dict[str, str] | None = None, stdin: str | None = None) -> tuple[int, str]:
    result = subprocess.run(cmd, env=env, input=stdin, capture_output=True, text=True)
    return result.returncode, result.stdout + result.stderr


def wait_until(predicate: Callable[[], bool], what: str, timeout: float = 60, every: float = 1) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if predicate():
                return
        except Failed:
            pass
        time.sleep(every)
    raise Failed(f"tempo esgotado esperando: {what}")


# ---------------------------------------------------------------- ambiente


class Stack:
    def __init__(self, work: Path) -> None:
        self.work = work
        self.root = work / "root"
        self.offsite = work / "offsite"
        self.gnupg = work / "gnupg"
        self.gnupg_arede = work / "gnupg-arede"  # chaveiro só da 2ª pessoa: prova que ela decifra sem a 1ª
        self.compose_env = self.root / "config" / "compose.env"
        self.app_env = self.root / "config" / "app.env"
        self.env = {
            **os.environ,
            "PULSO_HOMOLOG_ROOT": str(self.root),
            "PULSO_HOMOLOG_ENV": str(self.compose_env),
            "PULSO_HOMOLOG_SYNTHETIC": "1",
            "PULSO_HOMOLOG_ALLOW_UNENCRYPTED": "1",
            "PULSO_HOMOLOG_SKIP_PREFLIGHT": "1",
            "GNUPGHOME": str(self.gnupg),
        }
        self.basic_pass = ""
        self.admin_pass = ""
        self.fingerprint = ""
        self.fingerprint_arede = ""

    @property
    def dc(self) -> list[str]:
        files = ["docker-compose.prod.yml", "infra/homolog/docker-compose.homolog.yml"]
        files.append("infra/homolog/synthetic.override.yml")
        cmd = ["docker", "compose"]
        for name in files:
            cmd += ["-f", str(REPO / name)]
        return [*cmd, "--env-file", str(self.compose_env)]

    def homolog(self, *args: str, stdin: str | None = None) -> str:
        return sh(str(HOMOLOG), *args, env=self.env, stdin=stdin)

    def compose(self, *args: str, check_rc: bool = True, stdin: str | None = None) -> str:
        return sh(*self.dc, *args, env=self.env, check_rc=check_rc, stdin=stdin)

    def sql(self, query: str) -> str:
        return self.compose("exec", "-T", "postgres", "psql", "-U", "pulso_admin", "-d", "pulso", "-Atc", query).strip()

    def set_env(self, path: Path, values: dict[str, str]) -> None:
        lines = path.read_text().splitlines()
        seen: set[str] = set()
        for i, line in enumerate(lines):
            key = line.split("=", 1)[0]
            if "=" in line and not line.startswith("#") and key in values:
                lines[i] = f"{key}={values[key]}"
                seen.add(key)
        lines += [f"{key}={value}" for key, value in values.items() if key not in seen]
        path.write_text("\n".join(lines) + "\n")

    def env_value(self, path: Path, key: str) -> str:
        for line in path.read_text().splitlines():
            if line.startswith(f"{key}="):
                return line.split("=", 1)[1].split()[0] if line.split("=", 1)[1].strip() else ""
        return ""


# ---------------------------------------------------------------- HTTP


def ingress(body: bytes, headers: dict[str, str] | None = None, method: str = "POST", path: str = "/webhooks/whatsapp"):
    conn = http.client.HTTPConnection("127.0.0.1", PORTS["ingress"], timeout=15)
    started = time.perf_counter()
    conn.request(method, path, body=body if method != "GET" else None, headers={"Content-Type": "application/json", **(headers or {})})
    response = conn.getresponse()
    data = response.read()
    elapsed = (time.perf_counter() - started) * 1000
    conn.close()
    return response.status, data, elapsed


class TLSConnection(http.client.HTTPSConnection):
    """Conecta em 127.0.0.1, com SNI e verificação do certificado para o host *.localhost."""

    def __init__(self, host: str, port: int, context: ssl.SSLContext) -> None:
        super().__init__(host, port, context=context, timeout=15)
        self._ctx = context

    def connect(self) -> None:
        raw = socket.create_connection(("127.0.0.1", self.port), self.timeout)
        self.sock = self._ctx.wrap_socket(raw, server_hostname=self.host)


def api(ctx: ssl.SSLContext, method: str, path: str, *, token: str = "", form: dict[str, str] | None = None,
        payload: dict[str, Any] | None = None):
    conn = TLSConnection("api.localhost", PORTS["https"], ctx)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    body = None
    if payload is not None:
        body = json.dumps(payload)
        headers["Content-Type"] = "application/json"
    if form is not None:
        body = urllib.parse.urlencode(form)
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    conn.request(method, path, body=body, headers=headers)
    response = conn.getresponse()
    data = response.read()
    conn.close()
    return response.status, (json.loads(data) if data.startswith(b"{") or data.startswith(b"[") else data)


def api_headers(ctx: ssl.SSLContext, path: str) -> dict[str, str]:
    conn = TLSConnection("api.localhost", PORTS["https"], ctx)
    conn.request("GET", path)
    response = conn.getresponse()
    response.read()
    conn.close()
    return {k.lower(): v for k, v in response.getheaders()}


def gen_key(home: Path, uid: str) -> str:
    """Chave efêmera desta execução (sem senha), apagada no fim com o diretório de trabalho."""
    env = {**os.environ, "GNUPGHOME": str(home)}
    sh("gpg", "--batch", "--passphrase", "", "--quick-gen-key", uid, "default", "default", "never", env=env)
    listing = sh("gpg", "--batch", "--with-colons", "--list-keys", env=env)
    return next(line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr"))


def basic(user: str, password: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


# ---------------------------------------------------------------- envelopes sintéticos


def envelope(field: str, value: dict[str, Any], *, pnid: str = PNID, waba: str = WABA) -> dict[str, Any]:
    value = {
        "messaging_product": "whatsapp",
        "metadata": {"display_phone_number": BUSINESS, "phone_number_id": pnid},
        **value,
    }
    return {"object": "whatsapp_business_account", "entry": [{"id": waba, "changes": [{"field": field, "value": value}]}]}


def inbound(wamid: str, frm: str = CONTACT, body: str = "oi, quero saber mais", **kw: str) -> dict[str, Any]:
    message = {"from": frm, "id": wamid, "timestamp": str(int(time.time()) - 5), "type": "text", "text": {"body": body}}
    contact = {"profile": {"name": "Contato Sintético"}, "wa_id": frm}
    return envelope("messages", {"contacts": [contact], "messages": [message]}, **kw)


def echo(wamid: str, to: str = CONTACT) -> dict[str, Any]:
    item = {"from": BUSINESS, "to": to, "id": wamid, "timestamp": str(int(time.time()) - 3), "type": "text",
            "text": {"body": "resposta enviada pelo app"}}  # fmt: skip
    return envelope("smb_message_echoes", {"message_echoes": [item]})


def encode(payload: dict[str, Any], indent: int | None = None) -> bytes:
    return json.dumps(payload, indent=indent, ensure_ascii=False).encode()


# ---------------------------------------------------------------- validação


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="pulso-hcheck-"))
    stack = Stack(work)
    try:
        run_checks(stack)
        print(f"\nValidação sintética OK: {passed} verificações.")
        return 0
    except Failed as exc:
        print(f"\n  FALHOU  {exc}", file=sys.stderr)
        return 1
    finally:
        cleanup(stack)


def cleanup(stack: Stack) -> None:
    if os.environ.get("KEEP") == "1":
        print(f"\nKEEP=1: projeto {PROJECT} mantido em {stack.work}")
        return
    if stack.compose_env.exists():
        sh(*stack.dc, "--profile", "release", "--profile", "tools", "down", "-v", "--remove-orphans", "--timeout", "20",
           env=stack.env, check_rc=False)  # fmt: skip
    sh("docker", "image", "rm", f"pulso-backend:{TAG}", f"pulso-web:{TAG}", check_rc=False)
    if stack.root.exists():  # pgdata pertence ao uid do Postgres: apaga de dentro de um contêiner
        sh("docker", "run", "--rm", "--network", "none", "-v", f"{stack.root}:/x", PG_IMAGE, "sh", "-c",
           "rm -rf /x/pgdata", check_rc=False)  # fmt: skip
    shutil.rmtree(stack.work, ignore_errors=True)
    print(f"Limpo: projeto {PROJECT}, volumes, redes, imagens {TAG} e {stack.work}.")


def run_checks(s: Stack) -> None:
    step(f"1. Preparação isolada ({PROJECT})")
    s.root.mkdir(parents=True)
    s.offsite.mkdir()
    s.gnupg.mkdir(mode=0o700)
    s.homolog("init")
    check(oct(s.compose_env.stat().st_mode & 0o777) == "0o600", "compose.env sem modo 0600")
    ok("homolog.sh init: estrutura e config com segredos novos, modo 0600")
    s.gnupg_arede.mkdir(mode=0o700)
    s.fingerprint = gen_key(s.gnupg, "Pulso Check V <check-v@example.invalid>")
    s.fingerprint_arede = gen_key(s.gnupg_arede, "Pulso Check A <check-a@example.invalid>")
    public = sh("gpg", "--homedir", str(s.gnupg_arede), "--batch", "--armor", "--export", s.fingerprint_arede)
    sh("gpg", "--batch", "--import", env=s.env, stdin=public)
    s.set_env(s.compose_env, {
        "PULSO_PROJECT": PROJECT, "PULSO_IMAGE_TAG": TAG, "PULSO_OFFSITE_DIR": str(s.offsite),
        "PULSO_VAULT_RECIPIENTS": f"{s.fingerprint},{s.fingerprint_arede}", "PULSO_HTTP_PORT": str(PORTS["http"]),
        "PULSO_HTTPS_PORT": str(PORTS["https"]), "PULSO_INGRESS_PORT": str(PORTS["ingress"]),
        "PULSO_API_ORIGIN": f"https://api.localhost:{PORTS['https']}",
        "PULSO_EDGE_SUBNET": f"172.31.{NET}.0/24", "PULSO_BACKEND_SUBNET": f"172.31.{NET + 1}.0/24",
        "PG_SHARED_BUFFERS": "256MB", "PG_EFFECTIVE_CACHE_SIZE": "1GB", "PG_MEM_LIMIT": "1g", "TOOLS_MEM_LIMIT": "1g",
    })  # fmt: skip
    s.set_env(s.app_env, {
        "APP_BASE_URL": f"https://api.localhost:{PORTS['https']}",
        "FRONTEND_ORIGIN": f"https://app.localhost:{PORTS['https']}",
        "ADMIN_EMAIL": "check@example.com", "WA_PROVIDER": "d360", "D360_API_KEY": "chave-ficticia-da-validacao",
        "D360_PHONE_NUMBER_ID": PNID, "D360_WABA_ID": WABA, "D360_DIRECT_WEBHOOK_CONFIRMED": "true",
        "EVENT_PROCESSOR_ENABLED": "true", "EVENT_POLL_SECONDS": "1", "EVENT_RETRY_BASE_SECONDS": "1",
        "WEBHOOK_PUBLIC_URL": "https://exemplo.invalid/webhooks/whatsapp",
    })  # fmt: skip
    s.basic_pass = s.env_value(s.app_env, "WEBHOOK_BASIC_PASS")
    s.admin_pass = s.env_value(s.app_env, "ADMIN_PASSWORD")
    check(len(s.basic_pass) == 64, "WEBHOOK_BASIC_PASS gerado com 64 caracteres")
    ok("canal fictício (cliente direto), processador ligado, 2 chaves GPG efêmeras (a 2ª em chaveiro próprio), "
       "destino 'fora da máquina' temporário")
    rc, out = run_rc(str(HOMOLOG), "preflight", env={**s.env, "PULSO_HOMOLOG_SKIP_PREFLIGHT": ""})
    print("  -- pré-verificação (informativa nesta máquina):")
    print("\n".join(f"     {line.strip()}" for line in out.splitlines() if "FALHA" in line or "AVISO" in line))

    step("2. Build, migração em etapa única e subida")
    started = time.monotonic()
    s.compose("build", "--quiet")
    ok(f"imagens pulso-backend:{TAG} e pulso-web:{TAG} ({time.monotonic() - started:.0f} s)")
    s.homolog("migrate")
    check("(head)" in s.compose("run", "--rm", "migrate", "current"), "banco fora do head")
    ok("homolog.sh migrate: banco no head")
    s.homolog("up")
    s.homolog("admin")
    s.homolog("ca")
    ctx = ssl.create_default_context(cafile=str(s.root / "config" / "caddy-root.crt"))
    ok("homolog.sh up/admin/ca: pilha saudável e CA interna exportada")
    device = sh("docker", "volume", "inspect", f"{PROJECT}_pgdata", "--format", "{{.Options.device}}").strip()
    check(device == str(s.root / "pgdata"), f"pgdata fora do diretório escolhido: {device}")
    ok(f"dados do Postgres no diretório da homologação ({device}), não no data-root do Docker")
    pg_uid = s.compose("exec", "-T", "postgres", "id", "-u", "postgres").strip()
    pgdata = (s.root / "pgdata").stat()
    check(str(pgdata.st_uid) == pg_uid and oct(pgdata.st_mode & 0o777) == "0o700",
          f"pgdata com dono {pgdata.st_uid} e modo {oct(pgdata.st_mode & 0o777)} (esperado {pg_uid} e 0700)")  # fmt: skip
    for name in ("", "config", "vault", "backups", "logs", "tmp"):
        mode = oct((s.root / name).stat().st_mode & 0o777)
        check(mode == "0o700", f"{s.root / name} com modo {mode} (esperado 0700)")
    ok(f"permissões: pgdata do usuário postgres (uid {pg_uid}) em 0700; raiz, config, cofre, backups, logs e tmp em 0700")
    for svc in ("postgres", "api", "worker", "web"):
        cid = s.compose("ps", "-q", svc).strip()
        check(sh("docker", "inspect", "-f", "{{.HostConfig.ReadonlyRootfs}}", cid).strip() == "true", f"{svc} gravável")
        check(s.compose("exec", "-T", svc, "sh", "-c", "ulimit -c").strip() == "0", f"{svc} com core dump")
    rc, _ = run_rc(*s.dc, "exec", "-T", "postgres", "sh", "-c", "echo x > /var/lib/postgresql/teste", env=s.env)
    check(rc != 0, "a camada do contêiner do Postgres aceitou escrita fora do volume")
    check(s.compose("exec", "-T", "postgres", "printenv", "PSQL_HISTORY").strip() == "/dev/null", "histórico do psql")
    ok("postgres, api, worker e web: raiz só leitura (nada na camada do data-root), core dump 0, psql sem histórico")
    for host_port in s.compose("port", "web", "8090").split() + s.compose("port", "web", "443").split():
        check(host_port.startswith("127.0.0.1:"), f"porta publicada fora do loopback: {host_port}")
    ok("entrada do ngrok e HTTPS publicados só em 127.0.0.1")
    resolved = s.compose("exec", "-T", "api", "getent", "hosts", "waba-v2.360dialog.io")
    check(resolved.split()[0] == "0.0.0.0", "host da 360dialog resolve para fora")
    ok("waba-v2.360dialog.io → 0.0.0.0 dentro dos contêineres (nenhuma chamada externa possível)")
    status, health = api(ctx, "GET", "/health")
    check(status == 200 and health["provider"] == "d360" and health["env"] == "production", f"/health {health}")
    ok("/health pelo HTTPS local: production, d360, banco ok")
    check(api_headers(ctx, "/health").get("cache-control") == "no-store", "API sem Cache-Control: no-store")
    ok("respostas da API com Cache-Control: no-store (nada no cache em disco do navegador)")

    step("3. Exposição pela entrada do ngrok (só o webhook passa)")
    for method, path in (("GET", "/health"), ("POST", "/auth/token"), ("GET", "/system/status"),
                         ("GET", "/webhooks/whatsapp"), ("GET", "/docs"), ("POST", "/admin/webhook-events/1/requeue"),
                         ("GET", "/")):  # fmt: skip
        code, _, _ = ingress(b"{}", method=method, path=path)
        check(code == 404, f"{method} {path} pela entrada respondeu {code}")
    ok("painel, login, /health, /system, /admin, /docs e GET no webhook → 404 pela entrada")

    step("4. Autenticação HTTP Basic")
    body = encode(inbound("wamid.HCHECK.AUTH"))
    for headers, label in (({}, "sem credencial"), (basic("pulso", "x" * 64), "senha errada"),
                           (basic("outro", s.basic_pass), "usuário errado"),
                           ({"Authorization": "Bearer " + s.basic_pass}, "outro esquema")):  # fmt: skip
        code, _, _ = ingress(body, headers)
        check(code == 401, f"{label}: HTTP {code}")
    check(s.sql("SELECT count(*) FROM webhook_events") == "0", "requisição recusada gravou evento")
    ok("sem credencial, senha errada, usuário errado e outro esquema → 401, nada gravado")
    auth = basic("pulso", s.basic_pass)

    step("5. Persistência dos bytes originais e identidade do canal")
    first = encode(inbound("wamid.HCHECK.IN.1"), indent=2) + b"\n"
    code, _, ms = ingress(first, auth)
    latencies.append(ms)
    check(code == 200, f"evento válido: HTTP {code}")
    sha = hashlib.sha256(first).hexdigest()
    row = s.sql(f"SELECT e.auth_profile, r.sha256, encode(r.body, 'hex') = '{first.hex()}', "
                f"encode(sha256(r.body), 'hex') = r.sha256 FROM webhook_events e "
                f"JOIN webhook_raw_bodies r ON r.webhook_event_id = e.id WHERE e.body_sha256 = '{sha}'")  # fmt: skip
    check(row == f"d360_production_direct|{sha}|t|t", f"bytes/perfil: {row}")
    ok(f"200 em {ms:.0f} ms; bytes idênticos aos enviados (indentação e \\n preservados), SHA-256 conferido no banco")
    mismatch = encode(inbound("wamid.HCHECK.OTHER", pnid=WRONG_PNID))
    code, _, _ = ingress(mismatch, auth)
    check(code == 200, "envelope de outro canal deveria ser aceito em quarentena")
    reason = s.sql(f"SELECT quarantine_reason FROM webhook_events WHERE body_sha256 = '{hashlib.sha256(mismatch).hexdigest()}'")
    check(reason == "channel_mismatch", f"quarentena: {reason}")
    no_meta = envelope("messages", {"messages": []})
    no_meta["entry"][0]["changes"][0]["value"].pop("metadata")
    code, _, _ = ingress(encode(no_meta), auth)
    reason = s.sql(f"SELECT quarantine_reason FROM webhook_events WHERE body_sha256 = '{hashlib.sha256(encode(no_meta)).hexdigest()}'")
    check(code == 200 and reason == "invalid_format", f"sem metadata: {code} {reason}")
    ok("outro phone_number_id → quarentena channel_mismatch; canal não verificável → invalid_format (bytes guardados)")

    step("6. Deduplicação")
    for _ in range(3):
        code, _, ms = ingress(first, auth)
        latencies.append(ms)
        check(code == 200, "repetição deveria responder 200")
    check(s.sql(f"SELECT count(*) FROM webhook_events WHERE body_sha256 = '{sha}'") == "1", "repetição duplicou")
    code, _, _ = ingress(encode(inbound("wamid.HCHECK.IN.1")), auth)  # mesmo wamid, outros bytes
    check(code == 200, "mesma mensagem em outro envelope")
    ok("mesmos bytes 3× → 1 linha; mesma mensagem com outros bytes → 2º envelope guardado")

    step("7. Processamento")
    code, _, _ = ingress(encode(echo("wamid.HCHECK.ECHO.1")), auth)
    check(code == 200, "echo")
    wait_until(lambda: s.sql("SELECT count(*) FROM webhook_events WHERE processed_at IS NULL AND quarantined_at IS NULL") == "0",
               "fila de eventos vazia", 60)  # fmt: skip
    check(s.sql("SELECT count(*) FROM messages WHERE wamid = 'wamid.HCHECK.IN.1'") == "1", "mensagem duplicada ou ausente")
    check(s.sql("SELECT direction FROM messages WHERE wamid = 'wamid.HCHECK.IN.1'") == "in", "direção da recebida")
    check(s.sql("SELECT direction FROM messages WHERE wamid = 'wamid.HCHECK.ECHO.1'") == "out", "direção do echo")
    check(s.sql("SELECT count(*) FROM messages WHERE wamid = 'wamid.HCHECK.OTHER'") == "0", "quarentena virou mensagem")
    ok("recebida e echo processados (1 mensagem por wamid, direções in/out); quarentena nunca vira mensagem")

    step("8. Reprocessamento (configuração errada → correção → reenfileirar)")
    status, token_body = api(ctx, "POST", "/auth/token", form={"username": "check@example.com", "password": s.admin_pass})
    check(status == 200, f"login {status}")
    token = token_body["access_token"]
    mismatch_id = s.sql(f"SELECT id FROM webhook_events WHERE body_sha256 = '{hashlib.sha256(mismatch).hexdigest()}'")
    status, _ = api(ctx, "POST", f"/admin/webhook-events/{mismatch_id}/requeue", token=token, payload=JUSTIFY)
    check(status == 409, f"reenfileirar outro canal deveria dar 409, deu {status}")
    ok("evento de outro canal: reenfileirar → 409 (reprocessar nunca mistura canais)")
    s.set_env(s.app_env, {"D360_PHONE_NUMBER_ID": WRONG_PNID.replace("9", "7")})  # id digitado errado
    s.homolog("up")
    typo = encode(inbound("wamid.HCHECK.TYPO", frm=CONTACT_2))
    code, _, _ = ingress(typo, auth)
    typo_id = s.sql(f"SELECT id FROM webhook_events WHERE body_sha256 = '{hashlib.sha256(typo).hexdigest()}'")
    check(code == 200 and s.sql(f"SELECT quarantine_reason FROM webhook_events WHERE id = {typo_id}") == "channel_mismatch",
          "com o id errado o evento deveria ir para quarentena")  # fmt: skip
    s.set_env(s.app_env, {"D360_PHONE_NUMBER_ID": PNID})  # corrigido
    s.homolog("up")
    status, token_body = api(ctx, "POST", "/auth/token", form={"username": "check@example.com", "password": s.admin_pass})
    token = token_body["access_token"]
    status, _ = api(ctx, "POST", f"/admin/webhook-events/{typo_id}/requeue", token=token, payload=JUSTIFY)
    check(status == 200, f"reenfileirar depois da correção: {status}")
    wait_until(lambda: s.sql("SELECT count(*) FROM messages WHERE wamid = 'wamid.HCHECK.TYPO'") == "1", "reprocessado", 60)
    check(s.sql(f"SELECT count(*) FROM webhook_raw_bodies WHERE webhook_event_id = {typo_id}") == "1", "bytes do reprocessado")
    ok("id do canal errado → evento em quarentena com bytes guardados; corrigido + reenfileirado → processado")

    step("9. Recuperação de falhas")
    s.compose("stop", "worker")
    pending = encode(inbound("wamid.HCHECK.WORKER.DOWN"))
    code, _, ms = ingress(pending, auth)
    latencies.append(ms)
    time.sleep(3)
    check(code == 200 and s.sql("SELECT count(*) FROM messages WHERE wamid = 'wamid.HCHECK.WORKER.DOWN'") == "0",
          "com o worker parado o evento deveria ficar pendente")  # fmt: skip
    s.compose("start", "worker")
    wait_until(lambda: s.sql("SELECT count(*) FROM messages WHERE wamid = 'wamid.HCHECK.WORKER.DOWN'") == "1",
               "processado depois de o worker voltar", 90)  # fmt: skip
    ok("worker parado: 200 e evento guardado como pendente; worker de volta → processado, sem perda")

    s.compose("stop", "postgres")
    db_down = encode(inbound("wamid.HCHECK.DB.DOWN"))
    code, _, _ = ingress(db_down, auth)
    check(code in (502, 503, 504), f"banco fora do ar deveria dar 503, deu {code}")
    first_code = code
    s.compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "120")
    wait_until(lambda: ingress(db_down, auth)[0] == 200, "aceito depois de o banco voltar", 60, 2)
    check(s.sql(f"SELECT count(*) FROM webhook_events WHERE body_sha256 = '{hashlib.sha256(db_down).hexdigest()}'") == "1",
          "reenvio depois da queda duplicou ou perdeu")  # fmt: skip
    ok(f"banco fora do ar → HTTP {first_code} (nunca 200); reenvio depois da volta → 200 e 1 linha")

    s.compose("stop", "api")
    code, _, _ = ingress(encode(inbound("wamid.HCHECK.API.DOWN")), auth)
    check(code in (502, 503, 504), f"API fora do ar deveria dar 502, deu {code}")
    s.compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "120")
    ok(f"API fora do ar → HTTP {code} pelo Caddy (nunca 200: o remetente sabe que falhou)")

    before = s.sql("SELECT count(*) || '/' || (SELECT count(*) FROM webhook_raw_bodies) || '/' || (SELECT count(*) FROM messages) FROM webhook_events")
    sh("docker", "kill", "--signal", "KILL", s.compose("ps", "-q", "postgres").strip())
    s.compose("up", "-d", "--no-build", "--wait", "--wait-timeout", "120")
    after = s.sql("SELECT count(*) || '/' || (SELECT count(*) FROM webhook_raw_bodies) || '/' || (SELECT count(*) FROM messages) FROM webhook_events")
    check(before == after, f"queda abrupta perdeu dados: {before} → {after}")
    ok(f"SIGKILL no Postgres: eventos/bytes/mensagens iguais depois de voltar ({after})")

    s.homolog("down")
    s.homolog("up")
    check(s.sql("SELECT count(*) || '/' || (SELECT count(*) FROM webhook_raw_bodies) || '/' || (SELECT count(*) FROM messages) FROM webhook_events") == after,
          "down/up perdeu dados")  # fmt: skip
    ok("homolog.sh down + up: banco persistente (nada apagado)")

    status, system = api(ctx, "GET", "/system/status", token=api(ctx, "POST", "/auth/token", form={"username": "check@example.com", "password": s.admin_pass})[1]["access_token"])
    workers = system["workers"]
    check(workers["active"] >= 1 and all(w["real_send"]["enabled"] is False for w in workers["items"]), "T11")
    check(system["webhook"]["last_received_at"] is not None, "último webhook não registrado")
    ok("/system/status: worker ativo com T11 fechada; último webhook registrado")
    status_text = s.homolog("status")
    check("em quarentena" in status_text and "heartbeat" in status_text, "homolog.sh status incompleto")
    ok("homolog.sh status: contêineres, entrada, heartbeat, último webhook, fila e disco")

    step("9b. Volume cifrado ausente: o Postgres nunca inicia fora dele")
    s.homolog("down")
    away = s.root / "pgdata.desmontado"
    (s.root / "pgdata").rename(away)  # o que o Docker vê depois de um reboot, com o LUKS ainda trancado
    try:
        rc, out = run_rc(*s.dc, "up", "-d", "--no-build", "postgres", env=s.env)
        check(rc != 0, "o Postgres subiu sem o diretório de dados do volume cifrado")
        check(not (s.root / "pgdata").exists(), "o Docker recriou o pgdata fora do volume")
        cid = s.compose("ps", "-a", "-q", "postgres").strip()
        if cid:  # o mesmo caminho do daemon no boot (restart: unless-stopped): `docker start` direto
            rc2, _ = run_rc("docker", "start", cid)
            check(rc2 != 0 and not (s.root / "pgdata").exists(), "docker start subiu o Postgres sem o volume")
        ok("pgdata ausente: compose up e docker start recusados pelo Docker, nada recriado (com o volume trancado, "
           "o ponto de montagem imutável não deixa criar nada)")
        # Preflight completo (sem o atalho): o gate de criptografia recusa o disco sem cifra.
        no_crypt = {**s.env, "PULSO_HOMOLOG_ALLOW_UNENCRYPTED": "", "PULSO_HOMOLOG_SKIP_PREFLIGHT": ""}
        rc, out = run_rc(str(HOMOLOG), "up", env=no_crypt)
        check(rc != 0 and "não está num volume cifrado" in out, f"up sem volume cifrado deveria recusar: {out[-300:]}")
        # O atalho do preflight só existe junto das duas variáveis da validação sintética.
        rc, out = run_rc(str(HOMOLOG), "up", env={**s.env, "PULSO_HOMOLOG_ALLOW_UNENCRYPTED": ""})
        check(rc != 0 and "só vale na validação sintética" in out, f"atalho fora da validação sintética: {out[-300:]}")
        rc, out = run_rc(str(HOMOLOG), "encryption-check", str(s.root), env=s.env)
        check(rc != 0 and out.startswith("NÃO"), f"encryption-check: {out}")
        ok("homolog.sh up fora de um volume dm-crypt LUKS2 → recusado (e o atalho do preflight também); "
           "encryption-check diz NÃO para disco sem cifra")
    finally:
        away.rename(s.root / "pgdata")
    s.homolog("up")
    ok("volume de volta → homolog.sh up sobe tudo com os mesmos dados")

    step("10. Backup cifrado, cópia fora da máquina e restauração")
    out = s.homolog("backup")
    dump = next(iter(sorted((s.root / "backups").glob("pulso-*.dump.gpg"))))
    check((s.offsite / "backups" / dump.name).exists(), "backup não foi copiado para fora")
    check(b"webhook_events" not in dump.read_bytes(), "backup não está cifrado")
    ok(f"backup cifrado (GPG) e conferido fora da máquina: {out.strip().splitlines()[-1].split('(')[1].split(')')[0]}")
    check("para 2 chaves" in out, f"backup sem as 2 chaves: {out[-200:]}")
    bundle = dump.with_name(dump.name.replace(".dump.gpg", ".config.tar.gpg"))
    for f in (bundle, Path(f"{bundle}.sha256")):
        check((s.offsite / "backups" / f.name).exists(), f"{f.name} não foi copiado para fora")
    check(b"JWT_SECRET" not in bundle.read_bytes() and s.basic_pass.encode() not in bundle.read_bytes(),
          "pacote de configuração não está cifrado")  # fmt: skip
    arede = {**s.env, "GNUPGHOME": str(s.gnupg_arede)}
    head = subprocess.run(["gpg", "--batch", "--quiet", "--decrypt", str(s.offsite / "backups" / dump.name)],
                          env=arede, capture_output=True).stdout[:5]  # fmt: skip
    check(head == b"PGDMP", "a 2ª chave (Arede), sozinha, não decifra o dump")
    members = sh("sh", "-c", f"gpg --batch --quiet --decrypt '{s.offsite / 'backups' / bundle.name}' | tar --list",
                 env=arede).split()  # fmt: skip
    check(sorted(members) == ["RECOVERY.txt", "config/app.env", "config/compose.env"], f"pacote: {members}")
    check(not list((s.root / "tmp").glob("config-bundle.*")), "sobrou temporário do pacote em tmp")
    ok("pacote de configuração cifrado (só compose.env, app.env e RECOVERY.txt); a 2ª chave, sozinha, decifra "
       "o dump e o pacote")
    rc, out = run_rc(str(HOMOLOG), "backup", env=s.env | {"PULSO_HOMOLOG_ENV": str(one_recipient_env(s))})
    check(rc != 0 and "pelo menos 2 fingerprints" in out, f"backup com 1 chave deveria recusar: {out[-200:]}")
    ok("PULSO_VAULT_RECIPIENTS com 1 fingerprint → backup recusado antes do pg_dump")
    out = s.homolog("restore-check", str(s.offsite / "backups" / dump.name))
    check("Restauração OK" in out, out)
    ok("restore-check da cópia fora da máquina: " + next(l for l in out.splitlines() if l.startswith("Restaurado")).split("→")[0].strip())
    check(sh("docker", "ps", "-a", "--filter", "name=pulso-homolog-restore", "-q").strip() == "", "banco descartável sobrou")
    ok("banco descartável da restauração (em RAM, sem rede) apagado")
    events = int(s.sql("SELECT count(*) FROM webhook_events"))
    rc, out = run_rc(str(HOMOLOG), "migrate", env={**s.env, "PULSO_HOMOLOG_BACKUP_MAX_AGE_MIN": "-1"})
    check(rc != 0 and "sem backup" in out, f"migrate sem backup recente deveria recusar: {out[-300:]}")
    ok(f"migrate com {events} eventos e sem backup recente → recusado")
    check_restore(s, dump)

    step("11. Cofre do JSON original do Hub")
    hub = s.root / "vault" / "incoming" / "historico_sintetico.json"
    hub.write_bytes(encode({"sintetico": True, "history": [{"id": f"m{i}", "body": "x" * 200} for i in range(500)]}, indent=1))
    hub_sha = hashlib.sha256(hub.read_bytes()).hexdigest()
    rc, out = run_rc(str(HOMOLOG), "vault-store", str(hub), "0" * 64, env=s.env)
    check(rc != 0 and "não confere" in out and not any((s.root / "vault" / "originals").iterdir()), "SHA errado aceito")
    ok("SHA-256 divergente → recusado, nada guardado")
    s.homolog("vault-store", str(hub), hub_sha)
    original = s.root / "vault" / "originals" / f"{hub_sha}.json"
    check(oct(original.stat().st_mode & 0o777) == "0o400", "original sem modo 0400")
    check(b"sintetico" not in (s.offsite / "vault" / f"{hub_sha}.json.gpg").read_bytes(), "cópia de fora não cifrada")
    ok("guardado: original 0400, cópia cifrada local e fora da máquina, manifesto com SHA, tamanho e horário UTC")
    s.homolog("vault-store", str(hub), hub_sha)
    check(len((s.root / "vault" / "MANIFEST.tsv").read_text().splitlines()) == 1, "manifesto duplicado")
    ok("guardar de novo o mesmo arquivo é idempotente (1 linha no manifesto)")
    check("Cofre OK: 1" in s.homolog("vault-verify"), "vault-verify")
    ok("vault-verify: original, cópia local e cópia fora da máquina conferem")
    original.chmod(0o600)
    original.unlink()
    (s.root / "vault" / "encrypted" / f"{hub_sha}.json.gpg").unlink()
    rc, _ = run_rc(str(HOMOLOG), "vault-verify", env=s.env)
    check(rc != 0, "vault-verify deveria acusar a perda local")
    restored_dir = s.root / "tmp" / "recuperado"
    s.homolog("vault-restore", hub_sha, str(restored_dir))
    check(hashlib.sha256((restored_dir / f"{hub_sha}.json").read_bytes()).hexdigest() == hub_sha, "recuperado")
    ok("perda das cópias locais → vault-verify acusa; vault-restore recupera da cópia de fora com SHA conferido")

    step("12. Envio único autorizado (sem envio real: provedor mock só neste teste)")
    typed = f"{SINGLE_SEND_TO}\n{SINGLE_SEND_TO}\nAUTORIZO UM ENVIO\n"
    out = s.compose("run", "--rm", "-T", "-e", "WA_PROVIDER=mock", "tools", "python", "-m", "scripts.single_send",
                    "authorize", "--template", "hello_world", "--lang", "en_US", "--minutes", "5", stdin=typed)  # fmt: skip
    authorization = out.split("Autorização ")[1].split()[0]
    check(SINGLE_SEND_TO not in s.sql("SELECT value::text FROM system_status WHERE key LIKE 'single_send:%'"), "número no banco")
    ok(f"autorização {authorization} criada com a T11 fechada; o número não fica no banco (só HMAC e final)")
    send = ["python", "-m", "scripts.single_send", "send", "--authorization", authorization, "--template", "hello_world",
            "--lang", "en_US", "--category", "UTILITY"]  # fmt: skip
    # Provedor real (d360 do app.env) com a T11 fechada, como nos serviços do compose: recusa antes de tudo.
    rc, out = run_rc(*s.dc, "run", "--rm", "-T", "tools", *send, env=s.env, stdin=f"{SINGLE_SEND_TO}\n")
    check(rc == 2 and "T11 fechada" in out, f"tools com T11 fechada: {rc} {out[-200:]}")
    rc, out = run_rc(*s.dc, "run", "--rm", "-T", "--no-deps", "-e", "WA_PROVIDER=mock", "-e", "WA_REAL_SEND_ENABLED=true",
                     "worker", *send, env=s.env, stdin="5521987650198\n")  # fmt: skip
    check(rc == 2 and "não é o autorizado" in out, f"outro número: {rc} {out[-200:]}")
    check(s.sql(f"SELECT value->>'state' FROM system_status WHERE key = 'single_send:{authorization}'") == "authorized",
          "outro número gastou a autorização")  # fmt: skip
    ok("sem a T11 aberta no processo → recusado; outro número → recusado sem gastar a autorização")
    rc, out = run_rc(*s.dc, "run", "--rm", "-T", "--no-deps", "-e", "WA_PROVIDER=mock", "-e", "WA_REAL_SEND_ENABLED=true",
                     "worker", *send, env=s.env, stdin=f"{SINGLE_SEND_TO}\n")  # fmt: skip
    check(rc == 0 and "accepted" in out, f"envio autorizado: {rc} {out[-300:]}")
    rc, out = run_rc(*s.dc, "run", "--rm", "-T", "--no-deps", "-e", "WA_PROVIDER=mock", "-e", "WA_REAL_SEND_ENABLED=true",
                     "worker", *send, env=s.env, stdin=f"{SINGLE_SEND_TO}\n")  # fmt: skip
    check(rc == 2 and "já encerrada" in out, f"segundo envio: {rc}")
    ok("número autorizado → 1 envio (mock); repetir com a mesma autorização → recusado")
    check(s.compose("exec", "-T", "worker", "printenv", "WA_REAL_SEND_ENABLED").strip() == "false", "worker em uso abriu a T11")
    ok("o worker em execução seguiu com WA_REAL_SEND_ENABLED=false durante todo o teste")

    step("13. Latência do receptor (entrada local → 200, com commit)")
    for i in range(40):
        code, _, ms = ingress(encode(inbound(f"wamid.HCHECK.LAT.{i}")), auth)
        check(code == 200, "latência: evento recusado")
        latencies.append(ms)
    ordered = sorted(latencies)
    p95 = ordered[int(len(ordered) * 0.95) - 1]
    print(f"     {len(latencies)} eventos: mediana {statistics.median(latencies):.1f} ms · p95 {p95:.1f} ms · máx {max(latencies):.1f} ms")
    check(p95 < 100, f"p95 {p95:.0f} ms acima da meta de 100 ms")
    ok("p95 abaixo da meta de 100 ms (Caddy + API + commit; o ngrok soma a latência da internet)")


def one_recipient_env(s: Stack) -> Path:
    """Cópia do compose.env com UM destinatário só (no tmp do volume da execução)."""
    path = s.root / "tmp" / "compose.um-destinatario.env"
    path.write_text(s.compose_env.read_text())
    path.chmod(0o600)
    s.set_env(path, {"PULSO_VAULT_RECIPIENTS": s.fingerprint})
    return path


def counts(s: Stack, db: str = "pulso") -> str:
    return s.compose("exec", "-T", "postgres", "psql", "-U", "pulso_admin", "-d", db, "-Atc",
                     "SELECT (SELECT count(*) FROM webhook_events) || '/' || (SELECT count(*) FROM webhook_raw_bodies)"
                     " || '/' || (SELECT count(*) FROM messages)").strip()  # fmt: skip


def databases(s: Stack) -> list[str]:
    out = s.compose("exec", "-T", "postgres", "psql", "-U", "pulso_admin", "-d", "postgres", "-Atc",
                    "SELECT datname FROM pg_database WHERE datname LIKE 'pulso%' ORDER BY 1")  # fmt: skip
    return out.split()


def check_restore(s: Stack, dump: Path) -> None:
    step("10b. Restauração real (homolog.sh restore) e pacote de configuração")
    offsite_dump = s.offsite / "backups" / dump.name
    at_backup = counts(s)
    out = s.homolog("restore", str(offsite_dump), "--dry-run")
    check("NÃO foi alterado" in out and "decifrável nesta máquina" in out and counts(s) == at_backup, out[-400:])
    check(databases(s) == ["pulso"], f"o ensaio criou bancos: {databases(s)}")
    ok("restore --dry-run: integridade, 2 chaves, chave privada, destino e restauração em RAM; nada alterado")

    work = s.root / "tmp" / "restore-check"
    work.mkdir()
    bad_copy = work / dump.name
    data = bytearray(offsite_dump.read_bytes())
    data[len(data) // 2] ^= 0xFF
    bad_copy.write_bytes(bytes(data))
    shutil.copy(f"{offsite_dump}.sha256", f"{bad_copy}.sha256")
    rc, out = run_rc(str(HOMOLOG), "restore", str(bad_copy), env=s.env, stdin=f"RESTAURAR {dump.name}\n")
    check(rc != 0 and "SHA-256 não confere" in out, f"dump adulterado: {out[-300:]}")
    one = work / "pulso-um-destinatario.dump.gpg"
    sh("gpg", "--batch", "--yes", "--trust-model", "always", "--recipient", s.fingerprint_arede, "--output", str(one),
       "--encrypt", str(s.root / "config" / "compose.env"), env=s.env)  # fmt: skip
    sh("sh", "-c", f"cd '{work}' && sha256sum '{one.name}' > '{one.name}.sha256'")
    rc, out = run_rc(str(HOMOLOG), "restore", str(one), env=s.env, stdin=f"RESTAURAR {one.name}\n")
    check(rc != 0 and "não abre com a chave de" in out, f"cifrado para uma chave só: {out[-300:]}")
    rc, out = run_rc(str(HOMOLOG), "restore", str(offsite_dump), env=s.env, stdin="sim\n")
    check(rc != 0 and "confirmação não digitada" in out, f"confirmação errada: {out[-300:]}")
    check(databases(s) == ["pulso"] and counts(s) == at_backup, "recusa alterou o banco")
    check(s.compose("ps", "--status", "running", "--services").split().count("api") == 1, "recusa parou a API")
    ok("adulterado (SHA) → recusado; sem a chave de cada pessoa → recusado; confirmação errada → recusado; "
       "banco e API intactos")

    auth = basic("pulso", s.basic_pass)
    code, _, _ = ingress(encode(inbound("wamid.HCHECK.DEPOIS.DO.BACKUP")), auth)
    check(code == 200, f"evento depois do backup: {code}")
    after_backup = counts(s)
    check(after_backup != at_backup, "o evento novo não mudou as contagens")
    out = s.homolog("restore", str(offsite_dump), stdin=f"RESTAURAR {dump.name}\n")
    check("Restauração concluída" in out, out[-500:])
    restored = counts(s)
    check(restored.split("/")[:2] == at_backup.split("/")[:2], f"restaurado {restored}, backup {at_backup}")
    previous = [name for name in databases(s) if name.startswith("pulso_prev_")]
    check(len(previous) == 1 and "pulso_restore_" not in " ".join(databases(s)), f"bancos: {databases(s)}")
    check(s.sql("SELECT count(*) FROM webhook_events WHERE payload::text LIKE '%HCHECK.DEPOIS.DO.BACKUP%'") == "0",
          "evento posterior ao backup continua no banco restaurado")  # fmt: skip
    pre = sorted((s.root / "backups").glob("pulso-*.dump.gpg"))
    check(len(pre) >= 2, "o restore não fez o backup do estado anterior")
    ok(f"restore: backup prévio, api e worker parados, banco novo validado e trocado; eventos/bytes {restored} "
       f"= backup; o anterior ({after_backup}) preservado como {previous[0]}")
    check("(head)" in s.compose("run", "--rm", "migrate", "current"), "fora do head depois do restore")
    code, _, _ = ingress(b"{}")
    check(code == 401, f"entrada depois do restore: {code}")
    code, _, _ = ingress(encode(inbound("wamid.HCHECK.DEPOIS.DO.RESTORE")), auth)
    check(code == 200, f"webhook depois do restore: {code}")
    wait_until(lambda: s.sql("SELECT count(*) FROM webhook_events WHERE processed_at IS NOT NULL"
                             " AND payload::text LIKE '%HCHECK.DEPOIS.DO.RESTORE%'") == "1",
               "worker processar o evento recebido depois do restore")  # fmt: skip
    ok("depois do restore: head, entrada 401 sem credencial, webhook aceito e processado pelo worker")
    rc, out = run_rc(str(HOMOLOG), "restore-drop-previous", "pulso", env=s.env, stdin="APAGAR pulso\n")
    check(rc != 0 and "só apaga bancos" in out and "pulso" in databases(s), "drop-previous aceitou o banco em uso")
    s.homolog("restore-drop-previous", previous[0], stdin=f"APAGAR {previous[0]}\n")
    check(databases(s) == ["pulso"], f"bancos: {databases(s)}")
    ok("restore-drop-previous: recusa o banco em uso; apaga o anterior com confirmação")

    bundle = offsite_dump.with_name(dump.name.replace(".dump.gpg", ".config.tar.gpg"))
    dest = s.root / "tmp" / "config-recuperada"
    out = s.homolog("config-restore", str(bundle), str(dest))
    for name in ("compose.env", "app.env"):
        restored_file = dest / "config" / name
        check(hashlib.sha256(restored_file.read_bytes()).hexdigest() == hashlib.sha256(
            (s.root / "config" / name).read_bytes()).hexdigest(), f"{name} recuperado difere")  # fmt: skip
        check(oct(restored_file.stat().st_mode & 0o777) == "0o600", f"{name} sem modo 0600")
    check(f"dump={dump.name}" in out, out)
    rc, out = run_rc(str(HOMOLOG), "config-restore", str(bundle), str(dest), env=s.env)
    check(rc != 0 and "já existe" in out, "config-restore sobrescreveu um diretório existente")
    outside = s.work / "fora-do-volume"
    rc, out = run_rc(str(HOMOLOG), "config-restore", str(bundle), str(outside), env=s.env)
    check(rc != 0 and "não está no volume cifrado" in out and not outside.exists(), f"destino fora: {out[-200:]}")
    rc, out = run_rc(str(HOMOLOG), "vault-restore", "0" * 64, str(outside), env=s.env)
    check(rc != 0 and "não está no volume cifrado" in out, f"vault-restore fora: {out[-200:]}")
    ok("config-restore: arquivos idênticos em 0600 num diretório novo; recusa diretório existente e destino fora do "
       "volume (o vault-restore também)")


if __name__ == "__main__":
    sys.exit(main())
