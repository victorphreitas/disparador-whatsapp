# backend/

API (FastAPI) e worker do Disparador WhatsApp — Python 3.12, SQLAlchemy 2 async + asyncpg, Alembic,
Pydantic v2. Regras do projeto: `../CLAUDE.md`.

## Setup manual (equivalente a `make venv` na raiz)

```bash
cd backend
python3.12 -m venv .venv    # ou o caminho de um Python 3.12 isolado (uv), se não houver python3.12 no PATH
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt -c requirements.lock.txt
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
  schemas/ providers/ services/ workers/   (preenchidos nas próximas tarefas)
  webhooks/    auth.py (perfis e verificação), whatsapp.py (POST /webhooks/whatsapp)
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

## Provedores WhatsApp (`app/providers/`)

Uma interface (`base.py::WhatsAppProvider`) e três implementações, escolhidas por `WA_PROVIDER` (D1):

| Provedor | Arquivo | Envio | Templates |
|---|---|---|---|
| `mock` | `mock.py` | nada sai da máquina; wamid `wamid.MOCK.<hex>` | 3 demo pt_BR aprovados |
| `meta` | `meta_cloud.py` | `{GRAPH}/{versão}/{PHONE_NUMBER_ID}/messages` (ou `/marketing_messages` com `META_USE_MARKETING_MESSAGES_API=true` e categoria MARKETING) | `/{WABA_ID}/message_templates` (com paginação) |
| `d360` | `d360.py` | `{D360_BASE_URL}{D360_MESSAGES_PATH}`; marketing em produção vai para `/marketing_messages` (`STRICT`); fallback único para `/messages` (+7%) só com código listado | `/v1/configs/templates`; no sandbox, lista fixa (`d360_sandbox_templates.py`) |

- `payload.py` monta o JSON da Cloud API uma única vez para todos (e sanitiza parâmetros).
- `errors.py` traduz o código de erro em **tipo de reação** (`ErrorKind`, Apêndice 13.1 + 131062 do BSUID).
  Código novo nos logs → confira na documentação da Meta e acrescente na tabela.
- Destino: `to` (telefone), `recipient` (BSUID, ex.: `BR.1349…`) ou os dois — a Meta dá precedência ao telefone.
  Com BSUID, o `SendResult` traz `user_id` e não `wa_id`.

### Resultado de um envio: aceito, recusado ou desconhecido

`SendResult.outcome` (`SendOutcome`) é o que o worker (B08) deve olhar; `ok` é só um atalho para `accepted`.

| Situação | `outcome` | `ErrorKind` | O que fazer |
|---|---|---|---|
| 2xx com wamid (Meta 200; sandbox 360 201 sem `contacts`) | `accepted` | — | gravar wamid |
| 4xx | `rejected` | pela tabela; 401/403 sem código → `ACCOUNT_FATAL` | reagir pelo tipo |
| 5xx **com** erro da Cloud API (ex.: 131000) | `rejected` | `RETRYABLE` (ou pela tabela) | backoff |
| Conexão não estabelecida (`ConnectError`, `ConnectTimeout`, `PoolTimeout`) | `rejected` | `RETRYABLE` | backoff (nada saiu) |
| Timeout/queda **depois** do POST, 5xx de gateway sem erro da API, 2xx sem wamid | `unknown` | `OUTCOME_UNKNOWN` | marcar `unknown`, **nunca reenviar**; o webhook reconcilia por `biz_opaque_callback_data` |

Sandbox 360dialog (sem código de erro mapeado): 403 → `RECIPIENT_FATAL` (destinatário não é o seu número),
429 → `ACCOUNT_FATAL` (cota de 25 requisições à API de mensagens esgotada, incluindo as recusadas e sem renovação
documentada; tentar de novo não adianta).

### Marketing Messages e fallback

- Todo envio por `/marketing_messages` (Meta e 360dialog) leva `product_policy: "STRICT"`. Sem isso, o padrão da Meta
  (`CLOUD_API_FALLBACK`) reroteia sozinho para a Cloud API e perdemos o controle do endpoint e do custo.
- O fallback da 360dialog para `/messages` (+7%) acontece **uma vez** e só se **tudo** valer: `D360_MM_FALLBACK_TO_MESSAGES=true`,
  recusa comprovada (nunca `unknown`), HTTP 4xx que não seja 401/403/429, código listado em `D360_MM_FALLBACK_ERROR_CODES`
  e código não mapeado na tabela de erros.
- A 360dialog não documenta o código de "conta sem Marketing Messages". Por isso a lista começa **vazia** (nenhum fallback).
  No go-live (Q03): rode um envio de marketing, veja o código no log/`SendResult` e, se for esse o caso, coloque-o na lista.

### Templates vindos do provedor

Categoria desconhecida ou ausente (e `parameter_format` desconhecido) **não** é adivinhada: o template é descartado
da sincronização com o warning `provider_template_skipped`. Categorias antigas documentadas são convertidas
(TRANSACTIONAL → UTILITY, OTP → AUTHENTICATION).
- Nenhum outro lugar do código chama a Meta/360dialog com httpx (CLAUDE.md, regra 3).

### MockProvider: falhas determinísticas

| Final do número | Resultado |
|---|---|
| `...0000` | 131026 → `SUPPRESS_CONTACT` |
| `...1111` | 131049 → `DEFER_24H` |
| `...2222` | 130429 → `RETRYABLE`, só na 1ª tentativa |
| `...3333` | 132000 → `TEMPLATE_FATAL` |
| `...4444` | `unknown` (resposta "perdida" após o POST), mas os webhooks saem: serve para testar a reconciliação |
| outro | sucesso |

Com `MOCK_EMIT_WEBHOOKS=true` (a partir do B09), cada envio aceito gera webhooks no formato da Meta
(sent → delivered/failed → read → resposta), sorteados pelas taxas `MOCK_*_RATE`, com intervalo
`MOCK_WEBHOOK_DELAY_SECONDS`, em `POST MOCK_WEBHOOK_TARGET` com o header `X-Mock-Token`.

### Envio manual de teste: `make send-test`

O `WA_PROVIDER` da linha de comando sobrescreve o do `.env`. O script imprime o payload realmente enviado (segredos
mascarados) e o `SendResult`; sai com código 0 se a mensagem foi aceita, 1 se foi recusada **ou** se a aceitação é
desconhecida (não reenvie: confira o celular/webhook) e 2 se a configuração ou os argumentos são inválidos.
Sem `--category`, a categoria é **descoberta** na lista de templates do provedor (nome + idioma); se o template não
estiver lá, o script para e pede `--category`.

```bash
# 1) mock — sem internet. Use um número que NÃO termine em 0000/1111/2222/3333 para ver sucesso:
WA_PROVIDER=mock make send-test ARGS="--to 5521999998888 --template oferta_produto --lang pt_BR --param Ana --param 'JBL Flip' --param sexta"
WA_PROVIDER=mock make send-test ARGS="--to 5521999990000 --template oferta_produto --param Ana --param X --param Y"  # falha 131026
WA_PROVIDER=mock make send-test ARGS="--to 5521999998888 --template convite_evento_fotos --header-image https://exemplo.com/f.jpg --param Ana --param Bodytech --param sábado --button-payload 'r1|b0'"

