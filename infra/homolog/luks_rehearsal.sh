#!/usr/bin/env bash
# Ensaio do volume LUKS2 e do backup do cabeçalho, num volume DESCARTÁVEL e sem nenhum dado pessoal.
# Procedimento real: docs/HOMOLOGACAO_LOCAL.md §2. Relatório do B3: docs/auditoria/B3_ARMAZENAMENTO_CIFRADO.md.
#
# Uso:
#   infra/homolog/luks_rehearsal.sh              mostra o roteiro e não executa nada
#   sudo infra/homolog/luks_rehearsal.sh --run   executa o ensaio (só com a autorização do Victor)
#
# Tudo acontece num diretório novo em /dev/shm (RAM), apagado no fim:
#   base.img     ext4 de 16 MiB que faz o papel do disco sem cifra (/), onde fica o ponto de montagem;
#   volume.luks  arquivo-contêiner LUKS2 de 64 MiB com os MESMOS parâmetros do volume real;
#   senha1/2     arquivos de chave aleatórios, só deste ensaio.
# Cria e remove dispositivos loop e um mapeamento dm temporários (nome pulso-ensaio-<aleatório>). Não toca no
# disco real, em /mnt, no Docker, no swap nem em nenhum outro volume. Não precisa de rede.
set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
HOMOLOG="$REPO/infra/homolog/homolog.sh"

PLAN='Roteiro do ensaio (nada é executado sem --run):
  1. arquivo-contêiner de 64 MiB; luksFormat LUKS2, aes-xts-plain64, chave de 512 bits, argon2id, rótulo;
     luksDump confere versão 2, cifra, tamanho da chave e PBKDF
  2. ponto de montagem num ext4 de ensaio; chattr +i com ele DESMONTADO; nem o root cria nada dentro
  3. cryptsetup open no ARQUIVO: o loop é alocado sozinho (autoclear); lsblk mostra TYPE=crypt; o uuid do dm
     em /sys começa com CRYPT-LUKS2-
  4. antes do mkfs: o mapeamento está sobre o loop do arquivo de ensaio (senão aborta); mkfs.ext4 -m 0; mount -o nodev,nosuid,noexec SOBRE o diretório imutável; findmnt e
     homolog.sh encryption-check dizem OK; escrita funciona dentro do volume montado
  5. umount: o diretório volta a recusar escrita; encryption-check diz NÃO; close libera o loop
  6. backup do cabeçalho: (a) --header-backup-file /dev/stdout é TENTADO, com a saída num arquivo e num pipe
     (o caso do | gpg), e o resultado registrado, sem presumir; (b) para um arquivo: modo e tamanho registrados; luksDump lê a cópia
  7. cabeçalho destruído (4 MiB zerados): a senha não abre; luksHeaderRestore recupera; o arquivo de teste
     volta íntegro (SHA-256)
  8. RISCO: troca de senha (luksChangeKey) e restauração do cabeçalho ANTIGO: a senha antiga volta a abrir
  9. RISCO: luksErase destrói os keyslots, mas o cabeçalho antigo restaura o acesso aos dados
 10. limpeza: umount, close, chattr -i, loops liberados, diretório apagado; confere que nada sobrou'

if [[ "${1:-}" != "--run" ]]; then
  printf '%s\n\nPara executar (exige autorização): sudo %s --run\n' "$PLAN" "$0"
  exit 0
fi

PASS=0
FAIL=0
say() { printf '%s\n' "$*"; }
pass() { PASS=$((PASS + 1)); printf '  OK      %s\n' "$*"; }
fail() { FAIL=$((FAIL + 1)); printf '  FALHA   %s\n' "$*"; }
note() { printf '  REGISTRO %s\n' "$*"; }
die() { printf 'ERRO: %s\n' "$*" >&2; exit 1; }
expect() { local what=$1; shift; if "$@" >/dev/null 2>&1; then pass "$what"; else fail "$what"; fi; }
expect_not() { local what=$1; shift; if "$@" >/dev/null 2>&1; then fail "$what"; else pass "$what"; fi; }

((EUID == 0)) || die "rode com sudo (cria loop e dm temporários)"
for tool in cryptsetup mkfs.ext4 chattr lsattr losetup findmnt lsblk fallocate sha256sum mountpoint udevadm od dd; do
  command -v "$tool" >/dev/null || die "$tool ausente (cryptsetup: sudo apt install --no-install-recommends cryptsetup-bin, autorizado à parte)"
