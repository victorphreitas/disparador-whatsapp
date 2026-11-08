#!/usr/bin/env bash
# Smoke local da pilha de produção (M7.1). Sobe o docker-compose.prod.yml de verdade, isolado:
# projeto, imagens, volumes, redes e segredos próprios desta execução, apagados no fim (KEEP=1 mantém).
# WA_PROVIDER=mock, APP_ENV=production, TLS da CA interna do Caddy, portas só em 127.0.0.1.
# Nenhuma chamada externa além do pull das imagens base fixadas por digest; nenhum .env real é lido.
#
# Uso: make prod-smoke   (ou infra/prod/smoke_local.sh)
# Variáveis: SMOKE_HTTP_PORT (18080), SMOKE_HTTPS_PORT (18443), KEEP=1.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
cd "$ROOT"

hex() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }

RUN_ID=$(hex 4)
PROJECT="pulso-smoke-${RUN_ID}"
TAG="smoke-${RUN_ID}"
PREV_TAG="smoke-${RUN_ID}-anterior"
HTTP_PORT=${SMOKE_HTTP_PORT:-18080}
HTTPS_PORT=${SMOKE_HTTPS_PORT:-18443}
APP_HOST=app.localhost
API_HOST=api.localhost
APP_URL="https://${APP_HOST}:${HTTPS_PORT}"
API_URL="https://${API_HOST}:${HTTPS_PORT}"
NET=$((RANDOM % 200 + 20))
WORK=$(mktemp -d "${TMPDIR:-/tmp}/pulso-smoke.XXXXXX")
APP_PASS=$(hex 32)
ADMIN_PASS=$(hex 16)
PASSED=0

DC=(docker compose -p "$PROJECT" -f docker-compose.prod.yml --env-file "$WORK/compose.env")

step() { printf '\n== %s\n' "$*"; }
ok() { PASSED=$((PASSED + 1)); printf '  OK  %s\n' "$*"; }
fail() { printf '  FALHOU  %s\n' "$*" >&2; exit 1; }

cleanup() {
  local code=$?
  if [[ "${KEEP:-}" == "1" ]]; then
    printf '\nKEEP=1: projeto %s mantido (dados em %s).\n' "$PROJECT" "$WORK"
    return
  fi
  "${DC[@]}" --profile release --profile tools down -v --remove-orphans --timeout 30 >/dev/null 2>&1 || true
  docker image rm "pulso-backend:${TAG}" "pulso-web:${TAG}" "pulso-backend:${PREV_TAG}" "pulso-web:${PREV_TAG}" \
    >/dev/null 2>&1 || true
  rm -rf "$WORK"
  if [[ $code -eq 0 ]]; then
    printf '\nSmoke OK: %d verificações. Projeto, volumes, redes e imagens da execução apagados.\n' "$PASSED"
  else
    printf '\nSmoke FALHOU (saída %d). Projeto, volumes, redes e imagens da execução apagados.\n' "$code" >&2
  fi
}
trap cleanup EXIT

for port in "$HTTP_PORT" "$HTTPS_PORT"; do
  if (exec 3<>"/dev/tcp/127.0.0.1/${port}") 2>/dev/null; then
    fail "porta ${port} em uso no host; defina SMOKE_HTTP_PORT/SMOKE_HTTPS_PORT"
  fi
done

cat >"$WORK/compose.env" <<EOF
PULSO_IMAGE_TAG=${TAG}
PULSO_APP_ENV_FILE=${WORK}/app.env
PULSO_APP_HOST=${APP_HOST}
PULSO_API_HOST=${API_HOST}
PULSO_API_ORIGIN=${API_URL}
PULSO_TLS=internal
PULSO_BIND_ADDR=127.0.0.1
PULSO_HTTP_PORT=${HTTP_PORT}
PULSO_HTTPS_PORT=${HTTPS_PORT}
PULSO_EDGE_SUBNET=172.31.${NET}.0/24
PULSO_BACKEND_SUBNET=172.31.$((NET + 1)).0/24
POSTGRES_DB=pulso
POSTGRES_PASSWORD=$(hex 32)
PULSO_OWNER_PASSWORD=$(hex 32)
PULSO_APP_PASSWORD=${APP_PASS}
PG_SHARED_BUFFERS=256MB
PG_EFFECTIVE_CACHE_SIZE=1GB
PG_MEM_LIMIT=1g
PG_CPUS=2
TOOLS_MEM_LIMIT=1g
EOF
# WA_REAL_SEND_ENABLED=true de propósito: o compose precisa vencer o env_file (a trava fica fechada).
cat >"$WORK/app.env" <<EOF
APP_NAME=pulso-smoke
APP_BASE_URL=${API_URL}
FRONTEND_ORIGIN=${APP_URL}
JWT_SECRET=$(hex 32)
ADMIN_EMAIL=smoke@example.com
ADMIN_PASSWORD=${ADMIN_PASS}
ADMIN_NAME=Smoke
WA_PROVIDER=mock
WA_REAL_SEND_ENABLED=true
WEBHOOK_BASIC_USER=pulso
WEBHOOK_BASIC_PASS=$(hex 32)
EVENT_PROCESSOR_ENABLED=false
MOCK_EMIT_WEBHOOKS=false
EOF
chmod 0600 "$WORK/compose.env" "$WORK/app.env"

