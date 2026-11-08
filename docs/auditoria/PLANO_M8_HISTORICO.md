# M8 — Recuperação do histórico da coexistência: auditoria e plano

| Campo | Valor |
|---|---|
| Data | 06/11/2026 |
| Estado | Arquitetura **aprovada em princípio** pelo Victor (06/11/2026). **M8.0 a M8.6 aprovados** (§13–§19; M8.6 com ressalvas documentais, tratadas no §20.4). **M8.7 executado localmente** (§20), aguardando revisão. Proposta do M7: `PLANO_M7_ONBOARDING.md`. Nenhuma chamada à 360dialog/Meta, nenhum banco existente migrado, nenhum onboarding |
| Responsáveis técnicos | Victor e Arede |
| Cliente | Augusto (acesso conforme o papel, a definir: decisão H6) |
| Número | O número oficial da Cluster, informado pelo proprietário do projeto. **Não registrado aqui** |
| Substitui | A linha M8 do `PLANO_TRANSFORMACAO.md` §2 fica como resumo; este documento é o detalhamento |

Convenção: **[DOC]** = documentado em fonte oficial, citada; **[CÓDIGO]** = verificado no código, com arquivo; **[HIPÓTESE]** = não
confirmado, não pode virar contrato; **[PROVISÓRIO]** = resposta inicial do suporte (chamado 215476743122080), ainda sem especialista.

---

## 1. O que as fontes dizem — e onde divergem

### 1.1 Fontes consultadas (06/11/2026, só leitura de páginas públicas)

| # | Fonte | O que diz sobre histórico |
|---|---|---|
| F1 | 360dialog, *Coexistence onboarding* (`docs.360dialog.com/docs/hub/embedded-signup/coexistence-onboarding`) | Sincronização de histórico e contatos é **opcional**, ligada no passo do QR code. "360dialog direct clients do not use a partner-configured webhook URL, so you can sync the history and then **download it from the 360dialog Hub**." "This option is not available for Clients who use an integration Partner." **Sem prazo, sem formato de arquivo, sem regra de novo download** |
| F2 | 360dialog, *Webhook reference* (`…/messaging/webhook/webhook-reference`) | Evento `history` no envelope `{id, event, data}`, com `data.history[].metadata.{phase, chunk_order, progress}`, `threads[].messages[]` e `history_context.status`; variante recusada com `errors[]` código **2593109**. "Sent once, in the minutes after onboarding succeeds, **to the partner-configured URL**. 360dialog direct clients instead download the history from the 360dialog Hub." `smb_message_echoes` no formato Meta (`entry/changes`), no webhook **do número**. `smb_app_state_sync` vai à URL do parceiro e ao webhook do número **depois de configurado** |
| F3 | 360dialog, *Coexistence* (`…/resources/phone-numbers/coexistence`) | "It's possible to sync message history…" (só isso). Echoes no webhook do número; companion devices não suportados não geram webhook; o app precisa ser aberto a cada 13 dias |
| F4 | 360dialog blog, *WhatsApp coexistence sync* (sem data; cita fonte Meta de 22/09/2026) | "copies up to **180 days** of one-to-one chats … **one time, within 24 hours** of connecting." Pedido fora do prazo → erro **2593108**; segundo pedido → **2593107**. "Files come through only for media sent in the **14 days** before connecting." Grupos nunca. **"Your software starts the sync with one call to Meta's SMB App Data API"** (`POST /<PHONE_NUMBER_ID>/smb_app_data`, `sync_type=history`). Até 3 fases, chunks fora de ordem, fase vazia não gera webhook, `progress=100` = fim |
| F5 | Meta, *Onboarding WhatsApp Business app users* (`developers.facebook.com/…/onboarding-business-app-users`) | Mesmo endpoint e `sync_type` (`history`, `smb_app_state_sync`), uma vez cada; "you have 24 hours to synchronize … otherwise they must be offboarded". Fases: **0** = dia 0–1, **1** = dia 1–90, **2** = dia 90–180 ("phases do not indicate completion"). `history_context.status` ∈ `delivered, error, pending, played, read, sent`. **Mídia no histórico chega como `type=media_placeholder`, sem id**; um webhook de histórico separado traz o id da mídia "only for media messages sent within 14 days of onboarding" (outro trecho diz "within the last two weeks of your query": **divergência interna da Meta**). `smb_app_state_sync.action` ∈ `add`, `remove` |
| F6 | 360dialog, *Upload, retrieve or delete media* | Mídia recebida por webhook fica disponível **7 dias**; o link de download vale **5 minutos** (`GET waba-v2…/whatsapp_business/attachments/…`, `D360-API-KEY`) |
| F7 | `PERGUNTAS_SUPORTE_360DIALOG.md` | Q1 [PROVISÓRIO]: conta de **cliente direto**. Q4/Q5: a resposta inicial sobre o evento `history` para cliente direto **diverge** da documentação |

### 1.2 Diferenças auditadas

| Ponto | Parceiro / Meta (F4, F5) | Cliente direto 360dialog (F1, F2) | Consequência para o plano |
|---|---|---|---|
| Como chega | Webhook `history` na URL do parceiro (F2) ou do app Meta (F5) | **Download no Hub** (F1, F2) | Caminho principal = arquivo do Hub (já decidido pelo Victor em 06/11/2026). **Não presumir** que o cliente direto recebe `history` no webhook do canal |
| Quem dispara | O software chama `smb_app_data` em até 24 h (F4, F5) | Não documentado. F1 só diz "sync the history and then download it" | Pergunta nova Q15: o Hub dispara sozinho? Precisamos chamar algo via `waba-v2`? **Se for preciso e não fizermos em 24 h, o histórico se perde** (F5) |
| Prazo | 24 h após a conexão para **pedir** (F4, F5) | Não documentado para o download | Tratar 24 h como **prazo duro** para tudo (pedir, baixar, conferir o arquivo). Não presumir que o arquivo fica no Hub depois |
| Dois pedidos | A documentação recente da 360dialog (F4) e a da Meta (F5) exigem **dois** pedidos, cada um uma única vez e dentro das 24 h: `sync_type=history` (conversas) **e** `sync_type=smb_app_state_sync` (contatos). Contatos alterados depois chegam sozinhos por webhook | F1 só fala em ligar "history and contact sync" no QR code; **o procedimento para cliente direto (se o Hub faz os dois pedidos, ou se nós precisamos fazê-los) depende de confirmação do suporte** (Q15) | O checklist §10 trata os **dois** pedidos como obrigatórios na janela. Perder o de contatos não perde conversas, mas só se refaz com offboard + novo onboarding |
| Repetição | Uma vez; só com offboard + novo onboarding (F4, F5) | Novo download do mesmo arquivo: não documentado | Baixar uma vez, guardar o arquivo cifrado com SHA-256, nunca depender de baixar de novo |
| Formato | Envelope de webhook documentado (F2, F5) | **Não documentado** | O núcleo do importador usa o contrato **documentado** (o `value.history[]` da Meta, §5.1). O adaptador do arquivo do Hub só é escrito com uma amostra oficial (Q4). [HIPÓTESE, não usar como contrato]: o arquivo é uma lista dos mesmos envelopes |
| Mídia | Placeholder + id só para ≤ 14 dias (F4, F5) | Não documentado no Hub | Referência de mídia sem conteúdo (§3.6). Se a mídia for desejada, download em ≤ 7 dias (F6): decisão H4 **antes** do onboarding |
| Envelope | `entry/changes` (Meta) | `{id, event, data}` (F2) | O M2 só aceita `entry/changes`; o envelope `event/data` vai para a quarentena, **preservado** (§2.1) |

---

## 2. Diagnóstico do suporte atual (M2)

### 2.1 O que já existe [CÓDIGO]

| Capacidade | Onde | Estado |
|---|---|---|
| Receptor grava envelope + bytes (D11) com commit antes do 200 | `app/webhooks/whatsapp.py` | Pronto; vale para qualquer `field` |
| `field=history` no formato Meta | `parser._parse_history`: percorre `history[].threads[].messages[]`, chave `hi:{id}` | Parcial: **ignora** `metadata.phase/chunk_order/progress` e `history_context` |
| Envelope `{event:"history", data}` (formato do parceiro, F2) | `parser.parse` → `InvalidEnvelope("unexpected_object")`; teste `test_history_envelope_outside_meta_format_is_quarantined` | Quarentena: bytes e JSONB guardados, nada projetado. Bom (nada se perde), mas sem adaptador |
| Projeção do histórico | `inbound.apply_history` | `messages(origin=history)`, nunca funil/janela/consentimento (D17 regra 1, teste `test_history_never_changes_the_funnel`); opt-out → `suppression_candidates` pendente + bloqueio de marketing (teste `test_history_opt_out_blocks_marketing_until_reconciled`); descarte só com opt-in posterior (teste `test_history_candidate_dismissed_only_with_later_consent`) |
| Idempotência | `wa_events.event_key` único (`hi:{wamid}`) + `messages.wamid` único (`on_conflict_do_nothing`) | Pronto: o mesmo id vindo do webhook e do arquivo não duplica — **desde que o arquivo use os mesmos wamids** [HIPÓTESE a verificar no M9] |
| Echo do app (`smb_message_echoes`) | `parser._parse_echo` + `inbound.apply_echo` | `messages(direction=out, origin=app_echo)`; não é envio de campanha nem abre janela (teste `test_app_echo_is_not_a_campaign_send`); status posterior casa pela `messages.wamid` (`delivery_state.apply_status` → `_apply_to_message`, só avança) e, se chegar antes do echo, fica `unmatched` e o re-casador tenta por 48 h |
| `smb_app_state_sync` | `parser` → `STATE_SYNC` | **Só registro.** Nome do contato e `add/remove` não são aplicados |
| Contatos | `inbound._contact_for` | Cria contato `opt_in_status=unknown` pelo `wa_id` (variantes BR); nunca toca consentimento. Contato do histórico **não** é disparável em marketing (D2) |
| Mídia | — | **Não existe** tabela de mídia. O objeto de mídia fica só no `payload` JSONB; `body` recebe a legenda. Nenhum download |
| Conciliação de opt-out | `/suppression-candidates` (analista/admin) | Pronto (D17); falta `history_import_id` e o relatório por importação |
| Vínculo de canal (D10) | `app/webhooks/channel.py` | Vale para webhooks; **não** para um arquivo importado (§3.9) |

### 2.2 `smb_message_echoes`: verificação

| Verificação | Resultado |
|---|---|
| Campo e formato batem com F2 (`entry/changes`, `message_echoes[]`, `from`=negócio, `to`=usuário) | **Sim** (fixture `tests/fixtures/webhooks/smb_message_echo.json`) |
| Persistido como mensagem de saída do app, sem efeito de campanha | **Sim** |
| Idempotente (reentrega do mesmo echo) | **Sim** (`ec:{id}` + `messages.wamid`) |
| Status do echo só avança e não regride | **Sim** (regra 6 aplicada a `messages`) |
| Avança `conversations.last_message_at` sem abrir a janela de 24 h | **Sim** |
| Lacunas (estado em 07/11/2026: E2 e E3 tratadas no M8.6/M8.5, §19.3; E1 e E4 continuam) | (E1) destino só por `to`; echo com destino só por BSUID cai em `needs_review` (`echo_recipient_unidentified`). (E2) `from` não é conferido contra o número do canal (o vínculo de canal confere `metadata`, só no perfil `direct`). (E3) mídia do echo sem referência estruturada. (E4) **Nenhuma evidência real**: o sandbox não tem coexistência; tudo comprovado só com fixture sintética |

### 2.3 Defeitos do caminho atual de histórico (corrigir no M8)

**Atualização 06/11/2026:** H-a e H-f corrigidos no M8.0, e a promoção histórico → ao vivo (§3.4) implementada (§13). H-b a H-e e H-g continuam abertos (M8.1, M8.2, M8.5).

| # | Defeito | Efeito |
|---|---|---|
| H-a | Direção: `from ≠ thread` → `out`. Item sem `from` vira **saída** | Mensagem do cliente pode ser gravada como do negócio, e o opt-out dela **não** vira candidato. Deve ser: `from` ∈ variantes do thread → `in`; `from` = número do negócio (ou `to` presente) → `out`; senão → `needs_review` |
| H-b | `media_placeholder` vira `type=unknown`, sem marca de mídia ausente | Inbox e análises não distinguem "mídia sem conteúdo" de "tipo desconhecido" |
| H-c | `history_context.status` descartado | Perde o último status conhecido da mensagem antiga |
| H-d | `metadata.phase/chunk_order/progress` descartados | Impossível provar completude |
| H-e | `upsert_conversation` sem `last_message_at` no histórico | Conversa só com histórico fica sem data e fora de ordem na lista |
| H-f | Opt-out de histórico para mensagem que já existe (wamid repetido): `message_id` volta nulo, candidato sem vínculo | Candidato sem a mensagem de prova |
| H-g | `wa_events.webhook_event_id` é obrigatório | Um arquivo do Hub não tem envelope de webhook: o importador não consegue reaproveitar `wa_events` sem migração |

---

## 3. Arquitetura recomendada

### 3.1 Princípio

**Um único núcleo, duas entradas.** O contrato canônico é o elemento de `history[]` documentado pela Meta (F5) e pela 360dialog
(F2): `{metadata:{phase, chunk_order, progress}, threads:[…]}` ou `{errors:[…]}`. Tudo vira esse "chunk canônico" antes de
qualquer projeção:

```
arquivo do Hub ──► adaptador Hub (só com amostra oficial, Q4) ──┐
webhook history (Meta entry/changes) ──► parser atual ──────────┼─► chunk canônico ─► validação ─► projeção M2 (apply_history)
webhook history (event/data, quarentena) ──► adaptador F2 ──────┘                       │
                                                                                         └─► relatório e conciliação
```

