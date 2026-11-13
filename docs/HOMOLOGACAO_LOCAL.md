# Homologação local com o número real da Cluster (preparação)

| Campo | Valor |
|---|---|
| Data | 07/11/2026 |
| Decisão | Victor (07/11/2026): homologar o Pulso inteiro na máquina dele, com o número real da Cluster (final **6706**) pela 360dialog, antes do deploy na VPS. Registro: `docs/auditoria/DECISOES.md` D25 |
| Estado | **Ambiente preparado e validado só com dados sintéticos.** Número não conectado, onboarding não feito, nenhuma chamada à 360dialog/Meta, nenhuma mensagem enviada, `.env` real intacto, nenhum banco existente tocado |
| Checklist da conexão | `docs/auditoria/CHECKLIST_CONEXAO_REAL_HOMOLOG.md` (papéis, passo a passo, GO/NO-GO) |
| Bloqueio de dados reais | Nenhum dado real chega antes de: D19 mínima (P1–P8) decidida, volume cifrado montado e conferido (`homolog.sh preflight`), D10 respondida por escrito |
| Armazenamento (B3, 08/11) | Volume LUKS2 de 32 GiB, backup completo e restauração **preparados e validados só com dados sintéticos**; volume real ainda não criado (falta liberar espaço: 19 GiB livres, exigidos 60 GiB). Relatório: `docs/auditoria/B3_ARMAZENAMENTO_CIFRADO.md` |

## 1. Arquitetura

```
360dialog ──HTTPS──▶ ngrok (domínio fixo, política: só POST /webhooks/whatsapp)
                       │ agente ngrok no host
                       ▼ 127.0.0.1:28090
            web (Caddy) ── entrada 8090: só POST /webhooks/whatsapp → api:8000; o resto → 404
                        ── 443 (127.0.0.1:28443): painel app.localhost e API api.localhost (CA interna)
            api ─┐
            worker ┤ pulso_app (sem DDL)       T11 fixa em false no compose
            postgres (sem porta; dados em $PULSO_HOMOLOG_ROOT/pgdata, no volume cifrado)
```

- **É a pilha de produção do M7.1**: `docker-compose.prod.yml` + `infra/homolog/docker-compose.homolog.yml`, com as mesmas
  imagens, os mesmos papéis do banco, a mesma T11 fixa, a mesma migração em etapa única e o mesmo receptor. O que se
  homologa aqui é o que vai para a VPS.
- Diferenças, todas no override: a entrada do ngrok (8090), o banco num diretório escolhido (bind mount) e projeto,
  portas e redes próprios (`pulso-homolog`, 28080/28443/28090, 172.30.110/120).
- `APP_ENV=production` (fixo no compose): `/docs` fechado, `JWT_SECRET` forte obrigatório, sandbox recusado, mock com
  webhook desligado.
- **Separação dos outros bancos.** O banco da homologação é um contêiner próprio, `pulso-homolog-postgres-1`, sem
  porta publicada. Os dados ficam no volume cifrado. Nada é compartilhado com:
  - o Postgres de desenvolvimento, `disparador-db` na porta 5433;
  - os bancos temporários de teste e o descartável do E2E;
  - o `deal-catcher-postgres`, de outro projeto.
- Nenhum comando aqui migra, reinicia ou altera esses bancos.

| Arquivo | Papel |
|---|---|
| `infra/homolog/docker-compose.homolog.yml` | Override: entrada 8090 no loopback, `pgdata` no volume cifrado |
| `infra/homolog/Caddyfile.homolog` | Caddyfile de produção + entrada que só aceita `POST /webhooks/whatsapp` |
| `infra/homolog/ngrok-policy.yml` | Segunda barreira, na borda do ngrok: o resto → 404 |
| `infra/homolog/compose.env.example`, `app.env.example` | Modelos (sem segredo); `homolog.sh init` gera os reais no volume cifrado |
| `infra/homolog/homolog.sh` | Operação: preflight, build, migrate, up, status, watch, backup, restore-check, cofre, ngrok, envio único |
| `infra/homolog/check_synthetic.py` | Validação sintética de ponta a ponta (`make homolog-check`) |
| `infra/homolog/synthetic.override.yml` | Só na validação: hosts da 360dialog/Meta → 0.0.0.0 |
| `backend/scripts/single_send.py` | Envio único autorizado (§6) |

## 2. Volume cifrado (obrigatório antes de qualquer dado real)

O disco desta máquina é **ext4 sem LUKS** (`lsblk`: `nvme0n1p2 ext4 /`). Banco, cofre, backups locais e config
precisam morar num volume cifrado. `homolog.sh` **recusa** `up`, `migrate`, `restore` e `init` fora dele. A única
exceção é `WA_PROVIDER=mock`, com o receptor desligado. Auditoria, plano de espaço e lista de autorizações:
`docs/auditoria/B3_ARMAZENAMENTO_CIFRADO.md`.

**Decisões do Victor (08/11/2026):**
- arquitetura local-first;
- LUKS2 num **arquivo-contêiner de 32 GiB**;
- **pelo menos 60 GiB livres em `/`** antes de criar o volume;
- nenhuma partição existente é alterada, e o data-root do Docker (`/var/lib/docker`) **não muda de lugar**;
- desbloqueio sempre manual;
- uma segunda cópia independente, fora da máquina, é requisito antes de dados reais.

> Correção (08/11): o exemplo anterior criava 20 GB. Depois de formatado, um volume desses tem cerca de 18,6 GiB
> úteis, abaixo dos 20 GiB livres que o `preflight` exige. O volume nasceria reprovado.

### 2.1 Espaço antes e depois

| Momento | Conferência | Esperado |
|---|---|---|
| Antes de tudo | `infra/homolog/space_report.sh` (só leitura) | `livre em /` ≥ 60 GiB. Em 08/11, depois da limpeza do B3 §3: 66,8 GiB |
| Depois do `fallocate` | `df -B1G --output=avail /` | cerca de 32 GiB a menos que antes, e ainda ≥ 28 GiB |
| Depois do `mkfs` e do `mount` | `df -BG --output=avail /mnt/pulso-homolog /` | volume ≥ 30 GiB livres; `/` ≥ 20 GiB (o `preflight` exige 20 GiB nos dois) |

### 2.2 Criar o volume (Victor, com `sudo`; A6 **executada em 10/11/2026**, B3 §7.2)

Versões conferidas no Ubuntu 26.04.1: kernel 7.0, `cryptsetup-bin` 2:2.8.4-1ubuntu4 (**instalado em 08/11, A4**),
util-linux 2.41.3, e2fsprogs 1.47.2 e `/dev/loop-control` presente. O ensaio descartável (§2.4) passou em 08/11:
30 OK, 0 falha.

**Use o script, não os comandos soltos.** Colado linha a linha, o bloco abaixo não para quando uma conferência
falha, e um `luksFormat` repetido destruiria um volume que já existisse.

```bash
infra/homolog/luks_create.sh                 # só mostra o roteiro e as guardas
sudo infra/homolog/luks_create.sh --run      # A6: pede YES, a frase duas vezes e a prova da frase guardada
```

O `luks_create.sh`:
- **Só cria do zero.** Para antes de tudo se `/var/lib/pulso-homolog`, o arquivo, `/dev/mapper/pulso-homolog` ou
  `/mnt/pulso-homolog` já existirem.
- **Exige espaço:** ≥ 60 GiB livres antes, ≥ 28 GiB depois do `fallocate`, volume ≥ 30 GiB e `/` ≥ 20 GiB no fim.
- **Antes do `luksFormat`:** o alvo é um arquivo comum de exatamente 32 GiB, no disco de `/`, sem link e sem
  assinatura (`blkid`, `isLuks`).
- **Antes do `mkfs`:** o mapeamento está sobre o loop *desse* arquivo, é LUKS2 e não tem sistema de arquivos.
- **Prova a recuperação da frase:** depois do `luksFormat`, pede que a frase seja guardada no gerenciador de senhas e
  digitada de lá (`--test-passphrase`). Se não abrir, para.
- **Nunca apaga nada sozinho:** se falhar, mostra o estado e os comandos de desfazer.

Equivalente manual, só para leitura (é o que o script faz, na mesma ordem):

```bash
# 0. Espaço: ≥ 60 GiB livres em / (plano de limpeza: B3 §3)
infra/homolog/space_report.sh
sudo apt install --no-install-recommends cryptsetup-bin   # A4: só o binário; o pacote "cryptsetup" traria initramfs/dracut
cryptsetup --version                                      # 2.8.4

# 1. Arquivo-contêiner fora de /home e fora do data-root do Docker
sudo install -d -m 0700 -o root -g root /var/lib/pulso-homolog
sudo fallocate -l 32GiB /var/lib/pulso-homolog/pulso-homolog.luks
sudo chmod 0600 /var/lib/pulso-homolog/pulso-homolog.luks
df -B1G --output=avail /                                  # §2.1

# 2. LUKS2. Pede YES e a frase duas vezes; frase forte, guardada no gerenciador de senhas do Victor
sudo cryptsetup luksFormat --type luks2 --cipher aes-xts-plain64 --key-size 512 --pbkdf argon2id \
  --label pulso-homolog /var/lib/pulso-homolog/pulso-homolog.luks
sudo cryptsetup luksDump /var/lib/pulso-homolog/pulso-homolog.luks | grep -E '^Version|cipher:|Key:|PBKDF'

# 3. Abrir e formatar. Num arquivo, o cryptsetup aloca o loop sozinho, com autoclear (some no close)
sudo cryptsetup open /var/lib/pulso-homolog/pulso-homolog.luks pulso-homolog
sudo mkfs.ext4 -m 0 -L pulso-homolog-fs /dev/mapper/pulso-homolog      # -m 0: sem os 5 % reservados ao root

# 4. Ponto de montagem IMUTÁVEL, aplicado com o volume DESMONTADO
sudo install -d -m 0755 -o root -g root /mnt/pulso-homolog
sudo chattr +i /mnt/pulso-homolog
lsattr -d /mnt/pulso-homolog                              # ----i---------e------- /mnt/pulso-homolog
sudo touch /mnt/pulso-homolog/teste                       # PRECISA falhar, mesmo como root

# 5. Montar e entregar ao usuário (o chown e o chmod valem para a raiz do volume montado)
sudo mount -o nodev,nosuid,noexec /dev/mapper/pulso-homolog /mnt/pulso-homolog
sudo chown "$USER": /mnt/pulso-homolog && chmod 0700 /mnt/pulso-homolog

# 6. Conferir (§2.3) e criar a estrutura (A7: o init exige o volume da A6 e o swap desligado)
infra/homolog/homolog.sh encryption-check /mnt/pulso-homolog
infra/homolog/homolog.sh init --check                     # só confere; não escreve nada
sudo swapoff -a && swapon --show                          # vazio
infra/homolog/homolog.sh init
```

