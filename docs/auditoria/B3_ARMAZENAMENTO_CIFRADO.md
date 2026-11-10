# B3: armazenamento cifrado e backups da homologação local

| Campo | Valor |
|---|---|
| Data | 08/11/2026 |
| Estado | **Volume real criado (A6) e estrutura inicializada (A7), em 10/11/2026, só com configuração local e mock.** Swap desligado pelo Victor (A10, até o próximo boot). Nenhum dado real, build, migração, subida ou chamada externa. Sem commit nem push |
| Decisões do Victor | Local-first. LUKS2 de 32 GiB em arquivo-contêiner. ≥ 60 GiB livres em `/` antes de criar. Nenhuma partição alterada, e o data-root do Docker não muda de lugar. Lacunas A (configuração no backup) e B (restauração completa) autorizadas. Segunda cópia independente obrigatória antes de dados reais |
| Runbook | `docs/HOMOLOGACAO_LOCAL.md`: §2 (volume), §3.3 (chaves e cópia), §8 (backup e restauração), §9.1 (o que fica fora do LUKS) |
| Gates | G6 e G7 continuam **NO-GO** até o volume real, a cópia independente e os ensaios de recuperação (§10) |

Nomenclatura: o checklist (`CHECKLIST_CONEXAO_REAL_HOMOLOG.md`) chama de B3 a liberação de espaço, de B4 o volume, de
B6 o swap e de B7 as chaves e a cópia de fora. Este relatório cobre o marco inteiro (B3 a B7).

## 1. Auditoria só de leitura (08/11/2026)

| Item | Achado |
|---|---|
| Disco | Um NVMe de 512 GB. `nvme0n1p2` é ext4 direto em `/`, sem LUKS; não há `/etc/crypttab`; `/dev/mapper` vazio |
| Espaço em `/` | **19,08 GiB livres** (20 490 993 664 bytes, 96 % usado) |
| Swap | `/swap.img`, 8 GiB, sem cifra. Sem hibernação (`/sys/power/state` = `freeze mem`). RAM de 30 GiB |
| Pacotes | Kernel 7.0.0-43. `cryptsetup` 2:2.8.4-1ubuntu4 **não instalado** (candidato no apt). util-linux 2.41.3. e2fsprogs 1.47.2. apport 2.34.1. `/dev/loop-control` presente |
| Docker | 29.9.3, Compose 5.0.2, data-root `/var/lib/docker` (no disco sem cifra). 12 imagens (6,9 GB), 6 volumes (476 MB), cache de build de 51,1 GB |
| Em execução | `disparador-db` e `deal-catcher-postgres`. Não foram tocados, nem reiniciados, nas validações |
| Chaves GPG | 1 chave secreta (a do Victor). A pública do Arede ainda não foi importada |
| Destino fora da máquina | Nenhum disco externo conectado |
| Core dumps | `core_pattern` → apport. O apport 2.34 encaminha falha de contêiner ao apport do contêiner (as imagens não têm) e não grava no host |

## 2. Caminhos de dados (Etapa 6)

A tabela completa está em `HOMOLOGACAO_LOCAL.md` §9.1. Correções aplicadas, só em código e Compose:

| Correção | Onde | Efeito |
|---|---|---|
| Postgres com raiz só leitura; tmpfs para o socket e `/tmp`; `PSQL_HISTORY=/dev/null` | `docker-compose.prod.yml` | Nada do banco na camada gravável, que fica no data-root sem cifra. API, worker e web já eram só leitura |
| `ulimit core 0` em todos os serviços | `docker-compose.prod.yml` | Nenhum core dump de contêiner |
| `Cache-Control: no-store` nas respostas da API | `infra/caddy/Caddyfile` | O navegador não guarda contatos nem conversas no cache em disco |
| Todo caminho crítico conferido por montagem dm-crypt LUKS2, não pela existência do diretório | `homolog.sh` (`encrypted_mount`, `encryption_gate`) | Inclui `PULSO_HOMOLOG_PGDATA_DIR`; links simbólicos para fora são recusados |
| `vault-restore` e `config-restore` só gravam no volume cifrado; `vault-store` avisa se a origem está fora dele | `homolog.sh` | Dado decifrado nunca vai para disco sem cifra |
| `preflight`: swap ativo = FALHA; apport ativo, relatórios em `/var/crash` e montagem sem `nodev,nosuid` = AVISO | `homolog.sh` | Torna visíveis os riscos que o código não elimina |

**Riscos que não dá para eliminar localmente** (detalhe no §9.1 do runbook):
- **Swap.** O `swapoff` não apaga o que já foi para o swap: desligar **antes** do primeiro dado real.
- **Processos do host.** Uma falha de `gpg` ou `psql` no host vira relatório do apport com memória.
- **Logs.** Os logs JSON dos contêineres ficam no data-root, que não muda de lugar.
- **Navegador.** O histórico e os cookies do Hub ficam no perfil do Chrome.
- **ngrok.** O authtoken do ngrok fica fora do volume.

## 3. Liberação de espaço (Etapa 1): plano seletivo; A1 e A2 EXECUTADOS em 08/11 com confirmação do Victor

Conferência antes e depois, só leitura: `infra/homolog/space_report.sh`.

| # | Fonte | Medido em 08/11 | Elegível | Comando (Victor executa e confere) | Previsão | Efeito colateral |
|---|---|---|---|---|---|---|
| A1 | Cache de build do Docker sem uso há ≥ 90 dias (`until=2160h` = 2160 h = 90 dias; em 08/11 todos os registros elegíveis têm 6 a 8 meses) | 73 registros, 47,4 GB (43,0 GB não compartilhados) | **sim, necessário** | `docker builder prune --filter until=2160h` (pergunta antes de apagar) | 43 a 47 GB | Os projetos de 6 a 8 meses atrás (`dealcatcheraiagent`, `polymarketsmartmoney`) recompilam do zero na próxima vez. Imagens, contêineres e volumes ficam intactos |
| — | Cache de build recente (< 48 h, compilações do Pulso) | 237 registros, 4,1 GB | não | manter | 0 | — |
| A2 | Cache HTTP e wheels do pip | 11,7 GB | **sim** | `backend/.venv/bin/python -m pip cache purge` (antes: `pip cache dir` deve dar `/home/victor/.cache/pip`; o `python3` do PATH pode ser o do venv) | 11,7 GB | O próximo `pip install` baixa de novo |
| A3a | Cache do npm | 3,6 GB | opcional | `npm cache clean --force` | 3,6 GB | O próximo `npm ci` baixa de novo |
| A3b | Lixeira | 3,7 GB, 150 itens | só depois de conferir item a item | `gio trash --list`; depois `gio trash --empty` | 3,7 GB | Irreversível: são arquivos seus |
| — | Revisões antigas do Playwright | ≈ 4,6 GB de 6,0 GB | não recomendado agora | — | — | Outros projetos podem usar revisões antigas; este usa a 1.64 |
| — | `sudo apt-get clean` (1,7 GB) e revisões de snap desabilitadas (≈ 3,2 GB) | — | dispensável | — | — | Mudança de sistema; não é necessária para atingir a meta |
| — | Excluídos por decisão | Hugging Face 31 GB, Steam 157 GB, projetos, `~/Downloads`, imagens, volumes e contêineres do Docker, caches do Chrome e do tracker | **não tocar** | — | — | — |

**Previsão:**
- Hoje: 19,1 GiB livres.
- Com A1 + A2: 70 a 74 GiB livres, o que atinge os ≥ 60 GiB exigidos.
- Depois de criar o volume de 32 GiB: 38 a 42 GiB livres em `/`, acima dos 20 GiB do `preflight`.
- Sem o A1, A2 + A3 somam cerca de 37 GiB livres e **não atingem** a meta. **O A1 é necessário.**

**Conferência do A1:**
- O filtro `until` do BuildKit escolhe pelo último uso.
- Antes e depois, rode `space_report.sh`. A linha `< 48 h` precisa continuar com cerca de 4 GB (o cache do Pulso),
  e a linha `>= 90 dias` precisa sumir.
- Se o `docker builder prune` listar um valor muito diferente de 47 GB, responda "N" e me chame.