cid() { "${DC[@]}" ps -a -q "$1"; }
inspect() { docker inspect --format "$2" "$(cid "$1")"; }
json() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }
CURL=(curl -sS --max-time 15 --cacert "$WORK/ca.crt"
  --resolve "${APP_HOST}:${HTTPS_PORT}:127.0.0.1" --resolve "${API_HOST}:${HTTPS_PORT}:127.0.0.1"
  --resolve "${APP_HOST}:${HTTP_PORT}:127.0.0.1")

step "1. Configuração e build (tag ${TAG})"
"${DC[@]}" config --quiet && ok "docker-compose.prod.yml válido"
started=$(date +%s)
"${DC[@]}" build --quiet && ok "imagens pulso-backend:${TAG} e pulso-web:${TAG} construídas ($(($(date +%s) - started)) s)"

step "2. Banco privado e etapa de migração"
"${DC[@]}" up -d --no-build --wait postgres >/dev/null 2>&1 && ok "postgres saudável"
set +e
"${DC[@]}" run --rm --no-deps api true >"$WORK/guard.log" 2>&1
guard=$?
set -e
[[ $guard -eq 3 ]] || fail "API iniciou sem migração (saída ${guard}): $(tail -3 "$WORK/guard.log")"
ok "API recusa iniciar sem migração (schema_guard, saída 3)"
"${DC[@]}" run --rm migrate >/dev/null 2>&1 && ok "migração única (alembic upgrade head) como pulso_owner"
current=$("${DC[@]}" run --rm migrate current 2>/dev/null | tail -1)
[[ "$current" == *"(head)"* ]] || fail "banco fora do head: ${current}"
ok "banco no head: ${current}"

roles=$("${DC[@]}" exec -T postgres psql -U pulso_admin -d pulso -Atc \
  "SELECT string_agg(rolname || '=' || rolsuper::text, ',' ORDER BY rolname) FROM pg_roles WHERE rolname IN ('pulso_app','pulso_owner')")
[[ "$roles" == "pulso_app=false,pulso_owner=false" ]] || fail "papéis inesperados: ${roles}"
ok "pulso_app e pulso_owner sem superusuário"
set +e
ddl=$("${DC[@]}" exec -T -e PGPASSWORD="$APP_PASS" postgres \
  psql -h 127.0.0.1 -U pulso_app -d pulso -v ON_ERROR_STOP=1 -c 'CREATE TABLE smoke_ddl (id int)' 2>&1)
ddl_code=$?
set -e
[[ $ddl_code -ne 0 && "$ddl" == *"permission denied"* ]] || fail "pulso_app conseguiu DDL: ${ddl}"
ok "pulso_app não faz DDL (permission denied)"
rows=$("${DC[@]}" exec -T -e PGPASSWORD="$APP_PASS" postgres \
  psql -h 127.0.0.1 -U pulso_app -d pulso -Atc 'SELECT count(*) FROM alembic_version')
[[ "$rows" == "1" ]] || fail "pulso_app não lê as tabelas migradas"
ok "pulso_app lê as tabelas criadas pela migração (privilégios padrão)"

step "3. Serviços supervisionados"
"${DC[@]}" up -d --no-build --wait --wait-timeout 180 >/dev/null 2>&1 || {
  "${DC[@]}" ps
  fail "serviços não ficaram saudáveis"
}
for svc in postgres api worker web; do
  [[ "$(inspect "$svc" '{{.State.Health.Status}}')" == "healthy" ]] || fail "${svc} não está healthy"
  [[ "$(inspect "$svc" '{{.HostConfig.RestartPolicy.Name}}')" == "unless-stopped" ]] || fail "${svc} sem restart"
  [[ "$(inspect "$svc" '{{.HostConfig.Memory}}')" != "0" ]] || fail "${svc} sem limite de memória"
  [[ "$(inspect "$svc" '{{index .HostConfig.LogConfig.Config "max-size"}}')" == "20m" ]] || fail "${svc} sem rotação"
done
ok "postgres, api, worker e web: healthy, unless-stopped, com limite de memória e rotação de log"
for svc in postgres api worker; do
  bindings=$(inspect "$svc" '{{json .HostConfig.PortBindings}}')
  [[ "$bindings" == "{}" || "$bindings" == "null" ]] || fail "${svc} publica porta: ${bindings}"
