# Disparador WhatsApp — Pulso / Cluster
# Atalhos de desenvolvimento. Rode `make help` para listar os alvos.

SHELL := /bin/bash

# Arquivo de variáveis do compose (usado só se existir; sem ele valem os padrões do docker-compose.yml).
ENV_FILE ?= backend/.env
COMPOSE  := docker compose $(if $(wildcard $(ENV_FILE)),--env-file $(ENV_FILE))

# Todos os alvos do backend usam o python do venv em backend/.venv.
# PYTHON_BIN só é usado pelo `make venv`: nome no PATH ou caminho de um Python 3.12, por exemplo um instalado pelo
# uv sem mexer no sistema: make venv PYTHON_BIN="$(uv python find 3.12)". VENV muda o destino (ex.: teste descartável).
PYTHON_BIN ?= python3.12
VENV       ?= backend/.venv
PY         := $(abspath $(VENV))/bin/python

.PHONY: help db-up db-down db-logs db-psql venv lock api worker migrate migration admin e2e-up e2e-up-webhooks e2e-worker e2e-worker-stop e2e-down send-test register-webhook test test-unit test-db-cleanup lint fmt \
        fe-install fe-dev fe-build fe-test ngrok \
        prod-tag prod-config prod-build prod-migrate prod-schema prod-up prod-admin prod-ps prod-logs prod-down prod-smoke \
        homolog-check homolog-preflight homolog-status

help: ## Lista os alvos disponíveis
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

# ---------------- Banco (Postgres via docker compose) ----------------
db-up: ## Sobe o Postgres em background
	$(COMPOSE) up -d db

db-down: ## Para e remove o container do Postgres (o volume pgdata é mantido)
	$(COMPOSE) down

db-logs: ## Acompanha os logs do Postgres
	$(COMPOSE) logs -f db

db-psql: ## Abre o psql dentro do container
	docker exec -it disparador-db sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

# ---------------- Backend ----------------
venv: ## Cria backend/.venv (Python 3.12, versões do lock). Outro Python: make venv PYTHON_BIN=/caminho/python3.12
	@command -v "$(PYTHON_BIN)" >/dev/null 2>&1 || { \
	  echo "Python não encontrado: $(PYTHON_BIN). Informe um Python 3.12: make venv PYTHON_BIN=/caminho/python3.12" >&2; exit 1; }
	@"$(PYTHON_BIN)" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' || { \
	  echo "$(PYTHON_BIN) não é Python 3.12 (o projeto fixa 3.12, como o backend/Dockerfile)." >&2; exit 1; }
	@if [ -e "$(VENV)" ]; then \
	  echo "$(VENV) já existe e não foi alterado. Para recriar, mova-o para outro lugar antes." >&2; exit 1; fi
	"$(PYTHON_BIN)" -m venv "$(VENV)"
	"$(PY)" -m pip install --upgrade pip
	cd backend && "$(PY)" -m pip install -r requirements.txt -r requirements-dev.txt -c requirements.lock.txt

lock: ## Regrava backend/requirements.lock.txt (snapshot exato do venv)
	cd backend && $(PY) -m pip freeze --exclude-editable > requirements.lock.txt

api: ## Roda a API com reload na porta 8000
	cd backend && $(PY) -m uvicorn app.main:app --reload --port 8000

worker: ## Roda o worker (agendador, envio, eventos, heartbeat)
	cd backend && $(PY) -m app.workers.run

migrate: ## Aplica as migrações (alembic upgrade head)
	cd backend && $(PY) -m alembic upgrade head

migration: ## Cria migração autogerada. Uso: make migration m="descricao"
	@test -n "$(m)" || (echo 'Informe a mensagem: make migration m="descricao"' && exit 1)
	cd backend && $(PY) -m alembic revision --autogenerate -m "$(m)"

e2e-up: ## Sobe API (8002) e Vite (5174) num banco descartável (mock, sem worker), conferindo a conexão efetiva
	backend/scripts/e2e_stack.sh up

e2e-up-webhooks: ## Igual ao e2e-up, com webhooks simulados do mock e processador de eventos ligado (M2)
	backend/scripts/e2e_stack.sh up --webhooks

e2e-worker: ## Sobe o worker do mock no banco descartável (exige make e2e-up; confere banco e heartbeat)
	backend/scripts/e2e_stack.sh worker

e2e-worker-stop: ## Para só o worker do ambiente descartável (SIGTERM)
	backend/scripts/e2e_stack.sh worker-stop

e2e-down: ## Derruba o ambiente descartável (worker, API, Vite) e apaga o banco
	backend/scripts/e2e_stack.sh down

admin: ## Cria/atualiza o admin a partir de ADMIN_EMAIL/ADMIN_PASSWORD/ADMIN_NAME (idempotente)
	cd backend && $(PY) -m scripts.create_admin

send-test: ## Envio manual de teste pelo provedor do .env. Uso: make send-test ARGS="--to 55... --template hello_world --lang en_US"
	cd backend && $(PY) -m scripts.send_test $(ARGS)

