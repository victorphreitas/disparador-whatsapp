# Deploy de produção: empacotamento, deploy e rollback (M7.1)

| Campo | Valor |
|---|---|
| Estado | **Empacotamento implementado e validado só localmente** (07/11/2026). Nenhum servidor contratado, nenhum deploy feito |
| Alvo | Hetzner Cloud **CX43** (8 vCPU, 16 GB, 160 GB NVMe), **NBG1**; backup no Object Storage **HEL1** (M7.2). Decisões: `docs/auditoria/DECISOES.md` D24 |
| Fora do escopo | Backup, cofre e restauração (M7.2), alertas (M7.3), provisionamento, DNS, firewall e LUKS (M7.4), ensaio geral (M7.5) |

## 1. Visão geral

```
internet ──80/443──▶ web (Caddy: TLS, React estático, reverse proxy)      rede edge
                        │ api:8000
                        ▼
                      api (FastAPI/uvicorn) ─┐                             redes edge + backend
                      worker ────────────────┤ pulso_app (sem DDL)         redes edge + backend
                      migrate (só sob demanda) pulso_owner (DDL)          rede backend
                      tools   (só sob demanda) pulso_app                   rede backend
                                             ▼
                      postgres 16 (sem porta, rede interna sem saída)      rede backend (internal)
```

| Arquivo | Papel |
|---|---|
| `docker-compose.prod.yml` | Serviços, redes, volumes, limites, healthchecks, reinício e regras fixas (T11 fechada) |
| `backend/Dockerfile` | Imagem única `pulso-backend`: API, worker, migração e ferramentas; usuário 10001; FS só de leitura |
| `backend/docker/entrypoint.sh` | Roda `app.core.schema_guard` antes de qualquer processo: fora do head, não inicia (saída 3) |
| `frontend/Dockerfile` | Imagem `pulso-web`: build do Vite + Caddy; usuário 10002 |
| `infra/caddy/Caddyfile` | TLS, CSP/HSTS, limite de corpo, `/docs` e `/openapi.json` fechados, healthcheck no loopback |
| `infra/postgres/prod-init/10-roles.sh` | Papéis `pulso_owner` (migração) e `pulso_app` (aplicação), sem superusuário |
| `infra/prod/compose.env.example` | Modelo das variáveis do compose (domínio, TLS, senhas do banco, recursos) |
| `backend/.env.production.example` | Modelo da config da aplicação |
| `infra/prod/smoke_local.sh` | Smoke da pilha completa, isolado e descartável (`make prod-smoke`) |

Regras fixas (testadas em `backend/tests/unit/test_prod_packaging.py` e no smoke):
- **`WA_REAL_SEND_ENABLED=false` em todos os processos**, fixado no compose acima do env_file. Abrir a trava é o
  Gate D: exige uma mudança revisada do compose, por exemplo um override só para o worker autorizado. Mudar só o
  `.env` não basta.
- Só o `web` publica portas. Postgres, API e worker não têm `ports`. A rede `backend` é `internal`.
- A migração é etapa única e explícita (`make prod-migrate`). API, worker e ferramentas recusam iniciar com o
  banco fora do head.
- `make prod-down` nunca apaga volumes.
- O `up` nunca constrói nem baixa imagens da aplicação (`pull_policy: never` + `--no-build`): só `make prod-build`
  cria uma tag. O rollback reaproveita a imagem já construída da tag anterior; tag ausente → o `up` falha
  (`No such image`) e os contêineres em uso continuam rodando.

## 2. Pré-requisitos do servidor (M7.4, não executados)

- Docker Engine com o plugin Compose **v2.24 ou superior** (por causa do `env_file` com `required`; o smoke rodou
  com Docker 29.7.2 / Compose v5.0.2), `git` e `make`.
- Só 80/443 abertos ao público; SSH com chave. A configuração de firewall fica para o M7.4.
- Disco cifrado e destravamento depois de um reboot: **decidir e testar antes de dados reais** (M7.0). A proposta é
  colocar o data-root do Docker, que guarda volumes e imagens, no volume cifrado.