done
ok "postgres, api e worker sem porta publicada no host"
web_ports=$(inspect web '{{json .HostConfig.PortBindings}}')
[[ "$web_ports" == *"127.0.0.1"*"${HTTPS_PORT}"* ]] || fail "web sem 443 publicado: ${web_ports}"
ok "só o web publica portas (${HTTP_PORT}/${HTTPS_PORT} em 127.0.0.1)"
[[ "$(inspect postgres '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}')" == "${PROJECT}_backend " ]] ||
  fail "postgres fora da rede interna"
[[ "$(docker network inspect "${PROJECT}_backend" --format '{{.Internal}}')" == "true" ]] || fail "rede backend com saída"
ok "postgres só na rede backend (internal: sem saída para a internet)"

step "4. Endurecimento dos contêineres"
[[ "$("${DC[@]}" exec -T api id -u)" == "10001" ]] || fail "api roda como root"
[[ "$("${DC[@]}" exec -T worker id -u)" == "10001" ]] || fail "worker roda como root"
[[ "$("${DC[@]}" exec -T web id -u)" == "10002" ]] || fail "web roda como root"
ok "api/worker (uid 10001) e web (uid 10002) sem root"
if "${DC[@]}" exec -T api sh -c 'touch /app/escrita' 2>/dev/null; then fail "sistema de arquivos da api gravável"; fi
ok "sistema de arquivos da api só de leitura"
for svc in api worker; do
  env_real=$("${DC[@]}" exec -T "$svc" printenv WA_REAL_SEND_ENABLED)
  [[ "$env_real" == "false" ]] || fail "${svc}: WA_REAL_SEND_ENABLED=${env_real}"
done
ok "WA_REAL_SEND_ENABLED=false na api e no worker, mesmo com true no env_file"

step "5. HTTPS, React e reverse proxy"
"${DC[@]}" exec -T web cat /data/caddy/pki/authorities/local/root.crt >"$WORK/ca.crt"
health=$("${CURL[@]}" "${API_URL}/health")
[[ "$(json "d['status'], d['env'], d['provider'], d['db']" <<<"$health")" == "ok production mock ok" ]] ||
  fail "/health inesperado: ${health}"
ok "GET ${API_URL}/health → ok, production, mock, banco ok (TLS verificado pela CA interna)"
"${CURL[@]}" -D "$WORK/app.headers" -o "$WORK/index.html" "${APP_URL}/"
grep -q 'id="root"' "$WORK/index.html" || fail "index.html sem o React"
grep -qi "^content-security-policy:.*connect-src 'self' ${API_URL}" "$WORK/app.headers" || fail "CSP ausente"
grep -qi '^strict-transport-security:' "$WORK/app.headers" || fail "HSTS ausente"
if grep -qi '^server:' "$WORK/app.headers"; then fail "cabeçalho Server exposto"; fi
ok "React servido por HTTPS com CSP, HSTS e sem cabeçalho Server"
[[ "$("${CURL[@]}" "${APP_URL}/campanhas/qualquer-rota")" == *'id="root"'* ]] || fail "rota da SPA sem fallback"
ok "rota interna da SPA volta para o index.html"
asset=$(grep -o '/assets/[^"]*\.js' "$WORK/index.html" | head -1)
"${CURL[@]}" -D - -o /dev/null "${APP_URL}${asset}" | grep -qi '^cache-control:.*immutable' ||
  fail "asset sem cache imutável"
ok "assets com cache imutável (${asset})"
for path in /docs /openapi.json; do
  code=$("${CURL[@]}" -o /dev/null -w '%{http_code}' "${API_URL}${path}")
  [[ "$code" == "404" ]] || fail "${path} exposto (${code})"
done
ok "/docs e /openapi.json não ficam públicos (404)"
code=$("${CURL[@]}" -o /dev/null -w '%{http_code}' "http://${APP_HOST}:${HTTP_PORT}/")
[[ "$code" == 30* ]] || fail "HTTP sem redirecionamento (${code})"
ok "HTTP redireciona para HTTPS (${code})"
code=$("${CURL[@]}" -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
  --data '{"object":"whatsapp_business_account","entry":[]}' "${API_URL}/webhooks/whatsapp")
[[ "$code" != "200" ]] || fail "webhook aceitou evento sem perfil de produção"
ok "webhook recusa evento com mock em produção (perfil disabled, HTTP ${code})"
code=$("${CURL[@]}" -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
  --data-binary @<(head -c 11000000 /dev/zero | tr '\0' 'a') "${API_URL}/auth/token")
[[ "$code" == "413" ]] || fail "corpo acima de 10MB não foi barrado (${code})"
ok "Caddy barra corpo acima de PULSO_MAX_BODY (413)"

