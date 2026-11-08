# Contratos de API, modelo de dados, migrações e nova rota

> **Revisão 1 (05/11/2026):** funil com entrega confirmada e inferida separadas (D15), exportação operacional × analítica (D20), `webhook_raw_bodies` (D11), `suppression_candidates` (D17) e snapshot de botões (D13).

> **Revisão 2 (05/11/2026, M2 implementado):** o que o M2 criou está marcado **implementado** e descrito como está no código
> (migração `a7d3c9e2f184`). Divergências da Revisão 1 corrigidas: snapshot por tentativa/mensagem em vez de
> `template_fingerprint`/`config_version_at_send` e de reformatar `button_outcomes` (decisão 3a); quarentena estruturada;
> `wa_events.result` com os valores reais; `suppression_candidates` antecipada para o M2 (histórico por webhook, D17).

**Status: proposta da Fase 2; as linhas marcadas "M2 ✔" estão implementadas.**
- Nomes em inglês no código e em português na UI (regra 8). Exemplos com dados **sintéticos**.
- Todas as migrações são **aditivas** (expand). Remoções ficam para uma etapa *contract* separada e autorizada.
- Prefixo: as rotas atuais não têm prefixo (`backend/app/api/router.py`), e as novas seguem o mesmo padrão.

## 1. Endpoints novos

| Método e rota | Papel | Marco | Para quê |
|---|---|---|---|
| `GET /campaigns/{id}/funnel` | operator+ | **M3 ✔** | Funil com denominadores explícitos (§1.1, revisão 3) |
| `GET /campaigns/{id}/dashboard?series=replies\|accepted\|delivered` | operator+ | M6 | Uma leitura para o painel (KPI, funil, série diária, hoje) |
| `GET /campaigns/{id}/activity?limit=100&cursor=` | operator+ | M6 | Últimas respostas/contatos (keyset) |
| `GET /campaigns/{id}/export.xlsx?kind=operational` | **analyst+**, motivo obrigatório + audit (D20) | M5 | Excel completo no modelo de 20 colunas |
| `GET /campaigns/{id}/export.xlsx?kind=analytic` | operator+ (inclui `viewer`) + audit | M5/M6 | Minimizado: id pseudônimo, status e desfecho, telefone mascarado, sem nome |
| `GET /suppression-candidates?status=&limit=` · `POST /suppression-candidates/{id}/confirm` · `POST /suppression-candidates/{id}/dismiss` | analyst+ + audit | **M2 ✔** | Conciliação de opt-outs do histórico (D17); corpo `{"reason": "…"}` (≥ 10 caracteres); `dismiss` exige opt-in posterior ao pedido (409 `no_later_consent`); confirmar de novo é idempotente |
| `GET /admin/webhook-events?state=pending\|quarantined\|dismissed&limit=` · `GET /admin/webhook-events/{id}` · `POST /admin/webhook-events/{id}/requeue` · `POST /admin/webhook-events/{id}/dismiss` | **admin** + audit | **M2 ✔** | Investigação e recuperação da quarentena (M2.6). Sem payload nem bytes; detalhe com integridade dos bytes e eventos lógicos; `requeue` de `channel_mismatch` só com o canal atual conferido (409 `channel_still_mismatched`); `invalid_format` e `processing_failed` sempre reenfileiráveis, e o processador confere o canal de novo para linhas do direct |
| `POST /campaigns` · `PATCH /campaigns/{id}` (existentes, regra nova) | analyst+ | **M1b ✔** | Com `WA_COEXISTENCE=true`, `rate_per_second > 20` → 422 `rate_above_coexistence_limit` ("Com o número em coexistência, o ritmo vai até 20 mensagens por segundo."), `details.max_rate_per_second=20`. Sem mudança de schema da resposta |
| `POST /campaigns/{id}/uploads` · `GET /campaigns/{id}/uploads/latest` | analyst+ | M5 | B1: guarda o arquivo do rascunho e reidrata a prévia |
| `GET /system/status` | operator+ | **M3 ✔** | Estado **global** lido do banco (`scope: "global"`): `workers` (um item por worker: `active`/`silent`/`stopped`, ritmo efetivo de cada um, `rate_config_consistent`), `webhook`, `queue` (`ready`, `scheduled`, `reserved`, `authorized`, `unknown`, `oldest_ready_seconds`), `events` (calculado na hora), `messaging_limit` (uso global agora + último cálculo de um worker), `rate` (`api_config` = configuração do processo da API, `number_slots`, `rate_limit_hits`), `template_fatal` e `alerts` (mais recente primeiro). Sem UI no M3 |
| `GET /data/conversations?since=&cursor=&limit=` | token `read:conversations` ou admin | M4 | MVP-08 |
| `GET /data/conversations/{id}/messages?cursor=` | idem | M4 | MVP-08 |
| `GET /data/messages?since=&direction=&origin=&campaign_id=&cursor=` | idem | M4 | "conversas das últimas N horas" |
| `GET /data/events?since=&kind=&cursor=` | token `read:raw_events` (escopo separado) | M4 | Payload cru (PII) |
| `POST /api-tokens` · `GET /api-tokens` · `DELETE /api-tokens/{id}` | admin | M4 | Tokens de leitura com escopo e validade |
| `GET /admin/history-imports` · `GET /admin/history-imports/{id}` · `GET /admin/history-imports/{id}/events` | admin | M8.4 ✔ | Somente leitura: importações, relatório técnico × provedor e eventos históricos por origem, sem texto/telefone/wamid completo (PLANO_M8 §17.4). Upload pela UI fora do M8 |
| `GET /admin/history-imports/{id}/conversations?attention_only&offset&limit` | admin | M8.7 (aguardando revisão) | Reconciliação por conversa (HS5): `technical` × `provider` (escopo da importação) × `unprovable`; `complete_by_evidence` só sem nenhuma lacuna. Ids internos e `thread_ref`, sem texto/telefone/wamid. Consulta auditada (PLANO_M8 §20.3) |