**Execução (08/11/2026, à noite; cada operação confirmada interativamente pelo Victor, sem `--force` e sem `--all`):**

| | Antes | A1 `docker builder prune --filter until=2160h` | A2 `backend/.venv/bin/python -m pip cache purge` |
|---|---|---|---|
| Livre em `/` | 18,28 GiB (já 0,8 GiB abaixo da medição da tarde) | 55,85 GiB | **66,76 GiB** (`df -h /`: 67G, 85 % usado) |
| Recuperado | — | 40,33 GB informados pelo Docker (37,6 GiB no `df`) | 4620 arquivos, 11683 MB (10,9 GiB) |
| Cache de build | 338 registros, 51,9 GB | 294 registros, 11,6 GB. Ficaram 24 registros antigos **compartilhados** (4,36 GB) que o BuildKit não remove porque servem a registros mantidos | — |

- Total recuperado: **48,5 GiB**. A meta de ≥ 60 GiB foi atingida. Com o volume de 32 GiB, `/` fica com cerca de
  34,8 GiB livres, acima dos 20 GiB do `preflight`.
- A previsão de 70 a 74 GiB não se cumpriu (ficou 66,8) porque os registros antigos compartilhados ficaram e o
  disco já tinha perdido 0,8 GiB desde a medição.
- Conferido depois: as 11 imagens, os 6 volumes e os 8 contêineres são os mesmos de antes (IDs e estado). O
  `StartedAt` e o `RestartCount` de todos são idênticos: `disparador-db` e `deal-catcher-postgres` não reiniciaram
  e seguem `healthy`. O venv do backend importa normalmente. Hugging Face, Steam, npm, Lixeira e projetos não
  foram tocados.
- O `python3` do PATH é o do venv do backend. O cache conferido antes da A2 foi `/home/victor/.cache/pip`, sem
  `PIP_CACHE_DIR` nem `pip.conf`.

## 4. Volume LUKS2 (Etapa 2): revisão técnica para o Ubuntu 26.04

Sequência completa: runbook §2.2. Pontos revisados:

| Ponto | Como se comporta | Fonte | Ensaiado em |
|---|---|---|---|
| `cryptsetup open` num **arquivo** | O cryptsetup aloca o loop sozinho, com autoclear (some no `close`) | `cryptsetup(8)` | `luks_rehearsal.sh` passo 3 |
| Parâmetros | `--type luks2 --cipher aes-xts-plain64 --key-size 512 --pbkdf argon2id` (os padrões da 2.8, explícitos) | `cryptsetup-luksFormat(8)` | passo 1 (`luksDump`) |
| `chattr +i` | Aplicado com o volume **desmontado**. Montado, o comando atingiria a raiz do volume. Bloqueia até o root | `chattr(1)` | passo 2 |
| `mount` sobre diretório imutável | Funciona: montar não altera o diretório. `chown`/`chmod` depois do `mount` valem para a raiz do volume | `mount(2)` | passo 4 |
| Verificação | `findmnt --target` + origem dm + `/sys/block/dm-N/dm/uuid` com `CRYPT-LUKS2-` (sem root) | `homolog.sh encrypted_mount` | passos 4 e 5; `make homolog-check` 9b |
| `mkfs.ext4 -m 0` | Sem os 5 % reservados: 32 GiB rendem cerca de 31 GiB úteis | `mke2fs(8)` | passo 4 |
| `umount` / `close` | `umount` falha com "target is busy" se houver arquivo aberto; o `close` exige o `umount` antes | `umount(8)` | passo 5 |
| Postgres com o volume trancado | O bind de `pgdata` aponta para um caminho que não existe, então o Docker não inicia o contêiner nem recria o diretório | Docker local driver | `make homolog-check` 9b (`compose up` e `docker start`) |
| Desbloqueio | Manual, sem `crypttab` nem arquivo de chave | decisão | reboot ensaiado (A13) |
| Data-root do Docker | Não muda de lugar | decisão | — |

## 5. Cabeçalho LUKS (Etapa 3)

- **Procedimento:** runbook §2.4. A cópia vai para um tmpfs, é cifrada com GPG para as duas chaves, segue para o
  destino de fora, e o tmpfs é apagado. Sem `/dev/stdout`.
- **Entrada e saída:**
  - Pelo código do cryptsetup 2.x, o arquivo da cópia é criado com `O_EXCL` e modo só leitura para o dono. Um
    destino que já existe, como `/dev/stdout`, deve ser recusado com "already exists".
  - **Confirmado no ensaio de 08/11 (A5):** `--header-backup-file /dev/stdout` é recusado com código 1 e a mensagem
    "Requested header backup file /dev/stdout already exists.", tanto com a saída num arquivo quanto num pipe
    (`| gpg`), e 0 bytes saem. A cópia para arquivo sai com modo 0400, dono root, 16 MiB. O procedimento do §2.4
    (arquivo em tmpfs, cifrado em seguida) era o certo e não muda.
- **Riscos documentados** (aviso oficial de `cryptsetup-luksHeaderBackup(8)`, demonstrado nos passos 8 e 9 do ensaio):
  - uma cópia antiga do cabeçalho, junto com uma frase válida na época, abre o volume mesmo depois de a frase ser
    trocada ou removida;
  - o `luksErase` não destrói os dados enquanto existir uma cópia do cabeçalho.
- **Ensaio executado pelo Victor em 08/11/2026, 22:45 (A5): 30 OK, 0 falha** (§7.1). `infra/homolog/luks_rehearsal.sh`; sem `--run`, só mostra o roteiro.
  - Volume de 64 MiB em `/dev/shm`, com chaves aleatórias e sem dado pessoal.
  - O ponto de montagem fica num ext4 de ensaio.
  - Não toca no disco real, em `/mnt`, no Docker nem no swap.
  - Recusa rodar sem root e limpa tudo no fim.

## 6. Backup completo (Etapa 4) e restauração (Etapa 5)

**Backup (lacuna A):**
- O `homolog.sh backup` grava, além do dump, `pulso-<UTC>.config.tar.gpg`.
- Lista fechada: `compose.env`, `app.env` e `RECOVERY.txt`. O `RECOVERY.txt` traz commit, imagem, revisão do schema,
  destinatários e SHA-256.
- Destinatários: no mínimo 2 fingerprints completos, válidos e sem repetição.
- Cada arquivo cifrado é conferido **sem chave privada** (`gpg --list-only`, pacotes `ENC_TO`).
- Nenhuma chave é gerada ou exportada. Nada é enviado a serviço externo: o destino é um diretório
  (`PULSO_OFFSITE_DIR`).

**Restauração (lacuna B):**
- `homolog.sh restore <dump> [--dry-run]`, `restore-drop-previous` e `config-restore` (runbook §8.1 e §8.2).

| Requisito | Implementação |
|---|---|
| Ambiente e destino | Gate de criptografia (nunca pulado). Projeto `pulso-homolog`; contêiner `<projeto>-postgres-1` com o rótulo do projeto; volume `<projeto>_pgdata` apontando para `PULSO_HOMOLOG_PGDATA_DIR` dentro de `$ROOT` |
| Confirmação humana | Digitar `RESTAURAR <arquivo>` (e `APAGAR <banco>` no drop). A frase é lida do stdin original do operador; os comandos do Docker rodam com stdin em `/dev/null` |
| Nunca sobrescrever dev, teste ou outros projetos | O alvo é só o serviço `postgres` do projeto da homologação. O banco em uso nunca é apagado: o `DROP` só atinge o banco temporário ou `pulso_prev_<14 dígitos>` |
| Integridade e chave | `.sha256` ao lado; `ENC_TO` para cada pessoa; decifragem com `pg_restore --list` num contêiner sem rede e só leitura |
| Backup prévio | `cmd_backup` completo (dump + configuração + cópia de fora) antes de qualquer mudança |
| API e worker parados | `stop` antes da restauração; recusa se continuarem rodando |
| Validação | Revisão = head da imagem; SHA-256 dos bytes; privilégios do banco idênticos; `pulso_app` sem DDL; depois da troca: saúde, entrada 401, heartbeat, `migrate current`, contagens |
| Ensaio descartável | `--dry-run` (restauração em RAM, sem rede) e a pilha descartável do `make homolog-check` §10b |