# 2) número de TESTE da Meta (grátis; o destino precisa estar na lista de até 5). Precisa de META_* no .env.
WA_PROVIDER=meta make send-test ARGS="--to 55219XXXXXXXX --template hello_world --lang en_US"
#    Erro 131030? Tente o número com e sem o 9º dígito (a lista guarda o wa_id).

# 3) sandbox 360dialog (só para o seu número; cota de 25 requisições, mesmo recusadas). Precisa de D360_API_KEY e WEBHOOK_BASIC_* no .env.
WA_PROVIDER=d360 make send-test ARGS="--to 55219XXXXXXXX --template disclaimer --lang en"
WA_PROVIDER=d360 make send-test ARGS="--to 55219XXXXXXXX --template first_welcome_messsage --lang en --param Ana"
```

Outras opções: `--recipient BR.123…` (envio por BSUID), `--named-param nome=Ana` (templates NAMED),
`--header-text/--header-video/--header-document`,
`--callback r:123` (padrão `test:<timestamp>`), `--category UTILITY|MARKETING|AUTHENTICATION` e
`--text "..."` para texto livre (só funciona com a janela de 24h aberta; fora dela, erro 131047).

## Webhook (`app/webhooks/`, `POST /webhooks/whatsapp`)

Fora de `/api`, sem JWT e sem regra de negócio. Ordem: valida o tamanho, lê os bytes contando o limite, autentica, valida
o JSON, grava com `ON CONFLICT (body_sha256) DO NOTHING`, faz commit e só então responde `200 {"ok": true}`, para evento
novo ou repetido. O processamento dos eventos é da R3; o receptor só grava.

| Resposta | Quando |
|---|---|
| 200 | Commit concluído, inclusive repetição byte a byte |
| 400 | `Content-Length` inválido; JSON que não seja objeto em UTF-8 ou que o JSONB não aceite (`NaN`, `\u0000`, surrogate isolado, mais de 64 níveis) |
| 401 | Autenticação recusada, sem detalhe na resposta |
| 413 | Corpo acima de `WEBHOOK_MAX_BODY_BYTES`, pelo `Content-Length` ou pelo stream |
| 503 | Falha de banco. Nunca 200: a 360dialog repete |

### Perfis de autenticação

`Settings.webhook_auth_profile` deriva de provedor, **host exato** e `APP_ENV`. Nenhuma variável escolhe ou enfraquece o
perfil, e não há fallback entre mecanismos.

| Condição | Perfil | Exige | Configuração faltando |
|---|---|---|---|
| `mock`, fora de `production` | `MOCK` | `X-Mock-Token` igual a `WEBHOOK_BASIC_PASS` | Sobe; toda requisição recebe 401, inclusive com o valor de exemplo |
| `mock` em `production`; `meta` | `DISABLED` | Nada é aceito | 401 sempre |
| `d360` + `waba-sandbox.360dialog.io`, fora de `production` | `D360_SANDBOX` | Basic | Boot falha |
| `d360` + `waba-v2.360dialog.io`, qualquer `APP_ENV` | `D360_PRODUCTION` | Basic **e** `x-360dialog-signature` | Boot falha |
| `d360` sandbox em `production`, ou outra URL-base | Inválido | — | Boot falha |

A assinatura é HMAC-SHA256 em 64 caracteres hexadecimais minúsculos, sobre os bytes recebidos. Os testes usam vetores
próprios: provam o algoritmo documentado, **não** que a 360dialog assina os webhooks de uma conta de cliente direto. Essa
compatibilidade precisa ser demonstrada com a 360dialog antes de qualquer go-live. Meta direta (`GET` de verificação e
`X-Hub-Signature-256`) está fora do receptor.

### O que é gravado

**Limitação temporária.** `webhook_events.payload` é JSONB:
- O conteúdo JSON é preservado para reprocessamento.
- A representação original em bytes **não** é preservada: ordem de chaves e espaços se perdem, com chave duplicada fica a
  última, e `float` passa pelo Python e pode perder precisão.
- **Não** é possível recalcular depois o HMAC sobre os bytes exatos da requisição.
- O evento só recebe HTTP 200 após commit durável.

`body_sha256` é calculado sobre os bytes recebidos e deduplica **só requisições byte a byte idênticas**. O mesmo evento em
outro envelope gera outra linha; a idempotência semântica por evento é responsabilidade da R3.

`headers` guarda `content_type`, `user_agent` e a lista de nomes recebidos. Valores de `Authorization` e assinatura nunca
são gravados nem logados. `webhook_rejected` traz motivo, nomes de headers e tamanho, sem corpo. `last_webhook_at`
(`system_status`) é atualizado depois do commit, em best effort: se falhar, o evento continua gravado e a resposta é 200.

As fixtures em `tests/fixtures/webhooks/` são **sintéticas**, feitas a partir do formato documentado, e não provam o formato real.

### Cadastro e homologação no sandbox (S1)

**Cada chamada externa exige autorização individual.** Cota: teto de 5 das 25 requisições.

`make register-webhook` só confere: exige `d360`, host do sandbox, URL HTTPS sem porta nem underscore e conexão efetiva em
`disparador_sandbox`, sem chamar o provedor. `ARGS=--confirm` faz um único POST. Produção é recusada nesta fase. Cadastro
aceito **não prova** que o header será enviado: a prova é o primeiro evento real autenticar. Se ele receber 401, a S1 para.

```bash
set -euo pipefail
cd backend
set -a; source .env.sandbox; set +a       # variável ausente aqui cairia no .env: por isso a conferência vem antes
.venv/bin/python -m scripts.register_webhook    # prova o banco efetivo ANTES de qualquer escrita
.venv/bin/python -m alembic upgrade head
.venv/bin/python -m uvicorn app.main:app --port 8000   # sem worker e com MOCK_EMIT_WEBHOOKS=false
```

O túnel roda com a inspeção do agente desligada, porque ela exibiria `Authorization` e telefones.

## Templates (`app/services/templates.py`, rotas `/templates`)

Os templates são criados no WhatsApp Manager / Hub; o sistema só **sincroniza** (D6).

| Rota | Quem | O que faz |
|---|---|---|
| `GET /templates?status=&category=&provider=` | logado | lista |
| `GET /templates/{id}` | logado | detalhe + `issues` (o que impede o envio) |
| `POST /templates/sync` | analyst/admin | sincroniza com o provedor do `WA_PROVIDER` (auditado) |
| `POST /templates/{id}/preview` | logado | `{params, header_value}` → preview renderizado + `errors` + `issues` + `valid` |

- **Sincronização:** upsert por (provedor, nome, idioma), grava `synced_at`. Template que sumiu do provedor vira
  `UNKNOWN` (nunca é apagado: campanhas antigas o referenciam); se voltar, recebe o status novo. Só toca nos
  templates do provedor atual. No sandbox da 360dialog usa a lista fixa; com `WA_PROVIDER=mock`, a API semeia os
  3 templates demo na inicialização se ainda não houver nenhum.
- **Análise:** conta variáveis `{{1}}` (pelo maior índice) e `{{nome}}` (na ordem da 1ª aparição), header
  (TEXT/IMAGE/VIDEO/DOCUMENT), footer e botões.
- **Só é enviável o que o payload builder representa** (lista positiva): componentes HEADER/BODY/FOOTER/BUTTONS,
  header de texto com no máximo 1 variável ou de mídia, botões QUICK_REPLY, PHONE_NUMBER e URL fixa, e variáveis
  no estilo do `parameter_format` (`{{1}}` em POSITIONAL, `{{nome}}` em NAMED). Todo o resto (localização, URL
  dinâmica, COPY_CODE, FLOW, carrossel, componente/botão desconhecido, estilo misturado) vai para `issues` e o
  preview dá `valid=false`. O teste `tests/unit/test_template_payload_contract.py` garante que todo `valid=true`
  vira um payload coerente (header NAMED leva `parameter_name`).
- **Sincronização tudo ou nada:** a lista completa do provedor (todas as páginas) é obtida antes de mexer no banco;
  paginação que falha ou passa do limite aborta sem marcar nada como UNKNOWN. Upserts, marcações e auditoria
  ficam na mesma transação: qualquer erro desfaz tudo.
- **Validação (`validate_params`):** quantidade de parâmetros, nomes faltando/sobrando, parâmetro vazio ou com mais de
  1024 caracteres, header de mídia sem URL ou sem `https://`, valor de header num template sem variável no header.
  O preview usa o mesmo `sanitize_param` do envio.

