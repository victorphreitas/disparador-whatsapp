# Arquitetura do processamento de eventos (P0)

> **Revisão 2 (05/11/2026), M2 implementado.** Este documento descreve o que está no código. As divergências com a Revisão 1 foram
> eliminadas conforme as decisões confirmadas (1a, 2a, 3a, 4a): D14 sem reabrir campanha terminal; último clique válido pelo horário do
> evento, opt-out absoluto e manual protegido; snapshot imutável por tentativa/mensagem (D13); `EVENT_PROCESSOR_ENABLED=false` por padrão;
> D17 com bloqueio provisório de marketing. O que ficou de fora do M2 está marcado como **pendente** (§7).

As regras da `CLAUDE.md` valem sem exceção:
- regra 4: `unknown` nunca é reenviado (só reconciliado pelo webhook com `r:<id>`);
- regra 5: nenhuma regra de negócio na requisição (o receptor só autentica e grava);
- regra 6: status só avança;
- opt-out independe de `button_outcomes`.

## 1. Visão geral

```
360dialog/Meta ──HTTPS──► POST /webhooks/whatsapp ──commit──► webhook_events (JSON) + webhook_raw_bodies (bytes, D11)
                          (autentica; < 100 ms; 503 se                │
                           qualquer das duas gravações falhar)        ▼  laço "events" do worker (EVENT_POLL_SECONDS)
                                       ┌──── 1 envelope por transação: claim FOR UPDATE SKIP LOCKED LIMIT 1 ────┐
                                       │ [linha ou perfil direct] channel_verdict() → channel_mismatch|invalid_f.│
                                       │ parse(payload) → eventos tipados; InvalidEnvelope → invalid_format      │
                                       │ SAVEPOINT: para cada evento INSERT wa_events ON CONFLICT (event_key)    │
                                       │   novo → projeção + flush        repetido → ignora                      │
                                       │ UPDATE processed_at  → COMMIT (efeitos e marcação atômicos)             │
                                       └─────────────────────────────────────────────────────────────────────────┘
                                         + re-casador de status 'unmatched' · retenção dos bytes · resumo em system_status
```

Três camadas, cada uma derivável da anterior:
1. **`webhook_events`**: o envelope como chegou (JSONB), com colunas de controle (fila, tentativas, quarentena).
2. **`wa_events`**: um registro por **evento lógico**, com `event_key` UNIQUE. É a deduplicação que o `body_sha256` não faz.
3. **Projeções**: `campaign_recipients`, `messages`, `conversations`, `contacts`, `suppressions`, `outcomes`, `suppression_candidates`.

## 2. Parser (`backend/app/webhooks/parser.py`, função pura)

| `field` / caminho | Evento | `event_key` |
|---|---|---|
| `messages` → `statuses[]` | `STATUS` (`StatusInfo`: wamid, status, horário, recipient_id, recipient_user_id, callback, billable, categoria, errors) | `st:{wamid}:{status}`; `failed` → `st:{wamid}:failed:{code\|none}` |
| `messages` → `messages[]` | `INBOUND` (`InboundInfo`: id, from, BSUID, nome, horário, tipo, texto, botão, interativo, context.id) | `in:{id}` |
| `messages` → `errors[]` | `PROVIDER_ERROR` (só registro) | `er:{sha256 canônico}` |
| `smb_message_echoes` → `message_echoes[]` | `ECHO` | `ec:{id}` |
| `history` → `history[].threads[].messages[]` | `HISTORY` (com `errors[]` do valor → `PROVIDER_ERROR`) | `hi:{id}` |
| `message_template_status_update` | `TEMPLATE_STATUS` (só registro) | `tp:{sha256}` |
| `smb_app_state_sync` → `state_sync[]` | `STATE_SYNC` (só registro) | `ss:{sha256}` |
| outro `field` | `UNKNOWN` (registro, `detail` = nome do campo) | `un:{sha256}` |
| item malformado num envelope válido | `INVALID` (registro, `detail` curto) | `iv:{sha256}` |