A projeção continua sendo a do M2 (`apply_history`), corrigida (§2.3). Não há caminho paralelo de gravação de mensagens.

### 3.2 Dados (migração aditiva, nunca aplicada em banco existente sem autorização)

| Tabela / coluna | Conteúdo |
|---|---|
| `history_imports` | `id`, `source` (`hub_file` \| `webhook`), `channel_phone_number_id`, `channel_waba_id`, `onboarded_at` (T0, informado e auditado), `file_sha256`, `file_bytes`, `status` (`uploaded` → `validated` → `applying` → `applied` → `reconciled` \| `failed` \| `aborted`), contadores, `created_by`, `dry_run_report` (JSONB sem conteúdo) |
| `history_import_chunks` | `import_id`, `ordinal` (posição no arquivo), `phase`, `chunk_order`, `progress`, `sha256` do chunk canônico, `status` (`pending`/`applied`/`invalid`), contadores, `error`. Único: (`import_id`, `sha256`) |
| `history_import_raw` | Bytes originais do arquivo, mesmo desenho da D11 (`CHECK` do SHA-256 no banco), retenção H5. Alternativa: objeto cifrado no storage do M7 com o hash no banco |
| `wa_events` | `webhook_event_id` passa a **nulo**; nova `history_chunk_id`; `CHECK (num_nonnulls(webhook_event_id, history_chunk_id) = 1)` (corrige H-g) |
| `messages` | `history_status` (texto do `history_context.status`, separado de `status` para não misturar com a regra 6); `history_import_id` |
| `message_media` | `message_id`, `kind`, `media_id` (nulo), `mime_type`, `sha256`, `filename`, `caption`, `availability` (`placeholder` \| `referenced` \| `downloaded` \| `expired` \| `failed`), `storage_key` (nulo), `available_until`, `source` |
| `suppression_candidates` | `history_import_id` (D17, item 2) |

### 3.3 Importação idempotente, transacional por lote, com checkpoints

1. **Recebimento** (sem efeito): o arquivo entra por `scripts/import_history.py upload` (admin), nunca pela UI no M8. Grava os bytes
   e o SHA-256. O mesmo SHA de uma importação já `applied` → recusa ("arquivo já importado", mostra o id).
2. **Validação e ensaio** (sem efeito em `messages`): normaliza em chunks canônicos; confere o canal (§3.9); gera o relatório
   `dry_run` (contagens por fase, threads, mensagens, placeholders, inválidos, direção indeterminada, candidatos de opt-out
   previstos, sobreposição com mensagens já gravadas). Nenhum telefone ou texto no relatório (hash curto do thread).
3. **Aplicação**: **uma transação por chunk** (ou por sub-lote de até N mensagens de um chunk grande; N inicial 500, medido no
   ensaio). Na mesma transação: `wa_events` (`hi:{wamid}`, `history_chunk_id`), projeção `apply_history`, contadores do chunk,
   `status=applied`. O checkpoint é o próprio chunk (`status`, e `item_offset` quando há sub-lote). Queda no meio: a transação
   aberta some; a retomada começa no primeiro chunk/sub-lote não aplicado.
4. **Idempotência em três níveis**: arquivo (SHA), chunk (`import_id`, `sha256`), mensagem (`event_key` e `messages.wamid`).
   Reimportar o mesmo conteúdo, por arquivo ou por webhook, produz **zero** mensagens novas.
5. **Concorrência**: um `pg_advisory_lock` por canal impede duas importações do mesmo número ao mesmo tempo. A importação
   **não** usa o processador de eventos do worker: roda no próprio script, com o mesmo código de projeção.

### 3.4 Fora de ordem e eventos ao vivo durante a importação

- Chunks fora de ordem (F4, F5): a ordem de aplicação é irrelevante para o resultado, porque cada mensagem é independente
  (chave pelo wamid) e os horários da conversa usam `GREATEST`. A completude é medida no fim (§3.7), não pela ordem.
- Webhooks ao vivo continuam sendo recebidos e processados normalmente. Conflitos possíveis e regra:

| Situação | Regra |
|---|---|
| Live (API/echo) primeiro, histórico depois, mesmo wamid | Histórico não altera nada (já é assim). Contado como "duplicada: já recebida ao vivo" |
| Histórico primeiro, live depois, mesmo wamid (dia 0, fase 0) | A projeção ao vivo **continua aplicando os efeitos** (opt-out, janela, correlação; já é assim em `apply_inbound`) e passa a **promover** a linha: `origin` → `api`/`app_echo`, `wa_event_id` → o evento ao vivo, preservando `history_status` e `history_import_id` |
| Status ao vivo para uma mensagem do histórico | Aplica em `status` (só avança). `history_status` nunca sobrescreve `status` |
| Opt-out ao vivo durante a importação | Supressão global imediata (regra atual). Candidato do histórico para o mesmo contato vira "já suprimido" |
| Opt-out no histórico **mais antigo** que um opt-in posterior | Candidato pendente (D17); descarte só com evidência posterior |

### 3.5 Transição histórico → webhook sem perda

1. **T0** = horário da conclusão do onboarding (registrado na hora, por quem fez, em `history_imports.onboarded_at`).
2. O webhook do número é configurado **imediatamente** depois do onboarding (M9). Do cadastro em diante, tudo chega por
   webhook e é guardado mesmo com o processador desligado.
3. A fase 0 cobre o dia 0–1 (F5): a sobreposição esperada é absorvida pelo wamid.
4. **Lacuna possível** entre T0 e o cadastro do webhook (Q5 sem resposta; F1 diz "Webhooks are logged and available"). Medida:
   cadastro em minutos; comparação manual, no app, das conversas com atividade nesse intervalo (amostra registrada no
   checklist §7); conversa com atividade no app sem nenhum registro no Pulso no intervalo → marcada `gap_suspected` no relatório.
5. Grupos nunca vêm (F4, F5); mensagens de dispositivos companheiros não suportados também não (F3). O relatório declara essas
   exclusões; nada é "completado" de outra fonte.

### 3.6 Mídia ausente, sem inventar conteúdo

- `media_placeholder` → `messages.type = media_placeholder` (novo valor), `body` nulo, linha em `message_media` com
  `availability=placeholder`, sem id, sem legenda inventada, sem miniatura, sem transcrição.
- Webhook de histórico posterior com o id da mídia (≤ 14 dias, F5) → casa pela mensagem e passa a `referenced`, com `mime_type`,
  `sha256`, `available_until` (recebimento + 7 dias, F6).
- **Download não entra no M8.** Se a decisão H4 for "guardar mídia", o download é um job separado, autorizado, que grava
  `downloaded` + `storage_key` cifrado e confere o `sha256`; vencido → `expired`. Falha → `failed`, com motivo, sem retry infinito.
- A UI/API (M4) mostra "Mídia não disponível no histórico" para `placeholder`/`expired`. Análises contam mídias pelo
  `availability`, nunca como texto vazio.

### 3.7 Completude e reconciliação (critérios verificáveis)

Duas completudes **separadas**, nunca somadas num único "ok":

**A. Completude técnica da importação** (responsabilidade do Pulso; tem de ser 100%):
1. Identidade contábil, exata, por importação e por conversa:
   `mensagens no arquivo = novas + duplicadas_ao_vivo + duplicadas_reimportação + inválidas`.
   A direção desconhecida **não** é exclusão: a mensagem é gravada com `direction=unknown` e entra em `novas`; o relatório
   mostra quantas das novas estão em revisão.
2. Todo chunk do arquivo com `status=applied` ou `invalid` (com motivo); nenhum `pending` ao fim.
3. Reimportação do mesmo arquivo → 0 novas.
4. Banco ⊇ arquivo para os wamids válidos (consulta de conferência incluída no relatório).
5. Candidatos de opt-out: `pending = 0` antes do primeiro marketing pós-onboarding (gate do M9, D17 item 5).

**B. Completude do histórico fornecido pelo provedor** (fora do controle do Pulso; só é medida e declarada):
1. `progress = 100` visto em pelo menos um chunk (F4, F5). Sem ele: `provider_incomplete`.
2. Variante recusada (`errors[]` com 2593109) → `provider_declined`.
3. Por fase: `chunk_order` recebidos. [HIPÓTESE] sequência contínua por fase → lacuna gera `chunk_gap_suspected` (alerta,
   não falha), até a semântica ser confirmada. Fase sem mensagens não gera webhook (F4): fase ausente não é falha.
4. Exclusões por desenho, declaradas: grupos e dispositivos companheiros não suportados; mídia sem id fora dos 14 dias.
5. `gap_suspected` por conversa (§3.5).

Estados finais possíveis: técnica `complete` × provedor `complete | incomplete | declined | unknown`. Exemplo: "importação
tecnicamente completa de um histórico que o provedor entregou incompleto" é um resultado válido e precisa ser dito assim.

Por **conversa** (thread), no relatório (hash curto do telefone, nunca o número):
`mensagens no arquivo`, `gravadas`, `já existentes (por origem)`, `inválidas`, `direção desconhecida`, `placeholders`,
`primeira/última data`, `maior intervalo entre a última do histórico e a primeira ao vivo`, `gap_suspected`.

### 3.8 Contatos (`smb_app_state_sync`)

**Revisado no M8.6 (§19.2):** o nome do app **não** vai para `contacts.name`; fica em `contact_app_entries`.

`add` → completa `name` só se vazio (como `_remember_ids`), guarda a origem; `remove` → só registra. **Nunca** cria consentimento
nem altera supressão. Contato do app sem conversa não vira alvo de campanha (`opt_in_status=unknown`, D2).

### 3.9 Autenticidade do arquivo (D10)

O arquivo não tem assinatura nem passa pelo receptor autenticado. Compensações:
- só admin importa; tudo auditado (`history_import.*`, com SHA, tamanho e contagens; sem conteúdo);
- `metadata.phone_number_id` e `display_phone_number` de **todos** os chunks precisam bater com o canal configurado
  (`D360_PHONE_NUMBER_ID`), a mesma regra do `channel.py`; divergência → importação recusada inteira;
- download feito por pessoa autorizada direto no servidor de produção (M7), sem passar por notebook pessoal.

---

## 4. Matriz de lacunas

| # | Lacuna | Tipo | Bloqueia | Proposta | Fase |
|---|---|---|---|---|---|
| L1 | Formato do arquivo do Hub | Externa (Q4) | Adaptador Hub | Amostra oficial; até lá, núcleo no contrato documentado | M8.0 |
| L2 | Quem dispara a sincronização para cliente direto | Externa (Q15) | M9 inteiro | Pergunta ao suporte **antes** do onboarding | M8.0 |
| L3 | `wa_events` exige webhook (H-g) | Código | Importador | Migração aditiva §3.2 | M8.1 |
| L4 | Direção do histórico (H-a) | Código (defeito) | Opt-out correto | Direção só com prova + `unknown` em revisão | **M8.0, feito** |
| L5 | Fase/chunk/progresso (H-d) | Código | Completude | Chunk canônico + `history_import_chunks` | M8.2 |
| L6 | `history_context.status` (H-c) | Código | Fidelidade | `messages.history_status` | M8.2 |
| L7 | Envelope `event/data` em quarentena | Código | Caminho secundário | Adaptador F2 + reprocessamento da quarentena (admin) | M8.2 |
| L8 | Importador, checkpoints, retomada | Código | M9 | §3.3 | M8.3 |
| L9 | Relatório e reconciliação | Código | Aceite | §3.7 | M8.4 |
| L10 | Mídia (H-b) | Código + decisão H4 | Inbox/análise | `message_media` sem download | M8.5 |
| L11 | Contatos do app | Código | Nomes | §3.8 | M8.6 ✔ (§19) |
| L12 | Echo por BSUID, `from` não conferido (E1, E2) | Código | Robustez | Aceitar `to_user_id` se documentado; conferir `from` contra o número | M8.6: E2 ✔; E1 pendente (BSUID não documentado) |
| L13 | Promoção histórico → ao vivo (§3.4) e H-f; H-e | Código | Transição | Promoção e H-f no M8.0 (feito); H-e no M8.2 | M8.0 / M8.2 |
| L14 | Ensaio cronometrado | Processo | M9 | Arquivo sintético grande | M8.7 |
| L15 | Controlador, base legal, papéis (H1–H3, H6) | Decisão | **Qualquer dado real** | §6 | antes do M9 |
| L16 | Produção pronta (M7: backup, storage cifrado, retenção) | Infra | **Qualquer dado real** | M7 | antes do M9 |
| L17 | Echoes reais nunca vistos (E4) | Evidência | Aceite do M9 | Echo de teste no checklist §7 | M9 |

---

## 5. Contratos e exemplos sintéticos

Todos os números, ids e textos abaixo são **fictícios** (faixa 55219000000xx, ids `SYNTH`).

### 5.1 Chunk canônico (contrato do núcleo = elemento de `history[]`, F2/F5)

```json
{
  "metadata": {"phase": 1, "chunk_order": 2, "progress": 60},
  "threads": [
    {
      "id": "5521900000011",
      "messages": [
        {"from": "5521900000011", "id": "wamid.SYNTH.H1", "timestamp": "1754000000", "type": "text",
         "text": {"body": "Vocês têm o tamanho M?"}, "history_context": {"status": "read"}},
        {"from": "5521900000000", "to": "5521900000011", "id": "wamid.SYNTH.H2", "timestamp": "1754000300",
         "type": "text", "text": {"body": "Temos sim!"}, "history_context": {"status": "read"}},
        {"from": "5521900000011", "id": "wamid.SYNTH.H3", "timestamp": "1754000600",
         "type": "media_placeholder", "history_context": {"status": "delivered"}},
        {"from": "5521900000011", "id": "wamid.SYNTH.H4", "timestamp": "1754100000", "type": "text",
         "text": {"body": "SAIR"}, "history_context": {"status": "read"}}
      ]
    }
  ]
}
```

