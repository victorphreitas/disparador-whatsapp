# M7.0: definições de arquitetura, infraestrutura e prontidão (proposta)

| Campo | Valor |
|---|---|
| Data | 07/11/2026 |
| Estado | **Aprovado pelo Victor em 07/11/2026 (revisão 2, Hetzner CX43/NBG1, backup HEL1); decisões em `DECISOES.md` D24.** Só planejamento e leitura do repositório. Nada contratado, nenhum recurso remoto, nenhum domínio, nenhuma credencial de produção, `.env` real intacto, nenhum banco migrado, sem commit |
| Base | `PLANO_M7_ONBOARDING.md` (etapas A/B/C/D, Gate A), `PLANO_M8_HISTORICO.md` §20 (ensaio M8.7) e §20.7 (esclarecimentos), `DECISOES.md` D10/D11/D19, `MATRIZ_EVIDENCIAS.md`, `PERGUNTAS_SUPORTE_360DIALOG.md`, `docs/pulso-contexto/05_DEPLOY_DOCKER_VPS.md` e `06_RUNBOOK_JANELA_24H.md` |
| Regra das fontes | Preço só com fonte oficial e data. O que não foi achado fica **"não cotado"**. Estimativa nunca é benchmark |

## 0. Revisão final do M8.7

Registrada em `PLANO_M8_HISTORICO.md` §20.7, sem repetir o ensaio. Resumo:
- **104 282 → 105 000.** 104 282 itens = 104 000 mensagens distintas + 201 repetidas + 81 inválidas. As 104 000 viram
  uma linha cada (101 700 pela importação e 2 300 já existentes por webhook). Somam-se 1 000 respostas novas ao vivo:
  105 000. Repetidas, inválidas e chunks byte a byte iguais não geram linha.
- **9 286 pendentes.** Bloqueiam marketing por contato até a decisão. Proposta: relatório por contato distinto,
  confirmação humana em lote só para direção `in` (com regra escrita e auditoria por candidato, código no M9),
  desconhecidos continuam bloqueados e descarte nunca é em lote. A divisão exata 10 466 → 9 286 + 776 + ≈ 404 é uma
  dedução; o M7.5 grava a medida.
- **Consistente ≠ completo.** As 2 000 conversas consistentes mostram que o Pulso não perdeu nem duplicou nada do que
  recebeu. Só as 49 `complete_by_evidence` podem ser chamadas de completas.

## 1. Requisitos mínimos (todas as arquiteturas)

| Requisito | Como (proposta) | Já no repositório |
|---|---|---|
| API e worker supervisionados | Docker Compose, `restart: unless-stopped`, healthcheck (API: `/health`; worker: heartbeat no `system_status`), uma imagem com dois comandos (`uvicorn` / `python -m app.workers.run`), parada coordenada (§15.5 do M8) | Worker, heartbeat, `/system/status` |
| React por HTTPS | Build Vite (multi-stage) servido como arquivo estático pelo Caddy. `VITE_API_URL` fixado no build | `make fe-build`, `VITE_API_URL` (`frontend/src/lib/env.ts`) |
| Reverse proxy e TLS | Caddy (certificado automático), só 80/443 públicos, `request_body max_size`, cabeçalhos de segurança, `X-Forwarded-*` aceitos só do Caddy. Rate limit no Caddy exige plugin (decidir no M7.1) | — |
| Postgres privado e persistente | Postgres 16 sem porta publicada, volume dedicado, usuário da aplicação sem superusuário, migração como etapa única de release | `docker-compose.yml` só dev; nenhuma extensão Postgres usada nas migrações (conferido: sem `CREATE EXTENSION`) |
| Cofre do histórico original | Diretório num volume cifrado (LUKS), dono = conta de operação, modo 0700. Cópia **em streaming** (sem carregar na memória): `sha256sum`, manifesto (SHA-256, bytes, horário UTC do download, quem baixou), cifragem com `age` e cópia para fora da VPS. Restauração conferida pelo SHA | `history_import_raw` guarda só bytes **canônicos**; o cofre do original não existe |
| Backups externos | `pg_dump -Fc` diário → `age` (chave pública na VPS, privada **fora** dela, offline) → bucket no Hetzner Object Storage em outra cidade, com Object Lock e credencial o mais restrita possível (§2.6). Restauração automatizada num banco descartável, com tempo medido. Backup imediato antes de todo `apply` e toda migração | — |
| Monitoramento e alertas | Monitor externo do `/health` público (alerta para uma pessoa); alertas por e-mail a partir do `system_status` (worker silencioso, webhook parado, quarentena crescendo, disco > 80 %, falha de backup) | `system_status`, alertas no Postgres |
| Logs | Driver `json-file` com `max-size`/`max-file`; nada de token, senha ou payload com PII (regra já seguida no código) | — |
| Credenciais | `.env` de produção só na VPS (0600, dono root ou conta de serviço), fora do Git; chaves 360dialog e `age` privada num gerenciador de senhas com 2 pessoas (Victor e Arede); rotação documentada; `JWT_SECRET` ≥ 32 (o boot já recusa) | `Settings` fail-closed |
| Deploy versionado | Imagem com a tag do commit; `docker compose pull/up` por tag; migração só no serviço one-shot `migrate`, depois do backup; rollback = tag anterior **se** a migração for compatível (nunca downgrade destrutivo automático) | Alembic |
| Trava T11 | `WA_REAL_SEND_ENABLED=false` no `.env` de produção (todos os processos leem o mesmo arquivo); conferência por `/system/status` | Implementado |

