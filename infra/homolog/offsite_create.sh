#!/usr/bin/env bash
# A9 do B3: prepara o disco EXTERNO dedicado à cópia independente da homologação (LUKS2 com OUTRA frase).
# Procedimento e motivos: docs/HOMOLOGACAO_LOCAL.md §3.4. Autorizações: docs/auditoria/B3_ARMAZENAMENTO_CIFRADO.md §9.
#
# Uso:
#   infra/homolog/offsite_create.sh                       lista os discos e diz por que cada um é aceito ou recusado
#                                                         (só leitura, sem root)
#   sudo infra/homolog/offsite_create.sh --inspect <id>   inspeção só de leitura: assinaturas, partições, processos
#   sudo infra/homolog/offsite_create.sh --run <id>       A9: APAGA o disco e cria o volume (só com a autorização
#                                                         específica do Victor para ESTE número de série)
#   <id> é SEMPRE um caminho estável /dev/disk/by-id/usb-… (nunca /dev/sdX, que muda a cada conexão).
#
# Nunca escolhe um disco sozinho. Recusa: discos internos (NVMe, SATA), o disco do sistema e de qualquer montagem
# da máquina, partições, disco montado, em uso por dm/swap/processo, só leitura, sem número de série ou pequeno demais.
# Antes de apagar, mostra modelo, tamanho, série e o que há no disco, e exige o número de série digitado e a frase
# FORMATAR <série>. Não apaga nada se uma etapa falhar; mostra o estado e como desfazer.
set -euo pipefail

NAME=pulso-offsite
MAPPER="/dev/mapper/$NAME"
MNT=/mnt/pulso-offsite
MIN_GIB=${PULSO_OFFSITE_MIN_GIB:-32}
HOMOLOG_FILE=/var/lib/pulso-homolog/pulso-homolog.luks
SUBDIRS=(backups vault luks)
BYID=/dev/disk/by-id # fixo (os testes trocam depois do source; não há variável de ambiente)

say() { printf '%s\n' "$*"; }
ok() { printf '  OK      %s\n' "$*"; }
die() {
  printf 'ERRO: %s\n' "$*" >&2
  exit 1
}

# ---------------------------------------------------------------- sondagem (só leitura; os testes substituem)