- Envelope irreconhecível (`object` errado, sem `entry`, `entry`/`change` malformado) → `InvalidEnvelope(code)` → quarentena `invalid_format`.

### 2.1 Formato inválido × canal divergente (perfil `d360_production_direct`, revisão do M2)

`backend/app/webhooks/channel.py::channel_verdict` varre o envelope **inteiro** e separa dois casos. A autenticação vem antes e não muda:
sem Basic válido nada é gravado (401), nem em quarentena.

| Caso | Códigos | Quarentena | Recuperação |
|---|---|---|---|
| Divergência **comprovada**: o envelope declara outro canal | `waba_mismatch` (`entry.id` string diferente), `phone_number_mismatch` (`metadata.phone_number_id` string diferente) | `channel_mismatch` | só com o perfil atual direct e o canal coerente agora (409 senão) |
| Formato que **impede verificar** o canal | `unexpected_object`, `no_entries`, `malformed_entry`, `waba_id_missing`, `no_changes`, `malformed_change`, `metadata_missing`, `malformed_metadata`, `phone_number_id_missing` (ausente ou de outro tipo) | `invalid_format` | sempre reenfileirável; o processador confere o canal de novo |
| Linha aceita pelo direct, processada com o perfil atual **não** direct | `channel_unverifiable` | `channel_mismatch` | reenfileirar quando o perfil direct voltar e o canal casar |

- Divergência comprovada vence formato: um `change` malformado antes de um `change` de outro número não esconde a divergência.
- `webhook_events.auth_profile` grava o perfil que aceitou a linha. O processador exige a checagem de canal se a linha **ou** o perfil
  atual for direct. Assim, reenfileirar um `invalid_format` nunca pula o canal: sem canal verificável, a linha volta à quarentena sem efeito.
- Antes da revisão, o formato ruim no perfil direct virava `channel_mismatch`, e o requeue exigia `channel_ok`. Um envelope autenticado que
  nunca provou outro canal ficava preso: só podia ser descartado.
- Item malformado (status sem id/timestamp/valor válido, mensagem sem remetente…) **não derruba** os outros itens do envelope.
- Horário só do próprio evento (unix entre 2000 e 2100 → UTC). Fora disso, o item é `INVALID`. A ordem de chegada nunca é usada como horário.
- BSUID (`from_user_id`/`user_id`/`recipient_user_id`) é lido sempre.

## 3. Processador (`backend/app/webhooks/processor.py`)

- **Desligado por padrão** (`EVENT_PROCESSOR_ENABLED=false`, decisão 4a). Ligado só nos testes e no E2E isolado (`make e2e-up-webhooks`).
  Com ele desligado, os eventos se acumulam com segurança em `webhook_events`: é também o rollback operacional.
- **Um envelope por transação.** `process_one()` reivindica uma linha pendente (`processed_at IS NULL AND quarantined_at IS NULL AND
  (next_attempt_at IS NULL OR next_attempt_at <= now)`) com `FOR UPDATE SKIP LOCKED`, aplica tudo num SAVEPOINT e faz `UPDATE processed_at`
  na mesma transação. `run_once()` repete até `EVENT_BATCH_SIZE`.
- **Vários workers:** `SKIP LOCKED` garante que dois processadores nunca peguem o mesmo envelope; `wa_events.event_key` UNIQUE garante que
  o mesmo evento em envelopes diferentes seja aplicado uma vez; as linhas de negócio são travadas (`FOR UPDATE` no recipient e na mensagem).
- **Queda do worker no meio:** a transação inteira é desfeita, o lock some com a conexão e a linha continua pendente, sem gastar tentativa.
- **Falha ao aplicar** (exceção, deadlock): o SAVEPOINT é desfeito (nenhum efeito parcial), `attempts+1`, `error` = só o tipo da exceção,
  `next_attempt_at = now + EVENT_RETRY_BASE_SECONDS · 2^(n−1)` (teto 1 h). Na tentativa `EVENT_MAX_ATTEMPTS` → quarentena `processing_failed`.
  As gravações de falha usam `UPDATE` explícito (o rollback do SAVEPOINT pode expirar o objeto ORM).