Regras comuns:
- **Paginação por cursor** opaco (base64 de `(timestamp, id)`), `limit ≤ 500`. Nunca offset nas rotas `/data/*`.
- Telefone **mascarado** por padrão. `?include_phone=true` exige o escopo `read:phones`.
- Toda leitura em `/data/*` e `export.xlsx` grava `audit_logs` (`data.read`, `export.xlsx`) com contagem e filtros, sem conteúdo.
- Erros no formato existente (`backend/app/core/errors.py`), com mensagens em pt-BR.

### 1.1 `GET /campaigns/{id}/funnel` (exemplo sintético)

> **Revisão 3 (M3 implementado):** o formato real está em `backend/app/schemas/funnel.py`. Diferenças em relação ao exemplo
> abaixo: `sale` saiu de `stages` e virou `manual_sales: {count, value_brl, note}` (D15b: venda manual fora do funil
> técnico); `stages` ganhou `photos`, `other` e `no_outcome` (os desfechos particionam as respostas); `weakly_related_replies`
> ganhou `recipients`; `not_delivered` virou `{failed, rescheduled, pending}` (aceitas sem entrega confirmada) e
> `not_accepted: {failed, unknown, waiting, cancelled}` (elegíveis sem `wamid`); `excluded: {skipped, suppressed}`;
> `cost` = `{currency: "USD", estimated, estimated_label, unpriced, per_delivered, per_reply, per_interest, actual: null,
> actual_status: "pending_d9", billable_reported}`. **Nenhum valor estimado é apresentado como custo real** até a D9.
> Elegíveis = tudo que não foi pulado nem suprimido antes do envio (ou que tem `wamid`); identidades:
> `accepted + not_accepted = eligible` e `delivered + not_delivered = accepted`.