done

cleanup() {
  set +e
  mountpoint -q "$MNT" && umount "$MNT"
  [[ -e "/dev/mapper/$NAME" ]] && cryptsetup close "$NAME"
  [[ -d "$MNT" ]] && chattr -i "$MNT"
  mountpoint -q "$BASE" && umount "$BASE"
  local leftover
  leftover=$(losetup -j "$IMG" 2>/dev/null; losetup -j "$BASE_IMG" 2>/dev/null)
  [[ -z "$leftover" ]] || say "AVISO: loop ainda associado: $leftover"
  udevadm settle 2>/dev/null
  if findmnt -rno TARGET | grep -q "^$WORK"; then
    say "AVISO: ainda há montagem sob $WORK; nada foi apagado. Desmonte à mão e apague $WORK"
    return
  fi
  rm -rf --one-file-system "$WORK"
  if [[ -e "/dev/mapper/$NAME" || -d "$WORK" ]]; then say "AVISO: sobrou $NAME ou $WORK"; else say "Limpo: $WORK e $NAME."; fi
}

[[ "$(findmnt -no FSTYPE --target /dev/shm)" == tmpfs ]] || die "/dev/shm não é tmpfs: o ensaio só roda em RAM"
NAME="pulso-ensaio-$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')"
[[ ! -e "/dev/mapper/$NAME" ]] || die "/dev/mapper/$NAME já existe"
WORK=$(mktemp -d /dev/shm/pulso-luks-ensaio.XXXXXX)
BASE_IMG="$WORK/base.img"
BASE="$WORK/base"
IMG="$WORK/volume.luks"
MNT="$BASE/pulso-homolog"
K1="$WORK/senha1"
K2="$WORK/senha2"
HDR="$WORK/cabecalho-luks.img"
trap cleanup EXIT
chmod 0700 "$WORK"

open_with() { cryptsetup open --key-file "$1" "$IMG" "$NAME"; }
# Antes de qualquer mkfs: o mapeamento existe e está sobre um loop cujo arquivo é o deste ensaio, em /dev/shm.
assert_rehearsal_device() {
  local back loopdev
  guard_img
  [[ -f "$IMG" ]] || die "contêiner fora do ensaio: $IMG"
  loopdev=$(cryptsetup status "$NAME" | sed -n 's/^[[:space:]]*device:[[:space:]]*//p')
  [[ "$loopdev" == /dev/loop* ]] || die "$NAME não está sobre um loop ($loopdev): mkfs recusado"
  back=$(losetup -n -O BACK-FILE "$loopdev" | sed 's/[[:space:]]*$//')
  [[ "$back" == "$IMG" ]] || die "$loopdev aponta para $back, não para $IMG: mkfs recusado"
}
# Antes de toda operação que escreve no contêiner (luksFormat, dd, luksHeaderRestore, luksChangeKey, luksErase):
# $IMG é um arquivo comum (nunca dispositivo de bloco nem link), dentro de $WORK, num tmpfs.
guard_img() {
  [[ "$WORK" == /dev/shm/pulso-luks-ensaio.* && -d "$WORK" && ! -L "$WORK" ]] || die "diretório do ensaio inválido: $WORK"
  [[ "$(findmnt -no FSTYPE --target "$WORK")" == tmpfs ]] || die "$WORK não está em tmpfs"
  [[ "$IMG" == "$WORK/volume.luks" && ! -L "$IMG" && ! -b "$IMG" ]] || die "contêiner inválido: $IMG"
  [[ ! -e "$IMG" || -f "$IMG" ]] || die "$IMG existe e não é arquivo comum"
}
opens_with() { cryptsetup open --test-passphrase --key-file "$1" "$IMG"; }

say "== Ensaio LUKS2 em $WORK ($(cryptsetup --version), kernel $(uname -r))"

say "-- 1. Arquivo-contêiner e luksFormat"
head -c 48 /dev/urandom | base64 -w0 >"$K1"
head -c 48 /dev/urandom | base64 -w0 >"$K2"
chmod 0400 "$K1" "$K2"
guard_img
fallocate -l 64MiB "$IMG"
chmod 0600 "$IMG"
guard_img
cryptsetup luksFormat --batch-mode --type luks2 --cipher aes-xts-plain64 --key-size 512 --pbkdf argon2id \
  --label pulso-ensaio --key-file "$K1" "$IMG"
