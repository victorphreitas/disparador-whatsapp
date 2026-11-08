# Pulso — Guia de integração 360dialog: sandbox e produção (v2)

| Campo | Valor |
|---|---|
| Versão | 2.0 (substitui, sem apagar, o PDF `Pulso_360dialog_Guia_Completo_Sandbox_Producao (1).pdf` de 01/11/2026) |
| Data | 06/11/2026 |
| Base de código | `main` em `4d5f874` + working tree com M1, M1b, M1b.1, M2 e M3 não commitados |
| Princípio | **O código é a fonte da verdade.** Onde este guia e o código divergirem, vale o código, e o guia deve ser corrigido. |
| Documentos irmãos | `CHECKLIST_GO_LIVE_360DIALOG.md` (requisitos de go-live) e `RELATORIO_REVISAO_GUIA_360DIALOG.md` (o que mudou em relação ao PDF e por quê) |

## Legenda de status

Toda afirmação relevante recebe um dos rótulos abaixo.

| Rótulo | Significado |
|---|---|
| **IMPLEMENTADO E TESTADO** | Existe no código e tem teste automatizado verde |
| **IMPLEMENTADO PARCIALMENTE** | Existe, mas falta uma parte relevante, que está descrita |
| **DOCUMENTADO, MAS NÃO IMPLEMENTADO** | Previsto no plano ou neste guia, sem código |
| **DEPENDENTE DE CONFIGURAÇÃO** | O código existe; o comportamento depende do `.env` |
| **DEPENDENTE DA 360DIALOG** | Requer ação, resposta ou comprovação da 360dialog |
| **DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE** | Requer decisão da Cluster ou do controlador dos dados |
| **BLOQUEADO PARA PRODUÇÃO** | Impede o primeiro envio real enquanto não for resolvido |
| **NÃO VERIFICADO** | Não foi possível comprovar, nem no código nem em fonte oficial |

---

## Parte A — Contexto e arquitetura

### A.1 O que o Pulso faz com a 360dialog

O Pulso dispara campanhas de template de WhatsApp personalizadas por contato. Ele recebe os webhooks de status e de mensagens e mede o funil: aceitas → entregues → respostas → interesse. Toda chamada HTTP ao WhatsApp passa por `backend/app/providers/` (regra 3 do `CLAUDE.md`).

O provedor ativo vem de `WA_PROVIDER`, com três opções: `mock`, `meta` ou `d360`. Ver `app/providers/factory.py` e o teste `tests/unit/providers/test_factory.py`.

### A.2 Componentes e fluxo

```
Operador ──(UI React)──► API FastAPI ──► Postgres ◄── Worker (python -m app.workers.run)
                                         ▲   │          ├─ agendador
360dialog ──POST /webhooks/whatsapp──────┘   │          ├─ envio  ──► app/providers/d360.py ──► 360dialog
  (autentica → grava evento + bytes →        │          ├─ processador de eventos (EVENT_PROCESSOR_ENABLED)
   commit → 200)                             │          └─ heartbeat por worker
                                             └── GET /system/status, GET /campaigns/{id}/funnel
```

| Componente | Onde no código | Status |
|---|---|---|
| Fila de envio = `campaign_recipients` (`FOR UPDATE SKIP LOCKED`) | `app/workers/sender.py` | IMPLEMENTADO E TESTADO (`tests/integration/test_worker.py`) |
| Ritmo global por número no Postgres (`send_rate_slots`) e cerca `WA_RATE_MAX_START_LAG_MS` | `app/workers/sender.py` (`_gate`), `app/providers/permits.py`, migration `b4e8f1c2d9a7` | IMPLEMENTADO E TESTADO (`tests/integration/test_throughput.py`, `tests/unit/test_rate_limit.py`) |
| Receptor de webhook | `app/webhooks/whatsapp.py`, `app/webhooks/auth.py`, `app/webhooks/channel.py` | IMPLEMENTADO E TESTADO (`tests/integration/test_webhook_receiver.py`, `tests/unit/test_webhook_auth.py`, `tests/unit/test_webhook_direct.py`) |
| Bytes crus do webhook (`webhook_raw_bodies`, D11) | migration `a7d3c9e2f184` | IMPLEMENTADO E TESTADO. Atenção: o `CLAUDE.md` ainda diz "sem preservar os bytes originais", o que está desatualizado |
| Processador de eventos (status, mensagens, opt-out, 131026/131049/131050, quarentena, BSUID) | `app/webhooks/processor.py`, `app/webhooks/parser.py` | IMPLEMENTADO E TESTADO (`tests/integration/test_event_processor.py`, `tests/unit/test_webhook_parser.py`). DEPENDENTE DE CONFIGURAÇÃO: `EVENT_PROCESSOR_ENABLED=false` por padrão |
| Funil `GET /campaigns/{id}/funnel` | `app/services/funnel.py` | IMPLEMENTADO E TESTADO (`tests/integration/test_funnel.py`) |
| Estado global `GET /system/status` | `app/services/system_status.py` | IMPLEMENTADO E TESTADO (`tests/integration/test_system_status.py`) |
| Inbox (B12/F05 do plano v1.2), API de dados e camada de leitura (M4), Excel (M5), painel (M6), produção e retenção (M7), importador de histórico (M8), onboarding (M9) | `docs/PROMPTS_CLAUDE_CODE_v1.2.md` (B12, F05) e `PLANO_TRANSFORMACAO.md` (M4 a M9) | DOCUMENTADO, MAS NÃO IMPLEMENTADO (`app/workers/retention.py`, `history_import.py`, `docker-compose.prod.yml` e Dockerfiles não existem) |

### A.3 Endpoints da 360dialog usados pelo código

