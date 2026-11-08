# Auditoria do Pulso — Fase 1 (somente leitura)

**Data:** 05/11/2026 · **Base:** `main @ 4d5f874` + 63 caminhos alterados/não rastreados preexistentes (preservados; nada foi
limpo, revertido ou commitado) · **Escopo:** `docs/pulso-contexto/00_PROMPT_MESTRE.md`, Fase 1, blocos A–L.
**Regras seguidas:** nenhum arquivo de produto alterado, nenhuma migration, nenhum processo reiniciado, nenhum envio, nenhuma
credencial real, nenhuma chamada à API da 360dialog/Meta (só leitura de documentação pública).

Legenda de esforço: **P** ≤ 1 dia · **M** 2–5 dias · **G** > 1 semana. Evidência no formato `caminho:linha` relativo à raiz.
Afirmações de integração estão classificadas em `MATRIZ_EVIDENCIAS.md`; capacidades da 360dialog em `360dialog-capacidades.md`.

---

## 1. Resumo executivo (10 linhas)

1. **O disparo em mock está maduro e verde:** 574 testes unitários do backend, 868 do frontend, ruff/mypy/tsc/oxlint limpos; fila idempotente, janela, ritmo, retentativas e supressão funcionam (E2E A/B/C de 05/11).
2. **O maior buraco é o pós-envio:** o webhook grava o evento cru, mas **nada o processa** — o laço de eventos do worker é um placeholder (`backend/app/workers/run.py:77-78`). Sem isso não há entregue, lido, resposta, botão, opt-out por resposta, custo real nem funil.
3. **O funil (MVP-07) não existe:** a aba mostra "Disponível após o webhook (F05)" (`frontend/src/pages/campaigns/CampaignDetailPage.tsx:118-121`).
4. **Mensagens de entrada, echoes do app e histórico (MVP-05/06) não são persistidos como mensagens** — só como JSON bruto em `webhook_events`, sem leitura por API. O modelo já prevê `origin=app_echo|history` (`backend/app/models/enums.py:124-128`).
5. **Bloqueio de go-live:** em produção o receptor exige HMAC `x-360dialog-signature` (`backend/app/core/config.py:277-278`, `backend/app/webhooks/auth.py:73-76`), documentado pela 360dialog **só para parceiros**; o teste real do sandbox (S1.4) chegou **sem** assinatura. Se o cliente direto não assina, 100% dos eventos de produção serão recusados (401).
6. **Excel (MVP-01/11, B7) não existe:** upload só CSV (`frontend/src/components/csv/CsvDropzone.tsx:88`), sem dependência de `.xlsx`, sem auto-mapeamento, sem chave `Protocolo`, sem exportação no modelo de 20 colunas.
7. **B1 confirmado no código:** o arquivo vive só na memória do navegador; o rascunho guarda o resto no `sessionStorage` "sem arquivo" (`frontend/src/pages/campaigns/new/wizardReducer.ts:112`).
8. **Moeda:** tudo em USD com câmbio fixo no `.env` (`backend/app/core/config.py:167-173`); a 360dialog fatura mensagens em **EUR/USD/INR, BRL só a pedido**, então "a Meta cobra em real" só vale se a WABA for BRL — conferir no Hub antes de trocar a UI.
9. **Deploy (MVP-09) não começou:** sem Dockerfile, sem compose de produção, sem backup automatizado; o compose atual é só Postgres de dev (`docker-compose.yml:1-36`).
10. **A 360dialog já entrega pronto** um Inbox (Premium) com histórico, atribuição a pessoas, tags, API de leitura e MCP para agente de IA — pode cobrir parte de MVP-05/08 e da "Fase 2" sem construir; precisa confirmar compatibilidade com coexistência e plano.

---

## 2. Inventário e saúde (bloco A)

### 2.1 Estrutura e versões

| Item | Valor | Evidência |
|---|---|---|
| Backend | Python 3.12.3 · FastAPI 0.162.0 · SQLAlchemy 2.1.6 · asyncpg 0.32.0 · Alembic 1.20.1 · Pydantic 2.14.2 · httpx 0.28.1 · structlog 26.1.0 · uvicorn 0.54.0 | `backend/.venv/bin/pip list` |
| Frontend | Node 22.17.0 · React ^19.3.1 · Vite ^8.3.5 · TypeScript ~5.9 · TanStack Query ^5.105 · React Router ^7.18 · Tailwind ^4.3.3 · Recharts ^3.10 · Zod ^4.6 · Vitest ^5.0.5 · Papaparse ^5.7 | `frontend/package.json` |
| Banco | `postgres:16-alpine` (servidor 16.13) | `docker-compose.yml:6` |
| Código | ~9,6 mil linhas em `backend/app` + `alembic`; 6 migrations | `backend/alembic/versions/` |
| Infra | `infra/postgres/init` (cria `disparador_test`); **nenhum Dockerfile** | `find` sem resultado |