dump=$(cryptsetup luksDump "$IMG")
grep -Eq '^Version:[[:space:]]+2$' <<<"$dump" && pass "LUKS versão 2" || fail "LUKS versão 2"
grep -q 'aes-xts-plain64' <<<"$dump" && pass "cifra aes-xts-plain64" || fail "cifra aes-xts-plain64"
grep -Eq 'Key:[[:space:]]+512 bits' <<<"$dump" && pass "chave de 512 bits" || fail "chave de 512 bits"
grep -q 'argon2id' <<<"$dump" && pass "PBKDF argon2id" || fail "PBKDF argon2id"

say "-- 2. Ponto de montagem imutável num ext4 (o papel do /)"
fallocate -l 16MiB "$BASE_IMG"
[[ "$BASE_IMG" == "$WORK/base.img" && -f "$BASE_IMG" && ! -L "$BASE_IMG" && ! -b "$BASE_IMG" ]] || die "base do ensaio não é um arquivo comum"
mkfs.ext4 -q -F "$BASE_IMG"
mkdir "$BASE"
mount -o loop "$BASE_IMG" "$BASE"
mkdir -m 0755 "$MNT"
chattr +i "$MNT"
lsattr -d "$MNT" | grep -q '^[^ ]*i' && pass "chattr +i aplicado com o volume desmontado" || fail "chattr +i"
expect_not "desmontado: root não cria arquivo no ponto de montagem" touch "$MNT/pgdata"
expect_not "desmontado: root não cria diretório (o Postgres não nasceria aqui)" mkdir "$MNT/pgdata"

say "-- 3. open no arquivo: loop automático, dm-crypt LUKS2"
open_with "$K1"
loop=$(losetup -j "$IMG" -n -O NAME)
[[ -n "$loop" ]] && pass "loop alocado sozinho: $loop" || fail "loop não alocado"
losetup -j "$IMG" -n -O AUTOCLEAR | grep -q 1 && pass "loop com autoclear (some no close)" || fail "loop sem autoclear"
[[ "$(lsblk -no TYPE "/dev/mapper/$NAME" | head -1)" == crypt ]] && pass "lsblk TYPE=crypt" || fail "lsblk TYPE"
kname=$(lsblk -no KNAME "/dev/mapper/$NAME" | head -1)
[[ "$(<"/sys/block/$kname/dm/uuid")" == CRYPT-LUKS2-* ]] && pass "uuid do dm em /sys: CRYPT-LUKS2-…" || fail "uuid do dm"

say "-- 4. mkfs e mount sobre o diretório imutável"
assert_rehearsal_device
pass "o mapeamento está sobre o loop do arquivo de ensaio (nenhum disco físico)"
mkfs.ext4 -q -m 0 -L pulso-ensaio "/dev/mapper/$NAME"
expect "mount -o nodev,nosuid,noexec sobre o diretório imutável" mount -o nodev,nosuid,noexec "/dev/mapper/$NAME" "$MNT"
findmnt -no SOURCE,TARGET,OPTIONS "$MNT" | sed 's/^/           findmnt: /'
opts=$(findmnt -no OPTIONS "$MNT")
[[ ",$opts," == *,nodev,* && ",$opts," == *,nosuid,* && ",$opts," == *,noexec,* ]] && pass "opções nodev,nosuid,noexec" || fail "opções de montagem"
expect "homolog.sh encryption-check: OK no volume montado" "$HOMOLOG" encryption-check "$MNT"
printf 'conteudo sintetico do ensaio\n' >"$MNT/teste.txt"
expected_sha=$(sha256sum "$MNT/teste.txt" | cut -d' ' -f1)
pass "escrita dentro do volume montado ($(df -h --output=avail "$MNT" | tail -1 | tr -d ' ') livres)"

say "-- 5. umount e close"
umount "$MNT"
expect_not "desmontado de novo: ponto de montagem recusa escrita" touch "$MNT/x"
expect_not "homolog.sh encryption-check: NÃO com o volume desmontado" "$HOMOLOG" encryption-check "$MNT"
cryptsetup close "$NAME"
udevadm settle 2>/dev/null || true
[[ ! -e "/dev/mapper/$NAME" ]] && pass "close removeu o mapeamento" || fail "mapeamento continua"
[[ -z "$(losetup -j "$IMG")" ]] && pass "close liberou o loop" || fail "loop continua associado"