**Por que esta ordem:**
- O `chattr +i` vem **antes** do primeiro `mount`. Com o volume montado, o mesmo comando atingiria a raiz do
  volume, e a homologação inteira ficaria sem escrita.
- O `mount` sobre um diretório imutável funciona: montar não altera o diretório.
- Com o volume desmontado, nem o root cria `pgdata` no disco sem cifra.
- O `noexec` não atrapalha: nada é executado a partir do volume.

**Bind mounts e permissões.** Só o Postgres recebe dados do volume. A config entra nos contêineres como variáveis
de ambiente (`env_file`), nunca como arquivo montado.

| Caminho no volume | Dono, modo | Quem usa |
|---|---|---|
| `/mnt/pulso-homolog` | `victor`, 0700 | `homolog.sh` no host |
| `config/` | `victor`, 0700; arquivos 0600 | CLI do `docker compose` (lê `compose.env` e `app.env`) |
| `pgdata/` | uid do `postgres` do contêiner (70), 0700 | serviço `postgres`, pelo volume local `bind` (`PULSO_HOMOLOG_PGDATA_DIR`) |
| `vault/`, `backups/`, `logs/`, `tmp/` | `victor`, 0700 | `homolog.sh` no host (cofre, dumps, `watch.log`, temporários) |

O `homolog.sh init` cria `pgdata` vazio, e o entrypoint do Postgres o entrega ao uid 70 na primeira subida. A
validação sintética confere dono e modo de cada linha.

### 2.3 Como a montagem é conferida

Não basta o diretório existir: desmontado, `/mnt/pulso-homolog` é um diretório vazio no disco sem cifra. O
`homolog.sh` (`encrypted_mount`) confere, para **cada** caminho crítico:
- raiz, `config/`, `compose.env`, `app.env`, `PULSO_HOMOLOG_PGDATA_DIR`, `vault/`, `backups/`, `logs/` e `tmp/`.

Três verificações:
1. `findmnt --target` resolve a montagem real do caminho (`realpath` antes, para seguir links simbólicos).
2. A origem é um device-mapper.
3. O uuid do dm, lido em `/sys/block/dm-N/dm/uuid` sem root, começa com `CRYPT-LUKS2-`. Isso exclui dm-crypt
   `plain` e qualquer outro dm.

Todos os caminhos precisam estar na **mesma** montagem. `preflight`, `up`, `migrate` e `restore` param se algum
estiver fora. O `preflight` também acusa:
- montagem sem `nodev,nosuid` (AVISO);
- swap ativo (FALHA);
- apport ativo (AVISO).

Conferência manual, só leitura: `infra/homolog/homolog.sh encryption-check /mnt/pulso-homolog`.

### 2.4 Cabeçalho LUKS: cópia, riscos e ensaio

O cabeçalho (cerca de 16 MiB no início do arquivo) guarda os keyslots. Se ele se corromper, os dados se perdem
mesmo com a frase certa. A cópia dele **também é uma chave**. Pela documentação oficial (`cryptsetup-luksHeaderBackup(8)`):
- uma cópia, junto com qualquer frase válida **na hora da cópia**, decifra o volume, mesmo depois de a frase ser
  trocada ou removida;
- com uma cópia guardada, o `luksErase` não basta para destruir os dados.

**Ensaio antes do disco real:** `sudo infra/homolog/luks_rehearsal.sh --run` (sem `--run`, só mostra o roteiro).
- Volume de 64 MiB em `/dev/shm`, com chaves aleatórias. O ponto de montagem fica num ext4 de ensaio.
- Ensaia 4 coisas: o `chattr +i`, o `mount` sobre o diretório imutável, o `encryption-check` e o autoclear do loop.
- Mostra 2 riscos: depois da troca de senha, a senha antiga volta a abrir com o cabeçalho antigo; e o `luksErase`
  não destrói os dados enquanto existir uma cópia do cabeçalho.
- O ensaio **tenta** `--header-backup-file /dev/stdout` e registra o resultado, sem presumir. **Resultado de 08/11:**
  recusado com código 1 ("Requested header backup file /dev/stdout already exists."), tanto com a saída num arquivo
  quanto num pipe. A cópia em arquivo sai com modo 0400, dono root, 16 MiB. O procedimento abaixo não usa o stdout.

**Procedimento real (A8): `infra/homolog/homolog.sh luks-header-backup`.** Rode como o seu usuário, sem `sudo` na
frente: o comando pede o `sudo` só para o `cryptsetup` e para ler o cabeçalho.

Pré-requisitos (o comando confere cada um e para antes de copiar qualquer coisa):
- swap desligado;
- volume da homologação no lugar;
- `PULSO_OFFSITE_DIR` montado e independente (§3.4);
- `PULSO_VAULT_RECIPIENTS` com as duas chaves (§3.3);
- `/dev/shm` em tmpfs.

O que o comando faz, em ordem:
1. Confere que `/var/lib/pulso-homolog/pulso-homolog.luks` é um arquivo comum com o UUID da A6
   (`52f0b7c9-402c-49e2-8bfb-199754bf6e37`).
2. Grava o cabeçalho num diretório root 0700 em `/dev/shm`. A cópia também precisa ter o mesmo UUID.
3. **Prova a recuperação antes de copiar:** `cryptsetup open --test-passphrase --readonly --header <cópia>`. Esse
   teste não cria mapeamento, não grava e não lê o cabeçalho do arquivo real. Ele pede a frase atual.
4. Cifra para as duas chaves no destino de fora (`luks/pulso-homolog.luksheader.<UTC>.gpg`) e confere os `ENC_TO`
   sem chave privada.
5. Grava o `.sha256` e confere no destino. Depois faz a ida e volta: decifra com a chave do Victor só para um pipe e
   compara o SHA-256 com o do cabeçalho original. Acrescenta uma linha em `luks/INDEX.tsv` com o UTC, o arquivo, o
   SHA-256 e o UUID.
6. Apaga o `/dev/shm` na saída, inclusive se falhar ou for interrompido. Não usa `/dev/stdout` nem `tee`, e nada
   além de nomes e SHA-256 vai para a tela.

**Recuperação, se o cabeçalho do arquivo se corromper**, com o volume fechado e o swap desligado. O
`luksHeaderRestore` vem só depois de o `--test-passphrase` com a cópia funcionar:

```bash
H=$(sudo mktemp -d /dev/shm/pulso-luks-restore.XXXXXX)
gpg --decrypt "$PULSO_OFFSITE_DIR/luks/<arquivo>.gpg" | sudo tee "$H/cabecalho" >/dev/null   # tmpfs; nada vai para o disco
sudo cryptsetup luksUUID "$H/cabecalho"                     # 52f0b7c9-402c-49e2-8bfb-199754bf6e37
sudo cryptsetup open --test-passphrase --readonly --header "$H/cabecalho" /var/lib/pulso-homolog/pulso-homolog.luks
sudo cryptsetup luksHeaderRestore /var/lib/pulso-homolog/pulso-homolog.luks --header-backup-file "$H/cabecalho"
sudo rm -rf "$H"
```

O `tee` aqui só grava num arquivo do tmpfs (a saída vai para `/dev/null`). Num ensaio em outra máquina, sem o
contêiner, basta decifrar para o `/dev/shm` e rodar `cryptsetup luksDump`: confere o UUID e os keyslots sem frase.
O ensaio do `luksHeaderRestore` já foi feito num volume descartável (A5, passo 7).

- A cópia só existe cifrada, no destino fora da máquina. A frase do LUKS fica só com o Victor. O Arede, com o
  cabeçalho e sem a frase, não abre nada.
- **Trocar a frase** (`luksChangeKey`) não invalida cópias antigas:
  - faça uma cópia nova e destrua as antigas;
  - se houver suspeita de que frase e cabeçalho vazaram juntos, trocar a frase não basta: crie um volume novo e
    use o `restore` (§8.1), ou faça `cryptsetup reencrypt`.

### 2.5 Reboot: desbloqueio manual, e o Postgres nunca sobe fora do volume

Sem `crypttab`, sem arquivo de chave e sem desbloqueio automático, de propósito. Depois de um reboot:

```bash
sudo cryptsetup open /var/lib/pulso-homolog/pulso-homolog.luks pulso-homolog
sudo mount -o nodev,nosuid,noexec /dev/mapper/pulso-homolog /mnt/pulso-homolog
infra/homolog/homolog.sh encryption-check /mnt/pulso-homolog && infra/homolog/homolog.sh up
```

**Antes do desbloqueio** (RTO manual; o tempo conta como indisponibilidade, §8):
- O Docker tenta religar os contêineres (`restart: unless-stopped`).
- O Postgres **não sobe**: o volume `pgdata` é um bind de `/mnt/pulso-homolog/pgdata`, e esse caminho não existe com
  o volume trancado. O diretório imutável impede que alguém, ou algum programa, o crie no disco sem cifra.
