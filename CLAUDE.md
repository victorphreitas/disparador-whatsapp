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
- Webhook: POST /webhooks/whatsapp autentica, grava o evento em webhook_events e responde 200 só após o commit
  (temporário: JSON em JSONB com SHA-256 dos bytes recebidos, sem preservar os bytes originais); o worker
  processa depois.
- Worker separado (python -m app.workers.run) com laços: agendador, envio, processador de eventos,
  heartbeat.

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
   inferior a 100 ms; nenhuma regra de negócio na requisição. Exceção temporária da R2: armazenamento em JSONB
   com SHA-256 dos bytes recebidos, sem preservar os bytes originais. Reavaliar essa limitação antes do go-live.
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
- 131049 → reagendar após ≥ 24h, uma única vez. 131026 e 131050 → suprimir contato. 130429, 131056, 5xx com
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

## Funil (definições oficiais)
- enviadas = aceitas pela API (têm wamid)
- entregues = delivered (ÚNICA métrica comparada com enviadas)
- leitura mínima = read OU respondeu (indicativo, fora da cadeia de conversão)
- respostas, interesse, rejeição, opt-out, vendas = sobre entregues; interesse também sobre respostas
- custo real = soma do pricing dos webhooks; custo estimado = tabela de preços do .env