```json
{
  "campaign_id": 12,
  "provider": "mock",
  "simulated": true,
  "as_of": "2026-11-05T20:47:27Z",
  "eligible": 113,
  "stages": {
    "accepted":   {"count": 113, "of": "eligible",  "rate": 1.0},
    "delivered":  {"count": 87,  "of": "accepted",  "rate": 0.7699, "confirmed_only": true},
    "replied":    {"count": 30,  "of": "delivered", "rate": 0.3448},
    "interest":   {"count": 15,  "of": "delivered", "rate": 0.1724, "over_replied": 0.5},
    "rejection":  {"count": 10,  "of": "delivered", "rate": 0.1149},
    "opt_out":    {"count": 2,   "of": "delivered", "rate": 0.0230},
    "sale":       {"count": 0,   "of": "delivered", "rate": 0.0},
    "no_reply":   {"count": 57,  "of": "delivered", "rate": 0.6552}
  },
  "read_min": {"count": 51, "of": "delivered", "rate": 0.5862, "indicative": true},
  "delivery_inferred": {"count": 2, "replies": 2, "note": "respostas com correlação forte sem confirmação de entrega; fora das taxas"},
  "weakly_related_replies": {"count": 3, "note": "texto livre na janela, sem contexto; fora do funil (D15)"},
  "needs_review": {"count": 1},
  "not_delivered": {"failed": 4, "unknown": 1, "pending": 21},
  "cost": {"currency": "USD", "estimated": "7.0625", "calculated": "5.4375", "source": "price_table:2026-10-01"}
}
```

- `rate` é `null` quando o denominador é 0.
- `accepted` = recipients com `wamid` (CLAUDE.md, seção Funil).
- `delivered` = **entrega confirmada** (`delivered` ou `read` por webhook). A inferida **não** entra nessa contagem nem em denominador algum (D15 revisada).
- `replied`, `interest`, `rejection`, `opt_out` e `sale` contam só os recipients com entrega confirmada **e** correlação forte; as respostas de entregas só inferidas aparecem em `delivery_inferred.replies`.
- O desfecho por recipient é o mais forte, e o manual prevalece.
- O cenário Bodytech do v1.2 (79,3%, 29,0%, 18,8%, 13,0%, 69,2%, 5,8%) vira teste obrigatório.
- `simulated=true` faz a UI mostrar "Simulação".

### 1.2 `GET /campaigns/{id}/dashboard`

```json
{
  "campaign": {"id": 12, "name": "Benefício JBL Leblon", "partner_label": "BODYTECH", "date_label": "31 OUT 2026",
               "status": "completed", "simulated": true},
  "kpi": {"metric": "delivered", "label": "Entregues", "value": 87, "context": {"accepted": 113}},
  "funnel": { "…": "mesmo objeto de /funnel" },
  "series": {"metric": "replies", "timezone": "America/Sao_Paulo", "from": "2026-10-21", "to": "2026-11-05",
             "today": "2026-11-05", "today_count": 3,
             "days": [{"day": "2026-10-21", "count": 9}, {"day": "2026-10-22", "count": 0}]},
  "as_of": "2026-11-05T20:47:27Z"
}
```

- **A série já vem com os dias zerados preenchidos pelo servidor.** A referência deixava isso para o front; aqui a regra fica num lugar só.
- O intervalo vai de `started_at` (ou da primeira entrada) até hoje, no fuso `APP_TIMEZONE`.
- O "hoje" é calculado no servidor.
- Antes do M2 o KPI cai para `accepted`, com o rótulo "Aceitas pelo provedor". **Nunca** é rotulado "entregues" (D10 do plano).
- `partner_label` e `date_label` vêm de campos novos opcionais da campanha (`display_partner`, `display_date`). Sem eles, o cabeçalho omite o trecho.

### 1.3 `GET /campaigns/{id}/activity`

```json
{"items": [{"recipient_id": 901, "name": "Ana T.", "phone_masked": "5521*****1001",
            "wa_link_allowed": false, "last_reply": {"kind": "button", "text": "Quero!", "at": "2026-11-05T19:02:11Z"},
            "funnel_status": "interest", "assignee_label": "Carol", "status_label": "Interessado"}],
 "next_cursor": "MjAyNi0xMS0wNVQxOTowMjoxMVo6OTAx"}
```