Como subir: `make db-up · make migrate · make api (8000) · make worker · make fe-dev` (`Makefile:21-104`). E2E descartável:
`make e2e-up` (API 8002 + Vite 5174 em `disparador_e2e_tmp`, com guarda) e `make e2e-worker` (`backend/scripts/e2e_stack.sh`,
`backend/scripts/e2e_db.py`). Ambiente E2E recriado e ativo desde 05/11 19:07Z (API 83116, Vite 83247, worker 83448).

### 2.2 Testes, lint, type-check (executados nesta auditoria)

| Verificação | Resultado |
|---|---|
| `pytest tests/unit` (com `TEST_DATABASE_URL` apontada para porta inalcançável, para provar que não toca banco) | **574 passed**, 0 falhas, 0 skips, 7,2 s |
| `pytest tests/integration` | **Não executado** (330 testes): o `conftest` faz `DROP SCHEMA public` + migrations + `TRUNCATE` em `disparador_test` (`backend/tests/conftest.py:53-68`), banco protegido. Precisa de autorização |
| `ruff check` / `ruff format --check` | limpos (125 arquivos) |
| `mypy app tests scripts` | sem erros (117 arquivos) |
| `vitest run` | **868 passed** em 34 arquivos |
| `tsc -b` | exit 0 |
| `oxlint` | exit 0; 3–4 avisos antigos `only-export-components` em `components/ui` |
| `vite build` (saída no scratchpad, `frontend/dist` intocado) | ok; aviso de chunk > 500 kB |

Nada quebrado. O último resultado verde de integração registrado é o das tarefas anteriores (530 testes no plano v1.2,
`docs/PROMPTS_CLAUDE_CODE_v1.2.md:223`).

---

## 3. Modelo de dados (bloco B)

| Requisito | Existe? | Evidência | Lacuna |
|---|---|---|---|
| Contatos com consentimento e origem | Sim | `backend/app/models/contact.py:16-36` (`opt_in_status`, `opt_in_source`, `opt_in_at`, `opted_out_at`, `attributes` JSONB) | Sem versão/texto do consentimento (`Versão do consentimento`, `Texto autorizado`) nem id externo |
| Campanhas | Sim | `backend/app/models/campaign.py:39-101` | Moeda fixa USD (`budget_cap_usd`, `estimated_cost_usd`) |
| Destinatários = fila | Sim | `backend/app/models/campaign.py:104-185` (`FOR UPDATE SKIP LOCKED`, `UNIQUE(campaign_id, contact_id)`) | — |
| Mensagens de saída | Sim | `backend/app/models/conversation.py:36-59`; gravadas em `backend/app/workers/sender.py:574` | — |
| **Mensagens de entrada** | Só o esquema | `MessageDirection.IN` existe (`backend/app/models/enums.py:119-121`); nenhum código grava | MVP-05 |
| **Eventos brutos de webhook** | Sim | `backend/app/models/webhook_event.py:13-36` | JSONB, não bytes originais (limitação R2 da `CLAUDE.md`, regra 5) |
| Templates | Sim | `backend/app/models/template.py:13-56` | — |
| Desfechos | Esquema | `backend/app/models/outcome.py:11-30`; `OutcomeSource.LLM` já previsto | Nenhum produtor |
| Conversas / atribuição | Esquema | `backend/app/models/conversation.py:13-33` (`assigned_user_id`) | Excel usa "Responsável" texto livre (vendedor que não é usuário do Pulso) |

**Idempotência:**
- Evento de webhook: `body_sha256` único (`backend/app/models/webhook_event.py:27-28`). Deduplica só **requisições byte a byte idênticas**, não o evento lógico. Um reenvio da Meta com envelope diferente gera uma segunda linha. O processador futuro precisa de uma chave por evento, `(wamid, status)` ou `message.id`.
- `wamid`: único em `campaign_recipients` (`campaign.py:163`) e em `messages` (`conversation.py:40`). Serve para o casamento e o `ON CONFLICT` das mensagens de entrada.
- Reimportação: `UNIQUE(campaign_id, contact_id)` e índice de `raw_phone` para as linhas sem contato (`campaign.py:110, 133-139`). **Não existe** um id externo de inscrição. O `Protocolo` do Excel não tem onde ficar, e telefone repetido entre protocolos diferentes se funde num único contato.

**Onde cabem `Responsável` e `Status do contato`** (proposta para a Fase 2):
- `Status do contato` deriva do funil (`campaign_recipients.status` + `outcome`, `campaign.py:155-180`), com override manual.
- `Responsável` pode ficar numa tabela nova `lead_entries` (protocolo, campanha, contato, `assignee_label` texto livre, `assigned_user_id` opcional) ou em `conversations.assigned_user_id` + rótulo livre. A tabela nova também guarda a trilha de consentimento por inscrição, não por contato, e deixa a fila por vendedor (Fase 2) possível sem migração destrutiva.

---

## 4. Fluxo da campanha ponta a ponta (bloco C)