## 2. Provedor: Hetzner Cloud (decisão do time, 07/11/2026)

O time escolheu a **Hetzner Cloud**. A comparação Magalu A × B da primeira versão deste documento foi **substituída**
por esta seção e fica só como contingência (§2.7). Fontes consultadas em 07/11/2026; preços em **EUR, sem IVA**,
como a Hetzner publica. Não converti para reais (não há fonte de câmbio aqui) e IOF e câmbio do cartão ficam
**não cotados**.

### 2.1 Alerta de disponibilidade (bloqueia a escolha, não só o preço)

- **Incidente aberto** no status da Hetzner desde **26/06/2026**, sem previsão de término: a criação de servidores
  cloud está "possível só de forma limitada", restrita a **clientes novos** e a parte dos existentes (sorteio, sem
  priorização). Fonte: <https://status.hetzner.com/incident/0a75c7ae-3377-41dc-aabe-601063724d24>.
- Em 07/11/2026, as páginas públicas mostraram **"This product is currently unavailable"** em **todos** os planos
  consultados (CX, CPX e CCX). Pode ser só a página lida por ferramenta, mas é coerente com o incidente.
- Outro incidente, já resolvido (22–23/09/2026), deixou contas novas com limite 0 de IP primário:
  <https://status.hetzner.com/incident/34cd3788-2a07-4e3c-ac64-6f13a8ca84bf>.
- Reajuste de **15/06/2026** para novos pedidos e **rescales**. Contratos existentes mantêm o preço. Volumes,
  snapshots, IPs e Object Storage não foram afetados:
  <https://www.hetzner.com/pressroom/standardization-and-price-adjustment-of-our-server-products/>.

**Consequência:** antes de aprovar o modelo, alguém com a conta da Hetzner precisa ver **no Console**, sem criar
nada, quais tipos e locais estão disponíveis para essa conta. Se o servidor só puder ser criado perto do T0, o
Gate A atrasa. O M7.4 deve provisionar com folga, nunca na véspera.

### 2.2 Os três modelos (fonte: páginas oficiais; preço "incl. IPv4", sem IVA)

| | **CX33** | **CX43** | **CPX32** |
|---|---|---|---|
| Linha | Cost-Optimized (compartilhada, Intel/AMD, geração mais antiga) | Cost-Optimized | Regular Performance (compartilhada, AMD) |
| vCPU / RAM / NVMe | 4 / 8 GB / 80 GB | 8 / 16 GB / 160 GB | 4 / 8 GB / 160 GB |
| Tráfego incluído | 20 TB (UE) | 20 TB (UE) | 20 TB (UE) |
| Preço/mês (UE) | **€ 8,99** | **€ 16,49** | **€ 35,99** |
| Onde existe | NBG1, HEL1 (só UE) | NBG1, HEL1 (só UE) | FSN1, NBG1, HEL1. **Nos EUA a página lista outra geração (CPX11–CPX51); o equivalente de 8 GB é o CPX31, a € 62,99**. CPX32 em Singapura: € 49,49 |
| Disponibilidade em 07/11 | "currently unavailable" + incidente | idem | idem |

Fontes: <https://www.hetzner.com/cloud/cost-optimized>, <https://www.hetzner.com/cloud/regular-performance>,
<https://docs.hetzner.com/cloud/general/locations/> (os tipos Intel/AMD compartilhados só existem na UE).
Páginas de terceiros citam € 8,49 / € 15,99 / € 35,49 **sem** IPv4. A diferença de € 0,50 é o IPv4, que a página
oficial já inclui.

### 2.3 Leitura contra o M8.7

