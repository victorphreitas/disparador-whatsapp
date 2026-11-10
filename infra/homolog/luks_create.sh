#!/usr/bin/env bash
# A6 do B3: cria o volume LUKS2 DEFINITIVO da homologação (arquivo-contêiner de 32 GiB). Procedimento e motivos:
# docs/HOMOLOGACAO_LOCAL.md §2.2. Autorizações: docs/auditoria/B3_ARMAZENAMENTO_CIFRADO.md §9.
#
# Uso:
#   infra/homolog/luks_create.sh              mostra o roteiro e as verificações; não executa nada
#   sudo infra/homolog/luks_create.sh --run   executa (só com a autorização A6 do Victor)
#
# Só cria coisas novas. Recusa-se a continuar se o arquivo, o mapeamento ou o ponto de montagem já existirem, e
# nunca formata um arquivo que já tenha assinatura (LUKS ou outra). Não apaga nada: se uma etapa falhar, mostra o
# estado e os comandos para desfazer à mão. A frase é digitada pelo Victor no terminal (nunca em arquivo nem em
# argumento). Não roda homolog.sh init (A7), não faz backup do cabeçalho (A8) e não toca no Docker nem no swap.
set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
HOMOLOG="$REPO/infra/homolog/homolog.sh"
DIR=/var/lib/pulso-homolog
IMG="$DIR/pulso-homolog.luks"
NAME=pulso-homolog
MAPPER="/dev/mapper/$NAME"
MNT=/mnt/pulso-homolog
SIZE_GIB=32
NEED_BEFORE_GIB=${PULSO_HOMOLOG_NEED_FREE_GIB:-60}
NEED_AFTER_GIB=20

PLAN="Roteiro da A6 (nada é executado sem --run):
  0. pré-condições: root via sudo (SUDO_USER = dono do volume); cryptsetup 2.8; / ext4 com >= ${NEED_BEFORE_GIB} GiB
     livres; $DIR, $IMG, $MAPPER e $MNT AINDA NÃO existem; $DIR fica no mesmo disco de /, fora de /home e
     fora do data-root do Docker
  1. $DIR (root, 0700); fallocate de ${SIZE_GIB} GiB em $IMG (0600); confere tamanho exato, arquivo comum, sem
     assinatura (blkid/isLuks), e / ainda com >= 28 GiB
  2. luksFormat LUKS2 aes-xts-plain64 512 bits argon2id, INTERATIVO: digite YES e a frase duas vezes;
     luksDump confere os parâmetros
  3. RECUPERAÇÃO DA FRASE: guarde a frase no gerenciador de senhas e digite-a DE LÁ; --test-passphrase prova que
     a frase guardada abre o volume. Sem isso o script para
  4. open (frase de novo); o mapeamento precisa estar sobre o loop DESTE arquivo, com uuid CRYPT-LUKS2-; o dm não
     pode ter assinatura; só então mkfs.ext4 -m 0
  5. $MNT criado e chattr +i com o volume DESMONTADO; nem o root cria arquivo nele
  6. mount -o nodev,nosuid,noexec; dono SUDO_USER, 0700; encryption-check OK; volume >= 30 GiB e / >= ${NEED_AFTER_GIB} GiB
  Fica montado e aberto no fim. Próximas: A7 (homolog.sh init), A8 (cabeçalho), A9 (disco externo)"

if [[ "${1:-}" != "--run" ]]; then
  printf '%s\n\nPara executar (exige a autorização A6): sudo %s --run\n' "$PLAN" "$0"
  exit 0
fi

say() { printf '%s\n' "$*"; }
ok() { printf '  OK      %s\n' "$*"; }
STEP=0
die() {
  printf 'ERRO na etapa %s: %s\n' "$STEP" "$*" >&2
  exit 1
}
gib_free() { df -B1 --output=avail "$1" | tail -1 | awk '{printf "%d", $1 / 1073741824}'; }

# Nada é apagado automaticamente: o operador decide, olhando o estado.
undo_hint() {
  ((STEP > 0)) || { say "Nada foi criado."; return; }
  say "Estado atual e como desfazer (antes de qualquer dado real; confira cada linha antes de rodar):"
  mountpoint -q "$MNT" 2>/dev/null && say "  montado:  sudo umount $MNT"
  [[ -e "$MAPPER" ]] && say "  aberto:   sudo cryptsetup close $NAME"
  [[ -d "$MNT" ]] && say "  ponto:    sudo chattr -i $MNT && sudo rmdir $MNT"
  [[ -f "$IMG" ]] && say "  arquivo:  sudo cryptsetup erase $IMG; sudo rm $IMG"
  [[ -d "$DIR" ]] && say "  diretório: sudo rmdir $DIR"
  return 0
}