| Etapa | Arquivo / função | Testes que cobrem | Lacuna |
|---|---|---|---|
| Upload | `frontend/src/components/csv/CsvDropzone.tsx:20-92`; parse no navegador `frontend/src/lib/csv.ts` | `NewCampaignPage.test.tsx`, `csvImport` | Só CSV (B7); arquivo não persiste (B1); sem estado visual de arrastar (B2) |
| Leitura | `backend/app/services/csv_import.py:57-89` (UTF-8/Latin-1, `, ; TAB`, 5 MB, 20 mil linhas) | `tests/unit/test_csv_import.py` | Sem `.xlsx`; não preserva tipo de célula |
| Mapeamento | `frontend/src/pages/campaigns/new/mapping/*`, `templateMapping.ts`, `suggestions.ts` | `templateMapping.test.ts`, `suggestions.test.ts` | Sem perfil "modelo Bodytech" com auto-mapeamento |
| Validação | `POST /campaigns/{id}/recipients` (`backend/app/api/routes/campaigns.py:228-340`) → `services/campaign_recipients.py:374` | `test_campaigns.py` (124 testes) | Ok; opt-in estrito (`csv_import.py:98-110`: "Não coletada" bloqueia — correto, D2) |
| Aprovação/start | `campaigns.py:548-569`, com `expected_recipients_version` e `config_version` | `test_campaigns.py`, `test_campaign_idempotency.py` | — |
| Fila e worker | `backend/app/workers/scheduler.py`, `sender.py:190-745` | `test_worker.py` (90), `test_worker_units.py` | Um único worker (`run.py:7-8`) |
| Provedor | `backend/app/providers/{mock,d360,meta_cloud}.py` | `tests/unit/providers/*` | Ver bloco D |
| Webhook | `backend/app/webhooks/whatsapp.py:132-176` | `test_webhook_receiver.py` (33), `test_webhook_auth.py` | Só recebe e grava |
| **Status** | — | — | **Não existe**: processador B10 (`run.py:77-78`) |
| **Funil** | — | — | **Não existe** (B11/F05) |
| Exportação | `campaigns.py:371-455` (CSV `;` com BOM e `safe_cell` contra fórmula, `backend/app/services/csv_export.py:8-23`) | `test_campaigns.py` | Não é o modelo de 20 colunas; `export.csv` sai com telefone **sem máscara** e sem audit log |

---

## 5. Provedores (bloco D)

| Capacidade | mock | 360dialog (`d360.py`) | Meta direto (`meta_cloud.py`) |
|---|---|---|---|
| Template com variáveis, posicional e nomeado | sim | sim (`providers/payload.py`) | sim |
| Cabeçalho de mídia | sim | sim | sim |
| Botões quick reply | sim, simula clique | só envia (o clique chega pelo webhook, que não é processado) | idem |
| Tratamento por código de erro | por final do telefone (0000/1111/2222/3333/4444) | `providers/errors.py` (`ERROR_TABLE`) | idem |
| Retentativa e ritmo | worker (`sender.py:106-113`, `workers/rate.py`) | idem | idem |
| Marketing Messages | n/a | `/marketing_messages` + `product_policy=STRICT` (`d360.py:79-99`, `payload.py:10-12`), em conformidade com a doc | flag `meta_use_marketing_messages_api` |
| Templates | 3 de exemplo (`main.py:24-32`) | `GET /v1/configs/templates` (`d360.py:129-135`), endpoint presente na doc waba-v2 | `list_templates` |
| Cadastro de webhook | n/a | `POST /v1/configs/webhook` com Basic (`d360.py:137-143`) | `subscribe_app_to_waba` |
| **Verificação GET da Meta** (`hub.challenge`) | — | — | **Ausente**: só existe `POST /webhooks/whatsapp`; com Meta o perfil é `DISABLED` (`config.py:292-305`) |

**Para a 360dialog chegar à produção ainda falta:**
- (a) Resolver o HMAC: confirmar com o suporte se o cliente direto recebe `x-360dialog-signature`. Se não recebe, criar um perfil de produção "Basic + allowlist/HTTPS", que é decisão de segurança.
- (b) `D360_BASE_URL=https://waba-v2.360dialog.io` e `D360_MESSAGES_PATH=/messages` (`backend/.env.example:45-48`).
- (c) Domínio HTTPS fixo, sem porta nem underscore (doc).
- (d) Processador de eventos.
- (e) Códigos do fallback do Marketing Messages (`D360_MM_FALLBACK_ERROR_CODES` vazio, `.env.example:52`).
- (f) Aceite dos termos do MM API no Hub.

---

## 6. Webhook (bloco E)

Matriz completa com fontes em `360dialog-capacidades.md` §3. Resumo:

| Evento | Direto | Parceiro | Destino efetivo (direto) | Suportado no Pulso? | Persiste bruto? | Idempotente? |
|---|---|---|---|---|---|---|
| `messages` | sim | sim | webhook do número | só grava | sim (`webhook_events`) | só byte a byte |
| `statuses` | sim | sim | webhook do número | só grava | sim | só byte a byte |
| `errors` | sim | sim | webhook do número | só grava | sim | só byte a byte |
| `smb_message_echoes` | sim (doc Client) | sim | webhook do número | só grava; fixture `backend/tests/fixtures/webhooks/smb_message_echo.json` | sim | só byte a byte |
| `smb_app_state_sync` | **requer suporte** | webhook do parceiro + do número | webhook do número, quando configurado | só grava | sim | só byte a byte |
| `history` | **não chega** (sincroniza e baixa pelo Hub) | uma vez, no webhook do parceiro | **Hub** (arquivo) | sem importador de arquivo | n/a | n/a |
| erro `2593109` (histórico recusado) | requer suporte | dentro de `history` | — | não tratado | — | — |

**Achados:**
- O receptor cumpre a regra 5: commit antes do 200 e só nomes de headers no log (`whatsapp.py:98-119, 160-176`). A doc pede resposta em menos de 5 s e a Meta retenta por até 7 dias.
- **Não há importador de arquivo do Hub.** O formato do download não está documentado, por isso **requer suporte**. Não inventar o contrato.
- O BSUID (`user_id`) já aparece no envelope real do sandbox. `contacts` não tem coluna `user_id`, e os eventos de usuários com username podem chegar sem `wa_id`/`from` depois da GA. É risco para o casamento do contato no futuro processador.

---

## 7. Frontend (bloco F)

**Rotas atuais** (`frontend/src/app/routes.tsx:31-46`):
- `/login`, `/campanhas`, `/campanhas/nova` (analista e admin), `/campanhas/:id`, `/templates`, `/contatos`.
- `/inbox` (placeholder) e `/configuracoes` (admin).
- Não existe `/painel` nem `/campanhas/:id/painel`. Os dois caminhos são livres. `/campanhas/:id/painel` não colide com `/campanhas/nova`, porque `nova` está declarada antes e `:id` é numérico na página.

**Estilos:**
- Tailwind v4 + shadcn/ui (`frontend/src/components/ui/*`, 17 componentes).
- Tokens em variáveis CSS OKLCH (`frontend/src/index.css:8-45`), mapeados em `@theme inline` (`index.css:48-72`). Fontes IBM Plex Sans e Bricolage Grotesque (`index.css:49-51`).
- Variante `dark` só por classe (`index.css:4-5`).
- **0 cores hex** e só 3 classes de paleta fixas nos `.tsx`.

**Custo de aplicar os tokens do `03`:** **P–M**.
- Basta um escopo `.theme-cluster { --background: #141611; --card: #1b2116; --primary: #cafa45; … }` no contêiner da rota. Os componentes shadcn herdam o tema sem refatoração.
- O que exige trabalho: o gráfico diário em SVG/Recharts com as regras do `03` (dias zerados, rótulos), a tabela "Últimas respostas" e a tipografia Arial só no escopo.

**Painel aditivo (opção B), viabilidade:**
- Com as APIs atuais só sai o KPI, a partir de `CampaignOut.counts` (`backend/app/schemas/campaigns.py:121`, query agrupada sem N+1 em `backend/app/services/campaigns.py:132-134`). Aceitas só, porque entregue e lido dependem do B10.
- **Precisa de endpoints novos e agregados:**
  - `GET /campaigns/{id}/funnel`: contagens com denominadores explícitos.
  - `GET /campaigns/{id}/daily?metric=accepted|delivered|replied`: `date_trunc` em `America/Sao_Paulo`, dias preenchidos no servidor ou no cliente.
  - `GET /campaigns/{id}/latest-replies?limit=100&cursor=`: keyset por `(replied_at, id)`, telefone mascarado.
  - `GET /campaigns/{id}/export.xlsx`.
- Permissão: as mesmas dependências (`CurrentUser`/`AnalystUser`, `backend/app/api/deps.py:59-83`) mais auditoria de download. O mock continua funcional com `MOCK_EMIT_WEBHOOKS=true`, depois que existir o B10.

**Wireframe textual (desktop ≥ 1024 px, coluna de 1160 px):**
```
[logo Pulso]                                   CLUSTER × BODYTECH · 31 OUT 2026   [selo Simulação]
CAMPANHA
Resultado da campanha.                                                      [Voltar ao operacional]
┌ KPI ──────────────────────────────────────────────┐
│ ENTREGUES (confirmadas pelo WhatsApp)   87        │  [Baixar Excel ↗] (primário lime)
│ de 113 aceitas · Atualizado em 05/11/2026 17:47   │  [Atualizar]      (outline)
└───────────────────────────────────────────────────┘
┌ FUNIL ─ aceitas 113 → entregues 87 → lidas 51 → responderam 30 → interesse 15 · rejeição 10 · opt-out 2 · sem resposta 57 ┐
┌ EVOLUÇÃO DA CAMPANHA · Respostas por dia · 21/10 a 05/11 · horário de Brasília     HOJE 3 ┐
│ ▇ ▇▇ ▇ ▇▇▇ ... (barras com valor, dias zerados com rótulo)  ▸ Ver números por dia          │
┌ Últimas respostas                                  Até 100 registros nesta tela ┐
│ Nome | WhatsApp (5521*****1001 · Abrir WhatsApp ↗) | Resposta/botão | Status | Responsável | Quando │
Nota: status e responsável vêm do Pulso.
```
**Mobile (< 640 px):**
- O cabeçalho quebra em duas linhas.
- O KPI ocupa a largura toda, com os botões empilhados embaixo.
- O funil vira uma lista vertical com barras horizontais.
- O gráfico rola na horizontal, com a tabela de números por dia como alternativa acessível.
- A tabela vira cartões (nome, status e quando, e "Abrir WhatsApp" como link).