- API e worker ficam sem banco; a entrada do webhook responde 502, nunca 200. Os webhooks desse intervalo se perdem.

**Onde isso foi testado:**
- `make homolog-check` §9b: com o `pgdata` ausente, `docker compose up` e `docker start` são recusados e nada é
  recriado; `homolog.sh up` fora de um volume LUKS2 é recusado.
- O ensaio (§2.4) prova o diretório imutável.
- Falta o reboot real (B9).

### 2.6 Desmontar e destruir

- **Desmontar:** `homolog.sh down`, depois `sudo umount /mnt/pulso-homolog` e `sudo cryptsetup close pulso-homolog`.
  - Se aparecer "target is busy", algum terminal está dentro do volume.
- **Fim da homologação:** destruir o volume **e** todas as cópias do cabeçalho (§2.4). Os backups GPG fora da máquina
  seguem a retenção da D19.
  ```bash
  sudo cryptsetup erase /var/lib/pulso-homolog/pulso-homolog.luks
  sudo rm /var/lib/pulso-homolog/pulso-homolog.luks
  sudo chattr -i /mnt/pulso-homolog
  sudo rmdir /mnt/pulso-homolog
  ```
- O data-root do Docker nunca muda de lugar: as imagens não têm dados, e o que fica lá está no §9.

## 3. Preparar a máquina

### 3.1 Incidente de 07/11/2026, 14:00: Docker reiniciou os Postgres de outros projetos

- **Causa (logs do sistema):** uma atualização de pacotes pela interface do Ubuntu (`aptdaemon`, de 13:58:57 a
  14:01:56) atualizou `containerd.io` (2.3.3 → 2.4.2), `docker-ce` (29.7.2 → 29.9.3), `docker-compose-plugin` e
  `docker-buildx-plugin`.
- **Efeito:**
  - o systemd parou o containerd às 14:00:47 e reiniciou o Docker às 14:01:16;
  - todos os contêineres foram parados e recriados, inclusive `disparador-db` e `deal-catcher-postgres`;
  - os testes em curso receberam `terminating connection due to administrator command`.
- **Não foi o Pulso:** o smoke já tinha terminado e só mexe no próprio projeto descartável.
- **Por que importa na homologação:** a mesma atualização no T0 derrubaria o receptor por cerca de 30 s. **A
  360dialog pode não reenviar** o que for recusado nesse intervalo.

Medidas, todas do Victor, com `sudo`, e conferidas pelo `homolog.sh preflight`:

```bash
sudo apt-mark hold docker-ce docker-ce-cli containerd.io docker-compose-plugin docker-buildx-plugin
# Durante a janela: desligar o unattended-upgrades e o download automático do Software do Ubuntu
sudo sed -i 's/Unattended-Upgrade "1"/Unattended-Upgrade "0"/' /etc/apt/apt.conf.d/20auto-upgrades
# Nesta máquina não há o esquema org.gnome.software (conferido em 07/11/2026): a atualização do incidente veio
# pelo aptdaemon (update-notifier). Desligar em "Programas e atualizações" → Atualizações → "Notificar" = Nunca,
# e não clicar em "Instalar" durante a janela.
# Depois da homologação: sudo apt-mark unhold ... e reativar
```

### 3.2 Energia, suspensão e rede

- A suspensão automática na tomada já está desligada (`sleep-inactive-ac-type = nothing`). Na bateria, ela não foi
  conferida. Manter na tomada; o preflight acusa bateria.
- Tampa fechada: confira `HandleLidSwitchExternalPower` em `/etc/systemd/logind.conf`, ou mantenha a tampa aberta.
- Rede cabeada, se possível, e sem VPN que troque de rota no meio da janela.

### 3.3 Chaves GPG e cópia fora da máquina (requisito antes de dados reais)

- **Duas chaves, duas pessoas.** Victor e Arede geram, cada um na própria máquina, um par GPG com senha, e trocam
  as chaves públicas conferindo o fingerprint por telefone.
  - Os dois fingerprints **completos** (40 hexadecimais) vão em `PULSO_VAULT_RECIPIENTS`.
  - `homolog.sh` recusa menos de 2, fingerprint curto, repetido, ou chave revogada ou expirada.
  - Cada arquivo cifrado é conferido **sem chave privada** (`gpg --list-only`): ele precisa abrir para cada um dos
    dois.
  - A chave do Arede permite recuperar o cofre, os backups e a configuração **sem** a máquina do Victor.
  - Nenhuma chave privada é gerada, copiada ou exportada pelos scripts.
- **Segunda cópia independente (`PULSO_OFFSITE_DIR`).** Recomendação do B3: um disco USB externo só para isso.
  - Formatado em LUKS2 com **outra frase**, montado só durante a cópia e guardado em outro lugar entre as janelas.
  - Os arquivos já chegam cifrados com GPG; o LUKS do disco esconde também nomes, tamanhos e horários.
  - A formatação desse disco apaga o que houver nele: é uma autorização própria (B3, A9).
  - Uma pasta sincronizada com um serviço só com decisão do controlador: transferência internacional, P8 da D19.
- O que vai para o destino, sempre cifrado:
  - dumps (`*.dump.gpg`);
  - pacotes de configuração (`*.config.tar.gpg`);
  - SHA-256 de cada um;
  - cofre (`vault/`) e manifesto;
  - cópia do cabeçalho LUKS (`luks/`, §2.4).

**Passo a passo do Arede** (na máquina DELE; nada disto roda na máquina do Victor):

```bash
gpg --full-generate-key
# (9) ECC (sign and encrypt) *default* → Curve 25519 (cria a subchave de cifragem cv25519). NÃO escolha "sign only"
# validade: 2y · nome e e-mail reais · senha forte, guardada no gerenciador de senhas dele
gpg --list-secret-keys --with-colons | grep -E '^(sec|ssb)'      # ssb com "e" no campo 12: subchave de cifragem
gpg --output ~/revogacao-pulso.asc --gen-revoke <FPR_A>          # certificado de revogação, guardado fora da máquina
gpg --armor --export <FPR_A> > arede-pulso.pub.asc               # SÓ a pública (nunca --export-secret-keys)
gpg --fingerprint <FPR_A>                                        # anotar os 40 hexadecimais
```

- A chave privada nunca sai da máquina do Arede. Ele faz uma cópia de segurança dela (`--export-secret-keys`) num
  pendrive cifrado próprio, guardado com ele: sem ela, ele não decifra nada se a máquina dele falhar.
- Ele envia o `arede-pulso.pub.asc` por qualquer canal: e-mail, chat ou pendrive. A chave pública não é segredo.
- **O fingerprint é conferido por outro canal:** uma ligação de voz, com o Arede lendo os 40 hexadecimais e o Victor
  conferindo no próprio terminal. Nunca pela mesma mensagem que trouxe a chave.

**No Victor**, depois da ligação:

```bash
gpg --import arede-pulso.pub.asc
gpg --with-colons --list-keys <FPR_A> | awk -F: '$1=="pub"||$1=="sub"{print $1, "validade="$2, "uso="$12}'
#   pub ... uso=scESC  (ou "scE": o E maiúsculo diz que a chave inteira serve para cifrar)
#   sub ... uso=e      (validade diferente de r/e/i/d: não revogada, não expirada)
gpg --fingerprint <FPR_A>        # igual ao que o Arede leu na ligação
```

Em `compose.env`: `PULSO_VAULT_RECIPIENTS=<FPR_V>,<FPR_A>`, os dois com 40 hexadecimais, sem espaço. Depois,
`homolog.sh preflight` deve dar OK em "destinatários GPG". Uma chave sem subchave `e` é recusada na hora de cifrar,
e o `verify_recipients` só aceita os pacotes `ENC_TO` de subchaves `e`.

### 3.4 Disco externo da cópia independente (A9)

Ferramenta: `infra/homolog/offsite_create.sh`.

- **Sem argumento: só lista.** Sem root, mostra cada disco por caminho estável (`/dev/disk/by-id/…`) com o motivo
  de ser aceito ou recusado. **Nunca escolhe** um disco sozinho.
- **`sudo … --inspect /dev/disk/by-id/usb-…`: só leitura.** Mostra:
  - modelo, número de série, WWN, capacidade em bytes e partições;
  - as assinaturas que seriam apagadas (`wipefs -n`);
  - os processos com o disco aberto (`fuser`).
- **Recusas**, já na listagem:
  - qualquer coisa que não seja `/dev/disk/by-id/usb-…`, como `/dev/sdX`, `nvme-…`, `ata-…` ou uma partição;
  - transporte diferente de `usb`; disco não removível; só leitura; sem número de série; menor que 32 GiB
    (`PULSO_OFFSITE_MIN_GIB`);
  - o disco de qualquer montagem desta máquina, inclusive o NVMe do sistema;
  - disco montado, com holder dm ou md, ou em uso como swap.
- **`sudo … --run /dev/disk/by-id/usb-…` (A9, autorização própria):**
  1. Refaz a inspeção.
  2. Pede o **número de série lido no rótulo físico** e a frase `FORMATAR <série>`.
  3. Refaz a identificação, para o caso de o disco ter sido trocado durante as perguntas.
  4. Só então: `wipefs --all` (se havia assinaturas) e `luksFormat` LUKS2 com **outra frase**.
  5. Prova que a frase guardada abre o disco, e que essa mesma frase **não** abre o volume da homologação.
  6. `mkfs`, ponto `/mnt/pulso-offsite` imutável, montagem `nodev,nosuid,noexec` e `backups/`, `vault/`, `luks/` e
     `IDENTIDADE.txt` (caminho estável, série, UUID LUKS e data; nenhum segredo).
- **Impacto:** apaga tudo o que houver no disco, de forma irreversível. Use um disco **dedicado** e novo, ou um cujo
  conteúdo já esteja copiado em outro lugar.