Envelope de canal que acompanha cada chunk: `{"phone_number_id": "SYNTH_PHONE_ID", "display_phone_number": "5521900000000",
"waba_id": "SYNTH_WABA_ID"}` (vem de `metadata`/`entry.id` no webhook; no arquivo do Hub, a confirmar em Q4).

### 5.2 Variante recusada

```json
{"errors": [{"code": 2593109, "title": "History sync is turned off by the business from the WhatsApp Business App",
             "message": "…", "error_data": {"details": "…"}}]}
```

### 5.3 Envelope do parceiro (F2), aceito só pelo adaptador

```json
{"id": "SYNTH-EVT-1", "event": "history",
 "data": {"id": "SYNTH_WABA_ID", "messaging_product": "whatsapp",
          "metadata": {"display_phone_number": "5521900000000", "phone_number_id": "SYNTH_PHONE_ID"},
          "history": [ <chunk canônico 5.1> ]}}
```

### 5.4 Resultado esperado da projeção do exemplo 5.1

| wamid | direction | origin | type | body | history_status | Efeito |
|---|---|---|---|---|---|---|
| H1 | in | history | text | "Vocês têm o tamanho M?" | read | nenhum no funil/janela |
| H2 | out | history | text | "Temos sim!" | read | — |
| H3 | in | history | media_placeholder | nulo | delivered | `message_media(availability=placeholder)` |
| H4 | in | history | text | "SAIR" | read | `suppression_candidates(pending, rule=keyword, history_import_id)` + bloqueio de marketing |

### 5.5 Relatório (forma; sem telefone e sem texto)

```json
{"import_id": 1, "status": "applied", "file_sha256": "…", "onboarded_at": "2026-11-20T13:05:00Z",
 "progress_100_seen": true, "phases": {"0": {"chunks": [1]}, "1": {"chunks": [1, 2, 3]}, "2": {"chunks": []}},
 "messages": {"in_file": 4, "new": 4, "dup_live": 0, "dup_reimport": 0, "invalid": 0, "direction_unknown": 0},
 "media": {"placeholder": 1, "referenced": 0},
 "opt_out_candidates": {"pending": 1, "confirmed": 0, "dismissed": 0},
 "threads": [{"thread": "h:3f9a1c", "in_file": 4, "stored": 4, "existing": 0, "invalid": 0,
              "first_at": "2025-08-01T00:13:20Z", "last_at": "2025-08-02T03:00:00Z", "gap_suspected": false}],
 "excluded_by_design": ["group_chats", "unsupported_companion_devices"]}
```

### 5.6 Interface

- `python -m scripts.import_history upload --file F --onboarded-at ISO` → id; `validate --import ID` (dry-run);
  `apply --import ID --confirm-database NOME` (mesmo padrão do `convert_undeliverable_suppressions`); `report --import ID`;
  `resume --import ID`.
- API somente leitura no M8: `GET /history-imports`, `GET /history-imports/{id}` (admin). Upload pela UI fica fora.

---

## 6. Privacidade, acesso e retenção — exigidos **antes** de qualquer dado real

| # | Requisito | Situação |
|---|---|---|
| H1 | **Controlador definido.** D19 fala em "Bodytech/Felipe"; o contexto atual é a Cluster (cliente: Augusto). Quem é o controlador das conversas da Cluster e quem é o operador (Pulso)? Contrato/termo de operador | **Aberto** |
| H2 | **Base legal e finalidade** para importar 180 dias de conversas de terceiros (atendimento, análise de conversas, campanhas, resultado comercial). Cada finalidade futura listada; análise por IA (Fase 2) **não** está coberta sem nova decisão | **Aberto (controlador)** |
| H3 | **Minimização (D6):** importar texto e metadados; mídia só se H4 = sim; nada de CPF/CEP extraído do texto | Proposta |
| H4 | **Mídia:** guardar arquivos (download em ≤ 7 dias, F6) ou só referências? | **Aberto; decidir antes do onboarding** |
| H5 | **Retenção (D19):** arquivo do Hub até a conciliação + margem (D19 já prevê); `messages` do histórico pelo gatilho "última interação". Se o prazo do controlador for curto, mensagens de 180 dias podem nascer vencidas: decidir antes | **Aberto (controlador)** |
| H6 | **Papéis:** quem lê conteúdo de mensagens. Proposta: admin (Victor, Arede) lê tudo; Augusto com papel `analyst` lê conversas da Cluster e relatórios; `operator` sem conteúdo do histórico até o M4 definir escopos. Hoje **nenhuma rota expõe conteúdo de mensagens** (só M4) | **Aberto (Victor + Augusto)** |
| H7 | Logs e relatórios sem telefone nem texto (hash curto); arquivo cifrado em repouso; nada em notebook pessoal; acesso ao servidor nominal | Proposta |
| H8 | Pedido de titular (acesso/eliminação) cobre o histórico importado e os backups (janela de rotação do M7) | Depende do M7 |

---

## 7. Impactos de M7, D10 e D19

- **M7 é pré-requisito do M9 (já está no plano) e também do arquivo real:** o importador só roda com dado real no banco de
  produção, com backup verificado **antes** da importação (ponto de restauração), storage cifrado para o arquivo (e mídia, se
  H4), job de retenção cobrindo `messages` de histórico, `message_media` e `history_import_raw`, monitoramento de disco.
  Tamanho estimado: ~1–3 KB por mensagem de texto no JSONB + bytes originais; 100 mil mensagens ≈ 0,3–0,6 GB. Cabe nas VPS
  comparadas (D4), mas entra no dimensionamento do backup.
- **D10:** o arquivo não passa pelo receptor; a autenticação vira controle de acesso + vínculo de canal (§3.9). O webhook do
  número, configurado no M9, continua exigindo a D10 fechada (`D360_DIRECT_WEBHOOK_CONFIRMED`) — sem ela, **não há** fluxo ao
  vivo em produção e a transição §3.5 não acontece. **A D10 precisa estar fechada antes do onboarding**, não depois.
- **D19:** acrescentar linhas para `message_media`, `history_import_raw` e `history_imports` (metadados, sem conteúdo: prazo de
  auditoria). Supressões confirmadas a partir do histórico seguem a regra das supressões (nunca eliminadas pelo job).
- **T11:** o onboarding e a importação acontecem com `WA_REAL_SEND_ENABLED=false` em todos os workers. Nenhum envio é
  necessário para o M9; o primeiro marketing só depois de zero candidatos pendentes.

---

## 8. Plano incremental (cada fase com autorização própria)

Fases redefinidas em 06/11/2026 para que a primeira seja autocontida. Todas usam só dados sintéticos e bancos descartáveis.
**Nenhuma depende da amostra real do Hub**, exceto o leitor do Hub (última linha), que fica pendente.

| Fase | Objetivo | Entrega | Depende de | Critério de aceite | Esforço |
|---|---|---|---|---|---|
| **M8.0** Classificação segura do histórico | Prioridades 1–5: direção só com prova; desconhecida e ambígua preservadas para revisão; zero efeito comercial; opt-out histórico como candidato; idempotência histórico × ao vivo | `direction=unknown` (migração `c5d2e8a1f3b6`, só amplia o CHECK); `history_direction.py`; `apply_history` corrigido; promoção da linha do histórico pelo evento ao vivo (API e echo); script de conversão de supressões conta "SAIR" de direção desconhecida | — | Sem `from` → `unknown` + revisão, nunca `out`; "SAIR" de `in`/`unknown` → candidato, de `out` → nada; nenhum efeito em funil, desfecho, janela, `last_inbound_at`, bloqueio técnico, consentimento; ao vivo antes → histórico não muda nada; histórico antes → linha promovida e efeito ao vivo uma vez; reentregas → 1 mensagem, 1 candidato; downgrade recusa com `unknown` | **feito** (§13) |
| **M8.1** Metadados de sincronização | Prioridade 6: guardar importações, fases, chunks e checkpoints | Migração aditiva: `history_imports`, `history_import_chunks` (fase, `chunk_order`, `progress`, SHA, status, checkpoint), `history_import_raw` (bytes + CHECK do SHA); `wa_events` com origem webhook **ou** chunk (CHECK de exatamente uma); `messages.history_status`, `messages.history_import_id`; `suppression_candidates.history_import_id`; `suppression_candidates.auto_resolution` (`direction_out` ⇒ `dismissed`, `already_suppressed` ⇒ `confirmed`, sempre decisão do sistema: CHECKs) — **só a estrutura**; serviço de ciclo de vida `history_imports.py` (registro, chunks, checkpoints, retomada, sem commit) | M8.0 | upgrade/downgrade/upgrade no banco temporário; modelos = schema; CHECKs recusam linha inválida; nenhum dado existente muda | **feito** (§14)
| **M8.2** Chunk canônico e entrada por webhook | Normalizar tudo no contrato documentado (§5.1) | Parser lê `phase/chunk_order/progress` e `history_context`; adaptador do envelope `{event, data}` (F2) e reprocessamento da quarentena (admin); webhook `history` registra o chunk (`source=webhook`); `history_status` nunca toca `status`; `last_message_at` da conversa pelo histórico (H-e); **resolução automática dos candidatos** (§14.1): direção provada `in` → confirma/concilia; provada `out` → descarta com auditoria; ainda `unknown` → pendente; supressão independente já existente → resolve sem duplicar | M8.1 | Mesmo conteúdo em envelope Meta e F2 → mesmas mensagens; quarentena reprocessada sem duplicar; `history_status` com status ao vivo posterior → `status` só avança; cada regra do §14.1 testada, inclusive "nunca remover supressão válida porque outro candidato foi descartado" | **feito** (§15)
| **M8.3** Importador de arquivo canônico | Importação idempotente, transacional por chunk, com checkpoint | `services/history_import.py` + `scripts/import_history.py` (`upload`, `validate`, `apply --confirm-database`, `resume`, `report`); entrada = arquivo **sintético no formato canônico** (JSON Lines de chunks §5.1), não o do Hub; lock por canal; vínculo de canal (§3.9) | M8.2 | 2× → 0 novas; falha injetada → retomada com contagens idênticas; canal divergente → recusa inteira; arquivo + webhook do mesmo conteúdo → 0 duplicatas; funil intacto (impressão digital); 2 importações simultâneas → uma espera | **Feito (§16)**; arquivo = um documento JSON, não JSON Lines (§16.1) | 8–10 h |
| **M8.4** Relatório e as duas completudes | Prioridade 9 (§3.7) | Relatório técnico × provedor, por importação e por conversa, sem telefone e sem texto | M8.3 | Identidade contábil exata; sem `progress=100` → técnica `complete` + provedor `incomplete`; 2593109 → `declined`; nenhum telefone/texto no relatório. **Feito (§17)**; sem nenhum progresso o provedor fica `unknown` (não `incomplete`) e há `unavailable`; o relatório por conversa ficou para depois (§17.7) | 4–5 h |
| **M8.5** Mídia indisponível | Prioridade 7 | `type=media_placeholder`; `message_media` (`placeholder`/`referenced`/…); casamento do webhook posterior com o id; **sem download** | M8.1, M8.2 | Placeholder sem conteúdo e sem legenda inventada; webhook com id → `referenced` + `available_until`; nenhuma chamada externa **Feito (§18)**; sem `available_until` (prazo não confirmado para o histórico) e com o estado `unknown` para tipo não reconhecido | 3–4 h |
| **M8.6** Contatos do app e echoes | `smb_app_state_sync` e lacunas E1/E2 | `add` → nome só se vazio; `remove` → só registro; echo: `from` conferido contra o número; BSUID se documentado | M8.2 | Consentimento e supressão nunca mudam; echo de outro `from` → revisão | 3–4 h |
| **M8.7** Ensaio e runbook | Caber na janela de 24 h | Gerador de arquivo sintético grande (2 mil conversas, 100 mil mensagens, 3 fases, chunks embaralhados, mídia, opt-outs, direções ambíguas); runbook do M9 | M8.3–M8.6 | upload → relatório < 2 h no hardware do M7 (ou estimativa local documentada); retomada medida | 3–4 h |
| **Leitor do Hub** (pendente) | Prioridade 8 | Leitor do arquivo do Hub → chunks canônicos | **amostra oficial** (Q16) | Fixtures derivadas da amostra, anonimizadas | 2–4 h |
| | **Total restante** | | | | **~31–42 h** |

**Novas perguntas ao suporte (acrescentar a `PERGUNTAS_SUPORTE_360DIALOG.md`, sem enviar até autorização):**
- **Q15** Cliente direto: os **dois** pedidos de sincronização (`history` e `smb_app_state_sync`, uma vez cada, em até 24 h,
  conforme a documentação recente) são feitos pelo Hub a partir do consentimento no app, ou precisamos chamar algum endpoint
  (equivalente ao `smb_app_data` da Meta) via `waba-v2`? Qual, e em quanto tempo?
- **Q16** O arquivo do Hub: formato (JSON?), estrutura (os mesmos envelopes `history` com `phase/chunk_order/progress`?), exemplo
  fictício, por quanto tempo fica disponível, se pode ser baixado de novo, e se os ids são os mesmos wamids dos webhooks.
- **Q17** Mídia do histórico: o arquivo traz ids de mídia (≤ 14 dias)? Como e até quando baixar?
- **Q18** `smb_app_state_sync` para cliente direto: chega ao webhook do número ou também só pelo Hub?
- **Q19** Eventos entre o fim do onboarding e o cadastro do webhook do número: são reenviados ("logged and available", F1)?

