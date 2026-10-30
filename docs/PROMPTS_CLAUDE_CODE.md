<!-- Extraído automaticamente de docs/PROMPTS_CLAUDE_CODE.pdf (pdftotext -layout). O PDF é a fonte original; em caso de dúvida de formatação, consulte o PDF. -->

````text
 Plano de construção + Prompts para o Claude Code
 Disparador de Campanhas WhatsApp · Pulso / Cluster · v1.1
     Data: 29/10/2026 · Responsável técnico: Victor Freitas Base: PRD v1.0 (28/10/2026) + revisão de
     primeiros princípios de 29/10/2026 (seção 3). Stack: Python 3.12 · FastAPI · PostgreSQL 16 · React +
     TypeScript (Vite) Estratégia: construir tudo em sandbox, sem contratar a 360dialog. O go-live é só uma
     troca de configuração (seção 11).




 Sumário
       1. Como usar este documento
       2. Dá para construir em sandbox sem a 360dialog? Sim — e por quê
       3. Decisões de arquitetura v1.1 (prevalecem sobre o PRD)
       4. O PRD decomposto em conceitos centrais
       5. Ordem de execução dos prompts
       6. Preparação manual antes do primeiro prompt (Fase 0 sandbox)
       7. Etapa 1 — Backend: fundação e envio em massa (B00–B08)
       8. Etapa 2 — Frontend: disparo pela interface (F01–F04)
       9. Etapa 3 — Backend: webhook, funil e inbox (B09–B12)
     10. Etapa 4 — Frontend: funil ao vivo, inbox e saúde (F05–F06)
     11. Etapa 5 — Qualidade, operação e go-live (Q01–Q03)
     12. Fase 2 — Inteligência da conversa (P2-01–P2-04, não executar agora)
     13. Apêndices: erros, payloads, CSV, glossário



 1. Como usar este documento
       1. Faça a preparação manual da seção 6 (≈ 1 hora): credenciais de teste da Meta, ngrok, ferramentas.
       2. Crie a pasta do projeto e copie para docs/ os três arquivos de referência: o PRD (PDF), o fluxograma
          (.md) e este arquivo.
       3. Abra o terminal na raiz do projeto e rode claude .
       4. Cole um prompt por vez, na ordem da seção 5. Cada prompt está num bloco que começa com
          ~~~~text ; copie só o conteúdo de dentro.

       5. Quando o Claude Code terminar, rode os comandos do quadro "Como validar (você)" daquele prompt.
       6. Se estiver tudo certo, faça commit ( git add -A && git commit -m "B04: camada de provedores" ) e rode
          /clear no Claude Code antes do próximo prompt. O CLAUDE.md é relido automaticamente, então o




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                   1 / 35
          contexto do projeto não se perde.
       7. Se algo falhar, cole o erro no mesmo chat e peça a correção dentro do escopo daquele prompt. Não
          pule etapas.

     Dica: nos prompts grandes (B07, B08, B10, F03), ative o modo de planejamento do Claude Code
     (Shift+Tab) para ele mostrar o plano antes de escrever código. Aprove o plano e só então deixe
     implementar.




 2. Dá para construir em sandbox sem a 360dialog? Sim — e por quê

 O raciocínio de primeiros princípios
 O que o sistema precisa provar na Fase 1 se resume a quatro perguntas:
       1. Monto o payload certo de um template (Meta Cloud API)?
       2. Envio em massa sem duplicar, respeitando limites e tratando erros?
       3. Recebo e interpreto os webhooks (status e respostas)?
       4. Calculo o funil corretamente?
 Nenhuma dessas quatro perguntas depende da 360dialog. A 360dialog é só uma "tomada" diferente para a
 mesma Cloud API: muda a URL base e o cabeçalho de autenticação, e o payload é idêntico. Por isso
 construímos atrás de uma interface WhatsAppProvider com três implementações e testamos cada camada no
 ambiente certo.

 Três camadas de sandbox
   Camada               O que é                                  Custo Valida                              Não valida
   1. mock (no          Provedor falso que devolve wamid e       Zero   Fila, worker, idempotência,        Formato real da
   nosso código)        dispara webhooks simulados                      retries, webhook, funil, UI, com   Meta (isso a
                        (entregue, lida, falha 131049/131026,           milhares de mensagens e de         camada 2 cobre)
                        respostas, opt-out)                             forma repetível
   2. meta              Cloud API oficial, com número de         Zero   Payload real, erros reais,         Volume, limites
   (número de           teste gratuito para até 5                       templates reais ( hello_world ),   reais de produção,
   teste do app de      destinatários                                   webhooks reais com assinatura      coexistência
   vocês)
   3. d360              Sandbox gratuito da 360dialog (só        Zero   Cabeçalho D360-API-KEY ,           Marketing
   sandbox              envia para o seu próprio número,                cadastro de webhook na             Messages API,
                        máx. 200 mensagens, 3 templates                 360dialog                          coexistência,
                        fixos)                                                                             cobrança


 O que só será validado no go-live (com a 360dialog contratada)
          Coexistência com o número da loja.
          Envio por /marketing_messages , a Marketing Messages API (exige aceitar os termos no portfólio da
          Meta).



Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                               2 / 35
          Limite real de mensagens/24h, qualidade do número e erro 131049 em escala.
          Cobrança real (saldo pré-pago em USD) e Basic Auth no webhook do número real.
 Conclusão: comece hoje. ~95% do código fica pronto e testado em sandbox. O go-live (prompt Q03) é
 configuração mais um teste de fumaça.



 3. Decisões de arquitetura v1.1 (prevalecem sobre o PRD)
   #      Decisão                                                Por quê (primeiro princípio)
   D1     Provedor plugável WA_PROVIDER = mock \| meta \|        A capacidade de enviar é a mesma Cloud API; só a
          d360                                                   "tomada" muda. Sandbox hoje, 360dialog amanhã, Meta
                                                                 direta no futuro.
   D2     A fila é a própria tabela campaign_recipients (não     Cada destinatário é a unidade de trabalho. Duas tabelas
          existe send_jobs )                                     para o mesmo estado geram inconsistência. Com FOR
                                                                 UPDATE SKIP LOCKED o Postgres resolve concorrência.

   D3     Um endpoint de webhook /webhooks/whatsapp com          A 360dialog não assina webhooks, mas aceita Basic Auth
          autenticação por provedor (Meta: HMAC X-Hub-           no cadastro. A Meta assina com o App Secret.
          Signature-256 ; 360dialog: Basic Auth; mock: token)

   D4     Marketing pela 360dialog vai para                      Desde 01/01/2026 a 360dialog cobra +7% no marketing
          /marketing_messages , com fallback para /messages      enviado por /messages . Por /marketing_messages não
                                                                 há sobretaxa, e o payload é o mesmo.
   D5     Custos em USD, tabela no .env , conversão para BRL     A 360dialog cobra mensagens em USD/EUR (sem BRL)
          configurável                                           por saldo pré-pago.
   D6     Templates são criados no WhatsApp Manager / Hub; o     Com ~100 mensagens/dia são poucos templates; um
          sistema só sincroniza                                  CRUD via API é escopo sem retorno no MVP.
   D7     Frontend atualiza por polling (5 s), sem WebSocket     100 mensagens/dia não justificam infraestrutura de tempo
                                                                 real.
   D8     Contato é casado pelo wa_id devolvido no envio, com    No Brasil o wa_id pode vir sem o 9º dígito. Casar só pelo
          variantes do 9º dígito para números BR                 telefone digitado quebra a atribuição de respostas.
   D9     ngrok (grátis, domínio fixo) para expor o webhook em   O túnel rápido do Cloudflare muda de URL a cada reinício.
          desenvolvimento
   D10    Testes nunca chamam APIs reais (respx ou mock) e       Teste que gasta mensagem real ou depende de internet é
          usam o banco disparador_test                           frágil e caro.
   D11    Worker separado da API: python -m                      O envio não pode depender de requisição HTTP. Reiniciar
          app.workers.run com três laços (agendador, envio,      a API não interrompe campanha.
          processador de eventos)
   D12    Datas em UTC no banco; janela de envio em              Evita bugs de fuso e de horário de verão.
           America/Sao_Paulo

   D13    Desfecho dos botões é definido por campanha            Lição da campanha Bodytech: "quero as fotos" ≠ "quero
          ( button_outcomes )                                    o produto". O significado do botão depende da
                                                                 campanha.
   D14 Sem chave de criptografia no MVP                          As chaves de API ficam no .env , não no banco. Segredo
                                                                 sem uso é risco sem benefício.




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                             3 / 35
 4. O PRD decomposto em conceitos centrais
 Cada requisito do PRD foi reduzido ao conceito que ele realmente exige. Cada conceito vira um prompt.
   PRD (seção / requisito)                    Conceito central                                                          Prompt
   Stack, RNF-07, estrutura do                Ambiente reprodutível: um comando sobe o banco, um comando roda           B00, B01
   repositório                                testes
   Apêndice B (modelo de dados)               O banco é a fonte da verdade e a fila                                     B02
   RF-15, RF-16                               Quem fez o quê: autenticação, papéis, auditoria                           B03
   §10 arquitetura, D1, D4                    Toda conversa com o WhatsApp passa por uma interface; erro tem            B04
                                              "tipo de reação"
   RF-03, RF-11, §8 templates                 Mensagem proativa = template aprovado + parâmetros válidos                B05
   RF-01, RF-02, RF-12                        Identidade do contato = telefone normalizado + wa_id ; opt-out é          B06
                                              global
   US-01–03, RF-04, RF-05, RF-13,             Campanha é uma máquina de estados; só entra na fila o que é válido        B07
   RF-14
   US-04, RF-06, RNF-02, §10.2                Envio idempotente, com ritmo controlado e reação por tipo de erro         B08
   RF-07, RNF-01, §10.3                       Webhook é um log imutável de eventos: grava primeiro, processa            B09
                                              depois
   RF-08, §8 (131049/131026)                  Status só avança; eventos chegam fora de ordem e repetidos                B10
   §9 métricas, US-05, RF-09                  O denominador é "entregues"; custo real vem do webhook                    B11
   US-06, RF-10, janela de 24h                Texto livre só com janela aberta                                          B12
   RNF-08 (≤ 3 telas, ≤ 5 min)                Do CSV ao disparo sem ajuda                                               F01–F04
   US-05, US-06                               Ver o funil ao vivo e responder clientes                                  F05, F06
   RNF-06, §13 riscos                         Operação: saúde, alertas, backup, go-live                                 Q01–Q03
   US-20–25                                   Inteligência da conversa (Fase 2)                                         P2-01–P2-
                                                                                                                        04




 5. Ordem de execução dos prompts
   Etapa                 Prompts                                    Resultado ao final
   1. Backend:           B00 → B01 → B02 → B03 → B04 →              Campanha em massa enviada pela API (Swagger/curl) com o
   enviar                B05 → B06 → B07 → B08                      mock e com o número de teste da Meta
   2. Frontend:          F01 → F02 → F03 → F04                      Do CSV ao disparo pela interface; acompanhamento do envio
   enviar
   3. Backend:           B09 → B10 → B11 → B12                      Webhook recebendo status e respostas; funil corrigido; inbox
   escutar
   4. Frontend:          F05 → F06                                  Funil ao vivo, inbox com janela de 24h, tela de saúde
   escutar
   5. Operação           Q01 → Q02 → Q03                            Teste ponta a ponta, hardening, troca para a 360dialog



Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                                     4 / 35
   Etapa                 Prompts                                 Resultado ao final
   Fase 2                P2-01 → P2-04                           Só depois do go-live

 Estimativa com dedicação parcial: Etapas 1–2 ≈ 7–8 dias úteis; Etapas 3–4 ≈ 5 dias; Etapa 5 ≈ 2–3 dias.



 6. Preparação manual antes do primeiro prompt (Fase 0 sandbox)

 6.1 Ferramentas na sua máquina (Linux)
           Python 3.12+, python3 -m venv disponível
           Node.js 20 LTS ou mais recente + npm
           Docker + Docker Compose
           Git
           ngrok (instalado e autenticado)
           Claude Code funcionando no terminal

 6.2 Credenciais de teste da Meta (grátis, no app que vocês já têm)
   Credencial            Onde pegar                                                     Variável
   App ID e App          developers.facebook.com/apps → seu app → Configurações →       META_APP_ID ,
   Secret                Básico                                                         META_APP_SECRET

   Phone Number          App → WhatsApp → API Setup                                     META_PHONE_NUMBER_ID ,
   ID e WABA ID de                                                                      META_WABA_ID
   teste
   Até 5                 API Setup → campo "To" → Manage phone number list              — (anote os números)
   destinatários de
   teste
   Token                 business.facebook.com → Configurações do negócio → Usuários    META_ACCESS_TOKEN
   permanente            do sistema → criar usuário admin → atribuir o app e a conta
                         WhatsApp → Gerar token com whatsapp_business_messaging e
                         whatsapp_business_management , sem expiração

   Verify token do       Você inventa (string longa aleatória)                          META_WEBHOOK_VERIFY_TOKEN
   webhook

 Teste antes de começar: na tela API Setup, envie o hello_world para o seu número. Se chegar, as credenciais
 estão boas.

     Problema comum no Brasil: o erro 131030 ("recipient not in allowed list") ao enviar para o número de
     teste. Tente o mesmo número com e sem o 9º dígito. A lista de destinatários permitidos guarda o wa_id ,
     que pode estar sem o 9.


 6.3 Sandbox da 360dialog (opcional, mas recomendado)
       1. Pelo WhatsApp do seu celular, envie START para +49 30 609859535.


Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                      5 / 35
       2. Você recebe a chave de teste → D360_API_KEY .
       3. No sandbox use D360_BASE_URL=https://waba-sandbox.360dialog.io e
          D360_MESSAGES_PATH=/v1/messages .

       4. Lembre: no máximo 200 mensagens, só para o seu número, 3 templates fixos. Use com moderação.

 6.4 ngrok
       1. Crie a conta em dashboard.ngrok.com e copie o authtoken → NGROK_AUTHTOKEN .
       2. Rode ngrok config add-authtoken <token> .
       3. Em Domains, anote o domínio fixo grátis → WEBHOOK_PUBLIC_URL=https://<seu-dominio> .

 6.5 Estrutura inicial

    mkdir -p ~/projetos/disparador-whatsapp/docs && cd ~/projetos/disparador-whatsapp
    # copie para docs/: PRD_Disparador_WhatsApp_Pulso_Cluster.pdf, fluxograma_disparador_whatsapp.md,
    PROMPTS_CLAUDE_CODE.md
    claude




 7. Etapa 1 — Backend: fundação e envio em massa (B00–B08)

 B00 — Repositório, CLAUDE.md, Docker e Makefile
 Objetivo: criar o esqueleto do monorepo e as regras permanentes do projeto ( CLAUDE.md ), que o Claude Code
 relê em toda sessão.
 Conceitos: ambiente reprodutível; regras explícitas evitam que a IA "assuma" coisas erradas; o banco de
 testes é separado do banco de dev.

     PROMPT — copie este bloco para o Claude Code

     Você é um engenheiro sênior Python/TypeScript. Vamos construir do zero o "Disparador WhatsApp
     Pulso/Cluster".
     Os documentos de referência estão em docs/: o PRD (PDF), o fluxograma (fluxograma_disparador_whatsapp.md)
     e o plano PROMPTS_CLAUDE_CODE.md. A seção 3 do plano ("Decisões de arquitetura v1.1") prevalece sobre o
     PRD. Leia a seção 2, 3 e 4 do PROMPTS_CLAUDE_CODE.md antes de começar.


     TAREFA B00 — Criar a fundação do repositório. NÃO escreva código de aplicação ainda.


     1) Estrutura de pastas na raiz:
         - backend/       (vazio por enquanto, com um README.md curto)
         - frontend/      (vazio por enquanto, com um README.md curto)
         - docs/          (já existe; crie docs/README.md listando os documentos)
         - infra/postgres/init/01-create-test-db.sql             → cria o banco "disparador_test" se não existir (owner =
     usuário do POSTGRES_USER)


     2) docker-compose.yml na raiz, apenas com o serviço "db":
         - image postgres:16-alpine, container_name disparador-db




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                              6 / 35
         - variáveis POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB vindas por interpolação (${POSTGRES_USER:-
     disparador} etc.)
         - porta ${POSTGRES_PORT:-5432}:5432, volume nomeado pgdata, monta infra/postgres/init em /docker-
     entrypoint-initdb.d
         - healthcheck com pg_isready
         O compose será executado com: docker compose --env-file backend/.env up -d db


     3) Makefile na raiz com alvos (use .PHONY e comentários):
         db-up, db-down, db-logs, db-psql,
         venv (cria backend/.venv e instala requirements + requirements-dev),
         api (uvicorn app.main:app --reload --port 8000, rodando dentro de backend/),
         worker (python -m app.workers.run, dentro de backend/),
         migrate (alembic upgrade head), migration (alembic revision --autogenerate -m "$(m)"),
         test (pytest), lint (ruff check . && ruff format --check . && mypy app),
         fmt (ruff format . && ruff check --fix .),
         fe-install, fe-dev, fe-build, fe-test (dentro de frontend/),
         ngrok (ngrok http 8000).
         Todos os alvos do backend devem usar o python de backend/.venv.


     4) .gitignore na raiz cobrindo Python (.venv, __pycache__, .pytest_cache, .mypy_cache, .ruff_cache,
     .coverage, htmlcov), Node (node_modules, dist), arquivos .env (mas NÃO .env.example), .DS_Store, *.log e
     a pasta backend/var/.


     5) CLAUDE.md na raiz com EXATAMENTE este conteúdo (pode corrigir só formatação):


     ```markdown
     # Disparador WhatsApp — Pulso / Cluster


     ## O que é
     Sistema que dispara campanhas de WhatsApp em massa, personalizadas por contato, pela API oficial
     (WhatsApp Cloud API), e mede o funil (enviadas → entregues → respostas → interesse → venda).
     Fase 1 = disparo + webhook + funil + inbox. Fase 2 = inteligência de conversa (NÃO implementar sem pedido
     explícito).
     Documentos: docs/PRD_Disparador_WhatsApp_Pulso_Cluster.pdf, docs/fluxograma_disparador_whatsapp.md,
     docs/PROMPTS_CLAUDE_CODE.md (a seção 3 "Decisões v1.1" prevalece sobre o PRD).


     ## Stack
     - backend/: Python 3.12, FastAPI, SQLAlchemy 2 (async) + asyncpg, Alembic, Pydantic v2 + pydantic-
     settings, httpx, PostgreSQL 16. venv em backend/.venv; dependências em requirements.txt e requirements-
     dev.txt.
     - frontend/: React + TypeScript (Vite), TanStack Query, React Router, Tailwind + shadcn/ui, React Hook
     Form + Zod, Papaparse, Recharts.
     - Dev: docker compose (só Postgres), ngrok para expor o webhook.


     ## Comandos
     make db-up · make venv · make migrate · make api · make worker · make test · make lint · make fe-dev ·
     make ngrok


     ## Arquitetura (resumo)
     - app/providers: interface WhatsAppProvider + implementações mock | meta | d360 (WA_PROVIDER no .env).
     - A fila é a tabela campaign_recipients (FOR UPDATE SKIP LOCKED). Não existe tabela send_jobs.




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                   7 / 35
     - Webhook: POST /webhooks/whatsapp grava o corpo bruto em webhook_events e responde 200; o worker
     processa depois.
     - Worker separado (python -m app.workers.run) com laços: agendador, envio, processador de eventos,
     heartbeat.


     ## Regras invioláveis
     1. Nunca commitar segredos. Toda config vem de app/core/config.py (Settings). Toda variável nova entra no
     backend/.env.example com comentário em português.
     2. Testes nunca chamam APIs reais (use respx ou o MockProvider) e usam o banco de TEST_DATABASE_URL.
     3. Toda chamada HTTP ao WhatsApp passa por app/providers. Proibido usar httpx para Meta/360dialog fora
     dessa pasta.
     4. Envio idempotente: no máximo 1 envio por (campaign_id, contact_id). Linha presa em 'sending' além do
     limite vira 'unknown' e NUNCA é reenviada automaticamente; é reconciliada pelo webhook
     (biz_opaque_callback_data).
     5. Webhook: gravar bruto e responder 200 em < 100 ms; nada de regra de negócio no request.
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
     - 131049 → reagendar após ≥ 24h, uma única vez. 131026 e 131050 → suprimir contato. 130429, 131056, 5xx e
     timeout → backoff exponencial.
     - Parâmetros de template sem \n, \t ou 4+ espaços seguidos (sanitizar).
     - Opt-out (botão "Parar promoções" ou palavras SAIR/PARAR/STOP/CANCELAR/DESCADASTRAR) → supressão global
     imediata.
     - Números BR: o wa_id pode vir sem o 9º dígito. Guardar o wa_id da resposta de envio e casar contato por
     ele (com variantes BR).
     - Marketing pela 360dialog vai para /marketing_messages (sem sobretaxa); fallback /messages (+7%).


     ## Funil (definições oficiais)
     - enviadas = aceitas pela API (têm wamid)
     - entregues = delivered (ÚNICA métrica comparada com enviadas)
     - leitura mínima = read OU respondeu (indicativo, fora da cadeia de conversão)
     - respostas, interesse, rejeição, opt-out, vendas = sobre entregues; interesse também sobre respostas
     - custo real = soma do pricing dos webhooks; custo estimado = tabela de preços do .env
     ```


     6) README.md na raiz: o que é o projeto, pré-requisitos (Python 3.12, Node 20+, Docker, ngrok), passo a
     passo de primeira execução (cp backend/.env.example backend/.env; make db-up; make venv; make migrate;
     make api; make worker; make fe-dev) e onde estão os docs. Marque com "(disponível após B01/F01)" o que
     ainda não existe.


     7) git init (se ainda não houver), branch main, e um commit "B00: fundação do repositório".




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                  8 / 35
     Critérios de aceite:
     - docker compose --env-file backend/.env.example up -d db sobe o Postgres saudável e existem os bancos
     "disparador" e "disparador_test".
     - make -n de cada alvo mostra o comando esperado.
     - CLAUDE.md existe com o conteúdo acima.
     Ao final, mostre a árvore de pastas e os comandos para eu validar.



 Como validar (você):

    docker compose --env-file backend/.env.example up -d db              # B01 cria o .env.example; até lá use variáveis
    padrão
    docker exec -it disparador-db psql -U disparador -c "\l"             # deve listar disparador e disparador_test



     Se o backend/.env.example ainda não existir, rode só docker compose up -d db ; os valores padrão do
     compose funcionam.



 B01 — Backend: esqueleto FastAPI, configuração, .env.example e requirements
 Objetivo: API que sobe, lê toda a configuração tipada, conecta no Postgres e tem testes rodando.
 Conceitos: a configuração é um contrato (Settings valida tudo no boot, não no meio de uma campanha); o
 venv isola dependências; o .env.example é a documentação viva das chaves.

     PROMPT — copie este bloco para o Claude Code

     TAREFA B01 — Esqueleto do backend FastAPI. Leia CLAUDE.md antes.


     1) backend/requirements.txt (produção) — use versões estáveis atuais com limite inferior (>=), sem
     pinagem exata:
         fastapi, uvicorn[standard], pydantic>=2, pydantic-settings, sqlalchemy[asyncio]>=2.0, asyncpg,
     alembic,
         httpx, tenacity, phonenumbers, python-multipart, pyjwt, pwdlib[argon2], structlog, orjson, tzdata
         backend/requirements-dev.txt: -r requirements.txt, pytest, pytest-asyncio, pytest-cov, respx, ruff,
     mypy, faker, types-python-dateutil (se necessário)
         Depois de instalar, gere backend/requirements.lock.txt com pip freeze (documente no README que é o
     snapshot exato).


     2) backend/pyproject.toml com configuração de:
         - ruff (line-length 110, target py312, regras E,F,I,UP,B,SIM,ASYNC)
         - mypy (strict razoável: disallow_untyped_defs=true, plugins pydantic)
         - pytest (asyncio_mode = "auto", testpaths = ["tests"])


     3) backend/.env.example com EXATAMENTE estas chaves, agrupadas e comentadas em português (ajuste só os
     comentários):


     ```dotenv
     # ================= APLICAÇÃO =================
     APP_ENV=development                            # development | test | production
     APP_NAME=disparador-whatsapp




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                             9 / 35
     APP_BASE_URL=http://localhost:8000             # URL interna da API
     FRONTEND_ORIGIN=http://localhost:5173
     LOG_LEVEL=INFO
     APP_TIMEZONE=America/Sao_Paulo


     # ================= BANCO (Postgres via docker compose) =================
     POSTGRES_USER=disparador
     POSTGRES_PASSWORD=troque-esta-senha
     POSTGRES_DB=disparador
     POSTGRES_HOST=localhost
     POSTGRES_PORT=5432
     DATABASE_URL=postgresql+asyncpg://disparador:troque-esta-senha@localhost:5432/disparador
     TEST_DATABASE_URL=postgresql+asyncpg://disparador:troque-esta-senha@localhost:5432/disparador_test


     # ================= SEGURANÇA =================
     JWT_SECRET=gere-com: python -c "import secrets;print(secrets.token_hex(32))"
     JWT_EXPIRES_MINUTES=720
     ADMIN_EMAIL=victor@exemplo.com
     ADMIN_PASSWORD=troque-esta-senha
     ADMIN_NAME=Victor Freitas


     # ================= PROVEDOR WHATSAPP =================
     WA_PROVIDER=mock                               # mock | meta | d360
     WA_BUSINESS_PHONE=5521900000000                # número remetente (referência/exibição)


     # --- Meta Cloud API direta (número de TESTE do app agora) ---
     META_GRAPH_BASE_URL=https://graph.facebook.com
     META_GRAPH_VERSION=v24.0
     META_APP_ID=
     META_APP_SECRET=
     META_ACCESS_TOKEN=
     META_PHONE_NUMBER_ID=
     META_WABA_ID=
     META_WEBHOOK_VERIFY_TOKEN=
     META_USE_MARKETING_MESSAGES_API=false
     META_IS_TEST_NUMBER=true                       # true enquanto usar o número de teste do app


     # --- 360dialog (sandbox agora; produção no go-live) ---
     # sandbox:     D360_BASE_URL=https://waba-sandbox.360dialog.io         e   D360_MESSAGES_PATH=/v1/messages
     # produção: D360_BASE_URL=https://waba-v2.360dialog.io                 e   D360_MESSAGES_PATH=/messages
     D360_BASE_URL=https://waba-sandbox.360dialog.io
     D360_MESSAGES_PATH=/v1/messages
     D360_API_KEY=
     D360_USE_MARKETING_MESSAGES_API=true
     D360_MM_FALLBACK_TO_MESSAGES=true


     # ================= WEBHOOK =================
     WEBHOOK_PUBLIC_URL=https://seu-dominio.ngrok-free.app
     WEBHOOK_BASIC_USER=disparador
     WEBHOOK_BASIC_PASS=gere-um-segredo-longo
     WEBHOOK_MAX_BODY_BYTES=1048576




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                    10 / 35
     NGROK_AUTHTOKEN=


     # ================= MOCK (simulação local) =================
     MOCK_EMIT_WEBHOOKS=false                       # ligue (true) a partir do B09/B10, quando o endpoint de webhook
     existir
     MOCK_WEBHOOK_TARGET=http://localhost:8000/webhooks/whatsapp
     MOCK_WEBHOOK_DELAY_SECONDS=2
     MOCK_DELIVERY_RATE=0.79
     MOCK_READ_RATE=0.29
     MOCK_REPLY_RATE=0.19
     MOCK_FAIL_131049_RATE=0.03
     MOCK_FAIL_131026_RATE=0.05


     # ================= ENVIO =================
     SEND_RATE_PER_SECOND=2
     SEND_WINDOW_START=09:00
     SEND_WINDOW_END=20:00
     SEND_WINDOW_DAYS=mon,tue,wed,thu,fri,sat
     MESSAGING_LIMIT_24H=250
     MARKETING_FREQUENCY_CAP_DAYS=7
     MAX_SEND_ATTEMPTS=5
     RETRY_BASE_SECONDS=30
     DEFER_131049_HOURS=24
     STALE_SENDING_MINUTES=10
     ATTRIBUTION_WINDOW_DAYS=7
     WORKER_BATCH_SIZE=20
     WORKER_POLL_SECONDS=2
     OPT_OUT_KEYWORDS=SAIR,PARAR,STOP,CANCELAR,DESCADASTRAR


     # ================= PREÇOS (USD por mensagem ENTREGUE, Brasil) =================
     PRICE_MARKETING_USD=0.0625
     PRICE_UTILITY_USD=0.0068
     PRICE_SERVICE_USD=0.0068
     FREE_SERVICE_MESSAGES_PER_MONTH=1000
     D360_MARKETING_SURCHARGE_PCT=7
     USD_BRL_RATE=5.30
     EXPECTED_DELIVERY_RATE=0.79


     # ================= FASE 2 (não usar ainda) =================
     ANTHROPIC_API_KEY=
     LLM_MODEL=
     ```


     4) app/core/config.py: classe Settings (pydantic-settings) com TODOS os campos acima, tipados (Literal
     para APP_ENV e WA_PROVIDER, SecretStr para segredos, time para janelas, list[str] para listas separadas
     por vírgula, Decimal para preços).
           Validações no boot:
           - WA_PROVIDER=meta exige META_ACCESS_TOKEN, META_PHONE_NUMBER_ID, META_WABA_ID, META_APP_SECRET,
     META_WEBHOOK_VERIFY_TOKEN.
           - WA_PROVIDER=d360 exige D360_API_KEY.
           - Propriedade is_d360_sandbox = "sandbox" in D360_BASE_URL.




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                         11 / 35
         - get_settings() com lru_cache.


     5) app/core/logging.py: structlog (console colorido em development, JSON em production), sempre
     mascarando tokens, senhas e chaves.


     6) app/core/db.py: async engine + async_sessionmaker + dependência get_session; Base declarativa
     (SQLAlchemy 2, Mapped[]); naming convention para constraints.


     7) app/main.py: create_app() com lifespan, CORS liberado só para FRONTEND_ORIGIN, routers vazios por
     enquanto, GET /health que retorna {status, env, provider, sandbox, db: ok|erro} (faz SELECT 1; sandbox =
     provider mock, ou d360 com is_d360_sandbox, ou meta com META_IS_TEST_NUMBER), handlers de erro
     padronizados {error: {code, message, details}}.


     8) Estrutura de pacotes vazia, com __init__.py:
     app/{core,models,schemas,api/routes,providers,services,webhooks,workers}, scripts/,
     tests/{unit,integration,fixtures/webhooks}.


     9) tests/conftest.py: usa TEST_DATABASE_URL; fixture de sessão async; fixture de client
     (httpx.AsyncClient com ASGITransport); por enquanto cria/derruba o schema com Base.metadata (B02 troca
     para alembic). Teste tests/unit/test_config.py (validações por provedor) e
     tests/integration/test_health.py.


     10) Atualize o Makefile se necessário e o README do backend com: python3.12 -m venv .venv; source
     .venv/bin/activate; pip install -r requirements-dev.txt; cp .env.example .env.


     Critérios de aceite: make venv funciona; make api sobe em :8000; GET /health retorna db "ok"; make test e
     make lint verdes.



 Como validar (você):

    cp backend/.env.example backend/.env                 # edite a senha do Postgres
    make db-up && make venv && make test && make api
    curl -s localhost:8000/health




 B02 — Modelo de dados e migrações (Alembic)
 Objetivo: todas as tabelas da Fase 1, com constraints que garantem as regras de negócio no próprio banco.
 Conceitos: a idempotência mora numa constraint UNIQUE , não em um if no código; enum como texto com
 CHECK (evita ALTER TYPE doloroso no Postgres); o índice certo deixa a fila rápida.


     PROMPT — copie este bloco para o Claude Code
     TAREFA B02 — Modelos SQLAlchemy 2 + Alembic. Leia CLAUDE.md e o Apêndice B do PRD; onde este prompt
     divergir, vale este prompt.


     Regras gerais:
     - SQLAlchemy 2 tipado (Mapped, mapped_column). PK id BIGINT identity. created_at/updated_at timestamptz
     com default now().
     - Enums como sqlalchemy.Enum(..., native_enum=False, create_constraint=True, length=32) a partir de
     enum.StrEnum em app/models/enums.py.




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                  12 / 35
     - Um arquivo por agregado em app/models/ e um __init__ que importa todos (para o autogenerate).


     Tabelas:
     1) users: email (unique, lower), password_hash, name, role (admin|analyst|operator), is_active.
     2) contacts: phone_e164 (unique; só dígitos, ex. 5521999998888), wa_id (index, nullable), name,
     attributes JSONB default {}, opt_in_status (unknown|opted_in|opted_out), opt_in_source, opt_in_at,
     opted_out_at, last_inbound_at, last_marketing_sent_at.
     3) suppressions: phone_e164 (unique), reason (opt_out|undeliverable|marketing_opt_out|manual), source
     (button|keyword|webhook_error|manual|import), note.
     4) templates: provider (mock|meta|d360), name, language, category (MARKETING|UTILITY|AUTHENTICATION),
     status (APPROVED|PENDING|REJECTED|PAUSED|DISABLED|IN_APPEAL|UNKNOWN), parameter_format
     (POSITIONAL|NAMED), components JSONB, body_text, header_type (NONE|TEXT|IMAGE|VIDEO|DOCUMENT),
     header_param_count, body_param_count, body_param_names JSONB, buttons JSONB (lista {index,type,text}),
     provider_template_id, quality, rejected_reason, synced_at. UNIQUE(provider, name, language).
     5) campaigns: name, description, status (draft|scheduled|running|paused|completed|cancelled),
     wa_provider, scheduled_at, started_at, finished_at, rate_per_second (numeric), send_window_start/end
     (time, nullable = usa .env), button_outcomes JSONB (ex. {"0":"interest","1":"rejection","2":"opt_out"}),
     budget_cap_usd, estimated_cost_usd, created_by (FK users), approved_by (FK users, nullable),
     pause_reason.
     6) campaign_recipients (É A FILA): campaign_id FK, contact_id FK, template_id FK, params JSONB (lista
     para POSITIONAL ou dict para NAMED), header_media_url, status
     (draft|skipped|queued|sending|sent|delivered|read|failed|deferred|suppressed|cancelled|unknown),
     validation_errors JSONB, wamid (unique, nullable), wa_id, attempts int, deferred_count int,
     next_attempt_at, locked_at, last_error_code int, last_error_title, last_error_detail, endpoint_used
     (messages|marketing_messages|mock), sent_at, delivered_at, read_at, failed_at, replied_at, outcome
     (nullable: interest|rejection|sale|opt_out|photos|other), pricing_category, billable bool, cost_usd
     numeric(12,6).
         UNIQUE(campaign_id, contact_id). Índice parcial para a fila: (next_attempt_at, id) WHERE status IN
     ('queued','deferred'). Índice em (campaign_id, status).
     7) conversations: contact_id (unique — um número de negócio = uma conversa por contato), last_inbound_at,
     window_expires_at, last_message_at, unread_count, assigned_user_id (nullable).
     8) messages: wamid (unique, nullable), conversation_id FK, contact_id FK, campaign_recipient_id FK
     nullable, direction (in|out), origin (api|app_echo|history|mock), type
     (text|template|button|interactive|image|...|unknown), body text, payload JSONB, status (nullable),
     status_updated_at, wa_timestamp timestamptz.
     9) outcomes: campaign_recipient_id FK nullable, conversation_id FK, contact_id FK, type
     (interest|rejection|sale|opt_out|photos|other), source (button|keyword|manual|llm|coupon), value_brl
     numeric nullable, note, created_by nullable.
     10) webhook_events: body_sha256 (unique), provider, received_at, headers JSONB (sem
     Authorization/assinatura), payload JSONB, processed_at, attempts int, error text. Índice parcial WHERE
     processed_at IS NULL.
     11) system_status: key (PK text), value JSONB, updated_at. (Heartbeat do worker, último webhook,
     alertas.)
     12) audit_logs: user_id nullable, action, entity, entity_id, data JSONB.


     Alembic:
     - alembic init -t async (em backend/), env.py lendo DATABASE_URL de Settings e target_metadata =
     Base.metadata.
     - Primeira migração autogerada "initial schema"; revise o arquivo (enums/checks/índices parciais) antes
     de aplicar.
     - conftest passa a rodar alembic upgrade head no banco de teste (uma vez por sessão) e limpar as tabelas




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                  13 / 35
     entre testes (TRUNCATE ... RESTART IDENTITY CASCADE).


     Testes (tests/integration/test_models.py):
     - UNIQUE(campaign_id, contact_id) impede duplicata.
     - Enum inválido é rejeitado pelo CHECK.
     - upgrade → downgrade → upgrade funciona.


     Ao final, mostre o diagrama das tabelas em Mermaid (erDiagram) em docs/modelo_dados.md.



 Como validar (você): make migrate && make test , depois make db-psql e \dt (12 tabelas). Abra
 docs/modelo_dados.md .




 B03 — Autenticação, papéis e auditoria
 Objetivo: login com JWT, três papéis e registro de quem aprovou cada campanha.
 Conceitos: disparar mensagem custa dinheiro e reputação, então aprovação exige papel; a auditoria responde
 "quem mandou isso?".

     PROMPT — copie este bloco para o Claude Code
     TAREFA B03 — Auth. Leia CLAUDE.md.


     1) app/core/security.py: hash/verify com pwdlib (argon2); create_access_token/decode com PyJWT HS256
     (sub=user_id, role, exp por JWT_EXPIRES_MINUTES).
     2) app/api/deps.py: get_current_user (OAuth2PasswordBearer tokenUrl=/auth/token), require_roles(*roles).
         Papéis: admin (tudo), analyst (cria/aprova/inicia campanha, importa, sincroniza templates), operator
     (inbox e marcação de desfechos; só leitura de campanhas).
     3) Rotas app/api/routes/auth.py: POST /auth/token (form OAuth2), GET /auth/me. Rotas
     app/api/routes/users.py (admin): GET /users, POST /users, PATCH /users/{id} (ativar/desativar, papel).
     4) app/services/audit.py: log_action(session, user, action, entity, entity_id, data).
     5) scripts/create_admin.py: cria ou atualiza o admin a partir de ADMIN_EMAIL/ADMIN_PASSWORD/ADMIN_NAME
     (idempotente). Alvo make admin.
     6) Rate limit simples no /auth/token (5 tentativas/minuto por IP, em memória) para evitar força bruta.
     7) Testes: login ok/erro, token expirado, require_roles bloqueando operator em rota de analyst,
     create_admin idempotente.
     Critérios: /docs mostra o cadeado e o fluxo funciona pelo Swagger.



 Como validar (você): make admin , abra localhost:8000/docs , clique em Authorize, faça login e teste GET
 /auth/me .




 B04 — Camada de provedores WhatsApp (mock · meta · d360)
 Objetivo: uma única interface para enviar templates, texto, listar templates e cadastrar webhook. Três
 implementações. Erros classificados por tipo de reação.
 Conceitos: a Cloud API é a mesma para todos e só a "tomada" muda; o payload é construído uma vez e
 compartilhado; cada código de erro mapeia para uma reação (tentar de novo, adiar, suprimir, falhar, pausar).

     PROMPT — copie este bloco para o Claude Code




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                  14 / 35
     TAREFA B04 — Camada de provedores. Leia CLAUDE.md, seção 3 (D1, D3, D4) e o Apêndice 13.1 (erros) e 13.2
     (payloads) do PROMPTS_CLAUDE_CODE.md.


     1) app/providers/types.py (dataclasses ou modelos Pydantic):
         - SendTemplateRequest: to (dígitos), template_name, language, category, parameter_format, body_params
     (list[str] | dict[str,str]), header (None | {type: text|image|video|document, value}), buttons
     (list[{index:int, payload:str}]), callback_data (str ≤ 512).
         - SendTextRequest: to, body, reply_to_wamid (opcional).
         - SendResult: ok, wamid, wa_id, http_status, endpoint_used (messages|marketing_messages|mock), error:
     ProviderError | None, raw (dict).
         - ProviderError: code (int|None), title, message, details, http_status, kind (ErrorKind).
         - ErrorKind (StrEnum): RETRYABLE, DEFER_24H, SUPPRESS_CONTACT, RECIPIENT_FATAL, TEMPLATE_FATAL,
     ACCOUNT_FATAL, UNKNOWN.
         - ProviderTemplate: name, language, category, status, parameter_format, components (raw),
     provider_template_id, quality, rejected_reason.


     2) app/providers/errors.py: tabela configurável código → ErrorKind exatamente como no Apêndice 13.1.
     Código não mapeado → UNKNOWN (o worker trata como RECIPIENT_FATAL e loga warning). HTTP
     5xx/timeout/conexão → RETRYABLE. Função parse_error(http_status, body) → ProviderError, lendo o formato
     {"error": {"code", "message", "type", "error_data": {"details"}}}.


     3) app/providers/payload.py: build_template_payload(req) → dict no formato Cloud API:
         {"messaging_product":"whatsapp","recipient_type":"individual","to":..., "type":"template",
          "biz_opaque_callback_data": callback_data,
          "template":{"name":..., "language":{"code":...}, "components":[header?, body?, buttons...]}}
         - body POSITIONAL: {"type":"body","parameters":[{"type":"text","text":v},...]}; NAMED: inclua
     "parameter_name".
         - header image/video/document: {"type":"header","parameters":[{"type":"image","image":{"link":url}}]};
     header text: {"type":"text","text":v}.
         - botões quick reply: {"type":"button","sub_type":"quick_reply","index":"<i>","parameters":
     [{"type":"payload","payload":p}]}.
         - Omitir componentes sem parâmetros.
         sanitize_param(v): troca \n e \t por espaço, colapsa 4+ espaços, strip, limita a 1024 chars. Retorna
     (valor, foi_alterado).
         build_text_payload(req) para texto livre (com "context":{"message_id":...} se reply_to_wamid).


     4) app/providers/base.py: Protocol WhatsAppProvider com: name; async send_template(req) → SendResult;
     async send_text(req) → SendResult; async list_templates() → list[ProviderTemplate]; async
     set_webhook(url, basic_user, basic_pass) → None; async health_check() → dict. Implementações recebem um
     httpx.AsyncClient injetado (timeout 15 s).


     5) app/providers/meta_cloud.py (MetaCloudProvider):
         - Envio: POST {META_GRAPH_BASE_URL}/{META_GRAPH_VERSION}/{META_PHONE_NUMBER_ID}/messages com
     Authorization: Bearer {META_ACCESS_TOKEN}. Se META_USE_MARKETING_MESSAGES_API=true e categoria MARKETING,
     usar /marketing_messages.
         - Resposta de sucesso: {"messages":[{"id":"wamid..."}], "contacts":[{"input":..., "wa_id":...}]} →
     wamid e wa_id.
         - list_templates: GET /{ver}/{META_WABA_ID}/message_templates?
     fields=name,status,category,language,components,parameter_format,quality_score,rejected_reason&limit=100,
     seguindo paging.next.
         - set_webhook: levanta NotSupported com instruções (o webhook da Meta direta é configurado no App




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                   15 / 35
     Dashboard). Crie também subscribe_app_to_waba(): POST /{ver}/{META_WABA_ID}/subscribed_apps.
         - health_check: GET /{ver}/{META_PHONE_NUMBER_ID}?
     fields=display_phone_number,verified_name,quality_rating.


     6) app/providers/d360.py (D360Provider):
         - Header D360-API-KEY: {D360_API_KEY}. Envio em {D360_BASE_URL}{D360_MESSAGES_PATH}.
         - Se categoria MARKETING, D360_USE_MARKETING_MESSAGES_API=true e NÃO for sandbox: POST
     {D360_BASE_URL}/marketing_messages com o mesmo payload + template.language.policy="deterministic". Se der
     erro 4xx indicando conta não habilitada (não há código documentado: trate qualquer 4xx não mapeado vindo
     do /marketing_messages) e D360_MM_FALLBACK_TO_MESSAGES=true, reenvie UMA vez por /messages e marque
     endpoint_used="messages" (o custo terá +7%).
         - list_templates: GET {D360_BASE_URL}/v1/configs/templates (campo waba_templates). No sandbox, retorne
     a lista fixa de app/providers/d360_sandbox_templates.py (disclaimer, first_welcome_messsage,
     interactive_template_sandbox — confira na doc da 360dialog o idioma e a estrutura e documente a fonte no
     arquivo).
         - set_webhook: POST {D360_BASE_URL}/v1/configs/webhook com {"url": url, "headers": {"Authorization":
     "Basic <base64 user:pass>"}}; no sandbox envie só {"url": url}.
         - health_check: chama list_templates e retorna ok/erro.


     7) app/providers/mock.py (MockProvider) — essencial para desenvolver sem custo:
         - send_template/send_text: gera wamid "wamid.MOCK.<uuid4hex>" e wa_id = to. Falhas determinísticas
     pelo final do número: ...0000 → 131026; ...1111 → 131049; ...2222 → 130429 (só na 1ª tentativa); ...3333
     → 132000. Senão, sucesso.
         - Após cada sucesso, agenda (asyncio.create_task) a emissão de webhooks simulados NO FORMATO DA META
     (Apêndice 13.2): sent; delivered com prob. MOCK_DELIVERY_RATE (senão failed 131026 ou 131049 conforme as
     taxas); read com prob. MOCK_READ_RATE; resposta com prob. MOCK_REPLY_RATE (sorteia entre: clicar no botão
     0, clicar no botão 1, texto "Quero sim!", texto "SAIR"). O payload do botão deve ecoar o payload enviado.
     Inclua biz_opaque_callback_data e pricing {billable:true, pricing_model:"PMP", category:"marketing"} nos
     status.
         - Emissão (só se MOCK_EMIT_WEBHOOKS=true; o endpoint de webhook só existe a partir do B09): POST para
     MOCK_WEBHOOK_TARGET com header X-Mock-Token = WEBHOOK_BASIC_PASS, com atraso MOCK_WEBHOOK_DELAY_SECONDS
     entre eventos. Em testes, permita injetar um emissor que chama uma função local em vez de HTTP.
         - list_templates: retorna 3 templates demo pt_BR APROVADOS:
           a) convite_evento_fotos — MARKETING, header IMAGE, body "Oi, {{1}}! Separamos as fotos do evento na
     {{2}} pra você. Passa na Cluster do Shopping Leblon até {{3}} pra retirar e conhecer as novidades.",
     botões quick reply ["Quero minhas fotos", "Agora não", "Parar promoções"].
           b) oferta_produto — MARKETING, sem header, body "{{1}}, chegou {{2}} na Cluster com condição
     especial até {{3}}. Quer que a gente separe um pra você?", botões ["Quero!", "Não, obrigado", "Parar
     promoções"].
           c) reativacao_cliente — MARKETING, body "Oi, {{1}}! Faz tempo que você não passa na Cluster. Tem
     novidade esperando por você.", botões ["Quero saber", "Parar promoções"].
         - set_webhook: no-op; health_check: ok.


     8) app/providers/factory.py: get_provider(settings, client) conforme WA_PROVIDER; dependência FastAPI.


     9) scripts/send_test.py (CLI, argparse) — teste manual com o provedor do .env:
         python -m scripts.send_test --to 5521999998888 --template hello_world --lang en_US [--param "Ana" ...]
     [--header-image URL] [--button-payload "x"]
         Imprime o payload enviado (com segredos mascarados) e o SendResult. Alvo: make send-test ARGS="...".


     10) Testes (respx, nenhum acesso real):




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                   16 / 35
         - payload: posicional, nomeado, header imagem, botões, sanitização.
         - meta: sucesso (extrai wamid/wa_id), erro 131049 → DEFER_24H, 131026 → SUPPRESS_CONTACT, 130429 →
     RETRYABLE, 190 → ACCOUNT_FATAL, timeout → RETRYABLE, uso de /marketing_messages com a flag.
         - d360: header correto, /marketing_messages com fallback para /messages, sandbox usa /v1/messages e
     lista fixa.
         - mock: falhas determinísticas pelos finais de número.
     Critérios: make test e make lint verdes; README do backend explica como rodar send_test com cada
     provedor.



 Como validar (você):

    # 1) mock (sem internet)
    WA_PROVIDER=mock make send-test ARGS="--to 5521999990000 --template oferta_produto --lang pt_BR --param
    Ana --param 'JBL Flip' --param sexta"
    # 2) número de TESTE da Meta (gratuito; destino precisa estar na lista de até 5)
    WA_PROVIDER=meta make send-test ARGS="--to 55219XXXXXXXX --template hello_world --lang en_US"
    # 3) sandbox 360dialog (só para o seu número)
    WA_PROVIDER=d360 make send-test ARGS="--to 55219XXXXXXXX --template disclaimer --lang en"



 O 2 e o 3 devem chegar no seu WhatsApp. Este é o primeiro marco real.



 B05 — Templates: sincronização, análise e preview
 Objetivo: o sistema conhece os templates aprovados, sabe quantas variáveis cada um tem e renderiza o
 preview.
 Conceitos: um template é um contrato (parâmetros em número e formato fixos); validar contra o contrato
 antes de enfileirar evita os erros 132000/132012 em massa.

     PROMPT — copie este bloco para o Claude Code
     TAREFA B05 — Templates. Leia CLAUDE.md.


     1) app/services/templates.py:
         - parse_components(components) → header_type, header_param_count, body_text, body_param_count,
     body_param_names (NAMED), buttons [{index, type, text}]. Suporte {{1}} e {{nome}}.
         - sync_templates(session, provider) → upsert por (provider, name, language); marca synced_at;
     templates que sumiram no provedor ficam com status UNKNOWN (não apagar, pois campanhas antigas
     referenciam).
         - render_preview(template, params, header_value) → {header:{type,value}, body: texto com variáveis
     aplicadas, footer, buttons:[text]}; usa sanitize_param do provider.
         - validate_params(template, params, header_value) → lista de erros em português (quantidade, nomes
     faltando, header de mídia sem URL, URL não https, parâmetro vazio).
     2) Seed: na inicialização, se WA_PROVIDER=mock e não houver templates, sincroniza os 3 demo do
     MockProvider. Para d360 sandbox, o sync usa a lista fixa.
     3) Rotas app/api/routes/templates.py: GET /templates (filtros status, category, provider), GET
     /templates/{id}, POST /templates/sync (analyst+), POST /templates/{id}/preview {params, header_value} →
     render + erros.
     4) Testes: parse de template com header imagem + 3 variáveis + 3 botões; NAMED; preview; validação; sync
     idempotente; template removido vira UNKNOWN.




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                  17 / 35
 Como validar (você): POST /templates/sync com WA_PROVIDER=meta deve trazer o hello_world (e outros da
 WABA de teste). Com mock , os 3 demo. Teste o preview pelo Swagger.

     Se quiser templates próprios no número de teste da Meta, crie no WhatsApp Manager da WABA de teste.
     Se a Meta não permitir na conta de teste, siga com hello_world + mock.



 B06 — Contatos, normalização de telefone BR, opt-in e supressão
 Objetivo: identidade de contato confiável e lista de supressão global.
 Conceitos: o telefone digitado não é a identidade no WhatsApp, o wa_id é; opt-out é global, imediato e vale
 para todas as campanhas futuras.

     PROMPT — copie este bloco para o Claude Code

     TAREFA B06 — Contatos. Leia CLAUDE.md (regra dos números BR).


     1) app/services/phone.py (phonenumbers, região padrão BR):
         - normalize_phone(raw) → "55DDXXXXXXXXX" (só dígitos) ou erro em português ("telefone inválido",
     "falta DDD", "fixo sem WhatsApp provável" como aviso, não erro).
         - br_variants(digits) → {com 9º dígito, sem 9º dígito} para celulares BR (55 + DDD + 9 + 8 dígitos ⇄
     55 + DDD + 8 dígitos).
         - Testes com: (21) 99743-6706, 21997436706, +55 21 99743-6706, 5521997436706, 552197436706, número de
     10 dígitos sem 9, entrada com letras.
     2) app/services/contacts.py:
         - upsert_contact(phone, name, attributes, opt_in) por phone_e164; não sobrescrever opt_out com opt_in
     vindo de importação (opt-out vence).
         - find_contact_by_wa(wa_id): procura por contacts.wa_id e, se não achar, por phone_e164 em
     br_variants(wa_id).
         - opt_out(contact, source): seta opted_out, insere suppression, audit.
         - is_suppressed(phone) considerando as variantes BR.
     3) app/services/csv_import.py (reutilizado em B07):
         - read_csv(bytes) com detecção de encoding (utf-8-sig → latin-1) e delimitador (csv.Sniffer entre , ;
     \t), máx. 20.000 linhas e 5 MB.
         - parse_opt_in(valor): sim/s/yes/y/1/true/x/opt-in → True; não/n/no/0/false → False; vazio → None.
     4) Rotas app/api/routes/contacts.py:
         - POST /contacts/import (multipart: file + mapping JSON {phone_col, name_col?, opt_in_col?,
     attribute_cols?: [..]}) → {created, updated, skipped, invalid:[{row, phone, reason}]}.
         - GET /contacts (q, opt_in_status, suppressed, page, page_size), GET /contacts/{id}, PATCH
     /contacts/{id}, POST /contacts/{id}/opt-out.
         - GET /suppressions, POST /suppressions {phone, reason, note}, DELETE /suppressions/{id} (admin;
     registra audit).
     5) Testes cobrindo as variantes BR, a precedência do opt-out e a importação com ; e latin-1.



 Como validar (você): importe um CSV com 5 linhas (inclua uma inválida e uma com ; ) pelo Swagger e confira
 o relatório.




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                   18 / 35
 B07 — Campanhas: destinatários, validação, preview, custo e máquina de estados
 Objetivo: do CSV do Arede a uma campanha validada, com preview por linha, custo estimado e checagem de
 limite, pronta para iniciar.
 Conceitos: só entra na fila o que é válido; campanha é uma máquina de estados com transições explícitas; o
 significado dos botões é definido por campanha.

     PROMPT — copie este bloco para o Claude Code
     TAREFA B07 — Campanhas. Use o modo de planejamento: mostre o plano antes de codar. Leia CLAUDE.md e o
     Apêndice 13.3 (formato do CSV).


     1) Máquina de estados (app/services/campaign_state.py) com transições permitidas:
         draft → scheduled | running | cancelled; scheduled → running | paused | cancelled; running → paused |
     completed | cancelled; paused → running | cancelled.
         Qualquer outra transição → erro 409 em português. Toda transição gera audit_log.


     2) Rotas app/api/routes/campaigns.py (analyst+ para escrita; operator lê):
         - POST /campaigns {name, description?, rate_per_second?, send_window_start?, send_window_end?,
     budget_cap_usd?, button_outcomes?} → draft.
         - GET /campaigns (lista com contadores por status de destinatário), GET /campaigns/{id}, PATCH
     /campaigns/{id} (só em draft).
         - POST /campaigns/{id}/recipients (multipart: file + mapping JSON) — mapping:
           {phone_col, name_col?, opt_in_col?, template: {mode:"fixed", template_id} | {mode:"column", column,
     language_column?},
             params: {mode:"positional", columns:[...]} | {mode:"named", map:{nome_var: coluna}}, fixed_params?:
     {index|nome: valor},
             header_media_col? | header_media_fixed?, attribute_cols?: [...]}
           Para cada linha: normaliza telefone, upsert de contato (B06), resolve template, monta params,
     sanitiza, valida e cria campaign_recipient:
              válido → status draft; inválido → status skipped com validation_errors (lista de {code, message}).
           Regras de validação (códigos estáveis): INVALID_PHONE, NO_OPT_IN (opt_in_status ≠ opted_in),
     SUPPRESSED, DUPLICATE_IN_CAMPAIGN, TEMPLATE_NOT_FOUND, TEMPLATE_NOT_APPROVED, PARAM_COUNT_MISMATCH,
     PARAM_EMPTY, HEADER_MEDIA_MISSING, FREQUENCY_CAP (marketing para o mesmo contato há <
     MARKETING_FREQUENCY_CAP_DAYS dias), PARAM_SANITIZED (aviso, não bloqueia).
           Reenvio do mesmo arquivo é idempotente (UNIQUE campaign_id+contact_id: atualiza a linha em
     draft/skipped).
           Resposta: {total, valid, skipped, by_reason:{code:count}, sample_invalid:[até 50]}.
         - GET /campaigns/{id}/recipients?status=&q=&page= ; GET /campaigns/{id}/recipients/export.csv
     (inválidos com motivo).
         - GET /campaigns/{id}/preview?recipient_id= (ou ?index=n) → render_preview do B05 + dados do contato.
         - GET /campaigns/{id}/estimate → {valid, by_category, expected_delivered (× EXPECTED_DELIVERY_RATE),
     cost_usd_expected, cost_usd_max, cost_brl_expected (× USD_BRL_RATE), surcharge_note (se d360 sem MM API),
     messaging_limit: {limit, used_last_24h, available_now, days_needed}, budget_ok}.
         - POST /campaigns/{id}/start {scheduled_at?: datetime} → valida que há ≥1 válido, que template(s)
     seguem APPROVED e que budget_cap (se houver) cobre cost_usd_max; draft→queued (next_attempt_at =
     scheduled_at ou agora); campanha → scheduled ou running; approved_by = usuário.
         - POST /campaigns/{id}/pause {reason?} | /resume | /cancel (cancel: queued/deferred → cancelled).
     3) app/services/pricing.py: price_for(category, provider, endpoint_used) usando PRICE_MARKETING_USD /
     PRICE_UTILITY_USD / PRICE_SERVICE_USD, com a sobretaxa D360_MARKETING_SURCHARGE_PCT quando provider=d360,
     categoria MARKETING e endpoint_used="messages"; mensagens de serviço só custam acima de
     FREE_SERVICE_MESSAGES_PER_MONTH no mês; provider mock calcula como se fosse d360 sem sobretaxa (para




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                   19 / 35
     simular custo); to_brl() com USD_BRL_RATE.
     4) app/services/messaging_limit.py: used_last_24h(session) = contatos distintos com template enviado
     (sent_at) nas últimas 24h; available = MESSAGING_LIMIT_24H − used.
     5) Arquivo docs/exemplos/campanha_exemplo.csv com 10 linhas fictícias no formato do Apêndice 13.3 (inclua
     2 inválidas de propósito e números terminados em 0000/1111 para exercitar o mock).
     6) Testes: cada regra de validação; idempotência do upload; estimativa (bate com cálculo manual);
     transições válidas e inválidas; start bloqueado sem válidos ou com template não aprovado; cancel.



 Como validar (você): pelo Swagger: criar campanha → subir docs/exemplos/campanha_exemplo.csv → ver o
 relatório → preview → estimate . Ainda não inicie (o worker vem no B08).



 B08 — Worker de envio em massa
 Objetivo: o coração da Fase 1. Envia a fila com ritmo controlado, sem duplicar, reagindo a cada tipo de erro,
 respeitando janela e limite de 24h, e sobrevivendo a reinícios.
 Conceitos: SKIP LOCKED permite vários workers sem conflito; idempotência = constraint + estado sending +
 unknown em vez de reenviar; o ritmo vem de um token bucket; o encerramento é gracioso.


     PROMPT — copie este bloco para o Claude Code
     TAREFA B08 — Worker. Use o modo de planejamento. Leia CLAUDE.md (regras 4, 6, 7) e o Apêndice 13.1.


     1) app/workers/run.py: python -m app.workers.run. Sobe, com asyncio.TaskGroup:
         - scheduler_loop (a cada 5 s): scheduled → running quando scheduled_at ≤ agora; running → completed
     quando não restar recipient em queued|sending|deferred; recupera linhas presas: status 'sending' com
     locked_at < agora − STALE_SENDING_MINUTES → 'unknown' (NUNCA reenvia).
         - sender_loop (a cada WORKER_POLL_SECONDS).
         - event_loop: placeholder que só loga (B10 implementa).
         - heartbeat_loop (15 s): system_status["worker_heartbeat"] = {at, pid, version}.
         - Encerramento gracioso em SIGINT/SIGTERM: termina o envio em curso; linhas reivindicadas e não
     enviadas voltam para queued.


     2) sender_loop:
         a) Para cada campanha running: se fora da janela (APP_TIMEZONE, SEND_WINDOW_DAYS e janela da campanha
     ou do .env) → pula.
         b) Limite de 24h: available = MESSAGING_LIMIT_24H − used_last_24h. Se ≤ 0 → pula e grava
     system_status["messaging_limit"] com o próximo horário provável.
         c) Reivindica até min(WORKER_BATCH_SIZE, available):
             UPDATE campaign_recipients SET status='sending', locked_at=now(), attempts=attempts+1
             WHERE id IN (SELECT r.id FROM campaign_recipients r JOIN campaigns c ON c.id=r.campaign_id
                              WHERE c.status='running' AND r.status IN ('queued','deferred') AND r.next_attempt_at
     <= now()
                              ORDER BY r.next_attempt_at, r.id LIMIT :n FOR UPDATE OF r SKIP LOCKED)
             RETURNING ...
         d) Para cada linha: re-checa supressão (variantes BR) → 'suppressed'; monta SendTemplateRequest:
             callback_data = f"r:{recipient.id}"; botões quick reply do template com payload
     f"r{recipient.id}|b{index}".
             Respeita um token bucket (rate = min(campanha.rate_per_second, SEND_RATE_PER_SECOND)).
         e) Trata o resultado por ErrorKind:
             - ok → status 'sent', wamid, wa_id (salva também em contacts.wa_id), sent_at, endpoint_used; cria




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                       20 / 35
     messages(out, origin api|mock, type template, body = texto renderizado); contacts.last_marketing_sent_at
     se MARKETING.
             - RETRYABLE → 'queued', next_attempt_at = agora + RETRY_BASE_SECONDS × 2^(attempts−1) + jitter(0–10
     s); se attempts ≥ MAX_SEND_ATTEMPTS → 'failed'.
             - DEFER_24H → se deferred_count = 0: 'deferred', deferred_count = 1, next_attempt_at = agora +
     DEFER_131049_HOURS; senão 'failed'.
             - SUPPRESS_CONTACT → 'failed' + suppression (reason undeliverable ou marketing_opt_out para
     131050).
             - RECIPIENT_FATAL / UNKNOWN → 'failed' (UNKNOWN loga warning com o código).
             - TEMPLATE_FATAL → 'failed'; se 3 erros de template seguidos na campanha → pausa a campanha
     (pause_reason) e grava alerta em system_status["alerts"].
             - ACCOUNT_FATAL → devolve a linha para 'queued' (attempts−1), pausa a campanha com o motivo e grava
     alerta.
             Sempre grava last_error_code/title/detail.
         f) Cada linha é atualizada na sua própria transação curta. A chamada HTTP NUNCA fica dentro de
     transação aberta.


     3) Logs estruturados por envio: campaign_id, recipient_id, to (mascarado: 5521*****6706), result, code,
     latency_ms.


     4) Testes (WA_PROVIDER=mock com emissor de webhooks desligado):
         - 300 destinatários: todos 'sent' exceto os finais 0000 (failed + supressão), 1111 (deferred) e 2222
     (sent na 2ª tentativa).
         - Dois workers concorrentes no mesmo banco → zero envios duplicados (contar chamadas ao provider por
     recipient).
         - Janela fechada → nada enviado. Limite 24h = 5 → só 5 enviados.
         - pause no meio → para de reivindicar; resume → continua.
         - Linha 'sending' antiga → 'unknown', não reenviada.
         - TEMPLATE_FATAL 3× → campanha pausada.
         - Ritmo: 20 envios com rate 10/s levam ≥ ~1,9 s.


     Critério de aceite final (manual): com WA_PROVIDER=meta, uma campanha com 2–5 destinatários da lista de
     teste usando hello_world chega nos celulares, e cada recipient fica 'sent' com wamid.



 Como validar (você), o marco da Etapa 1:

    make api          # terminal 1
    make worker       # terminal 2
    # Swagger: criar campanha → subir CSV → start → acompanhar GET /campaigns/{id}



       1. Com mock ( WA_PROVIDER=mock ): use o CSV de exemplo; veja os status mudarem e os finais 0000/1111
          falharem como esperado.
       2. Com meta ( WA_PROVIDER=meta ): um CSV com seus 2–5 números de teste e hello_world (sem variáveis).
          As mensagens chegam no WhatsApp.




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                  21 / 35
 8. Etapa 2 — Frontend: disparo pela interface (F01–F04)
     Pré-requisito: Etapa 1 concluída e a API rodando em :8000 .


 F01 — Bootstrap React + TypeScript, autenticação e layout
 Objetivo: app React com login, layout, cliente de API tipado a partir do OpenAPI e padrões de UI.
 Conceitos: tipos gerados do OpenAPI = um único contrato entre front e back; o estado do servidor fica no
 TanStack Query, não em useState espalhado.

     PROMPT — copie este bloco para o Claude Code
     TAREFA F01 — Bootstrap do frontend em frontend/. Leia CLAUDE.md.


     1) Vite + React + TypeScript (template react-ts). Instale e configure: react-router-dom, @tanstack/react-
     query (+ devtools em dev), tailwindcss (versão atual com o plugin oficial do Vite), shadcn/ui (init +
     componentes: button, input, label, card, table, badge, dialog, dropdown-menu, select, tabs, toast/sonner,
     form, skeleton, progress, alert, tooltip, sheet), react-hook-form, zod, @hookform/resolvers, papaparse (+
     tipos), recharts, date-fns (+ locale pt-BR), lucide-react, openapi-typescript (dev), vitest + @testing-
     library/react (dev), @playwright/test (dev).
     2) frontend/.env.example:
         VITE_API_URL=http://localhost:8000
         VITE_APP_NAME=Disparador WhatsApp · Cluster
         VITE_POLL_INTERVAL_MS=5000
     3) Script "gen:api": openapi-typescript $VITE_API_URL/openapi.json -o src/api/schema.d.ts. Cliente
     src/api/client.ts (fetch tipado com base no schema, injeta Bearer, 401 → logout e redirect /login, erro
     padrão {error:{code,message}} vira exceção com mensagem em português).
     4) Auth: src/auth/AuthProvider.tsx (token em memória + localStorage, /auth/me no boot), rota protegida,
     página /login (RHF + zod), logout. Ocultar itens de menu conforme o papel (admin/analyst/operator).
     5) Layout: sidebar com Campanhas, Nova campanha, Templates, Contatos, Inbox (desabilitado até F05),
     Configurações (até F06); topo com nome do usuário, provedor ativo (badge mock/meta/d360 lido de /health;
     "SANDBOX" em destaque quando não for produção).
     6) Utilitários pt-BR: formatDateTime (America/Sao_Paulo), formatUSD, formatBRL, formatPercent, maskPhone
     (5521*****6706 / (21) 99743-6706).
     7) Páginas vazias com título para cada rota. ErrorBoundary global e toasts.
     8) Makefile na raiz: fe-install, fe-dev, fe-build, fe-test já apontando para frontend/.
     9) Testes: vitest para os utilitários e para o redirecionamento do login.
     Critério: npm run dev abre em :5173, login funciona contra a API, o badge do provedor aparece.



 Como validar (você): make fe-install && make fe-dev , faça login com o admin do B03 e veja o badge MOCK
 ou META · SANDBOX.



 F02 — Templates e Contatos
 Objetivo: ver os templates sincronizados com preview estilo WhatsApp; importar e gerenciar contatos e
 supressões.

     PROMPT — copie este bloco para o Claude Code




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                  22 / 35
     TAREFA F02 — Páginas Templates e Contatos. Leia CLAUDE.md.


     1) Componente <WhatsAppBubble> reutilizável: renderiza header (texto ou imagem), corpo com quebras de
     linha e *negrito* do WhatsApp, rodapé, botões quick reply como chips e horário. Visual de balão verde-
     claro sobre fundo bege, parecido com o app.
     2) /templates: tabela (nome, idioma, categoria, status com badge colorido, nº de variáveis, header,
     botões, sincronizado em). Botão "Sincronizar" (analyst+) → POST /templates/sync com toast do resultado.
     Clique abre um Sheet com <WhatsAppBubble> e um formulário para preencher as variáveis e ver o preview ao
     vivo (POST /templates/{id}/preview, mostrando erros de validação).
     3) /contatos: busca, filtros (opt-in, suprimidos), paginação. Ação "Marcar opt-out". Importação: upload
     CSV → preview das 10 primeiras linhas com Papaparse → mapeamento de colunas (telefone, nome, opt-in,
     atributos) → POST /contacts/import → relatório (criados, atualizados, inválidos com motivo e botão
     "baixar inválidos").
     4) Aba "Supressões" em /contatos: lista, adicionar manual, remover (admin, com confirmação).
     5) Estados de carregamento (skeleton), vazio e erro em todas as listas.
     6) Testes: <WhatsAppBubble> (variáveis, negrito, botões) e o fluxo de mapeamento de colunas.



 Como validar (você): sincronize os templates e preencha as variáveis do convite_evento_fotos (mock) vendo
 o balão mudar.



 F03 — Assistente "Nova campanha" (do CSV ao disparo)
 Objetivo: cumprir o RNF-08: do CSV ao disparo em ≤ 3 telas e ≤ 5 minutos, sem ajuda.
 Conceitos: o assistente espelha a máquina de estados do backend; nada é enviado sem preview e
 confirmação explícita; o custo e o limite aparecem antes do clique.

     PROMPT — copie este bloco para o Claude Code
     TAREFA F03 — Assistente /campanhas/nova. Use o modo de planejamento. Leia CLAUDE.md e o Apêndice 13.3.


     Passos (stepper no topo, estado preservado ao voltar):
     1) Dados: nome, descrição, ritmo (msgs/s, padrão do .env), janela de envio (opcional), teto de orçamento
     (USD, opcional). Cria a campanha (POST /campaigns) ao avançar.
     2) Arquivo: upload do CSV (arrastar e soltar), preview das 10 primeiras linhas (Papaparse), contagem de
     linhas. Link "baixar modelo de CSV" (docs/exemplos/campanha_exemplo.csv servido pelo front como asset).
     3) Mapeamento:
         - telefone, nome, opt-in (selects das colunas, com auto-sugestão por nome: telefone/phone/celular,
     nome/name, opt_in/optin/consentimento).
         - Template: "um template para todos" (select dos APPROVED) OU "coluna do CSV".
         - Para cada variável do template ({{1}}, {{2}}… ou nomes): escolher coluna OU texto fixo.
         - Header de mídia (se o template tiver): coluna com URL OU URL fixa.
         - Botões quick reply do template → desfecho de cada um (Interesse, Rejeição, Fotos, Opt-out, Outro).
     Sugira automaticamente: textos com "parar"/"sair" → Opt-out; "não"/"agora não" → Rejeição; "foto" →
     Fotos; demais → Interesse.
         - Preview ao vivo da 1ª linha com <WhatsAppBubble> enquanto mapeia.
     4) Validação: envia arquivo + mapping (POST /campaigns/{id}/recipients); mostra válidos x pulados,
     gráfico de barras dos motivos (by_reason, com textos em português), tabela de amostra dos inválidos,
     botão "baixar inválidos". Permite voltar e corrigir o mapeamento (reenvio idempotente).
     5) Preview: navegação ‹ › entre destinatários válidos (GET /preview?index=n) mostrando o balão e os dados
     do contato. Botão "ver 5 aleatórios".




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                  23 / 35
     6) Revisão e disparo: cards com válidos, custo esperado e máximo (USD e BRL), aviso de sobretaxa quando
     houver, limite de 24h (disponível agora e dias necessários), janela de envio, ritmo. Opções "Enviar
     agora" ou "Agendar" (data/hora America/Sao_Paulo).
         Confirmação final num Dialog que exige DIGITAR o nome da campanha para habilitar o botão "Disparar N
     mensagens". Se o provedor ativo for mock, mostre "Simulação — nenhuma mensagem real será enviada".
         Após o start, redirecione para /campanhas/{id}.
     Regras: só analyst/admin acessam; todos os erros da API aparecem em português; nada de enviar sem passar
     pelo passo 6.
     Testes: vitest do reducer do assistente e do mapeamento automático; Playwright do caminho feliz com a API
     em mock (pode ficar marcado como e2e e rodar no Q01).



 Como validar (você): cronometre: suba o CSV de exemplo e dispare em mock. Meta do PRD: ≤ 5 minutos.
 Depois repita com WA_PROVIDER=meta e seus números de teste.



 F04 — Lista e detalhe de campanha (acompanhamento do envio)
 Objetivo: ver o envio progredir e controlar pausa, retomada e cancelamento. O funil completo entra no F05,
 depois do webhook.

     PROMPT — copie este bloco para o Claude Code
     TAREFA F04 — /campanhas e /campanhas/{id}. Leia CLAUDE.md.


     1) /campanhas: tabela (nome, status com badge, criada em, válidos, enviados, falhas, progresso %),
     filtros por status, botão "Nova campanha".
     2) /campanhas/{id}:
         - Cabeçalho: nome, status, provedor, quem aprovou e quando, janela, ritmo, ações
     Pausar/Retomar/Cancelar (com confirmação; respeita o papel) e motivo de pausa quando houver.
         - Progresso: barra (enviadas/válidas) e contadores por status (queued, sending, sent, delivered, read,
     failed, deferred, suppressed, unknown, cancelled). Polling a cada VITE_POLL_INTERVAL_MS só enquanto
     status for running ou scheduled.
         - Aba "Destinatários": tabela paginada com telefone mascarado, nome, status, tentativas, último erro
     (código + título em português), horários; filtros por status; exportar CSV.
         - Aba "Falhas": agrupadas por código (contagem, significado em português, ação recomendada) a partir
     dos dados dos destinatários.
         - Aba "Funil": placeholder "disponível após o webhook (F05)".
     3) Alerta visível no topo quando a campanha estiver pausada com pause_reason (ex.: erro de conta,
     template pausado). Os alertas globais do sistema entram no F06.
     4) Testes: componente de progresso e o polling liga/desliga.



 Como validar (você): dispare em mock 300 linhas (gere com o faker ou duplique o CSV) e veja o progresso;
 pause e retome no meio. Fim da Etapa 2: envio em massa pela interface funcionando.



 9. Etapa 3 — Backend: webhook, funil e inbox (B09–B12)

 B09 — Receptor de webhook (Meta · 360dialog · mock)
 Objetivo: receber todos os eventos com segurança, gravar bruto e responder rápido.


Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                  24 / 35
 Conceitos: o webhook é um log imutável: grava primeiro, processa depois; o mesmo evento pode chegar
 mais de uma vez (hash do corpo); a autenticação depende do provedor.

     PROMPT — copie este bloco para o Claude Code
     TAREFA B09 — Webhook. Leia CLAUDE.md (regra 5), D3 e o Apêndice 13.2.


     1) app/api/routes/webhooks.py:
         - GET /webhooks/whatsapp (verificação da Meta): se hub.mode == "subscribe" e hub.verify_token ==
     META_WEBHOOK_VERIFY_TOKEN → responde hub.challenge em text/plain; senão 403.
         - POST /webhooks/whatsapp: lê o corpo BRUTO (bytes) antes de qualquer parse; rejeita >
     WEBHOOK_MAX_BODY_BYTES (413).
           Autenticação conforme WA_PROVIDER:
              meta → header X-Hub-Signature-256 = "sha256=" + HMAC_SHA256(META_APP_SECRET, corpo);
     compare_digest; inválido → 401.
              d360 → se WEBHOOK_BASIC_USER/PASS definidos, exige Authorization Basic correspondente
     (compare_digest); senão aceita e loga warning (sandbox).
              mock → header X-Mock-Token == WEBHOOK_BASIC_PASS.
           Grava em webhook_events (body_sha256, provider, headers sem Authorization/assinatura, payload JSON)
     com INSERT ... ON CONFLICT (body_sha256) DO NOTHING; atualiza system_status["last_webhook_at"]; responde
     200 {"ok": true}.
           NENHUMA regra de negócio aqui. Meta de latência: < 100 ms.
     2) scripts/register_webhook.py (make register-webhook):
         - d360: provider.set_webhook(WEBHOOK_PUBLIC_URL + "/webhooks/whatsapp", WEBHOOK_BASIC_USER,
     WEBHOOK_BASIC_PASS) e mostra a resposta.
         - meta: chama subscribe_app_to_waba() e imprime o passo a passo do App Dashboard (Callback URL =
     WEBHOOK_PUBLIC_URL/webhooks/whatsapp; Verify token = META_WEBHOOK_VERIFY_TOKEN; assinar o campo
     "messages" e também "message_template_status_update").
         - mock: informa que não precisa.
     3) Fixtures em tests/fixtures/webhooks/ (formato Meta, Apêndice 13.2): status_sent.json,
     status_delivered.json, status_read.json, status_failed_131049.json, status_failed_131026.json,
     inbound_text.json, inbound_text_optout.json, inbound_button_reply.json, inbound_reply_with_context.json,
     template_status_update.json, smb_message_echo.json.
     4) Testes: challenge ok/403; assinatura válida/inválida; basic auth; mock token; idempotência (mesmo
     corpo 2× → 1 linha); corpo grande → 413; tempo de resposta medido < 100 ms (média em 50 requisições
     locais).



 Como validar (você), número de teste da Meta:

    make api && make ngrok                    # em terminais separados
    make register-webhook                     # imprime o passo a passo do App Dashboard
    # No App Dashboard: WhatsApp → Configuration → Callback URL + Verify token → Verificar e salvar → assinar
    "messages"
    # Responda do seu celular ao número de teste → confira em make db-psql: SELECT count(*) FROM
    webhook_events;




 B10 — Processador de eventos (status, respostas, opt-out, atribuição)
 Objetivo: transformar eventos brutos em estado de negócio: status das mensagens, custo real, respostas
 atribuídas à campanha, desfechos por botão e opt-out.


Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                   25 / 35
 Conceitos: status é monotônico (não regride); eventos chegam fora de ordem e duplicados; a atribuição
 segue uma hierarquia de evidências (contexto > payload do botão > último envio).

     PROMPT — copie este bloco para o Claude Code
     TAREFA B10 — Processador de eventos no worker (substitui o placeholder event_loop do B08). Use o modo de
     planejamento. Leia CLAUDE.md (regras 6 e números BR) e o Apêndice 13.2.


     1) app/webhooks/parser.py: parse(payload) → lista de eventos tipados:
         StatusEvent(wamid, status, timestamp, recipient_wa_id, callback_data, pricing{billable, category},
     errors[{code,title,message,details}]),
         InboundMessageEvent(wamid, from_wa_id, profile_name, timestamp, type, text, button_payload,
     button_text, interactive_reply_id, context_wamid, raw),
         TemplateStatusEvent(name, language, event, reason), EchoEvent(...), UnknownEvent(field).
         Percorre entry[].changes[] por "field": messages (statuses[], messages[], contacts[], errors[]),
     message_template_status_update, smb_message_echoes.


     2) app/webhooks/processor.py, laço no worker:
         SELECT ... FROM webhook_events WHERE processed_at IS NULL ORDER BY received_at LIMIT 50 FOR UPDATE
     SKIP LOCKED;
         cada evento numa transação; sucesso → processed_at; exceção → attempts+1 e error (para de tentar após
     5; aparece em system_status["alerts"]).


     3) handle_status:
         - Acha o recipient por wamid; se não achar e callback_data começar com "r:", acha por id e preenche o
     wamid (reconciliação de 'unknown').
         - Ranking: sent=1, delivered=2, read=3. Só avança. read sem delivered antes → preenche delivered_at =
     read_at. Timestamps vindos do evento (unix → UTC).
         - failed: só se o rank atual < delivered; aplica o ErrorKind (Apêndice 13.1): 131049 → deferred +24h
     se deferred_count = 0 (senão failed); 131026/131050 → failed + supressão; demais → failed com o código.
         - pricing: billable, pricing_category e cost_usd = pricing.price_for(...) (sobretaxa só se
     endpoint_used = "messages" e provider = d360 e MARKETING).
         - Atualiza também messages.status pelo wamid.


     4) handle_inbound:
         - Contato: find_contact_by_wa(from_wa_id) (variantes BR); se não existir, cria (opt_in unknown, origem
     inbound); atualiza wa_id e last_inbound_at.
         - Conversa: upsert (last_inbound_at = agora do evento, window_expires_at = +24h, unread_count+1,
     last_message_at).
         - Mensagem: insere messages(in, origin api) com dedupe por wamid.
         - Atribuição, em ordem: (a) context_wamid → recipient por wamid; (b) button_payload no formato
     "r{id}|b{index}" → recipient por id; (c) último recipient do contato com sent_at nos últimos
     ATTRIBUTION_WINDOW_DAYS. Se achar: replied_at (se vazio) e messages.campaign_recipient_id.
         - Desfechos: botão → button_outcomes da campanha pelo índice (sem mapeamento → heurística pelo texto:
     parar/sair → opt_out; não/agora não → rejection; foto → photos; senão interest). Cria
     outcome(source=button) e recipient.outcome (opt_out > rejection > interest; um desfecho manual posterior
     prevalece).
         - Opt-out por botão: antes de ler button_outcomes, se o texto do botão indicar descadastramento (mesmas
     palavras do opt-out: parar, sair, stop, cancelar, descadastrar), aplique o opt_out global (B06). A
     supressão independe da classificação comercial: vale mesmo que button_outcomes marque esse índice como
     rejection/interest ou que o índice mude de sentido entre templates da mesma campanha. button_outcomes
     decide só o desfecho do funil (ver frontend/src/pages/campaigns/new/suggestions.ts, isOptOutButton).
         - Opt-out por texto: mensagem cujo texto normalizado (sem acento, maiúsculo, sem pontuação) seja
     exatamente uma das OPT_OUT_KEYWORDS → opt_out global (B06) + outcome opt_out + resposta automática de
     confirmação via send_text ("Pronto, você não vai mais receber nossas promoções. Se mudar de ideia, é só
     mandar VOLTAR.") — essa resposta é service message dentro da janela.
         - Palavra VOLTAR de um contato opted_out → opt_in de novo (source keyword) + remove a supressão +




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                  26 / 35
     audit.


     5) handle_template_status: atualiza status/rejected_reason do template; se PAUSED ou DISABLED → alerta em
     system_status e pausa campanhas running que usam o template.
     6) handle_echo (Fase 2 pronta): grava messages(out, origin app_echo) na conversa do contato, sem efeito
     no funil.


     7) Testes com as fixtures do B09:
         - Sequência sent → delivered → read; e fora de ordem read → delivered → sent (final = read com
     delivered_at preenchido).
         - Mesmo evento 2× → sem efeito duplicado.
         - Reconciliação de 'unknown' por callback_data.
         - 131049 → deferred; 2º 131049 → failed. 131026 → supressão.
         - Resposta com contexto, com botão e sem nada (janela de atribuição).
         - wa_id sem o 9º dígito casa com contato cadastrado com 9.
         - Opt-out por botão e por "sair", e retorno com "VOLTAR".
         - Teste ponta a ponta com MockProvider + emissor ligado: campanha de 100 → os status e respostas
     simuladas aparecem no banco.



 Como validar (você): ligue MOCK_EMIT_WEBHOOKS=true no .env , reinicie API e worker, dispare 100 em mock e
 veja delivered/read/respostas chegando. Com meta , responda e clique nos botões no seu celular e confira
 replied_at e outcome no banco.




 B11 — Funil corrigido e relatórios
 Objetivo: as métricas da seção 9 do PRD, com as correções da reunião, mais o custo real.
 Conceitos: o denominador é "entregues"; "lida" é indicativo; custo por etapa responde "quanto custa um
 interessado".

     PROMPT — copie este bloco para o Claude Code

     TAREFA B11 — Funil. Leia CLAUDE.md (seção Funil).


     1) app/services/funnel.py: compute_funnel(campaign_id | período) → {
         sent, delivered, delivery_rate (delivered/sent),
         read_min (read OU replied) e read_min_rate (/delivered), com flag indicative=true,
         replied, reply_rate (/delivered),
         interest, interest_rate (/delivered), interest_over_replies (/replied),
         rejection, rejection_rate, photos, opt_out, sales, sales_value_brl, sales_rate (/delivered) e
     sales_over_interest,
         failures_by_code [{code, title_pt, kind, count, recommended_action_pt}],
         cost: {estimated_usd, actual_usd (soma cost_usd), actual_brl, per_delivered, per_reply, per_interest,
     per_sale (None se 0)} }
         Desfecho por recipient = o mais "forte": sale > opt_out > interest > photos > rejection > other
     (manual prevalece sobre botão).
     2) Rotas app/api/routes/reports.py: GET /reports/campaigns/{id}/funnel, GET
     /reports/campaigns/{id}/failures, GET /reports/campaigns/{id}/export.csv (um recipient por linha:
     telefone mascarado, nome, status, horários, outcome, custo), GET /reports/overview?from=&to= (agregado do
     período e por campanha).
     3) Textos em português dos códigos de erro em app/services/error_texts.py (Apêndice 13.1).




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                   27 / 35
     4) Teste obrigatório "cenário Bodytech": monte 87 recipients enviados, 69 entregues, 20 lidos, 13 com
     resposta, 9 interest, 4 rejection, 0 sale e verifique: delivery_rate 79,3%; read_min_rate 29,0%;
     reply_rate 18,8%; interest_rate 13,0%; interest_over_replies 69,2%; rejection_rate 5,8%; per_interest
     calculado.



 Como validar (você): GET /reports/campaigns/{id}/funnel de uma campanha mock deve bater com as taxas
 configuradas em MOCK_* (com variação estatística).



 B12 — Inbox (conversas, janela de 24h, desfechos manuais) e status do sistema
 Objetivo: ler as respostas, responder dentro da janela e marcar desfechos; expor a saúde do sistema para a
 UI.
 Conceitos: texto livre só com janela aberta (fora dela a API devolve 131047); marcação manual é a fonte de
 verdade de "venda" na Fase 1.

     PROMPT — copie este bloco para o Claude Code
     TAREFA B12 — Inbox e status. Leia CLAUDE.md.


     1) Rotas app/api/routes/conversations.py (operator+):
         - GET /conversations?campaign_id=&unread=&outcome=&window_open=&q=&page= → contato (telefone
     mascarado, nome), última mensagem, window_open, window_expires_at, unread_count, último
     recipient/campanha atribuído e outcome.
         - GET /conversations/{id}/messages (ordem cronológica; mensagens out de template mostram o texto
     renderizado).
         - POST /conversations/{id}/reply {text} → se agora ≥ window_expires_at: 409 "A janela de 24h está
     fechada. Para falar com este cliente, use um template." Senão provider.send_text e grava messages(out).
     Trate 131047 do provedor com a mesma mensagem.
         - POST /conversations/{id}/read → unread_count = 0.
         - POST /conversations/{id}/outcomes {type, value_brl?, note?} (source manual, created_by) e DELETE
     /outcomes/{id}; atualiza recipient.outcome atribuído.
     2) Rota app/api/routes/system.py: GET /system/status → {provider, is_sandbox, worker: {last_heartbeat,
     alive (< 60 s)}, webhook: {last_received_at, stale (> 15 min com campanha running)}, queue: {queued,
     sending, deferred, unknown}, messaging_limit: {limit, used_last_24h, available}, alerts: [...]}. POST
     /system/alerts/{key}/ack (admin).
     3) Testes: reply com janela aberta/fechada; 131047; outcome manual sobrescrevendo o de botão; status do
     sistema com worker parado.



 Como validar (você): responda pelo celular ao número de teste, abra GET /conversations e responda pela API
 dentro da janela. Fim da Etapa 3.



 10. Etapa 4 — Frontend: funil ao vivo, inbox e saúde (F05–F06)

 F05 — Funil ao vivo e Inbox
     PROMPT — copie este bloco para o Claude Code




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                 28 / 35
     TAREFA F05 — Funil na campanha e Inbox. Leia CLAUDE.md.


     1) /campanhas/{id}, aba "Funil" (substitui o placeholder):
         - Barras horizontais (Recharts) do funil corrigido: Enviadas → Entregues → Responderam → Interesse →
     Vendas, com o valor absoluto e a taxa SOBRE ENTREGUES; "Entregues" mostra a taxa sobre enviadas.
         - "Leitura mínima" separada, com tooltip: "Indicativo: quem desativou a confirmação de leitura não
     aparece como lida."
         - Cards de custo: estimado x real (USD e BRL), custo por entregue, por resposta, por interessado e por
     venda.
         - Falhas por código com texto em português e ação recomendada.
         - Botão exportar CSV (B11).
         - Polling enquanto a campanha estiver running ou houver eventos nas últimas 2 h.
     2) /inbox (operator+): layout de 2 colunas (lista de conversas | conversa).
         - Lista: filtros (campanha, não lidas, desfecho, janela aberta), busca, badge de não lidas, ícone de
     janela aberta com tempo restante.
         - Conversa: balões in/out (<WhatsAppBubble> para templates), horários, campanha atribuída; contador da
     janela de 24h ("fecha em 3h12"); caixa de resposta desabilitada com explicação quando a janela estiver
     fechada; botões de desfecho em 1 clique (Interesse, Rejeição, Fotos, Venda com campo de valor R$, Opt-out
     com confirmação) e histórico de desfechos.
         - Abrir a conversa chama /read. Polling da conversa aberta a cada 5 s.
     3) Testes: cálculo/rotulagem das taxas no componente do funil; contador da janela; botões de desfecho.




 F06 — Configurações, saúde do sistema e acabamento
     PROMPT — copie este bloco para o Claude Code
     TAREFA F06 — /configuracoes e acabamento. Leia CLAUDE.md.


     1) /configuracoes (admin):
         - Card "Provedor": provedor ativo, sandbox ou produção, número remetente, resultado do health_check do
     provedor.
         - Card "Saúde": worker (vivo/parado, último heartbeat), webhook (último evento, alerta se parado),
     fila (contadores), limite de 24h (usado/disponível com barra).
         - Lista de alertas com "reconhecer".
         - Card "Usuários": listar, criar, ativar/desativar, mudar papel.
     2) Banner global no topo quando houver alerta ativo ou o worker estiver parado.
     3) Acabamento: títulos de página, favicon, estados vazios com orientação ("Sincronize os templates antes
     de criar campanha"), acessibilidade (labels, foco, contraste), responsivo no mínimo para o Inbox no
     celular.
     4) Playwright (smoke, contra a API em mock): login → nova campanha com o CSV de exemplo → disparo → ver
     progresso → abrir o funil → abrir o inbox.



 Como validar (você): pare o worker e veja o banner aparecer em até 60 s; religue e veja sumir. Fim da Etapa
 4: MVP completo em sandbox.




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                  29 / 35
 11. Etapa 5 — Qualidade, operação e go-live (Q01–Q03)

 Q01 — Teste ponta a ponta em sandbox
     PROMPT — copie este bloco para o Claude Code

     TAREFA Q01 — E2E. Leia CLAUDE.md.


     1) scripts/e2e_mock.py (make e2e-mock): com WA_PROVIDER=mock e API + worker rodando, via HTTP: login →
     sincroniza templates → cria campanha → sobe CSV gerado com faker (500 linhas, ~10% inválidas, finais
     0000/1111/2222 espalhados) → estimate → start → espera concluir (timeout 10 min) → valida: zero
     duplicatas (adicione em /system/status, só quando WA_PROVIDER=mock, o contador de chamadas do
     MockProvider por recipient), funil coerente com as taxas MOCK_* (tolerância ±5 p.p.), supressões criadas,
     deferred reagendados, nenhum recipient preso em sending. Gera relatório markdown em
     backend/var/e2e_report.md.
     2) docs/roteiro_teste_meta.md: roteiro manual com o número de teste da Meta (até 5 destinatários):
     hello_world, resposta de texto, opt-out "SAIR" e retorno "VOLTAR", reply dentro da janela pelo Inbox,
     verificação dos webhooks e do funil. Inclua o que observar em cada passo.
     3) Rode o Playwright do F06 no CI local (make e2e-ui).




 Q02 — Hardening e operação
     PROMPT — copie este bloco para o Claude Code

     TAREFA Q02 — Operação. Leia CLAUDE.md.


     1) docker-compose.prod.yml com serviços db, api (gunicorn+uvicorn workers=2), worker, frontend (build
     estático servido por Caddy) e caddy (TLS automático com domínio próprio; reverse proxy /api → api,
     /webhooks → api, / → frontend). Dockerfile multi-stage para backend e frontend. Healthchecks em tudo.
     2) Backup: infra/backup/pg_backup.sh (pg_dump diário, retenção de 14 dias, compactado) + instrução de
     cron; script de restore testado.
     3) Segurança: headers de segurança no Caddy; CORS só para o domínio; docs/redoc desligados em produção;
     rate limit no login já existente; logs sem PII (telefone mascarado).
     4) Retenção LGPD: comando make purge-old (apaga payload bruto de webhook_events com mais de 90 dias e
     mensagens de contatos que pediram exclusão), documentado.
     5) docs/operacao.md: como subir, atualizar, ver logs, restaurar backup, rotacionar chaves (lembrando que
     gerar nova chave na 360dialog revoga a anterior), e o que fazer em cada alerta.




 Q03 — Go-live: trocar o sandbox pela 360dialog (quando contratar)
 Pré-requisitos manuais: conta 360dialog (plano Regular) criada; número da loja conectado com coexistência;
 chave D360_API_KEY gerada (aparece uma única vez); saldo pré-pago com recarga automática; termos da
 Marketing Messages API aceitos no portfólio; templates reais aprovados.

     PROMPT — copie este bloco para o Claude Code

     TAREFA Q03 — Go-live 360dialog. Leia CLAUDE.md e docs/operacao.md.


     1) Ajuste o .env de produção: WA_PROVIDER=d360, D360_BASE_URL=https://waba-v2.360dialog.io,
     D360_MESSAGES_PATH=/messages, D360_API_KEY, D360_USE_MARKETING_MESSAGES_API=true, WEBHOOK_PUBLIC_URL




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                 30 / 35
     (domínio da VPS), WEBHOOK_BASIC_USER/PASS novos, MESSAGING_LIMIT_24H conforme o painel.
     2) Crie scripts/golive_check.py (make golive-check) que valida, em ordem, e para no primeiro erro com
     explicação em português:
         health_check do provedor → register_webhook com Basic Auth → sync de templates (lista os APPROVED) →
     envio de 1 template de marketing para um número interno por /marketing_messages (mostra endpoint_used) →
     espera o webhook "sent"/"delivered" desse wamid (timeout 2 min) → confere que o custo calculado usa a
     tabela sem sobretaxa.
     3) Se o /marketing_messages falhar e cair no fallback, o script avisa: "Termos da Marketing Messages API
     não aceitos? O custo deste envio terá +7%."
     4) Atualize README e docs/operacao.md com o checklist de go-live e o plano de primeira campanha real: 50
     contatos com opt-in → avaliar funil e bloqueios → então 100/dia.




 12. Fase 2 — Inteligência da conversa (P2-01–P2-04, não executar
 agora)
     Execute só após o go-live e com a coexistência ativa. Os prompts estão resumidos de propósito e devem
     ser detalhados quando chegar a hora, com o mapa de KPIs do Arede em mãos.

     PROMPT — copie este bloco para o Claude Code
     P2-01 — Ecos e histórico da coexistência: processar smb_message_echoes (mensagens do vendedor pelo app)
     e, se a 360dialog entregar a cliente direto, os webhooks history e smb_app_state_sync; conversa unificada
     API + app; métricas do vendedor (tempo da 1ª resposta, nº de follow-ups). Testes com fixtures reais
     capturadas.



     PROMPT — copie este bloco para o Claude Code
     P2-02 — Classificação com LLM (ANTHROPIC_API_KEY): serviço app/ai/classifier.py que, para cada conversa
     com nova mensagem, gera JSON validado por schema {intent, objections[], products[], sentiment, next_step,
     confidence}; prompts versionados em app/ai/prompts/; fila própria no worker; conjunto de avaliação com
     100 conversas rotuladas e meta ≥ 85% de concordância; nunca responde ao cliente sozinho (a IA é
     acessória, conforme a política da Meta).



     PROMPT — copie este bloco para o Claude Code
     P2-03 — Cockpit do vendedor (PWA mobile): papel "seller"; fila de próximas ações (quem, o quê oferecer,
     script sugerido e editável) gerada do mapa de KPIs; botão wa.me com texto pré-preenchido que abre o
     WhatsApp Business App (coexistência); registro de resultado (vendeu/agendou/sem interesse); SLA e ranking
     semanal.



     PROMPT — copie este bloco para o Claude Code

     P2-04 — Atribuição de venda e retroalimentação: cupom único por campanha/contato, venda marcada pelo
     vendedor ou por cupom, custo por venda; exportação diária de features por contato (respondeu, objeções,
     interesse por categoria) para o banco do Arede (view ou tabela de saída).




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                  31 / 35
 13. Apêndices

 13.1 Códigos de erro → reação do sistema
     Fonte: códigos públicos da Cloud API, conferidos em 29/10/2026. Mantenha esta tabela em
     app/providers/errors.py e revise na documentação oficial da Meta quando aparecer um código novo
     nos logs.

   Código                Significado (pt-BR)                                  ErrorKind          Reação
   130429                Limite de throughput atingido                        RETRYABLE          Backoff
   131056                Muitas mensagens para o mesmo destinatário em        RETRYABLE          Backoff (intervalo maior)
                         pouco tempo
   131000, 131016,       Erro temporário do serviço                           RETRYABLE          Backoff
   5xx, timeout
   80007, 4              Limite de chamadas da conta/app                      RETRYABLE          Backoff
   131049                A Meta não entregou para preservar o                 DEFER_24H          Reagendar ≥ 24h, uma vez
                         engajamento (limite de marketing por usuário)
   131026                Mensagem não entregável (sem WhatsApp, app           SUPPRESS_CONTACT Falha + supressão
                         antigo, termos não aceitos)
   131050                Usuário parou de receber marketing desta             SUPPRESS_CONTACT Falha + supressão
                         empresa                                                               (marketing_opt_out)
   131030                Destinatário fora da lista permitida (só número de   RECIPIENT_FATAL    Falha (adicionar na lista de
                         teste)                                                                  teste)
   131047                Mais de 24h desde a última resposta (texto livre     RECIPIENT_FATAL    Usar template
                         fora da janela)
   131021                Remetente e destinatário são o mesmo número          RECIPIENT_FATAL    Falha
   130472                Contato em experimento da Meta                       RECIPIENT_FATAL    Falha
   132000                Quantidade de parâmetros diferente do template       TEMPLATE_FATAL     Falha; 3× pausa a
                                                                                                 campanha
   132001                Template inexistente no idioma ou não aprovado       TEMPLATE_FATAL     Idem
   132005                Texto final do template longo demais                 TEMPLATE_FATAL     Idem
   132007                Template viola política de formatação                TEMPLATE_FATAL     Idem
   132012                Formato de parâmetro incompatível                    TEMPLATE_FATAL     Idem
   132015 / 132016       Template pausado / desativado por baixa              TEMPLATE_FATAL     Idem + alerta
                         qualidade
   131008 / 131009       Parâmetro obrigatório ausente / valor inválido       TEMPLATE_FATAL     Idem
   / 100
   190                   Token de acesso expirado ou inválido                 ACCOUNT_FATAL      Pausar + alerta
   131005                Acesso negado (permissão)                            ACCOUNT_FATAL      Pausar + alerta
   131031                Conta bloqueada                                      ACCOUNT_FATAL      Pausar + alerta




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                               32 / 35
   Código                Significado (pt-BR)                           ErrorKind            Reação
   131042                Problema de pagamento (saldo/forma de         ACCOUNT_FATAL        Pausar + alerta
                         pagamento)
   131048                Limite antispam (muitas mensagens             ACCOUNT_FATAL        Pausar + alerta
                         bloqueadas/denunciadas)
   131057                Conta em manutenção                           RETRYABLE            Backoff
   133010                Número não registrado na Cloud API            ACCOUNT_FATAL        Pausar + alerta
   outros                Não mapeado                                   UNKNOWN              Falha + log de revisão


 13.2 Formatos de referência (Cloud API)
 Envio de template (o mesmo para Meta e 360dialog):

    {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": "5521999998888",
        "type": "template",
        "biz_opaque_callback_data": "r:1234",
        "template": {
            "name": "convite_evento_fotos",
            "language": { "code": "pt_BR" },
            "components": [
                { "type": "header", "parameters": [ { "type": "image", "image": { "link":
    "https://exemplo.com/foto.jpg" } } ] },
                { "type": "body", "parameters": [
                    { "type": "text", "text": "Ana" },
                    { "type": "text", "text": "Bodytech" },
                    { "type": "text", "text": "sábado" } ] },
                { "type": "button", "sub_type": "quick_reply", "index": "0", "parameters": [ { "type": "payload",
    "payload": "r1234|b0" } ] },
                { "type": "button", "sub_type": "quick_reply", "index": "1", "parameters": [ { "type": "payload",
    "payload": "r1234|b1" } ] },
                { "type": "button", "sub_type": "quick_reply", "index": "2", "parameters": [ { "type": "payload",
    "payload": "r1234|b2" } ] }
            ]
        }
    }



 Resposta de sucesso:

    { "messaging_product": "whatsapp",
        "contacts": [ { "input": "5521999998888", "wa_id": "552199998888" } ],
        "messages": [ { "id": "wamid.HBgM...", "message_status": "accepted" } ] }



        Repare: o wa_id pode vir sem o 9º dígito (D8).

 Webhook de status:


Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                       33 / 35
    { "object": "whatsapp_business_account",
       "entry": [ { "id": "WABA_ID", "changes": [ { "field": "messages", "value": {
           "messaging_product": "whatsapp",
           "metadata": { "display_phone_number": "5521...", "phone_number_id": "PHONE_NUMBER_ID" },
           "statuses": [ {
             "id": "wamid.HBgM...", "status": "delivered", "timestamp": "1761750000",
             "recipient_id": "552199998888", "biz_opaque_callback_data": "r:1234",
             "pricing": { "billable": true, "pricing_model": "PMP", "category": "marketing" }
           } ] } } ] } ] }



 Falha: "status": "failed" com "errors": [ { "code": 131049, "title": "...", "message": "...",
 "error_data": { "details": "..." } } ] .

 Webhook de mensagem recebida (clique em botão quick reply de template):

    { "object": "whatsapp_business_account",
       "entry": [ { "id": "WABA_ID", "changes": [ { "field": "messages", "value": {
           "messaging_product": "whatsapp",
           "metadata": { "display_phone_number": "5521...", "phone_number_id": "PHONE_NUMBER_ID" },
           "contacts": [ { "profile": { "name": "Ana" }, "wa_id": "552199998888" } ],
           "messages": [ {
             "from": "552199998888", "id": "wamid.HBgN...", "timestamp": "1761750100",
             "type": "button",
             "context": { "from": "5521...", "id": "wamid.HBgM..." },
             "button": { "payload": "r1234|b0", "text": "Quero minhas fotos" }
           } ] } } ] } ] }



 Texto simples: "type": "text", "text": { "body": "Quero sim!" } .
 Ecos da coexistência (Fase 2): "field": "smb_message_echoes" , com as mensagens enviadas pelo app do
 vendedor.

 13.3 Formato do CSV de campanha (contrato com o Arede)
   Coluna                  Obrigatória                   Exemplo                Observação
    telefone               sim                           (21) 99743-6706        Qualquer formato BR; o sistema normaliza
    nome                   não                           Ana Souza              Usado nas variáveis e no inbox
    opt_in                 sim*                          sim                    *Sem opt-in = linha pulada (NO_OPT_IN)
    template               não                           convite_evento_fotos   Se vazio, usa o template fixo escolhido no
                                                                                assistente
    idioma                 não                           pt_BR                  Padrão pt_BR
    var1 , var2 ,          conforme template             Ana , Bodytech ,       Ordem = {{1}}, {{2}}…; para templates NAMED
    var3 …                                               sábado                 use o nome da variável como coluna
    imagem_url             se o template tiver           https://…/ana.jpg      URL pública HTTPS
                           header de mídia
    segmento (e            não                           academia               Viram attributes do contato
   outras)




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                                               34 / 35
 Separador , ou ; ; codificação UTF-8 ou Latin-1 (detectadas automaticamente); até 20.000 linhas.

 13.4 Glossário rápido
          WABA: WhatsApp Business Account, a conta que contém números e templates.
          wamid: id de uma mensagem no WhatsApp; liga o envio aos webhooks.
          wa_id: id do usuário no WhatsApp (geralmente o telefone; no BR pode vir sem o 9).
          Janela de 24h: período após a última mensagem do cliente em que se pode mandar texto livre.
          Template: mensagem pré-aprovada pela Meta; obrigatória para iniciar conversa.
          MM API: Marketing Messages API ( /marketing_messages ); na 360dialog evita a sobretaxa de 7%.
          Coexistência: o mesmo número no WhatsApp Business App e na API ao mesmo tempo.
          Opt-in / opt-out: consentimento para receber / pedido para parar de receber.
          SKIP LOCKED: recurso do Postgres que deixa vários workers pegarem linhas diferentes da fila sem
          conflito.




Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.1                                              35 / 35
````