# Antes de toda escrita no contêiner: é o arquivo novo deste roteiro, comum, sem link, no disco de /.
guard_img() {
  [[ -f "$IMG" && ! -L "$IMG" && ! -b "$IMG" && ! -L "$DIR" ]] || die "$IMG não é um arquivo comum"
  [[ "$(stat -c %s "$IMG")" == "$((SIZE_GIB * 1073741824))" ]] || die "$IMG não tem exatamente ${SIZE_GIB} GiB"
  [[ "$(findmnt -no SOURCE --target "$IMG")" == "$(findmnt -no SOURCE /)" ]] || die "$IMG fora do disco de /"
}

# Antes do mkfs: o mapeamento está sobre um loop cujo arquivo é $IMG, e é LUKS2.
guard_mapper() {
  local loopdev back kname
  loopdev=$(cryptsetup status "$NAME" | sed -n 's/^[[:space:]]*device:[[:space:]]*//p')
  [[ "$loopdev" == /dev/loop* ]] || die "$NAME não está sobre um loop ($loopdev): mkfs recusado"
  back=$(losetup -n -O BACK-FILE "$loopdev" | sed 's/[[:space:]]*$//')
  [[ "$back" == "$IMG" ]] || die "$loopdev aponta para $back, não para $IMG: mkfs recusado"
  kname=$(lsblk -no KNAME "$MAPPER" | head -1)
  [[ "$(<"/sys/block/$kname/dm/uuid")" == CRYPT-LUKS2-* ]] || die "$MAPPER não é dm-crypt LUKS2"
  [[ -z "$(blkid -p -o value -s TYPE "$MAPPER" 2>/dev/null)" ]] || die "$MAPPER já tem sistema de arquivos: mkfs recusado"
}

# Qualquer saída com erro (die, luksFormat sem YES, frase errada no open, set -e) mostra o estado e como desfazer.
# Nada é refeito nem apagado automaticamente.
on_exit() {
  local rc=$?
  ((rc == 0)) || { printf 'A6 interrompida (código %s). Não rode de novo sem conferir o estado abaixo.\n' "$rc"; undo_hint; } >&2
}
trap on_exit EXIT

say "== A6: volume LUKS2 definitivo ($(date -u +%Y-%m-%dT%H:%M:%SZ))"

say "-- 0. Pré-condições (nada criado ainda)"
((EUID == 0)) || die "rode com sudo"
# Dentro do processo root, $USER e $HOME são do root. O dono vem do sudo, conferido de três formas.
OWNER=${SUDO_USER:-}
[[ -n "$OWNER" && "$OWNER" != root ]] || die "rode como 'sudo' a partir do seu usuário (SUDO_USER vazio ou root)"
OWNER_UID=$(id -u -- "$OWNER") || die "usuário $OWNER não existe"
OWNER_GID=$(id -g -- "$OWNER")
[[ "${SUDO_UID:-}" == "$OWNER_UID" ]] || die "SUDO_UID (${SUDO_UID:-vazio}) não é o uid de $OWNER ($OWNER_UID)"
((OWNER_UID >= 1000)) || die "$OWNER tem uid $OWNER_UID: esperado um usuário de pessoa (>= 1000)"
[[ "$(stat -c %u "$REPO")" == "$OWNER_UID" ]] || die "o repositório $REPO não pertence a $OWNER"
for tool in cryptsetup mkfs.ext4 chattr lsattr losetup findmnt lsblk blkid fallocate mountpoint stat runuser id; do
  command -v "$tool" >/dev/null || die "$tool ausente"
done
[[ "$(cryptsetup --version)" == "cryptsetup 2.8."* ]] || die "esperado cryptsetup 2.8.x: $(cryptsetup --version)"
ok "$(cryptsetup --version | cut -d' ' -f1-2), dono do volume: $OWNER (uid $OWNER_UID, gid $OWNER_GID; dono do repositório)"
[[ "$(findmnt -no FSTYPE /)" == ext4 ]] || die "/ não é ext4"
free=$(gib_free /)
((free >= NEED_BEFORE_GIB)) || die "/ tem ${free} GiB livres; exigido ${NEED_BEFORE_GIB} (B3 §3)"
ok "/ com ${free} GiB livres (>= ${NEED_BEFORE_GIB})"
for path in "$DIR" "$IMG" "$MAPPER" "$MNT"; do
  [[ ! -e "$path" && ! -L "$path" ]] || die "$path já existe: este roteiro só cria do zero (nada foi alterado)"