`wa_link_allowed` só é `true` com o papel adequado **e** consentimento compatível (D2). O link `wa.me` é montado no servidor, não no navegador.

**Dependência do M4 (revisão 1):** a atividade lê a mesma camada de leitura de mensagens do M4 (`app/services/read_models.py`), com as mesmas regras de:
- cursor keyset;
- mascaramento de telefone por papel/escopo;
- nível de correlação (só `strong` aparece como resposta da campanha; `weak` aparece rotulada "possivelmente relacionada");
- audit de leitura em massa.

Por isso o M6 depende do M4: o painel não pode ter um caminho próprio de leitura de mensagens com regras de PII diferentes.

### 1.4 `/data/messages` (MVP-08)

```json
{"items": [{"id": 5531, "conversation_id": 77, "direction": "in", "origin": "api", "type": "text",
            "body": "Quero saber o preço", "wa_timestamp": "2026-11-05T18:55:00Z", "campaign_id": 12,
            "contact": {"id": 410, "phone_masked": "5521*****1001", "name": "Ana T."},
            "payload": {"…": "WhatsApp cru, só com escopo read:raw_events"}}],
 "next_cursor": "…"}
```

## 2. Modelo de dados: tabelas novas

| Tabela | Colunas principais | Índices e restrições | Marco |
|---|---|---|---|
| `wa_events` | `id`, `webhook_event_id` FK CASCADE, `event_key` text, `kind` (`status`, `inbound`, `echo`, `history`, `provider_error`, `template_status`, `state_sync`, `invalid`, `unknown`), `wamid`, `occurred_at`, `campaign_recipient_id` FK SET NULL, `result` (`applied`, `recorded`, `ignored_regression`, `unmatched`, `orphan`, `conflict`, `needs_review`, `invalid`), `detail` varchar(64), `data` JSONB (só o sub-objeto), `rematch_attempts`, `next_rematch_at`, `created_at`/`updated_at` | `UNIQUE(event_key)`; `(wamid)`; `(webhook_event_id)`; `(campaign_recipient_id)`; `(kind, occurred_at)`; parcial `(next_rematch_at) WHERE result='unmatched'` | **M2 ✔** |
| `api_tokens` | `id`, `name`, `token_hash` (sha256), `scopes` text[], `created_by`, `expires_at` NOT NULL, `last_used_at`, `revoked_at` | `UNIQUE(token_hash)` | M4 |
| `lead_entries` | `id`, `campaign_id` FK, `contact_id` FK null, `external_id` (Protocolo), `origin_slug`, `campaign_slug`, `registered_at`, `activity`, `raffle_consent` bool, `marketing_authorization` enum (`granted`, `denied`, `not_collected`), `consent_version`, `consent_text_id` FK, `assignee_label`, `status_override` | `UNIQUE(campaign_id, external_id)` | M5 |
| `consent_texts` | `id`, `sha256`, `text` | `UNIQUE(sha256)` (o texto é guardado uma vez, não por linha) | M5 |
| `campaign_uploads` | `id`, `campaign_id` FK, `filename`, `format` (`csv`/`xlsx`), `sha256`, `size_bytes`, `content` bytea, `headers` JSONB, `row_count`, `created_by`, `expires_at` | `(campaign_id, created_at desc)`; expurgo diário | M5 |
| `history_imports` | `id`, `filename`, `sha256` UNIQUE, `size_bytes`, `received_at`, `period_from`, `period_to`, `messages_total`, `messages_new`, `status`, `error`, `imported_by` | — | M8 |
| `webhook_raw_bodies` | `webhook_event_id` PK/FK CASCADE, `body` bytea, `sha256`, `expires_at`, `created_at` | Gravada na mesma transação do receptor; CHECK `sha256 = encode(sha256(body),'hex')`; `(expires_at)`; expurgo só de envelopes encerrados | **M2 ✔** |
| `suppression_candidates` | `id`, `contact_id` FK CASCADE, `message_id` FK SET NULL, `wa_event_id` FK SET NULL UNIQUE, `occurred_at`, `rule` (`button`/`keyword`), `status` (`pending`, `confirmed`, `dismissed`), `decided_by`, `decided_at`, `reason` | `(contact_id)`; `(status)`; um candidato por evento. **M2 ✔**; `history_import_id` e `consent_evidence_id` entram com o importador (M8) | M2 ✔ / M8 |
| `send_rate_slots` | `key` varchar(96) PK (`number:<provedor>:<id>` ou `campaign:<id>`), `next_slot_at` timestamptz, `last_rate` float, `updated_at` | CHECK `last_rate > 0`. Agenda do limitador de ritmo (D21), no relógio do Postgres, sem dado pessoal; o d360 sem `phone_number_id` usa o hash da chave da API, nunca a chave. Apagar a tabela é seguro (a próxima vaga sai na hora) | **M1b ✔** |
| `price_tables` | `id`, `market` (`BR`), `category`, `currency`, `unit_price` numeric(12,6), `effective_from`, `source_url` | `UNIQUE(market, category, currency, effective_from)` | M3 (com D9) |

