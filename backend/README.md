# backend/

API (FastAPI) e worker do Disparador WhatsApp — Python 3.12, SQLAlchemy 2 async + asyncpg, Alembic,
Pydantic v2. Regras do projeto: `../CLAUDE.md`.

## Setup manual (equivalente a `make venv` na raiz)

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env        # ajuste senhas, JWT_SECRET e, se a 5432 estiver ocupada, POSTGRES_PORT e as URLs
```

Com o Postgres no ar (`make db-up` na raiz):

```bash
uvicorn app.main:app --reload --port 8000    # ou: make api
curl -s localhost:8000/health                # {"status":"ok",...,"db":"ok"}
pytest                                       # ou: make test (usa TEST_DATABASE_URL)
```

## Dependências

| Arquivo | Conteúdo |
|---|---|
| `requirements.txt` | Produção, com limite inferior (`>=`), sem pinagem exata. |
| `requirements-dev.txt` | `-r requirements.txt` + testes e lint (pytest, respx, ruff, mypy…). |
| `requirements.lock.txt` | **Snapshot exato** (`pip freeze`) do ambiente em que os testes passaram. Regrave com `make lock` após mudar dependências. Para reproduzir exatamente: `pip install -r requirements.lock.txt`. |

## Estrutura

```
app/
  core/        config.py (Settings), logging.py (structlog com máscara de segredos), db.py, errors.py
  models/      tabelas da Fase 1 (SQLAlchemy 2 tipado)
  api/         router.py + routes/ (health.py)
  schemas/ providers/ services/ webhooks/ workers/   (preenchidos nas próximas tarefas)
  main.py      create_app(): lifespan, CORS, handlers de erro, GET /health
alembic/      env.py (async, URL do Settings) + versions/
scripts/
tests/         unit/, integration/, fixtures/webhooks/; conftest.py
```

- Configuração: tudo vem de `app/core/config.py`; o boot falha se o `.env` for inválido
  (ex.: `WA_PROVIDER=meta` sem credenciais).
- Erros da API sempre no formato `{"error": {"code", "message", "details"}}`.
- Testes: o `conftest.py` recusa rodar se `TEST_DATABASE_URL` não apontar para um banco `*_test`.
  No início da sessão recria o schema `public` e roda `alembic upgrade head`; entre testes faz
  `TRUNCATE ... RESTART IDENTITY CASCADE`.

## Banco e migrações

- Modelos em `app/models/` (um arquivo por agregado; enums em `enums.py`). Diagrama: `../docs/modelo_dados.md`.
- `make migrate` aplica; `make migration m="descricao"` gera por autogenerate — **revise o arquivo** antes de aplicar
  (enums/CHECKs, índices parciais). `alembic check` mostra se modelo e banco divergem.
- Enums são `VARCHAR(32)` + `CHECK` (`native_enum=False`): adicionar um valor é só trocar o CHECK numa migração.

## Autenticação e papéis

- `POST /auth/token` (form OAuth2: `username` = e-mail, `password`) devolve um JWT HS256
  (`sub` = id do usuário, `role`, `exp` = `JWT_EXPIRES_MINUTES`). `GET /auth/me` mostra o usuário logado.
- No Swagger (`/docs`), clique em **Authorize** (cadeado) e entre com e-mail e senha.
- Limite: 5 tentativas de login por minuto por IP (em memória, por processo). Depois disso, 429 com `Retry-After`.
- Papéis (`app/api/deps.py`): **admin** faz tudo; **analyst** cria/aprova/inicia campanhas, importa contatos e
  sincroniza templates; **operator** cuida do inbox e dos desfechos e só lê campanhas. Use
  `AdminUser` / `AnalystUser` / `OperatorUser` ou `require_roles(...)` nas rotas. O papel é lido do banco a cada
  requisição: desativar ou rebaixar alguém vale na hora, mesmo com token antigo.
- Usuários (só admin): `GET /users`, `POST /users`, `PATCH /users/{id}` (nome, papel, ativo, senha).
- Auditoria: `app/services/audit.py::log_action(...)` grava em `audit_logs` (login, criação/alteração de usuário,
  bootstrap do admin; próximas tarefas: aprovação e início de campanha).
- `make admin` cria ou atualiza o admin a partir de `ADMIN_EMAIL`/`ADMIN_PASSWORD`/`ADMIN_NAME` (idempotente).