```bash
# com a API no ar e um token (Swagger → Authorize):
curl -s -X POST localhost:8000/templates/sync -H "Authorization: Bearer $TOKEN"
curl -s -X POST localhost:8000/templates/1/preview -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"params": ["Ana", "Bodytech", "sábado"], "header_value": "https://exemplo.com/foto.jpg"}'
```

## Contatos, opt-in e supressão (`app/services/{phone,contacts,csv_import}.py`)

- **Telefone** (`normalize_phone`): aceita qualquer formato BR — `(21) 98765-4101`, `21987654101`, `+55 21 ...`,
  `5521...`, `021 ...`, com código de operadora — e internacional com `+`. Guarda só dígitos com DDI e **com o
  9º dígito** (celular no formato antigo ganha o 9, com aviso). Erros: vazio, letras, falta DDD, inválido.
  Fixo é aviso ("fixo sem WhatsApp provável"), não erro.
- **Variantes BR** (`br_variants`): `55 DD 9 XXXXXXXX ⇄ 55 DD XXXXXXXX`. O wa_id pode vir sem o 9 (D8):
  `find_contact_by_wa` procura por `contacts.wa_id` e depois pelas variantes; `is_suppressed` também usa variantes.
- **Opt-out vence:** opt-in de importação nunca reativa quem fez opt-out. Opt-in "não" rebaixa `opted_in → unknown`
  (sem consentimento, não envia), nunca para `opted_out`.