- **Perfil `d360_production_direct`:** o canal é conferido de novo antes do parse (defesa em profundidade), para toda linha com
  `auth_profile = d360_production_direct` ou com o perfil atual direct (§2.1).
- **Flush por evento:** a sessão não faz autoflush; cada projeção é enviada ao banco antes do próximo evento do mesmo envelope.
- **Re-casador:** status `unmatched` é tentado de novo a cada `EVENT_REMATCH_SECONDS` por `EVENT_REMATCH_HOURS` (contado de
  `wa_events.created_at`) e depois vira `orphan`.
- **Retenção dos bytes:** apaga `webhook_raw_bodies` vencidos (`expires_at`) **só** de envelopes encerrados (processados ou descartados).
  Quarentena aberta guarda os bytes para a investigação.
- **Ganchos de falha** (`fault`, só testes): `before_apply`, `after_apply`, `before_commit`.

## 4. Projeções

### 4.1 Status de entrega (`backend/app/services/delivery_state.py`)

Casamento: `campaign_recipients.wamid` → senão `biz_opaque_callback_data = r:<id>` → senão `messages.wamid` (só a mensagem) → senão
`unmatched (wamid_unknown)`. Pelo callback:

| Recipient | Resultado |
|---|---|
| `sending` sem wamid (POST em curso) | `unmatched (callback_in_flight)`: o re-casador tenta depois que o sender gravar o wamid |
| `unknown` sem wamid, telefone do evento confere com o contato | **reconciliação**: `wamid`, `wa_id`, `sent_at`, `status=sent`, `contacts.last_marketing_sent_at` (marketing) e a mensagem de saída com o `send_snapshot` da tentativa; depois aplica o status |
| `unknown` com telefone divergente | `conflict (callback_recipient_mismatch)`, nada muda |
| já tem outro wamid / outro estado | `conflict`, nada muda |

Matriz de estados (rank `sent=1 < delivered=2 < read=3`):

| Evento \ recipient | `sent` | `delivered` | `read` | `failed` | `deferred` | outro (cancelado, suprimido…) |
|---|---|---|---|---|---|---|
| `sent` | ignorado (mensagem → `sent`) | ignorado | ignorado | ignorado | ignorado | `conflict` |
| `delivered` | → `delivered` | ignorado (`delivered_at = min`) | ignorado (`delivered_at = min`) | → `delivered` (prova vence) | → `delivered`, `next_attempt_at=NULL` (nunca reenvia) | `conflict` |
| `read` | → `read` (+`delivered_at`) | → `read` | ignorado (`read_at = min`) | → `read` | → `read`, `next_attempt_at=NULL` | `conflict` |
| `failed` 131049 | campanha `running/paused/scheduled` e `deferred_count=0` → `deferred` (+`DEFER_131049_HOURS`); senão `failed` (D14: concluída/cancelada nunca reabre) | ignorado | ignorado | registrado | registrado | `conflict` |
| `failed` 131050 | `failed` + supressão `marketing_opt_out` (`webhook_error`; nota com código, recipient, wamid, evento e horário) | ignorado | ignorado | registrado | registrado | `conflict` |
| `failed` 131026 | `failed` + **bloqueio técnico** do contato (sem supressão, sem mudar `opt_in_status`; §4.1.1) | ignorado | ignorado | registrado | registrado | `conflict` |
| `failed` outro | `failed` com `last_error_*` | ignorado | ignorado | registrado | registrado | `conflict` |
| `deleted` | registrado | registrado | registrado | registrado | registrado | registrado |

- Estados distintos (M2.3): **aceito** = recipient `sent` + mensagem `pending` (o que o sender grava); **enviado** = mensagem `sent`;
  **entrega confirmada** = `delivered_at` (por `delivered` ou `read`); **entrega inferida** = `delivery_inferred` (§4.2), nunca muda
  `status` nem `delivered_at`; **lido** = `read`; **falha definitiva** = `failed`; **desconhecido** = `unknown`.