## 7. Validação executada (08/11/2026, só dados sintéticos, sem contato externo)

| Validação | Resultado |
|---|---|
| `make lint` | ruff, formatação e mypy limpos (204 arquivos) |
| `make test` | **2013 passaram** (eram 2007; os novos são de empacotamento). Python 3.12.16 |
| `make homolog-check` | **52 verificações OK** (eram 38): caminhos e permissões, volume ausente (§9b), backup com 2 chaves e pacote de configuração, restauração real (§10b); p95 do receptor 7,3 ms |
| `make prod-smoke` (o compose de produção mudou) | **31 verificações OK** |
| Frontend | 873 testes, typecheck e lint (0 erros; 3 avisos antigos do shadcn) |
| `test_e2e_stack.py` | Corrida do Vite falso corrigida; com atraso injetado de 1 s, a versão antiga falha e a nova passa; 40 rodadas paralelas sem falha |
| Docker | Contêineres e volumes iguais antes e depois; `disparador-db` e `deal-catcher-postgres` sem reinício |
| Contato externo | Nenhum: hosts da 360dialog e da Meta em 0.0.0.0 na pilha descartável; nenhum `.env` real lido |

Não validado (exige `sudo` ou hardware): o reboot, o disco externo e a chave do Arede. O volume real e o `chattr +i`
foram feitos na A6 (§7.2).

### 7.1 A4 e A5 (08/11/2026, executadas pelo Victor no terminal, com autorização)

**Antes**, conferido sem root:
- `/dev/shm` tmpfs com 16 GiB livres, sem resto de ensaio, mapper ou loop (além dos snaps);
- contêineres, imagens e volumes iguais ao snapshot da limpeza;
- simulação do APT: 1 pacote novo, 0 removidos, 0 atualizados.

A guarda `guard_img`, acrescentada antes de cada escrita no contêiner, foi testada sem root: aceita o arquivo de
ensaio e recusa `/dev/nvme0n1p2`, um diretório fora do tmpfs e um link simbólico para `/dev/nvme0n1` dentro de
`/dev/shm`.

**A4:** `apt install --no-install-recommends cryptsetup-bin`, às 22:44:39. O `apt/history.log` registra só
`Install: cryptsetup-bin:amd64 (2:2.8.4-1ubuntu4)`.
- `cryptsetup --version` dá `cryptsetup 2.8.4 flags: UDEV BLKID KEYRING FIPS KERNEL_CAPI HW_OPAL`.
- `cryptsetup`, `cryptsetup-initramfs` e `dracut` não instalados. Os initramfs de `/boot` continuam com data de 07/11.

**A5:** `luks_rehearsal.sh --run`, às 22:45. Log `/tmp/pulso-ensaio-luks.log` (0600, dono victor; sem senha nem dado
pessoal). Kernel 7.0.0-43-generic, loop `/dev/loop34`, mapeamento `pulso-ensaio-45402f80`.

| Passo | Resultado |
|---|---|
| 1. luksFormat | LUKS2, aes-xts-plain64, 512 bits, argon2id: 4 OK |
| 2. `chattr +i` desmontado | aplicado; root não cria arquivo nem diretório: 3 OK |
| 3. open no arquivo | loop alocado sozinho com autoclear; `TYPE=crypt`; uuid `CRYPT-LUKS2-`: 4 OK |
| 4. mkfs e mount | guarda do loop OK; mount `nodev,nosuid,noexec` sobre o diretório imutável; `encryption-check` OK; escrita: 5 OK |
| 5. umount e close | escrita recusada de novo; `encryption-check` NÃO; mapeamento e loop liberados: 4 OK |
| 6. Cabeçalho | `/dev/stdout` recusado em arquivo e em pipe (código 1, "already exists", 0 bytes); cópia 0400 root 16 MiB legível; recusa sobrescrever: 2 OK + registros |
| 7. Cabeçalho zerado | a senha não abre; `luksHeaderRestore` recupera; SHA-256 do arquivo de teste igual: 3 OK |
| 8. Risco da troca de senha | **confirmado**: com o cabeçalho antigo, a senha antiga volta a abrir: 3 OK |
| 9. Risco do `luksErase` | **confirmado**: o cabeçalho guardado restaura o acesso: 2 OK |
| 10. Limpeza | "Limpo: /dev/shm/pulso-luks-ensaio.EU1GZV e pulso-ensaio-45402f80." |

O código de saída **não foi capturado**: o `tee` registra só o texto. Pelo script, a última linha (`((FAIL == 0))`)
com 0 falhas resulta em 0, e a limpeza não altera o código. Para registrar o número, rode de novo com
`; echo "saida=${PIPESTATUS[0]}"`.

**Depois**, conferido sem root:
- `/dev/mapper` só com `control`; `/sys/block` sem `dm-*`;
- nenhum loop com arquivo do ensaio (`/sys/block/loop*/loop/backing_file`), nenhuma montagem dele, nada em
  `/dev/shm/pulso-luks-ensaio.*`;
- `disparador-db` e `deal-catcher-postgres` `healthy`, `StartedAt` 2026-11-08T14:08:10Z e `RestartCount` 0, iguais
  ao snapshot;
- os 8 contêineres, as 11 imagens e os 6 volumes idênticos;
- `/` com 67 GiB livres; `git status` só com os arquivos do B3.

As chaves do ensaio ficaram só em RAM e foram apagadas junto com o diretório.

### 7.2 A6 (10/11/2026, executada pelo Victor; auditoria independente sem root, logo depois)

O Victor rodou `sudo infra/homolog/luks_create.sh --run`, que terminou sem erro, e informou a frase validada a partir do
gerenciador de senhas (etapa 3 do script). Máquina ligada às 13:26 (horário local); o volume foi criado às 13:43.

Conferência independente, só leitura, sem `sudo` e sem exibir segredo:

| Item | Achado | Critério |
|---|---|---|
| Origem | `/var/lib/pulso-homolog/pulso-homolog.luks` (diretório root 0700; o arquivo não é legível sem root), no `/dev/nvme0n1p2`, fora de `/home` e do data-root do Docker | ✅ |
| Loop | `loop7`, `backing_file` = o arquivo acima, `autoclear` 1, gravável. É o único loop fora dos snaps | ✅ |
| LUKS | `loop7` com `crypto_LUKS`, rótulo `pulso-homolog`, UUID LUKS `52f0b7c9-402c-49e2-8bfb-199754bf6e37` | ✅ |
| Mapeamento | `/dev/mapper/pulso-homolog` → `dm-0`, tipo `crypt`, dm uuid `CRYPT-LUKS2-52f0b7c9…-pulso-homolog` (o mesmo UUID). `dm-0` é o único dm; `/dev/mapper` só tem `control` e ele | ✅ |
| Sistema de arquivos | ext4, rótulo `pulso-homolog-fs`, UUID `dd160e02-5acc-42fa-83c1-68e15e1f02ca` | ✅ |
| Montagem | `findmnt`: `/dev/mapper/pulso-homolog` em `/mnt/pulso-homolog`, `rw,nosuid,nodev,noexec,relatime`. `encryption-check`: OK (dm-crypt LUKS2) | ✅ |
| Raiz do volume | `victor:victor` 0700; só `lost+found` (root 0700) | ✅ |
| Espaço | volume 31,29 GiB livres (≥ 30); `/` 35,12 GiB livres (≥ 20) | ✅ |
| Boot | sem `/etc/crypttab`; nenhuma linha do Pulso no `/etc/fstab`: desbloqueio só manual | ✅ |
| Docker | `disparador-db` e `deal-catcher-postgres` `healthy`, `RestartCount` 0, `StartedAt` 16:26:58Z (o boot de hoje, antes da A6). Mesmos 8 contêineres, 6 volumes e 11 imagens; nenhum contêiner do projeto `pulso-homolog` | ✅ |
| Swap | `/swap.img` 8 GiB ativo, **0 B usados**; RAM com 23 GiB disponíveis | aceito na A6 (sem dado); B6 pendente |

