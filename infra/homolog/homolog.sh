#!/usr/bin/env bash
# Operação da HOMOLOGAÇÃO LOCAL do Pulso (máquina do Victor). Procedimento: docs/HOMOLOGACAO_LOCAL.md.
#
# Pilha = docker-compose.prod.yml + infra/homolog/docker-compose.homolog.yml (mesmas imagens da produção).
# Config em $PULSO_HOMOLOG_ROOT/config (volume cifrado). Nada aqui chama a 360dialog ou a Meta.
#
# Uso: infra/homolog/homolog.sh <comando> [argumentos]      (ou make homolog-<comando>)
#   init [--check]             cria a estrutura no volume LUKS2 da A6 e a config com segredos novos (--check só confere)
#   preflight                  confere disco cifrado, espaço, portas, atualizações automáticas, energia, config
#   build                      constrói as imagens com a tag do commit (recusa árvore com alterações)
#   migrate                    etapa única de migração (exige backup recente se o banco já tiver dados)
#   up | down | ps | logs [s]  sobe (sem build), para (nunca apaga volumes), estado, logs
#   admin                      cria/atualiza o admin a partir de ADMIN_* do app.env
#   ca                         exporta o certificado raiz da CA interna do Caddy (para confiar no navegador)
#   status                     resumo: saúde, heartbeat, último webhook, fila de eventos, disco
#   watch [segundos]           vigia contínua com alerta na área de trabalho (padrão 60 s)
#   backup                     pg_dump + pacote de configuração, cifrados (GPG, 2+ chaves), SHA-256 e cópia fora
#   restore-check <arquivo>    restaura um backup cifrado num Postgres descartável em RAM e compara contagens
#   backup-local               EXCEÇÃO (só receive-only, T11 fechada, fila parada): pg_dump SÓ no LUKS, sem GPG e
#                              sem cópia fora da máquina; nunca conta como backup oficial (§8.3 do runbook)
#   restore-check-local <arq>  restaura o backup local num Postgres descartável em RAM, compara com o banco em uso
#                              e grava o atestado <arq>.verified, único jeito de o migrate aceitar a exceção
#   restore <arquivo> [--dry-run]  restauração REAL no banco da homologação (confirmação digitada; §8.1)
#   restore-drop-previous <db> apaga o banco anterior preservado pelo restore (confirmação digitada)
#   config-restore <arq> <dir> recupera o pacote de configuração num diretório novo do volume cifrado (§8.2)
#   encryption-check <dir>     diz se <dir> está num volume dm-crypt LUKS2 montado (só leitura, sem config)
#   luks-header-backup         A8: cópia do cabeçalho LUKS, cifrada para 2+ chaves, no destino de fora (pede sudo)
#   vault-store <arq> <sha>    guarda o JSON original do Hub: confere SHA, cifra, copia para fora e verifica
#   vault-verify               confere todas as cópias do cofre (local e fora da máquina) contra o manifesto
#   vault-restore <sha> <dir>  recupera um original a partir da cópia fora da máquina e confere o SHA
#   ngrok                      abre o túnel no domínio fixo, só para a entrada do webhook (exige autorização)
#   single-send-authorize ...  autoriza UM envio (T11 fechada; nada é enviado). Ex.: --template T --lang pt_BR
#   single-send ...            faz o envio autorizado: abre a T11 SÓ num contêiner descartável deste comando
#   single-send-show | single-send-revoke --authorization ID
#   campaign-check|campaign-authorize|campaign-events|campaign-show|campaign-revoke --campaign ID
#   campaign-run --campaign ID  executa a campanha restrita: T11 aberta SÓ num contêiner descartável
#   golive-check --campaign ID  confere (só leitura) se a campanha pode entrar no go-live controlado
#   golive-on --campaign ID [--rate N]  recria SÓ o worker com a T11 aberta para ESSA campanha (golive.override.yml)
#   golive-off                  recria o worker sem o override: T11 fechada de novo (rollback)
#
# Variáveis: PULSO_HOMOLOG_ENV (padrão /mnt/pulso-homolog/config/compose.env). PULSO_HOMOLOG_MOCK_LOCAL=1: pilha
# persistente só com mock no volume da A6 (gate próprio; preflight inteiro; §4 do runbook).
# PULSO_HOMOLOG_RECEIVE_ONLY=1: 360dialog só para receber webhooks, T11 fechada (gate próprio; tolera só GPG e
# destino fora; §5.3 do runbook). Identidade do volume que o init exige
# (padrões = A6): PULSO_HOMOLOG_LUKS_FILE, PULSO_HOMOLOG_LUKS_UUID, PULSO_HOMOLOG_LUKS_MAPPER.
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

