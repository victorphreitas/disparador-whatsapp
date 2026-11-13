# Decisões — Pulso × template Cluster (Fase 2)

**Data:** 05/11/2026.
- D1 a D9 foram **decididas pelo Victor** na aprovação da Fase 1. Este documento registra o impacto de cada uma no plano.
- D10 a D21 são **novas e abertas**: cada uma traz opções, recomendação e o que muda no plano.
- Nenhuma delas autoriza código por si só; o que foi implementado está marcado em cada decisão.
- **Revisão 1 (05/11/2026):** D11, D13, D15, D17, D19 e D20 reescritas, D2b reafirmada, D16 registrada como implementada no M0 e D21 (throughput em coexistência) acrescentada, conforme a análise do Victor sobre a primeira versão.
- **Revisão 2 (05/11/2026, M2):** o Victor confirmou **1a, 2a, 3a e 4a** e a D17 com bloqueio provisório. D11, D13, D14, D16 e D17 ganham o bloco "Decidido e implementado no M2"; a regra de desfecho "o mais forte vence" da Revisão 1 foi **substituída** pela decisão 2a (abaixo, D13). Nova decisão operacional: `EVENT_PROCESSOR_ENABLED=false` por padrão (4a).
- **Revisão 4 (06/11/2026, M1b):** D21 implementada (abaixo); D22 decidida pelo Victor (D22.1 feita, D22.2 com script sem execução, D22.3 planejada).
- **Revisão 5 (06/11/2026, M1b.1):** o Victor não aprovou o M1b (21 inícios de envio numa janela de 1 s com 20 msg/s). A D21 ganha o bloco "Revisado no M1b.1": autorização just-in-time do número com cerca de atraso antes do POST. Os itens do M1b sobre reservar a vaga do número antes da porta e sobre o padrão 19 como garantia ficam **substituídos**. A D22.3 continua registrada, sem implementação.
- **Revisão 6 (06/11/2026, M3):** D15 e D15b aplicadas ao funil real (inferida, fraca e revisão fora das taxas; venda manual em bloco próprio, fora do funil técnico). D9 respeitada: só custo estimado, com `actual: null`. D21: contadores e alertas globais no Postgres; o fallback da 360dialog sem vaga volta à fila (`RATE_DEFERRED`) em vez de falhar. D22.3 continua sem implementação.
- **Revisão 3 (05/11/2026, revisão do M2):** por orientação do Victor, o 131026 deixa de ser supressão e vira bloqueio técnico temporário; o 131050 continua supressão `marketing_opt_out`. Três pontos abertos: D22 (abaixo).

## Decisões tomadas

| ID | Decisão | Impacto no plano |
|---|---|---|
| **D1** | Nova rota de painel aprovada | M6 cria `/campanhas/:id/painel` (aditiva); `/campanhas/:id` continua operacional (`CONTRATOS_E_DADOS.md` §5) |
| **D2** | Sem marketing sem autorização adequada | A validação de opt-in não muda. No Excel, `Autorização marketing = Não coletada` vira `not_collected` e bloqueia template de marketing. A base Bodytech fica importável e exportável (plano B manual), mas **não disparável em marketing**. Envio de utility sobre o resultado do sorteio depende da D2b (abaixo) |
| **D3** | Coexistência obrigatória | M9 segue só o fluxo de coexistência do Hub. O limite de **20 msg/s por número** (oficial Meta) precisa ser aplicado **antes da produção**, no agregado do número e não por campanha: D21 e marco M1b. Echoes entram no M2 |
| **D4** | Comparar Magalu SE1, Akamai SP e Vultr SP | Matriz no `PLANO_TRANSFORMACAO.md` §8, com preços oficiais conferidos; nenhuma contratação |
| **D5** | API autenticada somente leitura para conversas | M4: `/data/*` com tokens de escopo; banco direto fica fora |
| **D6** | Minimizar dados pessoais | Não importar CPF, CEP, sexo e idade; lista de bloqueio no mapeamento; retenção (D19) |
| **D7** | Preservar as 20 colunas do Excel | O export mantém as 20 colunas na ordem exata. As colunas não retidas (I, J, K, L) saem **vazias**; extras opcionais só **no fim** (D7b) |
| **D8** | Confirmar com a 360dialog a recuperação de histórico | M8 só começa com o formato confirmado; M9 só com o procedimento escrito |
| **D9** | Confirmar a moeda antes de mexer em custos | O trabalho de moeda (M3b) fica bloqueado até a resposta. Até lá, a UI mantém US$ com o rótulo "estimativa pela tabela do sistema" |

### Subdecisões derivadas (abertas)

| ID | Pergunta | Opções | Recomendação |
|---|---|---|---|
| D2b | O consentimento "contato sobre os resultados" da Bodytech autoriza um template **utility** sobre o resultado? | (a) não enviar nada pela API; (b) introduzir um **escopo de consentimento** (`marketing` × `transactional`) e permitir utility estrito; (c) só `wa.me` manual | **(a) no MVP, mantida na revisão 1.** Nenhum marketing nem envio automático com a base Bodytech sem autorização adequada. (b) só com parecer jurídico, redação de template aprovada pela Meta como UTILITY **e** nova decisão do Victor |
| D7b | Colunas extras no fim do Excel (`Status de entrega`, `Última resposta`, `Botão clicado`)? | sim / não | Sim, marcadas como opcionais, e só com o OK do Felipe |
| D7c | Para as colunas I–L vazias, uma aba "Sobre" explicando a minimização? | sim / não | Sim: não altera a aba `Leads` |

## Decisões novas (abertas)

### D10 — Autenticação do webhook em produção para cliente direto (P0)