## 3. Modelo de dados: colunas novas em tabelas existentes

| Tabela | Coluna | Motivo | Marco |
|---|---|---|---|
| `webhook_events` | `next_attempt_at`, `quarantined_at`, `quarantine_reason` (`channel_mismatch`, `invalid_format`, `processing_failed`), `quarantine_detail` varchar(64), `dismissed_at`; CHECK `(quarantined_at IS NULL) = (quarantine_reason IS NULL)`; índice parcial da quarentena aberta | Backoff, quarentena estruturada e descarte auditado. `auth_profile` varchar(32) (perfil que aceitou a linha; a conversão do M1 marca `d360_production_direct`), usado pelo processador para exigir o canal. A quarentena do M1 (`processed_at` + `error='quarantined:…'`) é convertida na migração e restaurada no downgrade | **M2 ✔** |
| `contacts` | `delivery_blocked_until` timestamptz, `delivery_block_code` int, `delivery_blocked_at` timestamptz | Bloqueio técnico após 131026 (revisão do M2): não é supressão e não muda consentimento; a porta do sender recusa como `skipped` até o prazo (`UNDELIVERABLE_BLOCK_DAYS`, padrão 30); cai com mensagem recebida ou `delivered`/`read` posteriores ao bloqueio; auditado | **M2 ✔** |
| ~~`webhook_events.raw_body`~~ | Substituída por `webhook_raw_bodies` (tabela separada, acesso restrito). D11 revisada: independe de HMAC | M1 |
| `contacts` | `wa_user_id` varchar(64) null, UNIQUE parcial | BSUID | **M2 ✔** |
| `campaign_recipients` | `delivery_inferred` bool default false, `delivery_inferred_at` timestamptz | D15 revisada: nunca preenche `delivered_at` | **M2 ✔** |
| `campaign_recipients` | `send_snapshot` JSONB (tentativa corrente), `outcome_at` timestamptz | Snapshot do envio (decisão 3a, substitui `template_fingerprint`/`config_version_at_send`); horário do desfecho vigente (2a) | **M2 ✔** |
| ~~`campaigns.button_outcomes` reformatado~~ | **Não muda.** O snapshot da mensagem congela o desfecho por template, fingerprint e índice no momento do envio (D13, decisão 3a) | — |
| `outcomes` | `occurred_at` timestamptz, `wa_event_id` FK UNIQUE | Último clique pelo horário do evento; um desfecho automático por evento | **M2 ✔** |
| `campaign_recipients` | `cost_amount` numeric(12,6), `cost_currency` char(3), `price_table_id` FK | Custo na moeda do contrato, com rastreio; `cost_usd` fica como legado | M3 |
| `campaign_recipients` | índices `(campaign_id, replied_at)`, `(campaign_id, delivered_at)` | Série diária e atividade sem varrer a tabela | M3/M6 |
| `campaigns` | `currency` char(3) default `'USD'`, `budget_cap_amount` numeric(12,2) | D9; `budget_cap_usd` continua lido até a migração de dados | M3 |
| `campaigns` | `display_partner` varchar(60), `display_date` varchar(30) | Cabeçalho do painel | M6 |
| `messages` | `context_wamid`, `wa_event_id` FK, `correlation` (`strong`, `weak`, `conflict`, `none`), `candidate_recipient_id` FK null, `needs_review` bool, `review_reason` varchar(64), `send_snapshot` JSONB (imutável por trigger `messages_send_snapshot_immutable`); índices `(contact_id, wa_timestamp)` e parcial `WHERE needs_review` | Atribuição por nível de correlação (D15/D13) e snapshot por mensagem (3a) | **M2 ✔** |
| `users` / enum `role` | valor novo `viewer` (leitura sem exportação) | Painel para "cliente leitura" | M6 |