---

## 9. Critérios de aceitação do M8 (sem dado real)

1. Importar o mesmo arquivo sintético 2× → segunda execução com **0** mensagens novas; mesmo conteúdo por webhook → 0 novas.
2. Falha injetada em qualquer chunk → retomada conclui com contagens idênticas a uma execução sem falha.
3. `campaign_recipients` e outcomes com impressão digital idêntica antes/depois (D17 regra 1).
4. Opt-out do cliente no histórico → candidato pendente + marketing bloqueado; opt-out do **negócio** (mensagem `out` com "SAIR")
   → nada. Item sem direção determinável → revisão, nunca `out`.
5. Identidade contábil do relatório exata; relatório sem telefone e sem texto.
6. Completude técnica e do provedor relatadas separadamente: sem `progress=100` → provedor `incomplete`; 2593109 → provedor `declined`.
7. `media_placeholder` → referência sem conteúdo; nada inventado.
8. Canal divergente → importação inteira recusada, auditada.
9. Histórico seguido de evento ao vivo com o mesmo wamid → linha promovida, efeitos ao vivo aplicados uma vez.
10. Ensaio cronometrado < 2 h e runbook revisado pelo Victor.
11. `make test` e `make lint` verdes; nenhuma chamada externa nos testes.

---

## 10. Checklist da janela de 24 h (M9; nada disto é executado no M8)

**Antes (D-7 a D-1):** M7 em produção com backup restaurado em teste · D10 fechada e `D360_DIRECT_WEBHOOK_CONFIRMED` decidido ·
Q15–Q19 respondidas por escrito · H1–H6 decididas · M8 ensaiado · `WA_REAL_SEND_ENABLED=false` em todos os workers
(`/system/status` → `real_send.workers.allowed = 0`) · `EVENT_PROCESSOR_ENABLED` decidido para o dia · responsáveis (Victor e Arede)
e a Cluster (dono do app no celular) com horário marcado · o app do celular atualizado e com o histórico que se quer copiar ·
amostra de 5 conversas recentes anotada (só ids internos/horários, sem conteúdo) para conferência.

| Marco | Ação | Evidência |
|---|---|---|
| T0 | Onboarding no Hub com **sincronização de histórico e contatos ligada** no QR (F1). Registrar T0 (UTC) | Print do Hub sem dados pessoais; T0 no registro |
| T0 + 5 min | Cadastrar o webhook do número (M9) e confirmar recepção (um echo de teste enviado **pelo app** e uma mensagem recebida) | `webhook_events` com `smb_message_echoes` e `messages`; L17 fechada |
| T0 + 15 min | Pedir **as duas** sincronizações, `history` e `smb_app_state_sync`, pelo procedimento confirmado na Q15 (se o Hub não fizer sozinho; autorização à parte). Cada uma só pode ser pedida uma vez | Resposta de cada pedido registrada (sem dados pessoais) |
| T0 + 1 h | Verificar no Hub se o histórico está disponível; verificar quarentena (`event/data`) e `field=history` no banco | Contagem, sem conteúdo |
| até T0 + 6 h | Baixar o arquivo **no servidor**; SHA-256; upload; `validate` (dry-run); revisar relatório | Relatório dry-run arquivado |
| até T0 + 8 h | Backup imediato; `apply`; `report` | Relatório com `progress_100_seen` |
| até T0 + 12 h | Conferir a amostra de 5 conversas; marcar `gap_suspected`; abrir os candidatos de opt-out | Registro da conferência |
| até T0 + 20 h | Se faltar algo (sem `progress=100`, Hub vazio): acionar o suporte **dentro da janela** (contingência §11) | Chamado aberto |
| antes de T0 + 24 h | Confirmar que os dois pedidos foram aceitos (ou que o Hub os fez); depois disso, só com offboard + novo onboarding | Registro |
| T0 + 24 h | Checkpoint: estado final da importação, candidatos pendentes, decisão sobre mídia (se H4 = sim, download até T0 + 7 dias) | Ata do checkpoint |

Gate para o primeiro marketing: candidatos pendentes = 0, D2 respeitada, T11 aberta só no worker autorizado.

---

## 11. Contingência: histórico indisponível no Hub

| Cenário | Ação |
|---|---|
| Hub mostra que a empresa recusou (equivalente ao 2593109) | Irrecuperável sem offboard + novo onboarding (F4, F5). Registrar; decidir com a Cluster se vale refazer (afeta o número; autorização expressa) |
| Hub sem arquivo dentro de T0 + 6 h | Chamado ao suporte **dentro da janela** citando Q15/Q16; conferir se chegou `history` por webhook (Meta ou `event/data` em quarentena) e importar por essa via com o adaptador F2 |
| Arquivo incompleto (sem `progress=100`, fase faltando) | Importar o que veio (idempotente), estado `incomplete`; suporte; nunca "completar" com outra fonte sem ids |
| Arquivo em formato inesperado | Guardar bytes e SHA; **não** improvisar parser na janela; escrever o adaptador depois, com o arquivo guardado (o arquivo não vence; a janela é para obtê-lo) |
| Nada recuperável | Aceite por escrito (Victor + Cluster): o Pulso começa em T0, só com webhook; conversas marcadas "histórico indisponível". Exportação manual de conversas pelo app (texto por conversa, sem ids) fica **fora** do importador: baixa fidelidade, sem idempotência, exigiria decisão própria de privacidade |
| Opt-outs antigos não recuperados | Risco declarado: sem histórico, um "SAIR" anterior a T0 não é conhecido. Mitigação: primeira campanha só para contatos com opt-in documentado (D2), que já é a regra |

---

## 12. Decisões pedidas ao Victor

1. Aprovar a arquitetura "um núcleo, duas entradas" com o contrato canônico documentado (§3.1) e a migração aditiva (§3.2).
2. Aprovar a ordem M8.0 → M8.7, com o adaptador Hub só depois da amostra.
3. Autorizar o envio de Q15–Q19 ao suporte (texto em §8).
4. Encaminhar H1–H6 (controlador, base legal, mídia, retenção, papéis de Augusto e da equipe).
5. Confirmar que o arquivo real só será tratado no servidor de produção do M7.

---

## 13. Execução do M8.0 (06/11/2026, local, dados sintéticos)

**Regra de direção** (`backend/app/services/history_direction.py`, função pura):

| `from` | `to` | Resultado |
|---|---|---|
| ausente/vazio | qualquer | `unknown` (`history_from_missing`) — **nunca** `out` |
| = contato (variantes BR) | ausente | `in` |
| = contato | presente | `unknown` (`history_direction_conflict`): `to` só existe em mensagem do negócio |
| = número do negócio (`metadata.display_phone_number`) | ausente ou = contato | `out` |
| = número do negócio | outro número | `unknown` (`history_direction_conflict`) |
| = contato **e** = negócio | — | `unknown` (`history_direction_ambiguous`) |
| outro, ou envelope sem o número do negócio | — | `unknown` (`history_from_unrecognized`) |

`unknown` grava `needs_review=true` e o motivo em `review_reason`; o evento fica `needs_review`.

**Efeitos:**
- Opt-out (botão ou palavra) em `in` **ou** `unknown` → candidato pendente (bloqueia marketing até a conciliação); em `out` →
  nada. Nenhum caminho cria consentimento ou supressão.
- Nenhum efeito comercial: funil, desfecho, correlação, janela, `last_inbound_at`, bloqueio técnico (131026) e consentimento
  intactos (teste com datas posteriores ao envio da campanha).
- `scripts/convert_undeliverable_suppressions.py`: "SAIR" com direção `unknown` conta como evidência de opt-out (o erro seguro
  é manter a supressão).

**Idempotência histórico × ao vivo** (`messages.wamid` único + `wa_events.event_key`):

| Ordem | Resultado |
|---|---|
| ao vivo → histórico | Linha ao vivo intacta; evento do histórico `recorded/history_duplicate_of_live`; nenhum candidato |
| histórico → ao vivo (mensagem recebida) | Mesma linha **promovida**: `origin=api`, `direction=in`, revisão limpa, `wa_event_id` = evento ao vivo; opt-out ao vivo aplicado uma vez; não lidas +1 uma vez; o candidato continua ligado à linha |
| histórico → echo | Promovida a `origin=app_echo`, `direction=out` |
| reentregas do histórico (bytes ou lote diferentes) | 1 mensagem, 1 evento, 1 candidato |

**Migração** `c5d2e8a1f3b6` (head novo): só amplia o CHECK de `messages.direction`. Downgrade recusa se houver `unknown`.
Aplicada **só** nos bancos temporários da suíte.

**Resíduos para as próximas fases:**
- Candidato criado por "SAIR" de direção `unknown`, cuja linha depois é provada `out` por um echo, continua pendente; o
  descarte hoje exige opt-in posterior. **Atualização:** estrutura no M8.1, implementação no M8.2 (§14.1).
- Candidato do histórico continua pendente quando o mesmo contato faz opt-out ao vivo (já suprimido): a conciliação o confirma
  sem efeito novo. **Atualização:** fechamento automático (`already_suppressed`) no M8.2 (§14.1).
- Contato criado a partir do histórico continua com `opt_in_status=unknown` (não disparável em marketing, D2).

## 14. Execução do M8.1 (06/11/2026, local, dados sintéticos)

### 14.1 Ciclo de vida do candidato de opt-out (decidido pelo Victor; estrutura no M8.1, implementação no M8.2)

Sem estado nem tabela novos: os estados existentes (`pending`, `confirmed`, `dismissed`) mais a coluna
`suppression_candidates.auto_resolution` (nula = pendente ou decisão humana).

| Situação | Transição | `auto_resolution` | Efeito |
|---|---|---|---|
| Direção provada `in` | `pending` → `confirmed` (conciliação) | nula ou `already_suppressed` | opt-out confirmado/conciliado (D17) |
| Direção provada `out` | `pending` → `dismissed` | `direction_out` | nada suprimido; candidato e trilha preservados |
| Direção ainda `unknown` | continua `pending` | nula | bloqueio provisório de marketing continua |
| Supressão independente já existe | `pending` → `confirmed` | `already_suppressed` | **nenhuma** supressão nova (não duplica) |
| Outro candidato descartado | — | — | **nunca** remove supressão válida |

Garantias no banco: `auto_resolution_matches_status` (`direction_out` só com `dismissed`, `already_suppressed` só com
`confirmed`, nunca `pending`) e `auto_resolution_by_system` (`decided_by` nulo, `decided_at` e `reason` obrigatórios).
O descarte não apaga a linha: auditoria preservada.

### 14.2 O que foi entregue

**Migração** `d7e3f9b2a4c8_history_sync_metadata` (head novo, sobre `c5d2e8a1f3b6`), só aditiva:

| Estrutura | Garantia |
|---|---|
| `history_imports` | identidade da importação e do canal (`channel_provider`, `channel_id`, WABA, número do negócio, T0); status técnico (`received → validated → applying → applied → reconciled`, `failed` retomável, `aborted` terminal) × status do provedor (`unknown/complete/incomplete/declined`); único (canal, SHA do arquivo); uma `applying` por canal (índice único parcial); `finished_at` ⇔ terminal; `failed` com código |
| `history_import_chunks` | fase, `chunk_order`, `progress` como **dado**; `ordinal` = ordem de chegada; único (importação, SHA do chunk) = reentrega idempotente; checkpoint `item_offset` com contadores que **somam** (CHECK); FK composta `(import_id, channel_id)`: chunk de outro canal é recusado pelo banco |
| `history_import_raw` | bytes originais; CHECK `sha256 = sha256(body)`; FK composta `(import_id, sha256)` = SHA declarado; `expires_at` nulo (D19 aberta: nenhuma retenção definitiva nem expurgo agendados) |
| `wa_events` | `webhook_event_id` nulo permitido + `history_chunk_id` (RESTRICT); CHECK `one_source` (exatamente uma origem) |
| `messages` | `history_status` (nunca toca `status`), `history_import_id` |
| `suppression_candidates` | `auto_resolution` + CHECKs (§14.1), `history_import_id` |

**Serviço** `backend/app/services/history_imports.py` (nada faz commit; o M8.3 decide a transação por chunk):
`register_file`, `open_webhook_import`, `add_chunk`, `mark_validated`, `begin_apply`, `next_pending_chunk` (SKIP LOCKED),
`resume_point`, `checkpoint`, `mark_chunk_invalid`, `finish_apply`, `fail_import`, `abort_import`. Erros com código
estável e mensagem em português sem nenhum valor recebido; auditoria só com fonte, estados e tamanho; log só com ids.

**Cenários cobertos** (`tests/integration/test_history_imports.py`, `test_history_sync_migration.py`): arquivo repetido →
mesma importação; mesmo arquivo em outro canal → recusa; chunks fora de ordem e reentregues; chunk de outro canal recusado
pelo serviço e pelo banco (inclusive trocando o canal da importação); arquivo só aceita chunks antes da validação, webhook
aceita durante a aplicação; contagens da validação; transições inválidas; uma aplicação por canal; checkpoint parcial,
queda antes do commit (nada some nem se repete), retomada após `failed`; dois aplicadores concorrentes não pegam o mesmo
chunk; completude do provedor nos quatro casos; `one_source`; estados válidos e inválidos do candidato; nada de telefone,
texto, wamid ou número do negócio em auditoria, log ou erro.

### 14.3 Rollback sem perda de dados

1. Downgrade para `c5d2e8a1f3b6` só roda se **nada** do M8.1 foi usado: nenhuma importação, nenhum evento sem webhook,
   nenhum `history_status`/`history_import_id`, nenhuma `auto_resolution`. Nesse caso remove só tabelas vazias e colunas
   nulas; os dados anteriores (inclusive `direction=unknown`) ficam intactos (testado).