say "-- 6. Backup do cabeçalho"
set +e
out=$(cryptsetup luksHeaderBackup "$IMG" --header-backup-file /dev/stdout 2>&1 >"$WORK/stdout.img")
rc=$?
set -e
note "--header-backup-file /dev/stdout com a saída num arquivo → código $rc, $(stat -c %s "$WORK/stdout.img") bytes; mensagem: ${out:-(nenhuma)}"
# O caso que importaria na prática: saída num pipe (| gpg). Só mede bytes; nada é guardado.
set +e
bytes=$(cryptsetup luksHeaderBackup "$IMG" --header-backup-file /dev/stdout 2>"$WORK/pipe.err" | wc -c)
rc_pipe=${PIPESTATUS[0]}
set -e
note "--header-backup-file /dev/stdout num pipe → código $rc_pipe, $bytes bytes; mensagem: $(tr '\n' ' ' <"$WORK/pipe.err")"
note "o procedimento real NÃO usa /dev/stdout: grava num arquivo em tmpfs e cifra em seguida (§2.4)"
cryptsetup luksHeaderBackup "$IMG" --header-backup-file "$HDR"
note "cópia em arquivo: modo $(stat -c %a "$HDR"), dono $(stat -c %U "$HDR"), $(($(stat -c %s "$HDR") / 1048576)) MiB"
expect "a cópia é um cabeçalho LUKS2 legível (luksDump)" cryptsetup luksDump "$HDR"
expect_not "luksHeaderBackup recusa sobrescrever uma cópia existente" cryptsetup luksHeaderBackup "$IMG" --header-backup-file "$HDR"

say "-- 7. Cabeçalho destruído e recuperado"
guard_img
dd if=/dev/zero of="$IMG" bs=1M count=4 conv=notrunc status=none
expect_not "cabeçalho zerado: a senha não abre" opens_with "$K1"
guard_img; cryptsetup luksHeaderRestore --batch-mode "$IMG" --header-backup-file "$HDR"
expect "luksHeaderRestore: a senha volta a abrir" opens_with "$K1"
open_with "$K1"
mount -o nodev,nosuid,noexec,ro "/dev/mapper/$NAME" "$MNT"
[[ "$(sha256sum "$MNT/teste.txt" | cut -d' ' -f1)" == "$expected_sha" ]] && pass "arquivo de teste íntegro depois da recuperação" || fail "arquivo de teste"
umount "$MNT"
cryptsetup close "$NAME"

say "-- 8. RISCO: cabeçalho antigo depois de trocar a senha"
guard_img
cryptsetup luksChangeKey --batch-mode --key-file "$K1" "$IMG" "$K2"
expect_not "depois do luksChangeKey: a senha antiga não abre" opens_with "$K1"
expect "a senha nova abre" opens_with "$K2"
guard_img; cryptsetup luksHeaderRestore --batch-mode "$IMG" --header-backup-file "$HDR"
if opens_with "$K1" 2>/dev/null; then
  note "CONFIRMADO: com o cabeçalho antigo restaurado, a senha ANTIGA abre de novo. Trocar a senha não invalida"
  note "cópias antigas do cabeçalho: elas precisam ser destruídas (ou a troca vira re-cifragem, §2.4)"
  pass "risco do cabeçalho antigo demonstrado"
else
  fail "esperado: a senha antiga abrir com o cabeçalho antigo"
fi

say "-- 9. RISCO: luksErase com cópia do cabeçalho guardada"
guard_img
cryptsetup luksErase --batch-mode "$IMG"
expect_not "depois do luksErase: nenhuma senha abre" opens_with "$K1"
guard_img; cryptsetup luksHeaderRestore --batch-mode "$IMG" --header-backup-file "$HDR"
if opens_with "$K1" 2>/dev/null; then
  note "CONFIRMADO: luksErase não basta para destruir os dados enquanto existir uma cópia do cabeçalho"
  pass "risco do luksErase demonstrado"
else
  fail "esperado: o cabeçalho guardado restaurar o acesso"
fi

say "-- 10. Limpeza (no fim, automática; confere mapeamentos, loops e montagens que sobrarem)"
say ""
say "Ensaio: ${PASS} OK, ${FAIL} falha(s). Cole esta saída no relatório do B3 (não contém dado pessoal nem senha)."
((FAIL == 0))