**Fica de fora por minimização (D6):** CPF, CEP, sexo e idade. O importador **recusa** mapear colunas com esses cabeçalhos para `contacts.attributes` (lista de bloqueio), o que fecha o risco apontado na auditoria (`backend/app/services/campaign_recipients.py:408`).

## 4. Migrações e rollback

| # | Migração | Tipo | Downgrade | Risco |
|---|---|---|---|---|
| 1+2+7+8 | **`a7d3c9e2f184_event_processing` (M2 ✔, uma migração):** colunas de fila/quarentena em `webhook_events` + conversão da quarentena do M1; `webhook_raw_bodies`; `wa_events`; `suppression_candidates`; `contacts.wa_user_id`; `delivery_inferred(_at)`, `outcome_at`, `send_snapshot` em `campaign_recipients`; correlação e snapshot em `messages` + trigger de imutabilidade; `occurred_at`/`wa_event_id` em `outcomes` | aditiva + conversão reversível da quarentena | completo: devolve a quarentena de canal ao formato do M1 (`processed_at` + `error='quarantined:…'`); quarentenas sem equivalente no M1 voltam à fila (não somem); apaga as tabelas e colunas novas: **perde definitivamente** bytes, eventos lógicos, candidatos (inclusive o bloqueio provisório D17), bloqueios 131026, snapshots e `auth_profile`. Em produção, só com backup e restauração testada | baixo. Validada só nos bancos temporários: upgrade → downgrade → upgrade, conversão de dados, trigger e comparação modelos × schema sem diferenças |
| M1b | **`b4e8f1c2d9a7_send_rate_slots` (M1b ✔):** tabela `send_rate_slots` | aditiva | apaga a tabela: perde só a agenda de ritmo (nenhum dado de negócio). O código anterior volta ao token bucket por processo, que **não** coordena workers: depois de um downgrade, um único worker | baixo. Validada só nos bancos temporários (upgrade da suíte + comparação modelos × schema) |
| M8.0 | **`c5d2e8a1f3b6_history_direction_unknown` (M8.0 ✔):** `messages.direction` aceita `unknown` (só o histórico usa) | aditiva (só amplia o CHECK) | volta o CHECK para `in`/`out` e **recusa** se houver linha `unknown` (convertê-la inventaria a direção) | baixo. Validada só nos bancos temporários (upgrade da suíte; downgrade recusado com `unknown`; downgrade e upgrade sem `unknown`) |
| M8.1 | **`d7e3f9b2a4c8_history_sync_metadata` (M8.1 ✔; o M8.2 e o M8.3 não têm migração):** `history_imports`, `history_import_chunks`, `history_import_raw`; `wa_events.history_chunk_id` + CHECK `one_source`; `messages.history_status`/`history_import_id`; `suppression_candidates.auto_resolution`/`history_import_id` | aditiva (tabelas novas e colunas nulas) | remove só estrutura vazia e colunas nulas; **recusa** se houver qualquer dado do M8.1 (PLANO_M8 §14.3) | baixo. Validada só nos bancos temporários (upgrade do zero; upgrade com dados anteriores preservados; downgrade recusado por gatilho; downgrade e upgrade sem dado do M8.1) |
| M8.4 | **`e9a4b6c1d3f5_history_provider_assessment` (M8.4 ✔):** `history_import_chunks.provider_error_count` (padrão 0) e `history_imports.provider_status` aceita `unavailable` | aditiva (coluna com padrão; CHECK ampliado) | volta o CHECK e remove a coluna; **recusa** se houver erro do provedor gravado ou importação `unavailable` | baixo. Validada só nos bancos temporários (upgrade sobre dado do M8.1; downgrade recusado por gatilho; downgrade e upgrade sem dado novo) |
| M8.5 | **`f2c7d9e4a6b8_message_media_references` (M8.5 ✔):** tabela `message_media` (referência de mídia sem arquivo; CHECKs contra detalhe sem identificador) e `messages.type` aceita `media_placeholder` | aditiva (tabela nova; CHECK ampliado) | remove a tabela e volta o CHECK; **recusa** se houver linha em `message_media` ou mensagem `media_placeholder` | baixo. Validada só nos bancos temporários (upgrade sobre mensagem anterior; CHECKs; downgrade recusado por gatilho; ida e volta sem dado novo) |
| M8.6 | **`a3e8c5f1b7d2_contact_app_entries` (M8.6, aguardando revisão):** tabela `contact_app_entries` (agenda do app WhatsApp Business por canal e telefone canônico: `present`/`removed`, nomes do app, horário da última ação; FK para `contacts` com CASCADE) | aditiva (tabela nova) | remove a tabela; **recusa** se houver qualquer linha | baixo. Validada só nos bancos temporários (CHECKs `present` exige contato e `removed_at` só em `removed`; CASCADE ao apagar contato; downgrade recusado com dado; ida e volta sem dado) |
| 3 | `api_tokens` | aditiva | `drop` (revoga todos os tokens) | baixo |
| 4 | `price_tables`, `currency`, `cost_amount`… + backfill `cost_currency='USD'` | aditiva + dados | `drop` das colunas novas; `cost_usd` intacto | médio (backfill em lote) |
| 5 | `consent_texts`, `lead_entries`, `campaign_uploads` | aditiva | `drop` (**perde uploads e leads**: só com backup e autorização) | médio |
| 6 | `campaigns.display_*`, enum `viewer` | aditiva | Valor de enum no Postgres não se remove com segurança: o downgrade mantém o valor e só para de usá-lo | baixo |
| 7 | `history_imports` (`suppression_candidates` já no M2) | aditiva | `drop` só **sem** candidatos pendentes ou confirmados (a supressão confirmada já está em `suppressions` e fica) | médio |