---

## 8. Bugs B1–B7 (bloco G)

| ID | Reprodução | Causa no código | Correção proposta | Esforço |
|---|---|---|---|---|
| **B1** Retomar perde o arquivo | Nova campanha → escolher CSV → avançar → sair da rota → "Retomar" | O arquivo fica só na memória (`frontend/src/lib/csv.ts:12`) e o rascunho vai para o `sessionStorage` "sem arquivo" (`frontend/src/pages/campaigns/new/wizardReducer.ts:112`, `wizardStorage.ts:73`). O servidor só recebe o arquivo na validação e não guarda o original | Persistir o upload no servidor ao escolher o arquivo: tabela `campaign_uploads` (sha256, nome, bytes ou caminho, cabeçalhos, retenção curta) + `GET` para reidratar a prévia. O PII fica no servidor, protegido por papel e com expurgo | M |
| **B2** Retorno fraco ao arrastar | Arrastar um arquivo sobre a área | Não há estado `dragenter`/`dragover`, só `hover:` (`frontend/src/components/csv/CsvDropzone.tsx:67-78`). Depois de soltar, o cartão "Arquivo carregado" aparece (`:42-51`) | Estado `isDragging` com borda e texto "Solte para enviar", `aria-live` com nome, linhas e tamanho; erro explícito para tipo errado | P |
| **B3** Hierarquia estranha na validação | Etapa 2 → Validar | O aviso "Falta para validar" aparece depois do aceite (`frontend/src/pages/campaigns/new/validation/ValidationPanel.tsx:223-244`). Pendência, aceite e ação competem no mesmo bloco | Reordenar: (1) checklist do que falta, com links de foco, (2) resumo do que será validado, (3) aceite, (4) botão. Precisa de validação com o Victor, porque é UX e não defeito lógico | P |
| **B4** US$ → R$ | Etapa 1 e revisão | Rótulos e formatos USD (`CampaignFileStep.tsx:286`, `frontend/src/lib/format.ts:13-16`); preços e câmbio no `.env` (`backend/app/core/config.py:167-173`) | **Não trocar sem D9:** ler a moeda da WABA no Hub; guardar `currency` + valores Decimal; exibir na moeda do contrato, com a estimativa convertida mostrando taxa e data | M |
| **B5** Orçamento `5885` não digitado | Não reproduzido nesta auditoria (exige navegador) | Default vazio (`wizardReducer.ts:171`). Hipóteses: (a) **autofill do navegador**, porque o `<form>`/`<Input>` não tem `autoComplete="off"` (`CampaignFileStep.tsx:67-95, 265`); (b) **retomada de rascunho**, que sobrescreve com o valor do servidor (`campaignDetails.ts:160-171`). O "teto implícito" é coerente: front `\d{1,10}` (`campaignDetails.ts:10`) = back `max_digits=12, decimal_places=2` (`backend/app/schemas/campaigns.py:20`) = coluna `Numeric(12,2)`. Só não é explicado ao usuário | Reproduzir no E2E (com e sem retomada). Aplicar `autoComplete="off"` nos campos numéricos e mostrar a origem ("valor salvo no rascunho") | P |
| **B6** Relatório "no template fraco" | `/campanhas/:id` | Layout operacional, sem funil (placeholder `CampaignDetailPage.tsx:118-121`) | Painel aditivo (opção B) + funil (depende do B10/B11) | G (com o B10) |
| **B7** Upload só CSV | Etapa 1 | `accept=".csv,.txt,text/csv"` (`CsvDropzone.tsx:88`); sem lib de xlsx no front nem no back (`requirements*.txt`, `package.json`) | Ler `.xlsx` **no servidor** (openpyxl, células B/I/J/T como texto) e devolver a tabela normalizada para a prévia; o CSV continua | M |

---

## 9. Matriz MVP-01 a MVP-11 (bloco H)