| | CX33 | CX43 | CPX32 |
|---|---|---|---|
| RAM livre para o importador (com Postgres, API e worker no mesmo servidor) | ≈ 4 GB | ≈ 8 GB | ≈ 4 GB |
| Maior arquivo sem streaming (hipótese de ≈ 19× o arquivo, metade da RAM livre) | **≈ 100 MB** (≈ 500 mil msgs sintéticas) | **≈ 200 MB** (≈ 1 milhão) | ≈ 100 MB |
| Disco para Postgres, WAL, cofre e staging | ≈ 60 GB úteis | ≈ 140 GB | ≈ 140 GB |
| CPU para o importador (processo único; vale a velocidade de 1 núcleo) | geração antiga: **pode ficar abaixo dos 291 msg/s locais** (não medido) | idem | linha "regular performance"; diferença **não medida** |

Os 218 MB de banco do ensaio cabem com folga em qualquer um. O que separa os modelos é a **memória do importador** e
o **tamanho do arquivo real do Hub**, que é desconhecido (Q16). Esse erro custa caro na janela de 24 h.

### 2.4 Recomendação: **CX43 em NBG1 (Nuremberg)**, com o bucket em **HEL1**

- **16 GB pelo preço de € 16,49.** Dobra o maior arquivo importável sem streaming (≈ 200 MB) e permite
  `shared_buffers` de 4 GB e vários workers de envio. Custa € 7,50 a mais que o CX33, pouco diante de uma janela que
  não se repete.
- O **CPX32** custa 4× o CX33 com a mesma RAM. Só faz sentido se for o único tipo disponível na conta.
- O **CX33** é aceitável se o CX43 não estiver disponível. O limite do importador cai para 100 MB e o streaming fica
  mais provável.
- Ordem de fallback, conforme o Console: CX43 → CX33 → CPX32 → contingência fora da Hetzner (§2.7).
- **Bucket em outra cidade** (HEL1, Finlândia). O tráfego interno na zona eu-central é grátis, e um problema num
  datacenter não leva o servidor e o backup juntos.
- Atenção: um **rescale** posterior é tratado como pedido novo, a preço novo, e depende de haver capacidade.

### 2.5 Região: Alemanha/Finlândia × Estados Unidos

| | **UE (NBG1/FSN1/HEL1)** | **EUA (ASH/HIL)** |
|---|---|---|
| Tipos | CX, CPX, CCX, CAX | Só CPX (outra geração) e CCX |
| Custo de 8 GB | CX33 € 8,99 · CPX32 € 35,99 | CPX31 € 62,99 |
| Tráfego incluído | 20 TB | 3 TB (CPX31) |
| Object Storage na mesma região | Sim (FSN1, NBG1, HEL1) | **Não existe**: o backup iria para a UE, ficando duas jurisdições |
| Latência a partir de São Paulo (WonderNetwork, 07/11/2026) | Nuremberg ≈ 202 ms; Falkenstein ≈ 203; Helsinque ≈ 198 | Washington ≈ 111 ms (Ashburn não listado); Portland ≈ 176 |
| Regime do provedor | GDPR; DPA do art. 28 da GDPR aceito no Console | Empresa alemã, mas dados nos EUA, sujeitos à lei americana (ex.: acesso por autoridades); avaliação jurídica **não feita** |

Efeito da latência (dedução do código, **não medida**):
- **Painel:** ≈ 200 ms por requisição é aceitável para uma ferramenta interna.
- **Webhook:** o prazo de 5 s da 360dialog fica longe. O alvo interno de < 100 ms não muda, porque é medido dentro do
  servidor.
- **Envio:** cada worker faz um POST por vez (`app/workers/sender.py`, laço por linha). O que importa é a latência
  até `waba-v2.360dialog.io`, cuja localização **não foi verificada**: medir do servidor no M7.4. Com 250 contatos por
  24 h (`MESSAGING_LIMIT_24H`), o ritmo não é gargalo no começo. Para chegar perto de 19 msg/s pode ser preciso mais
  de um worker de envio (já suportado).

**Recomendação: UE.** Custa menos que um terço, tem os tipos pedidos, backup na mesma jurisdição e regime GDPR. A
latência maior não afeta nada que tenha prazo.

**Proteção de dados (para a D19, sem conclusão jurídica):**
- **Qualquer região da Hetzner é transferência internacional** de dados pessoais (LGPD, art. 33). A decisão P8
  deixa de ser opcional e passa a **bloquear o T0**: o controlador escolhe o mecanismo, por exemplo cláusulas-padrão
  da ANPD (Resolução CD/ANPD nº 19/2024, a ser conferida pelo jurídico do controlador). Não presumo nenhum.
- O DPA da Hetzner é um modelo do art. 28 da GDPR aceito no Console, sem negociação. Ele **não é automático** e diz
  que o cliente responde pelos dados e pela criptografia. Fonte:
  <https://docs.hetzner.com/general/company-and-policy/data-protection-at-hetzner/> e
  <https://www.hetzner.com/news/auftragsverarbeitung> (páginas antigas: conferir a versão vigente no Console).