done
ok "$DIR, $IMG, $MAPPER e $MNT ainda não existem"
docker_root=$(docker info -f '{{.DockerRootDir}}' 2>/dev/null || echo /var/lib/docker)
[[ "$DIR" != "$docker_root"* && "$DIR" != /home/* ]] || die "$DIR dentro do data-root do Docker ou de /home"
ok "$DIR fora de /home e do data-root do Docker ($docker_root)"
[[ -z "$(swapon --noheadings 2>/dev/null)" ]] || say "  AVISO   swap ativo: aceitável na A6 (sem dado real); desligar antes de dado real e da A8"

say "-- 1. Arquivo-contêiner"
STEP=1
install -d -m 0700 -o root -g root "$DIR"
(umask 077 && fallocate -l "${SIZE_GIB}GiB" "$IMG")
chmod 0600 "$IMG"
guard_img
[[ -z "$(blkid -p -o value -s TYPE "$IMG" 2>/dev/null)" ]] || die "$IMG já tem assinatura: luksFormat recusado"
! cryptsetup isLuks "$IMG" || die "$IMG já é LUKS: luksFormat recusado"
free=$(gib_free /)
((free >= 28)) || die "depois do fallocate / ficou com ${free} GiB"
ok "$IMG: ${SIZE_GIB} GiB, 0600, root, sem assinatura; / com ${free} GiB livres"

say "-- 2. luksFormat (digite YES em maiúsculas e a frase duas vezes)"
STEP=2
guard_img
cryptsetup luksFormat --type luks2 --cipher aes-xts-plain64 --key-size 512 --pbkdf argon2id \
  --label pulso-homolog "$IMG"
dump=$(cryptsetup luksDump "$IMG")
grep -Eq '^Version:[[:space:]]+2$' <<<"$dump" || die "não é LUKS2"
grep -q 'aes-xts-plain64' <<<"$dump" || die "cifra diferente de aes-xts-plain64"
grep -Eq 'Key:[[:space:]]+512 bits' <<<"$dump" || die "chave diferente de 512 bits"
grep -q 'argon2id' <<<"$dump" || die "PBKDF diferente de argon2id"
ok "LUKS2, aes-xts-plain64, 512 bits, argon2id; UUID $(cryptsetup luksUUID "$IMG")"

say "-- 3. A frase guardada abre o volume"
say "  Guarde AGORA a frase no gerenciador de senhas. Depois digite-a copiando DE LÁ (prova que a cópia guardada vale)."
read -r -p "  Frase guardada no gerenciador? Digite GUARDADA: " answer
[[ "$answer" == GUARDADA ]] || die "frase não confirmada como guardada"
cryptsetup open --test-passphrase "$IMG" || die "a frase guardada não abre o volume: confira o gerenciador; o volume está vazio, desfaça (abaixo) antes de qualquer nova tentativa"
ok "a frase do gerenciador abre o volume"

say "-- 4. open e mkfs (digite a frase)"
STEP=4
cryptsetup open "$IMG" "$NAME"
guard_mapper
ok "$MAPPER sobre o loop de $IMG, dm-crypt LUKS2, sem sistema de arquivos"
mkfs.ext4 -q -m 0 -L pulso-homolog-fs "$MAPPER"
ok "ext4 criado em $MAPPER"

say "-- 5. Ponto de montagem imutável (volume desmontado)"
STEP=5
install -d -m 0755 -o root -g root "$MNT"
chattr +i "$MNT"
lsattr -d "$MNT" | grep -q '^[^ ]*i' || die "chattr +i não aplicado em $MNT"
if touch "$MNT/teste" 2>/dev/null; then die "root criou arquivo em $MNT desmontado"; fi
ok "$MNT imutável: nem o root cria arquivo com o volume desmontado"

say "-- 6. Montagem e conferência"
STEP=6
mount -o nodev,nosuid,noexec "$MAPPER" "$MNT"
opts=$(findmnt -no OPTIONS "$MNT")
[[ ",$opts," == *,nodev,* && ",$opts," == *,nosuid,* && ",$opts," == *,noexec,* ]] || die "opções de montagem: $opts"
chown "$OWNER_UID:$OWNER_GID" "$MNT"
chmod 0700 "$MNT"
runuser -u "$OWNER" -- "$HOMOLOG" encryption-check "$MNT" || die "encryption-check falhou"
vol=$(gib_free "$MNT")
free=$(gib_free /)
((vol >= 30 && free >= NEED_AFTER_GIB)) || die "espaço: volume ${vol} GiB, / ${free} GiB"
[[ "$(stat -c '%u:%g %a' "$MNT")" == "$OWNER_UID:$OWNER_GID 700" ]] || die "raiz do volume: $(stat -c '%U:%G %a' "$MNT")"
ok "montado nodev,nosuid,noexec; dono $OWNER 0700; volume ${vol} GiB livres; / ${free} GiB livres"

say ""
say "A6 concluída. O volume fica ABERTO e MONTADO. Ainda NÃO há cópia do cabeçalho: até a A8, corromper o"
say "início de $IMG perde o volume (sem dado real, basta recriar). Próxima: A7 (homolog.sh init), com autorização."
