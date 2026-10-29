# Disparador WhatsApp — Pulso / Cluster

Sistema para disparar campanhas de WhatsApp em massa, personalizadas por contato, pela API oficial
(WhatsApp Cloud API — Meta direta ou 360dialog), medindo o funil completo:
enviadas → entregues → respostas → interesse → venda.

- **Fase 1:** disparo, webhook, funil e inbox.
- **Fase 2:** inteligência de conversa (ainda não iniciada).

Monorepo: `backend/` (FastAPI + worker), `frontend/` (React + Vite), `infra/` (Postgres de dev), `docs/`.
As regras permanentes do projeto estão em [`CLAUDE.md`](CLAUDE.md).

## Pré-requisitos

- Python 3.12 (com `python3.12 -m venv`)
- Node.js 20+ e npm
- Docker + Docker Compose
- ngrok (instalado e autenticado) — para receber webhooks em desenvolvimento
- make, git

## Primeira execução

```bash
cp backend/.env.example backend/.env   # (disponível após B01) — depois ajuste senhas e credenciais
make db-up                             # sobe o Postgres (bancos "disparador" e "disparador_test")
make venv                              # (disponível após B01) cria backend/.venv e instala dependências
make migrate                           # (disponível após B01/B02) aplica as migrações
make api                               # (disponível após B01) API em http://localhost:8000
make worker                            # (disponível após B01/B08) worker de envio
make fe-install && make fe-dev         # (disponível após F01) frontend em http://localhost:5173
```

Enquanto `backend/.env` não existir, `make db-up` usa os valores padrão do `docker-compose.yml`
(usuário `disparador`, senha `troque-esta-senha`, banco `disparador`, porta 5432).

> O script `infra/postgres/init/01-create-test-db.sql` só roda na **primeira** inicialização do volume.
> Se o volume já existia sem o banco de testes: `docker compose down -v` (apaga os dados) e `make db-up`.

Outros alvos: `make help`, `make db-psql`, `make db-logs`, `make db-down`, `make test`, `make lint`,
`make fmt`, `make migration m="descricao"`, `make ngrok`.

## Documentação

Em [`docs/`](docs/README.md): PRD (PDF), fluxograma e o plano de construção com os prompts
(`PROMPTS_CLAUDE_CODE.pdf` / `.md`). A seção 3 do plano ("Decisões de arquitetura v1.1") prevalece sobre o PRD.
