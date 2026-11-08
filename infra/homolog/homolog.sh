#!/usr/bin/env bash
# Operação da HOMOLOGAÇÃO LOCAL do Pulso (máquina do Victor). Procedimento: docs/HOMOLOGACAO_LOCAL.md.
#
# Pilha = docker-compose.prod.yml + infra/homolog/docker-compose.homolog.yml (mesmas imagens da produção).
# Config em $PULSO_HOMOLOG_ROOT/config (volume cifrado). Nada aqui chama a 360dialog ou a Meta.
#
# Uso: infra/homolog/homolog.sh <comando> [argumentos]      (ou make homolog-<comando>)
#   init                       cria a estrutura no volume cifrado e os arquivos de config com segredos novos
#   preflight                  confere disco cifrado, espaço, portas, atualizações automáticas, energia, config
#   build                      constrói as imagens com a tag do commit (recusa árvore com alterações)
#   migrate                    etapa única de migração (exige backup recente se o banco já tiver dados)
#   up | down | ps | logs [s]  sobe (sem build), para (nunca apaga volumes), estado, logs
#   admin                      cria/atualiza o admin a partir de ADMIN_* do app.env
#   ca                         exporta o certificado raiz da CA interna do Caddy (para confiar no navegador)
#   status                     resumo: saúde, heartbeat, último webhook, fila de eventos, disco
#   watch [segundos]           vigia contínua com alerta na área de trabalho (padrão 60 s)
#   backup                     pg_dump cifrado (GPG) + cópia fora da máquina + SHA-256
#   restore-check <arquivo>    restaura um backup cifrado num Postgres descartável em RAM e compara contagens
#   vault-store <arq> <sha>    guarda o JSON original do Hub: confere SHA, cifra, copia para fora e verifica
#   vault-verify               confere todas as cópias do cofre (local e fora da máquina) contra o manifesto
#   vault-restore <sha> <dir>  recupera um original a partir da cópia fora da máquina e confere o SHA
#   ngrok                      abre o túnel no domínio fixo, só para a entrada do webhook (exige autorização)
#   single-send-authorize ...  autoriza UM envio (T11 fechada; nada é enviado). Ex.: --template T --lang pt_BR
#   single-send ...            faz o envio autorizado: abre a T11 SÓ num contêiner descartável deste comando
#   single-send-show | single-send-revoke --authorization ID
#
# Variáveis: PULSO_HOMOLOG_ENV (padrão /mnt/pulso-homolog/config/compose.env).
# Só para a validação sintética: PULSO_HOMOLOG_ALLOW_UNENCRYPTED=1 (aceito apenas com WA_PROVIDER=mock ou com
# PULSO_HOMOLOG_SYNTHETIC=1) e PULSO_HOMOLOG_SYNTHETIC=1 (acrescenta infra/homolog/synthetic.override.yml).
set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
ENV_FILE=${PULSO_HOMOLOG_ENV:-/mnt/pulso-homolog/config/compose.env}
PG_IMAGE=postgres:16-alpine@sha256:aa6cb33cf4c19c765cefcf48d96176258800870a9a1e930ad126200f9d825139
MIN_FREE_GB=${PULSO_HOMOLOG_MIN_FREE_GB:-20}
BACKUP_MAX_AGE_MIN=${PULSO_HOMOLOG_BACKUP_MAX_AGE_MIN:-60}

say() { printf '%s\n' "$*"; }
ok() { printf '  OK      %s\n' "$*"; }
warn() { printf '  AVISO   %s\n' "$*"; }
bad() { printf '  FALHA   %s\n' "$*"; FAILURES=$((FAILURES + 1)); }
die() { printf 'ERRO: %s\n' "$*" >&2; exit 1; }
FAILURES=0

# Lê KEY=valor de um arquivo .env sem executá-lo (nunca `source`): valor até o primeiro espaço.
envval() { sed -n "s/^$2=\([^[:space:]]*\).*/\1/p" "$1" | tail -1; }
need_env() { [[ -f "$ENV_FILE" ]] || die "config ausente: $ENV_FILE (rode: homolog.sh init)"; }