register-webhook: ## Confere o alvo do sandbox 360dialog; só cadastra com ARGS=--confirm (chamada externa)
	cd backend && $(PY) -m scripts.register_webhook $(ARGS)

test: ## Roda os testes (pytest) num banco temporário isolado, criado e apagado a cada execução. Uso: make test ARGS="-k nome"
	cd backend && $(PY) -m scripts.test_db run -- $(ARGS)

test-unit: ## Roda só os testes unitários (não usam banco)
	cd backend && $(PY) -m pytest tests/unit $(ARGS)

test-db-cleanup: ## Lista e apaga bancos temporários de teste que sobraram (só com nome e marcador)
	cd backend && $(PY) -m scripts.test_db list && $(PY) -m scripts.test_db cleanup

lint: ## ruff check + ruff format --check + mypy (app, tests, scripts)
	cd backend && $(PY) -m ruff check . && $(PY) -m ruff format --check . && $(PY) -m mypy app tests scripts

fmt: ## Formata e corrige automaticamente com ruff
	cd backend && $(PY) -m ruff format . && $(PY) -m ruff check --fix .

# ---------------- Frontend ----------------
fe-install: ## Instala as dependências do frontend
	cd frontend && npm install

fe-dev: ## Servidor de desenvolvimento do frontend (Vite)
	cd frontend && npm run dev

fe-build: ## Build de produção do frontend
	cd frontend && npm run build

fe-test: ## Testes do frontend
	cd frontend && npm test

# ---------------- Produção (M7.1; procedimento em docs/DEPLOY_PRODUCAO.md) ----------------
# PROD_ENV: variáveis do compose (modelo infra/prod/compose.env.example), FORA do repositório na VPS.
# TAG=<tag> sobrescreve PULSO_IMAGE_TAG do PROD_ENV (ex.: make prod-up TAG=abc123 para um rollback).
PROD_ENV     ?= infra/prod/compose.env
PROD_COMPOSE  = $(if $(TAG),PULSO_IMAGE_TAG=$(TAG) )docker compose -f docker-compose.prod.yml --env-file $(PROD_ENV)

prod-tag: ## Mostra a tag do commit atual para PULSO_IMAGE_TAG (recusa árvore com alterações não commitadas)
	@test -z "$$(git status --porcelain)" || { echo "Árvore com alterações não commitadas: faça o commit antes de gerar a versão." >&2; exit 1; }
	@git rev-parse --short=12 HEAD

prod-config: ## Valida o docker-compose.prod.yml com o PROD_ENV (não sobe nada)
	$(PROD_COMPOSE) config --quiet && echo "docker-compose.prod.yml válido com $(PROD_ENV)"

prod-build: ## Constrói pulso-backend e pulso-web com PULSO_IMAGE_TAG (ou TAG=...)
	$(PROD_COMPOSE) build

prod-migrate: ## Etapa ÚNICA de migração (alembic upgrade head como pulso_owner). Faça o backup ANTES
	$(PROD_COMPOSE) run --rm migrate

prod-schema: ## Mostra a revisão atual do banco de produção (alembic current)
	$(PROD_COMPOSE) run --rm migrate current

prod-up: ## Sobe postgres, api, worker e web com as imagens JÁ construídas da tag (nunca reconstrói) e espera ficarem saudáveis
	$(PROD_COMPOSE) up -d --no-build --wait --wait-timeout 180

prod-admin: ## Cria/atualiza o admin a partir de ADMIN_* do PULSO_APP_ENV_FILE (idempotente)
	$(PROD_COMPOSE) run --rm tools python -m scripts.create_admin

prod-ps: ## Estado dos serviços de produção (saúde, reinícios)
	$(PROD_COMPOSE) ps

prod-logs: ## Acompanha os logs de produção. Uso: make prod-logs S=worker
	$(PROD_COMPOSE) logs -f --tail=200 $(S)

prod-down: ## Para e remove os contêineres de produção. NUNCA apaga volumes (banco e certificados ficam)
	$(PROD_COMPOSE) down --timeout 60

prod-smoke: ## Sobe a pilha de produção isolada (mock, CA interna, 127.0.0.1), confere tudo e apaga ao final
	infra/prod/smoke_local.sh

# ---------------- Homologação local (procedimento em docs/HOMOLOGACAO_LOCAL.md) ----------------
# Operação: infra/homolog/homolog.sh <comando> (init, build, migrate, up, backup, vault-store, ngrok...).
homolog-check: ## Valida a homologação com eventos sintéticos numa pilha descartável (sem chamada externa) e apaga tudo
	python3 infra/homolog/check_synthetic.py

homolog-preflight: ## Pré-verificação da homologação real (disco cifrado, espaço, Docker congelado, energia, config)
	infra/homolog/homolog.sh preflight

homolog-status: ## Estado da homologação (contêineres, entrada do webhook, heartbeat, último webhook, fila, disco)
	infra/homolog/homolog.sh status

# ---------------- Túnel ----------------
ngrok: ## Expõe a API (porta 8000) para receber webhooks
	ngrok http 8000