Não conferido sem root: o `luksDump` (cifra, chave e PBKDF), que o próprio script validou na etapa 2 e que entra no G6
item 2, e o atributo `i` do diretório de montagem por baixo do volume (o script provou na etapa 5 que nem o root criava
arquivo nele). Para anexar ao G6: `sudo cryptsetup luksDump /var/lib/pulso-homolog/pulso-homolog.luks | grep -E
'^Version|cipher:|Key:|PBKDF|Label'`.

### 7.3 Auditoria do `homolog.sh init` antes da A7 (10/11/2026): **bloqueada**

| Condição pedida | Resultado |
|---|---|
| Diretórios persistentes dentro de `/mnt/pulso-homolog` | ✅ com o padrão: `config`, `pgdata`, `vault/{incoming,originals,encrypted}`, `backups`, `logs`, `tmp`, todos sob `$root`. O `PULSO_HOMOLOG_ROOT` do ambiente mudaria o destino |
| **Montagem LUKS conferida antes de escrever** | **❌ FALHA.** `cmd_init` só testa `[[ -d "$root" ]]`. Com o volume desmontado, o `chattr +i` impede a escrita, mas o `init` não chama `encrypted_mount`: com outro `PULSO_HOMOLOG_ROOT`, ou se o diretório perder o `+i`, ele grava os segredos em disco sem cifra. Também não recusa `config` ou outro subdiretório que já exista como link simbólico para fora |
| Não inicializa nem migra bancos | ✅ só `mkdir`, `chmod`, `od` e `sed`; nada de Docker |
| Não afeta contêineres de outros projetos | ✅ nenhum comando do Docker |
| Não publica webhook; não chama serviço externo; sem credencial da 360dialog | ✅ `WA_PROVIDER=mock`; `D360_*` vazios; `WEBHOOK_PUBLIC_URL` fica com o marcador |
| Não exibe segredo | ✅ no terminal e em log. Ressalva: as senhas passam como argumento do `sed` e ficam visíveis em `/proc/<pid>/cmdline` enquanto ele roda (milissegundos; a máquina só tem o usuário `victor`) |
| Swap sem cifra | Considerado: 0 B usados e 23 GiB livres; o `init` vive milissegundos. Os segredos gerados (senhas do banco, JWT e Basic do webhook) vão proteger dados reais depois. Mitigação: desligar o swap antes (A10) ou trocar os segredos depois do `swapoff` |

**Correção aplicada em 10/11, com autorização do Victor** (§7.4).

### 7.4 Correção do `init` e prova no volume real (10/11/2026)

O `cmd_init` (`homolog.sh`) agora faz, **antes do primeiro `mkdir`**:

| Gate | Recusa quando |
|---|---|
| Raiz | O caminho não é absoluto ou não existe. Algum componente é link simbólico (`realpath -e` ≠ caminho). O dono não é o usuário atual, ou falta permissão de escrita |
| Volume da A6 | Não há ponto de montagem exatamente na raiz (`findmnt --mountpoint`): volume desmontado ou diretório comum. Ou: a origem não é `/dev/mapper/pulso-homolog`; o sistema não é ext4; faltam `nodev,nosuid,noexec`; o dm se chama outra coisa; o dm uuid não é `CRYPT-LUKS2-52f0b7c9…-pulso-homolog` (o UUID da A6); o dm não está sobre um único loop; ou o loop não é de `/var/lib/pulso-homolog/pulso-homolog.luks`. Não depende do `chattr +i` |
| Caminhos | Algum diretório a criar já existe como link, não é diretório, está em outro sistema de arquivos ou pertence a outro usuário. `pgdata` não está vazio. `compose.env` ou `app.env` já existem |
| Swap | Swap ativo: o init real é recusado. Os segredos gerados vão proteger dados reais |
| Depois do `mkdir` | Algum caminho virou link, saiu do sistema de arquivos ou da montagem cifrada. Nesse caso a config **não** é gravada |

Como a config é gravada agora:
- Os segredos são gerados com `od` e só voltam pelo stdout do subshell, sem passar por argumento de processo. Nada de
  `sed`: os modelos são copiados com `read`, `printf` e `exec`, todos builtins do bash. O xtrace é desligado ao
  entrar no `init`.
- O rascunho fica em `config/.init.XXXXXX`, no próprio volume, em 0700. Os arquivos saem com `umask 077`, `chmod
  0600` e `sync`.
- A publicação usa `ln -T` (`link(2)`), que nunca sobrescreve um arquivo que já existe. O `compose.env` é publicado
  por último: sem ele nada roda.
- Se algo falhar ou houver Ctrl+C, a limpeza remove o rascunho e só os arquivos publicados **por esta execução**
  (mesmo inode do rascunho). Uma config que já existia nunca é tocada.
- `init --check` faz todas as conferências sem escrever nada.
- O modo sintético (`PULSO_HOMOLOG_ALLOW_UNENCRYPTED=1` **e** `PULSO_HOMOLOG_SYNTHETIC=1`) só dispensa o gate do
  volume e do swap. Ele é recusado em `/mnt/pulso-homolog`, e os gates de link, dono, `pgdata` e config continuam
  valendo.
- A identidade do volume tem como padrão a da A6. `PULSO_HOMOLOG_LUKS_{FILE,UUID,MAPPER}` só servem para apontar
  outro volume LUKS2 real: um diretório comum nunca passa.

**Testes de regressão:** `backend/tests/unit/test_homolog_init.py`, 38 casos. Eles carregam o próprio `homolog.sh`
com `source` e substituem só a sondagem, dentro do bash do teste.

| Caso pedido | Teste |
|---|---|
| A. Volume desmontado | `test_a_…`: recusado; a árvore fica idêntica |
| B. Diretório comum | `test_b_…`: com a sondagem **real**, recusado mesmo com `--check`; só uma das duas variáveis do modo sintético não libera; o modo sintético em `/mnt/pulso-homolog` é recusado |
| C. Mapper, UUID ou contêiner errados | `test_c_…`, 13 variações: origem, nome, UUID, `CRYPT-PLAIN`, `LUKS1`, uuid vazio, arquivo do loop, 2 loops, um não loop, sem `noexec`, `tmpfs`, raiz que não é ponto de montagem |
| D. Links | `test_d_…`: link para fora em `config`, `pgdata`, `vault`, `vault/incoming`, `backups`, `logs` e `tmp`; link num componente intermediário da raiz; a raiz como link; subdiretório montado em outro lugar. O destino de fora fica intacto |
| E. Montagem correta | `test_e_…`: diretórios 0700, arquivos 0600 com 1 link, 6 segredos hexadecimais distintos, raiz substituída, `mock`, T11 `false`, `D360_API_KEY` vazio; `--check` não escreve; swap bloqueia; `pgdata` não vazio é recusado |
| F. Falha parcial | `test_f_…`: falha injetada na publicação do `compose.env`, na do `app.env` e no `sync`. `config/` fica vazio, sem rascunho, e uma nova execução funciona |
| G. Segredos | `test_g_…`: PATH só com 11 comandos, cada um gravando seu argv; nenhum segredo no argv, no stdout, no stderr nem no xtrace (ligado pelo chamador). O `init` não usa `sed` nem `awk` |
| H. Reexecução | `test_h_…`: com a config inteira, ou só com o `app.env`, recusa sem mudar um byte |
| I. Outros projetos | `test_i_…`: diretório vizinho com `.env` e os `.env` de dev do repositório intactos; nenhum `docker`, `git`, `curl`, `gpg` ou `psql` chamado |

**Validação (10/11):**
- `make lint` limpo (205 arquivos no mypy).
- `make test`: **2052 passaram**.
- `make homolog-check`: **52 verificações OK**, com o `init` novo no modo sintético; p95 8,8 ms. Docker idêntico
  antes e depois: contêineres, `StartedAt`, `RestartCount`, volumes e imagens.
- O Compose não mudou, então o `prod-smoke` não foi necessário.

**Sondagem real no volume da A6** (`homolog.sh init --check`, só leitura, sem root):
- Volume e caminhos: OK.
- Swap ativo: **FALHA**, como esperado. "Nada foi criado."
- Com UUID trocado, arquivo do loop trocado e mapper trocado, recusa nos três casos.
- O volume continua só com `lost+found`.

### 7.6 A7 executada (10/11/2026) e auditoria só de leitura