| Uso | Sandbox | Produção | Onde | Status |
|---|---|---|---|---|
| Host | `https://waba-sandbox.360dialog.io` | `https://waba-v2.360dialog.io` | `D360_SANDBOX_HOST` / `D360_PRODUCTION_HOST` em `app/core/config.py`. O boot recusa qualquer outro host | IMPLEMENTADO E TESTADO (`tests/unit/test_config.py`) |
| Envio | `/v1/messages` | `/messages` | `D360_MESSAGES_PATH` | DEPENDENTE DE CONFIGURAÇÃO |
| Marketing sem sobretaxa | — (desligado pelo código no sandbox) | `/marketing_messages` com `product_policy=STRICT` | `D360Provider.send_template` e `_use_marketing_messages` em `app/providers/d360.py` | IMPLEMENTADO E TESTADO (`tests/unit/providers/test_d360.py`) |
| Fallback `/messages` (+7%) | — | só códigos de `D360_MM_FALLBACK_ERROR_CODES`, nunca para HTTP 401/403/429 nem para códigos de `ERROR_TABLE`; sem vaga no limitador vira `RATE_DEFERRED` | `app/providers/d360.py` | IMPLEMENTADO E TESTADO. Inerte enquanto a lista de códigos estiver vazia, que é o padrão |
| Templates | lista estática `D360_SANDBOX_TEMPLATES` | `GET /v1/configs/templates` | `app/providers/d360.py`, `app/providers/d360_sandbox_templates.py` | IMPLEMENTADO E TESTADO |
| Cadastro de webhook | `POST /v1/configs/webhook` com `headers.Authorization` Basic | **manual** (Hub ou API), fora do Pulso | `scripts/register_webhook.py` recusa produção | IMPLEMENTADO E TESTADO para o sandbox (`tests/unit/test_register_webhook.py`) |
| Autenticação | cabeçalho `D360-API-KEY` | idem | `app/providers/d360.py` | IMPLEMENTADO E TESTADO |

### A.4 Perfis de autenticação do webhook

O perfil é derivado da configuração e não pode ser escolhido diretamente: `Settings.webhook_auth_profile` em `app/core/config.py`. Em qualquer configuração inválida, o boot falha fechado (`_validate_d360_webhook`).

| Perfil | Quando | O que o receptor exige | Status |
|---|---|---|---|
| `mock` | `WA_PROVIDER=mock` fora de produção | cabeçalho `X-Mock-Token` | IMPLEMENTADO E TESTADO |
| `d360_sandbox` | host do sandbox | Basic (`WEBHOOK_BASIC_USER`/`WEBHOOK_BASIC_PASS`, senha com 32+ caracteres) | IMPLEMENTADO E TESTADO. Comprovado no sandbox real em S1.4: o evento chegou com `Authorization` e **sem** `x-360dialog-signature` |
| `d360_production` (parceiro) | `waba-v2` + `D360_CLIENT_TYPE=partner` | Basic **e** HMAC-SHA256 hex em `x-360dialog-signature` com `D360_WEBHOOK_SIGNING_SECRET` | IMPLEMENTADO E TESTADO no código; o comportamento real é DEPENDENTE DA 360DIALOG (ver D.6) |
| `d360_production_direct` | `waba-v2` + `D360_CLIENT_TYPE=direct` | Basic + vínculo do canal (`entry.id` = `D360_WABA_ID`, `metadata.phone_number_id` = `D360_PHONE_NUMBER_ID`); divergência vai para quarentena | IMPLEMENTADO E TESTADO (`tests/unit/test_webhook_direct.py`). BLOQUEADO PARA PRODUÇÃO até a D10: só sobe com `D360_DIRECT_WEBHOOK_CONFIRMED=true` |
| `disabled` | `mock` com `APP_ENV=production`, entre outros | recusa tudo | IMPLEMENTADO E TESTADO |

Respostas do receptor (`app/webhooks/whatsapp.py`):

| Resposta | Quando |
|---|---|
| 200 | Só depois do commit do evento e dos bytes crus |
| 401 | Credencial ausente ou inválida |
| 413 | Corpo acima de `WEBHOOK_MAX_BODY_BYTES` |
| 503 | Falha ao gravar; a 360dialog/Meta reenvia |

---

## Parte B — Pré-requisitos

| # | Pré-requisito | Status |
|---|---|---|
| B1 | Python 3.12 e venv em `backend/.venv` (`make venv`) | DEPENDENTE DE CONFIGURAÇÃO |
| B2 | Postgres 16 via `make db-up`, só para dev. Nesta máquina a porta local é 5433, porque a 5432 está ocupada; o `.env.example` mantém 5432 | DEPENDENTE DE CONFIGURAÇÃO |
| B3 | Banco no head das migrations `b4e8f1c2d9a7` (8 migrations). **Hoje nenhum banco protegido está no head**: `disparador` está em `c72b3f1e9a40`; `disparador_sandbox`, `disparador_e2e_tmp` e `disparador_test` estão em `f2c9b6d1e5a3`. Migrar exige autorização | BLOQUEADO PARA PRODUÇÃO |
| B4 | `make test` e `make lint` verdes (regra 9) | IMPLEMENTADO E TESTADO (ver relatório, seção 7) |
| B5 | Túnel HTTPS para o webhook (`make ngrok`, porta 8000; a API de sandbox desta máquina usa 8001). A 360dialog exige HTTPS com certificado válido, domínio sem `_` e sem porta explícita, e resposta 200 em até 5 s | DEPENDENTE DE CONFIGURAÇÃO |
| B6 | Para produção: conta 360dialog, canal no Hub, número definido e plano contratado | DEPENDENTE DA 360DIALOG / DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE |
| B7 | Quem é o titular do número, e se a Cluster é a remetente (perguntas abertas no PDF original) | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE |
| B8 | Base de contatos com opt-in comprovado (seção 13.5 do plano v1.2) | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE |

---

## Parte C — Local com o provedor simulado (mock)

Não há rede nem custo, e nenhuma mensagem sai.