- **Telefone repetido no mesmo CSV** (inclusive com e sem o 9º dígito): conta como `skipped`; nome e atributos
  vêm da primeira linha, mas o opt-in é o **mais restritivo** entre as linhas, em qualquer ordem — "não" vence
  "sim", e vazio nunca revoga um "sim" ou "não" explícito. Um `opted_out` já gravado continua `opted_out`.
- **Reativação de quem fez opt-out** — dois caminhos, que não se confundem:
  - *Administrativa (B06, já existe):* exclusiva do **admin**, em dois passos conscientes e auditados —
    `DELETE /suppressions/{id}` (o contato continua `opted_out`) e depois `PATCH /contacts/{id}` com
    `opt_in: true`. Serve para corrigir erro operacional ou registrar um consentimento obtido fora do WhatsApp.
    Analyst nunca reativa; ninguém reativa enquanto houver supressão; importação nunca reativa.
  - *Pelo próprio cliente (B10, ainda não implementado):* o contato envia a palavra **VOLTAR** no WhatsApp. É o
    cliente quem expressa o novo consentimento, então o processador de eventos removerá a supressão e marcará o
    opt-in sem passar por um usuário, registrando a origem (`keyword`) e o `wamid` da mensagem na auditoria.
    Nada disso existe no B06: hoje VOLTAR não tem efeito.
- **CSV** (`read_csv`, reutilizado no B07): UTF-8 (com/sem BOM) ou Latin-1; `,` `;` ou TAB; até 5 MB e 20.000
  linhas. `parse_opt_in`: sim/s/yes/y/1/true/x/opt-in → sim; não/n/no/0/false → não; vazio → sem informação;
  outro valor → linha inválida (não adivinhamos consentimento).

