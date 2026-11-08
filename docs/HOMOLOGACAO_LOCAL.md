# Homologação local com o número real da Cluster (preparação)

| Campo | Valor |
|---|---|
| Data | 07/11/2026 |
| Decisão | Victor (07/11/2026): homologar o Pulso inteiro na máquina dele, com o número real da Cluster (final **6706**) pela 360dialog, antes do deploy na VPS. Registro: `docs/auditoria/DECISOES.md` D25 |
| Estado | **Ambiente preparado e validado só com dados sintéticos.** Número não conectado, onboarding não feito, nenhuma chamada à 360dialog/Meta, nenhuma mensagem enviada, `.env` real intacto, nenhum banco existente tocado |
| Checklist da conexão | `docs/auditoria/CHECKLIST_CONEXAO_REAL_HOMOLOG.md` (papéis, passo a passo, GO/NO-GO) |
| Bloqueio de dados reais | Nenhum dado real chega antes de: D19 mínima (P1–P8) decidida, volume cifrado montado e conferido (`homolog.sh preflight`), D10 respondida por escrito |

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
precisam morar num volume cifrado. `homolog.sh` **recusa** `up`, `migrate` e `init` fora dele. A única exceção é
`WA_PROVIDER=mock`, com o receptor desligado.

**Espaço:** há **19 GB livres** na última conferência de 07/11/2026 (96 % do disco usado; eram 24 GB na conferência anterior do mesmo dia), abaixo dos 20 GB que o `preflight` exige. O cache de build do Docker ocupa 48,9 GB, dos quais 43,7 GB
são recuperáveis (`docker system df`). Ele é compartilhado com outros projetos, então a decisão de limpar é sua:
`docker builder prune` não apaga imagens, contêineres nem volumes. O `preflight` exige 20 GB livres, tanto no volume
quanto no Docker.

Comandos (Victor, com `sudo`; **não executados**). Exemplo com 20 GB num arquivo-contêiner:

```bash
sudo apt install cryptsetup
sudo fallocate -l 20G /var/lib/pulso-homolog.luks
sudo cryptsetup luksFormat --type luks2 /var/lib/pulso-homolog.luks      # frase forte; guardar no cofre de senhas
sudo cryptsetup open /var/lib/pulso-homolog.luks pulso-homolog
sudo mkfs.ext4 -L pulso-homolog /dev/mapper/pulso-homolog
sudo mkdir -p /mnt/pulso-homolog && sudo mount /dev/mapper/pulso-homolog /mnt/pulso-homolog
sudo chown "$USER": /mnt/pulso-homolog && chmod 0700 /mnt/pulso-homolog
infra/homolog/homolog.sh preflight          # deve mostrar "volume cifrado (dm-crypt)"
```

- **Depois de um reboot** (RTO manual), o destravamento não é automático, de propósito:
  `sudo cryptsetup open … && sudo mount … && infra/homolog/homolog.sh up`.
  - Enquanto o volume não estiver montado, nada sobe e **webhooks se perdem**. Esse tempo conta como indisponibilidade (§8).
- **O que fica fora do volume:**
  - as imagens Docker, que não têm dados;
  - os logs JSON dos contêineres, em `/var/lib/docker/containers`. A aplicação não registra telefone nem texto, e o
    Postgres foi configurado para não registrar parâmetros (`log_parameter_max_length=0`);
  - o swap, que pode receber páginas de memória. Mitigação: `sudo swapoff -a` durante a janela, com 31 GB de RAM.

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

### 3.3 Chaves GPG e cópia fora da máquina

- Victor e Arede geram, cada um, um par GPG com senha e trocam as chaves públicas conferindo o fingerprint por
  telefone. Os dois fingerprints vão em `PULSO_VAULT_RECIPIENTS`.
  - A chave de Arede permite recuperar o cofre e os backups **sem** a máquina do Victor.
- `PULSO_OFFSITE_DIR`: o destino fora da máquina ainda não foi escolhido (pendência D24). Opções:
  - disco externo montado, levado para outro lugar depois da janela;
  - pasta sincronizada com um serviço escolhido pelo controlador. Atenção à transferência internacional, P8 da D19.
- Só arquivos cifrados vão para o destino.

## 4. Subida (sem dado real)

```bash
git commit … && infra/homolog/homolog.sh init     # volume montado; gera config com segredos (modo 0600)
# editar $ROOT/config/compose.env: PULSO_OFFSITE_DIR, PULSO_VAULT_RECIPIENTS, PULSO_NGROK_URL
infra/homolog/homolog.sh build                    # tag = commit (recusa árvore suja)
infra/homolog/homolog.sh preflight                # tudo OK antes de seguir
infra/homolog/homolog.sh migrate                  # banco novo: cria papéis e migra até o head
infra/homolog/homolog.sh up && infra/homolog/homolog.sh admin && infra/homolog/homolog.sh ca
```