1. `make db-up`, `make venv` e `make migrate`. Isso usa o `DATABASE_URL` do seu `.env` de dev; confirme antes que **não** é um banco protegido.
2. `make admin`, com `ADMIN_EMAIL`, `ADMIN_PASSWORD` e `ADMIN_NAME` no `.env`.
3. Para validação manual no navegador, use **só** o ambiente descartável:
   - `make e2e-up`: API na 8002 e Vite na 5174, banco descartável.
   - `make e2e-up-webhooks`: o mesmo, com webhooks simulados e processador ligado.
   - `make e2e-worker`, e depois `make e2e-down`.
   - `backend/scripts/e2e_stack.sh` confere o banco efetivo antes de subir (`tests/unit/test_e2e_stack.py`).
4. Testes: `make test` cria e apaga um banco temporário; `make test-unit` não usa banco.
5. Variáveis do mock que existem em `.env.example`:
   - `MOCK_EMIT_WEBHOOKS`, `MOCK_WEBHOOK_TARGET`, `MOCK_WEBHOOK_DELAY_SECONDS`;
   - `MOCK_DELIVERY_RATE`, `MOCK_READ_RATE`, `MOCK_REPLY_RATE`.

**Critério de aprovação:** uma campanha do mock chega a "concluída". O funil mostra o selo "Simulação" (`FunnelTab.tsx`, campo `simulated`), e `GET /system/status` mostra o worker `active`.

Status: **IMPLEMENTADO E TESTADO.**

---

## Parte D — Sandbox da 360dialog

### D.1 O que o sandbox é

Fonte oficial: <https://docs.360dialog.com/docs/waba-messaging/sandbox>, consultada em 06/11/2026.

| Fato oficial | Implicação no Pulso | Status |
|---|---|---|
| Host `https://waba-sandbox.360dialog.io`, envio `POST /v1/messages` | `D360_BASE_URL` e `D360_MESSAGES_PATH` do `.env.example` | IMPLEMENTADO E TESTADO |
| A chave vem enviando `START` para +55 11 4673-3492 (`https://wa.me/551146733492?text=START`) | Passo manual de quem opera | DEPENDENTE DA 360DIALOG |
| **Máximo de 25 mensagens por conta.** Toda requisição que chega à API de mensagens conta, mesmo se recusada. Depois disso, HTTP 429 | `_apply_sandbox_semantics`: 429 → `ACCOUNT_FATAL` ("cota de 25 esgotada"); 403 → `RECIPIENT_FATAL` ("destinatário diferente") | IMPLEMENTADO E TESTADO. Cota já usada: 1 (`POST /v1/configs/webhook` em 02/11/2026, S1.3). Se o cadastro de webhook conta na mesma cota é **NÃO VERIFICADO** |
| Não é possível criar templates. Só existem `disclaimer`, `first_welcome_messsage` (com três "s", grafia oficial) e `interactive_template_sandbox`. A própria 360dialog diz que esse inventário ainda precisa ser confirmado | Lista estática em `app/providers/d360_sandbox_templates.py` | IMPLEMENTADO E TESTADO. Envio de template no sandbox: **NÃO VERIFICADO** (nunca executado) |
| Webhook por `POST /v1/configs/webhook` com `url`; não HTTPS → HTTP 400 `url must be HTTPS` | `make register-webhook` (só com `ARGS=--confirm`) | IMPLEMENTADO E TESTADO; já executado uma vez com HTTP 200 |
| O sandbox envia status `sent`/`delivered`/`read` com `recipient_id`, ou `recipient_user_id` em contas BSUID | O parser lê `recipient_user_id` (`app/webhooks/parser.py:222`) | Parser IMPLEMENTADO E TESTADO. Status reais do sandbox: **NÃO VERIFICADO** |
| **Novo, ausente no PDF original:** se o número não estiver compartilhado, a chave chega em até 5 min junto com um **BSUID, que deve ser usado em `recipient`** | `scripts/send_test.py --recipient` suporta. **O sender de campanha só usa `to`** | IMPLEMENTADO PARCIALMENTE (ver D.4) |
| A página não menciona assinatura | O perfil `d360_sandbox` exige só Basic; S1.4 confirmou que não há assinatura | IMPLEMENTADO E TESTADO |

### D.2 Configuração do `.env` do sandbox

Existe `backend/.env.sandbox` (modo 0600, ignorado pelo git). Não copie valores dele para documentos. O formato abaixo usa **somente variáveis que existem** em `Settings`:

```dotenv
APP_ENV=development
WA_PROVIDER=d360
D360_BASE_URL=https://waba-sandbox.360dialog.io
D360_MESSAGES_PATH=/v1/messages
D360_API_KEY=<chave recebida no WhatsApp>          # nunca em git, nunca em log
D360_USE_MARKETING_MESSAGES_API=true               # inofensivo: o código não usa /marketing_messages no sandbox
D360_MM_FALLBACK_TO_MESSAGES=true
D360_MM_FALLBACK_ERROR_CODES=                      # vazio = nunca há fallback
WEBHOOK_PUBLIC_URL=https://<túnel>/webhooks/whatsapp
WEBHOOK_BASIC_USER=<usuário sem ":">
WEBHOOK_BASIC_PASS=<32+ caracteres, sem começar por "gere-">
DATABASE_URL=postgresql+asyncpg://...@localhost:5433/disparador_sandbox
EVENT_PROCESSOR_ENABLED=false                      # ligar só ao validar o processamento
```

Comando usado para carregar: `.venv/bin/dotenv -f .env.sandbox run -- <comando>`. Porta da API do sandbox nesta máquina: 8001.

### D.3 Roteiro do sandbox (cada passo precisa de autorização explícita)