- **Uso no dia a dia:** abrir e montar só durante a cópia; depois, `sync; sudo umount /mnt/pulso-offsite && sudo
  cryptsetup close pulso-offsite`. Entre as janelas, o disco fica longe do notebook.
- **O `homolog.sh` confere a independência** em `preflight`, `backup`, `vault-store` e `luks-header-backup`. O destino
  precisa estar noutro volume dm-crypt LUKS2, que não seja o da homologação, sobre um disco físico que não seja o do
  sistema. Um arquivo-contêiner em loop no mesmo NVMe é recusado.
- **Recuperação:**
  - **disco perdido ou com defeito:** os originais continuam no volume da homologação. Prepare outro disco (A9 de
    novo), rode `backup`, `vault-store $ROOT/vault/originals/<sha>.json <sha>` para cada item do manifesto (recopia a versão
    cifrada) e `luks-header-backup`;
  - **frase do disco perdida:** o disco vira lixo; repita a A9 num disco limpo;
  - **notebook perdido:** a cópia de fora tem o necessário para o §8.2, com a chave do Victor ou do Arede.

**Alternativa: backup remoto cifrado** (não configurado; depende da D19).

| | Disco USB dedicado (recomendado agora) | Serviço remoto (S3, B2, Drive…) com arquivos já cifrados por GPG |
|---|---|---|
| Independência | Física, se guardado longe do notebook; perde junto num incêndio ou roubo se ficar ao lado | Geográfica |
| Dados pessoais | Não saem da posse do Victor | Mesmo cifrados, são dados pessoais tratados por um operador, possivelmente fora do Brasil: transferência internacional e contrato (D19, P8). **Decisão pendente do controlador** |
| Credenciais e superfície | Nenhuma | Chave de acesso do serviço guardada na máquina; bucket mal configurado |
| Metadados | O LUKS esconde nomes, tamanhos e horários | Nomes, tamanhos e horários visíveis ao provedor |
| Custo e tempo | Um disco (≥ 64 GB); minutos | Assinatura, conta e configuração; exige decisão |
| Disciplina | Lembrar de conectar, copiar e guardar | Automática |

Com a D19 aberta, o caminho é o USB. O remoto pode ser uma **terceira** cópia depois da decisão, sem substituir o
disco.

## 4. Subida (sem dado real)

```bash
infra/homolog/homolog.sh init                     # volume da A6 montado e swap desligado; config com segredos (0600)
# editar $ROOT/config/compose.env: PULSO_OFFSITE_DIR, PULSO_VAULT_RECIPIENTS, PULSO_NGROK_URL
infra/homolog/homolog.sh build                    # tag = commit (recusa árvore suja)
infra/homolog/homolog.sh preflight                # tudo OK antes de seguir
infra/homolog/homolog.sh migrate                  # banco novo: cria papéis e migra até o head
infra/homolog/homolog.sh up && infra/homolog/homolog.sh admin && infra/homolog/homolog.sh ca
```

- Painel: `https://app.localhost:28443`. Importe `$ROOT/config/caddy-root.crt` no Chrome (`homolog.sh ca` mostra
  como) e entre com `ADMIN_EMAIL` e `ADMIN_PASSWORD` do `app.env`.
- Com `WA_PROVIDER=mock`, o receptor fica desligado (perfil `disabled`): nenhum evento é aceito, nem pelo ngrok.

### 4.1 Pilha mock persistente antes da A8 e da A9 (`PULSO_HOMOLOG_MOCK_LOCAL=1`)

Decisão do Victor (10/11/2026): validar a aplicação no volume da A6, só com mock e dados sintéticos, sem esperar o
disco externo nem a chave do Arede.

```bash
export PULSO_HOMOLOG_MOCK_LOCAL=1
infra/homolog/homolog.sh build && infra/homolog/homolog.sh preflight
infra/homolog/homolog.sh migrate && infra/homolog/homolog.sh up && infra/homolog/homolog.sh admin
```

**O preflight roda inteiro.** No mock-local, só 3 FALHAS viram AVISO, porque protegem dados reais que ainda não
existem: o hold do Docker, os destinatários GPG e o destino de fora. **Swap, tag da imagem, portas, T11 e o gate de
criptografia continuam FALHA.**

O mock-local acrescenta FALHAS próprias:
- **Atalhos sintéticos:** `PULSO_HOMOLOG_SYNTHETIC`, `ALLOW_UNENCRYPTED` ou `SKIP_PREFLIGHT` definidos.
- **Volume:** a raiz não é `/mnt/pulso-homolog`, ou o volume não confere com a identidade completa da A6 (o mesmo
  gate do `init`).
- **Projeto e banco:** projeto diferente de `pulso-homolog`, ou `pgdata` fora de `/mnt/pulso-homolog/pgdata`.
- **`app.env`:** alguma atribuição de `WA_PROVIDER` diferente de `mock` (aceita espaço, `export` ou aspas), ou
  alguma das 11 chaves de credencial ou identidade de canal preenchida (D360, Meta, `WA_BUSINESS_PHONE`). Ou
  `WA_REAL_SEND_ENABLED` / `D360_DIRECT_WEBHOOK_CONFIRMED` iguais a `true`.
- **Máquina:** swap ativo ou ngrok em execução.
- **Configuração efetiva do Compose** (lida sem exibir valores), para `api`, `worker`, `migrate` e `tools`: provedor
  diferente de `mock`, T11 diferente de `false`, `APP_ENV` diferente de `production` (é ele que mantém o receptor
  desligado), credencial preenchida, banco que não seja o `postgres` do projeto, `pgdata` que não seja o bind do
  volume, ou alguma porta fora do `127.0.0.1`.

Outras regras:
- `PULSO_HOMOLOG_SKIP_PREFLIGHT=1` agora só vale com `SYNTHETIC=1` e `ALLOW_UNENCRYPTED=1` (`make homolog-check`), e
  nunca junto com o mock-local.
- `homolog.sh ngrok` é recusado com `WA_PROVIDER=mock` e no mock-local.
- Testes negativos: `backend/tests/unit/test_homolog_mock_local.py`.

### 4.2 Recepção real, sem envio (`PULSO_HOMOLOG_RECEIVE_ONLY=1`)

Decisão do Victor (10/11/2026): receber o tráfego real da 360dialog (coexistência concluída) antes da A8 e da A9.
Só recepção: T11 fechada e processador global desligado.

```bash
infra/homolog/receive_config.sh            # domínio do ngrok, phone_number_id, WABA ID e a chave (sem eco)
export PULSO_HOMOLOG_RECEIVE_ONLY=1
infra/homolog/homolog.sh preflight && infra/homolog/homolog.sh up
ngrok http 127.0.0.1:28090 --url https://<domínio fixo> --traffic-policy-file infra/homolog/ngrok-policy.yml   # pelo Victor
```

- **`receive_config.sh`** grava o `app.env` com cópia `*.pre-receive.<UTC>`. A chave nunca vai para argv, log ou
  terminal.
- **O receive-only tolera só 2 FALHAS como AVISO:** destinatários GPG e destino de fora. O hold do Docker continua
  FALHA.
- **FALHAS próprias:**
  - outro modo junto;
  - volume fora da identidade da A6;
  - `WA_PROVIDER` diferente de `d360`;
  - `D360_BASE_URL` que não seja a de produção;
  - cliente diferente de `direct`;
  - webhook direto não confirmado;
  - usuário Basic diferente de `pulso`;
  - chave curta;
  - segredo HMAC preenchido;
  - IDs de canal não numéricos, iguais entre si ou com cara de telefone;
  - chaves Meta preenchidas;
  - T11 diferente de `false`;
  - `WEBHOOK_PUBLIC_URL` diferente de `PULSO_NGROK_URL` + `/webhooks/whatsapp`;
  - swap ativo;
  - configuração efetiva do Compose divergente.
- **Perfil do webhook:** `d360_production_direct`. Exige o Basic e confere o canal (WABA em `entry.id` e
  `metadata.phone_number_id`). Canal divergente vai para a quarentena, com os bytes guardados.
- **Testes negativos:** `backend/tests/unit/test_homolog_receive_only.py`.
- **Processar um evento** sem ligar o processador global: só com autorização pontual, num contêiner `tools`
  descartável e com filtro por id. Foi o que se fez com o ev#906 (B3 §7.10).

### 4.3 Inbox mínima (B12/F05)

`/inbox` no painel, só leitura.
- Lista as conversas, das mais recentes para as mais antigas, com:
  - busca por nome ou telefone;
  - filtro de janela aberta;
  - paginação;
  - telefone mascarado.
- Mostra as mensagens da conversa: recebidas à esquerda, enviadas à direita, com status e origem.
- **API:** `GET /conversations` e `GET /conversations/{id}/messages`. Exigem login e nunca devolvem o payload bruto.
- **A Inbox nunca processa eventos:** ela mostra só o que já virou mensagem. Com `EVENT_PROCESSOR_ENABLED=false`, as
  mensagens novas ficam em `webhook_events` e não aparecem.
- **Testes:** `tests/integration/test_conversations_api.py` e `src/pages/inbox/InboxPage.test.tsx`.

## 5. Webhook pelo ngrok

- **Domínio fixo:** o `ngrok.yml` desta máquina não tem domínio configurado e o `.env` de desenvolvimento só traz o
  exemplo.
  - O domínio estático da conta aparece no painel do ngrok (Domains). Ele vai em `PULSO_NGROK_URL`, no
    `compose.env`, e em `WEBHOOK_PUBLIC_URL`, no `app.env`.
  - O authtoken fica **só** no `~/.config/ngrok/ngrok.yml`: não entra no Pulso.
- **Túnel:** `infra/homolog/homolog.sh ngrok` encaminha para `127.0.0.1:28090` com `ngrok-policy.yml`.
  - Só `POST /webhooks/whatsapp` atravessa. Painel, login e `/system` nunca ficam públicos.
  - Abrir o túnel é passo do checklist e exige sua autorização: ele expõe o receptor na internet.
