# Disparador WhatsApp — Pulso / Cluster

## O que é
Sistema que dispara campanhas de WhatsApp em massa, personalizadas por contato, pela API oficial
(WhatsApp Cloud API), e mede o funil (enviadas → entregues → respostas → interesse → venda).
Fase 1 = disparo + webhook + funil + inbox. Fase 2 = inteligência de conversa (NÃO implementar sem pedido
explícito).
Documentos: docs/PRD_Disparador_WhatsApp_Pulso_Cluster.pdf, docs/fluxograma_disparador_whatsapp.md,
docs/PROMPTS_CLAUDE_CODE_v1.2.md (planejamento vigente; a seção 3 "Decisões v1.1" prevalece sobre o PRD).

## Stack
- backend/: Python 3.12, FastAPI, SQLAlchemy 2 (async) + asyncpg, Alembic, Pydantic v2 + pydantic-settings,
  httpx, PostgreSQL 16. venv em backend/.venv; dependências em requirements.txt e requirements-dev.txt.
- frontend/: React + TypeScript (Vite), TanStack Query, React Router, Tailwind + shadcn/ui, React Hook
  Form + Zod, Papaparse, Recharts.
- Dev: docker compose (só Postgres), ngrok para expor o webhook.

## Comandos
make db-up · make venv · make migrate · make api · make worker · make test · make lint · make fe-dev ·
make ngrok

## Arquitetura (resumo)
- app/providers: interface WhatsAppProvider + implementações mock | meta | d360 (WA_PROVIDER no .env).
- A fila é a tabela campaign_recipients (FOR UPDATE SKIP LOCKED). Não existe tabela send_jobs.
- Webhook: POST /webhooks/whatsapp autentica, grava o evento em webhook_events (JSONB + SHA-256) e os bytes
  originais em webhook_raw_bodies (D11) na mesma transação, e responde 200 só após o commit (falha ao gravar
  → 503). O worker processa depois, só com EVENT_PROCESSOR_ENABLED=true (padrão false); o mesmo laço apaga os
  bytes vencidos (WEBHOOK_RAW_RETENTION_DAYS) de eventos já encerrados. Envelopes de histórico só são processados
  com EVENT_PROCESSOR_INCLUDE_HISTORY=true (padrão false: ficam pendentes, intactos, para a importação controlada). Retenção de conversas/mensagens: M7, D19.
- Worker separado (python -m app.workers.run) com laços: agendador, envio, processador de eventos,
  heartbeat. Pode haver vários workers e processos: heartbeat por worker e contadores de decisão (erros de
  template seguidos, 130429 repetido) e alertas ficam no Postgres (system_status), nunca em memória.
  GET /system/status mostra o estado global; o que for só a config da API vem rotulado como tal.

- Homologação: o backup oficial é `homolog.sh backup` (GPG 2+ chaves e cópia fora da máquina). Exceção só no
  receive-only: `backup-local` + `restore-check-local` + `PULSO_HOMOLOG_LOCAL_BACKUP_EXCEPTION` no `migrate`, com
  frase digitada (docs/HOMOLOGACAO_LOCAL.md §8.3); nunca conta como backup oficial.

## Regras invioláveis
1. Nunca commitar segredos. Toda config vem de app/core/config.py (Settings). Toda variável nova entra no
   backend/.env.example com comentário em português.
2. Testes nunca chamam APIs reais (use respx ou o MockProvider) e usam o banco de TEST_DATABASE_URL.
3. Toda chamada HTTP ao WhatsApp passa por app/providers. Proibido usar httpx para Meta/360dialog fora
   dessa pasta.
4. Envio idempotente: no máximo 1 envio por (campaign_id, contact_id). Em 'sending', locked_at nulo é reserva:
   o POST comprovadamente não começou e, além do limite, a linha volta à fila sem gastar tentativa. locked_at
   preenchido é POST autorizado, gravado com commit antes do HTTP: prova autorização, nunca envio. Além do
   limite, essa linha vira 'unknown'. 'unknown' NUNCA gera reenvio automático; é reconciliado pelo webhook
   (biz_opaque_callback_data).