| ID | Situação | Evidência | Esforço |
|---|---|---|---|
| MVP-01 Importar Excel com auto-mapeamento | **Não existe** | B7; sem `Protocolo` (bloco B) | M |
| MVP-02 Templates da campanha + sync | **Parcial** | Sync existe (`backend/app/api/routes/templates.py:63-96`, `d360.py:129-135`). Criar template via API não existe, mas a doc oferece `POST /v1/configs/templates` e o Hub tem UI | P (usar o Hub) / M (criar via API) |
| MVP-03 Visual de referência | **Não existe** | Bloco F | M |
| MVP-04 Conexão real | **Parcial** | Provedor d360 pronto; sandbox validado (S1.4). Falta HMAC/perfil, B10, domínio HTTPS, onboarding coexistência | M + dependências externas |
| MVP-05 Guardar todas as mensagens cruas | **Parcial** | Bruto em `webhook_events` (`whatsapp.py:98-119`); sem projeção em `messages` para entrada/echo; sem API de leitura | M |
| MVP-06 Histórico prévio | **Não existe** | Sem importador do Hub; formato **requer suporte** | M (após o formato) |
| MVP-07 Funil | **Não existe** | `run.py:77-78`, `CampaignDetailPage.tsx:118-121` | G (B10 + B11 + F05) |
| MVP-08 Dados crus para IA | **Não existe** | Nenhuma rota de conversa/mensagem/evento (`backend/app/api/router.py`) | M |
| MVP-09 Deploy VPS | **Não existe** | Sem Dockerfile nem compose de produção (bloco K) | M |
| MVP-10 O que a 360dialog entrega | **Feito nesta auditoria** | `360dialog-capacidades.md` | — |
| MVP-11 Exportar no modelo Excel | **Não existe** | `campaigns.py:371-455` exporta CSV próprio | M |

---

## 10. Moeda e custo (bloco I)

- **Onde está:**
  - Preços em USD no `Settings`: `price_marketing_usd=0.0625`, `price_utility_usd=0.0068`, `price_service_usd=0.0068`, sobretaxa de 7% e `usd_brl_rate=5.30` (`backend/app/core/config.py:167-173`, `backend/.env.example:89-95`).
  - Cálculo em `Decimal` com 6 casas (`backend/app/services/pricing.py:12-95`). As colunas são `Numeric(12,6)`/`Numeric(12,2)` (`campaign.py:79-80, 183`).
  - O front formata USD com fração de centavo (`frontend/src/lib/format.ts:13-21`).
- **Moeda real:**
  - A Meta suporta faturamento em **BRL desde 01/07/2026** para Sold-To Brasil, com migração das contas não BRL até 30/06/2027 (oficial Meta).
  - A 360dialog fatura mensagens em **EUR, USD, INR, "BRL upon request"** e a assinatura em EUR/USD (oficial 360dialog).
  - **A moeda desta WABA precisa ser lida no Hub** (Meta Business Settings → Messaging Currency). Não presumir.
- **Simulado × faturado:**
  - O custo estimado vem da tabela do `.env`.
  - O custo real (`cost_usd`) só seria preenchido pelo `pricing` dos webhooks, que não são processados. O "custo real" mostrado hoje é sempre vazio ou zero.
  - O Hub tem Insights por número, como estimativa (doc 360dialog).
- **Utility em janela aberta passou a ser cobrado em 01/10/2026** (Meta). O código cobra utility sempre (`pricing.py:49`), o que bate.
- **Teto implícito (B5):** os limites front/back/banco estão alinhados (seção 8). Falta mensagem ao usuário e a moeda no nome da coluna.
- **Proposta para a Fase 2:** coluna `currency` (ISO 4217) na campanha e no recipient; `price_table` versionada (região, categoria, data de vigência, fonte); câmbio só para exibição, com data. Sem renomear colunas existentes de forma destrutiva: adicionar e migrar.

---

## 11. Segurança e LGPD (bloco J)

| Item | Situação | Evidência |
|---|---|---|
| Segredos no repositório | Nenhum rastreado (`git ls-files` sem `.env`/chaves). `.env`, `.e2e/` e `dist/` estão no `.gitignore` | `.gitignore:14-20` |
| Segredos em log | Mascaramento por chave e por padrão (Bearer/Basic, URL com senha, `token=`) | `backend/app/core/logging.py:21-72` |
| **Telefone e nome em log** | Os eventos registram ids e hashes, não telefone. O mascaramento **não** cobre telefone em texto livre | `logging.py:27-42` |
| Autenticação | JWT (720 min) **no `localStorage`**, exposto a XSS | `frontend/src/auth/tokenStore.ts:3-12`, `config.py:100-101` |
| Papéis | admin / analyst / operator | `backend/app/api/deps.py:59-83` |
| **Quem pode exportar** | Qualquer usuário logado, operador incluído, sem audit log | `campaigns.py:372, 405` (`CurrentUser`) |
| **Mascaramento** | `report.csv` mascara (`campaigns.py:432`). **`export.csv` sai com telefone completo** (`campaigns.py:388-392`). `GET /contacts` devolve `phone_e164` completo a qualquer logado (`contacts.py:125-126`, `schemas/contacts.py:13`) | — |
| CPF | Não há coluna. **Se o usuário mapear CPF como atributo, ele vai para `contacts.attributes` JSONB** sem aviso (`campaign_recipients.py:408`, `contact.py:24-26`) | D6 |
| Retenção | **Nenhuma política** para `webhook_events` (PII crua), `messages` ou uploads. O sandbox já contém payload real com telefone e nome (registro S1.4) | `webhook_event.py:13-36` |
| Webhook | Fail-closed por perfil; Basic com `compare_digest`; corpo limitado a 1 MiB; headers por allowlist | `backend/app/webhooks/auth.py:24-92`, `whatsapp.py:132-176` |
| Material de reunião | `docs/pulso-contexto/` não está rastreado nem ignorado. Contém nomes dos participantes e a URL do admin de referência, sem senha. Decidir se vai para o Git | `git status` |

