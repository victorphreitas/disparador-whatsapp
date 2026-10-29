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
  api/         router.py + routes/ (health.py)
  models/ schemas/ providers/ services/ webhooks/ workers/   (preenchidos nas próximas tarefas)
  main.py      create_app(): lifespan, CORS, handlers de erro, GET /health
scripts/
tests/         unit/, integration/, fixtures/webhooks/; conftest.py
```

- Configuração: tudo vem de `app/core/config.py`; o boot falha se o `.env` for inválido
  (ex.: `WA_PROVIDER=meta` sem credenciais).
- Erros da API sempre no formato `{"error": {"code", "message", "details"}}`.
- Testes: o `conftest.py` recusa rodar se `TEST_DATABASE_URL` não apontar para um banco `*_test`.
  Por enquanto o schema é criado com `Base.metadata` (o B02 troca para Alembic).