- DNS de `PULSO_APP_HOST` e `PULSO_API_HOST` apontando para o servidor **antes** do primeiro `up`, para o ACME
  emitir os certificados.

## 3. Configuração (uma vez por servidor)

```bash
sudo install -d -m 0700 -o "$USER" /srv/pulso
cp infra/prod/compose.env.example /srv/pulso/compose.env
cp backend/.env.production.example /srv/pulso/app.env
chmod 0600 /srv/pulso/compose.env /srv/pulso/app.env
openssl rand -hex 32   # uma vez para cada: POSTGRES_PASSWORD, PULSO_OWNER_PASSWORD, PULSO_APP_PASSWORD,
                       # JWT_SECRET e WEBHOOK_BASIC_PASS (só hexadecimal: as senhas do banco entram em URL)
```

- `compose.env`: domínio, `PULSO_TLS` (e-mail do ACME), as três senhas do banco e `PULSO_APP_ENV_FILE=/srv/pulso/app.env`.
- `app.env`: `APP_BASE_URL`, `FRONTEND_ORIGIN`, `JWT_SECRET`, `ADMIN_*`. `WA_PROVIDER=mock` até o M7.4.
- As senhas do banco valem na **criação do volume**. Trocar depois exige `ALTER ROLE` no banco.
- Nenhum desses arquivos entra no git (`.gitignore`: `.env.*`, `infra/prod/*.env`).

Todos os alvos abaixo usam `PROD_ENV=/srv/pulso/compose.env` (o padrão é `infra/prod/compose.env`).

## 4. Primeiro deploy

```bash
git fetch && git checkout <commit aprovado>
make prod-tag                                   # imprime a tag (recusa árvore com alterações)
# grave PULSO_IMAGE_TAG=<tag> em /srv/pulso/compose.env (é o registro da versão em produção)
make prod-config PROD_ENV=/srv/pulso/compose.env
make prod-build  PROD_ENV=/srv/pulso/compose.env
make prod-migrate PROD_ENV=/srv/pulso/compose.env   # cria o banco (init dos papéis) e migra até o head
make prod-up      PROD_ENV=/srv/pulso/compose.env   # espera todos ficarem healthy (até 180 s)
make prod-admin   PROD_ENV=/srv/pulso/compose.env
```

Conferir:
1. `https://<api>/health` → `status=ok`, `env=production`, `db=ok`.
2. O painel abre em `https://<app>` e o login funciona.
3. `/system/status`: um worker ativo, `real_send.api_config.enabled=false` e `enabled=false` em todos os workers.
4. `make prod-ps`: todos `healthy`, sem reinícios em sequência.

## 5. Atualização (deploy versionado)

A tag é o commit. As imagens antigas ficam no servidor para o rollback: não apague as três últimas tags.

1. `git checkout <novo commit>` → `make prod-tag` → `make prod-build TAG=<nova>`.
2. **Backup do banco antes de qualquer migração.** Até o M7.2 é manual:
   `docker compose -f docker-compose.prod.yml --env-file /srv/pulso/compose.env exec -T postgres pg_dump -U pulso_admin -Fc pulso > /srv/pulso/pre-<nova>.dump`,
   e depois conferir com `pg_restore --list`.
3. Ver se há migração nova: `make prod-schema` × `alembic heads` da nova versão (ou a lista de arquivos novos em
   `backend/alembic/versions`).
   - **Sem migração:** `make prod-up TAG=<nova>` (recria API, worker e web).
   - **Com migração:** parada coordenada, porque todos os workers precisam estar na mesma versão (PLANO_M8 §15.5):
     `docker compose ... stop worker api`, depois `make prod-migrate TAG=<nova>` e `make prod-up TAG=<nova>`.
4. Gravar `PULSO_IMAGE_TAG=<nova>` no `compose.env` e repetir as conferências da §4.

Se o `up` encontrar o banco fora do head, API e worker **não iniciam**: os logs mostram o schema do banco e o
esperado (`schema_guard_refused`).