**Antes**, todas as condições foram conferidas:
- **Swap:** o Victor rodou `sudo swapoff -a`. `swapon --show` vazio, `SwapTotal` 0, `SwapCached` 0. RAM de 30,5 GiB,
  com 23 GiB disponíveis. Nenhum erro do kernel nos últimos 30 minutos.
- **`init --check`:** 3 OK (volume da A6, caminhos e swap) e 0 bloqueio. `encryption-check` OK.
- **Volume:** só `lost+found`.
- **Provedor e trava:** `WA_PROVIDER=mock` no modelo; `WA_REAL_SEND_ENABLED: "false"` fixado no compose.
- **Outros projetos:** `disparador-db` e `deal-catcher-postgres` `healthy`, `RestartCount` 0.

**Execução:**
- Comando: `infra/homolog/homolog.sh init`, sozinho, com código de saída 0.
- Para provar a ausência de vazamento, ele rodou com um PATH só de registradores de argv, mantidos em `/dev/shm` (RAM,
  com o swap desligado). Foram 14 comandos externos e 67 chamadas: `chmod`, `dirname`, `findmnt`, `head`, `ln`,
  `lsblk`, `mkdir`, `mktemp`, `od`, `realpath`, `rm`, `stat`, `sync` e `tr`.
- Nenhum `docker`, `git`, rede ou `gpg`.
- O registro foi apagado depois da conferência.

**Auditoria depois, sem exibir valor:**

| Item | Resultado |
|---|---|
| Estrutura | `config`, `pgdata`, `vault/{incoming,originals,encrypted}`, `backups`, `logs`, `tmp`: todos `victor:victor` 0700, vazios, sem link. A raiz continua 0700 |
| Montagem | Os 11 caminhos (diretórios, `compose.env` e `app.env`) estão em `/dev/mapper/pulso-homolog`, no mesmo dispositivo |
| Config | `compose.env` e `app.env`: 0600, `victor`, 1 link (o rascunho sumiu; `config/` só tem os dois), 64 linhas cada |
| Segredos | 6 segredos hexadecimais distintos: 5 de 64 caracteres e o `ADMIN_PASSWORD` de 24. Nenhum apareceu em argv, na saída do `init`, no journal dos últimos 20 minutos, no `~/.bash_history` nem no cmdline dos processos vivos |
| Travas | `WA_PROVIDER=mock`, `WA_REAL_SEND_ENABLED=false`, `D360_DIRECT_WEBHOOK_CONFIRMED=false`, `EVENT_PROCESSOR_ENABLED=false`, `MOCK_EMIT_WEBHOOKS=false`. `D360_API_KEY`, `D360_PHONE_NUMBER_ID` e `D360_WABA_ID` vazios. `WEBHOOK_PUBLIC_URL` com o marcador do modelo |
| Caminhos | `PULSO_HOMOLOG_ROOT`, `PULSO_APP_ENV_FILE` e `PULSO_HOMOLOG_PGDATA_DIR` em `/mnt/pulso-homolog`. `PULSO_BIND_ADDR=127.0.0.1`. `PULSO_OFFSITE_DIR`, `PULSO_VAULT_RECIPIENTS`, `PULSO_NGROK_URL` e `PULSO_IMAGE_TAG` vazios |
| Fora do volume | Nenhum arquivo novo no repositório; volume com 2,1 MiB usados, `/` com 35 GiB livres |
| Docker | `disparador-db` e `deal-catcher-postgres` `healthy`, `StartedAt` 16:26:58Z, `RestartCount` 0. Nenhum contêiner do projeto `pulso-homolog`; os mesmos 6 volumes |
| `preflight` (só leitura) | OK em: config 0600, **todos os caminhos de dados no volume cifrado**, `nodev,nosuid`, swap desligado, espaço, portas, loopback e T11. **4 FALHAS esperadas nesta fase:** sem hold do Docker (A12), `PULSO_IMAGE_TAG` vazio (build), sem destinatários GPG e sem destino de fora. Avisos: apport, unattended-upgrades, árvore do git com alterações, ngrok |

O `swapoff` não sobrevive ao boot: o `/etc/fstab` religa o `/swap.img`. Depois de qualquer reboot, conferir com
`swapon --show` antes de abrir o volume. O `preflight` acusa FALHA se o swap voltar.

### 7.7 Preparação da A9 e da A8 (10/11/2026; nada executado, nenhum disco formatado)

**Estado conferido, só leitura:**
- **LUKS2:** `/dev/mapper/pulso-homolog` (dm uuid `CRYPT-LUKS2-52f0b7c9…`, loop do arquivo da A6),
  `nosuid,nodev,noexec`; `encryption-check` OK.
- **Swap e memória:** swap desligado (`SwapTotal` 0); 23 GiB de RAM disponíveis.
- **Estrutura:** os 11 caminhos no volume; diretórios 0700, `compose.env` e `app.env` 0600 com 1 link.
- **Espaço:** volume com 32 GiB livres; `/` com 35 GiB.
- **Outros projetos:** `disparador-db` e `deal-catcher-postgres` `healthy`, `RestartCount` 0.
- **`preflight`:** as mesmas 4 FALHAS da §7.6.
- **Discos:** só o NVMe interno.
- **GPG:** só a chave do Victor, `pub` `scESC` com `sub` `e` (cv25519).

**Lacunas técnicas encontradas e corrigidas** (código e testes; nada executado no disco):

| Lacuna | Risco | Correção |
|---|---|---|
| O `offsite_ready` e o `preflight` só conferiam se o diretório existia e aceitava escrita | Um `PULSO_OFFSITE_DIR` dentro do próprio volume, ou no NVMe, passaria como "cópia independente" | `offsite_independence`: o destino precisa estar em outro volume dm-crypt LUKS2, que não seja o da homologação, sobre um disco físico que não seja o do sistema. Arquivo-contêiner em loop é recusado. Vale em `preflight`, `backup`, `vault-store` e `luks-header-backup`. No modo sintético, só aviso |
| A A8 era um bloco de comandos soltos | Sem conferir UUID, SHA-256 depois da ida e volta, recuperação nem limpeza na falha | `homolog.sh luks-header-backup` (runbook §2.4). Confere swap, volume, destino independente, 2 chaves e tmpfs; testa a recuperação com `--test-passphrase --readonly --header` **antes** de copiar; confere `ENC_TO`, `.sha256` e a ida e volta; grava o `INDEX.tsv`; apaga o `/dev/shm` e o `.partial` na saída |
| A A9 não tinha ferramenta | Formatar o disco errado; `/dev/sdX` muda a cada conexão | `infra/homolog/offsite_create.sh` (runbook §3.4): lista sem escolher; `--inspect` só leitura; `--run` só com o caminho `by-id/usb-…`, a série digitada e `FORMATAR <série>` |

**Testes novos** (`backend/tests/unit/test_homolog_offsite.py`, 32 casos):
- **A9:**
  - o disco USB dedicado é aceito;
  - 17 recusas: `/dev/sdX`, `/dev/nvme0n1`, `nvme-…`, `ata-…`, partição, tipo `part`, não removível, só leitura,
    sem série, < 32 GiB, disco do sistema, montado, holder dm, swap, sem transporte, link ausente;
  - a ordem do `--run`: root → inspeção → série → `FORMATAR` → nova identificação → `wipefs` e `luksFormat`;
  - nenhum `/dev/sd` no código;
  - a listagem não grava nada.
- **Independência:** 5 casos (aceito; sem LUKS; no volume da homologação; em loop; no disco do sistema).
- **A8**, com `sudo` e `cryptsetup` falsos e GPG real com duas chaves sintéticas em chaveiros separados:
  - a cópia é cifrada para as duas, com `.sha256` e `INDEX.tsv`;
  - **a 2ª pessoa decifra no chaveiro dela, sem a chave da 1ª**;
  - nada do cabeçalho aparece na saída nem em argv;
  - o `/dev/shm` fica limpo.
- **A8, recusas** (com o destino vazio e o `/dev/shm` limpo em todas):
  - swap ativo, antes de qualquer `sudo`;
  - UUID errado;
  - 1 chave só;
  - destino ausente;
  - frase que não abre.
- **A8, código:** sem `/dev/stdout` e sem `tee`; `swapoff` conferido antes do `mktemp`; recuperação testada antes
  de cifrar.