load() {
  need_env
  ROOT=$(envval "$ENV_FILE" PULSO_HOMOLOG_ROOT)
  APP_ENV_FILE=$(envval "$ENV_FILE" PULSO_APP_ENV_FILE)
  OFFSITE=$(envval "$ENV_FILE" PULSO_OFFSITE_DIR)
  RECIPIENTS=$(envval "$ENV_FILE" PULSO_VAULT_RECIPIENTS)
  NGROK_URL=$(envval "$ENV_FILE" PULSO_NGROK_URL)
  INGRESS_PORT=$(envval "$ENV_FILE" PULSO_INGRESS_PORT)
  HTTPS_PORT=$(envval "$ENV_FILE" PULSO_HTTPS_PORT)
  HTTP_PORT=$(envval "$ENV_FILE" PULSO_HTTP_PORT)
  [[ -n "$ROOT" && -n "$APP_ENV_FILE" ]] || die "PULSO_HOMOLOG_ROOT e PULSO_APP_ENV_FILE são obrigatórios em $ENV_FILE"
  DC=(docker compose -f "$REPO/docker-compose.prod.yml" -f "$REPO/infra/homolog/docker-compose.homolog.yml")
  if [[ "${PULSO_HOMOLOG_SYNTHETIC:-}" == "1" ]]; then
    DC+=(-f "$REPO/infra/homolog/synthetic.override.yml")
  fi
  DC+=(--env-file "$ENV_FILE")
}

psql_admin() { "${DC[@]}" exec -T postgres psql -U pulso_admin -d "$(envval "$ENV_FILE" POSTGRES_DB)" -v ON_ERROR_STOP=1 -Atc "$1"; }