- **Perfil de autenticação** (no `app.env`, no pré-T0):
  - provedor e canal: `WA_PROVIDER=d360`, `D360_BASE_URL=https://waba-v2.360dialog.io`, `D360_CLIENT_TYPE=direct`, e
    `D360_PHONE_NUMBER_ID` e `D360_WABA_ID`, que vêm do Hub;
  - credenciais: `D360_API_KEY` e `WEBHOOK_BASIC_PASS`, já gerada com 64 caracteres;
  - trava: `D360_DIRECT_WEBHOOK_CONFIRMED=true` **só com a resposta escrita da D10**. Sem ela, o boot recusa.
  - Se o suporte disser que há HMAC para cliente direto, use `D360_CLIENT_TYPE=partner` e
    `D360_WEBHOOK_SIGNING_SECRET`.
### 5.1 Cadastro do webhook: MANUAL pelo Hub da 360dialog (decisão do Victor, 07/11/2026)

- O `scripts/register_webhook.py` **não muda**: continua recusando produção e amarrado ao banco do sandbox.
- O Pulso não chama a 360dialog para cadastrar nada. Quem cadastra é o Victor, no Hub, no dia do T0, com autorização
  expressa.
- **Fonte dos passos:** o que o repositório já registrou da documentação oficial (`auditoria/GUIA_360DIALOG_SANDBOX_PRODUCAO_ATUALIZADO.md`
  §E.2, `<https://docs.360dialog.com/docs/waba-messaging/webhook>`, `<https://docs.360dialog.com/docs/hub/api-key.md>`).
  - A documentação **não** foi reconsultada nesta tarefa (sem chamadas externas).
  - **Na véspera**, o Victor abre essas duas páginas e confere se os nomes das telas e dos campos ainda batem.
    Divergência = parar e registrar antes do T0.

**Fatos oficiais já registrados:**
- Cadastro no **nível do número** (recomendado; prevalece sobre o da WABA). O da WABA (`override_all`) **não** é usado.
- O cadastro tem `url` e `headers`. O cabeçalho é `Authorization: Basic <base64 de usuário:senha>`.
- A URL precisa de HTTPS válido e de resposta 200 em até 5 s. Falhas são reenviadas por até 7 dias, com backoff.
  - O Pulso **não presume** esse reenvio (§8): toda indisponibilidade é registrada.
- A chave da API do canal aparece **uma única vez**. Gerar outra **revoga todas as anteriores**.
- Com "Managed by partner" no canal, quem gera a chave é o parceiro. Para cliente direto isso **não** deve aparecer:
  se aparecer, é NO-GO (a modalidade está errada, checklist D1).

**Preparo (antes do T0, sem nada externo):**
1. `WEBHOOK_PUBLIC_URL` no `app.env` = `PULSO_NGROK_URL` + `/webhooks/whatsapp`, exatamente.
2. `WEBHOOK_BASIC_USER=pulso` e `WEBHOOK_BASIC_PASS`, já gerada pelo `init` (64 hex). Não trocar depois do cadastro: a
   senha cadastrada no Hub e a do `app.env` precisam ser idênticas.
3. Ensaio local do cabeçalho com o mock (ver o passo 3 abaixo), colando num editor local e apagando em seguida.

**No T0, depois do canal conectado (checklist, anexo 1, T5–T8):**
1. **Chave do canal:** Hub → canal → API Settings → "Generate new API Key" → confirmar com `GENERATE`.
   - Colar **direto** no `app.env` (`D360_API_KEY=`), aberto num editor. Nunca no terminal, em chat ou em print.
2. **Ids do canal:** `phone_number_id` e WABA ID do Hub → `D360_PHONE_NUMBER_ID` e `D360_WABA_ID` no `app.env`.
   Depois, `homolog.sh up` e conferir `/health` com `provider=d360`.
3. **Valor do cabeçalho**, gerado na máquina e posto só na área de transferência (não aparece na tela nem no histórico
   do shell; `--paste-once` limpa depois de uma colagem):

   ```bash
   ( f=/mnt/pulso-homolog/config/app.env   # o PULSO_HOMOLOG_ROOT escolhido
     u=$(grep -m1 '^WEBHOOK_BASIC_USER=' "$f" | cut -d= -f2- | awk '{print $1}')
     p=$(grep -m1 '^WEBHOOK_BASIC_PASS=' "$f" | cut -d= -f2- | awk '{print $1}')
     printf 'Basic %s' "$(printf '%s:%s' "$u" "$p" | base64 -w0)" | wl-copy --paste-once )
   ```

   - Risco: um gerenciador de histórico da área de transferência guardaria o valor. Confira que não há nenhum ativo.
   - O valor é uma credencial: quem o tiver consegue gravar eventos falsos no receptor.
4. **Hub → canal → webhook do número:**
   - URL = `WEBHOOK_PUBLIC_URL`;
   - cabeçalho: nome `Authorization`, valor colado do passo 3 (começa com `Basic `, com espaço).
   - Salvar. Não cadastrar outros cabeçalhos.
5. **Validar o recebimento:**
   - A resposta do Hub ao salvar **não** prova nada. A prova é o **primeiro evento real autenticado** (T8): uma
     mensagem do celular pessoal do Victor para o número final 6706.
   - Esperado em `homolog.sh status`: evento novo com `auth_profile=d360_production_direct`, fora da quarentena.
   - `homolog.sh logs api` com 401 depois do cadastro = cabeçalho errado: refazer os passos 3–4. Nada é gravado
     com 401, então nada se perde no banco, mas a mensagem do intervalo se perde (registrar).
   - Evento em quarentena `channel_mismatch` = ids errados no `app.env` (checklist, anexo 1, T9).
   - Nada chega em 2 min: conferir o túnel (`watch`), a URL cadastrada (com `/webhooks/whatsapp`) e o `/health`.
6. Registrar: horário do cadastro (UTC e São Paulo) e do primeiro evento. O intervalo entre o T0 e o primeiro
   evento conta como indisponibilidade.

**Rotação:** trocar a senha Basic = gerar outra no `app.env`, `up`, e recadastrar o cabeçalho no Hub, nessa ordem
(entre um passo e outro, os eventos recebem 401). Só com plantão e registro da janela.

### 5.2 Monitor

- `homolog.sh watch` repete, a cada 60 s:
  - `POST` sem credencial na entrada local **e** na URL pública. O esperado é 401: túnel, Caddy e API de pé, sem
    gravar nada;
  - heartbeat do worker, saúde dos contêineres e espaço em disco.
  - Alerta na área de trabalho e em `$ROOT/logs/watch.log`.

## 6. Envio único autorizado (preparado; T11 continua fechada)

Para, no futuro, enviar **exatamente uma** mensagem (template aprovado) para o WhatsApp pessoal do Victor:

1. `infra/homolog/homolog.sh single-send-authorize --template <nome> --lang pt_BR --minutes 30`
   - Roda com a T11 fechada e **não envia nada**.
   - O número é digitado duas vezes, sem eco. Depois, digita-se `AUTORIZO UM ENVIO`.
   - O banco guarda só o HMAC do número (chave: `JWT_SECRET`), o final, o template, o idioma, o provedor e o prazo.
     Uma autorização ativa por vez.
2. `infra/homolog/homolog.sh single-send --authorization <id> --template <nome> --lang pt_BR`
   - Pede `ABRIR T11 PARA UM ENVIO`.
   - Abre a T11 **só num contêiner descartável** (`docker compose run -e WA_REAL_SEND_ENABLED=true worker …`). Os
     serviços `api` e `worker` continuam com `false`, fixo no compose.
   - O número é digitado de novo e precisa bater com o HMAC. Template, idioma e provedor também. Divergência recusa
     sem gastar a autorização.
3. **Uso único:** a autorização é gasta com commit **antes** do POST.
   - Qualquer desfecho a encerra: aceita, recusada, desconhecida ou erro antes do POST.
   - **Desconhecida nunca é repetida.** Novo envio = nova autorização.
   - Tudo vai para `audit_logs`, sem o número.
4. `single-send-show` lista as autorizações (sem o HMAC); `single-send-revoke` revoga a ativa.
5. **Texto livre dentro da janela de 24 h** (`--text`, no lugar de `--template`):
   - `single-send-authorize --text "<mensagem>" --reply-to-event <id do webhook_events> --minutes 30`
   - `single-send --authorization <id> --text "<mensagem>"`
   - **Só responde** o remetente da mensagem recebida desse evento. O evento precisa ter virado exatamente 1
     mensagem recebida.
   - A autorização fica presa ao SHA-256 do texto exato, e o texto não é guardado nela. Vence pelo prazo ou quando a
     janela fecha, o que vier antes.
   - Janela, supressão e opt-out são conferidos ao autorizar e de novo antes de gastar a autorização.
   - O envio aceito grava a mensagem enviada na conversa, com o wamid. `single-send-show` mostra os status que
     chegaram pelo webhook, sem processar nada.
   - `scripts/send_test.py` recusa envio real com `APP_ENV=production`, para não contornar a autorização.
   - **Testes:** `tests/integration/test_single_send_text.py`.

- **O que isso não libera:** campanhas, outros destinatários, o worker em execução ou uma segunda mensagem.
- **Testado:**
  - 11 testes de integração (`tests/integration/test_single_send.py`), incluindo 5 envios concorrentes com a mesma
    autorização (1 sai, 4 são recusados);
  - na pilha real, com o mock (`make homolog-check`, etapa 12).
- **Atenção:** é uma exceção pontual à regra "abrir a T11 exige mudança revisada do compose" (D23/D24). Ela vale só
  para este teste, com autorização do Victor no próprio dia, e não substitui o Gate D.

### 6.2 Campanha restrita: só os participantes autorizados, no máximo 3 envios (decisões do Victor, 11/11/2026)

