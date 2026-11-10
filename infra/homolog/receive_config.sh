#!/usr/bin/env bash
# Configura o app.env e o compose.env da homologação para o modo receive-only (PULSO_HOMOLOG_RECEIVE_ONLY=1):
# 360dialog real, cliente direto, SÓ para receber webhooks. A T11 continua fechada (o compose fixa false).
#
# Uso (no SEU terminal, não por chat): infra/homolog/receive_config.sh
# Pergunta: domínio fixo do ngrok, phone_number_id, WABA ID e a chave da API (sem eco, duas vezes).
#
# Segurança:
#   - a chave só passa por builtins do bash (read/printf): nunca em argv, log, xtrace ou terminal;
#   - escreve num temporário 0600 dentro do volume cifrado e troca com mv (atômico); o original vira
#     app.env.pre-receive.<UTC> (0600, no mesmo diretório cifrado);
#   - recusa se o volume da A6 não estiver montado ou se os arquivos não forem 0600.
{ set +x; } 2>/dev/null
set -euo pipefail
umask 077

CONFIG_DIR=${PULSO_RC_CONFIG_DIR:-/mnt/pulso-homolog/config}
EXPECTED_SOURCE=${PULSO_RC_EXPECTED_SOURCE:-/dev/mapper/pulso-homolog}
MOUNT_POINT=${PULSO_RC_MOUNT_POINT:-/mnt/pulso-homolog}
APP_ENV_FILE="$CONFIG_DIR/app.env"
COMPOSE_ENV_FILE="$CONFIG_DIR/compose.env"

die() { printf 'ERRO: %s\n' "$*" >&2; exit 1; }
say() { printf '%s\n' "$*"; }

mount_source() { findmnt -no SOURCE --mountpoint "$MOUNT_POINT" 2>/dev/null || true; }

preconditions() {
  ((EUID != 0)) || die "não rode como root"
  [[ "$(mount_source)" == "$EXPECTED_SOURCE" ]] || die "$MOUNT_POINT não é a montagem de $EXPECTED_SOURCE (volume da A6)"
  local f
  for f in "$APP_ENV_FILE" "$COMPOSE_ENV_FILE"; do
    [[ -f "$f" && ! -L "$f" ]] || die "$f ausente ou link simbólico"
    [[ "$(stat -c %a "$f")" == 600 ]] || die "$f precisa de modo 0600"
  done
}

# Regras dos ids (as mesmas do gate do homolog.sh): numéricos, distintos e nenhum com cara de telefone.
valid_ids() {
  local phone=$1 waba=$2
  [[ "$phone" =~ ^[0-9]{6,20}$ ]] || { say "phone_number_id precisa ser numérico (6 a 20 dígitos)"; return 1; }
  [[ "$waba" =~ ^[0-9]{6,20}$ ]] || { say "WABA ID precisa ser numérico (6 a 20 dígitos)"; return 1; }
  [[ "$phone" != "$waba" ]] || { say "phone_number_id e WABA ID são identificadores diferentes: não podem ser iguais"; return 1; }
  if [[ "$phone" =~ ^55[0-9]{10,11}$ || "$waba" =~ ^55[0-9]{10,11}$ ]]; then
    say "isso parece o telefone (55 + DDD + número): use os ids do Hub, não o número"
    return 1
  fi
}

valid_domain() { [[ "$1" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]]; }

# Chave: sem espaço, aspas, '#', '=' no início ou quebra; 20+ caracteres. Só o tamanho é exibido.
valid_key() {
  local key=$1
  ((${#key} >= 20)) || return 1
  [[ "$key" != *[[:space:]]* && "$key" != *[\"\'#\\]* && "$key" != =* ]]
}

# Reescreve $1 trocando/acrescentando as chaves do array associativo $2. Só builtins (o valor nunca vai para argv).
# Linhas repetidas da mesma chave são removidas (só a primeira recebe o valor novo).
rewrite_env() {
  local file=$1
  local -n values=$2
  local tmp line key done_keys=" "
  tmp=$(mktemp "$CONFIG_DIR/.receive.XXXXXX")
  {
    while IFS= read -r line || [[ -n "$line" ]]; do
      key=""
      if [[ "$line" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Z0-9_]+)[[:space:]]*= ]]; then key=${BASH_REMATCH[2]}; fi
      if [[ -n "$key" && -v "values[$key]" ]]; then
        [[ "$done_keys" == *" $key "* ]] && continue
        printf '%s=%s\n' "$key" "${values[$key]}"
        done_keys+="$key "
      else
        printf '%s\n' "$line"
      fi
    done <"$file"
    for key in "${!values[@]}"; do
      [[ "$done_keys" == *" $key "* ]] || printf '%s=%s\n' "$key" "${values[$key]}"
    done
  } >"$tmp"
  chmod 600 "$tmp"
  local stamp
  stamp=$(date -u +%Y%m%dT%H%M%SZ)
  cp -p -- "$file" "$file.pre-receive.$stamp"
  mv -f -- "$tmp" "$file"
}

main() {
  preconditions
  local domain phone waba key key2
  say "== Configuração receive-only (360dialog, cliente direto; T11 continua fechada)"
  read -r -p "Domínio fixo do ngrok (ex.: nome-fixo.ngrok-free.app): " domain
  domain=${domain#https://}
  domain=${domain%%/*}
  domain=${domain,,}
  valid_domain "$domain" || die "domínio inválido"
  read -r -p "phone_number_id do canal (Hub, numérico): " phone
  read -r -p "WABA ID (Hub, numérico): " waba
  valid_ids "$phone" "$waba" || die "ids recusados"
  read -r -s -p "Chave da API da 360dialog (não aparece): " key
  printf '\n'
  read -r -s -p "Cole a chave de novo: " key2
  printf '\n'
  [[ "$key" == "$key2" ]] || die "as duas chaves não conferem; nada foi gravado"
  key2=""
  valid_key "$key" || die "chave recusada (tamanho ou caracteres); nada foi gravado"
  say "Chave aceita (${#key} caracteres; valor não exibido)."

  # shellcheck disable=SC2034  # usado por nameref em rewrite_env
  local -A app=(
    [WA_PROVIDER]=d360
    [D360_BASE_URL]=https://waba-v2.360dialog.io
    [D360_CLIENT_TYPE]=direct
    [D360_WEBHOOK_SIGNING_SECRET]=""
    [D360_API_KEY]="$key"
    [D360_PHONE_NUMBER_ID]="$phone"
    [D360_WABA_ID]="$waba"
    [D360_DIRECT_WEBHOOK_CONFIRMED]=true
    [WEBHOOK_PUBLIC_URL]="https://${domain}/webhooks/whatsapp"
  )
  # shellcheck disable=SC2034
  local -A compose=([PULSO_NGROK_URL]="https://${domain}")
  key=""
  rewrite_env "$APP_ENV_FILE" app
  rewrite_env "$COMPOSE_ENV_FILE" compose
  say "Gravado: app.env e compose.env (0600; cópias anteriores *.pre-receive.* no mesmo diretório cifrado)."
  say "URL do webhook: https://${domain}/webhooks/whatsapp"
  say "Próximo: PULSO_HOMOLOG_RECEIVE_ONLY=1 infra/homolog/homolog.sh preflight"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then main "$@"; fi