**Estratégia:**
- Uma migração por PR, sempre com `alembic upgrade` e `downgrade` testados no banco isolado (M0).
- Em produção: backup lógico verificado antes de cada `upgrade`, como no procedimento do UX-03B.0.
- Migração como etapa *one-shot* do release (M7).
- **Nunca** downgrade automático.
- O rollback de funcionalidade é por flag de ambiente (`EVENT_PROCESSOR_ENABLED`, `DATA_API_ENABLED`, `DASHBOARD_ENABLED`), sem reverter schema.
- **Ritmo (M1b):** não tem flag de desligar, de propósito: o limite do número é uma regra da Meta. Para ir mais devagar, basta reduzir `WA_NUMBER_RATE_LIMIT` (vale na próxima vaga, sem limpar estado). `WA_COEXISTENCE=false` só serve para número que não está em coexistência. **M1b.1:** `WA_RATE_MAX_START_LAG_MS` (padrão 25, máx. 200) é a cerca entre a autorização da vaga e o POST. Erro novo interno `RATE_DEFERRED` (POST não iniciado; a linha volta à fila sem gastar tentativa; texto ao usuário em `services/error_texts.py`). Sem mudança de schema nem de API.
- **Downgrade do M2 (`a7d3c9e2f184`) destrói dados.** Ele apaga definitivamente as tabelas `wa_events`, `webhook_raw_bodies` (bytes
  originais) e `suppression_candidates`. Os candidatos pendentes também somem, e com eles o bloqueio provisório de marketing do histórico
  (D17). Também apaga as colunas novas: bloqueios técnicos 131026 dos contatos, snapshots de envio, correlação/revisão das mensagens,
  `occurred_at`/`wa_event_id` dos desfechos e `auth_profile`. Ficam os envelopes (`webhook_events` com o payload JSON) e as supressões
  já confirmadas. **Aplicação futura em produção:** o `upgrade` exige backup lógico verificado e plano de recuperação aprovado. O
  `downgrade` exige autorização expressa, backup novo imediatamente antes e restauração testada. O caminho preferido é o rollback
  operacional (`EVENT_PROCESSOR_ENABLED=false`), que não perde nada.