2. Havendo dado do M8.1, o downgrade **recusa** e não apaga nada (cada gatilho testado isoladamente).
3. Para voltar mesmo assim: backup verificado, exportação das importações, decisão expressa. Nunca forçar.
4. ~~Rollback de código sem rollback de banco também é seguro~~ **Corrigido no M8.2 (§15.5): não é sempre seguro.** O código anterior ignora as tabelas e colunas novas (todas
   nulas ou com padrão).

### 14.4 Resíduos e riscos

- O serviço ainda não é chamado por nenhum caminho (parser, processador, script): M8.2/M8.3.
- `wa_events.webhook_event_id` nulo: o processador atual sempre preenche; as únicas leituras (admin de eventos) filtram
  por igualdade, então linhas de chunk só não aparecem lá. Tela/consulta por chunk fica para o M8.4.
- `channel_display_number` guarda o número do **negócio** (não é dado de cliente), usado para provar a direção.
- Bytes do arquivo sem prazo de expurgo até a D19; o banco de produção (M7) precisa de criptografia em repouso antes de
  qualquer arquivo real (§6).
- Validação da migração **só** nos bancos temporários; nenhum banco existente migrado.

## 15. Execução do M8.2 (06/11/2026, local, dados sintéticos)

### 15.1 Normalização (`backend/app/services/history_canonical.py`, funções puras)

| Entrada | Canal declarado | Situação |
|---|---|---|
| Webhook Meta, `field=history` | `entry.id` (WABA), `value.metadata.phone_number_id` e `display_phone_number` | suportado |
| Webhook 360dialog para parceiros `{id, event:"history", data:{id, metadata, history[]}}` (F2) | `data.id`, `data.metadata` | suportado (antes ia para a quarentena) |
| Arquivo sintético `pulso.history.canonical/1` (`{format, channel, history[]}`) | `channel` | suportado: testes e ensaio |
| Arquivo do Hub | — | **não suportado**: recusado (`history_file_format_unsupported`) até a amostra oficial (Q4/Q16) |
| Exemplo ilustrativo do suporte `{event, data:{phone_number_id, messages}}` | — | **não é o contrato**: continua na quarentena (`unexpected_object`) |

Os três formatos suportados viram o mesmo chunk canônico, com o mesmo SHA-256 (o do elemento `history[]`): o mesmo
conteúdo por formatos diferentes é aplicado uma vez. Preservados: elemento inteiro (identidade do chunk), mensagem
inteira em `wa_events.data`, fase/`chunk_order`/`progress` no chunk e em `wa_events.data.chunk`, `history_context.status`
em `messages.history_status` (só valores documentados; outro valor fica só no payload) e os **nomes** dos campos
desconhecidos em `wa_events.data.unknown_fields`. Forma irreconhecível (chunk sem `threads` nem `errors`, thread sem
`messages`, recusa 2593109 com mensagens…) → quarentena `invalid_format`, preservada, nunca adivinhada.

### 15.2 Pipeline e identidade do canal (`history_apply.py`, `processor.py`, `channel.py`)

- O processador manda as mudanças `history` (Meta) e o envelope F2 para o núcleo canônico; o parser deixa de projetar
  histórico (`parse(include_history=False)`). **Um único caminho de projeção** para webhook e arquivo.
- **Identidade do canal, em todos os perfis**, antes de qualquer efeito e para **todos** os chunks do envelope:
  phone_number_id declarado precisa ser o configurado; WABA e número do negócio, quando os dois lados têm, também.
  Divergência → quarentena `channel_mismatch` (`history_phone_number_mismatch`, `history_waba_mismatch`,
  `history_display_number_mismatch`); sem phone_number_id ou canal não configurado (ex.: sandbox) → `invalid_format`
  (`history_phone_number_missing`, `history_channel_unconfigured`). A recusa desfaz o envelope inteiro, inclusive
  mudanças ao vivo que vieram junto. Reenfileirar não relaxa nada: a conferência roda de novo.
- Arquivo: `validate_file_import` confere o canal declarado no arquivo contra o da importação → `failed` com o código,
  sem chunks; `apply_next_file_chunk` exige ainda que a importação seja do canal configurado **agora**.
- Perfil direct: o F2 passa pela mesma conferência de canal do receptor (`data.id`, `data.metadata.phone_number_id`).
  Nenhum outro `{event, data}` ganhou caminho; a autenticação (cabeçalhos) não muda com o formato do corpo.
- Webhook: uma importação `source=webhook` por canal, **aberta** (`received`) enquanto chegam chunks; cada chunk é
  validado, aplicado e tem checkpoint na mesma transação do envelope. Não toma a vaga "uma `applying` por canal" (o
  conteúdo é idempotente por wamid); o encerramento (status do provedor) fica para a conciliação do M8.4.
- Conversa: `last_message_at` avança pelo histórico (H-e). Funil, janela, `last_inbound_at`, consentimento: intocados.
- Mensagem já recebida ao vivo: nada ao vivo muda; só `history_status`/`history_import_id`, se vazios (o estado final
  não depende da ordem). `status` nunca vem do histórico.

### 15.3 Resolução automática dos candidatos (`suppression_candidates.py`)

| Evidência | Candidato pendente | Decidido por pessoa |
|---|---|---|
| Echo com o mesmo wamid (direção provada `out`) | `dismissed` + `direction_out` (também refina um `already_suppressed`) | confirmado → **contradição registrada**; nada muda |
| Evento ao vivo com o mesmo wamid (direção provada `in`) | com supressão válida → `already_suppressed`; sem → continua `pending` (confirmação humana, D17) | descartado + opt-out ao vivo → supressão (regra ao vivo) e **contradição registrada** |
| Supressão válida existente na criação do candidato | nasce `confirmed` + `already_suppressed` (trilha preservada), sem supressão nova | — |
| Supressão válida criada depois (qualquer caminho: `add_suppression`) | `already_suppressed` | intocado |
| Direção desconhecida | `pending` | — |

Supressão **válida** = `opt_out`, `marketing_opt_out` (131050) ou `manual`; bloqueio técnico (`undeliverable`) não conta.
Toda resolução automática grava `decided_at`, `reason` com a evidência (`wa_event N (echo)`, `suppression N (manual)`),
`decided_by` nulo, e auditoria `suppression_candidate.auto_resolve` com a evidência estruturada. Contradição =
auditoria `suppression_candidate.contradicted` + mensagem em revisão (`candidate_decision_contradicted`).
A pessoa pode rever a decisão automática (confirmar um `direction_out`; descartar um `already_suppressed` com
consentimento posterior), com `overrides_auto_resolution` na auditoria. Descartar nunca remove supressão. Nenhum
caminho cria opt-in ou mexe em campanha/desfecho. `reconcile_pending` resolve pendentes antigos já suprimidos.

### 15.4 Cenários testados (`test_history_canonical.py`, `test_history_sync.py`, `test_history_compat.py`)

Meta × F2 × arquivo → mesmo chunk; campos desconhecidos rastreados; formas irreconhecíveis; recusa 2593109 (no elemento
ou no value); item malformado = item inválido contado; quarentena F2 antiga reenfileirada sem duplicar; formato
ilustrativo continua na quarentena; identidade divergente ou ausente (webhook e arquivo, cada campo); envelope misto
desfeito por inteiro; canal não configurado; reenfileirar não mistura canais; dois workers concorrentes com chunks e
mensagens repetidos; falha entre chunks com nova tentativa; importação de arquivo com queda entre chunks e retomada;
`read` ao vivo não regride com `delivered` antigo; **as duas ordens** (histórico → ao vivo e ao vivo → histórico) com
opt-out e com echo chegam ao mesmo estado efetivo; regras do §15.3, inclusive contradições e revisão humana;
privacidade de logs, auditoria e motivos.

Estado efetivo comparado nas duas ordens: linha da mensagem (origem, direção, status, `history_status`, revisão),
consentimento, supressões, candidatos pendentes e desfechos. **Diferença esperada:** na ordem histórico → ao vivo fica
um candidato **resolvido** (trilha de auditoria); na ordem inversa não há candidato. Nenhum dos dois bloqueia nada.

### 15.5 Compatibilidade entre versões (revisão da §14.3, item 4)

| Combinação | Seguro? | Por quê |
|---|---|---|
| Código anterior ao M8.0 com banco que tem `direction='unknown'` | **NÃO** | o enum do código antigo não conhece `unknown`: ler a mensagem levanta `LookupError` (inbox, conversa, exportação). Testado |
| Código M8.0 com banco M8.1 (sem dado do M8.1) | sim | só tabelas e colunas novas, nulas; o processador antigo grava `wa_events` com `webhook_event_id`, que o `one_source` aceita. Testado |
| Código M8.0/M8.1 com dados do M8.2 | leitura sim | eventos com `history_chunk_id` (arquivo) não aparecem nas telas antigas (filtram por webhook); candidatos `auto_resolution` são lidos como confirmados/descartados |
| Workers de versões diferentes **ao mesmo tempo** (M8.1 e M8.2) | **NÃO** | o worker antigo aplicaria histórico **sem conferir a identidade do canal** e sem registrar chunk |
| API nova com worker antigo (ou o contrário) | não recomendado | mesma razão: quem processa histórico precisa ser M8.2 |

**Regra:** atualizar (ou voltar) a versão exige **parada coordenada de todos os workers** (runbook de emergência,
`EVENT_PROCESSOR_ENABLED=false` em todos, ou parar os processos), depois subir todos na mesma versão. Voltar o código
para antes do M8.0 só se não existir mensagem `unknown` (o downgrade do M8.0 já recusa nesse caso); com `unknown` no
banco, voltar só o código quebra a leitura. O M8.2 **não tem migração** (head continua `d7e3f9b2a4c8`).

### 15.6 Resíduos e riscos

- Arquivo do Hub sem leitor (amostra oficial pendente); orquestrador do arquivo (script, ensaio, sub-lotes,
  `--confirm-database`) e relatório ficam para o M8.3/M8.4. *(M8.3: orquestrador feito, §16; o leitor do Hub segue
  pendente.)*
- Bytes dos webhooks de histórico seguem a retenção D11 (`WEBHOOK_RAW_RETENTION_DAYS`); o JSON continua em
  `webhook_events.payload`. Decidir na D19 se o histórico precisa de prazo próprio.
- Histórico vazio ou de forma nova vai para a quarentena (conservador): pode gerar fila de análise se a Meta mudar o
  formato.
- Supressão apagada por admin não reabre candidatos `already_suppressed` (decisão humana posterior); avaliar no M8.4.
- Importação por webhook fica aberta até o M8.4; o status do provedor dela continua `unknown` até lá.
- Uma reentrega do histórico com evidência de direção melhor (ex.: agora com o número do negócio) não reclassifica a
  mensagem: a chave `hi:{wamid}` já existe. Só um evento ao vivo prova a direção depois.

## 16. Execução do M8.3 (07/11/2026, local, dados sintéticos)

Nenhum dado real, nenhuma chamada externa, nenhuma migração (o M8.3 **não tem migração**; usa as tabelas do M8.1),
nenhum banco protegido tocado, `.env` real não alterado, sem commit.

### 16.1 Formato de entrada

`pulso.history.canonical/1`: **um documento JSON** `{"format", "channel": {phone_number_id, waba_id,
display_phone_number}, "history": [elementos §5.1]}`. A §8 previa JSON Lines: trocado porque o canal declarado
precisa vir uma única vez, antes de qualquer chunk, e o SHA-256 cobre o arquivo inteiro. O arquivo do Hub **não** é
aceito (amostra oficial pendente, Q4/Q16): o leitor dele será um adaptador para este formato.

Recusas **antes de qualquer gravação** (nenhuma linha em `history_imports`, nenhum byte guardado):
`history_file_empty` (0 bytes ou só espaços), `history_file_not_json`, `history_file_format_unsupported`,
`history_file_malformed`, `history_file_without_chunks` (`history: []`), códigos de forma do chunk (§15.1),
`history_file_sha256_mismatch` (`--expect-sha256`), `history_channel_unconfigured`, `history_*_mismatch` /
canal não verificável (§15.2). Um item malformado ou com data inválida **não** recusa o arquivo: vira evento
`invalid` contado no relatório.

### 16.2 Script `backend/scripts/import_history.py`

| Modo | Conecta? | O que faz |
|---|---|---|
| `--file F` (padrão) | **não** | Verifica formato, canal (contra o provedor configurado), SHA, contagens, itens inválidos e datas futuras. Nada gravado |
| `--file F --apply` | sim | Registra (bytes + SHA), valida, aplica em lotes |
| `--resume ID` | sim | Retoma pelos bytes **guardados** (SHA reconferido; canal precisa ser o atual) |
| `--report ID` | sim | Só leitura |

Guarda do banco, em todo modo que conecta:
1. A URL vem **só** de `--database-url`; `--confirm-database` é obrigatório. O `backend/.env` nunca é usado como
   conexão (o argparse recusa a falta dos dois; a verificação recusa recebê-los).
2. Sem conectar: servidor local, `APP_ENV≠production`, nome fora dos protegidos (fixos: `disparador`,
   `disparador_test`, `disparador_sandbox`, `postgres`, `template0/1`; e os **nomes** de `DATABASE_URL` /
   `TEST_DATABASE_URL` lidos do `.env` sem usá-los para conectar), nome no padrão de descartável
   (`disparador_it_<hex>_test` ou `disparador_e2e_tmp`) e igual ao confirmado.