| Rota | Quem |
|---|---|
| `POST /contacts/import` (multipart: `file` + `mapping` JSON `{phone_col, name_col?, opt_in_col?, attribute_cols?}`) | analyst/admin |
| `GET /contacts?q=&opt_in_status=&suppressed=&page=&page_size=` · `GET /contacts/{id}` | logado |
| `PATCH /contacts/{id}` (`name`, `attributes`, `opt_in`) | analyst/admin |
| `POST /contacts/{id}/opt-out` | qualquer papel (o operador registra o pedido no inbox) |
| `GET /suppressions` | logado |
| `POST /suppressions {phone, reason, note}` (idempotente; `opt_out` de contato conhecido também o marca) | analyst/admin |
| `DELETE /suppressions/{id}` | admin |

A importação responde `{created, updated, skipped (telefone repetido no arquivo; opt-in mais restritivo), opt_out_preserved,
invalid:[{row, phone, reason}], warnings:[...], encoding, delimiter}` e é tudo ou nada (uma transação).

```bash
curl -s -X POST localhost:8000/contacts/import -H "Authorization: Bearer $TOKEN" \
  -F file=@contatos.csv -F 'mapping={"phone_col":"telefone","name_col":"nome","opt_in_col":"opt_in","attribute_cols":["segmento"]}'
```

## Campanhas (`app/services/{campaign_state,campaign_recipients,campaigns,pricing,messaging_limit}.py`)

- **Estados** (`campaign_state.TRANSITIONS`): `draft → scheduled | running | cancelled`; `scheduled → running |
  paused | cancelled`; `running → paused | completed | cancelled`; `paused → running | cancelled`. Qualquer outra →
  409 `invalid_transition`. Toda transição grava `campaign.transition` no audit_log.
- **Janela** (`send_window_start`, `send_window_end`, `SEND_WINDOW_*`): hora do dia recorrente em `APP_TIMEZONE`,
  `HH:MM` ou `HH:MM:SS`. Início inclusivo, fim exclusivo, sem cruzar a meia-noite. Offset, `Z`, fração de segundo ou
  número → 422 na API e erro no boot pelo `.env`, nunca descartados.
- **Destinatários** (`POST /campaigns/{id}/recipients`, só em draft): CSV do Apêndice 13.3 + `mapping` JSON:

  ```json
  {"phone_col": "telefone", "name_col": "nome", "opt_in_col": "opt_in",
   "template": {"mode": "column", "column": "template", "language_column": "idioma", "template_id": null},
   "params": {"mode": "positional", "columns": ["var1", "var2", "var3"]},
   "fixed_params": {}, "header_media_col": "imagem_url", "attribute_cols": ["segmento"]}
  ```

  `template` também pode ser `{"mode": "fixed", "template_id": 1}`; `params` pode ser
  `{"mode": "named", "map": {"nome": "coluna"}}`. `fixed_params` usa `"1"`, `"2"`… (posicional) ou o nome da
  variável. `header_media_col`/`header_media_fixed` é a URL da mídia **ou** o valor da variável do header de texto.
  No modo `column`, colunas `varN` vazias depois da última variável do template são ignoradas (um mapping serve a
  templates com quantidades diferentes); idioma vazio = `pt_BR`.
- **Reenvio**: por padrão é incremental: atualiza as linhas presentes no arquivo e mantém as outras, inclusive as
  `draft`, que seriam disparadas. Com o campo de formulário `replace=true`, o arquivo vira a lista inteira e as
  linhas ausentes dele são apagadas (o assistente do frontend sempre usa `replace=true`).
- **Por linha**: contato pelo B06 (normaliza, opt-out vence, opt-in mais restritivo), template, params
  sanitizados → `draft` (válida) ou `skipped` com `validation_errors=[{code, message, level}]`. Códigos:
  `INVALID_PHONE`, `NO_OPT_IN`, `SUPPRESSED`, `DUPLICATE_IN_CAMPAIGN` (vale a 1ª linha; a repetida fica gravada
  sem contato, só para relatório/export), `TEMPLATE_CATEGORY_UNSUPPORTED` (AUTHENTICATION: sem preço no .env),
  `TEMPLATE_NOT_FOUND`, `TEMPLATE_NOT_APPROVED`, `PARAM_COUNT_MISMATCH`, `PARAM_EMPTY`, `HEADER_MEDIA_MISSING`,
  `FREQUENCY_CAP` (marketing em outra campanha há menos de `MARKETING_FREQUENCY_CAP_DAYS`) e `PARAM_SANITIZED`
  (aviso; não bloqueia). Linhas sem contato/template também ficam gravadas (export). Reenviar o arquivo é
  idempotente: a mesma linha (contato, ou telefone como veio) é atualizada.