- Horários: o menor visto (fora de ordem não atrasa). `failed` depois de entrega nunca suprime nem falha.
- `messages.status` segue a mesma monotonicidade, por `wamid`; um status tardio de uma tentativa anterior só atualiza a mensagem antiga.
- **Custo:** só `billable` e `pricing_category` (aprovado no escopo). Nenhum cálculo de custo no M2.

#### 4.1.1 131026 × 131050 (revisão do M2)

| Código | Significado (Meta) | Efeito | Consentimento |
|---|---|---|---|
| 131050 | o usuário escolheu parar de receber marketing desta empresa | supressão `marketing_opt_out`, origem `webhook_error`, com a evidência na nota; auditado (`suppression.create`) | é preferência do usuário: supressão global |
| 131026 | impossível entregar (sem WhatsApp, termos novos não aceitos, app antigo) | `contacts.delivery_blocked_until = horário do erro + UNDELIVERABLE_BLOCK_DAYS` (30), `delivery_block_code`, `delivery_blocked_at`; auditado (`contact.delivery_block`, `consent_changed: false`) | **não muda**: sem linha em `suppressions`, `opt_in_status` intacto |

- O mesmo vale para a resposta síncrona do POST (`ErrorKind.BLOCK_DELIVERY`, origem `send_response`) e para o webhook de status
  (origem `status_webhook`).
- A porta do sender recusa o contato bloqueado como `skipped` (código 131026, "bloqueado até dd/mm/aaaa"), **antes** de autorizar o
  POST. Depois do prazo, envia normalmente.
- O bloqueio só se estende, nunca encurta. Cai antes do prazo com prova de que o número recebe: mensagem recebida do contato ou
  `delivered`/`read`, desde que **posteriores** a `delivery_blocked_at`. Evento atrasado não libera. Tudo é auditado (`contact.delivery_unblock`).
- O CSV não vê o bloqueio como supressão: a precedência de consentimento (§13.5 do plano) não muda.
- Supressões `undeliverable` antigas, criadas antes desta revisão, **não** são convertidas pela migração (decisão pendente, `DECISOES.md`).

### 4.2 Mensagens recebidas (`backend/app/services/inbound.py`)

1. **Contato:** BSUID (`contacts.wa_user_id`) → `wa_id` com variantes BR → criado com `opt_in_status=unknown` (`INSERT … ON CONFLICT DO
   NOTHING`, seguro sob concorrência). Só BSUID sem contato → `needs_review (sender_unidentified)`. Completa `wa_id`, BSUID e nome se vazios;
   `last_inbound_at = max`. **Nunca** mexe no consentimento.
2. **Conversa:** upsert com `GREATEST` (horários só avançam); `window_expires_at = occurred_at + 24 h`; `unread_count+1` só se a mensagem é nova.
3. **Mensagem:** `messages(in, api)`, `ON CONFLICT (wamid) DO NOTHING`, com `context_wamid`, `correlation`, `needs_review`, `review_reason`,
   `wa_event_id`.
4. **Correlação** (D13/D15), sempre pelo `send_snapshot` **da mensagem respondida** (`context.id` → `messages.wamid`):
   - **Forte (texto):** `context.id` é uma mensagem de saída de campanha do **mesmo contato**.
   - **Forte (botão):** além do contexto, payload Pulso `r{id}|b{índice}` com `id` = recipient do contexto, botão existente no snapshot,
     payload e texto iguais aos do snapshot. Sem payload Pulso: um único botão do snapshot com aquele payload/texto.
   - **Conflito → revisão** (`needs_review`, sem desfecho): `button_without_context`, `payload_context_unknown`, `context_other_contact`,
     `snapshot_missing`, `payload_context_mismatch`, `payload_unknown_button`, `payload_snapshot_mismatch`, `payload_not_in_snapshot`,
     `button_text_mismatch`, `button_text_ambiguous`, `button_text_unknown`.
   - **Fraca:** texto sem contexto de campanha e **um único** envio (`sent/delivered/read`) ao contato em `ATTRIBUTION_WINDOW_DAYS`. Só
     `candidate_recipient_id`; fora do funil (sem `replied_at`, sem desfecho).
   - **Nenhuma:** o resto (inclusive botão de mensagem que não é de campanha, sem payload Pulso).