5. Webhook: autenticar e persistir o evento com commit antes de responder HTTP 200, com meta de latência
   inferior a 100 ms; nenhuma regra de negócio na requisição. Os bytes originais são preservados junto com o
   evento (webhook_raw_bodies, CHECK do SHA-256 no banco); sem os dois gravados, nunca 200.
6. Status de entrega só avança (sent < delivered < read). Evento fora de ordem ou repetido não regride
   nem duplica.
7. Datas em UTC no banco (timestamptz). Janela de envio calculada em America/Sao_Paulo (APP_TIMEZONE).
8. Código, nomes de tabelas e de variáveis em inglês. Textos de UI e mensagens de erro ao usuário em
   português do Brasil.
9. Tipagem completa (mypy), ruff sem erros, pytest verde antes de dizer que terminou.
10. Ao terminar cada tarefa: liste arquivos criados/alterados, comandos para validar e pendências. Não
    avance para a próxima tarefa sem pedido.
11. Se algo estiver ambíguo ou conflitar com o PRD/plano, PERGUNTE antes de implementar.

## Regras do WhatsApp que o código respeita
- Fora da janela de 24h só sai template APROVADO; texto livre só com janela aberta.
- Limite de contatos únicos por 24h (MESSAGING_LIMIT_24H, começa em 250).
- Ritmo global por número remetente, somando todas as campanhas, workers e processos (WA_NUMBER_RATE_LIMIT,
  padrão 19 msg/s): a vaga é tomada no Postgres (send_rate_slots) por UPDATE atômico condicionado, como último
  passo da porta do sender, só se já estiver livre. A espera fica fora de transação, e depois a porta inteira
  é refeita. Logo antes de cada POST, a cerca WA_RATE_MAX_START_LAG_MS confere o atraso: se atrasou, o POST
  não sai (RATE_DEFERRED, sem gastar tentativa). Retentativas, fallback /messages e scripts/send_test.py usam
  o mesmo controle. Em coexistência (WA_COEXISTENCE=true, padrão), nada acima de 20 msg/s: o boot recusa a
  config e a API recusa a campanha (422).
- 131049 → reagendar após ≥ 24h, uma única vez. 131050 → opt-out de marketing: supressão marketing_opt_out,
  com evidência e auditoria. 131026 → bloqueio técnico temporário (UNDELIVERABLE_BLOCK_DAYS), sem supressão e
  sem alterar consentimento. 130429, 131056, 5xx com
  erro da API e falha de conexão antes do envio → backoff exponencial. Timeout/queda depois do POST, 5xx de
  gateway sem erro da API ou 2xx sem wamid → aceitação desconhecida: marcar 'unknown' e NUNCA reenviar.
- Parâmetros de template sem \n, \t ou 4+ espaços seguidos (sanitizar).
- Opt-out (botão "Parar promoções" ou palavras SAIR/PARAR/STOP/CANCELAR/DESCADASTRAR) → supressão global
  imediata.
  A supressão não depende da classificação comercial: botão de descadastramento suprime mesmo que
  button_outcomes da campanha o marque com outro desfecho (ou com nenhum). button_outcomes só define o
  desfecho do funil, nunca decide se o contato sai.
- Coluna opt_in do CSV de campanha não é descadastramento: "não" ou valor desconhecido bloqueia a linha só
  naquela campanha, sem alterar o cadastro. Telefone suprimido nunca muda de consentimento pelo CSV. Precedência
  completa: seção 13.5 do plano v1.2.
- Números BR: o wa_id pode vir sem o 9º dígito. Guardar o wa_id da resposta de envio e casar contato por
  ele (com variantes BR).