- **Estimativa** (`GET /campaigns/{id}/estimate`): preço por mensagem ENTREGUE. `cost_usd_max` = todos os válidos
  entregues; `cost_usd_expected` = máximo × `EXPECTED_DELIVERY_RATE`; `cost_brl_expected` × `USD_BRL_RATE`.
  Marketing na 360dialog via `/messages` (MM desligada ou sandbox) leva `D360_MARKETING_SURCHARGE_PCT` e gera
  `surcharge_note`; o mock calcula como a 360dialog sem sobretaxa. Categoria sem preço (AUTHENTICATION) → 409.
  `messaging_limit.days_needed` = 1 se cabe no que resta das 24h, senão 1 + blocos de `MESSAGING_LIMIT_24H`.
- **Fingerprint dos templates** (`templates.template_fingerprint`): SHA-256 de um JSON determinístico (chaves
  ordenadas, sem espaços, UTF-8) com provider, id local, `provider_template_id`, nome, idioma, categoria,
  `parameter_format` e componentes. O status fica de fora (é conferido à parte). O upload grava em
  `campaigns.template_fingerprints` o fingerprint de cada template das linhas válidas. Se o template mudou desde
  um upload anterior e o novo arquivo não revalida TODAS as linhas válidas desse template, o upload inteiro é
  recusado (409 `template_changed`, nada gravado): reenvie o arquivo completo.
- **Versões da revisão:** `campaigns.recipients_version` sobe quando a lista efetiva muda (D27).
  `campaigns.config_version` começa em 0 e sobe quando `rate_per_second`, `send_window_start`,
  `send_window_end`, `budget_cap_usd` ou `button_outcomes` mudam de fato (D28), na mesma transação do `PATCH`.
  A comparação é por valor: `PATCH` semanticamente idêntico não incrementa, e nome e descrição não contam. Nenhuma
  das duas volta: A → B → A dá uma terceira versão. O `PATCH` usa a mesma trava do `start` antes de ler o status, então
  não altera campanha que saiu de draft (409 `campaign_not_draft`). `config_version` protege os parâmetros
  gravados na campanha, não as variáveis globais do `.env`.
- **Criação idempotente (`POST /campaigns`, D38):** exige o cabeçalho `Idempotency-Key` com um UUID gerado pelo
  cliente antes do primeiro envio; ausente, inválido ou o UUID nulo → 422, e quem não pode criar recebe 403 antes de a chave ser
  olhada. A chave vale por usuário (`created_by`). Primeira vez → 201. Mesma chave e mesmo payload → 200 com a
  campanha no **estado atual**, em qualquer status, sem recriar nem alterar. Mesma chave e outro payload → 409
  `idempotency_key_conflict`, com `campaign_id` em `details`, sem alterar nada. O payload é comparado pelo SHA-256 do
  corpo validado, gravado na criação: `1.50` e `1.5`, `09:00` e `09:00:00`, ausente, `null` e o padrão coincidem; texto
  vale como veio (`""` não é `null`). `campaign.create` só sai para quem criou, na mesma transação;
  `campaign.create_replayed` e `campaign.create_conflict` registram as demais tentativas. A chave não expira.
- **Concorrência no `PATCH`:** enviar qualquer campo de configuração, mesmo com `null`, exige
  `expected_config_version`, inteiro não negativo com a versão lida. Ausente ou inválido → 422. Diferente da atual →
  409 `campaign_config_changed`, sem gravar, com `expected_config_version` e `config_version` em `details`: a
  comparação é sob a trava, então entre duas gravações concorrentes uma vence e a outra recebe o 409. Nome e descrição
  sozinhos não exigem versão. `campaign.update` no audit_log registra só o que mudou de fato.
- **Início** (`POST /campaigns/{id}/start`), com corpo:

  ```json
  {"expected_recipients_version": 1, "expected_config_version": 0, "scheduled_at": "2026-11-01T09:00:00-03:00"}
  ```

  As duas versões são obrigatórias: inteiros não negativos, com os valores apresentados na revisão. Ausentes ou
  inválidas → 422, sem efeito colateral. `scheduled_at` é opcional (vazio = começar agora) e é um **instante**:
  ISO 8601 com data, hora e fuso (`2030-07-01T09:00:00-03:00` e `2030-07-01T12:00:00Z` são o mesmo momento). Sem
  fuso, só data ou timestamp numérico → 422; instante passado → 422 `scheduled_in_past`. Pode cair fora da janela:
  a campanha entra em `running` na hora marcada e o envio espera a janela abrir.
  Tudo ou nada, com a campanha e os templates travados na transação. Nesta ordem: lista igual à revisada (409
  `recipients_changed`), configuração igual à revisada (409 `campaign_config_changed`), horário no futuro (422
  `scheduled_in_past`), ≥ 1 válido (422 `no_valid_recipients`), categoria suportada (409
  `template_category_unsupported`), template ainda apto (409 `template_not_approved`), fingerprint igual ao do
  upload (409 `template_changed` — texto, botões, categoria ou variáveis mudaram) e `budget_cap_usd ≥
  cost_usd_max` (409 `budget_exceeded`). Válidos → `queued` com `next_attempt_at = scheduled_at ou agora` (o
  banco garante: `ck_campaign_recipients_queue_has_next_attempt`); campanha → `scheduled` (futuro) ou `running`.
  `/pause {reason}`, `/resume`, `/cancel` (queued/deferred → cancelled; `sending` fica para o worker reconciliar).