3. Conectado: `current_database()` = confirmado **e** marcador `COMMENT ON DATABASE` do descartável correspondente
   (`disparador-testes-descartavel` só vale para o padrão de testes; `disparador-e2e-descartavel` só para o E2E).
   Um marcador copiado para outro nome ou de outro tipo é recusado.
4. Mensagens de recusa sem URL nem senha. O script não roda migração.

Saída: JSON sem telefone, wamid, texto ou nome; código 0 = ok, 2 = recusado/falhou/ocupado.
Gerador: `python -m scripts.synthetic_history --out F` (determinístico, faixa fictícia `552199xxxxxxx`).

### 16.3 Execução (`backend/app/services/history_import_runner.py`, `history_apply.py`)

- **Um lote = uma transação = um checkpoint** (`item_offset` do chunk). Chunk maior que o lote (`--batch-size`,
  padrão 500) vira vários lotes; o lote nunca cruza dois chunks.
- **Trava por canal**: `pg_try_advisory_lock` de sessão numa conexão dedicada, segura do início ao fim; a segunda
  execução recebe `busy` (`history_import_busy`), sem esperar. Uma importação deixada em `applying` (processo
  morto) também bloqueia outra do mesmo canal (regra do M8.1), mas o **mesmo** arquivo a retoma.
- **Idempotência**: arquivo (SHA único → `already_applied`, 0 linhas), chunk (SHA do elemento + checkpoint),
  mensagem (chave `hi:{wamid}`; ao vivo já existente → `duplicate_live`, só COALESCE de `history_status`).
- **Falha**: exceção num lote → rollback só desse lote, importação `failed` com o código; `--resume` ou rodar o
  mesmo arquivo continua do último checkpoint. Queda do processo (sem marcação) → fica `applying`, retomável.
- **Consistência verificada no fim**: cada evento leva `data.import_category`; o relatório confere
  `new` = linhas de mensagem efetivamente criadas pelos eventos da importação e `processados = itens no arquivo`
  (`verification.consistent`).

### 16.4 Integridade temporal

- `conversation.last_message_at` só avança (`GREATEST`): evento ao vivo recente seguido de histórico antigo, chunks
  fora de ordem e mensagens repetidas não o fazem regredir. Conversa só com histórico recebe o mais recente.
- Data inválida → item `invalid`. Data mais de **10 min no futuro** (`HISTORY_MAX_FUTURE`) → item `invalid`
  `history_timestamp_future`, sem gastar a chave `hi:` e sem avançar `last_message_at`.
- Chunk sem mensagens: aplicado e contado, sem efeito.
- O histórico não toca `last_inbound_at`, janela de 24 h, opt-in, destinatários de campanha, desfechos, supressões
  nem funil (testado com impressão digital antes/depois).

### 16.5 Supressões: três situações que o relatório não mistura

`suppression_candidates.block_category` (precedência): `opt_out_proven` (opt_out por botão/palavra ao vivo) ·
`marketing_opt_out` (131050) · `opt_out_declared` (opt_out manual/importado) · `history_candidate_pending` ·
`blocked_manual` · `blocked_technical` · `not_blocked`.

- Candidato `already_suppressed` cuja supressão é **manual** conta como `blocked_manual`, nunca como opt-out
  comprovado: o contato fica bloqueado, mas não há prova de que pediu a saída.
- `history_request_unproven` conta à parte os contatos com pedido de saída no histórico ainda não comprovado
  (pendente ou resolvido só por já estar bloqueado).
- `opt_out_candidates.auto_already_suppressed` ≠ "confirmado": confirmação só por pessoa (`confirmed_by_person`).
- A API (`SuppressionCandidateOut`) expõe `auto_resolution` e `history_import_id` para a fila distinguir.

**Pendência obrigatória de go-live** (checklist **HS1**; antes rotulada D8, que colidia com a decisão D8): `DELETE /contacts/suppressions/{id}` (admin) remove a
supressão sem olhar a evidência histórica. Antes de produção: impedir ou exigir justificativa/dupla confirmação ao
liberar contato com candidato de descadastro no histórico (pendente ou `already_suppressed`), com auditoria.

### 16.6 Testes

`tests/integration/test_history_import_runner.py` (24) e `tests/unit/test_import_history_script.py` (16):
primeira importação (contagens = gerador); segunda idêntica (`already_applied`) e mesmo conteúdo com outros bytes
(0 novas); falha após lote e entre lotes → retomada; queda do processo → retomada pelo mesmo arquivo; duas
execuções simultâneas (uma `busy`); `applying` abandonada bloqueia outro arquivo; arquivo de outro número e de
outra WABA, malformado, vazio (0 bytes, espaços, `history: []`), JSON inválido, formato desconhecido, SHA
divergente → nenhum vestígio; retomada com canal trocado ou id inexistente; 3 000 mensagens; integridade
temporal (§16.4); nenhum efeito comercial; classificação comprovado × pendente × manual × técnico; guarda do
script (protegido, sem marcador, marcador de outro tipo, confirmação errada, host remoto, production, nada do
`.env`); saída sem telefone/wamid/texto.

Validação: `make test` **1837 passed** (banco temporário); `make lint` limpo (ruff, format, mypy); `tsc -b`
do frontend limpo (tipos do `SuppressionCandidateOut` editados à mão em `schema.d.ts`).

### 16.7 Resíduos e riscos

- Leitor do arquivo do Hub pendente (amostra oficial).
- O arquivo é lido inteiro na memória (verificação e aplicação). Suficiente para o volume sintético testado; medir
  no ensaio do M8.7 (100 mil mensagens) antes do M9.
- Status do provedor e relatório por conversa (as duas completudes) ficam para o M8.4; o relatório do M8.3 é
  técnico.
- Supressão apagada por admin não reabre candidato `already_suppressed` (§15.6) — coberto pela pendência HS1 do checklist.
- Tempo de 3 000 mensagens ≈ 10 s local: só referência; o número de verdade é o do M8.7.

## 17. Execução do M8.4 (07/11/2026, local, dados sintéticos)

Nenhum dado real, nenhuma chamada externa, nenhum banco existente migrado, `.env` real não alterado, sem commit.
**Uma migração nova**, aditiva, validada só nos bancos temporários: `e9a4b6c1d3f5_history_provider_assessment`
(head novo sobre `d7e3f9b2a4c8`).

### 17.1 Completude técnica (`history_import_runner.import_report` → `technical`)

Partição **exata** dos itens recebidos (cada item em uma, e só uma, categoria; CHECK `counts_add_up` por chunk):
`received = new + duplicate_live + duplicate_import + invalid + unprocessed`, com `processed = received −
unprocessed`. Subconjuntos, mostrados à parte e **sem somar** com a partição: `of_new.direction_unknown` (no momento
da importação), `of_new.needs_review` e `of_new.direction_unknown_now` (estado atual das linhas novas),
`of_duplicate_live.needs_review` (mensagens ao vivo postas em revisão por contradição com o histórico).

Conferência contra as linhas (`verification.consistent`): eventos `new` = contador `new` = linhas de mensagem
criadas; eventos `duplicate_live` = contador; eventos inválidos ≤ contador (inválido idêntico já visto não gera evento
novo). Vale também para a importação por webhook: os eventos são casados pelo envelope que trouxe o chunk **e** pelo
SHA do chunk gravado no evento.

Chunks: `registered`, `applied`, `invalid`, `pending`, `partially_applied`; `checkpoint` = próximo chunk pendente
(ordinal, `item_offset`, `item_count`); `failures` = todas as passagens para `failed`, com o código, lidas da
auditoria (a retomada limpa `error_code`; a auditoria agora guarda o código). Estado técnico: `complete` (aplicada,
sem pendente e consistente), `in_progress`, `failed`, `aborted` ou `inconsistent`.

### 17.2 Completude do provedor (`app/services/history_completeness.py`, puro → `provider`)

O fim do script **não** é completude. Estado, por precedência: `declined` (2593109) → `unavailable` (só erros do
provedor, sem mensagem e sem progresso) → `complete` (`progress = 100` e nenhum erro) → `incomplete` (progresso sem
100, ou 100 com erro) → `unknown` (nenhum progresso informado). Mudança em relação ao M8.1: sem nenhum progresso era
`incomplete`; agora é `unknown` (progresso desconhecido não prova falta).

- `final`: falso enquanto a importação não terminou; o estado é provisório (importação por webhook segue aberta).
- Por fase: chunks, `chunk_orders`, `without_order`, `gaps_suspected` (ordens ausentes entre a menor e a maior),
  `order_conflicts` (mesma ordem, conteúdos diferentes).
- `phases_without_chunks`: fase 0, 1 ou 2 sem chunk é **informação, não perda** (fase sem mensagem não gera chunk).
- Alertas (hipóteses; **nunca** mudam o estado): `no_provider_evidence`, `provider_errors`,
  `progress_100_with_provider_errors`, `chunk_order_gap_suspected`, `chunk_order_conflict`,
  `progress_regression_suspected` (progresso caindo ao longo de fase/ordem), `chunks_without_phase`, `unknown_phase`.
- Migração: `history_import_chunks.provider_error_count` (antes só o 2593109 tinha onde ficar, e o evento `er:` é
  deduplicado entre importações) e `provider_status = 'unavailable'`. O estado gravado no encerramento é o mesmo do
  relatório. A verificação offline (`--file` sem `--apply`) mostra a mesma avaliação como prévia.

### 17.3 Arquivos vazios (revisão da recusa de `history: []`)

| Entrada | Resultado |
|---|---|
| 0 bytes ou só espaços | recusa `history_file_empty`, nada gravado |
| JSON inválido, formato desconhecido, forma errada | recusa com o código de forma, nada gravado |
| `history: []` (documento válido, nenhum chunk) | **aceito**: técnica `complete`, `content = no_chunks`, provedor `unknown` + alerta `no_provider_evidence` |
| chunks sem mensagem (ex.: `threads: []` com `progress = 100`) | aceito: `content = no_messages`, provedor pelo progresso (`complete` no exemplo) |

O código `history_file_without_chunks` deixou de existir. **Não** se decidiu como o arquivo do Hub representa
"sincronização sem mensagens": o leitor do Hub (amostra oficial pendente) fará esse mapeamento para o formato canônico.

### 17.4 Consulta administrativa (`/admin/history-imports`, somente admin, somente leitura)

| Rota | O que devolve |
|---|---|
| `GET /admin/history-imports?limit&before_id` | importações: id, fonte, estado técnico e do provedor, contagens, SHA do arquivo, datas |
| `GET /admin/history-imports/{id}` | o relatório (§17.1 e §17.2), tipado (`HistoryImportReport`); consulta auditada |
| `GET /admin/history-imports/{id}/events?kind&category&after_id&limit` | eventos históricos: `origin` (`history_file` ou `history_webhook`), import, chunk (id e ordinal), envelope (só webhook), tipo, resultado, categoria, detalhe, data do evento, data de gravação, id da mensagem e `wamid_ref` (`h:` + 12 hex do SHA-256); auditada |

Nunca devolvem `data`, payload, bytes, texto, telefone, nome ou wamid completo. Os webhooks ao vivo continuam só em
`/admin/webhook-events`, que agora marca `carries_history` no envelope de sincronização `history`.

### 17.5 Contrato do frontend

`frontend/src/api/schema.d.ts` regenerado com o `openapi-typescript` do projeto a partir de um OpenAPI exportado em
processo isolado (sem servidor, sem banco, `env_file` desligado e variáveis fictícias; nada do `backend/.env`).
Comparação com a edição manual do M8.3: os blocos `CandidateAutoResolution` e `SuppressionCandidateOut` saíram
**idênticos** byte a byte; o arquivo antigo não tinha nenhuma linha divergente, só **faltas**. Além do M8.4, a
regeneração trouxe tipos do T11 que nunca tinham entrado (`RealSendApiConfig`, `RealSendOut`, `RealSendWorkers`,
`WorkerRealSend`).

### 17.6 Testes e validação

`tests/unit/test_history_completeness.py` (14), `tests/integration/test_history_report.py` (11),
`tests/integration/test_history_provider_migration.py` (1); `test_history_imports.py` (casos `unknown`,
`unavailable` e 100 com erro) e `test_history_import_runner.py` atualizados para o novo formato do relatório.
Cobrem: partição exata durante a falha e depois da retomada; reimportação e duplicata ao vivo sem dupla contagem;
os cinco estados do provedor pelo arquivo; fases, ordens e progresso; importação por webhook provisória e
consistente; rotas admin (403, 404, 422, filtros, origem, nenhum dado pessoal, auditoria); `carries_history`;
migração (preserva o M8.1, recusa o downgrade com dado novo, desce e sobe sem ele).

### 17.7 Resíduos e riscos

- Relatório **por conversa** (hash curto do telefone, §5.5) não foi feito; fica para quando a operação pedir.
- A importação por webhook continua aberta (`received`) e sem encerramento: o relatório dela é provisório
  (`final = false`). Quando e como encerrá-la é decisão pendente (ligada à janela do M9).
- Erros do provedor vindos por **webhook** contam por chunk, mas o evento `er:` não aparece em
  `/events` para essa origem (não leva o SHA do chunk).
- As lacunas de `chunk_order` e a regressão de progresso são hipóteses sobre a semântica da Meta: só alertas.
- Compatibilidade: código anterior ao M8.4 lendo uma importação `unavailable` levanta `LookupError` (só relatórios
  e scripts leem a tabela). Mesma regra da §15.5: parada coordenada, todos na mesma versão.
- Bloqueios de go-live do histórico no checklist, seção 5.1: HS1 (liberação administrativa), HS2 (leitor do Hub),
  HS3 (memória e desempenho em volume), HS4 (decisão D19 para os dados do histórico).

## 18. Execução do M8.5 (07/11/2026, local, dados sintéticos)