- Painel: `https://app.localhost:28443`. Importe `$ROOT/config/caddy-root.crt` no Chrome (`homolog.sh ca` mostra
  como) e entre com `ADMIN_EMAIL` e `ADMIN_PASSWORD` do `app.env`.
- Com `WA_PROVIDER=mock`, o receptor fica desligado (perfil `disabled`): nenhum evento é aceito, nem pelo ngrok.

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

- **O que isso não libera:** campanhas, outros destinatários, o worker em execução ou uma segunda mensagem.
- **Testado:**
  - 11 testes de integração (`tests/integration/test_single_send.py`), incluindo 5 envios concorrentes com a mesma
    autorização (1 sai, 4 são recusados);
  - na pilha real, com o mock (`make homolog-check`, etapa 12).
- **Atenção:** é uma exceção pontual à regra "abrir a T11 exige mudança revisada do compose" (D23/D24). Ela vale só
  para este teste, com autorização do Victor no próprio dia, e não substitui o Gate D.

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
   - `vault-restore <sha> <dir>` recupera da cópia de fora;
   - `restore-check <dump.gpg>` restaura num Postgres descartável sem rede e em RAM, e compara contagens e o SHA dos
     bytes de webhook.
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
| Reboot | Nada sobe até destravar o LUKS | `cryptsetup open` + `mount` + `homolog.sh up`; registrar a janela |
| Túnel do ngrok cai | 360dialog recebe erro; `watch` alerta | `homolog.sh ngrok` de novo (domínio fixo: a URL cadastrada não muda) |
| API ou banco fora | Caddy responde 502/503, nunca 200 | `homolog.sh up` (testado) |
| Worker parado | Eventos acumulam como pendentes, sem perda | `homolog.sh up` (testado) |
| Banco corrompido | — | `restore-check` do último dump, depois restauração planejada (perde o que veio depois do dump) |
| Máquina perdida | — | Cópia de fora + chave de Arede: cofre e dumps recuperáveis em outra máquina |
| Evento com canal errado (config) | Quarentena com bytes | Corrigir `app.env`, `homolog.sh up`, reenfileirar com justificativa (testado) |

## 9. Riscos da máquina local e medidas mínimas

| Risco | Medida mínima |
|---|---|
| Disco sem cifra (dados pessoais da Cluster em repouso) | Volume LUKS obrigatório (§2); preflight bloqueia; swap desligado na janela |
| Atualização automática reinicia o Docker (aconteceu) | `apt-mark hold` + atualizações automáticas desligadas na janela |
| Suspensão, bateria, tampa, Wi-Fi | Tomada, suspensão desligada, tampa aberta, rede cabeada |
| Disco quase cheio (24 GB) | Liberar o cache de build (43,7 GB recuperáveis); preflight exige 20 GB; `watch` alerta abaixo de 10 GB |
| Webhooks perdidos durante indisponibilidade | `watch` + plantão humano; registro de janelas; conferência posterior com o app e o Hub |
| Máquina pessoal com outros projetos e navegador | Banco isolado e sem porta; painel só no loopback; o ngrok expõe só o webhook; sessão do Hub só no perfil do Chrome usado na janela |
| Furto ou perda | LUKS + cópia cifrada fora + chave de Arede |
| Logs do Docker fora do volume cifrado | App sem telefone/texto nos logs; Postgres sem parâmetros (`log_parameter_max_length=0`) |
| Uma pessoa só com o conhecimento | Checklist com papéis; Arede com a chave e o procedimento |
| Transferência e tratamento sem base formal | **D19 mínima antes do T0** (NO-GO sem ela) |

## 10. Validação executada (07/11/2026, só dados sintéticos)

`make homolog-check` sobe a pilha real descartável com o perfil `d360_production_direct`, um canal fictício e os hosts
dos provedores bloqueados, e envia os eventos pela entrada do ngrok. Resultado: **38 verificações OK**.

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
11. **Latência do receptor** (entrada local → 200 com commit, 45 eventos): mediana 9,3 ms, p95 12,5 ms, máximo
    33,7 ms. O ngrok soma a latência da internet.

O que **não** foi validado, porque exige ação externa ou `sudo`:
- o túnel do ngrok e a política na borda;
- o LUKS real;
- o `apt-mark hold`;
- o cadastro do webhook;
- qualquer evento real.