# Montagem dm-crypt LUKS2 que contém <caminho>? Imprime o ponto de montagem; falha se não houver.
# Não basta o diretório existir: com o volume desmontado, /mnt/pulso-homolog é um diretório vazio no disco sem cifra.
# 1. findmnt resolve a montagem real do caminho (realpath segue links simbólicos);
# 2. a origem é um device-mapper (/dev/mapper/…, /dev/dm-N);
# 3. o uuid do dm, lido em /sys sem root, começa com CRYPT-LUKS2- (dm-crypt com cabeçalho LUKS2, não plain).
encrypted_mount() {
  local path=$1 real dev kname uuid
  real=$(realpath -m -- "$path") || return 1
  while [[ ! -e "$real" && "$real" != / ]]; do real=$(dirname -- "$real"); done # caminho ainda não criado
  dev=$(findmnt -no SOURCE --target "$real" 2>/dev/null) || return 1
  [[ "$dev" == /dev/* ]] || return 1
  kname=$(lsblk -no KNAME "$dev" 2>/dev/null | head -1) || return 1
  [[ "$kname" == dm-* && -r "/sys/block/$kname/dm/uuid" ]] || return 1
  uuid=$(<"/sys/block/$kname/dm/uuid")
  [[ "$uuid" == CRYPT-LUKS2-* ]] || return 1
  findmnt -no TARGET --target "$real"
}

is_encrypted() { encrypted_mount "$1" >/dev/null; }

unencrypted_allowed() {
  local provider synthetic=${PULSO_HOMOLOG_SYNTHETIC:-}
  provider=$(envval "$APP_ENV_FILE" WA_PROVIDER)
  [[ "${PULSO_HOMOLOG_ALLOW_UNENCRYPTED:-}" == "1" && ("$provider" == "mock" || "$synthetic" == "1") ]]
}

# Todo caminho que recebe dado ou segredo: raiz, config, banco, cofre, backups, logs e temporários. Todos precisam
# estar na MESMA montagem cifrada, inclusive o PULSO_HOMOLOG_PGDATA_DIR que o Docker monta no Postgres.
critical_paths() {
  printf '%s\n' "$ROOT" "$ROOT/config" "$ENV_FILE" "$APP_ENV_FILE" "$(envval "$ENV_FILE" PULSO_HOMOLOG_PGDATA_DIR)" \
    "$ROOT/vault" "$ROOT/backups" "$ROOT/logs" "$ROOT/tmp"
}

encryption_gate() {
  local root_mount mount path outside=()
  if root_mount=$(encrypted_mount "$ROOT"); then
    while read -r path; do
      [[ -n "$path" ]] || { outside+=("(PULSO_HOMOLOG_PGDATA_DIR vazio)"); continue; }
      mount=$(encrypted_mount "$path") && [[ "$mount" == "$root_mount" ]] || outside+=("$path")
    done < <(critical_paths)
    if ((${#outside[@]} == 0)); then
      ok "$ROOT e todos os caminhos de dados estão no volume cifrado $root_mount (dm-crypt LUKS2)"
    else
      bad "fora do volume cifrado $root_mount: ${outside[*]}"
    fi
  elif unencrypted_allowed; then
    warn "$ROOT SEM criptografia (permitido só com WA_PROVIDER=mock ou na validação sintética)"
  else
    bad "$ROOT não está num volume cifrado: nenhum dado real pode chegar aqui (docs/HOMOLOGACAO_LOCAL.md §2)"
  fi
}

# Destino de dado decifrado (cofre, configuração recuperada): no volume cifrado da homologação, nunca fora.
require_encrypted_dest() {
  local mount
  if mount=$(encrypted_mount "$1") && [[ "$mount" == "$(encrypted_mount "$ROOT" 2>/dev/null)" ]]; then return; fi
  if unencrypted_allowed && [[ "$(realpath -m -- "$1")/" == "$(realpath -m -- "$ROOT")/"* ]]; then return; fi
  die "$1 não está no volume cifrado da homologação ($ROOT): nada decifrado vai para disco sem cifra"
}

# Fingerprints completos (40 hex), sem repetição, no mínimo dois (Victor e Arede): com uma chave só, perder uma
# pessoa ou uma máquina perde o cofre e os backups. Chave revogada, expirada ou inválida é recusada.
recipient_list() {
  local r seen=" " n=0 validity
  [[ -n "$RECIPIENTS" ]] || die "PULSO_VAULT_RECIPIENTS vazio: defina os fingerprints GPG de Victor e Arede"
  for r in ${RECIPIENTS//,/ }; do
    r=${r^^}
    [[ "$r" =~ ^[0-9A-F]{40}$ ]] || die "PULSO_VAULT_RECIPIENTS: use o fingerprint completo (40 hexadecimais), não $r"
    [[ "$seen" != *" $r "* ]] || die "PULSO_VAULT_RECIPIENTS repete $r"
    validity=$(gpg --batch --with-colons --list-keys "$r" 2>/dev/null | awk -F: '$1=="pub"{print $2; exit}')
    [[ -n "$validity" ]] || die "chave pública GPG ausente no chaveiro: $r"
    [[ "$validity" != [reid] ]] || die "chave GPG $r revogada, expirada ou inválida (validade: $validity)"
    seen+="$r "
    n=$((n + 1))
    printf '%s\n' "$r"
  done
  ((n >= 2)) || die "PULSO_VAULT_RECIPIENTS precisa de pelo menos 2 fingerprints (Victor e Arede); tem ${n}"
}

# Valida a lista inteira antes de usar: `die` dentro de `< <(...)` só encerraria o subshell.
load_recipients() {
  local out
  out=$(recipient_list) || exit 1
  mapfile -t REC <<<"$out"
}

encrypt_to() { # encrypt_to <saída> (lê stdin)
  local r args=()
  load_recipients
  for r in "${REC[@]}"; do args+=(--recipient "$r"); done
  gpg --batch --yes --quiet --trust-model always "${args[@]}" --output "$1" --encrypt
}

# Confere, SEM chave privada, que o arquivo foi cifrado para CADA destinatário: lista os pacotes de chave pública
# (--list-only não decifra nada) e procura uma subchave de cifragem de cada fingerprint.
verify_recipients() {
  local file=$1 enc_to r ids id found missing=()
  load_recipients
  enc_to=$({ gpg --batch --status-fd 1 --list-only --decrypt "$file" 2>/dev/null || true; } | awk '$2=="ENC_TO"{print $3}')
  [[ -n "$enc_to" ]] || die "$file não é um arquivo cifrado com chave pública GPG"
  for r in "${REC[@]}"; do
    ids=$(gpg --batch --with-colons --list-keys "$r" | awk -F: '($1=="pub"||$1=="sub") && $12 ~ /e/ {print $5}')
    found=0
    for id in $ids; do grep -qx "$id" <<<"$enc_to" && found=1; done
    ((found)) || missing+=("$r")
  done
  ((${#missing[@]} == 0)) || die "$file não abre com a chave de: ${missing[*]}"
}

# Disco físico sob um dispositivo (sobe pela pilha dm/partição). Vazio se a pilha acabar num loop (arquivo-contêiner).
base_disk() { { lsblk -sno PATH,TYPE "$1" 2>/dev/null || true; } | awk '$2=="disk"{print $1; exit}'; }

# A cópia de fora só é independente se morar em OUTRO volume dm-crypt LUKS2 (não o da homologação), num disco físico
# que não seja o do sistema. Um arquivo-contêiner em loop (no mesmo NVMe) não conta. Imprime o motivo da recusa.
offsite_independence() {
  local mount root_mount disk sys_disk
  mount=$(encrypted_mount "$OFFSITE") || { echo "$OFFSITE não está num volume dm-crypt LUKS2 montado"; return 1; }
  root_mount=$(encrypted_mount "$ROOT" 2>/dev/null || true)
  [[ "$mount" != "$root_mount" ]] || { echo "$OFFSITE está no próprio volume da homologação ($mount)"; return 1; }
  disk=$(base_disk "$(findmnt -no SOURCE --target "$OFFSITE")")
  sys_disk=$(base_disk "$(findmnt -no SOURCE /)")
  [[ -n "$disk" ]] || { echo "$OFFSITE não está sobre um disco físico (arquivo-contêiner?)"; return 1; }
  [[ "$disk" != "$sys_disk" ]] || { echo "$OFFSITE está no disco do sistema ($disk)"; return 1; }
  echo "$mount em $disk"
}

offsite_ready() {
  local why
  [[ -n "$OFFSITE" ]] || die "PULSO_OFFSITE_DIR vazio: defina o destino fora da máquina (disco externo ou pasta sincronizada)"
  [[ -d "$OFFSITE" && -w "$OFFSITE" ]] || die "destino fora da máquina indisponível: $OFFSITE (montado?)"
  if ! why=$(offsite_independence); then
    unencrypted_allowed || die "destino fora da máquina não é independente: $why (docs/HOMOLOGACAO_LOCAL.md §3.3)"
    warn "destino fora da máquina não é independente ($why): aceito só na validação sintética"
  fi
}

sha_of() { sha256sum "$1" | cut -d' ' -f1; }
utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# ---------------------------------------------------------------- comandos

# ---------------------------------------------------------------- init (A7)
# Identidade do volume criado na A6 (docs/auditoria/B3_ARMAZENAMENTO_CIFRADO.md §7.2). Nada aqui é segredo. As
# variáveis só servem para apontar OUTRO volume dm-crypt LUKS2 real: nenhuma delas faz um diretório comum passar.
LUKS_FILE=${PULSO_HOMOLOG_LUKS_FILE:-/var/lib/pulso-homolog/pulso-homolog.luks}
LUKS_UUID=${PULSO_HOMOLOG_LUKS_UUID:-52f0b7c9-402c-49e2-8bfb-199754bf6e37}
LUKS_MAPPER=${PULSO_HOMOLOG_LUKS_MAPPER:-pulso-homolog}
REAL_ROOT=/mnt/pulso-homolog
# Pais antes dos filhos: cada componente é conferido (link, dono, sistema de arquivos) antes de criar o seguinte.
INIT_DIRS=(config pgdata vault vault/incoming vault/originals vault/encrypted backups logs tmp)

# Fatos, só leitura e sem root, da montagem que está EXATAMENTE em <raiz>: findmnt --mountpoint e /sys do dm e do
# loop. Preenche VF; o que não existir fica vazio. Os testes (test_homolog_init.py) substituem esta função.
volume_probe() {
  local root=$1 kname slave
  declare -gA VF=()
  VF[target]=$(findmnt -rn -o TARGET --mountpoint "$root" 2>/dev/null || true)
  [[ -n "${VF[target]}" ]] || return 0
  VF[source]=$(findmnt -rn -o SOURCE --mountpoint "$root" 2>/dev/null || true)
  VF[fstype]=$(findmnt -rn -o FSTYPE --mountpoint "$root" 2>/dev/null || true)
  VF[options]=$(findmnt -rn -o OPTIONS --mountpoint "$root" 2>/dev/null || true)
  kname=$({ lsblk -no KNAME "${VF[source]}" 2>/dev/null || true; } | head -1)
  [[ "$kname" == dm-* && -r "/sys/block/$kname/dm/uuid" ]] || return 0
  VF[dm_name]=$(<"/sys/block/$kname/dm/name")
  VF[dm_uuid]=$(<"/sys/block/$kname/dm/uuid")
  VF[slaves]=""
  for slave in "/sys/block/$kname/slaves/"*; do [[ -e "$slave" ]] && VF[slaves]+="${slave##*/} "; done
  VF[slaves]=${VF[slaves]% }
  if [[ "${VF[slaves]}" =~ ^loop[0-9]+$ && -r "/sys/block/${VF[slaves]}/loop/backing_file" ]]; then
    VF[backing]=$(<"/sys/block/${VF[slaves]}/loop/backing_file")
  fi
}

mount_target_of() { findmnt -rn -o TARGET --target "$1" 2>/dev/null || true; }

# Swap ativo? /proc/swaps tem um cabeçalho e uma linha por área.
swap_active() {
  local n=0 line
  while IFS= read -r line; do n=$((n + 1)); done </proc/swaps
  ((n > 1))
}

# Raiz absoluta, sem link simbólico em NENHUM componente, do usuário atual e gravável.
init_root_gate() {
  local root=$1
  [[ "$root" == /* ]] || die "$root não é caminho absoluto"
  [[ -d "$root" && ! -L "$root" ]] || die "$root não existe ou é link simbólico: monte o volume cifrado antes (docs/HOMOLOGACAO_LOCAL.md §2)"
  [[ "$(realpath -e -- "$root" 2>/dev/null || true)" == "$root" ]] || die "$root tem link simbólico num componente: nada foi criado"
  [[ "$(stat -c %u -- "$root")" == "$EUID" ]] || die "$root não pertence ao usuário atual: nada foi criado"
  [[ -w "$root" && -x "$root" ]] || die "$root inacessível para escrita: nada foi criado"
}

# <raiz> precisa ser o volume da A6, e não só "um diretório que existe" nem só o chattr +i por baixo dele: ponto de
# montagem real; origem /dev/mapper/<mapper>; ext4 nodev,nosuid,noexec; dm-crypt LUKS2 com o UUID registrado, sobre
# um único loop cujo arquivo é o contêiner da A6.
init_volume_gate() {
  local root=$1 want_uuid opts
  want_uuid=${LUKS_UUID//-/}
  want_uuid="CRYPT-LUKS2-${want_uuid,,}-${LUKS_MAPPER}" # o kernel grava o UUID em minúsculas e sem hífens
  volume_probe "$root"
  [[ "${VF[target]:-}" == "$root" ]] ||
    die "$root não é um ponto de montagem (volume desmontado ou diretório comum): nada foi criado"
  [[ "${VF[source]:-}" == "/dev/mapper/$LUKS_MAPPER" ]] ||
    die "origem de $root é ${VF[source]:-?}; esperado /dev/mapper/$LUKS_MAPPER: nada foi criado"
  [[ "${VF[fstype]:-}" == ext4 ]] || die "$root é ${VF[fstype]:-?}; esperado ext4: nada foi criado"
  opts=",${VF[options]:-},"
  [[ "$opts" == *,nodev,* && "$opts" == *,nosuid,* && "$opts" == *,noexec,* ]] ||
    die "$root montado sem nodev,nosuid,noexec (${VF[options]:-?}): nada foi criado"
  [[ "${VF[dm_name]:-}" == "$LUKS_MAPPER" ]] || die "mapeamento ${VF[dm_name]:-?}; esperado $LUKS_MAPPER: nada foi criado"
  [[ "${VF[dm_uuid]:-}" == "$want_uuid" ]] ||
    die "o dm de $root não é o LUKS2 da A6 (UUID esperado $LUKS_UUID; dm uuid ${VF[dm_uuid]:-?}): nada foi criado"
  [[ "${VF[slaves]:-}" =~ ^loop[0-9]+$ ]] || die "o mapeamento não está sobre um único loop (${VF[slaves]:-?}): nada foi criado"
  [[ "${VF[backing]:-}" == "$LUKS_FILE" ]] ||
    die "o loop ${VF[slaves]} aponta para ${VF[backing]:-?}; esperado $LUKS_FILE: nada foi criado"
  ok "$root = /dev/mapper/$LUKS_MAPPER, dm-crypt LUKS2 $LUKS_UUID sobre ${VF[slaves]} ($LUKS_FILE), ext4 nodev,nosuid,noexec"
}

# Antes de escrever: o que já existir sob a raiz é diretório de verdade (nunca link), do usuário, no mesmo sistema de
# arquivos; pgdata vazio (o init nunca toca num banco); nenhuma config existente.
init_paths_gate() {
  local root=$1 rel path dev leftovers
  dev=$(stat -c %d -- "$root")
  for rel in "${INIT_DIRS[@]}"; do
    path="$root/$rel"
    [[ ! -L "$path" ]] || die "$path é link simbólico: nada foi criado"
    [[ -e "$path" ]] || continue
    [[ -d "$path" ]] || die "$path existe e não é diretório: nada foi criado"
    [[ "$(stat -c %d -- "$path")" == "$dev" ]] || die "$path está em outro sistema de arquivos: nada foi criado"
    [[ "$(stat -c %u -- "$path")" == "$EUID" ]] || die "$path não pertence ao usuário atual (banco já iniciado?): nada foi criado"
  done
  if [[ -e "$root/pgdata" ]]; then
    (shopt -s nullglob dotglob && entries=("$root/pgdata"/*) && ((${#entries[@]} == 0))) ||
      die "$root/pgdata não está vazio: o init nunca inicializa nem reaproveita um banco"
  fi
  for rel in compose.env app.env; do
    [[ ! -e "$root/config/$rel" && ! -L "$root/config/$rel" ]] ||
      die "config já existe em $root/config ($rel): nada foi alterado (o init nunca sobrescreve credenciais)"
  done
  leftovers=$(shopt -s nullglob && for rel in "$root"/config/.init.*; do printf '%s ' "$rel"; done)
  [[ -z "$leftovers" ]] || warn "restos de um init interrompido (não usados por nada; apague à mão): $leftovers"
}

# Depois do mkdir: cada caminho continua sem link, no mesmo sistema de arquivos e, no volume real, na mesma montagem.
init_paths_verify() {
  local root=$1 real=$2 rel path dev
  dev=$(stat -c %d -- "$root")
  for rel in "${INIT_DIRS[@]}"; do
    path="$root/$rel"
    [[ "$(realpath -e -- "$path" 2>/dev/null || true)" == "$path" ]] || die "$path mudou para link: config NÃO gravada"
    [[ "$(stat -c %d -- "$path")" == "$dev" ]] || die "$path fora do sistema de arquivos de $root: config NÃO gravada"
    if ((real)); then
      [[ "$(mount_target_of "$path")" == "$root" ]] || die "$path fora da montagem cifrada $root: config NÃO gravada"
    fi
  done
}

# Segredo novo em hexadecimal. O valor só sai por stdout do subshell (nunca em argumento de processo).
init_hex() {
  local h
  h=$(od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n')
  [[ "$h" =~ ^[0-9a-f]+$ && ${#h} == $(($1 * 2)) ]] || die "falha ao gerar segredo"
  printf '%s' "$h"
}

# Gera <saída> a partir do modelo só com builtins (read, printf, exec): nenhum segredo vira argv. Troca a linha
# inteira de cada chave do array associativo <nome> e o caminho padrão pela raiz. Falha se o arquivo já existir.
init_render() {
  local template=$1 out=$2 root=$3 line key fd n=0
  local -n subst=$4
  local -A seen=()
  set -o noclobber
  exec {fd}>"$out"
  set +o noclobber
  while IFS= read -r line || [[ -n "$line" ]]; do
    line=${line//"$REAL_ROOT"/"$root"}
    key=${line%%=*}
    if [[ "$line" == *=* && -n "${subst[$key]+x}" && -z "${seen[$key]+x}" ]]; then
      line="$key=${subst[$key]}"
      seen[$key]=1
      n=$((n + 1))
    fi
    printf '%s\n' "$line" >&"$fd"
  done <"$template"
  exec {fd}>&-
  ((n == ${#subst[@]})) || die "modelo $template sem todas as chaves de segredo ($n de ${#subst[@]})"
}

# Falha (ou Ctrl+C) no meio: remove o rascunho e só os arquivos publicados POR ESTE init (mesmo inode do rascunho).
# Uma config pela metade nunca fica para trás; uma config que já existia nunca é tocada.
init_cleanup() {
  local rc=$? f
  [[ -n "${INIT_STAGE:-}" ]] || return 0
  if ((rc != 0)) && ((!${INIT_DONE:-0})); then
    for f in app.env compose.env; do
      if [[ -e "$INIT_STAGE/$f" && "$INIT_STAGE/$f" -ef "$INIT_CFG/$f" ]]; then rm -f -- "$INIT_CFG/$f"; fi
    done
    printf 'init interrompido (código %s): nenhuma configuração ficou em %s\n' "$rc" "$INIT_CFG" >&2
  fi
  rm -rf -- "$INIT_STAGE"
}

cmd_init() {
  { set +x; } 2>/dev/null # nunca xtrace com segredo, mesmo se o chamador ligou
  local check=0 synthetic=0 real=1 root rel dirs=()
  [[ "${1:-}" == "--check" ]] && { check=1; shift; }
  (($# == 0)) || die "uso: homolog.sh init [--check]"
  root=$(realpath -ms -- "${PULSO_HOMOLOG_ROOT:-$REAL_ROOT}")
  if [[ "${PULSO_HOMOLOG_ALLOW_UNENCRYPTED:-}" == "1" && "${PULSO_HOMOLOG_SYNTHETIC:-}" == "1" ]]; then
    [[ "$root" != "$REAL_ROOT" ]] || die "modo sintético recusado em $REAL_ROOT: lá só o volume cifrado real"
    synthetic=1
    real=0
  fi
  say "== init ($( ((check)) && echo 'só conferência' || echo 'cria a estrutura'); raiz $root)"
  init_root_gate "$root"
  if ((synthetic)); then
    warn "$root SEM criptografia (só na validação sintética)"
  else
    init_volume_gate "$root"
  fi
  init_paths_gate "$root"
  ok "nenhum link simbólico, pgdata vazio ou ausente, nenhuma config existente"
  if ((real)) && swap_active; then
    if ((check)); then bad "swap ativo: o init real é recusado até sudo swapoff -a (os segredos gerados vão proteger dados reais)"
    else die "swap ativo: rode sudo swapoff -a antes (os segredos gerados vão proteger dados reais): nada foi criado"; fi
  elif ((real)); then
    ok "swap desligado"
  fi
  if ((check)); then
    ((FAILURES == 0)) || { say "init --check: ${FAILURES} bloqueio(s). Nada foi criado."; return 1; }
    say "init --check OK. Nada foi criado."
    return 0
  fi

  umask 077
  for rel in "${INIT_DIRS[@]}"; do
    dirs+=("$root/$rel")
    [[ -d "$root/$rel" ]] || mkdir -m 0700 -- "$root/$rel"
  done
  chmod 0700 -- "$root" "${dirs[@]}"
  init_paths_verify "$root" "$real"

  INIT_CFG="$root/config"
  INIT_DONE=0
  trap init_cleanup EXIT
  trap 'exit 130' INT TERM HUP
  INIT_STAGE=$(mktemp -d -- "$INIT_CFG/.init.XXXXXX") # rascunho no próprio volume cifrado, 0700
  local -A compose_secrets=() app_secrets=()
  compose_secrets[POSTGRES_PASSWORD]=$(init_hex 32)
  compose_secrets[PULSO_OWNER_PASSWORD]=$(init_hex 32)
  compose_secrets[PULSO_APP_PASSWORD]=$(init_hex 32)
  app_secrets[JWT_SECRET]=$(init_hex 32)
  app_secrets[WEBHOOK_BASIC_PASS]=$(init_hex 32)
  app_secrets[ADMIN_PASSWORD]=$(init_hex 12)
  init_render "$REPO/infra/homolog/compose.env.example" "$INIT_STAGE/compose.env" "$root" compose_secrets
  init_render "$REPO/infra/homolog/app.env.example" "$INIT_STAGE/app.env" "$root" app_secrets
  compose_secrets=() app_secrets=()
  chmod 0600 -- "$INIT_STAGE/compose.env" "$INIT_STAGE/app.env"
  sync -- "$INIT_STAGE/compose.env" "$INIT_STAGE/app.env"
  # Publicação sem sobrescrever (link(2) falha se o destino existir). compose.env por último: é ele que torna a
  # config utilizável (load, preflight); sem ele nada roda, e a limpeza acima remove o app.env publicado.
  ln -T -- "$INIT_STAGE/app.env" "$INIT_CFG/app.env"
  ln -T -- "$INIT_STAGE/compose.env" "$INIT_CFG/compose.env"
  INIT_DONE=1
  say "Criado em $INIT_CFG (modo 0600): compose.env e app.env com segredos novos (nenhum exibido)."
  say "Falta preencher à mão: PULSO_OFFSITE_DIR, PULSO_VAULT_RECIPIENTS, PULSO_NGROK_URL (compose.env)"
  say "e WEBHOOK_PUBLIC_URL (app.env). A senha do admin está em ADMIN_PASSWORD (app.env)."
}

# ---------------------------------------------------------------- mock-local
# PULSO_HOMOLOG_MOCK_LOCAL=1: pilha persistente no volume da A6 SÓ com provedor mock e dados sintéticos, antes da
# chave do Arede e do disco externo. Não é um atalho: o preflight inteiro roda; só 3 FALHAS que protegem dado real
# (hold do Docker, destinatários GPG, destino de fora) viram AVISO, e este gate acrescenta FALHAS próprias.
MOCK_LOCAL_MODE=0
# Chaves que, preenchidas, seriam credencial ou identidade real de canal. No mock-local todas ficam vazias.
REAL_CHANNEL_KEYS=(D360_API_KEY D360_WEBHOOK_SIGNING_SECRET D360_PHONE_NUMBER_ID D360_WABA_ID WA_BUSINESS_PHONE
  META_APP_ID META_APP_SECRET META_ACCESS_TOKEN META_PHONE_NUMBER_ID META_WABA_ID META_WEBHOOK_VERIFY_TOKEN)

ngrok_running() { pgrep -x ngrok >/dev/null 2>&1; }

# Todos os valores atribuídos a <chave> no arquivo, aceitando espaço antes, "export" e aspas (como o Compose lê).
env_values() {
  sed -nE "s/^[[:space:]]*(export[[:space:]]+)?$2[[:space:]]*=[[:space:]]*//p" "$1" |
    sed -E 's/[[:space:]]+#.*$//; s/^"(.*)"$/\1/; s/^'"'"'(.*)'"'"'$/\1/; s/[[:space:]]*$//'
}

tolerable() { # FALHA no preflight real; AVISO só no mock-local
  if ((MOCK_LOCAL_MODE)); then warn "$* [tolerado só no mock-local, sem dado real]"; else bad "$*"; fi
}

mock_local_gate() {
  local key value msg
  say "  -- mock-local (PULSO_HOMOLOG_MOCK_LOCAL=1): só mock e dados sintéticos"
  local flag
  for flag in PULSO_HOMOLOG_SYNTHETIC PULSO_HOMOLOG_ALLOW_UNENCRYPTED PULSO_HOMOLOG_SKIP_PREFLIGHT; do
    [[ -z "${!flag:-}" ]] || bad "$flag definido: o mock-local nunca combina com os atalhos da validação sintética"
  done
  # O volume da A6, com identidade completa (o mesmo gate do init), não só "algum LUKS2".
  if msg=$(init_volume_gate "$(realpath -m -- "$ROOT")" 2>&1); then ok "${msg#*OK      }"; else bad "${msg##*ERRO: }"; fi
  [[ "$(realpath -m -- "$ROOT")" == "$REAL_ROOT" ]] || bad "PULSO_HOMOLOG_ROOT=$ROOT: o mock-local só roda em $REAL_ROOT"
  [[ "$(envval "$ENV_FILE" PULSO_PROJECT)" == pulso-homolog ]] || bad "PULSO_PROJECT precisa ser pulso-homolog"
  [[ "$(realpath -m -- "$(envval "$ENV_FILE" PULSO_HOMOLOG_PGDATA_DIR)")" == "$REAL_ROOT/pgdata" ]] ||
    bad "PULSO_HOMOLOG_PGDATA_DIR precisa ser $REAL_ROOT/pgdata"
  value=$(env_values "$APP_ENV_FILE" WA_PROVIDER | sort -u | tr '\n' ' ')
  [[ "$value" == "mock " ]] && ok "WA_PROVIDER=mock (única atribuição)" || bad "WA_PROVIDER precisa ser só mock no app.env (achado: ${value:-vazio})"
  local filled=0
  for key in "${REAL_CHANNEL_KEYS[@]}"; do
    [[ -z "$(env_values "$APP_ENV_FILE" "$key" | tr -d '\n')" ]] && continue
    bad "$key preenchido no app.env: credencial ou identidade real proibida no mock-local"
    filled=1
  done
  ((filled)) || ok "nenhuma credencial nem identidade de canal real no app.env (${#REAL_CHANNEL_KEYS[@]} chaves vazias)"
  for key in WA_REAL_SEND_ENABLED D360_DIRECT_WEBHOOK_CONFIRMED; do
    [[ "$(env_values "$APP_ENV_FILE" "$key" | sort -u | tr '\n' ' ')" != *true* ]] || bad "$key=true no app.env"
  done
  if swap_active; then bad "swap ativo: o mock-local também exige swapoff (segredos da config e do banco em memória)"; fi
  if ngrok_running; then bad "ngrok em execução: o mock-local não abre túnel"; else ok "ngrok parado"; fi
  # Configuração EFETIVA que o Compose entrega aos contêineres (env_file + fixos), lida sem exibir valores.
  # Antes do build a tag está vazia e o Compose recusa a interpolação; a tag não muda o ambiente dos contêineres.
  local tag
  tag=$(envval "$ENV_FILE" PULSO_IMAGE_TAG)
  if msg=$(PULSO_IMAGE_TAG="${tag:-sem-build}" "${DC[@]}" --profile release --profile tools config --format json 2>/dev/null |
    python3 -I -c "$EFFECTIVE_CHECK" "$REAL_ROOT" "${REAL_CHANNEL_KEYS[@]}" 2>/dev/null); then
    while IFS= read -r line; do ok "$line"; done <<<"$msg"
  else
    while IFS= read -r line; do [[ "$line" == ok:* ]] && ok "${line#ok:}" || bad "${line#bad:}"; done <<<"${msg:-bad:docker compose config falhou}"
  fi
}

# Lê o JSON do `docker compose config` e só imprime conclusões (nunca valores). Saída != 0 se algo falhar.
EFFECTIVE_CHECK='
import json, sys
from urllib.parse import urlsplit
root, keys = sys.argv[1], sys.argv[2:]
try:
    cfg = json.load(sys.stdin)
except ValueError:
    print("bad:docker compose config falhou: configuração efetiva ilegível"); sys.exit(1)
bad = []
if cfg.get("name") != "pulso-homolog":
    bad.append("projeto do compose não é pulso-homolog")
app = [n for n in ("api", "worker", "migrate", "tools") if n in cfg["services"]]
for name in app:
    env = cfg["services"][name].get("environment") or {}
    if env.get("WA_PROVIDER") != "mock": bad.append(f"{name}: WA_PROVIDER efetivo não é mock")
    if env.get("WA_REAL_SEND_ENABLED") != "false": bad.append(f"{name}: WA_REAL_SEND_ENABLED efetivo não é false")
    if env.get("APP_ENV") != "production": bad.append(f"{name}: APP_ENV efetivo não é production (o receptor só fica desligado com mock em production)")
    if any((env.get(k) or "") != "" for k in keys): bad.append(f"{name}: credencial de canal real no ambiente efetivo")
    url = urlsplit((env.get("DATABASE_URL") or "").replace("+asyncpg", ""))
    if url.hostname != "postgres" or (url.port or 5432) != 5432: bad.append(f"{name}: DATABASE_URL não aponta para o postgres do projeto")
dev = (((cfg.get("volumes") or {}).get("pgdata") or {}).get("driver_opts") or {}).get("device")
if dev != root + "/pgdata": bad.append("volume pgdata não é o bind de " + root + "/pgdata")
for name, svc in cfg["services"].items():
    for port in svc.get("ports") or []:
        if port.get("published") and port.get("host_ip") != "127.0.0.1": bad.append(f"{name}: porta publicada fora do 127.0.0.1")
if bad:
    print("\n".join("bad:" + b for b in bad)); sys.exit(1)
print(f"ambiente efetivo de {len(app)} serviços: mock, T11 false, production (receptor desligado), sem credencial real, banco = postgres do projeto")
print("pgdata = bind de " + root + "/pgdata; todas as portas só em 127.0.0.1")
'

# ---------------------------------------------------------------- receive-only
# PULSO_HOMOLOG_RECEIVE_ONLY=1 (decisão do Victor, 10/11/2026, onboarding da coexistência concluído): 360dialog
# real SÓ para RECEBER webhooks no volume da A6. A T11 fica fechada (o compose fixa false) e o gate confere o
# ambiente efetivo. Tolera só a falta da chave do Arede e do destino fora da máquina (risco aceito: dado real com
# cópia única no LUKS). O hold do Docker continua obrigatório: uma atualização derrubaria o receptor.
RECEIVE_ONLY_MODE=0
META_KEYS=(META_APP_ID META_APP_SECRET META_ACCESS_TOKEN META_PHONE_NUMBER_ID META_WABA_ID META_WEBHOOK_VERIFY_TOKEN)

tolerable_copy() { # destinatários GPG e destino fora: AVISO no mock-local e no receive-only; FALHA nos outros
  if ((MOCK_LOCAL_MODE)); then warn "$* [tolerado só no mock-local, sem dado real]"
  elif ((RECEIVE_ONLY_MODE)); then warn "$* [RISCO ACEITO no receive-only: dado real com cópia única no LUKS]"
  else bad "$*"; fi
}

# Valor da chave só se houver exatamente uma atribuição (2 atribuições = ambíguo = recusado).
single_value() {
  local values
  values=$(env_values "$1" "$2")
  [[ -n "$values" && "$(wc -l <<<"$values")" -eq 1 ]] || return 1
  printf '%s' "$values"
}

receive_only_gate() {
  local key value msg flag phone waba pair
  say "  -- receive-only (PULSO_HOMOLOG_RECEIVE_ONLY=1): 360dialog só para receber; T11 fechada"
  for flag in PULSO_HOMOLOG_SYNTHETIC PULSO_HOMOLOG_ALLOW_UNENCRYPTED PULSO_HOMOLOG_SKIP_PREFLIGHT PULSO_HOMOLOG_MOCK_LOCAL; do
    [[ -z "${!flag:-}" ]] || bad "$flag definido: o receive-only não combina com outros modos"
  done
  if msg=$(init_volume_gate "$(realpath -m -- "$ROOT")" 2>&1); then ok "${msg#*OK      }"; else bad "${msg##*ERRO: }"; fi
  [[ "$(realpath -m -- "$ROOT")" == "$REAL_ROOT" ]] || bad "PULSO_HOMOLOG_ROOT=$ROOT: o receive-only só roda em $REAL_ROOT"
  [[ "$(envval "$ENV_FILE" PULSO_PROJECT)" == pulso-homolog ]] || bad "PULSO_PROJECT precisa ser pulso-homolog"
  [[ "$(realpath -m -- "$(envval "$ENV_FILE" PULSO_HOMOLOG_PGDATA_DIR)")" == "$REAL_ROOT/pgdata" ]] ||
    bad "PULSO_HOMOLOG_PGDATA_DIR precisa ser $REAL_ROOT/pgdata"
  for pair in WA_PROVIDER=d360 D360_BASE_URL=https://waba-v2.360dialog.io D360_CLIENT_TYPE=direct \
    D360_DIRECT_WEBHOOK_CONFIRMED=true WEBHOOK_BASIC_USER=pulso; do
    key=${pair%%=*}
    value=$(single_value "$APP_ENV_FILE" "$key") || value="<ausente ou repetido>"
    [[ "$value" == "${pair#*=}" ]] && ok "$pair (única atribuição)" || bad "$key precisa ser ${pair#*=}, uma única vez, no app.env"
  done
  # Segredos: só presença e tamanho mínimo, nunca o valor.
  value=$(single_value "$APP_ENV_FILE" D360_API_KEY) || value=""
  ((${#value} >= 20)) && ok "D360_API_KEY preenchida (uma atribuição; valor não exibido)" ||
    bad "D360_API_KEY vazia, curta ou repetida no app.env"
  [[ -z "$(env_values "$APP_ENV_FILE" D360_WEBHOOK_SIGNING_SECRET | tr -d '\n')" ]] ||
    bad "D360_WEBHOOK_SIGNING_SECRET preenchido: o cliente direto não usa HMAC"
  phone=$(single_value "$APP_ENV_FILE" D360_PHONE_NUMBER_ID) || phone=""
  waba=$(single_value "$APP_ENV_FILE" D360_WABA_ID) || waba=""
  # phone_number_id, WABA ID e o próprio telefone são coisas diferentes: nunca o mesmo valor.
  if [[ "$phone" =~ ^[0-9]{6,20}$ && "$waba" =~ ^[0-9]{6,20}$ ]]; then
    if [[ "$phone" == "$waba" ]]; then bad "D360_PHONE_NUMBER_ID igual a D360_WABA_ID: são identificadores diferentes"
    elif [[ "$phone" =~ ^55[0-9]{10,11}$ || "$waba" =~ ^55[0-9]{10,11}$ ]]; then
      bad "D360_PHONE_NUMBER_ID ou D360_WABA_ID parece um telefone (55 + DDD): use os ids do Hub, não o número"
    else ok "D360_PHONE_NUMBER_ID e D360_WABA_ID numéricos e distintos"; fi
  else
    bad "D360_PHONE_NUMBER_ID e D360_WABA_ID precisam ser numéricos, uma atribuição cada"
  fi
  for key in "${META_KEYS[@]}"; do
    [[ -z "$(env_values "$APP_ENV_FILE" "$key" | tr -d '\n')" ]] || bad "$key preenchido: o receive-only é só 360dialog"
  done
  [[ "$(env_values "$APP_ENV_FILE" WA_REAL_SEND_ENABLED | sort -u | tr '\n' ' ')" != *true* ]] || bad "WA_REAL_SEND_ENABLED=true no app.env"
  [[ "$NGROK_URL" =~ ^https://[a-z0-9.-]+$ ]] || bad "PULSO_NGROK_URL precisa ser https://<domínio fixo>, sem caminho"
  value=$(single_value "$APP_ENV_FILE" WEBHOOK_PUBLIC_URL) || value=""
  [[ -n "$NGROK_URL" && "$value" == "${NGROK_URL}/webhooks/whatsapp" ]] && ok "WEBHOOK_PUBLIC_URL = PULSO_NGROK_URL + /webhooks/whatsapp" ||
    bad "WEBHOOK_PUBLIC_URL precisa ser exatamente PULSO_NGROK_URL + /webhooks/whatsapp"
  if swap_active; then bad "swap ativo: com dado real o swap fica desligado"; fi
  local tag
  tag=$(envval "$ENV_FILE" PULSO_IMAGE_TAG)
  if msg=$(PULSO_IMAGE_TAG="${tag:-sem-build}" "${DC[@]}" --profile release --profile tools config --format json 2>/dev/null |
    python3 -I -c "$RECEIVE_CHECK" "$REAL_ROOT" "${META_KEYS[@]}" 2>/dev/null); then
    while IFS= read -r line; do ok "$line"; done <<<"$msg"
  else
    while IFS= read -r line; do [[ "$line" == ok:* ]] && ok "${line#ok:}" || bad "${line#bad:}"; done <<<"${msg:-bad:docker compose config falhou}"
  fi
}

# Igual ao EFFECTIVE_CHECK, para o receive-only: só conclusões, nunca valores.
RECEIVE_CHECK='
import json, sys
from urllib.parse import urlsplit
root, meta = sys.argv[1], sys.argv[2:]
try:
    cfg = json.load(sys.stdin)
except ValueError:
    print("bad:docker compose config falhou: configuração efetiva ilegível"); sys.exit(1)
bad = []
if cfg.get("name") != "pulso-homolog":
    bad.append("projeto do compose não é pulso-homolog")
app = [n for n in ("api", "worker", "migrate", "tools") if n in cfg["services"]]
want = {"WA_PROVIDER": "d360", "WA_REAL_SEND_ENABLED": "false", "APP_ENV": "production", "D360_CLIENT_TYPE": "direct",
        "D360_BASE_URL": "https://waba-v2.360dialog.io", "D360_DIRECT_WEBHOOK_CONFIRMED": "true"}
for name in app:
    env = cfg["services"][name].get("environment") or {}
    for key, value in want.items():
        if env.get(key) != value: bad.append(f"{name}: {key} efetivo não é {value}")
    if len(env.get("D360_API_KEY") or "") < 20: bad.append(f"{name}: D360_API_KEY efetiva vazia")
    if any((env.get(k) or "") != "" for k in meta): bad.append(f"{name}: credencial Meta no ambiente efetivo")
    url = urlsplit((env.get("DATABASE_URL") or "").replace("+asyncpg", ""))
    if url.hostname != "postgres" or (url.port or 5432) != 5432: bad.append(f"{name}: DATABASE_URL não aponta para o postgres do projeto")
dev = (((cfg.get("volumes") or {}).get("pgdata") or {}).get("driver_opts") or {}).get("device")
if dev != root + "/pgdata": bad.append("volume pgdata não é o bind de " + root + "/pgdata")
for name, svc in cfg["services"].items():
    for port in svc.get("ports") or []:
        if port.get("published") and port.get("host_ip") != "127.0.0.1": bad.append(f"{name}: porta publicada fora do 127.0.0.1")
if bad:
    print("\n".join("bad:" + b for b in bad)); sys.exit(1)
print(f"ambiente efetivo de {len(app)} serviços: d360 direct produção, T11 false, production, sem credencial Meta, banco = postgres do projeto")
print("pgdata = bind de " + root + "/pgdata; todas as portas só em 127.0.0.1")
'

cmd_preflight() {
  load
  local port free_gb docker_root holds auto compose_v
  say "== Pré-verificação da homologação ($ENV_FILE)"
  MOCK_LOCAL_MODE=0
  RECEIVE_ONLY_MODE=0
  [[ "${PULSO_HOMOLOG_MOCK_LOCAL:-}" != "1" ]] || { MOCK_LOCAL_MODE=1; mock_local_gate; }
  [[ "${PULSO_HOMOLOG_RECEIVE_ONLY:-}" != "1" ]] || { RECEIVE_ONLY_MODE=1; receive_only_gate; }
  [[ "$(stat -c %a "$ENV_FILE")" == "600" && "$(stat -c %a "$APP_ENV_FILE")" == "600" ]] &&
    ok "arquivos de config com modo 0600" || bad "compose.env/app.env precisam de modo 0600"
  encryption_gate
  local mount opts
  if mount=$(encrypted_mount "$ROOT"); then
    opts=$(findmnt -no OPTIONS --target "$ROOT")
    [[ ",$opts," == *,nodev,* && ",$opts," == *,nosuid,* ]] && ok "montagem $mount com nodev,nosuid" ||
      warn "montagem $mount sem nodev,nosuid (docs/HOMOLOGACAO_LOCAL.md §2.3)"
  fi
  # Swap fora do LUKS recebe páginas da memória (banco, decifragem do cofre, tmpfs). Na janela, desligado.
  if [[ -n "$(swapon --noheadings 2>/dev/null)" ]]; then
    bad "swap ativo ($(swapon --noheadings --show=NAME 2>/dev/null | tr '\n' ' ')): sudo swapoff -a no início da janela"
  else
    ok "swap desligado"
  fi
  # Processo do HOST que cai (gpg decifrando um backup, por exemplo) vira relatório do apport com a memória em
  # /var/crash, fora do LUKS. Contêineres não (ulimit core 0 e o apport não grava falhas de contêiner).
  if systemctl is-active --quiet apport 2>/dev/null; then
    warn "apport ativo: uma falha de processo do host grava memória em /var/crash (docs/HOMOLOGACAO_LOCAL.md §9)"
  else
    ok "apport inativo"
  fi
  if compgen -G "/var/crash/*.crash" >/dev/null; then
    warn "há relatórios em /var/crash: confira se algum é de gpg, psql ou docker antes da janela"
  fi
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
    tolerable "docker-ce/containerd.io sem apt-mark hold: uma atualização reinicia o Docker e derruba o receptor (incidente 07/11 14:00)"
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
  local recipients
  if recipients=$(recipient_list 2>&1); then
    ok "destinatários GPG: $(wc -l <<<"$recipients") fingerprints completos e válidos no chaveiro"
  else
    tolerable_copy "destinatários GPG: ${recipients##*ERRO: }"
  fi
  local why
  if [[ -n "$OFFSITE" && -d "$OFFSITE" && -w "$OFFSITE" ]]; then
    if why=$(offsite_independence); then ok "destino fora da máquina acessível e independente: $why"
    elif unencrypted_allowed; then warn "destino fora da máquina não independente ($why): só na validação sintética"
    else tolerable_copy "destino fora da máquina não independente: $why"; fi
  else
    tolerable_copy "PULSO_OFFSITE_DIR vazio ou indisponível"
  fi
  [[ "$NGROK_URL" == https://* ]] && ok "domínio fixo do ngrok definido" || warn "PULSO_NGROK_URL vazio (só necessário no pré-T0)"
  [[ "$(envval "$APP_ENV_FILE" WA_REAL_SEND_ENABLED)" != "true" ]] && ok "WA_REAL_SEND_ENABLED não é true no app.env (o compose fixa false)" ||
    bad "WA_REAL_SEND_ENABLED=true no app.env: remova (T11)"
  say "  INFO    WA_PROVIDER=$(envval "$APP_ENV_FILE" WA_PROVIDER) · D360_DIRECT_WEBHOOK_CONFIRMED=$(envval "$APP_ENV_FILE" D360_DIRECT_WEBHOOK_CONFIRMED) · EVENT_PROCESSOR_ENABLED=$(envval "$APP_ENV_FILE" EVENT_PROCESSOR_ENABLED)"
  if ((FAILURES > 0)); then say "Pré-verificação: ${FAILURES} falha(s)."; return 1; fi
  say "Pré-verificação OK."
}

strict_preflight() {
  if [[ "${PULSO_HOMOLOG_SKIP_PREFLIGHT:-}" == "1" ]]; then
    # Atalho SÓ da validação sintética (make homolog-check: pilha descartável, fora do volume real). Para a pilha
    # mock persistente use PULSO_HOMOLOG_MOCK_LOCAL=1, que roda o preflight inteiro.
    [[ "${PULSO_HOMOLOG_SYNTHETIC:-}" == "1" && "${PULSO_HOMOLOG_ALLOW_UNENCRYPTED:-}" == "1" ]] ||
      die "PULSO_HOMOLOG_SKIP_PREFLIGHT=1 só vale na validação sintética; para a pilha mock local: PULSO_HOMOLOG_MOCK_LOCAL=1"
    [[ "${PULSO_HOMOLOG_MOCK_LOCAL:-}" != "1" ]] || die "PULSO_HOMOLOG_SKIP_PREFLIGHT e PULSO_HOMOLOG_MOCK_LOCAL não se combinam"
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

# ---------- Exceção operacional: backup só no LUKS (decisão do Victor, 13/11/2026) ----------
# Sem o disco externo e sem as chaves GPG (A8/A9), a única cópia do banco fica no próprio volume cifrado. Só existe
# no receive-only, onde a cópia única no LUKS já é RISCO ACEITO (tolerable_copy), e NUNCA conta como backup
# oficial: latest_backup_age_min só olha backups/pulso-*.dump.gpg. O migrate só aceita a exceção com o arquivo
# nomeado em PULSO_HOMOLOG_LOCAL_BACKUP_EXCEPTION, atestado pelo restore-check-local, com menos de 60 min e com a
# frase digitada. Cada uso fica em logs/exceptions.log. Nada do dump passa pelo terminal, pelos logs do Docker
# (--log-driver none) ou por diretório fora do LUKS; as mensagens de erro do pg_dump/pg_restore, que podem citar
# valores, vão para logs/ no volume cifrado (0600).
LOCAL_BACKUP_DIR_NAME=backups-local
LOCAL_BACKUP_MAX_AGE_S=3600
LOCAL_BACKUP_PHRASE="MIGRAR SEM COPIA FORA DA MAQUINA"
# Só recebem linhas enquanto o webhook está aberto (T11 fechada, processador desligado): no restore-check-local o
# banco em uso pode ter MAIS linhas que o backup, nunca menos. Nas demais tabelas a contagem é exata.
APPEND_ONLY_TABLES=" webhook_events webhook_raw_bodies audit_logs "
TABLE_TOTAL_SQL="SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'r'"
# Uma linha por tabela do schema public com a contagem exata (não a estatística). Não lê conteúdo.
TABLE_COUNTS_SQL="SELECT c.relname || ' ' || (xpath('/row/n/text()', query_to_xml(format('SELECT count(*) AS n FROM public.%I', c.relname), false, true, '')))[1]::text FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'r' ORDER BY c.relname"
# Impressão digital do schema: colunas, tipos, nulos, padrões, restrições e índices (sem dono nem privilégio). As
# linhas saem do banco e são normalizadas e resumidas (SHA-256) pelo SCHEMA_FINGERPRINT_PY.
SCHEMA_LINES_SQL="SELECT concat_ws('|', 'col', table_name, column_name, data_type, is_nullable, column_default) FROM information_schema.columns WHERE table_schema = 'public' UNION ALL SELECT concat_ws('|', 'con', conrelid::regclass::text, conname, contype, pg_get_constraintdef(oid)) FROM pg_constraint WHERE connamespace = 'public'::regnamespace UNION ALL SELECT concat_ws('|', 'idx', tablename, indexdef) FROM pg_indexes WHERE schemaname = 'public'"
# Uma ÚNICA reescrita, comprovada equivalente (13/11/2026: 42 de 535 linhas, todas desta forma): o Postgres guarda
# "x = ANY ((ARRAY['a'::character varying, ...])::text[])" e, ao restaurar o dump, reescreve como
# "x = ANY (ARRAY[('a'::character varying)::text, ...])" (cast do array inteiro → cast de cada elemento). Só vale
# quando TODOS os elementos são literais 'texto'::character varying e o cast é exatamente ::text[]; tipos,
# operadores, constantes, parênteses e predicados fora desse trecho nunca são alterados.
SCHEMA_FINGERPRINT_PY='
import hashlib, re, sys
ITEM = r"'"'"'(?:[^'"'"']|'"'"''"'"')*'"'"'::character varying"
ARRAY_CAST = re.compile(r"\(ARRAY\[(" + ITEM + r"(?:, " + ITEM + r")*)\]\)::text\[\]")
ONE = re.compile(ITEM)
def rewrite(m):
    return "ARRAY[" + ", ".join("(" + item + ")::text" for item in ONE.findall(m.group(1))) + "]"
lines = sorted(ARRAY_CAST.sub(rewrite, line) for line in sys.stdin.read().splitlines() if line)
if not lines:
    sys.exit("schema vazio")
print(hashlib.sha256("\n".join(lines).encode()).hexdigest())
'
# Estado operacional dos destinatários, comparado só por hash (nenhum valor sai do banco).
RECIPIENTS_MD5_SQL="SELECT md5(coalesce(string_agg(concat_ws('|', id, campaign_id, contact_id, status, attempts, wamid, last_error_code, last_error_title, pricing_category, deferred_count, endpoint_used, next_attempt_at, locked_at), ',' ORDER BY id), '')) FROM campaign_recipients"
# Fila parada: nenhuma reserva ou POST autorizado ('sending', locked_at), nenhum 'unknown' e nenhuma campanha running.
SEND_IDLE_SQL="SELECT (SELECT count(*) FROM campaign_recipients WHERE status IN ('sending', 'unknown') OR locked_at IS NOT NULL) || ' ' || (SELECT count(*) FROM campaigns WHERE status = 'running')"

local_backup_dir() { printf '%s/%s' "$REAL_ROOT" "$LOCAL_BACKUP_DIR_NAME"; }

# stdin: linhas do SCHEMA_LINES_SQL → SHA-256 do schema normalizado (falha se vazio).
schema_fingerprint() { python3 -I -c "$SCHEMA_FINGERPRINT_PY"; }

# Para cada contêiner do projeto em execução: "<nome> <CHAVE>=<valor>" SÓ da T11 e do escopo do go-live. O resto
# do ambiente (segredos) só passa pelo pipe e nunca é impresso. Os testes substituem esta função.
container_send_env() {
  local project cid name
  project=$(envval "$ENV_FILE" PULSO_PROJECT)
  for cid in $(docker ps -q --filter "label=com.docker.compose.project=${project}"); do
    name=$(docker inspect -f '{{.Name}}' "$cid")
    docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$cid" |
      awk -v n="${name#/}" -F= '$1 == "WA_REAL_SEND_ENABLED" || $1 == "WA_SEND_CAMPAIGN_IDS" {print n " " $0}'
  done
}

# A T11 fechada nos contêineres que estão rodando de verdade, não só na configuração: nenhum com
# WA_REAL_SEND_ENABLED diferente de false, nenhum com escopo de go-live, e o worker com false explícito.
real_send_closed_gate() {
  local lines open worker
  lines=$(container_send_env) || die "não foi possível ler o ambiente dos contêineres do projeto"
  open=$(awk '{k = substr($2, 1, index($2, "=") - 1); v = substr($2, index($2, "=") + 1)}
    (k == "WA_REAL_SEND_ENABLED" && v != "false") || (k == "WA_SEND_CAMPAIGN_IDS" && v != "") {print $1 ":" k}' <<<"$lines")
  [[ -z "$open" ]] || die "T11 aberta ou go-live ativo em contêiner em execução: $(tr '\n' ' ' <<<"$open")"
  for worker in $(awk '$1 ~ /-worker-[0-9]+$/ {print $1}' <<<"$lines" | sort -u) \
    $(docker_running_workers); do
    grep -qx "$worker WA_REAL_SEND_ENABLED=false" <<<"$lines" ||
      die "worker $worker sem WA_REAL_SEND_ENABLED=false explícito: T11 não comprovada"
  done
  ok "T11 fechada nos contêineres em execução (worker com WA_REAL_SEND_ENABLED=false, sem escopo de go-live)"
}

# Workers do projeto em execução (nome), para exigir a T11 explícita mesmo se a variável faltar no ambiente.
docker_running_workers() {
  docker ps --filter "label=com.docker.compose.project=$(envval "$ENV_FILE" PULSO_PROJECT)" \
    --filter "label=com.docker.compose.service=worker" --format '{{.Names}}'
}

send_idle_gate() {
  local idle
  idle=$(psql_admin "$SEND_IDLE_SQL") || die "não foi possível conferir a fila de envio"
  [[ "$idle" == "0 0" ]] ||
    die "fila não está parada (linhas sending/unknown/locked_at e campanhas running: $idle): nada foi feito"
  ok "fila parada: nenhuma linha sending, unknown ou com POST autorizado; nenhuma campanha running"
}

# Tudo o que a exceção exige, conferido de novo a cada comando (o estado pode mudar entre eles).
local_backup_gate() {
  local flag dir
  [[ "${PULSO_HOMOLOG_RECEIVE_ONLY:-}" == "1" ]] ||
    die "backup local é exceção do receive-only (PULSO_HOMOLOG_RECEIVE_ONLY=1); fora dele use homolog.sh backup"
  for flag in PULSO_HOMOLOG_SYNTHETIC PULSO_HOMOLOG_ALLOW_UNENCRYPTED PULSO_HOMOLOG_SKIP_PREFLIGHT PULSO_HOMOLOG_MOCK_LOCAL; do
    [[ -z "${!flag:-}" ]] || die "$flag definido: o backup local não se combina com outros modos"
  done
  [[ "$(realpath -m -- "$ROOT")" == "$REAL_ROOT" ]] || die "PULSO_HOMOLOG_ROOT=$ROOT: o backup local só vale em $REAL_ROOT"
  init_volume_gate "$REAL_ROOT" # o volume da A6, montado e com a identidade completa (morre se não for)
  FAILURES=0
  encryption_gate
  ((FAILURES == 0)) || die "caminhos de dados fora do volume cifrado: backup local recusado"
  dir=$(local_backup_dir)
  [[ ! -L "$dir" ]] || die "$dir é link simbólico"
  (umask 077 && mkdir -p -- "$dir")
  [[ "$(realpath -e -- "$dir")" == "$dir" ]] || die "$dir tem link simbólico num componente"
  [[ "$(stat -c %u -- "$dir")" == "$EUID" ]] || die "$dir não pertence ao usuário atual"
  chmod 0700 -- "$dir"
  [[ "$(encrypted_mount "$dir")" == "$(encrypted_mount "$REAL_ROOT")" ]] || die "$dir fora do volume cifrado"
  real_send_closed_gate
  send_idle_gate
}

# Caminho canônico de um backup local, conferido: em backups-local, nome pulso-<UTC>.local.dump, SHA-256 confere.
local_backup_file() {
  local file dir
  dir=$(local_backup_dir)
  file=$(realpath -e -- "$1" 2>/dev/null) || die "arquivo não encontrado: $1"
  [[ "$(dirname -- "$file")" == "$dir" && "$(basename -- "$file")" =~ ^pulso-[0-9]{8}T[0-9]{6}Z\.local\.dump$ ]] ||
    die "esperado um pulso-<UTC>.local.dump em $dir (recebido: $1)"
  [[ -f "$file" && -f "$file.sha256" && ! -L "$file.sha256" ]] || die "sem $file.sha256: integridade não verificável"
  (cd "$dir" && sha256sum -c --quiet "$(basename -- "$file").sha256" >/dev/null 2>&1) ||
    die "SHA-256 não confere: $(basename -- "$file") está corrompido ou foi trocado"
  printf '%s' "$file"
}

# Índice do dump (só nomes de objetos, nunca dados), lido num contêiner sem rede, só leitura e sem log.
dump_toc() {
  docker run --rm --network none --read-only --log-driver none \
    --mount type=bind,source="$1",destination=/backup.dump,readonly "$PG_IMAGE" pg_restore --list /backup.dump 2>/dev/null
}

cmd_backup_local() {
  load
  local_backup_gate
  local dir ts out err db started toc listed tables
  dir=$(local_backup_dir)
  ts=$(date -u +%Y%m%dT%H%M%SZ)
  out="$dir/pulso-${ts}.local.dump"
  err="$REAL_ROOT/logs/backup-local-${ts}.err"
  db=$(envval "$ENV_FILE" POSTGRES_DB)
  started=$(date +%s)
  # pg_dump -Fc: um snapshot único e consistente. O fluxo vai do pipe do exec direto ao arquivo 0600 no LUKS; nada
  # passa pelo terminal. Autenticação pelo socket local do contêiner: nenhuma senha.
  if ! (umask 077 && "${DC[@]}" exec -T postgres pg_dump -U pulso_admin -d "$db" -Fc --no-password >"$out.partial" 2>"$err"); then
    rm -f -- "$out.partial"
    die "pg_dump falhou: nada foi gravado (mensagens em $err, no volume cifrado)"
  fi
  [[ -s "$out.partial" ]] || { rm -f -- "$out.partial"; die "pg_dump vazio: nada foi gravado"; }
  # Completo: o índice lê o arquivo até o fim e tem os dados de todas as tabelas do banco em uso.
  toc=$(dump_toc "$out.partial") || { rm -f -- "$out.partial"; die "dump ilegível ou truncado: nada foi gravado"; }
  listed=$(grep -c ' TABLE DATA public ' <<<"$toc" || true)
  tables=$(psql_admin "$TABLE_TOTAL_SQL")
  [[ "$listed" == "$tables" ]] || { rm -f -- "$out.partial"; die "dump incompleto: dados de $listed de $tables tabelas"; }
  mv -- "$out.partial" "$out"
  (cd "$dir" && sha256sum "$(basename -- "$out")" >"$(basename -- "$out").sha256")
  chmod 0400 -- "$out" "$out.sha256"
  [[ -s "$err" ]] || rm -f -- "$err"
  warn "backup LOCAL: única cópia, no próprio volume da homologação. NÃO há proteção fora da máquina."
  say "Backup local: $out ($(du -h -- "$out" | cut -f1), $tables tabelas, $(($(date +%s) - started)) s)"
  say "Próximo passo obrigatório: homolog.sh restore-check-local $out"
}

# Tabelas fora de APPEND_ONLY_TABLES batem exatamente; as append-only podem ter mais linhas em uso, nunca menos.
compare_table_counts() { # compare_table_counts <restaurado> <em uso>
  local restored=$1 live=$2 table n live_n bad=0
  [[ "$(awk '{print $1}' <<<"$restored")" == "$(awk '{print $1}' <<<"$live")" ]] || { warn "conjunto de tabelas diferente"; bad=1; }
  while read -r table n; do
    [[ -n "$table" ]] || continue
    live_n=$(awk -v t="$table" '$1 == t {print $2}' <<<"$live")
    if [[ -z "$live_n" ]]; then
      warn "tabela $table só existe no backup"; bad=1
    elif [[ "$APPEND_ONLY_TABLES" == *" $table "* ]]; then
      ((live_n >= n)) || { warn "$table: $n linhas no backup e $live_n em uso (menos em uso)"; bad=1; }
    elif [[ "$live_n" != "$n" ]]; then
      warn "$table: $n linhas no backup e $live_n em uso"; bad=1
    fi
  done <<<"$restored"
  return "$bad"
}

cmd_restore_check_local() {
  load
  local_backup_gate
  local file sha ts err name started elapsed ready v_rev v_counts v_tables v_schema v_rec l_counts l_tables l_schema l_rec
  file=$(local_backup_file "${1:?informe o arquivo pulso-<UTC>.local.dump}") || exit 1
  sha=$(cut -d' ' -f1 <"$file.sha256")
  ts=$(date -u +%Y%m%dT%H%M%SZ)
  err="$REAL_ROOT/logs/restore-check-local-${ts}.err"
  name="pulso-homolog-restore-$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')"
  RESTORE_CONTAINER=$name
  trap 'docker rm -f "$RESTORE_CONTAINER" >/dev/null 2>&1 || true' EXIT
  # Postgres isolado: sem rede, dados só em RAM (tmpfs), sem log do Docker, o dump montado somente leitura. Nada
  # restaurado toca o disco e nada passa por stdin/stdout. Mesma imagem do Postgres em uso.
  docker run -d --name "$name" --network none --log-driver none \
    --mount type=tmpfs,destination=/var/lib/postgresql/data,tmpfs-size="${PULSO_RESTORE_TMPFS:-4g}" \
    --mount type=bind,source="$file",destination=/backup.dump,readonly \
    -e POSTGRES_PASSWORD=restore -e POSTGRES_DB=restore "$PG_IMAGE" >/dev/null || die "Postgres descartável não subiu"
  ready=0
  for _ in $(seq 1 60); do docker exec "$name" pg_isready -U postgres -d restore >/dev/null 2>&1 && { ready=1; break; }; sleep 1; done
  ((ready)) || die "Postgres descartável não ficou pronto"
  started=$(date +%s)
  # Restauração efetiva, não só o índice: tabelas, dados, índices e restrições (FK e CHECK validados na carga),
  # numa única transação; qualquer erro aborta.
  if ! (umask 077 && docker exec "$name" pg_restore -U postgres -d restore --no-owner --no-acl --exit-on-error \
    --single-transaction /backup.dump >/dev/null 2>"$err"); then
    die "pg_restore falhou: este backup NÃO serve para recuperação (mensagens em $err, no volume cifrado)"
  fi
  [[ -s "$err" ]] || rm -f -- "$err"
  elapsed=$(($(date +%s) - started))
  rq() { docker exec "$RESTORE_CONTAINER" psql -U postgres -d restore -X -v ON_ERROR_STOP=1 -Atc "$1"; }
  v_rev=$(rq "SELECT version_num FROM alembic_version")
  v_counts=$(rq "$COUNTS_SQL")
  v_tables=$(rq "$TABLE_COUNTS_SQL")
  v_schema=$(rq "$SCHEMA_LINES_SQL" | schema_fingerprint) || die "impressão digital do schema restaurado"
  v_rec=$(rq "$RECIPIENTS_MD5_SQL")
  l_counts=$(psql_admin "$COUNTS_SQL")
  l_tables=$(psql_admin "$TABLE_COUNTS_SQL")
  l_schema=$(psql_admin "$SCHEMA_LINES_SQL" | schema_fingerprint) || die "impressão digital do schema em uso"
  l_rec=$(psql_admin "$RECIPIENTS_MD5_SQL")
  say "Restaurado em ${elapsed} s: $(grep -c . <<<"$v_tables") tabelas"
  say "Backup (revisão, eventos, bytes, divergentes, mensagens): $v_counts"
  say "Em uso                                                  : $l_counts"
  [[ -n "$v_rev" && "$v_rev" == "${l_counts%% *}" ]] || die "revisão do backup (${v_rev:-?}) diferente do banco em uso"
  [[ "$(cut -d' ' -f4 <<<"$v_counts")" == "0" ]] || die "bytes de webhook com SHA-256 divergente no backup"
  [[ "$v_schema" == "$l_schema" ]] || die "schema restaurado diferente do banco em uso"
  [[ "$v_rec" == "$l_rec" ]] || die "destinatários de campanha diferentes do banco em uso: refaça o backup-local"
  compare_table_counts "$v_tables" "$l_tables" || die "contagens por tabela divergentes: o backup não é atestado"
  (
    umask 077
    {
      say "atestado=restore-check-local"
      say "verificado_utc=$(utc)"
      say "arquivo=$(basename -- "$file")"
      say "sha256=$sha"
      say "revisao=$v_rev"
      say "contagens=$v_counts"
      say "tabelas=$(grep -c . <<<"$v_tables")"
      say "schema_sha256=$v_schema"
      say "destinatarios_md5=$v_rec"
      say "restaurado_em_s=$elapsed"
      say "fora_da_maquina=NAO"
    } >"$file.verified.partial"
  )
  mv -- "$file.verified.partial" "$file.verified"
  chmod 0400 -- "$file.verified"
  ok "restauração efetiva e comparação com o banco em uso OK; atestado: $file.verified"
  say "O Postgres descartável é apagado agora (dados só em RAM)."
}

# Exceção do migrate. Confere de novo o volume, a T11 e a fila; o arquivo (lugar, nome e SHA-256); o atestado do
# MESMO SHA; a idade (< 60 min); que schema e destinatários não mudaram desde o atestado; e a frase digitada.
local_backup_exception() { # local_backup_exception <arquivo>
  local file sha cert age_s phrase l_schema l_rec
  local_backup_gate
  file=$(local_backup_file "$1") || exit 1
  sha=$(cut -d' ' -f1 <"$file.sha256")
  cert="$file.verified"
  [[ -f "$cert" && ! -L "$cert" ]] || die "exceção recusada: $(basename -- "$file") sem atestado do restore-check-local"
  if ! grep -qx 'atestado=restore-check-local' "$cert" || ! grep -qx "sha256=$sha" "$cert"; then
    die "exceção recusada: o atestado não corresponde a este arquivo"
  fi
  (($(stat -c %Y -- "$cert") >= $(stat -c %Y -- "$file"))) || die "exceção recusada: atestado anterior ao arquivo"
  age_s=$(($(date +%s) - $(stat -c %Y -- "$file")))
  ((age_s >= 0 && age_s < LOCAL_BACKUP_MAX_AGE_S)) ||
    die "exceção recusada: backup local com $((age_s / 60)) min (precisa ter menos de $((LOCAL_BACKUP_MAX_AGE_S / 60)))"
  l_schema=$(psql_admin "$SCHEMA_LINES_SQL" | schema_fingerprint) || die "exceção recusada: impressão digital do schema"
  grep -qx "schema_sha256=$l_schema" "$cert" || die "exceção recusada: o schema mudou desde o atestado"
  l_rec=$(psql_admin "$RECIPIENTS_MD5_SQL")
  grep -qx "destinatarios_md5=$l_rec" "$cert" ||
    die "exceção recusada: destinatários mudaram desde o atestado; refaça backup-local e restore-check-local"
  warn "EXCEÇÃO: migration com backup SÓ no LUKS ($(basename -- "$file"), $((age_s / 60)) min). NÃO há cópia fora da máquina."
  phrase="$LOCAL_BACKUP_PHRASE $(basename -- "$file")"
  { true <&3; } 2>/dev/null || die "exceção recusada: sem o stdin do operador (fd 3) para a confirmação"
  confirm "$phrase"
  (umask 077 && printf '%s migrate exceção=backup-local arquivo=%s sha256=%s idade_min=%s usuario=%s\n' \
    "$(utc)" "$(basename -- "$file")" "$sha" "$((age_s / 60))" "$(id -un)" >>"$REAL_ROOT/logs/exceptions.log")
  ok "exceção confirmada e registrada em $REAL_ROOT/logs/exceptions.log"
}

cmd_migrate() {
  # A frase da exceção é lida do stdin ORIGINAL (fd 3), guardado antes de qualquer docker: o `compose up` e o
  # `compose exec -T` repassam o stdin ao contêiner e engoliriam a resposta (como no restore).
  if [[ -n "${PULSO_HOMOLOG_LOCAL_BACKUP_EXCEPTION:-}" ]]; then
    # A exceção é do receive-only: só o preflight completo desse modo (receive_only_gate) tolera a falta do GPG e
    # do destino fora. Sem ele o preflight é o oficial e os exige; recusa já, antes de qualquer docker.
    [[ "${PULSO_HOMOLOG_RECEIVE_ONLY:-}" == "1" ]] ||
      die "a exceção de backup local só vale no receive-only: rode com PULSO_HOMOLOG_RECEIVE_ONLY=1 (nada foi iniciado)"
    exec 3<&0 </dev/null
  fi
  strict_preflight
  "${DC[@]}" up -d --no-build --wait postgres
  local events
  events=0
  if [[ "$(psql_admin "SELECT to_regclass('public.webhook_events') IS NOT NULL")" == "t" ]]; then
    events=$(psql_admin "SELECT count(*) FROM webhook_events")
  fi
  if ((events > 0)) && (($(latest_backup_age_min) > BACKUP_MAX_AGE_MIN)); then
    # Padrão: sem backup oficial recente, recusa. A exceção só vale nomeada, atestada e digitada.
    [[ -n "${PULSO_HOMOLOG_LOCAL_BACKUP_EXCEPTION:-}" ]] ||
      die "banco com ${events} evento(s) e sem backup dos últimos ${BACKUP_MAX_AGE_MIN} min: rode homolog.sh backup antes"
    local_backup_exception "$PULSO_HOMOLOG_LOCAL_BACKUP_EXCEPTION"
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

# Pacote de configuração: o MÍNIMO para reerguer a pilha em outra máquina e abrir o dump (senhas dos papéis do
# banco, JWT, Basic do webhook, chave da 360dialog quando houver). Lista fechada: nada de cache, sessão, log, CA
# do Caddy (regenerável) ou temporário. RECOVERY.txt diz de qual commit, imagem e revisão do schema ele é.
CONFIG_FILES=(config/compose.env config/app.env)

write_config_bundle() { # write_config_bundle <saída.config.tar.gpg> <nome do dump>
  local out=$1 dump=$2 stage f
  for f in "${CONFIG_FILES[@]}"; do [[ -f "$ROOT/$f" ]] || die "configuração ausente: $ROOT/$f"; done
  stage=$(mktemp -d "$ROOT/tmp/config-bundle.XXXXXX") # no volume cifrado (0700); só metadados, sem segredo
  {
    say "Pulso — pacote de configuração da homologação (NÃO contém o banco; o dump é o arquivo ao lado)"
    say "criado_utc=$(utc)"
    say "dump=$dump"
    say "commit=$(git -C "$REPO" rev-parse HEAD 2>/dev/null || echo desconhecido)"
    say "image_tag=$(envval "$ENV_FILE" PULSO_IMAGE_TAG)"
    say "alembic=$(psql_admin "SELECT version_num FROM alembic_version" 2>/dev/null || echo desconhecido)"
    say "project=$(envval "$ENV_FILE" PULSO_PROJECT)"
    say "root=$ROOT"
    say "destinatarios=$(tr '\n' ' ' <<<"$(recipient_list)")"
    say "arquivos=${CONFIG_FILES[*]}"
    (cd "$ROOT" && sha256sum "${CONFIG_FILES[@]}")
  } >"$stage/RECOVERY.txt"
  tar --create --sort=name --owner=0 --group=0 --numeric-owner --mode=u=rw,go= --mtime=@0 \
    -C "$ROOT" "${CONFIG_FILES[@]}" -C "$stage" RECOVERY.txt | encrypt_to "$out.partial"
  rm -rf "$stage"
  mv "$out.partial" "$out"
}

cmd_backup() {
  load
  offsite_ready
  local ts out cfg started db f
  load_recipients # falha cedo: destinatários inválidos não gastam um pg_dump
  ts=$(date -u +%Y%m%dT%H%M%SZ)
  out="$ROOT/backups/pulso-${ts}.dump.gpg"
  cfg="$ROOT/backups/pulso-${ts}.config.tar.gpg"
  db=$(envval "$ENV_FILE" POSTGRES_DB)
  started=$(date +%s)
  "${DC[@]}" exec -T postgres pg_dump -U pulso_admin -d "$db" -Fc | encrypt_to "$out.partial"
  mv "$out.partial" "$out"
  write_config_bundle "$cfg" "$(basename "$out")"
  for f in "$out" "$cfg"; do
    verify_recipients "$f"
    (cd "$ROOT/backups" && sha256sum "$(basename "$f")" >"$(basename "$f").sha256")
  done
  mkdir -p "$OFFSITE/backups"
  cp "$out" "$out.sha256" "$cfg" "$cfg.sha256" "$OFFSITE/backups/"
  sync
  for f in "$out" "$cfg"; do
    (cd "$OFFSITE/backups" && sha256sum -c --quiet "$(basename "$f").sha256") ||
      die "cópia fora da máquina não confere: $(basename "$f")"
  done
  LAST_BACKUP=$out
  say "Backup cifrado para ${#REC[@]} chaves: $out ($(du -h "$out" | cut -f1)) + configuração $(basename "$cfg"), $(($(date +%s) - started)) s; cópias conferidas em $OFFSITE/backups/"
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
  q=$COUNTS_SQL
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

# ---------------------------------------------------------------- restauração real (docs/HOMOLOGACAO_LOCAL.md §8.1)

COUNTS_SQL="SELECT (SELECT version_num FROM alembic_version) || ' ' || (SELECT count(*) FROM webhook_events) || ' ' || (SELECT count(*) FROM webhook_raw_bodies) || ' ' || (SELECT count(*) FROM webhook_raw_bodies WHERE encode(sha256(body), 'hex') <> sha256) || ' ' || (SELECT count(*) FROM messages)"

# Confirmação humana: lida do stdin ORIGINAL do operador, guardado no fd 3 pelo comando. Os comandos do Docker
# rodam com stdin em /dev/null: `docker compose exec -T` repassa o stdin ao contêiner e engoliria a resposta.
confirm() { # confirm <frase exata>
  local phrase
  read -r -u 3 -p "Digite $1 para continuar: " phrase || die "confirmação não digitada: nada foi alterado"
  [[ "$phrase" == "$1" ]] || die "confirmação não digitada: nada foi alterado"
}

psql_on() { "${DC[@]}" exec -T postgres psql -U pulso_admin -d "$1" -v ON_ERROR_STOP=1 -Atc "$2"; }

# Backup íntegro e que ESTA máquina consegue abrir: o SHA-256 gravado ao lado confere, o arquivo foi cifrado para
# todas as chaves e há uma chave privada aqui que o decifra. O pg_restore --list lê o dump inteiro num contêiner
# descartável sem rede e sem disco: nada decifrado é gravado.
verify_backup_file() {
  local file=$1
  [[ -f "$file" && "$file" == *.dump.gpg ]] || die "esperado um arquivo pulso-*.dump.gpg existente: $file"
  [[ -f "$file.sha256" ]] || die "sem $file.sha256: integridade não verificável, nada foi alterado"
  (cd "$(dirname "$file")" && sha256sum -c --quiet "$(basename "$file").sha256") ||
    die "SHA-256 não confere: $file está corrompido ou foi trocado"
  verify_recipients "$file"
  gpg --batch --quiet --decrypt "$file" 2>/dev/null |
    docker run --rm -i --network none --read-only "$PG_IMAGE" pg_restore --list >/dev/null ||
    die "não foi possível decifrar e ler $file aqui (chave privada ausente ou dump inválido)"
  ok "backup íntegro (SHA-256), cifrado para ${#REC[@]} chaves e decifrável nesta máquina"
}

# O destino é o banco da HOMOLOGAÇÃO e só ele: projeto, contêiner, volume e diretório conferidos, no volume cifrado.
# Nunca o Postgres de desenvolvimento (disparador-db), os bancos de teste, o do E2E ou os de outros projetos.
restore_target_gate() {
  local project pgdir cid name volume device
  FAILURES=0
  encryption_gate >&2
  ((FAILURES == 0)) || die "volume sem criptografia: restauração recusada"
  project=$(envval "$ENV_FILE" PULSO_PROJECT)
  if [[ "${PULSO_HOMOLOG_SYNTHETIC:-}" == "1" ]]; then
    [[ "$project" == pulso-hcheck-* ]] || die "validação sintética só restaura em projeto pulso-hcheck-*: $project"
  else
    [[ "$project" == "pulso-homolog" ]] || die "PULSO_PROJECT=$project: a restauração só vale para pulso-homolog"
  fi
  pgdir=$(realpath -m -- "$(envval "$ENV_FILE" PULSO_HOMOLOG_PGDATA_DIR)")
  [[ "$pgdir" == "$(realpath -m -- "$ROOT")/"* ]] || die "PULSO_HOMOLOG_PGDATA_DIR fora de $ROOT"
  cid=$("${DC[@]}" ps -q postgres)
  [[ -n "$cid" ]] || die "o Postgres da homologação não está rodando"
  name=$(docker inspect -f '{{.Name}}' "$cid")
  [[ "$name" == "/${project}-postgres-1" ]] || die "contêiner inesperado: $name"
  [[ "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$cid")" == "$project" ]] ||
    die "o contêiner $name não pertence ao projeto $project"
  volume=$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}' "$cid")
  [[ "$volume" == "${project}_pgdata" ]] || die "dados do Postgres em volume inesperado: ${volume:-nenhum}"
  device=$(docker volume inspect -f '{{.Options.device}}' "$volume")
  [[ "$(realpath -m -- "$device")" == "$pgdir" ]] || die "o volume $volume aponta para $device, não para $pgdir"
  ok "destino: $name, volume $volume em $pgdir"
}

restore_abort() { # antes da troca: o banco em uso não foi tocado
  say "Falhou antes da troca: $1. Apagando o banco temporário $RESTORE_NEW e religando api e worker." >&2
  psql_on postgres "DROP DATABASE IF EXISTS \"$RESTORE_NEW\"" >/dev/null || true
  "${DC[@]}" up -d --no-build --wait --wait-timeout 180 api worker >&2 || true
  die "restauração interrompida; o banco em uso continua o mesmo (backup prévio: $RESTORE_PRE)"
}

restore_rollback_hint() { # depois da troca: o banco anterior está preservado com outro nome
  say "Falhou DEPOIS da troca: $1." >&2
  say "O banco anterior está intacto como $RESTORE_PREV. Para voltar a ele:" >&2
  say "  docker compose ... stop api worker" >&2
  say "  psql -d postgres: ALTER DATABASE \"$RESTORE_DB\" RENAME TO \"${RESTORE_DB}_failed_$RESTORE_TS\";" >&2
  say "                    ALTER DATABASE \"$RESTORE_PREV\" WITH ALLOW_CONNECTIONS true; ALTER DATABASE \"$RESTORE_PREV\" RENAME TO \"$RESTORE_DB\";" >&2
  say "  infra/homolog/homolog.sh up" >&2
  die "restauração incompleta: siga o procedimento acima (docs/HOMOLOGACAO_LOCAL.md §8.1)"
}

cmd_restore() {
  load
  local file=${1:?informe o arquivo pulso-*.dump.gpg} mode=${2:-} db base free need dbsize dumpsize
  local before head rev counts live acl_old acl_new enc collate ctype settings code beat
  [[ -z "$mode" || "$mode" == --dry-run ]] || die "uso: homolog.sh restore <arquivo.dump.gpg> [--dry-run]"
  exec 3<&0 </dev/null
  file=$(realpath -m -- "$file")
  base=$(basename "$file")
  db=$(envval "$ENV_FILE" POSTGRES_DB)
  say "== Restauração de $base no banco $db da homologação"
  if [[ "$mode" == --dry-run ]]; then
    restore_target_gate
    verify_backup_file "$file"
    cmd_restore_check "$file"
    say "Ensaio concluído: o banco da homologação NÃO foi alterado."
    return
  fi
  "${DC[@]}" up -d --no-build --wait postgres >&2 # na recuperação de uma máquina nova, o banco está vazio e parado
  restore_target_gate
  verify_backup_file "$file"
  dbsize=$(psql_on postgres "SELECT pg_database_size('$db')")
  dumpsize=$(stat -c %s "$file")
  free=$(df -B1 --output=avail "$ROOT" | tail -1 | tr -dc 0-9)
  need=$((dbsize + dumpsize * 8 + 1073741824)) # backup prévio + banco novo (dump comprimido ~8x) + 1 GiB
  ((free > need)) || die "espaço insuficiente em $ROOT: $((free >> 20)) MiB livres, preciso de $((need >> 20)) MiB"
  before=$(psql_on "$db" "$COUNTS_SQL" 2>/dev/null || echo "vazio")
  say "Banco em uso agora (revisão, eventos, bytes, divergentes, mensagens): $before"
  say "O que vai acontecer:"
  say "  1. backup cifrado do estado atual (com cópia fora da máquina);"
  say "  2. api e worker parados: a entrada do webhook responde 502, nunca 200 (eventos desse intervalo podem se perder);"
  say "  3. $base restaurado num banco NOVO e validado (revisão = head da imagem, bytes com SHA-256 conferido);"
  say "  4. troca de nomes: o banco atual fica preservado, sem conexões, como ${db}_prev_<horário>;"
  say "  5. pilha religada e conferida (saúde, entrada 401, heartbeat, contagens)."
  confirm "RESTAURAR $base"

  RESTORE_TS=$(date -u +%Y%m%d%H%M%S)
  RESTORE_DB=$db
  RESTORE_NEW="${db}_restore_${RESTORE_TS}"
  RESTORE_PREV="${db}_prev_${RESTORE_TS}"
  say "1/5 Backup do estado atual"
  cmd_backup
  RESTORE_PRE=$LAST_BACKUP
  say "2/5 Parando api e worker"
  "${DC[@]}" stop --timeout 60 api worker >&2
  ! "${DC[@]}" ps --status running --services | grep -Eqx 'api|worker' || restore_abort "api ou worker continuam rodando"

  say "3/5 Restaurando em $RESTORE_NEW"
  read -r enc collate ctype <<<"$(psql_on postgres "SELECT pg_encoding_to_char(encoding) || ' ' || datcollate || ' ' || datctype FROM pg_database WHERE datname = '$db'")"
  settings=$(psql_on postgres "SELECT count(*) FROM pg_db_role_setting s JOIN pg_database d ON d.oid = s.setdatabase WHERE d.datname = '$db'")
  [[ "$settings" == "0" ]] || restore_abort "o banco atual tem configurações próprias (ALTER DATABASE SET): restauração manual"
  # Mesmo dono, codificação, collation e privilégios do banco criado pelo infra/postgres/prod-init/10-roles.sh.
  psql_on postgres "CREATE DATABASE \"$RESTORE_NEW\" OWNER pulso_owner TEMPLATE template0 ENCODING '$enc' LC_COLLATE '$collate' LC_CTYPE '$ctype'" >/dev/null ||
    restore_abort "não foi possível criar $RESTORE_NEW"
  psql_on postgres "REVOKE ALL ON DATABASE \"$RESTORE_NEW\" FROM PUBLIC; GRANT CONNECT, TEMPORARY ON DATABASE \"$RESTORE_NEW\" TO pulso_app" >/dev/null ||
    restore_abort "privilégios do banco novo"
  if ! gpg --batch --quiet --decrypt "$file" |
    "${DC[@]}" exec -T postgres pg_restore -U pulso_admin -d "$RESTORE_NEW" --exit-on-error --single-transaction; then
    restore_abort "pg_restore falhou"
  fi

  say "4/5 Validando $RESTORE_NEW antes da troca"
  head=$("${DC[@]}" run --rm --no-deps -T migrate heads 2>/dev/null | awk '/\(head\)/{print $1}')
  rev=$(psql_on "$RESTORE_NEW" "SELECT version_num FROM alembic_version") || restore_abort "sem alembic_version"
  [[ -n "$head" && "$rev" == "$head" ]] ||
    restore_abort "revisão do backup ($rev) diferente do head da imagem (${head:-?}): api e worker recusariam iniciar"
  counts=$(psql_on "$RESTORE_NEW" "$COUNTS_SQL") || restore_abort "contagens"
  [[ "$(cut -d' ' -f4 <<<"$counts")" == "0" ]] || restore_abort "bytes de webhook com SHA-256 divergente"
  acl_old=$(psql_on postgres "SELECT datacl::text FROM pg_database WHERE datname = '$db'")
  acl_new=$(psql_on postgres "SELECT datacl::text FROM pg_database WHERE datname = '$RESTORE_NEW'")
  [[ "$acl_old" == "$acl_new" ]] || restore_abort "privilégios do banco diferentes ($acl_old ≠ $acl_new)"
  [[ "$(psql_on "$RESTORE_NEW" "SELECT has_table_privilege('pulso_app', 'webhook_events', 'INSERT') AND NOT has_database_privilege('pulso_app', current_database(), 'CREATE')")" == "t" ]] ||
    restore_abort "pulso_app sem os privilégios esperados"
  ok "revisão $rev (head), contagens: $counts"

  say "5/5 Trocando os bancos e religando a pilha"
  psql_on postgres "ALTER DATABASE \"$db\" WITH ALLOW_CONNECTIONS false" >/dev/null || restore_abort "bloquear conexões"
  psql_on postgres "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE datname = '$db' AND pid <> pg_backend_pid()" >/dev/null
  if ! psql_on postgres "BEGIN; ALTER DATABASE \"$db\" RENAME TO \"$RESTORE_PREV\"; ALTER DATABASE \"$RESTORE_NEW\" RENAME TO \"$db\"; COMMIT;" >/dev/null; then
    psql_on postgres "ALTER DATABASE \"$db\" WITH ALLOW_CONNECTIONS true" >/dev/null || true
    restore_abort "troca de nomes"
  fi
  "${DC[@]}" up -d --no-build --wait --wait-timeout 180 >&2 || restore_rollback_hint "a pilha não ficou saudável"
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 -X POST "http://127.0.0.1:${INGRESS_PORT}/webhooks/whatsapp" || echo 000)
  [[ "$code" == "401" ]] || restore_rollback_hint "entrada do webhook respondeu $code (esperado 401)"
  beat=0
  for _ in $(seq 1 30); do
    beat=$(psql_on "$db" "SELECT count(*) FROM system_status WHERE key LIKE 'worker:%' AND updated_at > clock_timestamp() - interval '90 seconds'" 2>/dev/null || echo 0)
    [[ "$beat" =~ ^[1-9] ]] && break
    sleep 2
  done
  [[ "$beat" =~ ^[1-9] ]] || restore_rollback_hint "nenhum heartbeat de worker"
  "${DC[@]}" run --rm -T migrate current 2>/dev/null | grep -q '(head)' || restore_rollback_hint "migrate current fora do head"
  live=$(psql_on "$db" "$COUNTS_SQL")
  [[ "${live%% *}" == "$rev" && "$(cut -d' ' -f4 <<<"$live")" == "0" ]] || restore_rollback_hint "banco em uso inesperado: $live"
  (($(cut -d' ' -f2 <<<"$live") >= $(cut -d' ' -f2 <<<"$counts"))) || restore_rollback_hint "eventos a menos que o backup"
  say "Restauração concluída: $base em $db (revisão $rev). Agora: $live"
  say "Banco anterior preservado, sem conexões, como $RESTORE_PREV; backup dele: $RESTORE_PRE"
  say "Depois de conferir no painel: infra/homolog/homolog.sh restore-drop-previous $RESTORE_PREV"
}

cmd_restore_drop_previous() {
  load
  local name=${1:?informe o banco ${POSTGRES_DB:-pulso}_prev_<horário>} db
  exec 3<&0 </dev/null
  db=$(envval "$ENV_FILE" POSTGRES_DB)
  [[ "$name" =~ ^${db}_prev_[0-9]{14}$ ]] || die "só apaga bancos ${db}_prev_<14 dígitos> criados pelo restore"
  [[ "$(psql_on postgres "SELECT count(*) FROM pg_database WHERE datname = '$name'")" == "1" ]] || die "$name não existe"
  confirm "APAGAR $name"
  psql_on postgres "DROP DATABASE \"$name\"" >/dev/null
  say "$name apagado."
}

# Recupera o pacote de configuração num diretório NOVO do volume cifrado (nunca sobre a config em uso). Não lê a
# config atual: serve também numa máquina nova, depois de montar o volume (docs/HOMOLOGACAO_LOCAL.md §8.2).
cmd_config_restore() {
  local file=${1:?informe o arquivo pulso-*.config.tar.gpg} dest=${2:?informe um diretório novo no volume cifrado}
  local members expected f
  ROOT=${PULSO_HOMOLOG_ROOT:-/mnt/pulso-homolog}
  APP_ENV_FILE=/dev/null
  [[ -f "$file" && "$file" == *.config.tar.gpg ]] || die "esperado um arquivo pulso-*.config.tar.gpg existente: $file"
  [[ -f "$file.sha256" ]] || die "sem $file.sha256: integridade não verificável"
  (cd "$(dirname "$file")" && sha256sum -c --quiet "$(basename "$file").sha256") || die "SHA-256 não confere: $file"
  [[ ! -e "$dest" ]] || die "$dest já existe: escolha um diretório novo (nada foi alterado)"
  require_encrypted_dest "$dest"
  members=$(gpg --batch --quiet --decrypt "$file" | tar --list | sort) || die "não foi possível decifrar $file aqui"
  expected=$(printf '%s\n' "${CONFIG_FILES[@]}" RECOVERY.txt | sort)
  [[ "$members" == "$expected" ]] || die "conteúdo inesperado no pacote: $(tr '\n' ' ' <<<"$members")"
  (umask 077 && mkdir -p "$dest")
  gpg --batch --quiet --decrypt "$file" | tar --extract --no-same-owner --no-same-permissions -C "$dest"
  chmod 0700 "$dest" "$dest/config"
  for f in "${CONFIG_FILES[@]}"; do chmod 0600 "$dest/$f"; done
  (cd "$dest" && grep -E '^[0-9a-f]{64}  config/' RECOVERY.txt | sha256sum -c --quiet) || die "arquivos recuperados não conferem com o RECOVERY.txt"
  say "Configuração recuperada em $dest (modo 0600, SHA-256 conferido):"
  sed -n 's/^\(criado_utc\|dump\|commit\|image_tag\|alembic\|root\)=/  \1=/p' "$dest/RECOVERY.txt"
  say "Próximo passo (§8.2): conferir PULSO_HOMOLOG_ROOT e os caminhos, mover para $ROOT/config, build no commit acima e restore do dump."
}

manifest() { echo "$ROOT/vault/MANIFEST.tsv"; }

cmd_vault_store() {
  load
  offsite_ready
  local src=${1:?informe o arquivo baixado do Hub} expected=${2:?informe o SHA-256 anotado logo após o download}
  local sha size orig enc
  [[ -f "$src" ]] || die "arquivo não encontrado: $src"
  is_encrypted "$src" || unencrypted_allowed ||
    warn "$src está em disco SEM cifra: o original já passou por lá (§7.1). Guardo assim mesmo; registre o incidente"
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
  require_encrypted_dest "$dest"
  mkdir -p "$dest"
  src="$OFFSITE/vault/${sha}.json.gpg"
  [[ -f "$src" ]] || src="$ROOT/vault/encrypted/${sha}.json.gpg"
  [[ -f "$src" ]] || die "nenhuma cópia cifrada de ${sha}"
  gpg --batch --quiet --yes --output "$dest/${sha}.json" --decrypt "$src"
  [[ "$(sha_of "$dest/${sha}.json")" == "$sha" ]] || die "arquivo recuperado não confere"
  chmod 0400 "$dest/${sha}.json"
  say "Recuperado de $src em $dest/${sha}.json (SHA-256 conferido)."
}

# A8: cópia cifrada do cabeçalho LUKS do volume da A6 no destino de fora (docs/HOMOLOGACAO_LOCAL.md §2.4). Roda como o
# usuário (o gpg usa o chaveiro dele); só o cryptsetup e a leitura do cabeçalho pedem sudo. O cabeçalho em claro só
# existe num tmpfs (/dev/shm), com o swap desligado, e é apagado na saída. Nada é exibido além de nomes e SHA-256.
cmd_luks_header_backup() {
  { set +x; } 2>/dev/null
  load
  local uuid name out sha_plain sha_round
  ((EUID != 0)) || die "rode como o seu usuário, sem sudo: o gpg precisa do seu chaveiro (o sudo é pedido só para o cryptsetup)"
  ! swap_active || die "swap ativo: o cabeçalho passaria por memória que pode ir para disco sem cifra (sudo swapoff -a)"
  FAILURES=0
  encryption_gate
  ((FAILURES == 0)) || die "volume da homologação fora do lugar"
  offsite_ready
  load_recipients
  [[ "$(findmnt -no FSTYPE --target /dev/shm)" == tmpfs ]] || die "/dev/shm não é tmpfs"
  sudo test -f "$LUKS_FILE" -a ! -L "$LUKS_FILE" || die "$LUKS_FILE não é o arquivo-contêiner da A6"
  uuid=$(sudo cryptsetup luksUUID "$LUKS_FILE")
  [[ "${uuid,,}" == "${LUKS_UUID,,}" ]] || die "$LUKS_FILE tem UUID $uuid; esperado $LUKS_UUID (A6): nada foi copiado"
  HEADER_TMP=$(sudo mktemp -d /dev/shm/pulso-luks-header.XXXXXX)
  A8_PARTIAL=""
  trap 'sudo rm -rf -- "$HEADER_TMP"; [[ -z "$A8_PARTIAL" ]] || rm -f -- "$A8_PARTIAL"' EXIT
  trap 'exit 130' INT TERM HUP
  sudo cryptsetup luksHeaderBackup "$LUKS_FILE" --header-backup-file "$HEADER_TMP/header"
  [[ "$(sudo cryptsetup luksUUID "$HEADER_TMP/header")" == "$uuid" ]] || die "a cópia do cabeçalho não tem o UUID do volume"
  sha_plain=$(sudo sha256sum "$HEADER_TMP/header" | cut -d' ' -f1)
  # Recuperação ANTES de copiar (uma cópia inválida nunca chega ao destino), sem tocar no volume: a cópia + a frase
  # atual destrancam o contêiner. --test-passphrase não cria mapeamento, --readonly não grava, e --header faz o
  # cryptsetup usar a cópia, não o cabeçalho do arquivo real.
  say "  Digite a frase do volume da homologação (prova a recuperação pela cópia; nada é alterado):"
  sudo cryptsetup open --test-passphrase --readonly --header "$HEADER_TMP/header" "$LUKS_FILE" ||
    die "a cópia do cabeçalho com a frase atual NÃO abre o contêiner: nada foi copiado"
  ok "a cópia do cabeçalho com a frase atual abre o contêiner (sem montar nem gravar)"
  name="pulso-homolog.luksheader.$(date -u +%Y%m%dT%H%M%SZ).gpg"
  (umask 077 && mkdir -p "$OFFSITE/luks")
  out="$OFFSITE/luks/$name"
  [[ ! -e "$out" ]] || die "$out já existe"
  A8_PARTIAL="$out.partial"
  sudo cat "$HEADER_TMP/header" | encrypt_to "$out.partial"
  mv -n -- "$out.partial" "$out"
  A8_PARTIAL=""
  verify_recipients "$out"
  (cd "$OFFSITE/luks" && sha256sum "$name" >"$name.sha256" && sync && sha256sum -c --quiet "$name.sha256") ||
    die "SHA-256 da cópia no destino de fora não confere"
  # Ida e volta: decifra com a chave do Victor só para um pipe (nunca para disco) e compara com o original.
  sha_round=$(gpg --batch --quiet --decrypt "$out" | sha256sum | cut -d' ' -f1)
  [[ "$sha_round" == "$sha_plain" ]] || die "a cópia cifrada não decifra para o mesmo cabeçalho"
  ok "cópia cifrada para ${#REC[@]} chaves; SHA-256 conferido no destino e na ida e volta"
  printf '%s\t%s\t%s\t%s\n' "$(utc)" "$name" "$(sha_of "$out")" "$uuid" >>"$OFFSITE/luks/INDEX.tsv"
  sync
  say "Cabeçalho guardado: $out (+ .sha256; INDEX.tsv). O temporário em /dev/shm é apagado agora."
  say "Trocou a frase (luksChangeKey)? Faça uma cópia nova e destrua as antigas: uma cópia antiga + a frase antiga abrem o volume."
}

cmd_encryption_check() {
  local dir=${1:?informe o diretório} mount
  if mount=$(encrypted_mount "$dir"); then
    say "OK: $dir está na montagem $mount, origem $(findmnt -no SOURCE --target "$dir") (dm-crypt LUKS2)"
  else
    say "NÃO: $dir não está num volume dm-crypt LUKS2 montado (origem: $(findmnt -no SOURCE --target "$dir" 2>/dev/null || echo '?'))"
    return 1
  fi
}

cmd_ngrok() {
  load
  [[ "${PULSO_HOMOLOG_MOCK_LOCAL:-}" != "1" ]] || die "mock-local: nenhum túnel público"
  [[ "${PULSO_HOMOLOG_SKIP_PREFLIGHT:-}" != "1" ]] || die "PULSO_HOMOLOG_SKIP_PREFLIGHT: nenhum túnel público"
  strict_preflight # o túnel só abre com o preflight inteiro aprovado (receive-only ou completo)
  [[ "$(envval "$APP_ENV_FILE" WA_PROVIDER)" != mock ]] || die "WA_PROVIDER=mock: o receptor está desligado; não há o que expor pelo ngrok"
  [[ "$NGROK_URL" == https://* ]] || die "defina PULSO_NGROK_URL (domínio fixo da conta) em $ENV_FILE"
  "${DC[@]}" ps --format '{{.Service}} {{.Health}}' | grep -q '^web healthy' || die "pilha fora do ar: homolog.sh up antes"
  say "Abrindo ${NGROK_URL} → 127.0.0.1:${INGRESS_PORT} (só POST /webhooks/whatsapp passa). Ctrl+C fecha o túnel."
  exec ngrok http "127.0.0.1:${INGRESS_PORT}" --url "$NGROK_URL" \
    --traffic-policy-file "$REPO/infra/homolog/ngrok-policy.yml"
}

cmd_single_send_authorize() { load; "${DC[@]}" run --rm tools python -m scripts.single_send authorize "$@"; }
cmd_single_send_show() { load; "${DC[@]}" run --rm tools python -m scripts.single_send show; }
cmd_single_send_revoke() { load; "${DC[@]}" run --rm tools python -m scripts.single_send revoke "$@"; }

# Campanha restrita (docs/HOMOLOGACAO_LOCAL.md §6.2): allowlist, no máximo 3 envios, T11 só no executor.
# check/authorize/events/show/revoke rodam no tools (sem saída para a internet, T11 fechada).
RC=(python -m scripts.restricted_campaign)
cmd_campaign_check() { load; "${DC[@]}" run --rm --no-deps tools "${RC[@]}" check "$@"; }
cmd_campaign_authorize() { load; "${DC[@]}" run --rm --no-deps tools "${RC[@]}" authorize "$@"; }
cmd_campaign_events() { load; "${DC[@]}" run --rm --no-deps tools "${RC[@]}" events "$@"; }
cmd_campaign_show() { load; "${DC[@]}" run --rm --no-deps tools "${RC[@]}" show "$@"; }
cmd_campaign_revoke() { load; "${DC[@]}" run --rm --no-deps tools "${RC[@]}" revoke "$@"; }

cmd_campaign_run() {
  load
  local phrase
  "${DC[@]}" ps --format '{{.Service}} {{.Health}}' | grep -q '^postgres healthy' || die "banco fora do ar"
  say "ATENÇÃO: abre a trava T11 (WA_REAL_SEND_ENABLED=true) SÓ num contêiner descartável, para a campanha"
  say "restrita autorizada: só os números da allowlist, no máximo 3 envios contados no banco. api e worker"
  say "continuam com a trava fechada. Desfecho desconhecido NUNCA é repetido. Procedimento: HOMOLOGACAO_LOCAL §6.2."
  read -r -p "Digite ABRIR T11 PARA A CAMPANHA RESTRITA para continuar: " phrase
  [[ "$phrase" == "ABRIR T11 PARA A CAMPANHA RESTRITA" ]] || die "confirmação não digitada: nada foi enviado"
  "${DC[@]}" run --rm --no-deps -e WA_REAL_SEND_ENABLED=true worker "${RC[@]}" run "$@"
}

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

# Go-live controlado (docs/HOMOLOGACAO_LOCAL.md §6.3): o worker permanente envia SÓ a campanha informada
# (WA_SEND_CAMPAIGN_IDS), com o processador operacional ligado e o histórico de fora. api e web não mudam.
GOLIVE_OVERRIDE="$REPO/infra/homolog/golive.override.yml"

golive_campaign_arg() { # golive_campaign_arg "$@" → GOLIVE_ID e GOLIVE_RATE
  GOLIVE_ID="" GOLIVE_RATE=1
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --campaign) GOLIVE_ID=${2:-}; shift 2 ;;
      --rate) GOLIVE_RATE=${2:-}; shift 2 ;;
      *) die "argumento desconhecido: $1" ;;
    esac
  done
  [[ "$GOLIVE_ID" =~ ^[1-9][0-9]*$ ]] || die "informe --campaign com o ID numérico da campanha aprovada"
  [[ "$GOLIVE_RATE" =~ ^(0\.[1-9]|[1-9])$|^[1-9]\.[0-9]$ ]] || die "--rate aceita de 0.1 a 9.9 msg/s"
}

# Só leitura. Imprime contagens (nunca telefones) e devolve 1 se algo impede o go-live.
golive_check() {
  local id=$1 row others pending
  row=$(psql_admin "SELECT status || ' ' || wa_provider FROM campaigns WHERE id = $id") || die "consulta falhou"
  [[ -n "$row" ]] || { bad "campanha $id não existe"; return 1; }
  say "campanha $id: $row"
  psql_admin "SELECT '  ' || status || ': ' || count(*) FROM campaign_recipients WHERE campaign_id = $id GROUP BY status ORDER BY status"
  others=$(psql_admin "SELECT count(*) FROM campaigns WHERE id <> $id AND status IN ('scheduled','running','paused')")
  pending=$(psql_admin "SELECT count(*) FROM campaign_recipients r JOIN campaigns c ON c.id = r.campaign_id WHERE c.id <> $id AND r.status IN ('queued','sending','deferred','unknown')")
  local failures=0
  [[ "$row" == "scheduled d360" || "$row" == "running d360" ]] || { bad "a campanha precisa estar agendada ou em andamento, provedor d360"; failures=1; }
  [[ "$others" == "0" ]] || { bad "$others outra(s) campanha(s) agendada(s), em andamento ou pausada(s)"; failures=1; }
  [[ "$pending" == "0" ]] || { bad "$pending linha(s) executáveis em outras campanhas"; failures=1; }
  [[ "$failures" == "0" ]] && ok "nenhuma outra campanha executável; campanha $id pode entrar no go-live"
  return "$failures"
}

cmd_golive_check() { load; golive_campaign_arg "$@"; golive_check "$GOLIVE_ID"; }

cmd_golive_on() {
  load
  golive_campaign_arg "$@"
  local phrase
  "${DC[@]}" ps --format '{{.Service}} {{.Health}}' | grep -q '^postgres healthy' || die "banco fora do ar"
  golive_check "$GOLIVE_ID" || die "go-live recusado: nada foi alterado"
  say "ATENÇÃO: recria o worker PERMANENTE com a trava T11 aberta (WA_REAL_SEND_ENABLED=true) SÓ para a campanha"
  say "$GOLIVE_ID, ritmo até $GOLIVE_RATE msg/s, processador operacional ligado (histórico de fora). api e web não"
  say "mudam. Rollback: homolog.sh golive-off. Procedimento: docs/HOMOLOGACAO_LOCAL.md §6.3."
  read -r -p "Digite ABRIR T11 PARA A CAMPANHA $GOLIVE_ID para continuar: " phrase
  [[ "$phrase" == "ABRIR T11 PARA A CAMPANHA $GOLIVE_ID" ]] || die "confirmação não digitada: nada foi alterado"
  PULSO_GOLIVE_CAMPAIGN_IDS="$GOLIVE_ID" PULSO_GOLIVE_RATE="$GOLIVE_RATE" \
    "${DC[@]}" -f "$GOLIVE_OVERRIDE" up -d --no-build --no-deps --wait --wait-timeout 180 worker
  "${DC[@]}" ps worker
}

cmd_golive_off() {
  load
  say "Recriando o worker sem o override do go-live: T11 fechada (WA_REAL_SEND_ENABLED=false)."
  "${DC[@]}" up -d --no-build --no-deps --wait --wait-timeout 180 worker
  "${DC[@]}" ps worker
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
    backup-local) cmd_backup_local "$@" ;;
    restore-check-local) cmd_restore_check_local "$@" ;;
    restore-check) cmd_restore_check "$@" ;;
    restore) cmd_restore "$@" ;;
    restore-drop-previous) cmd_restore_drop_previous "$@" ;;
    config-restore) cmd_config_restore "$@" ;;
    encryption-check) cmd_encryption_check "$@" ;;
    luks-header-backup) cmd_luks_header_backup "$@" ;;
    vault-store) cmd_vault_store "$@" ;;
    vault-verify) cmd_vault_verify "$@" ;;
    vault-restore) cmd_vault_restore "$@" ;;
    ngrok) cmd_ngrok "$@" ;;
    single-send-authorize) cmd_single_send_authorize "$@" ;;
    single-send) cmd_single_send "$@" ;;
    single-send-show) cmd_single_send_show "$@" ;;
    single-send-revoke) cmd_single_send_revoke "$@" ;;
    campaign-check) cmd_campaign_check "$@" ;;
    campaign-authorize) cmd_campaign_authorize "$@" ;;
    campaign-run) cmd_campaign_run "$@" ;;
    campaign-events) cmd_campaign_events "$@" ;;
    campaign-show) cmd_campaign_show "$@" ;;
    campaign-revoke) cmd_campaign_revoke "$@" ;;
    golive-check) cmd_golive_check "$@" ;;
    golive-on) cmd_golive_on "$@" ;;
    golive-off) cmd_golive_off "$@" ;;
    *) sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed '$d; s/^# \{0,1\}//'; [[ -z "$cmd" ]] || exit 2 ;;
  esac
}

# Só executa quando chamado como programa; os testes carregam as funções com `source`.
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then main "$@"; fi