## 5. Nova rota `/campanhas/:id/painel` (D1 aprovada)

**Rota e permissão:**
- Fica dentro de `ProtectedRoute` + `AppLayout` (`frontend/src/app/routes.tsx:32-46`), declarada depois de `/campanhas/:id`.
- Não colide: `/campanhas/nova` é estática e o React Router v7 a ranqueia acima.
- Papéis: `admin`, `analyst`, `operator`, `viewer`. O botão "Baixar Excel" aparece só para analyst+.
- Isolamento: hoje não há tenant. Todos os usuários veem todas as campanhas, como no resto do Pulso. Multi-tenant fica registrado como limitação e não entra no MVP.

**Componentes (pasta `frontend/src/pages/campaigns/dashboard/`):**

| Componente | Responsabilidade | Estados |
|---|---|---|
| `CampaignDashboardPage` | Rota, `useCampaignDashboard(id)` (TanStack Query; polling enquanto `running`), escopo `.theme-cluster` | carregando, erro, 403, 404 |
| `DashboardHeader` | Logo, `display_partner · display_date`, selo `Simulação`/`Produção` | — |
| `DashboardTitle` | Eyebrow, H1 "Resultado da campanha." ou o nome, botão "Voltar ao operacional" (link para `/campanhas/:id`) | — |
| `KpiCard` | Métrica com rótulo inequívoco, "Atualizado em" (momento real da leitura), ações Baixar e Atualizar | sem dados: "Ainda sem confirmação de entrega" (não mostra 0 fictício) |
| `FunnelCard` | Barras horizontais com `count`, `rate` e denominador escrito ("de 87 entregues") | denominador 0: "—" |
| `DailyChart` | SVG/Recharts com barras lime, valor acima das barras com contagem > 0, rótulos sem pular dias, `<details>` "Ver números por dia" com tabela acessível | série vazia |
| `ActivityTable` | Até 100 linhas; telefone mascarado; link "Abrir WhatsApp ↗" só se `wa_link_allowed`; vira cartões no mobile | vazia: "Nenhuma resposta ainda." |
| `DashboardFooter` | Nota "Status e responsável vêm do Pulso." | — |

**Tokens CSS:**
- Bloco `.theme-cluster { … }` em `frontend/src/index.css` com os tokens do `03` §4, mapeados para as variáveis já existentes (`--background`, `--card`, `--primary`, `--border`, `--muted-foreground` etc., `index.css:8-45`).
- Os componentes shadcn herdam o tema sem fork.
- Fonte Arial só dentro do escopo.

**Testes de segurança e de UI:**
- 401/403 por papel.
- Telefone nunca completo no DOM.
- O KPI não diz "entregues" quando o valor vem de aceitas.
- Fuso: um evento às 23:30 de Brasília (02:30 UTC) cai no dia certo.
- Série longa (90 dias) e campanha com 0 recipients.
- 100 mil recipients: as agregações usam os índices do §3, e o teste de carga sintético mede abaixo de 300 ms.
- Teclado e contraste AA.
- Snapshot sem PII.

**Comparação com a alternativa de substituir `/campanhas/:id`:**
- A rota aditiva reaproveita os serviços de backend (funil e contagens) e não duplica regra no front.
- O painel operacional continua com pausar, retomar, cancelar, falhas, orçamento e janelas.
- Substituir obrigaria a reescrever os testes de `CampaignDetailPage` (`*.test.tsx`) e misturaria operação com apresentação.
- Custo extra da aditiva: um arquivo de rota e um link.
