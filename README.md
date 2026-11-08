# Disparador WhatsApp — Pulso / Cluster

Sistema para disparar campanhas de WhatsApp em massa, personalizadas por contato, pela API oficial
(WhatsApp Cloud API — Meta direta ou 360dialog), medindo o funil completo:
enviadas → entregues → respostas → interesse → venda.

- **Fase 1:** disparo, webhook, funil e inbox.
- **Fase 2:** inteligência de conversa (ainda não iniciada).

Monorepo: `backend/` (FastAPI + worker), `frontend/` (React + Vite), `infra/` (Postgres de dev), `docs/`.
As regras permanentes do projeto estão em [`CLAUDE.md`](CLAUDE.md).

## Pré-requisitos

- Python 3.12. Sem `python3.12` no PATH (o Ubuntu 26.04 só traz o 3.14), use um runtime isolado, sem mexer no
  sistema: `make venv PYTHON_BIN=/caminho/python3.12` (por exemplo, o caminho dado por `uv python find 3.12`)
- Node.js 20+ e npm
- Docker + Docker Compose
- ngrok (instalado e autenticado) — para receber webhooks em desenvolvimento
- make, git

## Primeira execução

```bash
cp backend/.env.example backend/.env   # depois ajuste senhas, JWT_SECRET e credenciais
make db-up                             # sobe o Postgres (bancos "disparador" e "disparador_test")
make venv                              # cria backend/.venv e instala dependências
make migrate                           # aplica as migrações (alembic upgrade head)
make admin                             # cria/atualiza o admin do .env (ADMIN_EMAIL/ADMIN_PASSWORD)
make api                               # API em http://localhost:8000 — Swagger em /docs (botão Authorize)
make worker                            # (disponível após B08) worker de envio
make fe-install && make fe-dev         # (disponível após F01) frontend em http://localhost:5173
```

**Porta 5432 ocupada?** No `backend/.env`, mude `POSTGRES_PORT` (ex.: 5433) e a porta em `DATABASE_URL` e
`TEST_DATABASE_URL`. O `make db-up` lê o `backend/.env` e publica o Postgres nessa porta.

Sem `backend/.env`, `make db-up` usa os valores padrão do `docker-compose.yml`
(usuário `disparador`, senha `troque-esta-senha`, banco `disparador`, porta 5432).

> O script `infra/postgres/init/01-create-test-db.sql` só roda na **primeira** inicialização do volume.
> Se o volume já existia sem o banco de testes: `docker compose down -v` (apaga os dados) e `make db-up`.

Outros alvos: `make help`, `make db-psql`, `make db-logs`, `make db-down`, `make test`, `make lint`,
`make fmt`, `make lock`, `make migration m="descricao"`, `make ngrok`.
Detalhes do backend em [`backend/README.md`](backend/README.md).

## Validação E2E manual

`make e2e-up` sobe a API em `127.0.0.1:8002` e o Vite em `localhost:5174` num banco descartável
(`disparador_e2e_tmp`), com o provedor mock e sem worker. A porta 8001 fica para a API do sandbox, para onde aponta o
túnel do ngrok, e os dois ambientes convivem. Se 8002 ou 5174 já estiverem ocupadas, nada é criado.
`make e2e-worker` sobe o worker do mock nesse mesmo banco, só depois de conferir a conexão, e exige que o heartbeat com
o PID dele apareça no banco descartável. `make e2e-worker-stop` para só o worker, e `make e2e-down` para worker, API e
Vite e apaga o banco. Nunca use `make worker` para essa validação: ele lê o `backend/.env` e cai no banco de
desenvolvimento.

O ambiente fixa `WA_PROVIDER=mock`, `MOCK_EMIT_WEBHOOKS=false` e chaves de provedor vazias, e o guarda recusa
qualquer outra combinação: nenhuma requisição sai para a 360dialog ou para a Meta. Nunca aponte a API de validação
para o banco de desenvolvimento à mão: antes de cada escrita, `scripts/e2e_db.py` confere a URL efetiva, pergunta ao
servidor em qual banco a conexão caiu e exige o marcador gravado na criação. Na dúvida, interrompe sem escrever. Os
processos só recebem sinal se a linha de comando conferir com a gravada, e o `down` mantém o banco se algum não parar.

Comando manual extra nesse ambiente começa com `set -euo pipefail`, confere o banco com
`python -m scripts.e2e_db check` e não usa verificação própria que dependa de `str(settings.database_url)`: o valor é
`SecretStr` e aparece mascarado. `make e2e-up` já para na primeira verificação que falha
(`backend/tests/unit/test_e2e_stack.py`).

## Produção (empacotamento, M7.1)

`docker-compose.prod.yml` sobe Caddy (TLS + React + reverse proxy), API, worker e Postgres privado no mesmo
servidor. A migração é etapa única (`make prod-migrate`), e API e worker recusam iniciar fora do head. A trava de
envio real fica fixa em `false` no compose. Procedimento de deploy e rollback: [`docs/DEPLOY_PRODUCAO.md`](docs/DEPLOY_PRODUCAO.md).

```bash
make prod-smoke     # sobe a pilha de produção isolada (mock, CA interna, 127.0.0.1), confere e apaga tudo
make help | grep prod-
```

## Homologação local (número real, preparada)

Pilha de produção na máquina do Victor, com o webhook exposto só pelo ngrok e o banco num volume cifrado. Procedimento:
[`docs/HOMOLOGACAO_LOCAL.md`](docs/HOMOLOGACAO_LOCAL.md); checklist e GO/NO-GO:
[`docs/auditoria/CHECKLIST_CONEXAO_REAL_HOMOLOG.md`](docs/auditoria/CHECKLIST_CONEXAO_REAL_HOMOLOG.md).

```bash
make homolog-check  # valida com eventos sintéticos numa pilha descartável (sem chamada externa) e apaga tudo
infra/homolog/homolog.sh   # lista os comandos de operação
```

## Documentação

Em [`docs/`](docs/README.md): PRD (PDF), fluxograma, [modelo de dados](docs/modelo_dados.md) e o plano de construção com os prompts
(`PROMPTS_CLAUDE_CODE.pdf` / `.md`). A seção 3 do plano ("Decisões de arquitetura v1.1") prevalece sobre o PRD.