- Marketing pela 360dialog vai para /marketing_messages (sem sobretaxa), sempre com product_policy=STRICT;
  fallback /messages (+7%) só para códigos listados em D360_MM_FALLBACK_ERROR_CODES (vazio = nunca).
- Trava global de envio real (T11): com meta ou d360 (inclusive sandbox), nenhum POST de envio sem
  WA_REAL_SEND_ENABLED=true (padrão false; valor inválido recusa o boot). Bloqueio = SEND_DISABLED: volta à fila
  sem tentativa, sem supressão, nunca 'unknown'. Mock isento. Todo caminho de envio novo respeita a trava.
  WA_SEND_CAMPAIGN_IDS (vazio = todas) limita as campanhas reivindicadas e é conferido de novo na porta; o go-live
  da homologação abre a T11 só no worker e só com esse escopo (infra/homolog/golive.override.yml).
- HTTP 429/130429/80007/4 sem wamid = recusa comprovada por ritmo: a linha volta à fila SEM gastar tentativa
  (rate_limited_count + 1). O número fica sem POST pelo Retry-After exato (segundos ou data HTTP, até 15 min) ou,
  sem ele, por WA_RATE_LIMIT_COOLDOWN_SECONDS × 2^(nível−1) com jitter. Ritmo adaptativo do número no Postgres
  (send_rate_slots.adaptive_rate, compartilhado): cada recusa multiplica por WA_ADAPTIVE_DECREASE_FACTOR até
  WA_ADAPTIVE_MIN_RATE; volta a subir após WA_ADAPTIVE_INCREASE_AFTER aceites e WA_ADAPTIVE_INCREASE_QUIET_SECONDS
  sem recusa, nunca acima do autorizado. Disjuntor: pausa só sem nenhum aceite por WA_RATE_LIMIT_NO_PROGRESS_MINUTES
  ou com Retry-After > 15 min; com progresso, um alerta por janela. 429 ambíguo (OUTCOME_UNKNOWN) continua 'unknown'.
  Retry-After e ids de requisição vão para last_error_detail. Sem fallback automático /marketing_messages → /messages.
- Ritmo da campanha: rate_ceiling_per_second = ritmo aprovado no start; só ADMIN ajusta (POST /campaigns/{id}/rate),
  até o teto, auditado, sem mudar público/template/orçamento/config_version; o worker relê o ritmo a cada linha.
- Prazo final (send_deadline, POST /campaigns/{id}/deadline, só ADMIN; iniciada só define ou antecipa): depois dele
  nada é reivindicado nem autorizado, e o agendador muda queued/deferred para 'expired' preservando tentativas,
  erros e wamid (auditoria campaign.deadline_expired). 131049 cujo reenvio cairia após o prazo vira 'expired'.

## Funil (definições oficiais)
- enviadas = aceitas pela API (têm wamid)
- entregues = delivered (ÚNICA métrica comparada com enviadas)
- leitura mínima = read OU respondeu (indicativo, fora da cadeia de conversão)
- respostas, interesse, rejeição, opt-out, vendas = sobre entregues; interesse também sobre respostas
- respostas (D15 rev. 2): confirmadas (citação, botão ou confirmação de usuário, auditada) ≠ inferidas (sem
  citação, única campanha em INFERRED_REPLY_WINDOW_HOURS) ≠ ambíguas (revisão) ≠ Reagiram (reação ao wamid).
  Inferida nunca vira confirmada sozinha nem ganha desfecho; cada contato conta uma vez por métrica.
- custo real = soma do pricing dos webhooks; custo estimado = tabela de preços do .env
- M3 (GET /campaigns/{id}/funnel): entregues = entrega CONFIRMADA (delivered/read); entrega inferida, respostas
  de correlação fraca e revisões ficam fora das etapas e das taxas, contadas à parte. Taxa com denominador 0 =
  null. Vendas só manuais e fora do funil técnico (D15b). Custo real fica null até a D9: nunca mostrar o
  estimado como real.