Uma campanha criada pela interface, enviada só para os números digitados na autorização, com teto absoluto de
3 POSTs (era 2; passou a 3 para Victor, Arede e Roberto, opção A de 11/11/2026). A T11 abre **só** no executor descartável; `api` e `worker` continuam com `false`. Script:
`backend/scripts/restricted_campaign.py`.

1. **Interface.**
   - Crie e valide a campanha com template APROVADO e de 1 a 3 linhas válidas.
   - Os contatos precisam de opt-in registrado com data. "sim" no CSV ou edição manual, com evidência.
   - **Iniciar.** Com a T11 fechada, nada sai: o worker permanente não reivindica nenhuma linha, e a campanha
     fica "Em andamento" com 0 enviadas.
   - A revisão e o detalhe da campanha (provedor real, de rascunho a pausada) mostram o aviso "Envio real
     automático desabilitado neste ambiente", lido de `GET /system/status` (trava fechada em todos os workers
     ativos). O aviso só informa: o botão Iniciar continua igual.
2. **`homolog.sh campaign-check --campaign ID`** (só leitura, dry-run). Mostra:
   - destinatários válidos, finais, status;
   - template e status dele;
   - opt-in, origem e data;
   - outras campanhas executáveis;
   - T11 deste processo.

   Termina em `PRONTA` ou `NÃO PRONTA` com os motivos.
3. **`homolog.sh campaign-authorize --campaign ID --minutes 60`** (T11 fechada). Recusa:
   - campanha fora de `running`;
   - menos de 1 ou mais de 3 linhas válidas;
   - outra campanha agendada, rodando ou pausada;
   - opt-in sem data;
   - contato suprimido ou descadastrado;
   - template não aprovado;
   - linha já tentada;
   - campanha que já teve autorização.

   Cada número é digitado 2 vezes, sem eco, e precisa casar 1:1 com as linhas, com as variantes do 9º dígito.
   Depois, digita-se `AUTORIZO A CAMPANHA RESTRITA`.
   - Fica em `system_status` (`restricted_campaign:<id>`): HMAC dos números, finais, teto, prazo e o corte de
     eventos (maior `webhook_events.id` no momento).
4. **`homolog.sh campaign-run --campaign ID`.**
   - Pede `ABRIR T11 PARA A CAMPANHA RESTRITA` e roda `worker` descartável com `-e WA_REAL_SEND_ENABLED=true`.
   - Recusa antes de consumir: T11 fechada no processo, fora da janela de envio, ou qualquer item do passo 3 que
     tenha mudado (inclusive linha acrescentada).
   - **Consome a autorização com commit antes do primeiro POST.** Uso único.
   - Reivindica só as linhas desta campanha.
   - A porta do sender confere tudo de sempre (opt-in, supressão, template, janela) e mais:
     - contato fora da allowlist → linha `skipped`, sem POST;
     - **teto**: um UPDATE condicionado em `system_status`, na mesma transação do `locked_at`, conta cada POST
       autorizado (`sends_used < max_sends ≤ 3`). Esgotado, nada é autorizado.
   - 'unknown' nunca é repetido.
   - Termina em `finished` com o resumo.
5. **`homolog.sh campaign-events --campaign ID --follow-minutes 60`** (contêiner `tools`, sem internet).
   - Processa só eventos com id acima do corte, do campo `messages`, em que **todo** evento lógico é mensagem
     recebida ou status de um número autorizado.
   - Usa o processador normal: status não regride, SAIR vira supressão global, a Inbox e o funil atualizam.
   - Ficam pendentes, sem toque: histórico, `smb_app_state_sync`, ecos, eventos anteriores ao corte e outros
     clientes.
   - Vale por 72 h a partir da autorização. O `run` faz o mesmo entre os envios.
6. **`campaign-show`** mostra a autorização (sem HMAC); **`campaign-revoke`** encerra uma autorização ativa e
   barra os POSTs seguintes.

- **Testes:**
  - `tests/integration/test_restricted_campaign.py`;
  - `tests/unit/test_homolog_packaging.py`: a T11 só abre nos 2 contêineres descartáveis.

### 6.3 Go-live controlado: o worker permanente envia SÓ a campanha aprovada (preparado em 12/11/2026)

Motor normal de campanhas (frontend → start/agendamento → worker → 360dialog), sem segundo sender e sem
executor restrito. A abertura é uma decisão explícita de entrada em operação, autorizada à parte.

- **O que muda só no worker** (`infra/homolog/golive.override.yml`; api, web e tools continuam com a T11
  fechada):
  - `WA_REAL_SEND_ENABLED=true`;
  - `WA_SEND_CAMPAIGN_IDS=<ID>` (obrigatório; sem ele o Compose recusa subir). O sender só reivindica essas
    campanhas, e a porta confere de novo antes do POST. Qualquer outra campanha fica na fila, sem tentativa;
  - `EVENT_PROCESSOR_ENABLED=true` com `EVENT_PROCESSOR_INCLUDE_HISTORY=false`: status, respostas, opt-outs
    (SAIR vira supressão global), ecos e sincronização da agenda são processados; os envelopes de histórico
    ficam pendentes e intactos para a importação controlada (§7);
  - `SEND_RATE_PER_SECOND` = `--rate` (padrão 1 msg/s).
- **HTTP 429 / 130429 (estabilização pós-campanha 8):** recusa comprovada (sem wamid) volta à fila **sem gastar
  tentativa** (`rate_limited_count` conta as recusas). O número fica sem POST, em todos os workers, pelo
  Retry-After exato (até 15 min) ou, sem ele, por `WA_RATE_LIMIT_COOLDOWN_SECONDS` dobrando a cada recusa
  seguida, com jitter. O ritmo adaptativo do número cai pela metade a cada recusa (piso 0,02 msg/s) e só volta
  a subir depois de 10 aceites e 5 min sem recusa, nunca acima do autorizado (`GET /system/status` mostra
  `adaptive_rate`, `penalty_level`, `limited_since`). A campanha só pausa sozinha sem nenhum aceite por 15 min
  (`WA_RATE_LIMIT_NO_PROGRESS_MINUTES`) ou com Retry-After acima de 15 min; com progresso, um alerta
  informativo. 429 ambíguo continua `unknown` (nunca reenviado). Retry-After e ids de requisição ficam em
  `last_error_detail`; nunca cabeçalhos de autenticação.
- **Ritmo e prazo pelo admin (frontend, Configuração de envio):** "Ajustar ritmo" muda só o ritmo, até o teto
  aprovado no início (`rate_ceiling_per_second`), sem reiniciar o worker; "Definir/Antecipar prazo final":
  depois do prazo nada sai e a fila (queued/deferred) vira `expired` ("Prazo encerrado"), com tentativas,
  erros e wamid preservados. Campanha iniciada nunca tem o prazo adiado. Ambos auditados.
- **Comandos:**

  ```bash
  infra/homolog/homolog.sh golive-check --campaign ID   # só leitura: status, linhas e outras campanhas
  infra/homolog/homolog.sh golive-on --campaign ID [--rate 1]
  # pede: ABRIR T11 PARA A CAMPANHA ID; recria SÓ o worker (--no-deps)
  infra/homolog/homolog.sh golive-off                   # rollback: recria o worker sem o override
  ```

- O `golive-on` recusa se a campanha não estiver agendada ou em andamento na d360, se houver outra campanha
  agendada, em andamento ou pausada, ou se houver linha executável (queued, sending, deferred, unknown) noutra
  campanha.
- Pausar e cancelar continuam pelo frontend: a porta vê a mudança antes do próximo POST.
- **Rollback:** `golive-off` (SIGTERM: o envio em curso termina e o resto volta à fila). Se o worker não
  responder: `docker stop pulso-homolog-worker-1`; nada fica 'sending' sem POST autorizado, e o que estava
  autorizado vira 'unknown' (nunca reenviado).
- **Testes:** `tests/integration/test_go_live_controls.py` e `tests/unit/test_homolog_packaging.py`.

## 7. Histórico: receber, conferir, cifrar, copiar e recuperar

O arquivo original do Hub é **insubstituível**: a janela não se repete sem offboard. O procedimento só depende de
guardar os bytes, não de saber lê-los. O leitor do Hub (HS2) fica para depois, com o arquivo guardado.