# Diretório num dispositivo dm-crypt (LUKS)? Segue a pilha de dispositivos até achar TYPE=crypt.
is_encrypted() {
  local source
  source=$(findmnt -no SOURCE --target "$1" 2>/dev/null) || return 1
  [[ "$source" == /dev/* ]] || return 1
  lsblk -no TYPE -s "$source" 2>/dev/null | grep -qx crypt
}

encryption_gate() {
  local provider synthetic=${PULSO_HOMOLOG_SYNTHETIC:-}
  provider=$(envval "$APP_ENV_FILE" WA_PROVIDER)
  if is_encrypted "$ROOT"; then
    ok "$ROOT está num volume cifrado (dm-crypt)"
  elif [[ "${PULSO_HOMOLOG_ALLOW_UNENCRYPTED:-}" == "1" && ("$provider" == "mock" || "$synthetic" == "1") ]]; then
    warn "$ROOT SEM criptografia (permitido só com WA_PROVIDER=mock ou na validação sintética)"
  else
    bad "$ROOT não está num volume cifrado: nenhum dado real pode chegar aqui (docs/HOMOLOGACAO_LOCAL.md §2)"
  fi
}

gpg_recipients() {
  local args=() r
  [[ -n "$RECIPIENTS" ]] || die "PULSO_VAULT_RECIPIENTS vazio: defina os fingerprints GPG de Victor e Arede"
  for r in ${RECIPIENTS//,/ }; do
    gpg --batch --list-keys "$r" >/dev/null 2>&1 || die "chave pública GPG ausente no chaveiro: $r"
    args+=(--recipient "$r")
  done
  printf '%s\n' "${args[@]}"
}

encrypt_to() { # encrypt_to <saída> (lê stdin)
  local -a rec
  mapfile -t rec < <(gpg_recipients)
  gpg --batch --yes --quiet --trust-model always "${rec[@]}" --output "$1" --encrypt
}

offsite_ready() {
  [[ -n "$OFFSITE" ]] || die "PULSO_OFFSITE_DIR vazio: defina o destino fora da máquina (disco externo ou pasta sincronizada)"
  [[ -d "$OFFSITE" && -w "$OFFSITE" ]] || die "destino fora da máquina indisponível: $OFFSITE (montado?)"
}

sha_of() { sha256sum "$1" | cut -d' ' -f1; }
utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# ---------------------------------------------------------------- comandos

cmd_init() {
  local root=${PULSO_HOMOLOG_ROOT:-/mnt/pulso-homolog} cfg
  [[ -d "$root" ]] || die "$root não existe: monte o volume cifrado antes (docs/HOMOLOGACAO_LOCAL.md §2)"
  cfg="$root/config"
  [[ ! -e "$cfg/compose.env" && ! -e "$cfg/app.env" ]] || die "config já existe em $cfg: nada foi alterado"
  umask 077
  mkdir -p "$cfg" "$root/pgdata" "$root/vault/incoming" "$root/vault/originals" "$root/vault/encrypted" \
    "$root/backups" "$root/logs" "$root/tmp"
  chmod 0700 "$root" "$cfg" "$root/vault" "$root/backups" "$root/logs" "$root/tmp"
  hex() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }
  sed -e "s|/mnt/pulso-homolog|$root|g" \
    -e "s|^POSTGRES_PASSWORD=|POSTGRES_PASSWORD=$(hex 32)|" \
    -e "s|^PULSO_OWNER_PASSWORD=|PULSO_OWNER_PASSWORD=$(hex 32)|" \
    -e "s|^PULSO_APP_PASSWORD=|PULSO_APP_PASSWORD=$(hex 32)|" \
    "$REPO/infra/homolog/compose.env.example" >"$cfg/compose.env"
  sed -e "s|^JWT_SECRET=.*|JWT_SECRET=$(hex 32)|" \
    -e "s|^WEBHOOK_BASIC_PASS=.*|WEBHOOK_BASIC_PASS=$(hex 32)|" \
    -e "s|^ADMIN_PASSWORD=.*|ADMIN_PASSWORD=$(hex 12)|" \
    "$REPO/infra/homolog/app.env.example" >"$cfg/app.env"
  chmod 0600 "$cfg/compose.env" "$cfg/app.env"
  say "Criado em $cfg (modo 0600): compose.env e app.env com segredos novos."
  say "Falta preencher à mão: PULSO_OFFSITE_DIR, PULSO_VAULT_RECIPIENTS, PULSO_NGROK_URL (compose.env)"
  say "e WEBHOOK_PUBLIC_URL (app.env). A senha do admin está em ADMIN_PASSWORD (app.env)."
}

cmd_preflight() {
  load
  local port free_gb docker_root holds auto compose_v
  say "== Pré-verificação da homologação ($ENV_FILE)"
  [[ "$(stat -c %a "$ENV_FILE")" == "600" && "$(stat -c %a "$APP_ENV_FILE")" == "600" ]] &&
    ok "arquivos de config com modo 0600" || bad "compose.env/app.env precisam de modo 0600"
  encryption_gate
  for dir in "$ROOT" "$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || echo /)"; do
    free_gb=$(df -BG --output=avail "$dir" | tail -1 | tr -dc 0-9)
    if ((free_gb >= MIN_FREE_GB)); then ok "espaço livre em $dir: ${free_gb} GB"; else
      bad "espaço livre em $dir: ${free_gb} GB (mínimo ${MIN_FREE_GB} GB)"; fi
  done
  compose_v=$(docker compose version --short 2>/dev/null || echo 0)
  if printf '2.24.0\n%s\n' "${compose_v#v}" | sort -V -C; then ok "Docker Compose ${compose_v}"; else
    bad "Docker Compose ${compose_v} (mínimo 2.24)"; fi
  if ! "${DC[@]}" ps -q 2>/dev/null | grep -q .; then
    for port in "$HTTP_PORT" "$HTTPS_PORT" "$INGRESS_PORT"; do
      if (exec 3<>"/dev/tcp/127.0.0.1/${port}") 2>/dev/null; then bad "porta ${port} já em uso"; else ok "porta ${port} livre"; fi
    done
  fi
  [[ "$(envval "$ENV_FILE" PULSO_BIND_ADDR)" == "127.0.0.1" ]] && ok "portas só no loopback (127.0.0.1)" ||
    bad "PULSO_BIND_ADDR precisa ser 127.0.0.1"
  holds=$(apt-mark showhold 2>/dev/null | tr '\n' ' ')
  if [[ "$holds" == *docker-ce* && "$holds" == *containerd.io* ]]; then
    ok "pacotes do Docker congelados (apt-mark hold)"
  else
    bad "docker-ce/containerd.io sem apt-mark hold: uma atualização reinicia o Docker e derruba o receptor (incidente 07/11 14:00)"
  fi
  auto=$(sed -n 's/.*Unattended-Upgrade "\([0-9]*\)".*/\1/p' /etc/apt/apt.conf.d/20auto-upgrades 2>/dev/null || true)
  [[ "${auto:-0}" == "0" ]] && ok "unattended-upgrades desligado" ||
    warn "unattended-upgrades ligado: desligue durante a janela (o hold acima protege o Docker)"
  if command -v gsettings >/dev/null; then
    [[ "$(gsettings get org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type 2>/dev/null)" == "'nothing'" ]] &&
      ok "suspensão automática na tomada desligada" || bad "suspensão automática ligada na tomada"
  fi
  if command -v on_ac_power >/dev/null && ! on_ac_power; then bad "máquina na bateria"; else ok "energia (tomada ou não verificável)"; fi
  if git -C "$REPO" diff --quiet HEAD 2>/dev/null && [[ -z "$(git -C "$REPO" status --porcelain)" ]]; then
    ok "árvore do git limpa (a versão homologada é um commit)"
  else
    warn "árvore do git com alterações: commit antes do build da homologação"
  fi
  [[ -n "$(envval "$ENV_FILE" PULSO_IMAGE_TAG)" ]] && ok "PULSO_IMAGE_TAG definido" || bad "PULSO_IMAGE_TAG vazio (homolog.sh build)"
  [[ -n "$RECIPIENTS" ]] && ok "destinatários GPG definidos" || bad "PULSO_VAULT_RECIPIENTS vazio"
  [[ -n "$OFFSITE" && -d "$OFFSITE" && -w "$OFFSITE" ]] && ok "destino fora da máquina acessível" ||
    bad "PULSO_OFFSITE_DIR vazio ou indisponível"
  [[ "$NGROK_URL" == https://* ]] && ok "domínio fixo do ngrok definido" || warn "PULSO_NGROK_URL vazio (só necessário no pré-T0)"
  [[ "$(envval "$APP_ENV_FILE" WA_REAL_SEND_ENABLED)" != "true" ]] && ok "WA_REAL_SEND_ENABLED não é true no app.env (o compose fixa false)" ||
    bad "WA_REAL_SEND_ENABLED=true no app.env: remova (T11)"
  say "  INFO    WA_PROVIDER=$(envval "$APP_ENV_FILE" WA_PROVIDER) · D360_DIRECT_WEBHOOK_CONFIRMED=$(envval "$APP_ENV_FILE" D360_DIRECT_WEBHOOK_CONFIRMED) · EVENT_PROCESSOR_ENABLED=$(envval "$APP_ENV_FILE" EVENT_PROCESSOR_ENABLED)"
  if ((FAILURES > 0)); then say "Pré-verificação: ${FAILURES} falha(s)."; return 1; fi
  say "Pré-verificação OK."
}

strict_preflight() {
  if [[ "${PULSO_HOMOLOG_SKIP_PREFLIGHT:-}" == "1" ]]; then
    load
    FAILURES=0
    encryption_gate # o gate de criptografia nunca é pulado
    ((FAILURES == 0)) || die "volume sem criptografia"
    return
  fi
  cmd_preflight >&2 || die "pré-verificação falhou: nada foi iniciado"
}

cmd_build() {
  load
  [[ -z "$(git -C "$REPO" status --porcelain)" ]] || die "árvore com alterações não commitadas: commit antes do build"
  local tag
  tag=$(git -C "$REPO" rev-parse --short=12 HEAD)
  PULSO_IMAGE_TAG="$tag" "${DC[@]}" build
  sed -i "s|^PULSO_IMAGE_TAG=[^[:space:]]*|PULSO_IMAGE_TAG=${tag}|" "$ENV_FILE"
  say "Imagens pulso-backend:${tag} e pulso-web:${tag} construídas; PULSO_IMAGE_TAG gravado em $ENV_FILE."
}

latest_backup_age_min() {
  local latest
  latest=$(ls -1t "$ROOT"/backups/pulso-*.dump.gpg 2>/dev/null | head -1)
  [[ -n "$latest" ]] || { echo 999999; return; }
  echo $((($(date +%s) - $(stat -c %Y "$latest")) / 60))
}

cmd_migrate() {
  strict_preflight
  "${DC[@]}" up -d --no-build --wait postgres
  local events
  events=0
  if [[ "$(psql_admin "SELECT to_regclass('public.webhook_events') IS NOT NULL")" == "t" ]]; then
    events=$(psql_admin "SELECT count(*) FROM webhook_events")
  fi
  if ((events > 0)) && (($(latest_backup_age_min) > BACKUP_MAX_AGE_MIN)); then
    die "banco com ${events} evento(s) e sem backup dos últimos ${BACKUP_MAX_AGE_MIN} min: rode homolog.sh backup antes"
  fi
  "${DC[@]}" run --rm migrate
  "${DC[@]}" run --rm migrate current
}

cmd_up() { strict_preflight; "${DC[@]}" up -d --no-build --wait --wait-timeout 180; "${DC[@]}" ps; }
cmd_down() { load; "${DC[@]}" down --timeout 60; }
cmd_ps() { load; "${DC[@]}" ps; }
cmd_logs() { load; "${DC[@]}" logs -f --tail=200 "$@"; }
cmd_admin() { load; "${DC[@]}" run --rm tools python -m scripts.create_admin; }

cmd_ca() {
  load
  "${DC[@]}" exec -T web cat /data/caddy/pki/authorities/local/root.crt >"$ROOT/config/caddy-root.crt"
  say "Certificado raiz: $ROOT/config/caddy-root.crt"
  say "Chrome: Configurações → Privacidade e segurança → Segurança → Gerenciar certificados → Autoridades → Importar."
}

status_lines() {
  local ingress
  "${DC[@]}" ps --format '{{.Service}} {{.State}} {{.Health}}' 2>/dev/null | sed 's/^/  contêiner  /'
  ingress=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 -X POST "http://127.0.0.1:${INGRESS_PORT}/webhooks/whatsapp" || echo 000)
  say "  entrada   POST sem credencial → HTTP ${ingress} (esperado 401 com d360; 401 também com mock: perfil disabled)"
  psql_admin "SELECT 'heartbeat ' || key || ' há ' || round(extract(epoch FROM clock_timestamp() - updated_at)) || ' s' FROM system_status WHERE key LIKE 'worker:%' ORDER BY updated_at DESC LIMIT 3" 2>/dev/null | sed 's/^/  /' || say "  banco     indisponível"
  psql_admin "SELECT 'último webhook aceito há ' || COALESCE(round(extract(epoch FROM clock_timestamp() - updated_at))::text || ' s', 'nunca') FROM (SELECT max(updated_at) AS updated_at FROM system_status WHERE key = 'last_webhook_at') s" 2>/dev/null | sed 's/^/  /' || true
  psql_admin "SELECT 'eventos: ' || count(*) || ' total · ' || count(*) FILTER (WHERE processed_at IS NULL AND quarantined_at IS NULL) || ' pendentes · ' || count(*) FILTER (WHERE quarantined_at IS NOT NULL AND dismissed_at IS NULL) || ' em quarentena' FROM webhook_events" 2>/dev/null | sed 's/^/  /' || true
  say "  disco     $(df -h --output=avail "$ROOT" | tail -1 | tr -d ' ') livres em $ROOT · $(df -h --output=avail "$(docker info --format '{{.DockerRootDir}}')" | tail -1 | tr -d ' ') no Docker"
}

cmd_status() { load; say "== Homologação $(utc)"; status_lines; }

cmd_watch() {
  load
  local interval=${1:-60} problems code public health free_gb
  say "Vigia a cada ${interval} s (Ctrl+C para sair). Log: $ROOT/logs/watch.log"
  while true; do
    problems=()
    while read -r svc state health; do
      [[ "$state" == "running" && ("$health" == "healthy" || -z "$health") ]] || problems+=("${svc}: ${state} ${health}")
    done < <("${DC[@]}" ps -a --format '{{.Service}} {{.State}} {{.Health}}' 2>/dev/null | grep -Ev '^(migrate|tools) ')
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 -X POST "http://127.0.0.1:${INGRESS_PORT}/webhooks/whatsapp" || echo 000)
    [[ "$code" == "401" ]] || problems+=("entrada local respondeu ${code} (esperado 401)")
    if [[ -n "$NGROK_URL" ]]; then
      public=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -X POST "${NGROK_URL%/}/webhooks/whatsapp" || echo 000)
      [[ "$public" == "401" ]] || problems+=("URL pública (ngrok) respondeu ${public} (esperado 401): túnel caído?")
    fi
    health=$(psql_admin "SELECT count(*) FROM system_status WHERE key LIKE 'worker:%' AND updated_at > clock_timestamp() - interval '90 seconds'" 2>/dev/null || echo erro)
    [[ "$health" =~ ^[1-9] ]] || problems+=("nenhum heartbeat de worker nos últimos 90 s (${health})")
    free_gb=$(df -BG --output=avail "$ROOT" | tail -1 | tr -dc 0-9)
    ((free_gb >= 10)) || problems+=("só ${free_gb} GB livres em $ROOT")
    if ((${#problems[@]})); then
      printf '%s ALERTA %s\n' "$(utc)" "${problems[*]}" | tee -a "$ROOT/logs/watch.log"
      command -v notify-send >/dev/null && notify-send -u critical "Pulso homologação" "${problems[*]}" || true
      printf '\a'
    else
      printf '%s ok\n' "$(utc)" >>"$ROOT/logs/watch.log"
    fi
    sleep "$interval"
  done
}

cmd_backup() {
  load
  offsite_ready
  local ts out started db
  ts=$(date -u +%Y%m%dT%H%M%SZ)
  out="$ROOT/backups/pulso-${ts}.dump.gpg"
  db=$(envval "$ENV_FILE" POSTGRES_DB)
  started=$(date +%s)
  "${DC[@]}" exec -T postgres pg_dump -U pulso_admin -d "$db" -Fc | encrypt_to "$out.partial"
  mv "$out.partial" "$out"
  (cd "$ROOT/backups" && sha256sum "$(basename "$out")" >"$(basename "$out").sha256")
  mkdir -p "$OFFSITE/backups"
  cp "$out" "$out.sha256" "$OFFSITE/backups/"
  sync
  (cd "$OFFSITE/backups" && sha256sum -c --quiet "$(basename "$out").sha256") || die "cópia fora da máquina não confere"
  say "Backup cifrado: $out ($(du -h "$out" | cut -f1), $(($(date +%s) - started)) s); cópia conferida em $OFFSITE/backups/"
}

cmd_restore_check() {
  load
  local file=${1:?informe o arquivo .dump.gpg} name started elapsed q live restored
  [[ -f "$file" ]] || die "arquivo não encontrado: $file"
  name="pulso-homolog-restore-$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')"
  RESTORE_CONTAINER=$name
  # Banco descartável sem rede e com os dados só em RAM (tmpfs): nada restaurado toca o disco sem cifra.
  docker run -d --name "$name" --network none \
    --mount type=tmpfs,destination=/var/lib/postgresql/data,tmpfs-size="${PULSO_RESTORE_TMPFS:-4g}" \
    -e POSTGRES_PASSWORD=restore -e POSTGRES_DB=restore "$PG_IMAGE" >/dev/null
  trap 'docker rm -f "$RESTORE_CONTAINER" >/dev/null 2>&1 || true' EXIT
  for _ in $(seq 1 60); do docker exec "$name" pg_isready -U postgres -d restore >/dev/null 2>&1 && break; sleep 1; done
  started=$(date +%s)
  gpg --batch --quiet --decrypt "$file" | docker exec -i "$name" pg_restore -U postgres -d restore --no-owner --no-acl --exit-on-error
  elapsed=$(($(date +%s) - started))
  q="SELECT (SELECT version_num FROM alembic_version) || ' ' || (SELECT count(*) FROM webhook_events) || ' ' || (SELECT count(*) FROM webhook_raw_bodies) || ' ' || (SELECT count(*) FROM webhook_raw_bodies WHERE encode(sha256(body), 'hex') <> sha256) || ' ' || (SELECT count(*) FROM messages)"
  restored=$(docker exec "$name" psql -U postgres -d restore -Atc "$q")
  say "Restaurado em ${elapsed} s → revisão, eventos, bytes, bytes divergentes, mensagens: ${restored}"
  if "${DC[@]}" ps -q postgres 2>/dev/null | grep -q .; then
    live=$(psql_admin "$q")
    say "Banco em uso agora                                       : ${live}"
    [[ "${restored%% *}" == "${live%% *}" ]] || die "revisão do schema diferente do banco em uso"
  fi
  [[ "$(cut -d' ' -f4 <<<"$restored")" == "0" ]] || die "bytes de webhook com SHA-256 divergente no backup"
  say "Restauração OK (o banco descartável é apagado agora)."
}

manifest() { echo "$ROOT/vault/MANIFEST.tsv"; }

cmd_vault_store() {
  load
  offsite_ready
  local src=${1:?informe o arquivo baixado do Hub} expected=${2:?informe o SHA-256 anotado logo após o download}
  local sha size orig enc
  [[ -f "$src" ]] || die "arquivo não encontrado: $src"
  expected=${expected,,}
  [[ "$expected" =~ ^[0-9a-f]{64}$ ]] || die "SHA-256 esperado inválido (64 hexadecimais)"
  sha=$(sha_of "$src")
  [[ "$sha" == "$expected" ]] || die "SHA-256 não confere: esperado ${expected}, arquivo ${sha}. Nada foi guardado"
  size=$(stat -c %s "$src")
  orig="$ROOT/vault/originals/${sha}.json"
  enc="$ROOT/vault/encrypted/${sha}.json.gpg"
  if [[ -f "$orig" ]]; then
    [[ "$(sha_of "$orig")" == "$sha" ]] || die "já existe $orig com conteúdo diferente: investigue antes"
    say "Original já guardado ($sha): só confiro as cópias."
  else
    install -m 0400 "$src" "$orig"
    [[ "$(sha_of "$orig")" == "$sha" ]] || die "cópia local não confere"
    printf '%s\t%s\t%s\t%s\t%s\n' "$(utc)" "$sha" "$size" "$(basename "$src")" "$(id -un)" >>"$(manifest)"
  fi
  [[ -f "$enc" ]] || encrypt_to "$enc" <"$orig"
  mkdir -p "$OFFSITE/vault"
  cp "$enc" "$OFFSITE/vault/"
  cp "$(manifest)" "$OFFSITE/vault/MANIFEST.tsv"
  sync
  [[ "$(gpg --batch --quiet --decrypt "$OFFSITE/vault/${sha}.json.gpg" | sha256sum | cut -d' ' -f1)" == "$sha" ]] ||
    die "cópia fora da máquina não decifra para o mesmo SHA-256"
  say "Guardado: ${sha} (${size} bytes). Original 0400 no volume cifrado, cópia cifrada local e fora da máquina conferidas."
  say "O arquivo de origem continua em $src: apague-o só depois do vault-verify (homolog.sh vault-verify)."
}

cmd_vault_verify() {
  load
  local at sha size name who failed=0 n=0
  [[ -s "$(manifest)" ]] || die "manifesto vazio: nada guardado no cofre"
  while IFS=$'\t' read -r at sha size name who; do
    n=$((n + 1))
    [[ "$(sha_of "$ROOT/vault/originals/${sha}.json" 2>/dev/null)" == "$sha" ]] || { bad "original ${sha}"; failed=1; }
    [[ "$(gpg --batch --quiet --decrypt "$ROOT/vault/encrypted/${sha}.json.gpg" 2>/dev/null | sha256sum | cut -d' ' -f1)" == "$sha" ]] ||
      { bad "cópia cifrada local ${sha}"; failed=1; }
    if [[ -n "$OFFSITE" && -d "$OFFSITE/vault" ]]; then
      [[ "$(gpg --batch --quiet --decrypt "$OFFSITE/vault/${sha}.json.gpg" 2>/dev/null | sha256sum | cut -d' ' -f1)" == "$sha" ]] ||
        { bad "cópia fora da máquina ${sha}"; failed=1; }
    else
      bad "destino fora da máquina indisponível"; failed=1
    fi
    ((failed)) || ok "${sha} (${size} bytes, ${at}): original, cópia local e cópia fora da máquina conferem"
  done <"$(manifest)"
  ((failed == 0)) || die "cofre com divergência"
  say "Cofre OK: ${n} arquivo(s)."
}

cmd_vault_restore() {
  load
  local sha=${1:?informe o SHA-256} dest=${2:?informe o diretório de destino (no volume cifrado)} src
  [[ "$sha" =~ ^[0-9a-f]{64}$ ]] || die "SHA-256 inválido"
  mkdir -p "$dest"
  src="$OFFSITE/vault/${sha}.json.gpg"
  [[ -f "$src" ]] || src="$ROOT/vault/encrypted/${sha}.json.gpg"
  [[ -f "$src" ]] || die "nenhuma cópia cifrada de ${sha}"
  gpg --batch --quiet --yes --output "$dest/${sha}.json" --decrypt "$src"
  [[ "$(sha_of "$dest/${sha}.json")" == "$sha" ]] || die "arquivo recuperado não confere"
  chmod 0400 "$dest/${sha}.json"
  say "Recuperado de $src em $dest/${sha}.json (SHA-256 conferido)."
}

cmd_ngrok() {
  load
  [[ "$NGROK_URL" == https://* ]] || die "defina PULSO_NGROK_URL (domínio fixo da conta) em $ENV_FILE"
  "${DC[@]}" ps --format '{{.Service}} {{.Health}}' | grep -q '^web healthy' || die "pilha fora do ar: homolog.sh up antes"
  say "Abrindo ${NGROK_URL} → 127.0.0.1:${INGRESS_PORT} (só POST /webhooks/whatsapp passa). Ctrl+C fecha o túnel."
  exec ngrok http "127.0.0.1:${INGRESS_PORT}" --url "$NGROK_URL" \
    --traffic-policy-file "$REPO/infra/homolog/ngrok-policy.yml"
}

cmd_single_send_authorize() { load; "${DC[@]}" run --rm tools python -m scripts.single_send authorize "$@"; }
cmd_single_send_show() { load; "${DC[@]}" run --rm tools python -m scripts.single_send show; }
cmd_single_send_revoke() { load; "${DC[@]}" run --rm tools python -m scripts.single_send revoke "$@"; }

cmd_single_send() {
  load
  local phrase
  "${DC[@]}" ps --format '{{.Service}} {{.Health}}' | grep -q '^postgres healthy' || die "banco fora do ar"
  say "ATENÇÃO: este comando abre a trava T11 (WA_REAL_SEND_ENABLED=true) SÓ num contêiner descartável, para UMA"
  say "mensagem da autorização informada. api e worker continuam com a trava fechada. Desfecho desconhecido NUNCA"
  say "é repetido. Procedimento: docs/HOMOLOGACAO_LOCAL.md §6."
  read -r -p "Digite ABRIR T11 PARA UM ENVIO para continuar: " phrase
  [[ "$phrase" == "ABRIR T11 PARA UM ENVIO" ]] || die "confirmação não digitada: nada foi enviado"
  # Serviço worker (tem saída para a internet; tools não tem), com outro comando e sem tocar no worker em uso.
  "${DC[@]}" run --rm --no-deps -e WA_REAL_SEND_ENABLED=true worker python -m scripts.single_send send "$@"
}

main() {
  local cmd=${1:-}
  shift || true
  case "$cmd" in
    init) cmd_init "$@" ;;
    preflight) cmd_preflight "$@" ;;
    build) cmd_build "$@" ;;
    migrate) cmd_migrate "$@" ;;
    up) cmd_up "$@" ;;
    down) cmd_down "$@" ;;
    ps) cmd_ps "$@" ;;
    logs) cmd_logs "$@" ;;
    admin) cmd_admin "$@" ;;
    ca) cmd_ca "$@" ;;
    status) cmd_status "$@" ;;
    watch) cmd_watch "$@" ;;
    backup) cmd_backup "$@" ;;
    restore-check) cmd_restore_check "$@" ;;
    vault-store) cmd_vault_store "$@" ;;
    vault-verify) cmd_vault_verify "$@" ;;
    vault-restore) cmd_vault_restore "$@" ;;
    ngrok) cmd_ngrok "$@" ;;
    single-send-authorize) cmd_single_send_authorize "$@" ;;
    single-send) cmd_single_send "$@" ;;
    single-send-show) cmd_single_send_show "$@" ;;
    single-send-revoke) cmd_single_send_revoke "$@" ;;
    *) sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed '$d; s/^# \{0,1\}//'; [[ -z "$cmd" ]] || exit 2 ;;
  esac
}

main "$@"