Nenhum dado real, nenhum download, nenhuma chamada externa, nenhum banco existente migrado, `.env` real não alterado,
sem commit. **Uma migração nova**, aditiva, validada só nos bancos temporários: `f2c7d9e4a6b8_message_media_references`
(head novo sobre `e9a4b6c1d3f5`).

### 18.1 Modelo (`message_media`, uma linha por mensagem)

| Disponibilidade | Motivo | Quando | O que é guardado |
|---|---|---|---|
| `referenced` | — | tipo de mídia (`image`, `video`, `audio`, `document`, `sticker`) com `id` | tipo, `media_id`, e só o que veio junto: `mime_type`, `sha256` (sem conferir), `filename` (só documento) |
| `unavailable` | `placeholder` | `type = media_placeholder` | nada além do motivo; o tipo original **não** é presumido |
| `unavailable` | `no_media_id` | tipo de mídia sem `id` | o tipo; nenhum detalhe |
| `unknown` | `unrecognized_type` | `unsupported`, tipo ausente ou novo | o valor recebido do tipo (só se tiver forma de identificador) |

CHECKs no banco: `media_id` existe se e só se `referenced`; mime, sha256 e nome só com `media_id`; motivo coerente com a
disponibilidade. Não há coluna de URL, arquivo, miniatura ou transcrição. A legenda continua só em `messages.body` (sem
cópia). `messages.type` ganhou `media_placeholder` (corpo nulo). Tipo não reconhecido continua `unknown` em
`messages.type`, e o valor original fica em `message_media.kind`. Mensagens de texto e de tipos estruturados (reação,
localização, contatos…) não ganham linha.

`available_until` (previsto na §3.6) **não** foi criado: o prazo de 7 dias (F6) é da mídia recebida por webhook ao
vivo, e o prazo da mídia do histórico não está confirmado (Q17). Os estados `downloaded`, `expired` e `failed` ficam
para quando houver download autorizado (decisão H4).

### 18.2 Idempotência e precedência (`app/services/message_media.py`)

- Só melhora, nunca regride: `unknown` < `unavailable` < `referenced`.
- Ao vivo (webhook ou echo) prevalece sobre o histórico; o histórico nunca muda a descrição gravada ao vivo, nem
  qualquer campo da mensagem ao vivo (status, tipo, corpo, origem).
- Empate → fica a primeira: um `media_id` gravado não é trocado por outro do histórico.
- Reentrega do histórico (evento `hi:` já existente, item contado como `duplicate_import`) ainda pode trazer a
  referência que faltava. Na linha que ainda é do histórico, ela corrige `media_placeholder` para o tipo real e
  completa o corpo vazio com a legenda.
- A promoção histórico → ao vivo (M8.2) mantém o id da mensagem, então a mesma linha de mídia é melhorada.
- Status de entrega e leitura nunca são tocados; a direção desconhecida continua desconhecida (só o echo prova).

### 18.3 Relatório

`media` no relatório da importação (mensagens novas, pela descrição gravada) e em `file.media` na verificação
offline: `referenced`, `unavailable_placeholder`, `unavailable_no_media_id`, `unknown_type`. Sem `media_id`, nome de
arquivo ou legenda. `frontend/src/api/schema.d.ts` regenerado do mesmo jeito do M8.4 (só acréscimos: `MediaCounts`).

### 18.4 Testes

`tests/unit/test_media_ref.py` (13), `tests/integration/test_history_media.py` (8),
`tests/integration/test_message_media_migration.py` (1). Cobrem: referência só com identificador, placeholder sem
arquivo, mídia sem identificador, tipos desconhecidos e `unsupported`, documento com nome, direção desconhecida
preservada; placeholder → referência e referência → placeholder chegando ao mesmo estado; duplicatas e chunks fora de
ordem com identificadores diferentes (fica o primeiro); ao vivo antes do histórico (nada muda); histórico antes do
ao vivo e do echo (a referência ao vivo prevalece; o echo prova a direção); reentrega por webhook de histórico;
mensagem de campanha enviada intacta; qualquer HTTP durante a importação faz o teste falhar (nenhum download);
migração (CHECKs contra detalhe inventado, downgrade recusado com dado novo, ida e volta sem ele).

### 18.5 Decisões registradas (Victor, 07/11/2026)

1. O encerramento da importação por webhook será definido no **M9**, considerando a conclusão informada pelo
   provedor e os eventos tardios (checklist HS6).
2. O relatório de reconciliação **por conversa** deve estar pronto **antes da importação real**, de preferência no
   **M8.7** (HS5).
3. A remoção administrativa indevida de supressão continua bloqueando o **primeiro envio comercial** (HS1, etapa D).
4. O leitor definitivo do Hub depende do arquivo oficial (HS2, etapa C).

O checklist agora separa as etapas A (conexão do canal em coexistência), B (captura e preservação do arquivo
original), C (processamento definitivo) e D (primeiro envio comercial), seção 10, com a etapa bloqueada indicada em
cada item HS. A conexão continua bloqueada até a infraestrutura mínima, a proteção dos dados (HS4) e o procedimento
de captura (HS7) estarem aprovados.

### 18.6 Resíduos e riscos

- Código anterior ao M8.5 lendo mensagem `media_placeholder` levanta `LookupError`: parada coordenada, todos os
  workers na mesma versão (§15.5).
- `sha256` da mídia é guardado como veio, sem conferência (não há download).
- A forma real da mídia no arquivo do Hub é desconhecida; o leitor do Hub (HS2) fará o mapeamento.
- O nome de documento pode conter dado pessoal: fica no banco, nunca em relatório; entra na D19 (HS4).


---

## 19. Execução do M8.6 (07/11/2026, local, dados sintéticos)

Nenhum dado real, nenhuma chamada externa, nenhum onboarding, nenhum banco existente migrado, `.env` real não
alterado, sem commit. **Uma migração nova**, aditiva, validada só nos bancos temporários:
`a3e8c5f1b7d2_contact_app_entries` (head novo sobre `f2c7d9e4a6b8`).

### 19.1 Contrato assumido (`smb_app_state_sync`)

A forma é **hipótese** baseada na documentação pública (F2): `value.state_sync[]` com `type`, `action` (`add` |
`remove`), `contact.phone_number`, `contact.full_name`, `contact.first_name` e `metadata.timestamp`; envelope com
`metadata.phone_number_id`. Não há amostra real (Q15/Q18). O parser (`StateSyncInfo`) normaliza o telefone para
dígitos (8 a 15) e lista os campos não previstos em `unknown_fields` (auditados só pelo nome). BSUID **não** aparece no
contrato documentado do state_sync: se vier, é guardado só como nome de campo desconhecido, sem efeito.

### 19.2 Agenda do app (`contact_app_entries`, `app/services/app_contacts.py`)

Uma linha por (canal, telefone canônico BR): `present` | `removed`, `full_name`/`first_name` do app, horário do
provedor da última ação aplicada e `removed_at`. **Desvio deliberado da §3.8:** o nome do app não completa
`contacts.name`; dado do app e cadastro manual do Pulso ficam separados e o cadastro nunca é sobrescrito.

Regras, na ordem:
1. Tipo diferente de `contact` → registrado e ignorado (`state_sync_type_ignored`).
2. Canal conferido: `phone_number_id` do envelope igual ao configurado; sem prova → revisão
   (`state_sync_channel_unverifiable`), divergente → revisão (`state_sync_channel_mismatch`).
3. Ação desconhecida, sem horário ou sem telefone válido → revisão (identidade insuficiente nunca cria contato).
4. Ordem: só uma ação com horário **mais novo** muda o estado; no empate `remove` vence `add`, então qualquer ordem de
   chegada termina igual. Ação mais antiga ou igual → `state_sync_stale`, sem efeito. Reentrega idêntica é
   deduplicada antes (`ss:` + SHA do item).
5. Contato achado pelas regras de sempre (`wa_id` guardado e variantes do 9º dígito). Só `add` cria contato, e sempre
   com `opt_in_status = unknown`: existir na agenda não é consentimento.
6. `remove` só marca a linha: contato, conversas, mensagens, auditoria, consentimento e supressões ficam intactos.
   Remoção de número desconhecido vira marca sem contato, para um `add` mais antigo chegando depois não o recriar.
7. Nada cria, restaura ou remove opt-in ou supressão (teste: contato suprimido continua suprimido após `add`).
8. Auditoria `contact_app_sync.add|remove` com ids e `unknown_fields`; logs só com ids e códigos.

FK para `contacts` com `ON DELETE CASCADE`: o expurgo de contato previsto na retenção (M7/D19) leva junto o registro
do app sem violar o CHECK `present` → contato.

### 19.3 Echoes (`smb_message_echoes`, `apply_echo`)

- **E2 tratada:** antes de qualquer efeito, confere o canal (`phone_number_id` do envelope) e o remetente (`from`
  contra o número do negócio, com variantes BR). Sem prova → `echo_channel_unverifiable` / `echo_sender_unverifiable`;
  divergente → `echo_channel_mismatch` / `echo_sender_mismatch`; tudo em revisão, sem gravar mensagem.
- Mensagem enviada manualmente pelo app → origem `app_echo`, **nunca** atribuída a campanha (sem
  `campaign_recipient`, sem efeito de funil).
- Echo de mensagem enviada pela API (mesmo `wamid` já gravado com origem de campanha/inbox) → registrado
  (`echo_of_api_message`) sem alterar origem, status nem corpo.
- Duplicado: deduplicado por `ec:{id}` e por `messages.wamid`.
- Antes ou depois do histórico e fora de ordem: a promoção histórico → echo (M8.2) e `last_message_at` só avançando
  tornam o resultado independente da ordem.
- Sem destino identificável → `echo_recipient_unidentified` (E1 continua: destino só por BSUID não é aceito).
- Editada/removida: **fora do contrato documentado**. Mesmo id com conteúdo diferente é deduplicado (a divergência não
  é detectada); tipo novo (ex.: `revoke`) é gravado como `unknown`, sem efeito. **Substituído no M8.7 (§20.4):**
  nenhum dos dois é mais descartado nem vira mensagem; ambos ficam em revisão e podem ser reprojetados.
- Mídia do echo só é aplicada a linha de origem `app_echo` (ou histórico promovido).

### 19.4 Conflito de mídia (`app/services/message_media.py`)

Duas referências da **mesma prioridade**, ambas `referenced`, com `media_id` diferente: a primeira é mantida (estado
seguro), a mensagem vai para revisão (`needs_review`, motivo `media_reference_conflict` se não havia outro) e a
auditoria `message_media.conflict` registra só as origens (`kept_source`, `ignored_source`), sem identificadores.

### 19.5 Testes

`tests/integration/test_app_sync_and_echoes.py` (≈22), `tests/integration/test_contact_app_migration.py` (1),
`tests/unit/test_state_sync_parser.py` (3). Backend completo: 1914 testes verdes; `make lint` limpo (ruff, format,
mypy em 191 arquivos). Frontend: `schema.d.ts` regenerado sem diferença (nenhuma mudança de API), `tsc`, oxlint sem
erros e vitest (873) verdes.

### 19.6 Resíduos e riscos

- Forma do `smb_app_state_sync` sem amostra real (Q15/Q18). **Ressalva do M8.7:** o sandbox convencional da 360dialog
  não tem coexistência e **não** serve de prova; a confirmação só vem de amostra oficial ou do primeiro evento real
  depois do onboarding (M9), tratado como hipótese até lá.
- BSUID: sem contrato documentado no state_sync nem no echo (E1).
- ~~Echo editado com o mesmo id não é detectado como divergente.~~ Corrigido no M8.7 (§20.4).
- Nomes da agenda do app são dado pessoal: entram na retenção D19 (HS4) e nunca aparecem em log ou relatório.
- Código anterior ao M8.6 não conhece `contact_app_entries` nem os novos motivos de revisão: parada coordenada, todos
  os workers na mesma versão (§15.5).
- Evento de state_sync em revisão não tem reprocessamento dedicado; segue o fluxo geral de `needs_review`.

---

## 20. Execução do M8.7 (07/11/2026, local, dados sintéticos)

Somente dados sintéticos e bancos temporários (`disparador_it_<hex>_test`, com marcador, apagados ao final); nenhuma
chamada externa, nenhum envio, nenhum onboarding, `.env` real não alterado, sem commit. **Nenhuma migração nova.**

### 20.1 Ensaio de volume (`scripts/history_rehearsal.py`)

Arquivo canônico gerado por `scripts/synthetic_history.py` (novas opções `--media-rate`, `--bad-timestamps`,
`--duplicate-chunks`, `--repeats`; com elas zeradas o arquivo é o mesmo do M8.3): 2 000 conversas, **104 282 itens**,
19,3 MB, 109 chunks (3 repetidos byte a byte, ordem embaralhada), 104 000 mensagens distintas, 201 repetidas, 81
inválidas (1 malformada, 40 com horário ilegível, 40 no futuro), 5 152 de direção desconhecida, 10 466 pedidos de
saída, 7 625 mídias (3 833 referenciadas, 1 880 marcadores, 1 912 sem id). Estado ao vivo semeado igual nos três
bancos: 40 contatos já suprimidos, 1 000 respostas e 1 300 echoes com o mesmo wamid do histórico (antes), 100 echoes
reentregues, 1 500 echoes/respostas com wamid do histórico e 1 000 respostas novas chegando "durante".

A importação roda pelo script real (`scripts.import_history`) num subprocesso; o pico de memória é o do próprio
processo (`os.wait4`). Máquina de desenvolvimento local, Postgres 16 em Docker.