1. **Antes do T0:** configure o Chrome para baixar em `$ROOT/vault/incoming`, no volume cifrado ("Perguntar onde
   salvar"). Assim o arquivo nunca passa pelo `~/Downloads`, que fica em disco sem cifra.
   - SSD não garante apagamento com `shred`; o certo é o arquivo nunca cair no disco sem cifra.
2. **Logo depois do download:** `sha256sum <arquivo>`. Anote o valor no registro da janela; o SHA não é dado
   pessoal.
3. `infra/homolog/homolog.sh vault-store <arquivo> <sha>`:
   - recusa se o SHA não conferir;
   - guarda o original com modo 0400;
   - cifra com GPG para Victor e Arede;
   - copia a versão cifrada e o manifesto para `PULSO_OFFSITE_DIR`;
   - decifra a cópia de fora e confere o SHA.
   - É idempotente: repetir não duplica nada.
4. `infra/homolog/homolog.sh vault-verify` confere o original, a cópia local e a cópia de fora, e
   `infra/homolog/homolog.sh backup` faz o dump cifrado do banco, conferido fora da máquina.
5. **Recuperação:**
   - `vault-restore <sha> <dir>` recupera da cópia de fora, só para um diretório do volume cifrado;
   - `restore-check <dump.gpg>` restaura num Postgres descartável sem rede e em RAM, e compara contagens e o SHA dos
     bytes de webhook;
   - `restore <dump.gpg> [--dry-run]` e `config-restore` restauram de verdade (§8.1, §8.2).
6. **Webhooks durante a importação:** a importação é a etapa C, depois do HS2, com autorização própria.
   - O receptor nunca para: ela roda como contêiner `tools`, separado da API, e os eventos continuam entrando em
     `webhook_events`.
   - **Antes** de importar: `backup` e `vault-verify`. A importação é idempotente e retomável (M8.3 e M8.7).

**Não presumir reenvio da 360dialog.** Tudo o que chegar com o endpoint fora do ar pode estar perdido. Por isso:

- `watch` ligado, com uma pessoa olhando;
- Docker congelado (§3.1), energia na tomada, suspensão desligada;
- registro de cada janela de indisponibilidade (início e fim, em UTC). Depois, as mensagens do intervalo são
  conferidas com o app no celular e com o histórico do Hub.

## 8. Recuperação depois de falhas

| Falha | O que acontece | Recuperação |
|---|---|---|
| Docker reinicia (atualização) | ≈ 30 s fora; `restart: unless-stopped` volta tudo | Evitado pelo `apt-mark hold`; registrar a janela |
| Reboot | Nada sobe até destravar o LUKS; o Postgres não inicia fora do volume (§2.5) | `cryptsetup open` + `mount` + `homolog.sh up`; registrar a janela |
| Túnel do ngrok cai | 360dialog recebe erro; `watch` alerta | `homolog.sh ngrok` de novo (domínio fixo: a URL cadastrada não muda) |
| API ou banco fora | Caddy responde 502/503, nunca 200 | `homolog.sh up` (testado) |
| Worker parado | Eventos acumulam como pendentes, sem perda | `homolog.sh up` (testado) |
| Banco corrompido ou apagado | — | `restore --dry-run`, depois `restore` do último dump (§8.1). Perde o que veio depois do dump |
| Cabeçalho LUKS corrompido | A frase não abre | `luksHeaderRestore` com a cópia cifrada (§2.4, ensaiado no `luks_rehearsal.sh`) |
| Frase do LUKS perdida | O volume não abre | Volume novo (§2.2), `config-restore` e `restore` do último dump fora da máquina (§8.2) |
| Máquina perdida | — | §8.2 em outra máquina, com a cópia de fora e a chave do Arede |
| Evento com canal errado (config) | Quarentena com bytes | Corrigir `app.env`, `homolog.sh up`, reenfileirar com justificativa (testado) |

**O que cada backup contém (`homolog.sh backup`):**
- `pulso-<UTC>.dump.gpg`: `pg_dump -Fc` do banco.
- `pulso-<UTC>.config.tar.gpg`: lista fechada, sem cache, sessão, log, CA do Caddy ou temporário:
  - `config/compose.env` e `config/app.env`;
  - `RECOVERY.txt`, com commit, tag da imagem, revisão do schema, projeto, destinatários e o SHA-256 dos dois
    arquivos.
- Os dois arquivos:
  - são cifrados para as duas chaves e conferidos sem chave privada;
  - ganham um `.sha256` cada;
  - são copiados para `PULSO_OFFSITE_DIR`, onde as cópias são conferidas.
- Destinatários inválidos recusam o backup antes do `pg_dump`.

### 8.1 Restauração do banco (`homolog.sh restore`)

1. **Ensaio, sempre antes:** `homolog.sh restore <pulso-*.dump.gpg> --dry-run`. Confere, sem alterar o banco em uso:
   - o destino;
   - a integridade (SHA-256);
   - as duas chaves e a chave privada local (`pg_restore --list` num contêiner sem rede, só leitura);
   - uma restauração completa num Postgres descartável em RAM (`restore-check`).
2. **Restauração real:** `homolog.sh restore <pulso-*.dump.gpg>`.
   1. **Destino:**
      - projeto `pulso-homolog`;
      - contêiner `pulso-homolog-postgres-1`;
      - volume `pulso-homolog_pgdata` apontando para `PULSO_HOMOLOG_PGDATA_DIR`, no volume cifrado.
      - O Postgres de desenvolvimento, os bancos de teste, o do E2E e os de outros projetos ficam fora de alcance.
   2. Integridade, chaves e espaço (banco atual + 8 × o dump + 1 GiB).
   3. Mostra as contagens atuais e o plano. Exige digitar `RESTAURAR <arquivo>`.
   4. Backup cifrado do estado atual, com cópia fora da máquina.
   5. Para a API e o worker. A entrada responde 502, nunca 200; webhooks desse intervalo podem se perder, então só
      restaure fora da janela ou registre o intervalo.
   6. Restaura num banco **novo** (`pulso_restore_<UTC>`), com mesmo dono, codificação, collation e privilégios do
      banco original.
   7. Valida antes de trocar:
      - revisão igual ao head da imagem;
      - nenhum byte de webhook com SHA-256 divergente;
      - privilégios do banco idênticos;
      - `pulso_app` sem DDL.
   8. Troca os nomes numa transação. O banco anterior **nunca é sobrescrito**: fica como `pulso_prev_<UTC>`, sem
      conexões.
   9. Religa a pilha e confere: saúde, entrada 401, heartbeat do worker, `migrate current` no head e contagens.
   - Se falhar **antes** da troca: o banco temporário é apagado, a API e o worker voltam, e nada mudou.
   - Se falhar **depois** da troca: o script imprime os comandos para voltar ao banco anterior.
3. Depois de conferir no painel: `homolog.sh restore-drop-previous pulso_prev_<UTC>`.
   - Só aceita esse padrão de nome e exige digitar `APAGAR <nome>`.

### 8.2 Máquina perdida ou frase do LUKS perdida

1. Volume novo (§2.2) e chave privada do Victor ou do Arede no chaveiro dessa máquina.
2. `homolog.sh config-restore <pulso-*.config.tar.gpg> /mnt/pulso-homolog/recuperado`:
   - confere SHA-256 e conteúdo;
   - grava num diretório **novo** do volume cifrado, modo 0600;
   - recusa diretório existente e destino fora do volume.
3. Conferir `PULSO_HOMOLOG_ROOT`, `PULSO_APP_ENV_FILE`, `PULSO_HOMOLOG_PGDATA_DIR` e `PULSO_OFFSITE_DIR`. Depois
   `mv recuperado/config /mnt/pulso-homolog/config` e criar `pgdata/`, `vault/`, `backups/`, `logs/` e `tmp/` em 0700.
4. `git checkout <commit do RECOVERY.txt>`, `homolog.sh build`, e `homolog.sh restore <dump> --dry-run` seguido de
   `homolog.sh restore <dump>`.
   - O Postgres novo nasce com as senhas da config recuperada, e o restore troca o banco vazio pelo do dump.
5. Cofre: `vault-restore` de cada SHA do manifesto (§7).

### 8.3 Backup local excepcional (decisão do Victor, 13/11/2026)

Exceção para migrar o banco **sem o disco externo e sem as chaves GPG** (A8/A9 pendentes). A cópia fica **só no
LUKS**: **não há proteção fora da máquina**. Não substitui o `homolog.sh backup`, que continua o padrão e o único
backup oficial; o `latest_backup_age_min` ignora `backups-local/`.

```bash
export PULSO_HOMOLOG_RECEIVE_ONLY=1
infra/homolog/homolog.sh backup-local                               # → backups-local/pulso-<UTC>.local.dump
infra/homolog/homolog.sh restore-check-local <arquivo .local.dump>  # → <arquivo>.verified
PULSO_HOMOLOG_LOCAL_BACKUP_EXCEPTION=<arquivo .local.dump> infra/homolog/homolog.sh migrate
# digitar: MIGRAR SEM COPIA FORA DA MAQUINA pulso-<UTC>.local.dump
```

- **Gate de cada um dos três comandos** (conferido de novo a cada comando):
  - receive-only, sem modo sintético, sem cifra ou mock-local. O `migrate` com a exceção e sem
    `PULSO_HOMOLOG_RECEIVE_ONLY=1` é recusado antes do preflight: só o preflight completo do receive-only tolera a
    falta do GPG e do destino fora (como RISCO ACEITO); sem a exceção, o caminho oficial não muda;
  - `/mnt/pulso-homolog` montado no volume da A6 (identidade completa) e todos os caminhos de dados nele;
  - `backups-local/` 0700, sem link, no mesmo volume;
  - T11 fechada **nos contêineres em execução**, não só na configuração: nenhum com `WA_REAL_SEND_ENABLED`
    diferente de `false`, nenhum com escopo de go-live, e o worker com `false` explícito;
  - fila parada: nenhuma linha `sending`, `unknown` ou com `locked_at`, nenhuma campanha `running`.
- **`backup-local`:**
  - `pg_dump -Fc` (snapshot único) do pipe do `exec` direto para um arquivo 0600 no volume; nada passa pelo
    terminal. Depois 0400, com `.sha256`;
  - completo: o índice, lido num contêiner sem rede, só leitura e sem log, precisa ter os dados de todas as
    tabelas do banco. Falha ou dump vazio: nada fica gravado.
- **`restore-check-local`:**
  - restauração **efetiva** (`pg_restore --single-transaction --exit-on-error`: dados, índices, FK e CHECK) num
    Postgres sem rede, dados em tmpfs, sem log do Docker, com o dump montado só leitura;
  - compara com o banco em uso: revisão, bytes de webhook com SHA-256 divergente (0), impressão digital do schema,
    hash de todos os destinatários e a contagem exata de cada tabela. Só `webhook_events`, `webhook_raw_bodies` e
    `audit_logs` podem ter mais linhas em uso, nunca menos;
  - só então grava o atestado `<arquivo>.verified` (0400).
- **Exceção do `migrate`:**
  - sem `PULSO_HOMOLOG_LOCAL_BACKUP_EXCEPTION`, nada muda: recusa sem backup oficial recente;
  - com ela: o gate de novo, o arquivo em `backups-local/` com SHA-256 conferido, atestado do mesmo SHA, backup com
    **menos de 60 min**, schema e destinatários iguais aos do atestado, e a frase digitada;
  - cada uso fica em `logs/exceptions.log`.
- **Erros do `pg_dump`/`pg_restore`**, que podem citar valores, vão para `logs/*.err` (0600, no LUKS), nunca
  para o terminal.
- **Recuperação:** o `homolog.sh restore` **não** aceita o backup local (exige o oficial). Restaurar dele é
  manual, com autorização expressa, nos mesmos passos do §8.1. Webhooks recebidos depois do dump não estão nele.
- **Depois da A8/A9:** `homolog.sh backup` oficial e apagar o `backups-local/` (`chmod u+w` antes do `rm`).
- **Testes:** `backend/tests/unit/test_homolog_local_backup.py`.

## 9. Riscos da máquina local e medidas mínimas

### 9.1 Onde um dado pode ficar fora do LUKS (auditoria do B3, 08/11/2026)

| Caminho | Quem grava | O que pode conter | Medida | Risco residual |
|---|---|---|---|---|
| `$ROOT/pgdata` | Postgres | o banco inteiro | volume cifrado (bind, §2.2); o Postgres não inicia sem ele (§2.5) | — |
| Camada gravável dos contêineres (`/var/lib/docker`, sem cifra) | todos | arquivos temporários, histórico do `psql` | **todos** com raiz só leitura (`read_only`). Postgres: tmpfs para o socket e `/tmp`, `PSQL_HISTORY=/dev/null`; o `pgsql_tmp` fica no próprio `pgdata` | — (testado: escrita fora do volume recusada) |
| tmpfs (`/tmp`, `/dev/shm` do Postgres, restore-check) | API, worker, Postgres | dados em processamento | RAM | o tmpfs vai para o swap se o swap estiver ligado |
| Swap (`/swap.img`, 8 GiB, sem cifra) | kernel | qualquer página de memória | `sudo swapoff -a` **antes do primeiro dado real** e durante toda a homologação; o `preflight` reprova com swap ativo | o `swapoff` não apaga o que já foi para o swap. Desligar antes do T0, nunca depois |
| Core dumps | processos que caem | a memória do processo | contêineres com `ulimit core 0`. O apport 2.34 não grava falha de contêiner (encaminha para o apport do contêiner, que não existe nas imagens) | processo do **host** (`gpg`, `psql`, `docker`) que cai vira relatório com memória em `/var/crash`. O `preflight` avisa; desligar o apport na janela é autorização à parte (B3, A11) |
| Logs dos contêineres (`/var/lib/docker/containers`, JSON) | todos | linhas de log | a aplicação não registra telefone nem texto; o Postgres registra sem parâmetros (`log_parameter_max_length=0`); rotação 20 MB × 5; o Caddy não tem log de acesso | mensagens de erro inesperadas ficam sem cifra até a rotação. O data-root não muda de lugar (decisão do Victor) |
| `caddy_data`, `caddy_config` (volumes no data-root) | web | CA interna e certificados de `*.localhost` | sem dado pessoal; a CA só vale para os nomes locais | aceito |
| Navegador (cache e perfil do Chrome, `~/.cache/google-chrome`) | Chrome | respostas da API; downloads | API com `Cache-Control: no-store` (testado); o export do Hub baixa direto em `$ROOT/vault/incoming` (§7.1); o assistente de campanha não guarda CSV nem linhas inválidas | histórico de URLs e cookies da sessão do Hub no perfil. Usar um perfil só para a janela e apagá-lo no fim |
| `~/Downloads` | Chrome | export do Hub | "Perguntar onde salvar"; o `vault-store` avisa se a origem está fora do volume | erro humano (o SSD não garante `shred`) |
| `~/.config/ngrok/ngrok.yml` (0600) | ngrok | authtoken | fora do repositório | credencial fora do volume: revogar o token no fim |
| `~/.gnupg` | gpg | chave privada do Victor | protegida por senha | aceito |
| Destinos de dado decifrado | `vault-restore`, `config-restore` | originais do Hub, configuração | recusam destino fora do volume cifrado | — |
| Temporários do `homolog.sh` | backup | `RECOVERY.txt` (sem segredo) | em `$ROOT/tmp` (no volume), apagado depois do uso | — |
| Scripts de histórico | `import_history` recusa `APP_ENV=production` (M9); o `history_rehearsal` só usa dados sintéticos e o banco de desenvolvimento | — | não rodam na homologação | — |

### 9.2 Riscos da máquina

| Risco | Medida mínima |
|---|---|
| Disco sem cifra (dados pessoais da Cluster em repouso) | Volume LUKS2 obrigatório (§2); `preflight`, `up`, `migrate` e `restore` conferem todos os caminhos; swap desligado |
| Atualização automática reinicia o Docker (aconteceu) | `apt-mark hold` + atualizações automáticas desligadas na janela |
| Suspensão, bateria, tampa, Wi-Fi | Tomada, suspensão desligada, tampa aberta, rede cabeada |
| Disco quase cheio (19 GiB em 08/11) | Limpeza seletiva do B3 (≥ 60 GiB antes do volume); `preflight` exige 20 GiB no volume e em `/`; `watch` alerta abaixo de 10 GB |
| Webhooks perdidos durante indisponibilidade | `watch` + plantão humano; registro de janelas; conferência posterior com o app e o Hub |
| Máquina pessoal com outros projetos e navegador | Banco isolado e sem porta; painel só no loopback; o ngrok expõe só o webhook; perfil do Chrome só da janela |
| Furto ou perda | LUKS + cópia cifrada fora (disco próprio) + chave do Arede + pacote de configuração (§8.2) |
| Cópia antiga do cabeçalho LUKS | Destruir cópias antigas ao trocar a frase; destruir todas no fim (§2.4, §2.6) |
| Uma pessoa só com o conhecimento | Checklist com papéis; Arede com a chave e o procedimento |
| Transferência e tratamento sem base formal | **D19 mínima antes do T0** (NO-GO sem ela) |

## 10. Validação executada (só dados sintéticos)

`make homolog-check` sobe a pilha real descartável com o perfil `d360_production_direct`, um canal fictício e os hosts
dos provedores bloqueados, e envia os eventos pela entrada do ngrok. Resultado em 08/11/2026: **52 verificações OK**
(eram 38 em 07/11). Docker igual antes e depois; os Postgres dos outros projetos não reiniciaram.

**Novo no B3 (08/11):**
- **Caminhos e permissões:**
  - `pgdata` do uid do Postgres em 0700; raiz, config, cofre, backups, logs e tmp em 0700;
  - Postgres, API, worker e web com raiz só leitura, core dump 0 e `psql` sem histórico;
  - escrita do Postgres fora do volume recusada;
  - API com `Cache-Control: no-store`.
- **Volume ausente (§9b):** com o `pgdata` fora do lugar, `docker compose up` e `docker start` são recusados e nada é
  recriado; `homolog.sh up` fora de LUKS2 é recusado; `encryption-check` diz NÃO; o volume de volta sobe tudo.
- **Backup completo:**
  - dump e pacote de configuração (só `compose.env`, `app.env` e `RECOVERY.txt`), cifrados para 2 chaves;
  - a 2ª chave, num chaveiro separado e sozinha, decifra os dois;
  - 1 fingerprint só → backup recusado antes do `pg_dump`.
- **Restauração (§10b):**
  - `--dry-run` não altera nada;
  - dump adulterado, dump sem a chave de cada pessoa e confirmação errada → recusados, banco e API intactos;
  - restauração real: backup prévio, banco novo validado e trocado, evento posterior ao backup ausente, banco
    anterior preservado; depois disso, head, entrada 401, webhook aceito e processado;
  - `restore-drop-previous` recusa o banco em uso;
  - `config-restore` devolve arquivos idênticos em 0600, e recusa diretório existente e destino fora do volume.

1. **Preparação e subida:** `init`, `migrate`, `up`, `admin` e `ca` da operação. O banco fica no diretório da
   homologação, as portas só no loopback e a 360dialog resolve para 0.0.0.0.
2. **Exposição:** painel, login, `/health`, `/system`, `/admin`, `/docs` e GET no webhook dão 404 pela entrada.
3. **Basic:** sem credencial, senha errada, usuário errado ou outro esquema → 401, sem gravar nada.
4. **Bytes e canal:**
   - bytes idênticos aos enviados (indentação e quebra de linha preservadas) e SHA-256 conferido no banco;
   - envelope de outro canal → `channel_mismatch`; canal não verificável → `invalid_format`.
5. **Deduplicação:** os mesmos bytes 3× viram 1 linha; a mesma mensagem com outros bytes vira 1 mensagem.
6. **Processamento:** a mensagem recebida e o echo são processados; quarentena nunca vira mensagem.
7. **Reprocessamento:**
   - reenfileirar um evento de outro canal → 409;
   - id do canal digitado errado → corrigido → reenfileirado com justificativa → processado.
8. **Recuperação:**
   - worker parado: o evento fica pendente e é processado na volta;
   - banco fora: 503, e o reenvio é aceito sem duplicar;
   - API fora: 502;
   - SIGKILL no Postgres e `down` + `up`: nada perdido.
9. **Backup e cofre:**
   - backup cifrado e conferido fora da máquina; restauração da cópia de fora;
   - `migrate` sem backup recente → recusado;
   - cofre: SHA errado recusado, idempotência, `vault-verify`, e recuperação da cópia de fora depois de apagar as
     locais.
10. **Envio único** (mock): recusado com a T11 fechada, recusado para outro número sem gastar a autorização, 1 envio
    aceito, a repetição recusada, e o worker em uso sempre com `false`.
11. **Latência do receptor** (entrada local → 200 com commit, 45 eventos, 08/11): mediana 4,6 ms, p95 9,2 ms,
    máximo 24,9 ms. O ngrok soma a latência da internet.

O que **não** foi validado, porque exige ação externa ou `sudo`:
- o túnel do ngrok e a política na borda;
- o LUKS real, o ensaio `luks_rehearsal.sh --run`, o `chattr +i` e o reboot (preparados; B3 §9);
- o `apt-mark hold`;
- o cadastro do webhook;
- qualquer evento real.