---

## 12. Prontidão para deploy (bloco K)

| Item do `05` | Situação |
|---|---|
| Dockerfiles (api, worker, frontend) | **Ausentes** |
| `docker-compose.prod.yml` + Caddy/TLS | **Ausentes**; o compose atual é Postgres de dev em `127.0.0.1` (`docker-compose.yml:1-36`) |
| Healthchecks | `GET /health` com o banco e o provedor (`backend/app/api/routes/health.py:27-48`); heartbeat do worker em `system_status` (`run.py:80-86`). Sem alerta externo |
| Migração no release | Manual (`make migrate`); sem etapa one-shot |
| Backup | Nenhum automatizado. Só o procedimento manual feito no UX-03B.0 (`pg_dump` do container) |
| Logs | structlog JSON e mascaramento; sem rotação nem coleta |
| Variáveis | Completas e validadas no boot (`config.py:83-178, 205-305`); `.env.example` comentado |
| Webhook HTTPS | Hoje ngrok (`Makefile:107`); falta domínio fixo |
| Falhas do worker | Recuperação de `sending` órfão (`scheduler.py:48-116`), SIGTERM devolve à fila, envio idempotente (regra 4). **Um worker só** (`run.py:7-8`) |

**Matriz de custos (sem compra; preços conferidos em 05/11/2026):**

| Opção | Configuração | Preço oficial conferido | Itens extras | Lacunas do checkout |
|---|---|---|---|---|
| **Magalu Cloud SE1** | BV 2 vCPU / 4 GB / 40 GB, SKU `BR4100000100GB1CC0040` | **R$ 0,141082/h = R$ 102,99 por 730 h, impostos incluídos** (tabela de 02/10/2026) | Object Storage R$ 0,10/GiB/mês (backup externo); tráfego de saída R$ 0,10/GiB; block storage R$ 0,58–0,89/GiB/mês | IP público e snapshot sem preço na página; disponibilidade da região |
| **Akamai/Linode SP** | Shared 4 GB | **Não confirmado nesta auditoria**: a página regional não exibiu valores; o `05` cita US$ 33,60/mês | Backups "por VM", sem valor na página | Impostos, câmbio, IOF do cartão, backup |
| **Vultr SP** | Regular 2 vCPU / 4 GB | **Não confirmado**: preço regional só no checkout (doc Vultr) | — | Tudo |
| Hetzner | — | Sem datacenter no Brasil (`05`) | — | Não atende à preferência por SP |

Estimativa de 12 meses na Magalu: ~R$ 1.236 da VM + ~R$ 12–60 de Object Storage para backups (10–50 GiB) + tráfego.
Valores de ordem de grandeza, a confirmar no checkout.

---

## 13. O que a 360dialog já entrega (bloco L)

Detalhado em `360dialog-capacidades.md`. Para o plano:
- **Não construir agora:**
  - Criação e edição de templates: Hub UI ou `POST /v1/configs/templates`.
  - Analytics de template (enviado, entregue, lido, clique de botão): `/marketing/template_analytics` e a página Template Analytics.
  - Uso e custo por número: Hub Insights.
  - Download do histórico da coexistência: Hub.
- **Avaliar antes de construir:**
  - O **Inbox** (Premium, US$ 119/mês contra US$ 59 do Regular): guarda chats e histórico, atribui conversas a pessoas, tem tags, API de leitura (`/api/v1/chats`, `/api/v1/messages` com `waba_payload` cru) e um **MCP para agente de IA**.
  - Isso pode cobrir boa parte do MVP-08 e da "fila por vendedor" da Fase 2.
  - Limites: 1,5 milhão de mensagens por Inbox; compatibilidade com coexistência, echoes e histórico **não documentada**.
- **Construir de qualquer forma:** o processador de eventos, o funil por campanha (a 360dialog não conhece a campanha do Pulso), o Excel e o painel.

---

## 14. Riscos