**Validação (10/11):**
- `make lint` limpo (206 arquivos no mypy).
- `make test`: **2084 passaram**.
- `make homolog-check`: **52 verificações OK**, p95 7,3 ms. O destino sintético aparece como AVISO de "não
  independente", que é o esperado. Docker idêntico antes e depois.
- O Compose não mudou.
- `offsite_create.sh` sem argumento na máquina real: os 3 caminhos `nvme-…` foram recusados.

**Ensaio completo de recuperação: os comandos existentes bastam.** Nenhum script novo é necessário.

| Objetivo | Comando existente | Observação |
|---|---|---|
| 1. Backup cifrado do Postgres sintético | `homolog.sh backup` | Exige a pilha no ar, 2 chaves e destino independente. Com `mock`, o receptor fica desligado: o banco terá admin, contatos e campanhas de teste (CSV sintético `98765-410x`), sem eventos de webhook. O caminho dos bytes de webhook já é provado no `make homolog-check` §10b |
| 2. Backup da configuração | o mesmo `backup` (`pulso-<UTC>.config.tar.gpg`: `compose.env`, `app.env`, `RECOVERY.txt`) | `config-restore` para um diretório novo do volume |
| 3. Cofre | `vault-store` → `vault-verify` → `vault-restore` | Com um JSON sintético criado dentro de `$ROOT/tmp` |
| 4. Recuperação isolada | `restore-check` (Postgres em RAM, sem rede) e `restore --dry-run` | — |
| 5. Decifrar com a chave do Arede | Na máquina do Arede: `sha256sum -c *.sha256`; `gpg -d pulso-*.dump.gpg \| docker run --rm -i --network none postgres:16-alpine pg_restore --list \| head`; `gpg -d pulso-*.config.tar.gpg \| tar --list` | Comandos manuais, sem o repositório. Os arquivos chegam a ele cifrados; no ensaio são sintéticos. Com dados reais, o transporte até ele depende da D19 |
| 6. Migrations, integridade e aplicação | `restore` real: revisão igual ao head da imagem, SHA-256 dos bytes, privilégios, `pulso_app` sem DDL, saúde, entrada 401, heartbeat, `migrate current`, contagens; depois `restore-drop-previous` | — |
| 7. Outros bancos intactos | Foto antes e depois: `docker inspect -f '{{.Name}} {{.State.StartedAt}} {{.RestartCount}}' disparador-db deal-catcher-postgres`, mais `docker volume ls` e `docker ps -a` | Mesmo método usado na A1, na A5 e no `homolog-check` |

### 7.8 Modo mock-local (10/11/2026; decisão do Victor de validar a aplicação antes da A8 e da A9)

**Auditoria do `PULSO_HOMOLOG_SKIP_PREFLIGHT=1` antigo: insuficiente, não usado.** Ele pulava o preflight inteiro
e mantinha só o `encryption_gate`, que ainda aceita disco sem cifra com `ALLOW_UNENCRYPTED=1`. Não conferia:
- provedor e credenciais;
- T11;
- a identidade da A6;
- projeto e banco;
- swap;
- ngrok;
- portas.

**Mudança mínima:**
- O `SKIP_PREFLIGHT` agora só vale com `SYNTHETIC=1` **e** `ALLOW_UNENCRYPTED=1` (`make homolog-check`), e nunca
  junto com o mock-local.
- Novo `PULSO_HOMOLOG_MOCK_LOCAL=1` (runbook §4.1): o preflight roda **inteiro**. Só 3 FALHAS que protegem dados
  reais inexistentes viram AVISO: o hold do Docker, os destinatários GPG e o destino de fora. O modo acrescenta um
  gate próprio: A6 exata, `/mnt/pulso-homolog`, projeto e `pgdata`, `WA_PROVIDER` só `mock`, 11 chaves de canal
  vazias, T11 e D10 não `true`, swap, ngrok e a configuração efetiva do Compose (lida sem exibir valores).
- `homolog.sh ngrok` é recusado com `mock`.
- O passo 9b do `check_synthetic.py` passou a provar o gate de criptografia com o preflight completo, e prova também
  a recusa do atalho fora da validação sintética.

**Testes negativos:** `backend/tests/unit/test_homolog_mock_local.py`, 40 casos:
- `d360`/`meta`, ou uma 2ª atribuição de provedor;
- credenciais com aspas, `export` ou espaços;
- telefone do canal;
- T11 e D10 `true`;
- os 3 atalhos sintéticos;
- volume errado (4 casos);
- raiz, projeto ou `pgdata` diferentes;
- swap, ngrok;
- 9 violações da configuração efetiva: provedor, T11, `APP_ENV`, credencial, outro banco (2), `pgdata`, porta
  `0.0.0.0`, projeto;
- JSON ilegível;
- valores nunca exibidos;
- só 4 linhas toleráveis no preflight;
- `tolerable` é FALHA fora do mock-local;
- `SKIP_PREFLIGHT` recusado fora da validação sintética;
- `ngrok` recusado.

**Na máquina real, antes do build:** `PULSO_HOMOLOG_MOCK_LOCAL=1 homolog.sh preflight` passa no gate (A6, mock, 11
chaves vazias, ngrok parado, ambiente efetivo dos 4 serviços e `pgdata`). Sobra só a FALHA esperada do
`PULSO_IMAGE_TAG`, que o build preenche.

**Validação para o commit do B3 (10/11):**
- `make lint` limpo.
- `make test`: **2124 passaram**.
- Frontend: 873 testes, typecheck e lint (0 erros; os 3 avisos antigos do shadcn).
- `make homolog-check`: **52 OK**, p95 9,4 ms.
- `make prod-smoke`: **31 OK** (o Compose de produção mudou desde o `43bd918`).
- Docker idêntico antes e depois de cada pilha descartável.

**Auditoria do diff desde o `43bd918`:** 9 arquivos alterados e 9 novos.
- Nenhum segredo hexadecimal de 64 caracteres; o único hash de 40 é o do commit de referência.
- Nenhum token ou chave, nenhum e-mail real (só `example.invalid`) e nenhum telefone real: o único telefone de
  teste foi trocado pelo bloco `98765-410x`, e o guarda `test_fixture_phones.py` passou.
- As transcrições continuam no `.gitignore`.
- Aparecem só identificadores técnicos que não são segredo: o UUID LUKS da A6, o UUID do ext4 e o caminho do
  contêiner.

### 7.9 Pilha mock persistente no volume LUKS (10/11/2026; commit local `e5db0fc`, sem push)

Tudo rodou com `PULSO_HOMOLOG_MOCK_LOCAL=1`, `WA_PROVIDER=mock`, T11 fechada, ngrok parado e sem webhook cadastrado.
Dados só sintéticos. Nenhuma chamada à Meta nem à 360dialog.

- **Preflight mock-local:** 0 FALHA. Os 3 AVISOS toleráveis apareceram (sem hold do Docker, sem destinatários GPG,
  sem destino de fora), mais os informativos (apport, unattended-upgrades, URL do ngrok vazia).
- **Build e migração:** imagem `e5db0fcf9c7a`. `migrate` chegou ao head `a3e8c5f1b7d2`, igual ao `alembic heads`.
  `pgdata` é 70:70, modo 0700.
- **Contêineres:** `postgres`, `api`, `worker` e `web` saudáveis, com portas só em `127.0.0.1`.
  - Dentro do contêiner, o `/pgdata` é `/dev/mapper/pulso-homolog` (dm-0, ext4).
  - Pelo IP da rede local as portas estão fechadas.
- **Admin de teste:** e-mail `.invalid` e senha aleatória de 24 caracteres. A senha está só no `app.env` (0600), não
  aparece em nenhum log e não é a do `.env.example`.
- **Campanha sintética 1**, CSV com 5 telefones do bloco `98765-410x` e template `oferta_produto`:
  - terminou em `completed`, 5/5 aceitas com wamid `wamid.MOC…`;
  - entregues = 0, porque o receptor de webhook fica desligado em produção com `mock` (POST na porta de ingresso →
    401, `webhook_events` = 0);
  - taxas com denominador 0 = null; custo real null (`pending_d9`).