5. **Efeitos da correlação forte:** `replied_at = min`; `messages.campaign_recipient_id`; sem `delivered_at`/`read_at` →
   `delivery_inferred=true`, `delivery_inferred_at`.
6. **Opt-out (M2.5), antes do desfecho e para qualquer correlação:** botão com texto de descadastramento (`reply_rules.is_opt_out_button`,
   espelho do `isOptOutButton` do frontend) ou texto **igual** a uma palavra de `OPT_OUT_KEYWORDS` após normalização → `contacts.opt_out()`:
   global, imediato, idempotente, auditado. "Quero sair da lista" não conta. Vale qualquer que seja `button_outcomes`. Nenhuma mensagem é
   enviada em resposta e nenhuma mensagem informal reativa o contato (VOLTAR é a D12, não aprovada).
7. **Desfecho (decisão 2a):** só com correlação forte. Botão → `outcome` do botão no snapshot; sem mapeamento (ou "venda", que nunca é
   automática, D15b) → heurística `suggest_outcome`. Opt-out com correlação forte → `opt_out`. Cada evento grava uma linha em `outcomes`
   (`source=button|keyword`, `occurred_at`, `wa_event_id` UNIQUE). O desfecho do recipient é recalculado:
   - existe desfecho `manual` → intocado;
   - existe `opt_out` automático → `opt_out` (prioridade absoluta, nunca revertido);
   - senão, o de **maior `occurred_at`** (horário do evento, não da chegada), com `outcome_at`.

### 4.3 Echoes, histórico e eventos só registrados

| Evento | Projeção | O que **não** acontece |
|---|---|---|
| `smb_message_echoes` | `messages(out, app_echo)` na conversa do `to` (contato criado sem consentimento se faltar); `last_message_at` | não é envio de campanha, não abre janela, não mexe em `unread`, opt-out ou funil |
| `history` | `messages(origin=history)` com o horário original; conversa sem `unread` nem janela; mensagem já conhecida (mesmo wamid) não é sobrescrita | nunca funil, `replied_at`, desfecho, entrega inferida, consentimento ou `last_inbound_at` |
| `history` com pedido de saída **do contato** (botão ou palavra-chave) | `suppression_candidates(pending)` + auditoria → a porta do sender recusa **marketing** ao contato enquanto houver candidato pendente (D17). Conciliação por analista: confirmar → `opt_out` definitivo; descartar → só com justificativa e opt-in **posterior** ao pedido | o contato não vira `opted_out` antes da conciliação; contato já suprimido não gera candidato |
| `message_template_status_update`, `smb_app_state_sync`, `errors[]`, desconhecidos, itens inválidos | só `wa_events` (`recorded`/`invalid`) | nenhuma pausa de campanha nem alteração de template/contato no M2 |

### 4.4 Snapshot imutável por tentativa (D13, decisão 3a)

- A porta do sender monta `send_snapshot` (`backend/app/services/send_snapshot.py`) junto com a autorização do POST: recipient, campanha,
  tentativa, `deferred_count`, `config_version`, template (id, nome, idioma, categoria, fingerprint) e botões (índice, texto, payload,
  desfecho configurado naquele instante).
- Fica em `campaign_recipients.send_snapshot` (tentativa corrente) e é copiado para `messages.send_snapshot` da mensagem aceita (e da
  reconciliada). Um trigger (`messages_send_snapshot_immutable`) impede alterar o snapshot de uma mensagem depois de gravado.
- Uma nova tentativa (131049 adiado) gera outra mensagem com outro snapshot; a resposta tardia à mensagem antiga é lida pelo snapshot antigo.

## 5. Quarentena e recuperação (M2.6)