| Risco | Tipo | Impacto | Mitigação |
|---|---|---|---|
| HMAC obrigatório em produção, sem garantia de assinatura para cliente direto | Operação / segurança | Perda de 100% dos eventos (401), com retries da Meta por 7 dias | Confirmar com o suporte antes do go-live; teste controlado em produção com 1 evento; perfil alternativo aprovado por decisão |
| Processador de eventos ausente | Produto | Funil, opt-out por resposta, `unknown` sem reconciliação (regra 4), custo real | B10 é o primeiro item de backend do plano |
| Janela de 24 h do histórico (oficial Meta: "24 hours … otherwise they must be offboarded"; sync uma vez por onboarding) | Operação | Histórico perdido; reonboarding derruba dispositivos | Runbook `06`; suporte antes; importador e persistência prontos antes do T0 |
| Dispositivos vinculados desconectados no onboarding (oficial); Windows e WearOS não suportados | Operação da loja | Equipe sem WhatsApp Web; mensagens de dispositivos não suportados sem echo | Avisar a loja; testar no T0 |
| App precisa ser aberto a cada 13 dias (oficial) | Operação | Conta inativa | Rotina da loja |
| Throughput fixo de 20 mps na coexistência (oficial Meta) | Capacidade | Teto de ritmo | `RatePerSecond ≤ 80` (`schemas/campaigns.py:19`): limitar a 20 quando for coexistência |
| BSUID / usernames | Integração | Eventos sem `wa_id` | Coluna `user_id` no contato; casamento por `user_id` |
| Base Bodytech sem opt-in de marketing | LGPD / política | Bloqueio correto de 100% das linhas | D2; não afrouxar |
| PII crua sem retenção; exportações abertas a operador; JWT no `localStorage` | LGPD / segurança | Exposição | Política de retenção, papel de exportação, auditoria de download, avaliar cookie httpOnly |
| Local Storage da Meta **não suportado** em números COEX (oficial 360dialog) | LGPD | Mensagens em repouso fora do Brasil | Registrar no RIPD |
| Um worker só, sem deploy nem backup | Operação | Indisponibilidade e perda de dados | M5 |

---

## 15. Esforço por item (consolidado)

| Item | Esforço | Depende de |
|---|---|---|
| B10 processador de eventos (status, respostas, botão, opt-out, echo, custo real, reconciliação de `unknown`) | G | — |
| Perfil de autenticação de webhook em produção | P (código) + suporte | Resposta da 360dialog |
| Funil (API + aba) | M | B10 |
| API somente leitura de conversas/mensagens/eventos (MVP-08) | M | B10 (projeção) ou leitura de `webhook_events` |
| Importador de histórico do Hub | M | Formato confirmado pelo suporte |
| Excel: import com auto-mapeamento + `Protocolo` + fixture sintética | M | D6/D7 |
| Excel: export no modelo de 20 colunas | M | D6/D7, status do funil |
| B1 persistir upload | M | Política de retenção |
| B2, B3, B5 | P cada | — |
| Moeda (D9) | M | Moeda da WABA |
| Painel aditivo `/campanhas/:id/painel` | M (layout) + M (endpoints) | B10 para métricas além de "aceitas" |
| Deploy (Dockerfiles, compose de produção, Caddy, backup, monitor) | M | D4 |
| Segurança: export por papel + audit, máscara no `export.csv`, retenção | P–M | Decisão de papéis |

---

## 16. Perguntas (para o Victor; agrupadas)

**Contrato 360dialog (encaminhar ao suporte; texto pronto em `360dialog-capacidades.md` §6)**
1. A conta é **cliente direto** com plano Regular (US$ 59)? Há algum parceiro no meio?
2. Webhooks do número de **cliente direto** trazem `x-360dialog-signature`? Com qual segredo? Se não, qual autenticação além do Basic a 360dialog recomenda?
3. Qual a moeda da WABA (Messaging Currency no Hub)? Querem BRL?
4. O download do histórico pelo Hub: formato, período, mídia, prazo (as 24 h da Meta valem aqui?) e se é preciso acionar o suporte **antes** do onboarding.

**Decisões de produto**

5. D1: confirma a **rota aditiva** `/campanhas/:id/painel` (recomendada) em vez de redesenhar `/campanhas/:id`?
6. D2: para a base Bodytech, o que vale: utility estrito sobre o resultado do sorteio, coleta de opt-in de marketing nas próximas landings, ou só o plano B manual via `wa.me`?
7. D6/D7: CPF, CEP, sexo e idade **não** são importados; a exportação deixa essas colunas vazias com nota. Ok? As 20 colunas ficam na mesma ordem e as extras vão no fim?
8. "Responsável" é texto livre (vendedor sem login) ou deve ser usuário do Pulso?
9. KPI principal do painel: **entregues** (recomendado, depois do B10) ou aceitas enquanto o B10 não existe, com o rótulo explícito?
10. Vale avaliar o **Inbox 360dialog (Premium)** para o acesso do Felipe às conversas e para a futura fila por vendedor, em vez de construir tudo?

**Autorizações**

11. Rodar a suíte de integração (330 testes) em `disparador_test`, que é recriado a cada execução?
12. Reproduzir B5 no navegador do E2E (sem retomada e com retomada)?