- **Contrato com o B08 (worker, ainda não implementado):** imediatamente antes de cada envio, o worker deve
  repetir `campaigns.check_templates_for_send` (fingerprint + status + categoria). Se falhar, **pausa a campanha**
  (`pause_reason` com o motivo) e não envia; as linhas continuam `queued`.

| Rota | Quem |
|---|---|
| `POST /campaigns`, `PATCH /campaigns/{id}` (só draft), `POST .../recipients`, `.../start`, `.../pause`, `.../resume`, `.../cancel` | analyst/admin |
| `GET /campaigns`, `GET /campaigns/{id}`, `GET .../recipients?status=&q=&page=`, `.../recipients/export.csv`, `.../preview?recipient_id=\|index=`, `.../estimate` | logado |

```bash
make api   # Swagger: POST /templates/sync (mock) → POST /campaigns → POST /campaigns/{id}/recipients com
           # docs/exemplos/campanha_exemplo.csv (8 válidas, 2 inválidas) → preview → estimate
```

## Worker de envio (`app/workers/`, `make worker`)

> **MVP: rode UM único processo worker.** O token bucket (ritmo por campanha) e o contador de erros de
> template ficam em memória, por processo — ainda não são distribuídos. Dois workers não duplicam envios
> (SKIP LOCKED + porta final), mas **somam o ritmo** (2 × `SEND_RATE_PER_SECOND`) e cada um conta seus
> próprios erros de template. Não suba réplicas nem um segundo `make worker` apontando para o mesmo banco.

`python -m app.workers.run` sobe quatro laços (`asyncio.TaskGroup`):

| Laço | Intervalo | O que faz |
|---|---|---|
| agendador (`scheduler.py`) | 5 s | `scheduled → running` (scheduled_at ≤ agora); `running → completed` sem `queued/sending/deferred`; após `STALE_SENDING_MINUTES`: `sending` com `locked_at` (POST autorizado) → `unknown` (**nunca reenvia**); `sending` sem `locked_at` (reserva, idade por `updated_at`) → volta à fila sem gastar tentativa, ou `cancelled` se a campanha foi cancelada |
| envio (`sender.py`) | `WORKER_POLL_SECONDS` (emenda lotes enquanto houver fila) | ver abaixo |
| eventos | 30 s | placeholder (B10) |
| heartbeat | 15 s | `system_status["worker_heartbeat"] = {at, pid, version}` |

**Ciclo de envio** — transações curtas, nenhuma chamada HTTP com transação aberta:
1. Campanhas `running` com a janela aberta (`APP_TIMEZONE`, `SEND_WINDOW_DAYS`, janela da campanha ou do .env).
2. Limite de 24h: `MESSAGING_LIMIT_24H − contatos distintos (sent_at nas últimas 24h, 'unknown' atualizada nas
   últimas 24h ou em 'sending')`. `unknown` conta porque o provedor pode ter aceitado. Esgotado →
   `system_status["messaging_limit"] = {blocked, limit, used_last_24h, next_available_at}`.
3. Reivindica até `min(WORKER_BATCH_SIZE, disponível)` com `FOR UPDATE … SKIP LOCKED` sob um advisory lock
   (vários workers não duplicam nem estouram o limite): `status='sending'`, `locked_at` nulo, `updated_at`, `attempts+1`. Com
   `MARKETING_FREQUENCY_CAP_DAYS > 0`, marketing de um contato que já tem marketing em `sending` em outra campanha
   não é reivindicado, e cada lote leva só uma linha de marketing por contato: a linha espera na fila, sem gastar
   tentativa nem vaga do lote, e passa pela porta quando o resultado da outra for conhecido.
4. Espera o token bucket da campanha (`min(rate_per_second da campanha, SEND_RATE_PER_SECOND)`, sem rajada).
5. **Porta final**, imediatamente antes de **cada** POST, numa transação curta (campanha `FOR SHARE`, linha
   `FOR UPDATE`): linha ainda `sending` e sem `locked_at` (senão não envia: voltou à fila ou outro worker já autorizou); campanha `running` e janela
   aberta (senão devolve à fila, ou `cancelled` se a campanha foi cancelada); `campaign.wa_provider` igual ao
   provedor do worker (senão pausa com `provider_mismatch`, sem POST); supressão (variantes BR) e opt-in
   (senão `suppressed`); `check_templates_for_send` — categoria, status e fingerprint do B07.2 (divergência →
   pausa + alerta, sem enviar); frequency cap de marketing, que conta `sent_at` e `unknown` (`updated_at`) de
   outras campanhas dentro da janela, nunca `failed` sem aceite (senão `skipped` com `FREQUENCY_CAP`); custo
   comprometido contra `budget_cap_usd` (senão pausa com `budget_limit_reached` ou `budget_unverifiable`). Passou: grava `locked_at`, que autoriza o POST e **nunca prova envio**, faz commit e só então o POST, com `callback_data = "r:<id>"` e quick
   replies com payload `"r<id>|b<índice>"`.