- **Painel:** num Chromium descartável, sem instalar a CA no sistema. Mostra "Concluída", o aviso de simulação e o
  funil coerente com a API, e não pediu nenhum host externo.
- **Rede:** 323 amostras de `/proc/net/tcp*` nos contêineres durante a campanha, 70 conexões distintas, 0 externas.
- **Persistência:** `down` deixou 0 contêineres do projeto; depois veio `up`. Antes e depois do ciclo, com
  `ON_ERROR_STOP`: `1|1|completed|5|5|5|12|a3e8c5f1b7d2|46af815c…` (campanhas, usuários, status, destinatários,
  aceitas, mensagens, `audit_logs`, revisão e md5 dos wamids).
  - A 1ª comparação foi **inválida** e foi descartada: a consulta citava uma tabela inexistente e comparou vazios.
  - A pilha passou por 2 ciclos `down`/`up`.
- **T11 depois do restart:** `/system/status` mostra `real_send.api_config` como `provider=mock`,
  `real_provider=false`, `enabled=false`, e 1 worker `mock`. No `api` e no `worker`: `WA_PROVIDER=mock`,
  `WA_REAL_SEND_ENABLED=false`, `APP_ENV=production`.
- **Outros projetos:** contêineres (com `StartedAt` e `RestartCount`), volumes e redes estão idênticos ao retrato
  tirado antes da subida (29 linhas). `disparador-db` e `deal-catcher-postgres` seguem com o mesmo início e 0
  reinícios.
- **Consumo:**
  - Memória: `web` 19 MiB, `api` 80 MiB, `worker` 69 MiB, `postgres` 76 MiB. Host com 21 GiB disponíveis e swap
    desligado.
  - Volume: de 2,1 MB para 67 MB de 32 GiB.
  - `/`: 33 GiB livres.
- **Riscos que seguem:**
  - Logs JSON do Docker e os volumes `caddy_data`/`caddy_config` ficam no data-root sem cifra. É aceitável só com
    dados sintéticos.
  - Sem hold do Docker.
  - apport ativo.
  - O swap volta no boot (`/etc/fstab`).
  - `caddy-root.crt` é 0664 dentro de um diretório 0700. É certificado público.

G6 e G7 continuam **NO-GO**.

### 7.10 Recepção real receive-only (10/11/2026; autorização do Victor)

Coexistência da Cluster concluída. Pilha no volume LUKS com `PULSO_HOMOLOG_RECEIVE_ONLY=1` (HOMOLOGACAO_LOCAL §4.2).
`WA_PROVIDER=d360`, T11 e processador desligados.
- **ngrok:** aberto manualmente pelo Victor (domínio fixo). Por fora:
  - `GET /` → 404;
  - `GET /webhooks/whatsapp` → 404;
  - `POST` sem Basic ou com Basic errado → 401;
  - sem painel, admin ou banco expostos.
- **Webhook:** cadastrado manualmente no Hub, com `Authorization: Basic`.
  - Entre 21:59:26Z e 22:06:56Z chegaram 6686 POSTs **sem** o cabeçalho e receberam 401, antes de o cabeçalho
    valer. Eles traziam `x-360dialog-signature` e `x-hub-signature-256`, o que é relevante para a D10.
  - Houve reentrega comprovada de 2 corpos grandes. Não se presume que todos os recusados foram reentregues:
    chamado 215476743122080.
- **Primeira mensagem real:** ev#906, 22:27:26Z.
  - HTTP 200 em 15 ms;
  - IDs de canal conferidos, fora da quarentena;
  - SHA-256 dos bytes conferido;
  - idempotente.
- **Histórico recebido** (sem processar):
  - fase 0: 1 bloco, progress 0;
  - fase 1: blocos 1 a 27, sem lacunas, progress 100;
  - fase 2: 1 bloco vazio, progress 100;
  - mais 866 eventos `history` avulsos e 22 `smb_app_state_sync`.
  - A completude da fase 0 está em aberto no chamado.
- **Processamento isolado do ev#906:** aprovado pelo Victor.
  - Rodou num `tools` descartável, com filtro por id.
  - Criou 1 contato, 1 conversa, 1 mensagem recebida e 1 `wa_event`.
  - Nenhum outro evento foi processado. Reaplicar dá `duplicates=1`, sem linhas novas.
- **Templates da Cluster:** 2 MARKETING, ambos **PENDING** e com parâmetros nomeados. O número está **LIMITED**
  (138024) no `health_status`.
- **Riscos que seguem:**
  - dados reais no volume LUKS **sem cópia fora da máquina** (G7);
  - `backend/.env` de desenvolvimento ainda tem uma cópia da chave, e a remoção fica a cargo do Victor;
  - segredo HMAC (D10) ainda não configurado.

G6 e G7 continuam **NO-GO** para qualquer envio além do envio único autorizado.

### 7.5 Pré-requisitos da A8 e da A9 (nada executado)

| Pré-requisito | Estado em 10/11 | Como provar |
|---|---|---|
| Chave do Victor | ed25519 com subchave de cifragem, válida até 17/02/2029 | `gpg --with-colons --list-keys <FPR_V>`: `pub` com `E` no campo 12 |
| Chave do Arede | **Ausente** | Gerada na máquina do Arede, com senha, e exportada **só a pública**. Na importação: <br>• o fingerprint de 40 hexadecimais é conferido em voz por **telefone** (canal independente do canal por onde a chave chegou); <br>• `gpg --with-colons --list-keys <FPR_A>` precisa mostrar `E` no campo 12 do `pub` e uma `sub` com `e`, válida (campo 2 diferente de `r`, `e`, `i`, `d`). <br>Uma chave só de assinatura (`S`/`C`) é recusada: o `homolog.sh` só aceita os pacotes `ENC_TO` de subchaves `e` (`verify_recipients`) |
| `PULSO_VAULT_RECIPIENTS` | Depende da A7 e da chave do Arede | Os dois fingerprints completos; `preflight` OK em "destinatários GPG" |
| Destino de fora (A9) | **Nenhum disco externo conectado** | Autorização própria, com o dispositivo identificado por `lsblk -o NAME,TRAN,RM,SIZE,MODEL,SERIAL,WWN` e o número de série conferido no rótulo do disco. Recomendado: um script com guardas, no molde do `luks_create.sh` (aceita só `TRAN=usb`, exige o serial digitado, recusa `nvme0n1`) |
| Swap (A10) | Ativo, 0 B usados | `swapon --show` vazio antes da A8: o cabeçalho passa pelo `/dev/shm`, que pode ir para o swap |
| apport (A11) | Ativo | Parar durante a janela |
| Ordem | — | A9 → chave do Arede → A10 → A8 (a A8 grava no destino de fora, cifrada para as duas chaves) |

## 8. Arquivos criados e alterados