| Passo | Ação | Critério de aprovação | Cota |
|---|---|---|---|
| D3.0 | **Pré-condição:** um banco no head `b4e8f1c2d9a7`. O `disparador_sandbox` está em `f2c9b6d1e5a3` e não tem `send_rate_slots`, `webhook_raw_bodies` nem as tabelas de eventos. **Alternativa recomendada (revisão 1):** banco temporário isolado, sem migrar o protegido. O roteiro completo, que substitui esta tabela, está em `PLANO_SANDBOX_CONTROLADO.md` | `alembic current` = head no banco do teste | 0 |
| D3.1 | Subir a API do sandbox (8001) com o túnel; o webhook já está cadastrado (S1.3) | Boot sem erro; `GET /system/status` responde | 0 |
| D3.2 | Mandar uma mensagem do telefone de teste para o número do sandbox | Evento gravado com 200; nenhum 401 nos logs | 0 |
| D3.3 | `make send-test ARGS="--to <número> --template disclaimer --lang en"`, ou `--recipient <BSUID>` se a chave veio com BSUID | Resposta com `wamid`; `sent` e `delivered` chegam ao webhook | 1 |
| D3.4 | Ligar `EVENT_PROCESSOR_ENABLED=true` e processar os eventos | `webhook_events` processados, nenhum em quarentena, status avançado | 0 |
| D3.5 | Campanha de 1 contato (o próprio telefone de teste), **só se ele foi aceito com `to`** | Campanha concluída; funil com 1 aceita e 1 entregue | 1 |

Orçamento: usar no máximo 5 a 6 das 24 requisições restantes, deixando margem para erro. O sandbox só entrega ao número que fez o START (ou ao BSUID entregue com a chave). O número fictício 5521987654101 serve só para exemplos em documentação e testes automatizados, nunca para um envio real.

### D.4 Limitação conhecida: BSUID no envio de campanha