**Contexto:**
- O código exige `x-360dialog-signature` (`backend/app/core/config.py:277-278`).
- A doc Client só descreve Basic no header.
- O sandbox chegou sem assinatura (`MATRIZ_EVIDENCIAS.md` #8–10).

| Opção | Segurança | Custo |
|---|---|---|
| (a) Manter Basic + HMAC; se o suporte confirmar a assinatura para cliente direto, nada muda | Máxima | Zero |
| (b) Perfil novo `D360_PRODUCTION_DIRECT`: Basic com senha aleatória de 32+ caracteres **e** verificação estrutural obrigatória (o `metadata.phone_number_id` e o `display_phone_number` do envelope precisam bater com o número configurado; o que não bater vai para quarentena, sem 401) **e** HTTPS só pelo Caddy, com rate limit e corpo limitado. Rotação da senha sem queda via `/multi_webhook`. Allowlist de IP se a 360dialog publicar faixas | Alta (sem assinatura, compensada por segredo forte, TLS e validação de destino) | P |
| (c) Aceitar sem autenticação | Inaceitável | — |

**Implementado no M1 (05/11/2026), como opção (b), travado até a confirmação do suporte:**
- Perfil `d360_production_direct`, ligado por `D360_CLIENT_TYPE=direct` com o host `waba-v2`. Autentica só com o Basic do cadastro do webhook, o mecanismo da doc Client (https://docs.360dialog.com/docs/messaging/webhook.md, "Set Webhook URL with Basic Auth").
- Boot fail-closed: Basic forte (32+), `D360_PHONE_NUMBER_ID` e `D360_WABA_ID` numéricos, segredo HMAC **vazio** (as modalidades não se misturam) e `D360_DIRECT_WEBHOOK_CONFIRMED=true`. Sem a trava, o boot recusa. Um `Settings` montado sem validadores cai em `disabled`.
- Vínculo com o canal (`backend/app/webhooks/channel.py`): todo `entry.id` = WABA e todo `metadata.phone_number_id` = número. Eventos do número sem `metadata` não passam. Divergência com credencial válida → 200 + quarentena (`processed_at` preenchido, `error = quarantined:<motivo>`), sem `last_webhook_at`. Sem credencial válida → 401, sem gravar nada.
- O perfil de parceiro (Basic + HMAC) continua o padrão (`D360_CLIENT_TYPE=partner`).
- Allowlist de IP e rotação via `/multi_webhook` ficam para o M7 (Caddy), quando houver domínio.

**Recomendação original:** perguntar primeiro (pergunta 2 do suporte). Continua valendo para ligar a trava.
- Se a resposta for "não assinamos para cliente direto", adotar **(b)**, ativado só por variável explícita e com boot fail-closed para qualquer combinação incompleta.
- **Não** aceitar "assinatura opcional" (validar se vier, aceitar se faltar), porque isso equivale a não ter assinatura.
- Teste de aceite: um evento real de produção autenticado; senha errada dá 401; envelope de outro número vai para a quarentena.

### D11 — Guardar os bytes originais do webhook (reavaliação da R2) — revisada

**Princípio:** autenticação e armazenamento seguro do evento bruto são decisões **independentes**.
- A autenticação é obrigatória em qualquer perfil (D10). O HMAC é **um** mecanismo possível, não o único: Basic com segredo forte, TLS, validação estrutural do destino e, se publicada, allowlist de IP também autenticam ou restringem a origem.
- A guarda dos bytes se justifica por finalidades próprias, com ou sem assinatura:
  1. **Integridade e prova:** o `body_sha256` só é verificável contra os bytes. Sem eles, o hash não prova nada para um auditor.
  2. **Reprocessamento fiel:** a conversão para JSONB normaliza o corpo (ordem de chaves, chaves duplicadas, precisão numérica, espaços). Um bug do parser corrigido depois precisa reler exatamente o que chegou.
  3. **Diagnóstico de incidente** com a 360dialog ou a Meta, com o corpo exato.
  4. **Reauditoria da assinatura**, se a D10 terminar em HMAC (benefício extra, não condição).

**Opções:**
- (a) Manter só o JSONB + SHA-256 (situação atual; exceção temporária da regra 5).
- (b) Guardar os bytes numa tabela separada (`webhook_raw_bodies`: `webhook_event_id`, `body` bytea, `sha256`, `expires_at`), gravada na **mesma transação** do evento, antes do 200, com:
  - acesso só pelo processador e pelo escopo `read:raw_events` (D20), nunca pela UI comum;
  - conferência do SHA-256 na gravação e na leitura;
  - expiração pela política da D19 e expurgo auditado;
  - backups que herdam a criptografia em repouso do M7.
- (c) Guardar os bytes fora do banco (objeto criptografado).

**Recomendação:** **(b)**, independentemente da resposta sobre HMAC.
- (c) acrescenta uma dependência externa no caminho de < 100 ms do webhook.
- (a) mantém a exceção da R2, que a regra 5 manda resolver antes do go-live.
- Medir a latência no M1 (meta < 100 ms em 50 requisições, como hoje). Se a gravação extra estourar, o plano volta para decisão, sem cortar autenticação.

**Decidido e implementado no M2:** opção **(b)**. `webhook_raw_bodies` gravada na mesma transação do evento (falha → 503, nunca 200); CHECK no banco `sha256 = encode(sha256(body),'hex')`; nenhum header guardado; nenhuma rota expõe os bytes (a investigação do admin vê só presença e integridade); `expires_at` por `WEBHOOK_RAW_RETENTION_DAYS` (30, provisório até a D19) e expurgo só de envelopes encerrados. A latência medida continua < 100 ms (média em 50 requisições sequenciais; p95 ≈ 90 ms com 25 simultâneas).

### D12 — Confirmação automática de opt-out e retorno por "VOLTAR"

- **Contexto:** o v1.2 (B10) prevê responder "Pronto, você não vai mais receber…" pela API e reativar com `VOLTAR`.
- **Opções:** (a) as duas coisas; (b) só a supressão, sem resposta automática; (c) supressão + resposta, sem `VOLTAR` automático (reativação só manual).
- **Recomendação:** **(c)**. A confirmação é boa prática e sai dentro da janela, como mensagem de serviço. O `VOLTAR` reativa consentimento por palavra-chave, o que é frágil como prova de opt-in de marketing.

### D13 — Identificação do botão e do desfecho — revisada

**O que já existe no repositório:**
- No envio, cada quick reply recebe o payload `r{recipient_id}|b{index}` (`backend/app/workers/sender.py:457-461`). O pedido completo, com os botões e payloads, fica em `messages.payload` (`sender.py:580`).
- A campanha guarda `template_fingerprints` (sha256 do conteúdo validado no upload, `backend/app/services/templates.py:349`) e `config_version` (`backend/app/models/campaign.py:83-90`).
- `button_outcomes` é indexado só pelo **índice** do botão, no nível da campanha (`campaign.py:75-78`). Se a campanha usar mais de um template, o mesmo índice pode significar botões diferentes.
- A Meta devolve no webhook, para resposta de botão de template: `button.payload`, `button.text` e `context.id` (o `wamid` da mensagem respondida).

**Por que o texto do botão não basta como identificador:**
- Dois templates podem ter o mesmo texto com desfechos diferentes.
- Um template editado na Meta mantém o `id` e pode mudar o texto ou a ordem.
- O texto chega como o usuário viu, mas não diz qual campanha, envio ou versão.

**Proposta:**
1. **Snapshot no envio:** cada envio grava o template usado (`template_id`, nome, idioma, `fingerprint` do conteúdo, que funciona como versão) e a lista de botões enviada (índice, texto, payload). Isso já está quase todo em `messages.payload`; o M2 acrescenta o `fingerprint` e o `config_version` vigente no envio.
2. **Desfecho congelado por versão:** `button_outcomes` passa a ser gravado por `(template_id, fingerprint, índice)`, com o `config_version` em que foi definido. O processador usa o mapeamento **vigente no envio**, não o atual.
3. **Resolução de uma resposta de botão, em ordem:**
   - (i) `button.payload` no formato do Pulso → recipient e índice;
   - (ii) conferência cruzada: `context.id` = `wamid` do recipient, e `button.text` = texto do snapshot naquele índice;
   - (iii) se tudo bater → desfecho do mapeamento congelado;
   - (iv) se o payload faltar ou for de outro formato (por exemplo, template enviado pelo app ou pelo Hub) → só `context.id` → recipient, e o texto comparado com o snapshot; sem `context.id`, a resposta não é atribuída (D15);
   - (v) qualquer divergência (payload aponta um recipient, mas o contexto aponta outro; texto diferente do snapshot) → desfecho `other`, marca `needs_review` e entra numa fila de revisão. **Nunca adivinhar.**
4. **Troca de arquivo que mude os botões** (outro template ou outro fingerprint) exige nova confirmação dos desfechos antes do início (pendência do F03.4).
5. **Opt-out continua independente de tudo isso:** o botão de descadastramento da Meta e as palavras de `OPT_OUT_KEYWORDS` suprimem sempre, mesmo com divergência, payload ausente ou desfecho marcado de outra forma (CLAUDE.md).

**A investigar no M2, antes de fechar:**
- Fixture real de resposta de botão do sandbox, para confirmar se `button.payload` chega com o valor enviado nos componentes e se `context.id` vem sempre preenchido.
- O que a Meta envia no botão "Parar promoções" do marketing (payload fixo ou texto).

Sem essas fixtures, a regra (iv) fica como está e a (iii) só vale para o formato do Pulso.

**Decidido e implementado no M2 (decisão 3a):**
- O snapshot fica no destinatário (`campaign_recipients.send_snapshot`, tentativa corrente) e é **copiado para a mensagem aceita** (`messages.send_snapshot`), imutável por trigger no banco. Guarda tentativa, `config_version`, template (id, nome, idioma, categoria, fingerprint) e cada botão (índice, texto, payload, desfecho configurado naquele instante). Isso congela o mapeamento por `(template, fingerprint, índice)` sem mudar o formato de `button_outcomes`.
- A resposta é interpretada pelo snapshot **da mensagem respondida** (`context.id`); retentativa nunca reescreve o sentido de uma mensagem anterior.
- Item 3(v) ajustado: divergência **não** grava desfecho `other`; a mensagem fica `correlation=conflict`, `needs_review` com `review_reason`, e nenhum desfecho automático.
- **Desfecho (decisão 2a), substitui "o desfecho mais forte vence":** vale o **último clique válido pelo horário do evento** (`occurred_at`), não pela chegada; opt-out tem prioridade absoluta e nunca é revertido automaticamente; desfecho manual nunca é sobrescrito; venda nunca é automática (D15b).
- As fixtures reais do sandbox (payload do botão, "Parar promoções") continuam a confirmar; o código já cobre payload ausente ou de outro formato (regra iv).

### D14 — 131049 por webhook em linha de campanha já `completed` ou `cancelled`

- **Contexto:** a pergunta obrigatória do v1.2 (B10, item 11).
- **Opções:** (a) `failed` definitivo, com código 131049 e nota "chegou depois do encerramento"; (b) reabrir a campanha.
- **Recomendação:** **(a)**. Com campanha `running` e `deferred_count = 0`, vira `deferred` + 24 h, uma única vez (a regra atual). Fora disso é falha definitiva. Não cria transição `completed → running`.

**Decidido e implementado no M2 (decisão 1a):** `failed` definitivo com `last_error_code=131049`; campanha `completed`/`cancelled` nunca é reaberta. `deferred` (+`DEFER_131049_HOURS`, uma vez) só com campanha `running`, `paused` ou `scheduled` e `deferred_count = 0`. Evidência de entrega/leitura nunca é substituída por um `failed` posterior; `delivered`/`read` depois de `failed`/`deferred` vence e cancela o reenvio.

### D15 — Entrega confirmada × inferida e correlação de respostas — revisada

**Métricas separadas, nunca somadas em silêncio:**
- `delivered_confirmed`: tem webhook `delivered` ou `read`. É a **"entregues" oficial** (CLAUDE.md, Funil) e a única comparada com `accepted`.
- `delivered_inferred`: sem `delivered`/`read`, mas com resposta de **correlação forte** (abaixo). Coluna e contador próprios (`delivery_inferred=true`), sem preencher `delivered_at` com valor inventado; guarda `delivery_inferred_at` = horário da resposta.

**Taxas:** respostas, interesse, rejeição, opt-out e vendas sobre `delivered_confirmed`, **contando no numerador só as respostas de recipients confirmados**. As respostas de recipients só inferidos aparecem num número à parte ("N respostas de mensagens sem confirmação de entrega"). Assim o numerador nunca passa do denominador, e nada é escondido.

**Correlação de resposta com a campanha:**

| Nível | Critério | Conta no funil | Infere entrega |
|---|---|---|---|
| Forte | `context.id` = `wamid` do recipient; **ou** `button.payload` do Pulso com o recipient conferido pelo contexto (D13) | Sim | Sim |
| Fraca | Texto livre sem contexto, do mesmo contato, dentro de `ATTRIBUTION_WINDOW_DAYS`, com **uma única** campanha candidata | **Não** no funil oficial; contador "possivelmente relacionadas" | Não |
| Nenhuma | Sem contexto e com zero ou mais de uma candidata | Não | Não |

- A mensagem fica sempre guardada na conversa, atribuída ou não.
- **Conflito a decidir (D15b):** o v1.2 e o `.env` (`ATTRIBUTION_WINDOW_DAYS=7`, `backend/app/core/config.py:161`) atribuem respostas e vendas pela janela. Esta revisão rebaixa a janela para "fraca" no funil de respostas. Pergunta: a janela continua valendo para **vendas** marcadas manualmente (onde o analista confirma), ou também deve exigir correlação forte?
- Recomendação para a D15b: manter a janela só para venda manual, com o analista vendo o nível de correlação na tela.
- **D15b decidida pelo Victor (05/11/2026):** venda manual pode ser atribuída dentro da janela, com **seleção explícita da campanha**, usuário, horário e justificativa auditados. A métrica de vendas atribuídas manualmente fica **separada do funil técnico**.

### D15 — Revisão 2 (13/11/2026, decisão do Victor após a auditoria da campanha 8)

A regra acima deixava quase toda resposta real fora do funil (a maioria responde sem citar a mensagem; o template
da campanha 8 não tem botões). Evolução determinística, sem IA e sem transformar inferência em fato:

| Nível (`messages.correlation`) | Critério | Onde conta |
|---|---|---|
| `strong` (origem `context`/`button`) | citação do wamid ou botão conferido (inalterado) | "Responderam" (confirmadas), desfecho |
| `strong` (origem `reaction`) | `reaction.message_id` = wamid do envio, mesmo contato | só "Reagiram" (sem replied_at, sem desfecho) |
| `manual` (origem `operator`) | um usuário confirmou inferida, ambígua ou fraca, escolhendo a campanha, auditado | "Responderam" (confirmadas pela equipe) |
| `inferred` (origem `time_window`) | sem citação; um único envio aceito ao contato nas últimas `INFERRED_REPLY_WINDOW_HOURS` (24 h) antes da mensagem; nenhuma outra mensagem nossa ao contato no meio | "Respostas inferidas", fora de "Responderam" e de desfecho |
| `ambiguous` (origem `time_window`) | sem citação; mais de um envio na janela curta, ou outra mensagem nossa no meio | "Ambíguas, aguardando revisão" (candidatas guardadas) |
| `weak` (origem `time_window`) | sem citação; nenhum envio na janela curta e algum em `ATTRIBUTION_WINDOW_DAYS` (um só: candidata única; vários: todos guardados, o usuário escolhe) | "Possivelmente relacionadas" (só a de candidata única, como antes); revisável |
| `none` | citação de outra mensagem (vínculo explícito com outro assunto), mensagem anterior ao envio, sem candidata | nada |
| `rejected` | um usuário rejeitou a sugestão | nada |

- Métricas por destinatário (cada contato uma vez): confirmadas (diretas + pela equipe), inferidas, identificadas
  (confirmadas + inferidas, disjuntas), ambíguas (por mensagem e contato) e Reagiram. Resposta não é interesse:
  desfecho só por botão, palavra de opt-out ou registro manual.
- Janela de 24 h (`INFERRED_REPLY_WINDOW_HOURS`): regra de ATRIBUIÇÃO, configurável e independente da janela
  de atendimento do WhatsApp (o valor coincide, a regra não depende dela). Cobre os casos reais da campanha 8
  (respostas de 3 a 43 min depois do lembrete). Depois dela a mensagem continua registrada como "fraca" e
  revisável até `ATTRIBUTION_WINDOW_DAYS`; além disso fica na Inbox sem sugestão.
- Revisão: só entre as candidatas guardadas, mesmo contato, envio aceito anterior à mensagem. Repetir a mesma
  decisão é idempotente (200, sem nova auditoria); decisão diferente da tomada é recusada (409
  `attribution_already_reviewed`). Reação nunca é revisável como resposta. Nada envia mensagem nem mexe em
  consentimento ou supressão.
- Linhas anteriores à revisão: ficam como estão (fraca com `candidate_recipient_id`, sem
  `candidate_recipient_ids` nem origem) e continuam revisáveis; a Inbox rotula "classificada pela regra anterior".
  Reação antiga (body vazio) mostra o emoji lido do JSON guardado do evento, sem regravar.
- Só eventos AO VIVO são atribuídos; o histórico nunca cria atribuição. Mensagens já gravadas não são
  reclassificadas pela migração (só schema); uma reclassificação exige relatório prévio e autorização.

### D16 — Testes de integração em banco isolado e E2E com webhooks do mock

**Implementado no M0 (revisão 1)** — ver `PLANO_TRANSFORMACAO.md` §2 (M0):
- `backend/scripts/test_db.py` cria `disparador_it_<12 hex>_test` com o marcador `disparador-testes-descartavel` (comentário do banco), roda o pytest num subprocesso com `TEST_DATABASE_URL` apontando só para ele e apaga o banco no fim, inclusive com falha, Ctrl+C ou SIGTERM. Só apaga com nome no padrão **e** marcador conferido no servidor; nunca apaga nomes protegidos.
- O `backend/tests/conftest.py` recusa qualquer banco fora do padrão (inclusive `disparador_test`) **e** confere, na conexão efetiva, o nome e o marcador antes do `DROP SCHEMA`.
- `make test` passa a usar o banco isolado; `make test-unit` roda só os unitários; `make test-db-cleanup` lista e apaga sobras marcadas.
- A suíte tem **1309 testes** (603 unitários, 706 de integração); o número "330" da primeira versão estava desatualizado.

**Adiado para o M2:** o modo `e2e-up --webhooks`, que liberaria `MOCK_EMIT_WEBHOOKS=true` só com `MOCK_WEBHOOK_TARGET=http://127.0.0.1:8002/webhooks/whatsapp` (hoje recusado em `backend/scripts/e2e_db.py:79-80`). Ele afrouxa uma guarda existente e só é útil quando houver processador de eventos; por isso fica no marco que o usa, com autorização própria.

**Implementado no M2:** `make e2e-up-webhooks` (`scripts/e2e_stack.sh up --webhooks`). O guarda só aceita `MOCK_EMIT_WEBHOOKS`/`EVENT_PROCESSOR_ENABLED` ligados com `E2E_WEBHOOKS=true` **e** `MOCK_WEBHOOK_TARGET=http://127.0.0.1:8002/webhooks/whatsapp`; o token do mock é aleatório por ambiente. Sem a opção, tudo continua desligado. A suíte passou a **1537 testes**.

### D17 — Efeitos do histórico importado — revisada

**Regra 1 — funil:** o histórico **nunca** altera o funil de campanhas, antigas ou atuais. Não cria `replied_at`, `outcome`, entrega inferida nem atribuição. Fica como `messages(origin=history)` na conversa.

**Regra 2 — opt-outs entram em conciliação segura**, nunca são ignorados:
1. O importador detecta pedidos de saída no histórico **recebido do contato**: botão de descadastramento e mensagem igual a um item de `OPT_OUT_KEYWORDS`, com a mesma normalização do webhook.
2. Cada ocorrência vira um registro em `suppression_candidates` (`contact_id`/telefone, `message_id`, `occurred_at`, regra que casou, `history_import_id`, `status`). Não guarda trecho de texto além do que já está em `messages`.
3. **Efeito imediato, no sentido seguro:** o contato fica com **bloqueio provisório de marketing** a partir da importação, aplicado pela mesma checagem de supressão do envio. Ninguém recebe marketing enquanto o caso estiver pendente.
4. **Conciliação** por um analista, com audit:
   - **Confirmar** → supressão global definitiva (`services/contacts.opt_out()`, `source=history`).
   - **Descartar** → só com justificativa registrada **e** evidência de consentimento **posterior** à mensagem de saída (opt-in datado no cadastro ou no Excel com versão do texto). Sem evidência posterior, o descarte é recusado.
   - Mensagem de saída **mais recente** que a última evidência de opt-in → confirmar por padrão.
5. Relatório da importação: total de candidatos, confirmados, pendentes e descartados com motivo. **O aceite do M8 e o gate do M9 exigem zero pendentes antes do primeiro envio de marketing pós-onboarding.**
6. "VOLTAR" no histórico **não** reativa nada (coerente com a D12).

**Implementado no M2 para o histórico recebido por webhook (`field=history`):** candidato `pending` por evento (idempotente), auditado; a porta do sender recusa **marketing** ao contato enquanto houver candidato pendente ("Opt-out do histórico aguardando conciliação"); contato já suprimido não gera candidato. Conciliação em `/suppression-candidates` (analista ou admin), com justificativa: confirmar → `opt_out` global (origem `button` ou `keyword` conforme a regra que casou, com nota "Opt-out do histórico"); descartar → recusado (409) sem opt-in **posterior** ao pedido. O importador completo do Hub (`history_import_id`, relatório) continua no M8.

### D18 — Inbox Premium da 360dialog: build × buy

| Critério | Construir no Pulso (M2 + M4) | Inbox Premium 360dialog |
|---|---|---|
| Custo mensal | US$ 0 a mais (já incluso na VPS) | **+US$ 60/mês** (Premium US$ 119 contra Regular US$ 59; https://docs.360dialog.com/docs/get-started/pricing.md) |
| Armazenamento | Ilimitado (nosso Postgres), com retenção que nós definimos | Até **1,5 milhão de mensagens por número**; as mais antigas são apagadas (https://docs.360dialog.com/docs/inbox/inbox-api.md) |
| Coexistência (echoes, histórico) | Sob nosso controle (M2/M8) | **Não documentado** → suporte |
| Funil por campanha do Pulso | Sim (atribuição por `wamid`, botão e janela) | Não: o Inbox não conhece as campanhas do Pulso |
| Acesso para IA | `/data/*` com tokens (M4) | **Inbox MCP** pronto + REST `/api/v1/chats`, `/api/v1/messages` com `waba_payload` |
| Atendimento humano e fila por vendedor (Fase 2) | A construir (B12/F05 + Fase 2) | **Pronto**: atribuição, tags, busca, respostas salvas, pipeline com tags |
| Webhook | Pulso recebe direto | O Inbox ocupa o webhook do canal e distribui para os serviços. **Statuses e echoes no fan-out: não documentado** |
| Dependência do fornecedor | Baixa | Alta (dados e fluxo de atendimento dentro da 360dialog) |
| Prazo | M2 + M4 ≈ 70–100 h | Horas de configuração |

**Recomendação:**
- **Construir o núcleo** (M2 + M4) de qualquer forma: o funil e o banco cru são requisitos do MVP que o Inbox não cobre.
- **Não** colocar o Inbox na frente do webhook do Pulso.
- Reavaliar o Inbox **depois do go-live**, para a fila de vendedores (Fase 2), com piloto de 1 mês, se o suporte confirmar que ele recebe echoes e histórico **e** que o `/multi_webhook` mantém o Pulso recebendo tudo em paralelo.

### D19 — Retenção de dados pessoais — revisada

**Princípio:** cada prazo nasce de uma finalidade e termina num gatilho, e não de um número fixo.
- Base: LGPD, art. 6º (finalidade, adequação, necessidade), art. 15 (término do tratamento ao alcançar a finalidade) e art. 16 (eliminação após o término, com as exceções legais).
- **Atualização 06/11/2026 (Cluster):** o número oficial do go-live é o da **Cluster** (cliente: Augusto; responsáveis técnicos: Victor e Arede). As conversas desse número (histórico da coexistência, M8/M9, e tudo o que chegar por webhook) são um tratamento **novo**, distinto da ação Bodytech citada na versão anterior desta decisão.
  - **Não formalizado e não presumido:** quem é o controlador dessas conversas, o papel do Pulso (operador ou outro), a base legal, as finalidades aprovadas (atendimento, análise de conversas, campanhas, resultado comercial) e qualquer prazo de retenção. Nada disso está decidido; os itens H1, H2 e H5 de `PLANO_M8_HISTORICO.md` §6 ficam abertos até decisão escrita.
  - Até lá, **nenhum dado real** da Cluster é importado ou armazenado fora dos webhooks já cobertos pela política atual, e os prazos abaixo continuam como **propostas para validar**, não como política.
  - As referências à Bodytech/Felipe (`lead_entries`, Excel da ação) continuam valendo só para aquela ação, se ela seguir no escopo.
- **Os prazos finais são do controlador**, quando definido. O plano entrega a política parametrizada (variáveis `RETENTION_*`, com default só depois da validação) e o job de eliminação.
- A primeira versão propunha "24 meses" para o conteúdo de mensagens sem justificar: **retirado**. Ele vira um prazo por gatilho, a validar.

| Dado | Finalidade | Gatilho de início | Proposta para validar | Por quê | Eliminação |
|---|---|---|---|---|---|
| Bytes brutos do webhook (D11) | Prova de integridade, reprocessamento fiel, diagnóstico | Recebimento | Até **o fim da conciliação** do envelope: processado com sucesso + a janela de retentativa da Meta (até 7 dias, `MATRIZ_EVIDENCIAS.md` #11) + margem de diagnóstico | Depois de processado e sem retentativa possível, a finalidade se esgota; o JSONB continua para o funil | Expurgo diário, com audit da contagem |
| `webhook_events.payload` (JSONB) | Reconstruir projeções e auditar o funil | Recebimento | Enquanto a campanha relacionada puder ser contestada: encerramento da campanha + período de contestação definido pelo controlador | É a fonte do `rebuild_projections` | Pseudonimizar (remover `from`, `wa_id`, perfil e texto) e manter só os metadados de status para estatística |
| `messages` e `conversations` | Atendimento e histórico comercial com o contato | Última interação do contato | Relação ativa; contato sem interação além do prazo do controlador → anonimizar | Sem relação, não há finalidade de atendimento | Job de anonimização; o telefone some e a mensagem vira agregado |
| `suppressions` | **Respeitar o opt-out** | Opt-out | Indefinido, mas **mínimo**: telefone normalizado (ou hash), data, origem | Apagar a supressão faria o contato voltar a receber marketing, que é o oposto da vontade dele (art. 16, I/II, cumprimento de obrigação) | Só por pedido do titular, com aviso de que perde o bloqueio |
| `campaign_uploads` (arquivo do rascunho, B1) | Retomar o assistente | Upload | Até o início da campanha ou o abandono do rascunho, + margem curta para retomada | Depois do início, os dados úteis já estão em `campaign_recipients` | Exclusão física diária |
| `lead_entries` (Excel Bodytech) | Operar o contato e exportar o resultado | Importação | Encerramento da ação (sorteio) + prazo do controlador | Vinculado à ação promocional | Eliminação ou anonimização por campanha |
| Arquivo de histórico do Hub e bytes dos chunks (`history_import_raw`, M8.1) | Importação e prova do que foi importado | Download | Até a conclusão da importação e da conciliação de opt-outs (D17) + margem de reimportação | Depois de importado, `messages` já tem o conteúdo | Exclusão do objeto criptografado, com o checksum mantido |
| `messages` de origem `history` (Cluster) | A definir com o controlador (H2) | Data da mensagem **ou** última interação (a definir) | **Sem proposta** até H1/H2/H5: mensagens de até 180 dias podem nascer vencidas, conforme o gatilho escolhido | Depende da finalidade aprovada | Job do M7 |
| `message_media` (M8.5) | Referência de mídia ausente; arquivo só se H4 = sim | Recebimento | Referência: junto da mensagem. Arquivo: a definir (H4) | Mídia é dado pessoal mais sensível que texto | Exclusão do objeto; a referência fica |
| `history_imports` / `history_import_chunks` (metadados, sem conteúdo) | Prestação de contas da importação | Importação | Mesmo prazo de `audit_logs` | Sem conteúdo pessoal além de ids e contagens | Expurgo por idade |
| `audit_logs` | Segurança e prestação de contas | Evento | Prazo de segurança definido pelo controlador; sem conteúdo pessoal além de ids | Exigência de rastreabilidade | Expurgo por idade |
| Backups | Recuperação de desastre | Backup | Janela de rotação curta o bastante para que uma eliminação chegue a todas as cópias em tempo conhecido | Backup longo ressuscita dado eliminado | Rotação automática; o prazo máximo de permanência de um dado eliminado = a janela de rotação, documentada |

**Custo** (não é o fator decisivo):
- Estimativa: ~2–4 KB por envelope e ~3–5 eventos por mensagem. 10 mil mensagens/mês dão ~100–200 MB/mês de JSONB, e o bruto tem o mesmo tamanho.
- Ao preço do Object Storage da Magalu (R$ 0,10/GiB/mês) e com o disco de 40–80 GB das VPS comparadas, o armazenamento não pressiona antes de anos.
- A decisão é de **privacidade e necessidade**, não de custo.

**Decisão do Victor (05/11/2026):** manter a arquitetura de retenção configurável; os prazos definitivos dependem do responsável pelo tratamento dos dados.

**Decisão pedida (pendente com o controlador):** validar finalidades e gatilhos; os números finais ficam com ele. O job de eliminação, os parâmetros e os testes (dado vencido some; supressão não some; backup rotaciona) entram no M7.

### D20 — Exportação operacional × analítica e quem vê o telefone — revisada

Dois tipos de exportação, com regras diferentes:

| | **Operacional autorizada** | **Analítica** |
|---|---|---|
| Para quê | Agir sobre contatos: corrigir inválidos, contato manual por `wa.me`, devolver o Excel de 20 colunas ao parceiro (D7) | Medir: funil, comparação entre campanhas, relatório para o cliente |
| Conteúdo | Completo: telefone, nome, status, responsável | Minimizado: agregados por etapa/dia; por linha, só id pseudônimo, status e desfecho; telefone **mascarado** (`+55 21 9****-**06`), sem nome |
| Quem | `analyst` e `admin` (nunca `operator` nem `viewer`) | `operator+`, inclusive `viewer` (M6) |
| Controles | Motivo obrigatório no pedido (lista: correção, contato manual, devolução ao parceiro); audit com usuário, campanha, motivo, contagem de linhas e sha256 do arquivo; nome do arquivo com data e usuário; `safe_cell` contra fórmula; contatos suprimidos sinalizados e sem link `wa.me` | Audit simples (usuário, campanha, contagem); `safe_cell` |
| Rotas | `export.xlsx?kind=operational`, `export.csv?kind=operational` | `export.xlsx?kind=analytic`, `GET /campaigns/{id}/funnel` |

**Revisões em relação à primeira versão:**
- `export.csv` de **inválidos** (`backend/app/api/routes/campaigns.py:388-392`) é **operacional**: serve para corrigir o arquivo e precisa do telefone. Fica completo para analyst+, com motivo e audit; mascarado para os demais papéis. Antes eu propunha mascarar para todos.
- `GET /contacts` mascara para `operator` e `viewer`; analyst+ vê completo, com audit de leitura em massa.
- API de dados: o escopo `read:phones` libera o telefone completo; sem ele, mascarado (M4).
- O JWT continua no `localStorage` no MVP, com CSP restritiva no Caddy; a migração para cookie httpOnly fica registrada para depois.

### D21 — Limite de throughput em coexistência (nova)

**Situação no código:**
- O limite é por **campanha**: cada campanha tem o próprio token bucket, com `min(rate_per_second da campanha, SEND_RATE_PER_SECOND)` (`backend/app/workers/sender.py:183, 219-222, 338-342`).
- Duas campanhas `running` ao mesmo tempo somam os ritmos. O "limite global" atual não limita o número; o único freio agregado hoje é a latência, porque o envio é sequencial (`sender.py:197, 299`).
- O schema aceita até 80 msg/s por campanha (`backend/app/schemas/campaigns.py:19`), e `SEND_RATE_PER_SECOND` não tem teto (`backend/app/core/config.py:151`).
- Em coexistência a Meta fixa **20 msg/s por número** (`MATRIZ_EVIDENCIAS.md` #22).

**Resposta ao item 9:** sim, o limite efetivo **precisa** ser aplicado antes da produção, qualquer que seja o limite global atual. O padrão (2 msg/s) está abaixo de 20, mas nada impede de configurar acima, e o agregado do número não é controlado.

**Proposta (marco M1b):**
1. Bucket **por número remetente** (`phone_number_id`), compartilhado por todas as campanhas, com `rate = min(SEND_RATE_PER_SECOND, NUMBER_RATE_LIMIT)`. Cada campanha continua com o seu bucket por cima.
2. Variável nova `WA_COEXISTENCE` (bool). Com `true`, o boot recusa `SEND_RATE_PER_SECOND > 20` e o teto do schema e da UI passa a ser 20 (fail-closed).
3. Teste: duas campanhas a 15 msg/s → agregado ≤ 20 msg/s medido com relógio falso; boot recusa 21 com coexistência.
4. Erro 130429 (rate limit) continua com backoff (regra existente). Um 130429 em sequência gera alerta no `/system/status`.
5. **Diretriz do Victor (05/11/2026):** o limitador precisa coordenar **todos os workers e todas as campanhas** do número, e não só validar o ritmo de cada campanha na criação. Um bucket em memória por processo não atende. Proposta para o M1b: estado do bucket no Postgres, uma linha por `phone_number_id`, reservada com `SELECT … FOR UPDATE` (ou advisory lock por número) na mesma transação que autoriza o POST. Teste com dois workers concorrentes e agregado ≤ 20 msg/s.

**Decidido e implementado no M1b (06/11/2026):**
- **Estado no Postgres** (`send_rate_slots`, migração `b4e8f1c2d9a7`): uma linha por chave, `number:<provedor>:<id>` (agregado do número) e `campaign:<id>`. A reserva é **um** upsert atômico, no relógio do banco (`clock_timestamp()`): `vaga = max(next_slot_at, agora)` e `next_slot_at = vaga + 1/ritmo`. O próprio UPDATE trava a linha, então dois workers nunca recebem vagas mais próximas que 1/ritmo. Capacidade 1: depois de um período parado não há crédito acumulado nem rajada.
- **Fora da transação que autoriza o POST.** É uma divergência deliberada do item 5. A reserva é uma transação curta e própria, feita antes da porta; a espera acontece fora de qualquer transação, e só então a porta confere tudo e grava `locked_at`. Reservar dentro da porta obrigaria a esperar com o POST já autorizado (uma queda viraria `unknown`) ou a segurar a linha do número travada durante a espera (serializando a porta de todos os workers).
- Cada linha reserva a vaga da campanha e depois a do número. Retentativas passam pelo mesmo caminho e consomem vaga. Uma vaga não usada (porta recusou, campanha pausou, janela fechou, worker morreu) se perde: nunca devolve capacidade.
- `WA_COEXISTENCE=true` por padrão (D3). O boot recusa `WA_NUMBER_RATE_LIMIT` ou `SEND_RATE_PER_SECOND` acima de 20. Mesmo um `Settings` montado sem validadores limita o ritmo efetivo a 20 (fail-closed). A API recusa `rate_per_second > 20` com 422 `rate_above_coexistence_limit`, na criação e no PATCH.
- **Padrão `WA_NUMBER_RATE_LIMIT=19`.** As vagas são exatas, mas o POST sai alguns ms depois da sua vaga (porta). Com 20, a medição mostrou 21 inícios de POST numa janela de 1 s, embora com 20 vagas. Com 19, nenhuma janela passou de 20 em 4 execuções. Configurar 20 é permitido; nesse caso a garantia estrita vale para as vagas.
- `scripts/send_test.py` (único outro caminho de envio) reserva a vaga do número antes do POST com provedor real. Sem o banco, não envia. Nenhuma rota da API envia mensagem.
- **Pendentes:** o alerta de 130429 em sequência e o ritmo exibido no `/system/status` ficam para o M3, com a rota. O campo de ritmo da UI foi limitado a 20 no M1b.1.

**Revisado no M1b.1 (06/11/2026), substitui a reserva antecipada da vaga do número:**
- **Causa exata dos 21.** No M1b a vaga do número era reservada **antes** da porta. O POST começava em `vaga + δ`, onde δ (transação da
  porta, locks, commit, montagem da requisição) varia de linha para linha. As vagas eram exatas (20 numa janela de 1 s), mas 21 vagas
  consecutivas cobrem 20 intervalos = 1,000 s; se a 1ª atrasa mais que a 21ª (δ₁ > δ₂₁), os 21 inícios cabem em menos de 1 s. Com 20/s,
  qualquer redução de δ bastava; com 19/s seria preciso δ cair mais de 52,6 ms, por isso "passou" sem ser garantia. À parte, o fallback
  `/marketing_messages → /messages` da 360dialog fazia um 2º POST **sem vaga própria**.
- **Desenho atual:**
  1. A vaga da **campanha** (regra de produto) continua com reserva antecipada, antes da porta.
  2. A vaga do **número** é o **último passo** da porta do sender, na mesma transação curta: um único `UPDATE` atômico com um instante
     `t = clock_timestamp()` toma a vaga **só se `next_slot_at ≤ t`** e grava `next_slot_at = t + I`.
  3. Vaga ocupada: a porta termina **sem autorizar nada** (sem `locked_at`); o worker espera fora de qualquer transação e refaz a porta
     inteira (pausa, janela, supressão, consentimento, frequência). Para não perder vazão, acorda adiantado o quanto a porta levou até o
     `UPDATE`; isso só afeta a vazão, nunca o limite.
  4. Vaga tomada: a porta grava `locked_at` e faz commit. **Logo antes do `client.post`** (e no ponto equivalente do mock), a cerca
     (`app/providers/permits.py`) confere que não passaram mais de `WA_RATE_MAX_START_LAG_MS` (padrão 25 ms) desde o início do `UPDATE`.
     Atrasou: o POST não sai; o provedor devolve `RATE_DEFERRED` (prova de que o POST não começou) e a linha volta à fila **sem gastar
     tentativa**, e sem virar `unknown`.
  5. Todo POST adicional pede vaga própria pelo mesmo caminho: o fallback da 360dialog e `scripts/send_test.py`, que não tem porta,
     tomam a vaga com `try_take` em transação própria, esperam fora dela e passam pela cerca. Sem vaga, o 2º POST do fallback não sai e
     vale a recusa comprovada do 1º. Retentativas são linhas normais e passam pela porta.
- **Intervalo entre vagas:** `I = (1 + L)/N + 2 µs` (N = ritmo efetivo do número, L = cerca em segundos).
- **Garantia (e as hipóteses dela):**
  - Seja s o instante local medido logo antes do `UPDATE`, d o instante da vaga no banco e P a chamada HTTP. Então s ≤ d ≤ P, e a cerca
    exige P − s ≤ L; logo P ∈ [d, d + L].
  - As vagas ficam espaçadas por mais de (1 + L)/N. As chamadas numa janela de 1 s qualquer vêm de vagas num intervalo de 1 + L s, que
    comporta no máximo N vagas. Isso independe de escalonamento, carga ou latência: o que atrasa além de L não é enviado.
  - **Hipóteses:** os relógios do Postgres e do processo andam no ritmo real (o NTP ajusta frações de ms por segundo); "chamada" é a
    invocação do cliente HTTP (ou do mock).
  - **O que não é garantido:** quando os bytes saem pela rede e quando chegam à 360dialog/Meta. Isso depende de rede, TLS e pool de
    conexões, e nenhum código local controla. A margem recomendada para esse trecho é a do padrão.
- **Custo de vazão (teórico):** N/(1 + L), ou seja ~19,51/s com N = 20 e ~18,54/s com N = 19 (L = 25 ms). Medido no mock com 4 a 6
  workers: ~17,3 a 18,0/s, porque a porta tem custo.
- **Alternativas avaliadas:**
  - reserva antecipada com margem (M1b): só garante as vagas, não as chamadas (é o defeito);
  - just-in-time sem cerca: falha se o processo atrasar entre o commit e o POST (GC, CPU, pool);
  - **just-in-time + cerca (escolhida)**;
  - tabela-log de envios com janela deslizante: mesma dependência do instante real do POST, mais escrita e limpeza;
  - Redis ou outra infra: desnecessário e vetado.
- **Margem operacional recomendada:** `WA_NUMBER_RATE_LIMIT=19` (padrão), `WA_RATE_MAX_START_LAG_MS=25`. O teto 20 continua permitido
  e, com a cerca, também é estrito nas chamadas. A folga de 19 fica para o trecho de rede, que a Meta mede do lado dela.
- **UI:** o campo de ritmo da campanha aceita até 20 (antes 80); valores menores continuam valendo.
- **Pendentes (M3):** alerta de 130429 em sequência e ritmo no `/system/status`.

### D22 — Consequências da separação 131026 × 131050 (nova, revisão do M2)

**Implementado:** 131026 → bloqueio técnico de `UNDELIVERABLE_BLOCK_DAYS` (30), sem supressão e sem mudar consentimento; liberado por
mensagem recebida ou `delivered`/`read` posteriores. 131050 → supressão `marketing_opt_out` (`ARQUITETURA_EVENTOS.md` §4.1.1).

**Decidido pelo Victor (06/11/2026):**
1. **D22.1, CLAUDE.md (feito):** a regra passa a ser "131050 → opt-out de marketing: supressão `marketing_opt_out`, com evidência e
   auditoria. 131026 → bloqueio técnico temporário (`UNDELIVERABLE_BLOCK_DAYS`), sem supressão e sem alterar consentimento". As demais
   instruções não mudaram.
2. **D22.2, supressões antigas (plano e script prontos; nenhuma conversão executada):**
   - `backend/app/services/suppression_conversion.py` + `scripts/convert_undeliverable_suppressions.py`, **dry-run por padrão**.
   - **Critérios estritos (todos):**
     - `reason=undeliverable` e `source=webhook_error`;
     - a nota é exatamente a da regra antiga, "Erro 131026 no envio (recipient N)", e o recipient N existe, tem
       `last_error_code=131026` e é do mesmo contato;
     - o telefone casa com exatamente um contato (variantes BR);
     - **nenhuma** evidência de opt-out: `opted_out`/`opted_out_at`, auditoria `contact.opt_out`, desfecho `opt_out`, mensagem
       recebida com palavra ou botão de descadastramento, candidato do histórico (qualquer status) ou recipient com 131050.
   - Na dúvida, a linha fica. **Uma supressão com evidência de opt-out nunca é removida**: como `suppressions` tem uma linha por
     telefone, um opt-out posterior a um 131026 antigo só aparece nessas outras tabelas, e por isso todas são conferidas.
   - **Conversão (`--apply --confirm-database NOME`):**
     - apaga a linha;
     - grava o bloqueio técnico a partir da conversão (conservador);
     - audita `suppression.convert_to_delivery_block` com a cópia integral da linha removida (restaurável), sem mudar `opt_in_status`.
   - O relatório não mostra telefone nem texto.
   - **Procedimento antes de produção:**
     - (1) backup verificado;
     - (2) dry-run no banco alvo e revisão das contagens;
     - (3) aprovação expressa do lote;
     - (4) `--apply` com o nome do banco confirmado;
     - (5) dry-run de novo (deve listar só as mantidas).
   - **Não executado** em nenhum banco existente; validado só no banco temporário dos testes.
3. **D22.3, escopo do 131050 (registrado e planejado; não implementado):** a decisão de produto é que o 131050 bloqueie
   **marketing**, e não necessariamente utility legítima. Opt-outs globais explícitos (palavra, botão, manual, histórico conciliado)
   continuam globais.
   - **Plano de adequação (marco próprio, migração aditiva):**
     - (a) `suppressions.scope` (`all` | `marketing`), padrão `all`;
     - (b) o 131050 grava `scope=marketing`;
     - (c) a porta do sender bloqueia marketing com qualquer supressão e utility só com `scope=all`;
     - (d) o CSV e a UI mostram o escopo;
     - (e) as linhas `marketing_opt_out` existentes passam a `marketing` só se não houver evidência de opt-out global (mesma
       checagem da D22.2), em script com dry-run;
     - (f) a retomada pelo webhook `user_preferences` da Meta remove só a supressão `scope=marketing`.
   - **Por que não entrou no M1b:** não há necessidade técnica. O limitador não depende do escopo, e hoje a supressão global é o
     lado seguro.

### D23 — Trava global de envio real (T11, nova, 06/11/2026, aguardando revisão)

**Decisão de implementação:**
1. `WA_REAL_SEND_ENABLED`, padrão `false`. Ausente ou vazio = `false`; só `true`/`false`; outro valor recusa o boot (falha fechada, nunca liga por engano).
2. Vale para `meta` e `d360`, **inclusive sandbox e número de teste da Meta**. Não usa `is_sandbox`, porque na Meta ele depende de `META_IS_TEST_NUMBER` (padrão `true`). Só o mock é isento.
3. Não cria um mecanismo paralelo: reaproveita a porta do sender e a cerca do provedor. O bloqueio é um novo `ErrorKind.SEND_DISABLED`, tratado como "POST não começou" (como `RATE_DEFERRED`): sem tentativa, sem supressão, sem `unknown`.
4. Com a trava fechada o worker não reivindica a fila; o operador vê o motivo em `/system/status` (`real_send`).
5. A config é lida por processo: desligar exige reiniciar o processo (a trava não é um interruptor em tempo de execução).

**Não coberto:** `set_webhook`/`register_webhook.py` (configuração, não envio) e `list_templates` (leitura).

**Parada de emergência:** como a trava é por processo, o botão de emergência para todos os workers é pausar as campanhas no banco; a trava é o estado seguro depois do reinício. Procedimento: `RUNBOOK_PARADA_EMERGENCIA_ENVIOS.md`. Auditoria final (06/11/2026): nenhum caminho de envio HTTP contorna a trava.

### D24 — Infraestrutura de produção (M7.0 aprovado em 07/11/2026; M7.1 implementado localmente)

**Decidido pelo Victor (M7.0, revisão 2 de `M7_0_DEFINICOES.md`):**
- Provedor **Hetzner Cloud**; modelo preferido **CX43** (8 vCPU, 16 GB, 160 GB NVMe); região **NBG1** (Nuremberg).
- Backup no **Hetzner Object Storage, HEL1**, cifrado **antes** do envio.
- Segunda cópia cifrada fora da Hetzner: aprovada em conceito; **provedor e retenção pendentes**.
- PostgreSQL privado no mesmo servidor, de início.
- `WA_REAL_SEND_ENABLED=false` obrigatório.
- Criptografia do disco e recuperação depois de reboot: **decididas e testadas antes de receber dados reais**
  (pendente).
- Continuam valendo os alertas do M7.0: disponibilidade limitada da Hetzner (incidente aberto desde 26/06/2026,
  conferir no Console antes do M7.4) e transferência internacional (P8 da D19, bloqueia o T0).

**Implementado no M7.1 (local, `docs/DEPLOY_PRODUCAO.md`):**
1. Imagem única do backend, com a base fixada por digest e as dependências travadas pelo `requirements.lock.txt`.
   Usuário 10001, FS só de leitura, `cap_drop: ALL`. Imagem `web` com o Caddy servindo o build do Vite, usuário 10002.
2. Migração como etapa única (`migrate`, perfil `release`). API, worker e ferramentas passam pela guarda
   `app.core.schema_guard` e não iniciam fora do head (saída 3).
3. Papéis do banco: `pulso_owner` para DDL, só na migração, e `pulso_app` para a aplicação, sem DDL. Nenhum é
   superusuário.
4. A T11 é fixada no compose acima do env_file. Abrir exige mudança revisada do compose (Gate D).
5. Uvicorn com um processo: o limitador de login (`app/api/routes/auth.py`) é por processo. Mais processos
   multiplicariam o limite.
6. `X-Forwarded-*` aceito só da sub-rede `edge` (`FORWARDED_ALLOW_IPS`).
7. Volumes nomeados do Docker. A proposta para a criptografia é colocar o data-root do Docker no volume cifrado,
   a decidir.
8. O `up` nunca constrói nem baixa imagens da aplicação (`pull_policy: never`, `make prod-up` com `--no-build`):
   rollback = tag anterior já construída; tag ausente falha sem derrubar a versão em uso (provado no smoke, etapa 8).

### D25 — Homologação local com o número real (decidida em 07/11/2026; ambiente preparado, conexão NÃO autorizada)

**Decidido pelo Victor:** homologar o Pulso inteiro na máquina dele, com o número real da Cluster (final 6706) pela
360dialog, antes do deploy na VPS. Autorizada só a preparação. Ainda não autorizados: conectar o número, fazer o
onboarding ou enviar mensagens.

**Preparado (`docs/HOMOLOGACAO_LOCAL.md`, `docs/auditoria/CHECKLIST_CONEXAO_REAL_HOMOLOG.md`):**
1. A pilha da homologação é a de produção do M7.1 (`docker-compose.prod.yml` + `infra/homolog/docker-compose.homolog.yml`):
   - mesmas imagens, T11 fixa, papéis do banco e migração em etapa única;
   - projeto, portas (só 127.0.0.1) e redes próprios;
   - banco num diretório do volume cifrado.
2. A entrada do ngrok (8090, loopback) só aceita `POST /webhooks/whatsapp`. Ela tem duas barreiras: o Caddy e a
   política do ngrok. Painel e API nunca ficam públicos.
3. `infra/homolog/homolog.sh` recusa `init`, `migrate` e `up` fora de um volume dm-crypt. A exceção é o mock, com o
   receptor desligado. O preflight confere Docker congelado, espaço, energia, portas e config.
4. Cofre do JSON original do Hub e backup:
   - o SHA-256 é conferido; o arquivo é cifrado com GPG para Victor e Arede;
   - a cópia vai para fora da máquina e é conferida decifrando;
   - a restauração é testada num Postgres descartável, sem rede e em RAM;
   - `migrate` recusa sem backup recente.
5. Envio único autorizado (`scripts/single_send.py`):
   - autorização de uso único no banco, com o HMAC do número, o template, o idioma, o provedor e o prazo;
   - consumida com commit antes do POST;
   - T11 aberta só num contêiner descartável. Exceção pontual à regra do Gate D, válida só para esse teste.
6. Correções que valem também para a produção:
   - `KEY=   # comentário` nos modelos lidos pelo Compose virava o valor "# comentário" (senhas, segredo HMAC,
     lista de códigos). Os quatro modelos foram corrigidos e há teste;
   - o Postgres não registra mais os parâmetros de consultas lentas (`log_parameter_max_length=0`).

**Incidente de 07/11/2026, 14:00:** uma atualização de pacotes pela interface do Ubuntu (`aptdaemon`) atualizou
`containerd.io` e `docker-ce`. O Docker reiniciou todos os contêineres, inclusive Postgres de outros projetos.
Medida: `apt-mark hold` dos pacotes do Docker durante a homologação (conferido pelo preflight).

**Pendentes (NO-GO até resolver):**
- D19 mínima;
- titularidade do portfólio Meta;
- Direct Client no Hub;
- D10 e Q15–Q19 por escrito;
- LUKS e espaço em disco;
- chaves GPG e destino fora da máquina;
- commit da versão homologada;
- domínio fixo do ngrok;
- plantão e aparelho;
- P0: o telefone das fixtures é o número real da Cluster (`P0_TELEFONE_FIXTURE.md`); substituição e decisão
  sobre o histórico do git pendentes.

**Revisão de 07/11/2026:** cadastro do webhook **manual pelo Hub** (decisão do Victor), no nível do número, com
`Authorization: Basic`; `register_webhook.py` continua recusando produção (`HOMOLOGACAO_LOCAL.md` §5.1). Checklist
reorganizado em A–E (`CHECKLIST_CONEXAO_REAL_HOMOLOG.md`).