- Criptografia em repouso (LUKS) e nos backups (age) **reduz** a exposição, mas não elimina a transferência: o banco
  é processado em claro na memória do servidor.

### 2.6 Backups e Object Storage da Hetzner

**Object Storage** (<https://www.hetzner.com/storage/object-storage>):
- € 6,49/mês, com 1 TB de armazenamento e 1 TB de saída incluídos. Além disso, € 0,0087 por TB-hora.
- Entrada, tráfego interno da eu-central e chamadas S3 são grátis.
- API S3, criptografia do lado do servidor opcional, Object Lock, versionamento e expiração.
- Locais: FSN1, NBG1, HEL1.

Avaliação: **adequado**, desde que a criptografia seja nossa:
1. **Criptografia na origem com `age`.** O servidor guarda só a chave **pública**. A privada fica offline, com
   Victor e Arede. Quem invadir o servidor não consegue ler os backups antigos. A criptografia do lado do servidor
   pode ficar ligada, mas não conta como proteção contra o próprio provedor.
   - Alternativa: `restic` (cifra, deduplica e tem `restic check`), mas a senha do repositório precisa ficar no
     servidor, e quem o invadir lê tudo. Recomendo `age` + cliente S3 (`rclone`) para os dumps e para o cofre.
2. **Object Lock em modo governance**, com retenção igual à janela de rotação da D19. O modo compliance não pode ser
   encurtado e travaria uma exclusão pedida pelo titular.
3. **Credencial:** não confirmei se a chave S3 da Hetzner pode ser limitada a gravação ou a um bucket. Se não puder,
   usar um projeto separado só para o backup, com o Object Lock contendo apagamentos.
4. **Risco de mesmo provedor e mesma conta:** suspensão ou invasão da conta leva servidor e backup juntos.
   Recomendo uma **segunda cópia fora da Hetzner**, semanal e cifrada da mesma forma, por exemplo no Object Storage
   da Magalu, no Brasil, a R$ 0,10/GiB (§2.7). A decisão é sua e do controlador.

**Backups do servidor (Hetzner Backups):**
- Custam 20 % do preço do servidor, com 7 cópias diárias rotativas. Não incluem Volumes. Fontes:
  <https://docs.hetzner.com/cloud/billing/faq/> e
  <https://docs.hetzner.com/cloud/servers/backups-snapshots/overview/>. O "a partir de € 1,198" da página de preços
  bate com 20 % do CX23.
- Servem para voltar a máquina inteira. **Não substituem o `pg_dump`**: a cópia do disco não garante um banco
  consistente.
- Com os dados num volume LUKS, o conteúdo das cópias continua cifrado. Recomendo ligar.

**Snapshots:** € 0,0143 por GB/mês. Um antes do T0 e um antes de cada migração, apagados depois.

**Criptografia do disco:** partição de dados LUKS no NVMe local, criada no provisionamento, ou um Volume (preço do
Volume **não conferido**). O destravamento depois de um reboot é **manual**, por SSH, e API, worker e Postgres só
sobem depois dele. Isso entra no plantão da janela.

**Outros pontos:**
- A Hetzner bloqueia as portas de saída 25 e 465 por padrão. Contas novas só pedem liberação após um mês e a
  primeira fatura paga (<https://docs.hetzner.com/cloud/servers/faq/>, página antiga). Os alertas do M7.3 devem usar
  submissão SMTP na porta 587 por um serviço transacional externo (não cotado).
- O monitor externo precisa estar **fora da Hetzner** (não cotado).

### 2.7 Contingência fora da Hetzner

Se a conta não conseguir criar o servidor a tempo, a arquitetura A da primeira versão (Magalu SE1, VM 4 vCPU / 8 GB a
R$ 169,99, tabela de 02/10/2026, <https://docs.magalu.cloud/docs/finops/bss/price/price-list>) continua válida sem
mudar nada no M7.1, porque o Compose é o mesmo. Essa opção também dispensa a transferência internacional.

### 2.8 Custo mensal estimado (EUR, sem IVA)

| Item | CX33 | **CX43** | CPX32 |
|---|---:|---:|---:|
| Servidor com IPv4 | 8,99 | **16,49** | 35,99 |
| Hetzner Backups (20 %) | 1,80 | **3,30** | 7,20 |
| Object Storage (base; 1 TB incluído, bem acima do previsto) | 6,49 | **6,49** | 6,49 |
| Snapshots (≈ 20 GB mantidos) | 0,29 | **0,29** | 0,29 |
| **Total com fonte** | **≈ € 17,57** | **≈ € 26,57** | **≈ € 49,97** |

Ficam de fora (não cotados): domínio (registro.br), monitor externo, serviço de e-mail transacional, segunda cópia
fora da Hetzner (se for a Magalu, ≈ 30 GiB × R$ 0,10 ≈ R$ 3), Volume se a escolha não for a partição local, IVA (não
verifiquei se incide para empresa brasileira), IOF e câmbio do cartão. Tráfego: 20 TB incluídos, muito acima do
previsto.

## 3. Dimensionamento

### 3.1 Referência medida (M8.7, máquina local de desenvolvimento, Postgres 16 em Docker)

104 282 itens · 19,3 MB · 358,6 s (≈ 291 msg/s) · pico de 364 MB no importador (262 MB na retomada) · 218 MB de banco
(`wa_events` 107,5 MB, `messages` 85,8 MB) · `history_import_raw` 1,9 MB para 19,3 MB de arquivo (dados sintéticos
repetitivos comprimem muito mais que os reais).

### 3.2 Extrapolações (hipóteses lineares, **não medidas**)

| Grandeza | Regra usada | 100 mil msgs | 500 mil | 1 milhão |
|---|---|---:|---:|---:|
| Arquivo (≈ 5,4 mil itens/MB, sintético) | proporcional | ≈ 19 MB | ≈ 93 MB | ≈ 185 MB |
| Pico do importador (≈ 19× o arquivo, base do Python incluída) | proporcional | ≈ 0,36 GB | ≈ 1,8 GB | ≈ 3,5 GB |
| Tempo (291 msg/s) | proporcional | ≈ 6 min | ≈ 29 min | ≈ 57 min |
| Banco (≈ 2,1 kB por mensagem, todas as tabelas) | proporcional | ≈ 0,2 GB | ≈ 1,1 GB | ≈ 2,1 GB |

Riscos da extrapolação: textos reais maiores (menos itens por MB, mais memória por item), índices e `wa_events`
crescendo de forma não linear, CPU da VPS diferente, compressão do `history_import_raw` muito menor com dados reais.

Tráfego ao vivo, pela estimativa já registrada na D19 (não medida): ≈ 2–4 kB por envelope e 3–5 eventos por mensagem.
10 mil mensagens/mês dão ≈ 100–200 MB/mês de JSONB, mais o mesmo em bytes brutos, que são expurgados após
`WEBHOOK_RAW_RETENTION_DAYS`. Em ritmo de envio, o teto é 20 msg/s (coexistência), limitado pela Meta e não pela CPU.

### 3.3 Proposta inicial (CX43, 8 vCPU / 16 GB / 160 GB)

| Destino | RAM reservada |
|---|---:|
| SO + Docker + Caddy | ≈ 0,7 GB |
| Postgres (`shared_buffers` 4 GB, `work_mem` moderado) | ≈ 5 GB |
| API + worker (até 3 workers de envio, se a latência pedir) | ≈ 1,5 GB (limite por contêiner) |
| **Livre para o importador** | **≈ 8 GB** |

Disco: ≈ 20 GB para SO, imagens e logs rotacionados; ≈ 140 GB em partição LUKS (Postgres, WAL, cofre, staging do
backup). Alerta em 80 %. Com o CX33, use os números da primeira versão: ≈ 4 GB livres, limite de 100 MB e ≈ 60 GB
cifrados.

### 3.4 Limites seguros do importador e quando fazer streaming

- O importador roda **num contêiner próprio e de uso único**, com `mem_limit` (CX43: 6 GB; CX33/CPX32: 3 GB). Um OOM
  mata só ele, e o `--resume` já foi provado após SIGKILL. Nunca roda no contêiner da API.
- Limite operacional sem streaming: **arquivo ≤ 200 MB no CX43** (≤ 100 MB no CX33/CPX32), pela hipótese de ≈ 19× e
  metade do livre. Acima disso, não importar: o arquivo fica no cofre (a etapa B não lê o JSON) e a etapa C espera o
  streaming.
- **Streaming passa a ser obrigatório** se: (i) o arquivo real (Q16) passar do limite; (ii) o M7.5 medir, no
  servidor, uma inclinação de memória maior que a hipótese (medir com 3 tamanhos: 19, 60 e 120 MB sintéticos); ou
  (iii) o servidor tiver 8 GB e o arquivo passar de 100 MB. O cofre e a captura (etapas A e B) **não dependem disso**.
- O M7.5 também mede o **tempo** na CPU compartilhada da Hetzner: os 291 msg/s locais não valem como garantia.
- Falta implementar, fora do M7.1: checagem prévia do tamanho do arquivo contra o limite configurado, antes do `apply`.

## 4. D19 e D10

### 4.1 D19: o que está registrado e o que falta

Registrado (DECISOES.md D19, 06/11/2026): número oficial da **Cluster**; cliente **Augusto**; responsáveis técnicos
**Victor e Arede**. **Não formalizado:** controlador, papel do Pulso, base legal, finalidades e prazos. Tratar a
Cluster como controladora e o Pulso como operador é só **hipótese**, a confirmar por escrito. Sub-operadores
prováveis: 360dialog, Meta, Hetzner (Alemanha; servidor e backup) e o provedor da segunda cópia, se houver.

Decisões mínimas antes de capturar dados reais (T0):

| # | Decisão | Quem decide | Bloqueia |
|---|---|---|---|
| P1 | Quem é o controlador e qual o papel do Pulso (contrato ou aditivo) e o contato do encarregado | Cluster + Victor | A |
| P2 | Finalidades aprovadas para histórico, echoes, agenda do app (nomes) e webhooks: atendimento, análise, campanhas? | Controlador | A |
| P3 | Base legal de cada finalidade (não presumida aqui) | Controlador | A |
| P4 | Quem acessa: lista nominal por papel (admin/analista), quem pode decifrar o cofre e os backups, MFA no Hub e na VPS | Controlador + Victor | A |
| P5 | Retenção por classe: arquivo original e `history_import_raw`, mensagens de origem `history`, `contact_app_entries`, `wa_events`, bytes do webhook (hoje 30 dias, provisório), relatórios. Na falta de prazo: "até decisão", com expurgo manual auditado | Controlador | decisão **A**; expurgo automático **D** |
| P6 | Exclusão: atendimento ao titular, propagação aos backups (janela de rotação), supressão mínima mantida | Controlador | A (procedimento) |
| P7 | Segurança: cifragem em repouso aceita (LUKS/age), custódia das chaves, resposta a incidente e quem comunica | Controlador + Victor | A |
| P8 | Transferência internacional: com a Hetzner **todo** o dado fica fora do Brasil (UE). Mecanismo do art. 33 da LGPD escolhido pelo controlador e DPA da Hetzner aceito | Controlador | **A** |
| P9 | Mídia: baixar arquivos ou só referências (H4) | Controlador | C |
| P10 | Importar o histórico, ou só capturar o tráfego futuro | Controlador | B/C |

Nenhum prazo é proposto aqui. A tabela de propostas da D19 continua "para validar".

### 4.2 D10: o que já se sabe sobre a autenticação do webhook (cliente direto)

| Fonte | O que diz | Força |
|---|---|---|
| Doc oficial **Client** (`docs.360dialog.com/docs/messaging/webhook.md`) | Webhook cadastrado com cabeçalho `Authorization: Basic` | Documentação oficial; não fala de assinatura para cliente direto |
| Doc oficial **Partner** (`.../partner/onboarding/webhook-events-and-setup/signature-validation`) | `x-360dialog-signature` (HMAC-SHA256) | Oficial, mas **para parceiros**; aplicar ao cliente direto seria hipótese |
| Evidência própria (sandbox, S1.3/S1.4) | Cadastro com Basic aceito (200); evento chegou **sem** assinatura | Sandbox não é produção nem coexistência |
| Suporte, chamado 215476743122080 (atendimento inicial, 06/11/2026) | Conta de cliente direto; recomendou HTTPS + Basic nos webhooks de mensagens | **Provisório**: relato verbal/inicial, sem o texto anexado e sem o especialista |
| Em aberto (suporte) | Para que serve o segredo HMAC visível no Hub; se o cabeçalho cadastrado vem em **todos** os tipos (`statuses`, `messages`, `smb_message_echoes`, `history`, `smb_app_state_sync`) | Q2 sem resposta escrita |
| Hipóteses | Produção direta também sem assinatura; cabeçalhos repassados em todos os tipos | Não usar como base |

`D360_DIRECT_WEBHOOK_CONFIRMED` continua **`false`**. Critério proposto para ligar: (1) resposta **escrita** do
especialista no chamado, cobrindo todos os tipos de evento acima; (2) se ela disser que há assinatura para cliente
direto, usar o perfil de parceiro (Basic + HMAC) e não o `direct`; (3) teste no M7.4 pelo domínio público, com evento
sintético: senha errada → 401, outro número → quarentena; (4) no T0, o primeiro evento real autenticado com o perfil
esperado (aceite da D10). Sem (1), o Gate A não fecha, porque os echoes do T0 seriam recusados.

## 5. Checklist operacional do onboarding

**Bloqueia a conexão (Gate A, antes do T0)**

| # | Item | Responsável (proposta) | Evidência |
|---|---|---|---|
| O1 | Pessoa com o aparelho do WhatsApp Business físico presente, app atualizado e aberto, ciente da desconexão dos aparelhos vinculados | Cluster (nomear) | Nome + horário |
| O2 | Meta Business Portfolio **da Cluster** (não pessoal, não do Pulso), com 2 admins e 2FA | Cluster (Augusto) | Print do portfólio sem IDs no repositório |
| O3 | Acesso ao Hub da 360dialog com a conta contratante, 2FA, acesso de Victor e Arede | Victor | Login testado |
| O4 | Procedimento de sincronização do histórico **para cliente direto** confirmado por escrito (Q4/Q15–Q19), incluindo se é preciso pedir configuração ao suporte **antes** do onboarding | Victor (chamado) | Texto anexado |
| O5 | Compartilhamento de histórico e contatos: quem aceita no app, em qual tela e o que fazer se não for oferecido | Cluster + Victor | Roteiro aprovado |
| O6 | Máquina de operação do download definida (não pessoal) e rota até o cofre com SHA-256 | Victor + Arede | Ensaio sintético |
| O7 | Cofre ensaiado: guardar → SHA-256 → cifrar → copiar para fora → restaurar → SHA confere | Arede | Log do M7.2/M7.5 |
| O8 | Backup do banco verificado com restauração medida | Arede | Log de restauração |
| O9 | Webhook de produção recebendo evento sintético autenticado pelo domínio público; D10 fechada | Victor | `webhook_events` + perfil |
| O10 | `WA_REAL_SEND_ENABLED=false` em todos os processos, conferido em `/system/status` | Victor | Print/JSON |
| O11 | D19 mínima (P1–P8) assinada | Controlador | Documento |
| O12 | Plantão de 24 h com nomes, horários e contatos; monitor externo alertando uma pessoa | Victor + Cluster | Escala |

**Imediatamente após o T0 (etapa B, até T0 + 6 h)**

| # | Item | Evidência |
|---|---|---|
| B1 | Registrar o T0 (UTC e America/Sao_Paulo) | Ata |
| B2 | Eventos novos chegando: `messages`, `statuses`, `smb_message_echoes`, sem quarentena | `/admin/webhook-events` |
| B3 | Baixar o arquivo do Hub, calcular o SHA-256 na máquina de operação, transferir e conferir o SHA no cofre | Manifesto |
| B4 | Cópia cifrada fora da VPS e restauração de verificação com o mesmo SHA | Log |
| B5 | Backup imediato do banco | Log |

**Pode ser concluído depois da captura segura (C/D)**: leitor do Hub (HS2), importação e reconciliação (M9), fila de
candidatos (§20.7 b), mídia (P9), alertas completos, expurgo automático, HS1, templates, custo real (D9) e a abertura
da T11.

**Contingência nas primeiras 24 h**

| Falha | Ação | Quem |
|---|---|---|
| API fora do ar | Reiniciar pelo supervisor; a Meta reenvia (até 7 dias pela doc, "typically 24 hours" na referência: divergência registrada); **não refazer onboarding** | Plantão técnico |
| Webhook 401 ou quarentena em massa | Conferir o perfil e o canal; não afrouxar a autenticação; abrir chamado | Victor |
| Download do Hub indisponível ou diferente do esperado | Guardar o que vier, abrir chamado, registrar; seguir com a captura futura | Victor |
| SHA divergente na transferência | Repetir a transferência (o download, só se o Hub permitir: Q16) | Arede |
| Disco > 80 % | Interromper importação; ampliar o volume | Arede |
| Worker parado | Reinício; conferir o heartbeat | Plantão técnico |
| Qualquer sinal de envio | Runbook de parada de emergência (`RUNBOOK_PARADA_EMERGENCIA_ENVIOS.md`) | Quem vir primeiro |

## 6. Decisões que dependem do Victor

1. Modelo: **CX43** (recomendado), CX33 ou CPX32, depois de conferir no Console da Hetzner o que a conta consegue criar (§2.1).
2. Região: **NBG1** para o servidor e **HEL1** para o bucket (recomendado), ou outro par na UE. EUA não recomendado (§2.5).
2b. Partição LUKS local ou Volume cifrado; Hetzner Backups ligado (recomendado).
3. Domínio e hostnames (proposta: `app.<domínio>` para o React e `api.<domínio>` para a API e o webhook, sem mudar
   as rotas).
4. Backup externo: Hetzner Object Storage com `age` e Object Lock (governance). Segunda cópia fora da Hetzner sim ou não, e onde (sugestão: Magalu, no Brasil).
5. RPO/RTO alvo (proposta para discutir: RPO 24 h com dump diário e dump extra antes de cada etapa da janela; RTO
   medido no M7.2). O destravamento manual do LUKS depois de um reboot entra no RTO.
6. Monitor externo (fora da Hetzner) e canal de alerta. O e-mail sai por um serviço SMTP externo na porta 587, porque a Hetzner bloqueia 25 e 465.
7. Custódia das chaves (`age` privada, chaves 360dialog): onde ficam e quem tem acesso.
8. Máquina de operação do download do Hub.
9. Plantão de 24 h (nomes).
10. Encaminhar ao controlador as decisões P1–P10 e enviar as perguntas Q2, Q4, Q15–Q20 ao suporte.
11. Política para a fila de candidatos (§20.7 b).
12. Rate limit no Caddy: plugin (`caddy-ratelimit`, build próprio) ou só limite de corpo e conexões.

## 7. Critérios de aceite do M7.0

- [ ] M8.7 esclarecido (104 282 → 105 000, 9 286, consistente × completo) em `PLANO_M8_HISTORICO.md` §20.7.
- [ ] Hetzner: disponibilidade conferida no Console da conta (tipo × local), modelo e região escolhidos, preço reconferido e registrado em `DECISOES.md`. Contingência (§2.7) aceita.
- [ ] DPA da Hetzner lido e P8 (transferência internacional) encaminhada ao controlador como bloqueio do T0.
- [ ] RPO/RTO, local do backup, custódia das chaves e máquina de operação decididos.
- [ ] D19 mínima (P1–P8) encaminhada ao controlador; o Gate A só fecha com ela assinada.
- [ ] D10: estado registrado (oficial × suporte × hipótese) e `D360_DIRECT_WEBHOOK_CONFIRMED=false` mantido.
- [ ] Limites do importador (≤ 200 MB no CX43 / ≤ 100 MB com 8 GB, contêiner com `mem_limit`) e gatilhos do streaming aceitos.
- [ ] Checklist O1–O12 / B1–B5 e contingência aceitos, com responsáveis nomeados.
- [ ] Prompt do M7.1 aprovado.

## 8. Prompt sugerido para o M7.1 (não executar sem autorização)

> Autorizo o **M7.1: empacotamento de produção, só local**. Sem recurso remoto, domínio, credencial real, alteração
> do `.env` real, migração de banco existente ou commit.
>
> 1. `backend/Dockerfile`: multi-stage, Python 3.12 slim, `requirements.lock.txt`, usuário sem root, uma imagem para API
>    (`uvicorn app.main:app --proxy-headers --forwarded-allow-ips=<rede do Caddy>`) e worker
>    (`python -m app.workers.run`). `frontend/Dockerfile` (ou estágio do Caddy): `npm ci` + `vite build` com
>    `VITE_API_URL` como argumento de build.
> 2. `docker-compose.prod.yml`: `caddy` (único com portas 80/443), `api`, `worker`, `postgres:16` (sem `ports`, volume
>    nomeado, usuário da aplicação sem superusuário criado por script de init), `migrate` (one-shot,
>    `alembic upgrade head`, perfil próprio, nunca automático no `up`), `importer` (perfil próprio, `mem_limit`
>    configurável). Healthchecks, `restart: unless-stopped`, `mem_limit` por serviço, logs `json-file` com rotação, rede
>    interna para o Postgres.
> 3. `Caddyfile` com hostnames por variável: estático do React com fallback da SPA, proxy para a API, `request_body`
>    limitado, cabeçalhos de segurança (a API já desliga `/docs` com `APP_ENV=production`).
> 4. `backend/.env.production.example` comentado em português: `APP_ENV=production`, `WA_REAL_SEND_ENABLED=false`,
>    `EVENT_PROCESSOR_ENABLED`, `D360_DIRECT_WEBHOOK_CONFIRMED=false`, sem valor real. Toda variável nova também em
>    `backend/.env.example`.
> 5. Makefile: `prod-build`, `prod-up-local` (sobe com `WA_PROVIDER=mock` e TLS interno do Caddy), `prod-migrate`,
>    `prod-down`. Documentar no README.
> 6. Testes: unitário que lê o compose e prova que só o Caddy publica portas, que o Postgres não tem `ports`, que
>    `migrate` e `importer` não sobem no `up` padrão e que o exemplo traz `WA_REAL_SEND_ENABLED=false`; smoke local:
>    `/health` pelo Caddy, front servido, worker com heartbeat em `/system/status`, banco inacessível do host.
> 7. Fora do escopo: backup, cofre e restauração (M7.2), alertas (M7.3), provisionamento (M7.4), streaming do
>    importador.
>
> Aceite: `make test`, `make lint` e `make fe-test` verdes; smoke local documentado; lista de arquivos, comandos de
> validação e pendências. Se algo conflitar com o plano, pergunte antes.