| Motivo | Origem | Recuperação (`/admin/webhook-events`, só admin, auditado) |
|---|---|---|
| `channel_mismatch` | receptor ou processador, perfil direct: divergência comprovada ou `channel_unverifiable` | reenfileirar **só** se o perfil atual for direct e o envelope casar com o canal configurado agora; senão 409 `channel_still_mismatched` (nunca mistura canais) |
| `invalid_format` | receptor (perfil direct: formato que impede verificar o canal) ou processador (parse) | reenfileirar sempre (o processador confere o canal de novo para linhas do direct, §2.1); ou descartar |
| `processing_failed` | processador, após `EVENT_MAX_ATTEMPTS` | reenfileirar depois de corrigir a causa (zera tentativas); ou descartar |

- `GET /admin/webhook-events?state=pending|quarantined|dismissed`: metadados, sem payload.
- `GET /admin/webhook-events/{id}`: metadados, eventos lógicos (sem `data`), presença e integridade dos bytes (`raw_sha256_ok` recalculado
  no banco e comparado ao hash do receptor), `channel_ok`. A consulta é auditada (`webhook_event.view`).
- `POST …/{id}/requeue` e `POST …/{id}/dismiss`: justificativa obrigatória (≥ 10 caracteres), idempotentes, auditados.
- Reprocessar é seguro: eventos já aplicados estão em `wa_events` e não se repetem.

## 6. Bytes originais (D11)

- `webhook_raw_bodies(webhook_event_id PK, body bytea, sha256, expires_at, created_at)`, gravado pelo receptor **na mesma transação** do
  evento. Falha em qualquer das duas gravações → 503, nunca 200.
- CHECK no banco: `sha256 = encode(sha256(body), 'hex')`. Nenhum header é guardado; nenhuma rota expõe os bytes.
- `expires_at = recebimento + WEBHOOK_RAW_RETENTION_DAYS` (30, provisório até a decisão do controlador, D19).

## 7. Observabilidade, E2E e pendências

- `system_status["events"]`: `pending`, `oldest_pending_seconds`, `quarantined`, `unmatched`, `orphan`, `at` (a cada ciclo).
- Logs: só ids, contagens, `reason`/`detail` curtos e tipo de erro. Nunca payload, telefone, nome ou texto.
- E2E: `make e2e-up-webhooks` (`scripts/e2e_stack.sh up --webhooks`) exporta `MOCK_EMIT_WEBHOOKS=true`, `EVENT_PROCESSOR_ENABLED=true`,
  `E2E_WEBHOOKS=true` e um `WEBHOOK_BASIC_PASS` aleatório do ambiente. O guarda (`scripts/e2e_db.py`) só aceita webhooks/processador
  ligados com `E2E_WEBHOOKS=true` **e** `MOCK_WEBHOOK_TARGET` = API descartável (8002); as demais regras (banco descartável com
  marcador, mock, sem chave real) continuam. A autenticação não é afrouxada (perfil mock, `X-Mock-Token`).
- **Smoke integrado (`backend/tests/integration/test_event_smoke.py`, revisão do M2):** receptor real (uvicorn em 127.0.0.1, porta livre)
  → `webhook_events` + bytes → `Worker.run()` real → projeções. Usa só telefones sintéticos, o MockProvider emitindo webhooks por HTTP
  com `X-Mock-Token`, e o banco temporário do `make test`. Os processos E2E existentes e o `disparador_e2e_tmp` não são tocados.
  Fase 1, com `EVENT_PROCESSOR_ENABLED=false` (rollback operacional): 10 envios, 40 envelopes gravados e pendentes, bytes guardados,
  nenhum `wa_event`, recipients em `sent`, nenhuma supressão. Fase 2, com o processador ligado: fila drenada, recipients em `read`,
  nenhuma quarentena, nenhum `unmatched`/`invalid`, 10 mensagens recebidas ligadas ao evento, "SAIR" → supressão, nenhum envio a mais.
- **Pendente (fora do M2):** webhook `user_preferences` da Meta (retomada de marketing depois do 131050); alertas automáticos (webhook parado, lag, quarentena) e exposição em `GET /system/status`; script de
  reconstrução de projeções; atualização de `templates.status` e pausa por `PAUSED/DISABLED`; nome por `smb_app_state_sync`; `VOLTAR`
  (D12); importador completo do histórico (M2.8); fixtures de `smb_app_state_sync`, `history` 2593109 e BSUID sem `wa_id`.