| Arquivo | Mudança |
|---|---|
| `infra/homolog/homolog.sh` | Modo `PULSO_HOMOLOG_MOCK_LOCAL` e `SKIP_PREFLIGHT` restrito à validação sintética (§7.8). `init` com gate do volume da A6, links, swap, gravação sem argv e publicação sem sobrescrever (§7.4); funções carregáveis por `source`. Destino de fora conferido como independente; `luks-header-backup` (A8) (§7.7). Verificação dm-crypt LUKS2 de todos os caminhos; `preflight` com swap, apport, `/var/crash` e opções de montagem; 2+ destinatários e conferência sem chave privada; backup com pacote de configuração; `restore`, `restore-drop-previous`, `config-restore`, `encryption-check`; destinos decifrados só no volume |
| `infra/homolog/luks_rehearsal.sh` (novo) | Ensaio LUKS2 e do cabeçalho em volume descartável (só com `--run` e root). Revisão de 08/11: confere que o mapeamento está sobre o loop do arquivo de ensaio antes do `mkfs`, testa o `/dev/stdout` também num pipe, arma a limpeza logo depois de criar o diretório, só apaga se não houver montagem sob ele (`--one-file-system`) |
| `infra/homolog/luks_create.sh` (novo; executado na A6, 10/11) | A6: cria o volume definitivo só do zero (recusa se arquivo, mapeamento ou ponto já existirem, ou se houver assinatura), prova a frase guardada, confere o loop antes do `mkfs`, nunca apaga nada sozinho |
| `infra/homolog/offsite_create.sh` (novo, NÃO executado no modo `--run`) | A9: lista, inspeção só de leitura e criação do disco externo com guardas (§7.7) |
| `infra/homolog/space_report.sh` (novo) | Relatório de espaço, só leitura; idade do cache classificada em `< 48 h`, `48 h a 90 dias` e `>= 90 dias` (o limite do `until=2160h`) |
| `infra/homolog/check_synthetic.py` | Duas chaves (a 2ª em chaveiro próprio); permissões e endurecimento; volume ausente (§9b); pacote de configuração; restauração real (§10b) |
| `docker-compose.prod.yml` | Postgres só leitura com tmpfs e `PSQL_HISTORY=/dev/null`; `ulimit core 0` em todos |
| `infra/caddy/Caddyfile` | `Cache-Control: no-store` na API |
| `backend/tests/unit/test_homolog_packaging.py`, `test_prod_packaging.py` | Regras novas travadas em teste |
| `backend/tests/unit/test_e2e_stack.py` | Corrida do Vite falso (aprovada) |
| `backend/tests/unit/test_homolog_init.py` (novo) | Casos A a I do `init` (§7.4) |
| `backend/tests/unit/test_homolog_offsite.py` (novo) | A9, independência do destino e A8 (§7.7) |
| `backend/tests/unit/test_homolog_mock_local.py` (novo) | Testes negativos do mock-local (§7.8) |
| `docs/HOMOLOGACAO_LOCAL.md` | §2 reescrito (32 GiB, ordem do `chattr`, verificação, cabeçalho, reboot, destruição); §3.3, §8, §8.1, §8.2, §9.1, §10 |
| `docs/auditoria/CHECKLIST_CONEXAO_REAL_HOMOLOG.md` | Revisão 5: hash `43bd918`, P0, G8; B3 a B7 e G6/G7 atualizados |
| `docs/auditoria/B3_ARMAZENAMENTO_CIFRADO.md` (novo) | Este relatório |

## 9. Comandos que precisam da autorização do Victor (em ordem)

A1 e A2 foram executados em 08/11 (§3), com confirmação interativa, e A4 e A5 pelo Victor (§7.1). Os demais não foram executados. Cada linha é uma autorização separada.

| # | Comando | Risco | Recuperação |
|---|---|---|---|
| A1 | ✅ **executado 08/11**: `docker builder prune --filter until=2160h` (§3), 40,33 GB | Global, mas só cache sem uso há ≥ 90 dias | Recompilar (só tempo) |
| A2 | ✅ **executado 08/11**: `backend/.venv/bin/python -m pip cache purge`, 11,7 GB | Nenhum | Baixar de novo |
| A3 | (opcional) `npm cache clean --force`; esvaziar a Lixeira depois de conferir | Lixeira: irreversível | — |
| A4 | ✅ **executado 08/11 22:44** (§7.1): `sudo apt install --no-install-recommends cryptsetup-bin` (simulado com `apt-get -s`: instala só `cryptsetup-bin` 2.8.4-1ubuntu4; `libcryptsetup12` já existe). Não usar o pacote `cryptsetup`, que recomenda `cryptsetup-initramfs` e `dracut` e regeneraria o initramfs | Pacote novo, sem efeito no boot | `sudo apt remove cryptsetup-bin` |
| A5 | ✅ **executado 08/11 22:45, 30 OK / 0 falha** (§7.1): `sudo infra/homolog/luks_rehearsal.sh --run` | Cria loop e dm temporários em RAM | Limpeza automática; se sobrar algo, o script avisa o nome |
| A6 | ✅ **executado 10/11, 13:43** (§7.2): `sudo infra/homolog/luks_create.sh --run` (runbook §2.2): `fallocate`, `luksFormat` interativo, prova da frase guardada, `open`, `mkfs`, `chattr +i`, `mount`, sempre com guardas | Ocupa 32 GiB; perder a frase = perder o volume | Antes de dados reais, apagar e recriar. Depois, §8.2 |
| A7 | ✅ **executado 10/11** (§7.6): `homolog.sh init` no volume real, depois da A10. Pendente: `preflight`; pilha com `WA_PROVIDER=mock` | Nenhum (sem dado real) | `homolog.sh down` |
| A8 | `infra/homolog/homolog.sh luks-header-backup` (runbook §2.4; §7.7), depois da A9 e da chave do Arede, com o swap desligado | A cópia é uma chave (§5) | Destruir cópias antigas |
| A9 | `infra/homolog/offsite_create.sh` (lista) → `sudo … --inspect /dev/disk/by-id/usb-…` → `sudo … --run /dev/disk/by-id/usb-…` (runbook §3.4; §7.7) | **Apaga tudo o que houver nesse disco**; conferir o dispositivo com `lsblk` antes | — |
| A10 | ✅ **executado 10/11 pelo Victor, antes da A7** (não persiste no boot: `/etc/fstab`): `sudo swapoff -a` antes do primeiro dado real, mantido durante a homologação | Pico de memória pode matar processos (30 GiB de RAM) | `sudo swapon -a` (só depois de encerrar e destruir os dados) |
| A11 | (recomendado) `sudo systemctl stop apport` durante a janela | Sem relatórios de falha do sistema | `sudo systemctl start apport` |
| A12 | `apt-mark hold` do Docker e atualizações automáticas desligadas (checklist B5) | Sem patches na janela | `apt-mark unhold` |
| A13 | Reboot ensaiado com o volume montado e a pilha mock no ar | Receptor fora até o desbloqueio | §2.5 |
| A14 | Commit das alterações deste B3, depois da sua revisão | — | — |

## 10. Critérios de aceite

**G6 (volume, máquina):**
1. Espaço:
   - `space_report.sh` mostra ≥ 60 GiB livres antes da A6;
   - depois, ≥ 20 GiB livres em `/` e ≥ 30 GiB no volume.
2. `luksDump`: LUKS2, aes-xts-plain64, 512 bits, argon2id, rótulo `pulso-homolog`.
3. Montagem:
   - `encryption-check /mnt/pulso-homolog` diz OK;
   - `findmnt` mostra `nodev,nosuid,noexec`;
   - `lsblk -s` mostra crypt sobre loop.
4. Com o volume desmontado: `sudo touch /mnt/pulso-homolog/x` falha, e `encryption-check` diz NÃO.
5. `homolog.sh preflight` sem FALHA: volume, espaço, swap desligado, hold do Docker, 2 destinatários, cópia de fora.
6. Reboot ensaiado (A13): o Postgres da homologação não sobe antes do desbloqueio, e volta com `open` + `mount` + `up`.
   Tempo anotado.
7. O ensaio `luks_rehearsal.sh --run` sem falha, com a saída anexada aqui (inclui o resultado real do `/dev/stdout`).

**G7 (cópia independente e recuperação):**
1. Chaves:
   - as duas chaves públicas no chaveiro, com os fingerprints conferidos por telefone;
   - `PULSO_VAULT_RECIPIENTS` com os dois fingerprints completos.
2. A cópia de fora é um disco próprio, com LUKS e outra frase, guardado fora da máquina entre as janelas.
3. `backup` → o Arede, **na máquina do Arede**, decifra o dump e o pacote de configuração sem a chave do Victor.
4. Com dados sintéticos (mock), no volume real:
   - `restore --dry-run` OK;
   - `restore` real OK, com o banco anterior preservado;
   - `restore-drop-previous`;
   - `config-restore` para um diretório novo.
5. Cofre: `vault-store` → `vault-verify` → `vault-restore` da cópia de fora.
6. Cópia do cabeçalho LUKS cifrada no destino de fora. `luksHeaderRestore` já ensaiado (A5).
7. `make homolog-check` continua verde no commit que entrar em homologação.

## 11. Pendências

- Execução das autorizações A8, A9 e A11 a A14, na ordem; decidir se o swap sai do `/etc/fstab` durante a homologação.
- Destino da cópia de fora: comprar ou separar o disco externo (pendência da D24).
- Chave GPG do Arede: gerar na máquina do Arede e conferir o fingerprint por telefone.
- D19 mínima, D10 e os demais gates do checklist seguem como estão. Este marco não muda nenhum deles para GO.