step "6. Admin, login pelo proxy e estado do sistema"
"${DC[@]}" run --rm tools python -m scripts.create_admin >/dev/null 2>&1 && ok "admin criado pela ferramenta (tools)"
token=$("${CURL[@]}" -X POST --data-urlencode "username=smoke@example.com" --data-urlencode "password=${ADMIN_PASS}" \
  "${API_URL}/auth/token" | json "d['access_token']")
ok "login por HTTPS através do Caddy"
status=$("${CURL[@]}" -H "Authorization: Bearer ${token}" "${API_URL}/system/status")
check=$(json "d['workers']['active'], d['real_send']['api_config']['enabled'], \
  all(w['real_send']['enabled'] is False for w in d['workers']['items'])" <<<"$status")
[[ "$check" == "1 False True" ]] || fail "/system/status inesperado: ${check}"
ok "/system/status: 1 worker ativo; trava T11 fechada na API e no worker"
caddy_ip=$(inspect web "{{(index .NetworkSettings.Networks \"${PROJECT}_edge\").IPAddress}}")
login_ip=$("${DC[@]}" exec -T postgres psql -U pulso_admin -d pulso -Atc \
  "SELECT data->>'ip' FROM audit_logs WHERE action = 'auth.login' ORDER BY id DESC LIMIT 1")
[[ -n "$login_ip" && "$login_ip" != "$caddy_ip" ]] || fail "IP do login é o do Caddy (${login_ip})"
ok "IP do cliente vem do X-Forwarded-For confiável (${login_ip}, não o do Caddy ${caddy_ip})"

step "7. Reinício supervisionado do worker"
before=$(inspect worker '{{.RestartCount}}')
"${DC[@]}" exec -T worker python -c "import os, signal; os.kill(1, signal.SIGTERM)"
for _ in $(seq 1 60); do
  sleep 2
  [[ "$(inspect worker '{{.RestartCount}}')" -gt "$before" && \
     "$(inspect worker '{{.State.Health.Status}}')" == "healthy" ]] && break
done
[[ "$(inspect worker '{{.RestartCount}}')" -gt "$before" ]] || fail "worker não reiniciou"
[[ "$(inspect worker '{{.State.Health.Status}}')" == "healthy" ]] || fail "worker não voltou a healthy"
"${DC[@]}" logs worker 2>/dev/null | grep -q '"worker_stopped"' || fail "worker não parou de forma limpa"
ok "SIGTERM: worker para de forma limpa, reinicia sozinho e volta a healthy"

step "8. Rollback por tag (nunca reconstrói)"
# Simula a versão anterior já construída no servidor: mesma imagem, outra tag (a regra do rollback é só a tag).
docker tag "pulso-backend:${TAG}" "pulso-backend:${PREV_TAG}"
docker tag "pulso-web:${TAG}" "pulso-web:${PREV_TAG}"
set +e
PULSO_IMAGE_TAG="smoke-${RUN_ID}-inexistente" "${DC[@]}" up -d --no-build --wait --wait-timeout 60 \
  >"$WORK/missing.log" 2>&1
missing=$?
set -e
[[ $missing -ne 0 ]] || fail "up com tag inexistente não falhou"
grep -q "No such image" "$WORK/missing.log" || fail "tag inexistente sem erro de imagem: $(tail -2 "$WORK/missing.log")"
for svc in api worker web; do
  [[ "$(inspect "$svc" '{{.Config.Image}}')" == *":${TAG}" ]] || fail "${svc} trocou de imagem com tag inexistente"
  [[ "$(inspect "$svc" '{{.State.Running}}')" == "true" ]] || fail "${svc} parou com tag inexistente"
done
ok "tag inexistente: o up falha (No such image), sem build, e api/worker/web seguem na versão em uso"
PULSO_IMAGE_TAG="$PREV_TAG" "${DC[@]}" up -d --no-build --wait --wait-timeout 180 >"$WORK/rollback.log" 2>&1 || {
  tail -20 "$WORK/rollback.log"
  fail "rollback para ${PREV_TAG} não ficou saudável"
}
if grep -qi "building\|built" "$WORK/rollback.log"; then fail "rollback reconstruiu imagem"; fi
for svc in api worker web; do
  [[ "$(inspect "$svc" '{{.Config.Image}}')" == *":${PREV_TAG}" ]] || fail "${svc} fora da tag do rollback"
  [[ "$(inspect "$svc" '{{.State.Health.Status}}')" == "healthy" ]] || fail "${svc} não está healthy após o rollback"
done
health=$("${CURL[@]}" "${API_URL}/health")
[[ "$(json "d['status'], d['db']" <<<"$health")" == "ok ok" ]] || fail "/health após o rollback: ${health}"
ok "rollback: api, worker e web recriados com a tag ${PREV_TAG}, sem build, healthy e /health ok"
