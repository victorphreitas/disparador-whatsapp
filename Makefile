# Disparador WhatsApp — Pulso / Cluster
# Atalhos de desenvolvimento. Rode `make help` para listar os alvos.

SHELL := /bin/bash

# Arquivo de variáveis do compose (usado só se existir; sem ele valem os padrões do docker-compose.yml).
ENV_FILE ?= backend/.env
COMPOSE  := docker compose $(if $(wildcard $(ENV_FILE)),--env-file $(ENV_FILE))

# Todos os alvos do backend usam o python do venv em backend/.venv.
PYTHON_BIN ?= python3.12
VENV       := backend/.venv
PY         := $(abspath $(VENV))/bin/python

.PHONY: help db-up db-down db-logs db-psql venv lock api worker migrate migration admin e2e-up e2e-down send-test register-webhook test lint fmt \
        fe-install fe-dev fe-build fe-test ngrok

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
venv: ## Cria backend/.venv e instala requirements + requirements-dev
	$(PYTHON_BIN) -m venv $(VENV)
	$(PY) -m pip install --upgrade pip
	cd backend && $(PY) -m pip install -r requirements.txt -r requirements-dev.txt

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

e2e-up: ## Sobe API e Vite num banco descartável (mock, sem worker), conferindo a conexão efetiva
	backend/scripts/e2e_stack.sh up

e2e-down: ## Derruba o ambiente descartável e apaga o banco
	backend/scripts/e2e_stack.sh down

admin: ## Cria/atualiza o admin a partir de ADMIN_EMAIL/ADMIN_PASSWORD/ADMIN_NAME (idempotente)
	cd backend && $(PY) -m scripts.create_admin

send-test: ## Envio manual de teste pelo provedor do .env. Uso: make send-test ARGS="--to 55... --template hello_world --lang en_US"
	cd backend && $(PY) -m scripts.send_test $(ARGS)

register-webhook: ## Confere o alvo do sandbox 360dialog; só cadastra com ARGS=--confirm (chamada externa)
	cd backend && $(PY) -m scripts.register_webhook $(ARGS)

test: ## Roda os testes (pytest)
	cd backend && $(PY) -m pytest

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

# ---------------- Túnel ----------------
ngrok: ## Expõe a API (porta 8000) para receber webhooks
	ngrok http 8000