6. Resultado: aceito → `sent` + wamid/wa_id (também no contato) + `messages` (out, template, texto renderizado) +
   `last_marketing_sent_at`; desconhecido → `unknown` (nunca reenvia); RETRYABLE → backoff
   `RETRY_BASE_SECONDS × 2^(tentativas−1) × fator (131056 = 4) + 0–10 s`, `failed` em `MAX_SEND_ATTEMPTS`;
   131049 → `deferred` +`DEFER_131049_HOURS` uma única vez; 131026/131050 → `failed` + supressão
   (`undeliverable`/`marketing_opt_out`); TEMPLATE_FATAL → `failed`, 3 seguidos pausam a campanha;
   ACCOUNT_FATAL → linha volta à fila e a campanha pausa; alertas em `system_status["alerts"]`.

**Pausa/cancelamento durante um lote:** a pausa ou o cancelamento pela API (UPDATE em `campaigns`) é
serializado com a porta. Depois de observado, nenhum POST novo começa; o POST que já tinha passado pela porta
(no máximo um) termina e tem o resultado gravado normalmente (`sent`, `unknown`, `failed`…; um RETRYABLE numa
campanha cancelada vira `cancelled`). As linhas reivindicadas e não enviadas voltam a `queued` sem gastar
tentativa (pausa) ou viram `cancelled` (cancelamento).

**Queda antes da autorização:** a linha fica `sending` com `locked_at` nulo. É uma reserva: o POST comprovadamente
não começou. Passado `STALE_SENDING_MINUTES`, medido por `updated_at`, o agendador a devolve a `queued` sem gastar
tentativa, ou a marca `cancelled` se a campanha foi cancelada.

**Queda depois da autorização:** se o processo morre ou o banco falha depois do commit de `locked_at`, a linha fica
`sending` e o provedor pode ter aceitado. `locked_at` prova que o POST foi autorizado, nunca que saiu, porque o
marcador e o HTTP não são atômicos. A linha não é reivindicada de novo; passado `STALE_SENDING_MINUTES`, o agendador
a marca `unknown` e ela **nunca** é reenviada (o B10 reconcilia por `biz_opaque_callback_data`). Se o provedor
confirmar o aceite de uma linha que o agendador já deu como `unknown` (POST muito lento), ela é gravada como `sent`.

**Contagem:** cada destinatário está em exatamente um estado; `enviadas` = linhas com wamid. Uma linha que só sai
na 2ª tentativa (ex.: `…2222` no mock, 130429 na 1ª) conta **uma** vez como enviada, com `attempts = 2`; as
tentativas aparecem nas chamadas ao provedor, não nos contadores.

Logs por envio: `send_result` com `campaign_id`, `recipient_id`, `to` mascarado (`5521*****4101`), `result`,
`code` e `latency_ms`. SIGINT/SIGTERM: termina o envio em curso e devolve o resto do lote para `queued`.

**Limites conhecidos:** um único worker no MVP (ver o aviso no topo desta seção). Supressão por erro de envio usa a origem `webhook_error` (o enum
não tem uma origem específica para isso).

**Limitações registradas na F03.4-B1:**
- O orçamento usa estimativas da tabela do sistema (`.env`), não valores faturados pelo provedor.
- O bloqueio é conservador: todas as linhas reivindicadas contam, então pode sobrar orçamento sem novos envios.
- Campanha pausada por orçamento não pode ter o limite aumentado nesta versão (`PATCH` só em rascunho).
- Queda entre o commit da autorização e o início do HTTP deixa `unknown` uma linha que não saiu. É o custo de não
  duplicar: nenhum webhook virá para ela. Linha sem autorização não sofre isso desde a R1.
- `scripts/send_test.py` chama o provedor direto, sem a porta final. Os scripts de envio manual e os controles
  operacionais do provedor precisam de revisão antes do go-live.
- O B10 precisa reconciliar os timestamps de `unknown` (`sent_at` e `last_marketing_sent_at`).
- Frequency cap: quando a primeira mensagem fica `unknown`, a linha da outra campanha vira `skipped` mesmo que o
  provedor não tenha aceitado. É a escolha segura: a linha não volta sozinha.

**Aceite manual (Meta):** `WA_PROVIDER=meta`, template `hello_world` sincronizado, campanha com 2–5 números da
lista de teste → `make worker` → cada destinatário fica `sent` com `wamid` e a mensagem chega no celular.