dev_field() { { lsblk -dbno "$2" "$1" 2>/dev/null || true; } | head -1 | sed 's/^[[:space:]]*//; s/[[:space:]]*$//'; }
dev_children() { { lsblk -lnpo PATH "$1" 2>/dev/null || true; } | tail -n +2; }
dev_mounts() { { lsblk -nro MOUNTPOINTS "$1" 2>/dev/null || true; } | grep -v '^$' || true; }
dev_holders() {
  local name=${1##*/} h
  for h in /sys/block/"$name"/holders/* /sys/block/"$name"/"$name"*/holders/*; do [[ -e "$h" ]] && printf '%s\n' "${h##*/}"; done
  return 0
}
swap_devices() { tail -n +2 /proc/swaps | cut -d' ' -f1; }
# Discos físicos sob QUALQUER montagem da máquina (/, /boot, /var/lib com o arquivo da homologação, o volume
# cifrado, que sobe por dm → loop → arquivo no mesmo disco de /): nunca são candidatos.
system_disks() {
  local src
  while read -r src; do
    [[ "$src" == /dev/* ]] || continue
    { lsblk -sno PATH,TYPE "$src" 2>/dev/null || true; } | awk '$2=="disk"{print $1}'
  done < <(findmnt -rno SOURCE | sed 's/\[.*//' | sort -u)
}

# ---------------------------------------------------------------- avaliação

# avaliar <id>: preenche DEV e REFUSE (motivos de recusa); não altera nada.
evaluate() {
  local id=$1 tran rm hotplug type size serial ro child sys swap holders mounts
  REFUSE=()
  DEV=""
  if [[ "$id" != "$BYID"/* ]]; then
    REFUSE+=("use o caminho estável /dev/disk/by-id/usb-…, não $id")
    return 0
  fi
  [[ -L "$id" ]] || { REFUSE+=("$id não existe (disco conectado?)"); return 0; }
  [[ "${id##*/}" == usb-* ]] || REFUSE+=("${id##*/} não é um disco USB (o prefixo precisa ser usb-)")
  [[ "${id##*/}" != *-part[0-9]* ]] || REFUSE+=("${id##*/} é uma partição: use o disco inteiro")
  DEV=$(readlink -f -- "$id")
  type=$(dev_field "$DEV" TYPE)
  tran=$(dev_field "$DEV" TRAN)
  rm=$(dev_field "$DEV" RM)
  hotplug=$(dev_field "$DEV" HOTPLUG)
  size=$(dev_field "$DEV" SIZE)
  serial=$(dev_field "$DEV" SERIAL)
  ro=$(dev_field "$DEV" RO)
  [[ "$type" == disk ]] || REFUSE+=("$DEV é $type, não um disco inteiro")
  [[ "$DEV" != /dev/nvme* && "$DEV" != /dev/loop* && "$DEV" != /dev/dm-* && "$DEV" != /dev/zram* ]] ||
    REFUSE+=("$DEV é interno ou virtual")
  [[ "$tran" == usb ]] || REFUSE+=("transporte ${tran:-?}: só usb é aceito")
  [[ "$rm" == 1 || "$hotplug" == 1 ]] || REFUSE+=("$DEV não é removível (RM=$rm, HOTPLUG=$hotplug)")
  [[ "$ro" == 0 ]] || REFUSE+=("$DEV está só leitura")
  [[ -n "$serial" ]] || REFUSE+=("$DEV sem número de série: não dá para identificar sem ambiguidade")
  [[ "$size" =~ ^[0-9]+$ ]] && ((size >= MIN_GIB * 1073741824)) || REFUSE+=("capacidade ${size:-?} bytes < ${MIN_GIB} GiB")
  while read -r sys; do
    [[ -n "$sys" && "$sys" == "$DEV" ]] && REFUSE+=("$DEV é disco do sistema ou de uma montagem desta máquina")
  done < <(system_disks | sort -u)
  mounts=$(dev_mounts "$DEV")
  [[ -z "$mounts" ]] || REFUSE+=("montado em: $(tr '\n' ' ' <<<"$mounts")")
  holders=$(dev_holders "$DEV")
  [[ -z "$holders" ]] || REFUSE+=("em uso por dm/md: $(tr '\n' ' ' <<<"$holders")")
  while read -r swap; do
    [[ -z "$swap" ]] && continue
    for child in "$DEV" $(dev_children "$DEV"); do [[ "$swap" != "$child" ]] || REFUSE+=("$child é swap ativo"); done
  done < <(swap_devices)
  return 0
}

describe() { # identificação completa, para o humano conferir com o rótulo do disco
  local id=$1
  say "  caminho estável : $id"
  say "  dispositivo     : $DEV (muda a cada conexão; não use)"
  say "  modelo          : $(dev_field "$DEV" VENDOR) $(dev_field "$DEV" MODEL)"
  say "  número de série : $(dev_field "$DEV" SERIAL)"
  say "  WWN             : $(dev_field "$DEV" WWN)"
  say "  capacidade      : $(lsblk -dno SIZE "$DEV" 2>/dev/null | tr -d ' ') ($(dev_field "$DEV" SIZE) bytes)"
  say "  transporte      : $(dev_field "$DEV" TRAN), removível $(dev_field "$DEV" RM), hotplug $(dev_field "$DEV" HOTPLUG)"
  say "  tabela/sistema  : $(dev_field "$DEV" PTTYPE) $(dev_field "$DEV" FSTYPE)"
  say "  partições       :"
  lsblk -no NAME,SIZE,FSTYPE,LABEL,MOUNTPOINTS "$DEV" 2>/dev/null | tail -n +2 | sed 's/^/                    /' || true
}

cmd_list() {
  local id
  say "Discos conectados (só leitura). Nenhum é escolhido automaticamente."
  lsblk -dno PATH,TRAN,RM,HOTPLUG,SIZE,TYPE,MODEL,SERIAL -e 7 2>/dev/null | sed 's/^/  /' || true
  say ""
  say "Candidatos por caminho estável:"
  local any=0
  for id in "$BYID"/*; do
    [[ -L "$id" && "${id##*/}" != *-part[0-9]* && "${id##*/}" != dm-* && "${id##*/}" != lvm-* ]] || continue
    any=1
    evaluate "$id"
    if ((${#REFUSE[@]} == 0)); then
      say "  ELEGÍVEL  $id → $DEV ($(dev_field "$DEV" MODEL), série $(dev_field "$DEV" SERIAL))"
    else
      say "  RECUSADO  $id: ${REFUSE[0]}"
    fi
  done
  ((any)) || say "  (nenhum)"
  say ""
  say "Próximo: sudo $0 --inspect /dev/disk/by-id/usb-… (só leitura)."
}

# Só leitura, com root: assinaturas (wipefs -n), partições e processos com o disco aberto.
inspect() {
  local id=$1 child sigs procs
  PREEXISTING=""
  ((EUID == 0)) || die "--inspect precisa de sudo (ler assinaturas e processos)"
  evaluate "$id"
  [[ -n "$DEV" ]] || die "${REFUSE[0]}"
  describe "$id"
  sigs=$(for child in "$DEV" $(dev_children "$DEV"); do wipefs -n --noheadings -o DEVICE,TYPE,LABEL,UUID "$child" 2>/dev/null || true; done)
  PREEXISTING=$sigs
  if [[ -n "$sigs" ]]; then
    say "  DADOS PREEXISTENTES (assinaturas que a A9 apagaria):"
    sed 's/^/                    /' <<<"$sigs"
  else
    say "  assinaturas    : nenhuma (wipefs -n)"
  fi
  procs=$(for child in "$DEV" $(dev_children "$DEV"); do fuser "$child" 2>/dev/null || true; done | tr -s ' ')
  [[ -z "${procs// /}" ]] || REFUSE+=("aberto pelos processos:${procs}")
  if ((${#REFUSE[@]} == 0)); then
    say "Resultado: ELEGÍVEL. Confira modelo e série com o rótulo físico do disco."
  else
    say "Resultado: RECUSADO"
    printf '  - %s\n' "${REFUSE[@]}"
    return 1
  fi
}

undo_hint() {
  say "Estado e como desfazer (confira cada linha antes de rodar):"
  mountpoint -q "$MNT" 2>/dev/null && say "  montado:  sudo umount $MNT"
  [[ -e "$MAPPER" ]] && say "  aberto:   sudo cryptsetup close $NAME"
  [[ -d "$MNT" ]] && say "  ponto:    sudo chattr -i $MNT && sudo rmdir $MNT"
  say "  disco:    o conteúdo anterior (se havia) já pode ter sido apagado; nada mais a desfazer nele"
  return 0
}

run() {
  local id=$1 owner owner_uid owner_gid serial answer luks_uuid
  ((EUID == 0)) || die "rode com sudo"
  owner=${SUDO_USER:-}
  [[ -n "$owner" && "$owner" != root ]] || die "rode como 'sudo' a partir do seu usuário"
  owner_uid=$(id -u -- "$owner")
  owner_gid=$(id -g -- "$owner")
  for tool in cryptsetup mkfs.ext4 wipefs chattr lsattr fuser findmnt lsblk mountpoint; do
    command -v "$tool" >/dev/null || die "$tool ausente"
  done
  [[ ! -e "$MAPPER" && ! -e "$MNT" ]] || die "$MAPPER ou $MNT já existem: este roteiro só cria do zero"
  say "== A9: disco externo da cópia independente ($(date -u +%Y-%m-%dT%H:%M:%SZ))"
  inspect "$id" || die "disco recusado: nada foi alterado"
  serial=$(dev_field "$DEV" SERIAL)
  say ""
  say "TUDO o que houver em $id será APAGADO de forma irreversível."
  read -r -p "  Digite o número de série impresso no rótulo do disco: " answer
  [[ "$answer" == "$serial" ]] || die "número de série não confere: nada foi alterado"
  read -r -p "  Para apagar e formatar, digite: FORMATAR $serial : " answer
  [[ "$answer" == "FORMATAR $serial" ]] || die "confirmação não digitada: nada foi alterado"
  trap 'rc=$?; ((rc == 0)) || { printf "A9 interrompida (código %s).\n" "$rc"; undo_hint; } >&2' EXIT
  # A identidade é refeita logo antes de apagar: o disco não pode ter sido trocado durante as perguntas.
  evaluate "$id"
  ((${#REFUSE[@]} == 0)) && [[ "$(dev_field "$DEV" SERIAL)" == "$serial" ]] || die "o disco mudou desde a inspeção"

  say "-- 1. Assinaturas antigas"
  if [[ -n "$PREEXISTING" ]]; then wipefs --all --quiet "$DEV"; ok "assinaturas apagadas (tabela GPT/MBR inclusive)"; fi
  say "-- 2. luksFormat (digite YES e a NOVA frase do disco externo, diferente da frase da homologação)"
  cryptsetup luksFormat --type luks2 --cipher aes-xts-plain64 --key-size 512 --pbkdf argon2id --label pulso-offsite "$DEV"
  luks_uuid=$(cryptsetup luksUUID "$DEV")
  ok "LUKS2 $luks_uuid"
  say "-- 3. A frase guardada abre o disco; e ela NÃO abre o volume da homologação"
  read -r -p "  Guardou a frase do disco no gerenciador (item separado)? Digite GUARDADA: " answer
  [[ "$answer" == GUARDADA ]] || die "frase não confirmada como guardada"
  cryptsetup open --test-passphrase "$DEV" || die "a frase guardada não abre o disco"
  if [[ -f "$HOMOLOG_FILE" ]]; then
    say "  Digite DE NOVO a frase do disco externo (agora contra o volume da homologação; precisa FALHAR):"
    if cryptsetup open --test-passphrase --tries 1 "$HOMOLOG_FILE" 2>/dev/null; then
      die "a frase do disco externo abre o volume da homologação: use frases diferentes (refaça a A9)"
    fi
    ok "frases diferentes"
  fi
  say "-- 4. open e mkfs (digite a frase do disco)"
  cryptsetup open "$DEV" "$NAME"
  [[ "$(cryptsetup status "$NAME" | sed -n 's/^[[:space:]]*device:[[:space:]]*//p')" == "$DEV" ]] ||
    die "$MAPPER não está sobre $DEV: mkfs recusado"
  mkfs.ext4 -q -m 0 -L pulso-offsite-fs "$MAPPER"
  say "-- 5. Ponto de montagem imutável e montagem"
  install -d -m 0755 -o root -g root "$MNT"
  chattr +i "$MNT"
  mount -o nodev,nosuid,noexec "$MAPPER" "$MNT"
  chown "$owner_uid:$owner_gid" "$MNT"
  chmod 0700 "$MNT"
  local sub
  for sub in "${SUBDIRS[@]}"; do install -d -m 0700 -o "$owner_uid" -g "$owner_gid" "$MNT/$sub"; done
  (umask 077 && printf 'disco=%s\nserie=%s\nluks_uuid=%s\ncriado_utc=%s\n' "$id" "$serial" "$luks_uuid" \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$MNT/IDENTIDADE.txt")
  chown "$owner_uid:$owner_gid" "$MNT/IDENTIDADE.txt"
  sync
  ok "$MNT montado nodev,nosuid,noexec; dono $owner 0700; ${SUBDIRS[*]}"
  say ""
  say "A9 concluída. No compose.env: PULSO_OFFSITE_DIR=$MNT"
  say "Fechar depois de cada cópia: sync; sudo umount $MNT && sudo cryptsetup close $NAME"
  say "Abrir: sudo cryptsetup open $id $NAME && sudo mount -o nodev,nosuid,noexec $MAPPER $MNT"
}

main() {
  case "${1:-}" in
    "") cmd_list ;;
    --inspect) inspect "${2:?informe /dev/disk/by-id/usb-…}" ;;
    --run) run "${2:?informe /dev/disk/by-id/usb-…}" ;;
    *) sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed '$d; s/^# \{0,1\}//'; exit 2 ;;
  esac
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then main "$@"; fi