- `SendTemplateRequest` aceita `to` e/ou `recipient`, com o padrão `^[A-Z]{2}\.[A-Za-z0-9]{1,128}$` (`app/providers/types.py`).
- O sender de campanha monta só `to=contact.phone_e164` (`app/workers/sender.py`).
- O recebimento já casa contato por `contacts.wa_user_id`.
- Consequência: no sandbox, uma chave emitida com BSUID permite testar o envio só por `send_test.py --recipient`, não por campanha.
- Em produção, a 360dialog diz que o envio por BSUID chegou no início de julho de 2026 e que `to` tem precedência quando os dois vêm juntos (<https://docs.360dialog.com/docs/resources/phone-numbers/usernames-and-bsuid.md>).
- Status: **IMPLEMENTADO PARCIALMENTE.** Correção proposta, não implementada: o sender envia `recipient=wa_user_id` quando o contato não tem telefone válido.

### D.5 O que o sandbox NÃO prova

- `/marketing_messages`, o fallback e a sobretaxa de 7%: o código desliga MM no sandbox.
- Assinatura HMAC, vínculo de canal do perfil direto e coexistência.
- `pricing` real nos webhooks, limite de 24h real e ritmo de 19 msg/s.
- Templates próprios e erros 131049/131050/131026 reais.

Tudo isso só é provado na homologação de produção (Parte F).

### D.6 Assinatura `x-360dialog-signature`: o que é oficial

Fonte: <https://docs.360dialog.com/partner/onboarding/webhook-events-and-setup/signature-validation>, consultada em 06/11/2026.

- A assinatura é HMAC-SHA256 do corpo com o *platform secret* do **Partner Hub**, enviada em `x-360dialog-signature`.
- O exemplo oficial usa hex. A página diz que o cabeçalho está presente "for messaging-related webhook events".
- A documentação **não diz** se clientes diretos recebem a assinatura. A página de webhooks para clientes (<https://docs.360dialog.com/docs/waba-messaging/webhook>) cita só Basic.
- Conclusão: o perfil `d360_production` (parceiro) segue a documentação do parceiro.
- O perfil direto **não** depende de HMAC, por desenho (D10).
- Qual dos dois perfis vale para a conta da Cluster é **DEPENDENTE DA 360DIALOG** e da decisão de contratação.

---

## Parte E — Preparação de produção

### E.1 Decisões que precedem qualquer passo técnico

| ID | Decisão | Status |
|---|---|---|
| E1.1 | Tipo de conta: **cliente direto** da 360dialog ou via **parceiro**. Define o perfil do webhook, quem gera a chave e se há download de histórico no Hub | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE + DEPENDENTE DA 360DIALOG |
| E1.2 | Número: novo (Cloud API pura, até 80 msg/s na Meta) ou **coexistência** com o app WhatsApp Business (fixo em **20 msg/s**) | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE |
| E1.3 | Titular do número e remetente (Cluster?) | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE |
| E1.4 | Plano 360dialog: Regular US$ 59 / Premium US$ 119 / Higher Throughput US$ 299 por mês; assinatura só em EUR ou USD | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE |
| E1.5 | Moeda do custo real (D9): a 360dialog cobra mensagens em EUR, USD ou INR; a Meta tem BRL desde 01/07/2026, mas o BRL via 360dialog é **NÃO VERIFICADO** | DEPENDENTE DA 360DIALOG |
| E1.6 | Retenção dos webhooks crus e das mensagens (D19) | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE |
| E1.7 | Hospedagem: VPS em São Paulo, backup e TLS (`docs/pulso-contexto/05_DEPLOY_DOCKER_VPS.md`, M7) | DOCUMENTADO, MAS NÃO IMPLEMENTADO |

### E.2 Passos no Hub da 360dialog (manuais, fora do código)

| Passo | Fato oficial | Fonte | Status |
|---|---|---|---|
| Criar o canal e escolher o plano | Planos e preços acima | <https://docs.360dialog.com/docs/get-started/pricing.md> | DEPENDENTE DA 360DIALOG |
| Coexistência (se escolhida) | QR code no app Business **atualizado**, num celular com câmera. Sincronização de histórico e contatos é opcional. Números da UE exigem conta do Facebook. Ver detalhes em E.4 | <https://docs.360dialog.com/docs/hub/embedded-signup/coexistence-onboarding.md> | DEPENDENTE DA 360DIALOG |
| Gerar a chave da API | Hub → canal → API Settings → "Generate new API Key", confirmando com `GENERATE`. **Gerar uma nova revoga todas as anteriores**, e a chave aparece **uma única vez**. Com Partner Access ativo, aparece "Managed by partner" e quem gera é o parceiro | <https://docs.360dialog.com/docs/hub/api-key.md> | DEPENDENTE DA 360DIALOG |
| Cadastrar o webhook | No Hub ou pela API. Nível do número (recomendado, prevalece) ou da WABA (`POST /waba_webhook`, com `override_all`). Corpo `url` + `headers` (ex.: `Authorization: Basic ...`). HTTPS válido, 200 em até 5 s; falhas são reenviadas por até 7 dias com backoff | <https://docs.360dialog.com/docs/waba-messaging/webhook>, <https://docs.360dialog.com/docs/messaging-api/api-reference/webhooks> | DEPENDENTE DA 360DIALOG. O Pulso **não tem** script de produção; `register_webhook.py` recusa produção de propósito |
| Aceitar os termos do Marketing Messages API | Feito por um administrador do portfólio Meta; vale para todas as WABAs do portfólio | <https://docs.360dialog.com/docs/resources/marketing-messages/onboarding-and-sending-messages.md> | DEPENDENTE DA 360DIALOG + DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE |
| Templates de marketing aprovados pela Meta | Criados no Hub/WABA; o Pulso só lê | `GET /v1/configs/templates` | DEPENDENTE DA 360DIALOG |

### E.3 `.env` de produção (forma, sem valores)

Todas as variáveis abaixo existem em `app/core/config.py`. O que **não existe** está marcado como PROPOSTA e **não deve** ser posto no `.env`, porque o código não lê.

```dotenv
APP_ENV=production
JWT_SECRET=<32+ caracteres>                         # o boot exige em produção
WA_PROVIDER=d360
D360_BASE_URL=https://waba-v2.360dialog.io
D360_MESSAGES_PATH=/messages
D360_API_KEY=<chave do Hub>
D360_USE_MARKETING_MESSAGES_API=true                # marketing por /marketing_messages, product_policy=STRICT
D360_MM_FALLBACK_TO_MESSAGES=true
D360_MM_FALLBACK_ERROR_CODES=                       # vazio = nunca paga +7%; preencher só com código comprovado
D360_CLIENT_TYPE=partner|direct                     # decisão E1.1
# parceiro:
D360_WEBHOOK_SIGNING_SECRET=<platform secret>       # obrigatório com partner em waba-v2
# direto:
D360_PHONE_NUMBER_ID=<numérico>
D360_WABA_ID=<numérico>
D360_DIRECT_WEBHOOK_CONFIRMED=false                 # só true depois da D10 confirmada por escrito
WEBHOOK_PUBLIC_URL=https://<domínio>/webhooks/whatsapp
WEBHOOK_BASIC_USER=<sem ":">
WEBHOOK_BASIC_PASS=<32+ caracteres>
WEBHOOK_MAX_BODY_BYTES=<padrão do .env.example>
WEBHOOK_RAW_RETENTION_DAYS=30                       # D19 pendente; bytes vencidos são apagados pelo processador (purge_raw_bodies)
UNDELIVERABLE_BLOCK_DAYS=30
EVENT_PROCESSOR_ENABLED=true                        # sem ele, status e respostas não são processados
WA_COEXISTENCE=true                                 # true = teto de 20 msg/s (boot e API recusam acima)
WA_NUMBER_RATE_LIMIT=19
WA_RATE_MAX_START_LAG_MS=25
MESSAGING_LIMIT_24H=250                             # ajustar à faixa REAL da conta, nunca acima
PRICE_MARKETING_USD=...  PRICE_UTILITY_USD=...  PRICE_SERVICE_USD=...  USD_BRL_RATE=...
D360_MARKETING_SURCHARGE_PCT=7
# PROPOSTA (não existe no código): WA_REAL_SEND_ENABLED=false  — trava global de envio real
```

Validações de boot que já protegem esta configuração (`_validate_d360_webhook` em `app/core/config.py`, testadas em `tests/unit/test_config.py`):

- host fora da lista é recusado;
- produção com host de sandbox é recusada;
- usuário Basic com `:` é recusado;
- senha curta ou de exemplo é recusada;
- `partner` sem segredo é recusado;
- `direct` sem IDs numéricos, com segredo HMAC preenchido ou sem a confirmação é recusado.

Status: **IMPLEMENTADO E TESTADO.**

### E.4 Coexistência: fatos oficiais e impacto

| Fato | Fonte (consultada em 06/11/2026) | Impacto no Pulso | Status |
|---|---|---|---|
| Ritmo **fixo de 20 msg/s** | <https://developers.facebook.com/docs/whatsapp/throughput> e a página de coexistência da Meta | `WA_COEXISTENCE=true` + `COEXISTENCE_MAX_RATE=20`; padrão 19 | IMPLEMENTADO E TESTADO |
| Histórico dos últimos **6 meses** (180 dias), em três fases; **24 h** para sincronizar depois do onboarding, senão é preciso sair e refazer | <https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-business-app-users> | Webhook `history` (contas de parceiro) já é gravado só como arquivo (`apply_history` em `app/services/inbound.py`, D17). O **download do Hub** (cliente direto) exige o importador do M8, que não existe | IMPLEMENTADO PARCIALMENTE |
| Webhooks `history`, `smb_message_echoes` e `smb_app_state_sync` | idem | `PHONE_NUMBER_FIELDS` em `app/webhooks/channel.py` e o parser | IMPLEMENTADO E TESTADO (recepção) |
| Cliente direto **não** recebe histórico por webhook de parceiro: baixa no Hub. Clientes de parceiro não têm esse download | <https://docs.360dialog.com/docs/hub/embedded-signup/coexistence-onboarding.md> | Formato do arquivo baixado desconhecido (D8) | DEPENDENTE DA 360DIALOG |
| Abrir o app pelo menos a cada 13 dias (360dialog). A Meta desconecta depois de ~14 dias com o aparelho principal inativo. Não desinstalar o app | <https://docs.360dialog.com/docs/resources/phone-numbers/coexistence.md> e a página da Meta | Rotina operacional; o Pulso não monitora isso | DOCUMENTADO, MAS NÃO IMPLEMENTADO (alerta proposto) |
| Grupos não sincronizam; "ver uma vez", mensagens temporárias, localização ao vivo e listas de transmissão ficam desativadas | página da Meta | Avisar a Cluster antes do onboarding | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE |
| Mensagens de companions não suportados (Windows, WearOS) não geram webhook | página da 360dialog | Inbox pode ficar incompleta | DEPENDENTE DA 360DIALOG |

### E.5 Regras da Meta que o código aplica

Fonte dos códigos: <https://developers.facebook.com/docs/whatsapp/cloud-api/support/error-codes>, consultada em 06/11/2026. O mapeamento fica em `app/providers/errors.py` (`ERROR_TABLE`), testado em `tests/unit/providers/test_errors.py`.

| Código | Orientação da Meta | Comportamento do Pulso | Status |
|---|---|---|---|
| 130429 | Limite de throughput; tentar depois | `RETRYABLE` com backoff; contador global `rate_limit_hits:<número>` com alerta em 3 ocorrências em 5 min | IMPLEMENTADO E TESTADO |
| 131056 | Muitas mensagens para o mesmo destinatário; esperar | `RETRYABLE`, backoff ×4 | IMPLEMENTADO E TESTADO |
| 131049 | Esperar **pelo menos 24 h** antes de reenviar | `DEFER_24H`, uma única vez | IMPLEMENTADO E TESTADO |
| 131050 | Usuário parou de receber marketing; **não tentar de novo** | Supressão `marketing_opt_out`, com evidência e auditoria | IMPLEMENTADO E TESTADO |
| 131026 | Não entregável (sem WhatsApp, termos, app antigo) | `BLOCK_DELIVERY` por `UNDELIVERABLE_BLOCK_DAYS`, sem supressão e sem mexer em consentimento | IMPLEMENTADO E TESTADO |
| 131047 | Janela de 24 h fechada; usar template | `RECIPIENT_FATAL` | IMPLEMENTADO E TESTADO |
| 132000/132001/132012/132015/132016 | Problema do template | `TEMPLATE_FATAL`; contador global `template_fatal:<campanha>` pausa a campanha | IMPLEMENTADO E TESTADO |
| 131042 | Pagamento | `ACCOUNT_FATAL` | IMPLEMENTADO E TESTADO |
| 131062 | (360dialog) BSUID não suportado, ex.: autenticação | `RECIPIENT_FATAL` | IMPLEMENTADO E TESTADO |
| 368 | Conta restrita por política | **Não mapeado** em `ERROR_TABLE`; cai na regra genérica | NÃO VERIFICADO (comportamento genérico não auditado neste ciclo) |

Limite de contatos únicos (<https://docs.360dialog.com/docs/resources/wabas/messaging-limits.md>):

- Começa em 250 por 24 h e vale para o **portfólio**, somando todos os números.
- Sobe para 2.000 com verificação da empresa ou com 2.000 entregas fora da janela em 30 dias. Acima disso o aumento é automático (10 mil, 100 mil, ilimitado).
- Não se pede aumento manualmente.
- No Pulso: `MESSAGING_LIMIT_24H` é **manual** e deve acompanhar a faixa real. O código não lê a faixa da Meta.

Status: DEPENDENTE DE CONFIGURAÇÃO.

### E.6 Preço (custo estimado × real)

Fontes:

- Meta: <https://developers.facebook.com/docs/whatsapp/pricing> (cobrança por mensagem entregue desde 01/07/2025);
- 360dialog: <https://docs.360dialog.com/docs/get-started/pricing.md>.

| Fato | Impacto | Status |
|---|---|---|
| A tabela vigente vale desde **01/10/2026**; a Meta só muda preço no início de trimestre | Revisar `PRICE_*_USD` no `.env` a cada trimestre | DEPENDENTE DE CONFIGURAÇÃO |
| Utility **dentro** da janela de atendimento é cobrado, salvo em Free Entry Point Window. A Meta data a mudança: grátis de 01/07/2025 até 01/10/2026, quando `pricing.type` passou de `free_customer_service` para `regular`. A 360dialog confirma a cobrança, mas **sem data** (ver relatório, seção 13.1) | `price_for` já cobra `PRICE_UTILITY_USD` em todo utility entregue, dentro ou fora da janela; não modela a FEP, o que superestima, e é conservador | IMPLEMENTADO E TESTADO (regra atual). A data da mudança na fatura da 360dialog é NÃO VERIFICADO |
| 1.000 mensagens de serviço grátis por número por mês | `FREE_SERVICE_MESSAGES_PER_MONTH` | DEPENDENTE DE CONFIGURAÇÃO |
| Marketing por `/messages` custa +7%; por MM API, sem sobretaxa | `D360_MARKETING_SURCHARGE_PCT=7` | IMPLEMENTADO E TESTADO |
| Custo real = soma do `pricing` dos webhooks | O funil devolve `actual: null` (`pending_d9`) e a UI mostra "Indisponível" | IMPLEMENTADO E TESTADO (nunca mostra estimado como real); custo real DOCUMENTADO, MAS NÃO IMPLEMENTADO |

---

## Parte F — Homologação e primeiro envio real (10 etapas)

**Regra geral:**

- Cada etapa precisa de **autorização explícita**, registrada com data e responsável.
- Só se avança se **todos** os critérios da etapa passarem. Qualquer reprovação para a sequência e volta à Parte G.
- Etapas 1 a 5 não enviam nada a clientes. Etapas 6 a 8 enviam só a números internos com consentimento. Etapas 9 e 10 enviam a clientes.

| Etapa | Ação | Aprovado se | Reprovado se |
|---|---|---|---|
| **1. Portão de código** | `make test`, `make lint`, `make fe-test`; commit da versão homologada | Tudo verde; o hash do commit fica registrado | Qualquer falha, ou working tree sujo na versão implantada |
| **2. Banco e backup** | Criar o banco de produção, `make migrate` até `b4e8f1c2d9a7` e testar restauração de um `pg_dump` | `alembic current` = head; restauração testada num banco descartável | Migração incompleta ou backup não restaurável |
| **3. Boot fail-closed** | Subir a API e **um** worker com o `.env` de produção, com `EVENT_PROCESSOR_ENABLED=false` e **sem campanhas** | A API sobe; o perfil derivado é o esperado (`d360_production` ou `d360_production_direct`, conferido em `webhook_events.auth_profile` na etapa 5); `GET /system/status` mostra o worker `active` e `rate_config_consistent=true` | Boot recusado (corrigir a config, nunca afrouxar a validação) ou perfil inesperado |
| **4. Leitura de templates** | Abrir a tela de templates (chama `GET /v1/configs/templates`) | Os templates aprovados aparecem com nome, idioma e categoria corretos | 401/403 (chave), lista vazia ou template esperado ausente |
| **5. Webhook de entrada** | Cadastrar o webhook (manual, Hub/API) e mandar "oi" de um telefone **interno** ao número | Evento gravado com 200 em menos de 100 ms, com os bytes crus; perfil correto. Parceiro: assinatura válida. Direto: `entry.id` e `phone_number_id` batem; nenhuma quarentena | 401 (Basic), assinatura ausente ou inválida, quarentena, ou evento não chega em 5 min |
| **6. Processamento** | `EVENT_PROCESSOR_ENABLED=true` | O inbound da etapa 5 vira conversa/mensagem; `GET /admin/webhook-events` sem erro ou quarentena | Eventos parados, em erro ou com casamento de contato errado |
| **7. Envio unitário interno** | `make send-test ARGS="--to <interno> --template <marketing aprovado> --lang pt_BR"` | `wamid` devolvido; `sent` → `delivered` → `read` chegam; `pricing` presente; foi por `/marketing_messages` (log do provedor); vaga tomada em `send_rate_slots` | Sem `wamid` (→ `unknown`, nunca reenviar), 4xx, ou status que não chega em 10 min |
| **8. Opt-out e campanha interna** | Campanha com 3 a 5 números internos; um deles toca "Parar promoções" e outro responde `SAIR` | Os dois ficam suprimidos de imediato; funil coerente (aceitas = entregues + pendentes + falhas); nenhuma duplicata por `(campaign_id, contact_id)` | Supressão ausente ou atrasada, envio duplicado, funil incoerente |
| **9. Piloto com clientes** | 20 a 50 contatos com opt-in comprovado, em horário de janela (`SEND_WINDOW_*`), acompanhando `/system/status` | Entregues/aceitas ≥ 90%; zero 131050 não tratado; nenhum alerta 130429; nenhuma linha `unknown` sem explicação; custo estimado dentro do orçamento | Entregues abaixo de 80%, qualquer ACCOUNT_FATAL, queda de qualidade do número ou template pausado |
| **10. Primeira campanha real** | Campanha limitada a `MESSAGING_LIMIT_24H` (250 na faixa inicial), com monitoramento nas primeiras 24 h (`06_RUNBOOK_JANELA_24H.md`) | Concluída sem alertas críticos; funil e painel da 360dialog coincidem (diferença ≤ 2%) | Divergência > 2% sem explicação, bloqueio da conta, ou reclamações |

**Hoje o Pulso não pode passar das etapas 1 e 2.** Os bloqueios estão no `CHECKLIST_GO_LIVE_360DIALOG.md`.

---

## Parte G — Solução de problemas

| Sintoma | Causa provável | Como diagnosticar | Ação |
|---|---|---|---|
| **Credencial inválida (API da 360dialog)** | Chave errada, revogada por uma nova geração, ou do sandbox usada em produção | O provedor devolve 401/403 → `ACCOUNT_FATAL` e a campanha pausa; `make send-test` mostra o erro | Gerar a chave no Hub (isso revoga as outras), atualizar `D360_API_KEY` e reiniciar API e workers |
| **Perfil incorreto** | `D360_BASE_URL`/`D360_CLIENT_TYPE` não correspondem à conta | O boot falha com a mensagem de `_validate_d360_webhook`; o perfil que aceitou cada evento fica gravado em `webhook_events.auth_profile` | Corrigir o `.env`. Nunca ligar `D360_DIRECT_WEBHOOK_CONFIRMED` para "fazer subir" |
| **Assinatura ausente** (parceiro) | A conta é direta, ou a 360dialog não assina esse tipo de evento | Receptor responde 401; log de autenticação | Confirmar o tipo de conta com a 360dialog (D10); se for direta, mudar para `D360_CLIENT_TYPE=direct` |
| **Assinatura inesperada** (direto) | A conta é de parceiro | O cabeçalho `x-360dialog-signature` aparece em evento do perfil direto | Rever a decisão E1.1; o perfil direto exige o segredo HMAC vazio |
| **Webhook não recebido** | URL errada, túnel caído, domínio com `_` ou porta, certificado inválido, 503 do receptor, cadastro no nível errado (o do número prevalece sobre o da WABA) | `GET /system/status` → `webhook.age_seconds`; logs do túnel e da API | Corrigir a URL ou cadastrar de novo; a Meta reenvia por até 7 dias |
| **Quarentena** | Perfil direto: `entry.id` ou `phone_number_id` divergentes; ou payload que não se interpreta | `GET /admin/webhook-events` (padrão `state=quarantined`) | Conferir `D360_WABA_ID`/`D360_PHONE_NUMBER_ID`; nunca liberar sem entender a origem |
| **Duplicado** | A Meta reenvia o mesmo evento | É normal: o status só avança e o evento repetido não duplica (regra 6) | Nada; investigar só se o funil contar a mais |
| **Aceita e não entregue** | Celular desligado, 131026 ou 131049 chegando depois, webhook de status perdido | Funil → "Aceitas, aguardando webhook"; eventos `failed` | Esperar; 131049 é reagendado uma vez; nunca reenviar à mão uma linha `unknown` |
| **130429** | Acima do ritmo do número (20 msg/s em coexistência) | Alerta em `/system/status` com 3 ocorrências em 5 min | Baixar `WA_NUMBER_RATE_LIMIT`; conferir que todos os workers têm a mesma config (`rate_config_consistent`) |
| **131026** | Destino sem WhatsApp, app antigo ou termos não aceitos | Evento `failed` com código 131026; bloqueio técnico | Nada; o bloqueio expira em `UNDELIVERABLE_BLOCK_DAYS`; **não** é opt-out |
| **131049** | Limite de marketing por usuário (Meta) | Linha reagendada 24 h depois | Uma única vez; se repetir, a linha falha |
| **131050** | O usuário saiu do marketing | Supressão `marketing_opt_out` | Respeitar; reverter só com novo consentimento comprovado |
| **Falha do limitador** | `send_rate_slots` ausente (migration pendente) ou relógio do banco | Erro SQL no worker; linhas `RATE_DEFERRED` em excesso | Migrar até o head; conferir `max_start_lag_ms` |
| **Worker indisponível** | Processo morto, sem banco ou com versão diferente | `/system/status` → `workers.items[].state` = `silent`/`stopped` | Reiniciar; reservas sem `locked_at` voltam à fila sozinhas; linhas autorizadas viram `unknown` (nunca reenvio) |
| **Migration pendente** | Banco atrás do head | `alembic current`; erro de tabela ou coluna inexistente | `make migrate`, com backup e autorização |
| **Divergência entre painel e dados** | Eventos não processados, entrega inferida fora das etapas, fuso horário | `GET /campaigns/{id}/funnel` (confirmadas × inferidas), `events` em `/system/status` | Processar a fila de eventos; comparar usando UTC |
| **Coexistência** | Envio acima de 20 msg/s, app sem uso por cerca de 14 dias, companion não suportado | Boot ou API recusam acima de 20 (422); a conta desconecta | Manter `WA_COEXISTENCE=true`; abrir o app regularmente |
| **Sincronização de histórico** | Prazo de 24 h perdido; sincronização desligada no app (erro 2593109 no webhook `history`) | Evento `history` com erro; ausência de eventos | Refazer o onboarding, se for decidido; o importador do download do Hub ainda não existe (M8) |

---

## Parte H — Segurança e operação

| Tema | Regra | Status |
|---|---|---|
| Segredos | Nunca em git, documentos, logs ou chamados. `.env` e `.env.sandbox` com modo 0600 e ignorados pelo git | IMPLEMENTADO (convenção + `.gitignore`) |
| Rotação da chave 360dialog | Gerar uma nova revoga as anteriores: planejar uma janela curta e reiniciar API e workers juntos | DEPENDENTE DA 360DIALOG |
| Basic do webhook | Usuário sem `:`, senha com 32+ caracteres, comparação em tempo constante (`_verify_basic`) | IMPLEMENTADO E TESTADO |
| HMAC (parceiro) | `hmac.compare_digest` sobre os bytes recebidos (`_verify_signature`) | IMPLEMENTADO E TESTADO |
| Dados pessoais | O evento real do sandbox (id 13 em `disparador_sandbox`) tem telefone e nome reais: não exportar nem colar em relatórios | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE (D19) |
| Retenção | Bytes crus: apagados pelo processador quando vencem (`WEBHOOK_RAW_RETENTION_DAYS`) e o evento está encerrado. Ver `EventProcessor.purge_raw_bodies` em `app/webhooks/processor.py` e `tests/integration/test_event_processor.py`; só roda com `EVENT_PROCESSOR_ENABLED=true`. Conversas, mensagens e contatos: sem rotina (`workers/retention.py`, M7), e os prazos dependem da D19 | Bytes crus: IMPLEMENTADO E TESTADO. Demais dados: DOCUMENTADO, MAS NÃO IMPLEMENTADO |
| Backup e restauração | Sem automação nem teste de restauração | DOCUMENTADO, MAS NÃO IMPLEMENTADO (M7) |
| Trava global de envio real | Não existe `WA_REAL_SEND_ENABLED`. Hoje a proteção é operacional: `WA_PROVIDER=mock` e nenhuma campanha iniciada. Proposta: variável booleana lida por sender, fallback e `send_test.py`, com padrão `false` | DOCUMENTADO, MAS NÃO IMPLEMENTADO / BLOQUEADO PARA PRODUÇÃO |
| Monitoramento | `GET /system/status` (workers, fila, webhook, limite de 24 h, ritmo, 130429, template, alertas). Sem alerta externo (e-mail/Slack) | IMPLEMENTADO PARCIALMENTE |
| Vários workers | Heartbeat por worker e contadores no Postgres; `rate_config_consistent` acusa config divergente | IMPLEMENTADO E TESTADO |
| Idempotência | No máximo 1 envio por `(campaign_id, contact_id)`; `unknown` nunca reenvia | IMPLEMENTADO E TESTADO |
| Deploy | Só Postgres no `docker-compose.yml`; sem Dockerfile, Caddy/TLS ou compose de produção | DOCUMENTADO, MAS NÃO IMPLEMENTADO (M7) |

---

## Última verificação

| Item | Data | Como |
|---|---|---|
| Código e migrations | 06/11/2026 | Leitura direta (`app/core/config.py`, `app/providers/d360.py`, `app/webhooks/*`, `app/workers/sender.py`, `alembic/versions/*`) |
| Testes | 06/11/2026 | `make test` num banco temporário (resultado no relatório, seção 7) |
| Documentação 360dialog | 06/11/2026 | Páginas citadas acima, lidas por consulta pública |
| Documentação Meta | 06/11/2026 | Throughput, códigos de erro, preço, coexistência (URLs acima) |
| Respostas do suporte 360dialog | — | **Nenhuma.** Nada foi perguntado neste ciclo; a versão final das 13 perguntas está em `PERGUNTAS_SUPORTE_360DIALOG.md` (não enviada) |

Revise este guia sempre que mudarem `config.py`, `d360.py`, `webhooks/` ou as migrations, e a cada trimestre (preços da Meta).