| Medida | Resultado |
|---|---|
| Importação completa (A, sem interrupção) | **358,6 s** (≈ 6 min), 106 lotes de 1 000 |
| Taxa | **≈ 291 mensagens/s** |
| Pico de memória do importador | **364 MB** (retomada: 262 MB) |
| Queda simulada (B e C) | SIGKILL com 42 000 itens confirmados; importação fica `applying` |
| Retomada | primeiro checkpoint novo em **≈ 4,8 s**; retomada total 214 s (B) e 242 s (C, com 2 processadores de webhook concorrentes) |
| Reprocessamento | o mesmo arquivo e `--resume` de novo → `already_applied`, nada muda |
| Banco (A, após tudo) | **218 MB** no total: `wa_events` 107,5 MB, `messages` 85,8 MB, `conversations` 5,2 MB, `audit_logs` 3,3 MB, `suppression_candidates` 2,1 MB, `history_import_raw` 1,9 MB (bytes comprimidos pelo Postgres) |
| Reconciliação por conversa | 1,7 s para 2 000 conversas |
| Ensaio inteiro (3 bancos) | 1 208 s |

Referência de < 2 h: **atendida com folga** (6 min), mas medida na máquina local; repetir no hardware da VPS (M7.5).

**Sem duplicidade nem perda:** relatório técnico consistente (recebidos 104 282 = novos 101 700 + já ao vivo 2 300 +
já importados 201 + inválidos 81; não processados 0); `messages` = 105 000 linhas = 105 000 wamids distintos = 104 000
do arquivo + 1 000 novas ao vivo; reconciliação: 0 linhas faltando, 2 000/2 000 conversas tecnicamente consistentes.

**Equivalência:** B (queda + retomada, ao vivo na mesma ordem de A) tem impressão digital **idêntica** a A em todas as
tabelas (mensagens com mídia e status, candidatos, supressões, conversas, contatos). C (queda + retomada com 2
processadores de webhook concorrentes) tem o **mesmo efeito**: mensagens, supressões, conversas, contatos, fila de
candidatos pendentes (9 286) e decisões iguais. Só o rastro de candidatos fechados automaticamente difere (776 em A,
231 em C), ver §20.2.

### 20.2 Recuperação e concorrência (`tests/integration/test_history_recovery.py`)

Cada cenário roda a referência e a execução com falha no mesmo banco temporário e compara a impressão digital:
- falha na **persistência** (no meio de um lote: as projeções do lote aberto são desfeitas);
- queda do processo durante a **aplicação de um chunk** (importação fica `applying`; rodar de novo retoma);
- falha na **atualização do checkpoint** (projeções feitas, checkpoint não gravado: tudo desfeito junto);
- **reprocessamento**: três quedas seguidas, retomada depois de aplicada, e um segundo arquivo com o mesmo
  conteúdo (outros bytes) caindo no meio: nada duplica, nada se perde;
- **concorrência**: importação e dois processadores de webhook ao mesmo tempo → mesmo efeito.

**Achado do ensaio (documentado, não é defeito comercial):** para um pedido de saída que aparece no histórico e ao
vivo, a ordem de chegada muda só o rastro. Histórico primeiro → nasce candidato, e o evento ao vivo o fecha sozinho
com prova (`already_suppressed` ou `direction_out`). Ao vivo primeiro → a mensagem ao vivo prevalece e não nasce
candidato. Mensagem, supressão e fila pendente são iguais nas duas ordens (teste
`test_arrival_order_never_changes_the_commercial_effect`).

### 20.3 Reconciliação por conversa, HS5 (`app/services/history_reconciliation.py`)

Relê os bytes guardados (SHA conferido) e compara, thread a thread, com o banco. Sem os bytes (importação por webhook
ou expurgo), reconstrói pelos eventos e marca `file_bytes_unavailable`. Por conversa: itens, válidos, inválidos,
repetidos no arquivo, primeira/última data; linhas encontradas e faltando, por origem, importadas aqui ou em outra
importação, sobreposição com o ao vivo, direção desconhecida, revisões por motivo; mídia por disponibilidade;
fronteira histórico → primeira mensagem ao vivo e o intervalo.

Três blocos separados:
1. `technical`: `consistent` só se toda mensagem válida tem exatamente uma linha, no contato da thread
   (problemas: `rows_missing`, `thread_spans_contacts`, `thread_unidentified`);
2. `provider`: completude informada pelo provedor, **com escopo da importação** (o provedor não informa por
   conversa);
3. `unprovable`: `provider_not_complete`, `invalid_items`, `direction_unknown`, `media_unavailable`,
   `pending_review`, `history_live_boundary_unverified` (nenhuma mensagem em comum com o ao vivo),
   `file_bytes_unavailable`.

`complete_by_evidence` só com a técnica consistente e nada em `unprovable`; senão `not_proven` (ou `inconsistent`).
No ensaio: 49 conversas `complete_by_evidence`, 1 951 `not_proven`, 0 `inconsistent`. Identificação por
`contact_id`/`conversation_id` internos e `thread_ref` (12 hex do SHA de SHA do arquivo + número), em vez do "hash
curto do telefone" da §3.7: um hash curto só do telefone seria reversível por força bruta. Saídas: `GET
/admin/history-imports/{id}/conversations` (admin, `attention_only` por padrão, paginado, auditado) e
`scripts.import_history --reconcile ID`. Testes: `tests/integration/test_history_reconciliation.py` (4).

### 20.4 Ressalvas do M8.6: edição e revogação de echoes

A documentação da 360dialog, citada pelo Victor, diz que `smb_message_echoes` também pode trazer edições e revogações.
**O formato exato não está nas fontes locais** e não houve chamada externa; nenhum payload foi inventado. Pergunta
Q20 acrescentada (não enviada) a `PERGUNTAS_SUPORTE_360DIALOG.md`.

Comportamento antes do M8.7: um echo com o mesmo id e conteúdo diferente era **descartado em silêncio** (chave
`ec:{id}`), e um tipo novo virava mensagem `unknown`. Agora:
- a chave é `ec:{id}:{16 hex do SHA do item}`: reentrega idêntica continua deduplicada; mesmo id com outro
  conteúdo vira evento próprio, guardado;
- echo repetido para um id já gravado como echo: conteúdo igual → `echo_duplicate` (vale também para eventos com a
  chave antiga); conteúdo diferente → a linha **não muda**, a mensagem e o evento vão para revisão
  (`echo_content_divergent`);
- tipo fora de `MessageType` (ex.: `revoke`, `edit` ou tipo ausente) → evento em revisão
  (`echo_type_unrecognized`), sem criar mensagem;
- reprocessamento: `app/services/echo_review.reproject_review_echoes` relê o envelope preservado, reconstrói o
  mesmo evento e reaplica `apply_echo` com o código e a configuração atuais (idempotente; testado com canal
  configurado depois). Ainda sem endpoint ou CLI: ligar no M9, junto com o formato confirmado.

**Sandbox não é prova de coexistência:** o sandbox convencional da 360dialog não tem coexistência (§2.2, E4).
Corrigida a frase da §19.6 que sugeria confirmar no "sandbox com coexistência"; a `PREFLIGHT_SANDBOX_20261106.md`
já registrava `coexistence=true` só como configuração do teto de 20 msg/s, sem afirmação sobre coexistência.

### 20.5 Critérios de aceite

| Critério | Estado |
|---|---|
| ≥ 100 mil mensagens, com todas as categorias pedidas | Atendido (104 282 itens) |
| Tempo, taxa, memória, tamanho e retomada medidos | Atendido (§20.1) |
| < 2 h, sem duplicidade nem perda | Atendido localmente; **pendente no hardware da VPS** (M7.5) |
| Falhas em persistência, chunk, checkpoint, reprocessamento e concorrência, com equivalência | Atendido (§20.2; SIGKILL real no ensaio) |
| HS5 com as três dimensões separadas e sem declarar completo sem evidência | Atendido (§20.3) |
| Edit/revoke auditados, nada descartado em silêncio, reprocessável | Atendido, com o formato **pendente** (Q20) |
| Sandbox ≠ prova de coexistência | Atendido (§20.4) |
| Proposta do M7 com bloqueios A/B/C/D | Entregue (`PLANO_M7_ONBOARDING.md`), aguardando aprovação |

### 20.6 Resíduos e riscos

- O importador ainda lê o arquivo inteiro na memória (364 MB para 19 MB). Um arquivo real 10× maior pode passar de
  3 GB: medir no M7.5 e, se preciso, ler por chunks (não implementado).
- `wa_events` ocupa mais que `messages` (≈ 1 kB por item): entra no dimensionamento de disco e na D19.
- Reprojeção de echoes sem endpoint/CLI (M9).
- Mudança da chave de echo: eventos antigos `ec:{id}` convivem com os novos; uma reentrega antiga gera um evento novo
  registrado como `echo_duplicate` (sem efeito). Parada coordenada dos workers (§15.5).
- Throughput medido em máquina de desenvolvimento, com a VPS ainda indefinida.

### 20.7 Esclarecimentos da revisão (M7.0, 07/11/2026; documental, sem repetir o ensaio)

Fonte: este §20, `scripts/history_rehearsal.py` (`_live_plan`), `scripts/synthetic_history.py` e
`app/services/suppression_candidates.py`. O relatório JSON do ensaio não foi guardado (os bancos foram apagados no fim):
o que vier marcado **medido** saiu do §20.1; o que vier marcado **dedução** sai da leitura do gerador e do código.

**a) De 104 282 itens do arquivo a 105 000 linhas em `messages` (cenário A)**

| Parcela | Itens | Vira linha? | Natureza |
|---|---:|---|---|
| Mensagens distintas (wamid único) | 104 000 | sim, uma por wamid | medido |
| Repetidas em outro chunk (1 fixa + `--repeats 200`) | 201 | não (mesmo wamid; contadas como "já importados") | medido |
| Inválidas: 1 malformada + 40 com horário ilegível + 40 no futuro | 81 | não (contadas, sem linha) | medido |
| **Total de itens dos chunks distintos** | **104 282** | | medido |
| Itens dos 3 chunks repetidos byte a byte | não somados | não (o chunk repetido é registrado uma vez, `chunks.repeated_items`) | medido como regra; a quantidade não foi guardada |

As 104 000 distintas dividem-se em 101 700 gravadas pela importação ("novos") e 2 300 que já existiam por webhook
antes dela ("já ao vivo": 1 000 respostas + 1 000 echoes + 300 echoes de itens de direção desconhecida). Os 100 echoes
reentregues são duplicatas de echoes já gravados e não criam linha. Depois da importação chegam os webhooks "do meio":
1 500 com wamid do histórico (deduplicados contra as linhas já importadas) e **1 000 respostas novas** (`wamid.SYNTH.LIVE.*`).

`messages` = 101 700 (importação) + 2 300 (ao vivo, antes) + 1 000 (ao vivo, novas) = **105 000** = 104 000 wamids do
arquivo + 1 000 novos. Nenhuma linha vem das 201 repetidas nem das 81 inválidas.

**b) Os 9 286 candidatos pendentes de opt-out**

Origem: 10 466 pedidos de saída no arquivo (texto `SAIR` vindo do contato ou sem direção). Medido: 9 286 pendentes,
776 fechados automaticamente em A (231 em C). Dedução pela leitura do gerador: os ≈ 400 restantes não viraram
candidato porque a mensagem ao vivo chegou antes (os 300 echoes de direção desconhecida, provados `out`, e as respostas
`SAIR` entre as 1 000 respostas "antes"); os 776 são, em sua maioria, os 500 echoes "do meio" (`direction_out`) e os
pedidos de contatos já suprimidos ou suprimidos pelas respostas `SAIR` ao vivo (`already_suppressed`). A divisão exata
não foi guardada: o M7.5 deve gravá-la no relatório (consulta por `status` × `auto_resolution` × contatos distintos).

Efeito hoje (código): enquanto houver candidato `pending`, a porta do sender **recusa marketing para o contato**
(`has_pending_candidate`). Logo, nada é enviado a quem pediu para sair; o risco é o contrário: um contato legítimo
fica bloqueado até a decisão. A conciliação existente é **uma a uma** (`POST /suppression-candidates/{id}/confirm`
ou `/dismiss`, listagem de até 200), humana e auditada. Descartar exige justificativa e consentimento posterior.

Tratamento proposto antes de liberar campanhas (decisão do Victor e do controlador, não implementado):
1. Nenhuma campanha é liberada só porque a fila "ficou grande": o bloqueio continua até a decisão.
2. Relatório da fila por contato distinto (um contato pode ter vários candidatos; a taxa sintética de 10 % não diz
   nada sobre o arquivo real).
3. Direção `in` (o contato pediu): confirmação humana **em lote**, com uma regra aprovada por escrito e auditoria por
   candidato (precisa de código, M9).
4. Direção desconhecida: continua bloqueado; só sai por confirmação humana ou evidência posterior de consentimento.
5. Descarte nunca é em lote.

**c) "Tecnicamente consistente" × "completude comprovada"**

- *Tecnicamente consistente* (2 000/2 000): toda mensagem válida do arquivo tem exatamente uma linha, no contato da
  thread. Prova que o Pulso **não perdeu nem duplicou** o que recebeu. Não diz nada sobre o que o provedor deixou de mandar.
- *Completude comprovada* (`complete_by_evidence`, 49/2 000): além de consistente, nada em `unprovable` (provedor
  informou conclusão, nenhum item inválido, nenhuma direção desconhecida, mídia disponível, nada em revisão,
  fronteira com o ao vivo verificada, bytes do arquivo disponíveis). As outras 1 951 são `not_proven`: podem estar
  completas, mas não há evidência.
- Regra de comunicação: só `complete_by_evidence` pode ser descrita como "histórico completo". A completude do
  provedor tem escopo da importação, não da conversa.