## 6. Rollback

| Situação | Ação |
|---|---|
| Nova versão **sem** migração | `make prod-up TAG=<anterior>` e gravar a tag anterior no `compose.env`. Usa a imagem já existente da tag (nunca reconstrói o checkout atual); se a tag não existir mais, o comando falha sem derrubar a versão em uso |
| Nova versão **com** migração, banco já migrado | O código anterior **recusa** subir (banco à frente). Escolher, com registro: **(a)** corrigir para a frente, com nova versão (preferível); **(b)** restaurar o dump `pre-<nova>.dump`, o que perde o que foi gravado depois e exige decisão explícita; **(c)** `alembic downgrade` só se o downgrade daquela migração tiver sido revisado como não destrutivo. **Nunca** downgrade automático |
| Migração falhou no meio | O `alembic/env.py` roda a etapa inteira numa transação (DDL transacional do Postgres): o banco fica na revisão anterior. Corrigir e repetir, ou voltar com `make prod-up TAG=<anterior>` |
| Build falhou | Nada mudou em produção: as imagens em uso continuam |

## 7. Operação

| Tarefa | Comando |
|---|---|
| Estado | `make prod-ps` |
| Logs (JSON, rotação de 5 × 20 MB por contêiner) | `make prod-logs S=worker` |
| Reiniciar um serviço | `docker compose ... restart worker` (SIGTERM: o worker termina o envio em curso; espera até 60 s) |
| Parar tudo (mantém dados) | `make prod-down` |
| Ferramentas | `docker compose ... run --rm tools python -m scripts.<script>` (o importador recusa produção por desenho: M9) |
| Parada de emergência de envios | `docs/auditoria/RUNBOOK_PARADA_EMERGENCIA_ENVIOS.md` |

**Proibido em produção:** `down -v` (apaga banco e certificados), `docker volume prune`, publicar a porta do Postgres e
editar o compose para abrir a T11 fora do Gate D.

## 8. Recursos (padrões do `compose.env.example`, CX43)

| Serviço | Memória | CPU | Observação |
|---|---:|---:|---|
| postgres | 6 GB | 4 | `shared_buffers` 4 GB, `effective_cache_size` 8 GB, `shm_size` 1 GB |
| api | 1 GB | 2 | 1 processo (`WEB_CONCURRENCY=1`): o limite de login fica na memória do processo |
| worker | 1 GB | 2 | Mais de um worker é suportado (fila e ritmo no Postgres) |
| web | 256 MB | 1 | |
| tools | 6 GB | — | Só sob demanda (M7.0 §3.4) |

São pontos de partida, não benchmark. O M7.5 mede no servidor.

## 9. Smoke local (`make prod-smoke`)

Sobe a pilha **real** num projeto descartável (`pulso-smoke-<id>`), com segredos gerados na hora, `WA_PROVIDER=mock`,
`APP_ENV=production`, a CA interna do Caddy e as portas só em `127.0.0.1` (18080/18443). No fim apaga contêineres,
volumes, redes e imagens. Não lê nenhum `.env` real e não faz chamada externa, exceto o pull das imagens base
fixadas por digest. Confere, entre outros:
- a API recusa iniciar sem migração;
- a migração roda como `pulso_owner`, e `pulso_app` não faz DDL;
- só o `web` publica portas;
- o FS é só de leitura e os contêineres não rodam como root;
- a trava T11 vence um `WA_REAL_SEND_ENABLED=true` posto de propósito no env_file;
- HTTPS com CSP e HSTS, fallback da SPA, `/docs` fechado, 413 acima do limite e o IP real do cliente atrás do proxy;
- o worker reinicia sozinho depois de um SIGTERM;
- rollback por tag: tag inexistente falha sem tirar do ar a versão em uso, e a tag anterior sobe sem build e saudável.

Última execução: 07/11/2026, Docker 29.7.2 / Compose v5.0.2, **31 verificações OK**, nada deixado para trás.
