# Plano de transformação do Pulso — Fase 2 (planejamento)

**Data:** 05/11/2026 · **Base:** auditoria da Fase 1 (`AUDITORIA_PULSO.md`) aprovada pelo Victor, com as decisões D1–D9.

**Revisão 1 (05/11/2026)**, após a análise do Victor:
- D11, D13, D15, D17, D19 e D20 reescritas; D21 nova (throughput em coexistência).
- M8 dividido: o importador é preparado e testado no M8, e a recuperação real fica no M9.
- Caminho crítico refeito com a dependência M6 → M4.
- M0 executado (§2 e §5).
- **Revisão 2 (05/11/2026):** M0 aceito pelo Victor. M1 autorizado e executado (§2). M1b e M2–M9 aguardam autorização separada.
- **Revisão 4 (06/11/2026):** M2 encerrado pelo Victor. M1b autorizado e executado (§2, M1b). M3–M9 aguardam autorização separada.
- **Revisão 5 (06/11/2026):** M1b não aprovado (21 inícios de envio em 1 s com 20/s). M1b.1 autorizado e executado (§2, M1b.1). M3–M9 aguardam autorização separada.
- **Revisão 6 (06/11/2026):** M1b.1 encerrado pelo Victor. M3 autorizado e executado (§2, M3), sem o M3b (bloqueado pela D9). M4–M9 aguardam autorização separada.
- **Revisão 3 (05/11/2026):** M2 autorizado (decisões 1a, 2a, 3a, 4a e D17 com bloqueio provisório) e executado (§2, M2). Os bytes brutos (D11), pendentes do M1, entraram no M2. M1b e M3–M9 aguardam autorização separada.

**Documentos irmãos:**
- `ARQUITETURA_EVENTOS.md`: processamento de eventos.
- `CONTRATOS_E_DADOS.md`: endpoints, tabelas, migrações, rota e componentes.
- `DECISOES.md`: D1–D21.
- `360dialog-capacidades.md`: pergunta ao suporte.

**Regras de execução:**
- Um marco por vez, com autorização própria e commits feitos pelo Victor.
- Cada marco termina com testes verdes (`make test`, banco isolado), ruff, mypy, tsc e oxlint limpos, mais uma demo em mock descrita.
- Nenhum marco toca `disparador`, `disparador_test` ou `disparador_sandbox`, nem a 360dialog, sem autorização própria.

## 1. Dependências e caminho crítico

```
M0 Fundações de teste ✅
 ├─► M1  Autenticação webhook + bytes brutos (P0) ─────────────────────────────┐
 ├─► M1b Limite de throughput por número (D21) ────────────────────────────────┤
 ├─► M2  Processador de eventos (P0) ──┬─► M3 Funil real ──────────┐           │
 │                                     ├─► M4 API/camada de leitura ┼─► M6 Painel
 │                                     └─► M8 Importador (sintético)┘           │
 ├─► M5  Excel + correções do assistente ──► (botão Excel do M6, opcional)      │
 └─► M7  Produção preparada ───────────────────────────────────────────────────┴─► M9 Onboarding real
                                                                                    (inclui a recuperação real do histórico)
```

**Dependências duras:**
- M3, M4 e M8 dependem do M2.
- **M6 depende do M3 e do M4.** O painel lê o funil (M3) e as últimas respostas pela camada de leitura do M4, com o mesmo mascaramento, cursor, correlação e audit (`CONTRATOS_E_DADOS.md` §1.3). Um caminho de leitura próprio do painel duplicaria as regras de PII.
- O M5 só alimenta o botão de exportação do M6, que pode sair desligado: não está no caminho crítico do painel.
- M9 depende de M1, M1b, M2, M7 e M8, das respostas da 360dialog e da autorização expressa.

**Caminho crítico (um desenvolvedor, sequencial):**

| Objetivo | Sequência | Horas |
|---|---|---|
| Painel em mock | M2 → M3 → M4 → M6 | **128–170 h** (a primeira versão dizia ~130 h sem o M4) |
| Go-live | o caminho do painel + M1 + M1b + M7 + M8 + M9 | **~206–284 h** |

Com duas pessoas, M3 ∥ M4 e M1/M1b/M7 ∥ M2 encurtam o calendário, não as horas.

## 2. Marcos

### M0 — Fundações de teste (D16) — ✅ executado em 05/11/2026

| Item | Resultado |
|---|---|
| Objetivo | Rodar a suíte inteira sem tocar `disparador_test` e reproduzir o B5 em mock |
| Arquivos criados | `backend/scripts/test_db.py`, `backend/tests/unit/test_test_db.py` (29 testes) |
| Arquivos alterados | `backend/tests/conftest.py` (guarda de nome + marcador na conexão efetiva antes do `DROP SCHEMA`), `Makefile` (`test` isolado, `test-unit`, `test-db-cleanup`) |
| Migrações | Nenhuma |
| Suíte | **1309 aprovados** (603 unitários + 706 de integração) num banco `disparador_it_<hex>_test` criado e apagado; o "330" da primeira versão estava desatualizado |
| Guardas comprovadas | `pytest` direto em `disparador_test` → recusado antes de qualquer escrita; SIGTERM no meio da suíte → banco apagado, zero sobras; impressão digital (contagem por tabela) de `disparador`, `disparador_test` e `disparador_sandbox` idêntica antes e depois |
| B5 | §5 |
| Adiado para o M2 | Modo `e2e-up --webhooks`: afrouxa uma guarda existente e só serve quando houver processador |
| Rollback | Reverter os 4 arquivos; sem schema e sem dados |

### M1 — Autenticação de webhook para cliente direto (P0, D10) — ✅ executado em 05/11/2026

**Resultado:**
- Perfil `d360_production_direct` implementado e travado por `D360_DIRECT_WEBHOOK_CONFIRMED` até a confirmação do suporte (D10).
- Vínculo com o canal + quarentena, usando colunas existentes, **sem migração**.
- Testes: 100 novos (unitários e de integração). Suíte: 1409 aprovados no banco isolado.
- **Fora do M1 autorizado:** os bytes brutos (`webhook_raw_bodies`, D11), porque exigem migração. **Entregues no M2.**

Planejamento original do marco (mantido para referência):

| Item | Conteúdo |
|---|---|
| Objetivo | Produção recebe eventos autenticados **sem desabilitar a segurança** e guarda os bytes recebidos com acesso restrito, **independentemente de HMAC** |
| Pré-requisito | Resposta da 360dialog à pergunta 2, que define a variante de autenticação. A guarda dos bytes não depende dela |
| Arquivos | `backend/app/core/config.py` (perfil `D360_PRODUCTION_DIRECT`, fail-closed), `backend/app/webhooks/auth.py`, `backend/app/webhooks/whatsapp.py` (verificação estrutural de `phone_number_id` → quarentena; gravação de `webhook_raw_bodies` na mesma transação), `backend/.env.example` |
| Migrações | #8 `webhook_raw_bodies` |
| Testes | Matriz perfil × header (senha certa/errada/ausente; assinatura presente/ausente/errada); envelope de outro número → 200 + quarentena; boot recusa combinação incompleta; bytes gravados batem com o `body_sha256`; falha na gravação dos bytes → nada é commitado e não há 200; < 100 ms em 50 requisições |
| Aceite | Nenhum caminho aceita evento sem segredo forte; 100% dos eventos aceitos têm bytes com hash conferido |
| Rollback | O perfil volta pela variável; a tabela de bytes pode ser abandonada sem afetar o JSONB |
| Esforço | **10–16 h** |

### M1b — Limite de throughput por número (D21, novo) — ✅ executado em 06/11/2026

**Resultado:**
- **Limitador compartilhado no Postgres** (`backend/app/workers/throughput.py`, tabela `send_rate_slots`, migração aditiva
  `b4e8f1c2d9a7`). Uma reserva é um upsert atômico no relógio do banco. A espera acontece fora de transação e antes da porta (nada
  fica autorizado esperando vaga). Cada linha reserva a vaga da campanha e depois a do número. Desenho e justificativa em
  `DECISOES.md` D21.
- **Substitui** o token bucket em memória (`workers/rate.py`, removido): o ritmo por campanha também passa a valer entre workers.
- **Config:**
  - `WA_COEXISTENCE=true` (padrão);
  - `WA_NUMBER_RATE_LIMIT=19` (padrão, com margem; teto 20 em coexistência, recusado no boot e com fail-closed na propriedade);
  - o ritmo efetivo do número é `min(WA_NUMBER_RATE_LIMIT, SEND_RATE_PER_SECOND)`.
  - A API recusa campanha com `rate_per_second > 20` em coexistência.
- **Caminhos de envio:** o sender (único caminho do worker) e `scripts/send_test.py` (reserva a vaga do número com provedor real).
  O processador de webhooks não envia nada e não usa o limitador.
- **Testes:**
  - novos: `tests/integration/test_throughput.py` (16), `tests/integration/test_suppression_conversion.py` (14) e 3 em
    `tests/unit/test_send_test_script.py`;
  - ajustados: `test_worker.py` (patch do limitador) e `test_worker_units.py` (testes do bucket removidos);
  - suíte completa no banco isolado: ver o relatório do M1b.
- **Medição sintética** (4 workers, mock, relógio real; a tabela completa está no relatório):
  - com 20 msg/s, as vagas nunca passam de 20 em nenhuma janela de 1 s (espaçamento mínimo de 50,0 ms), mas os inícios de POST
    chegaram a 21;
  - com o padrão 19, os inícios de POST ficaram em ≤ 20 em todas as janelas, em 4 execuções.
- **Pendentes:** alerta de 130429 repetido e ritmo no `/system/status` (M3, com a rota); D22.3 (escopo do 131050) como marco próprio.
  O teto 20 no campo da UI entrou no M1b.1.
- **Não aprovado pelo Victor:** os 21 inícios de POST com 20/s mostraram que a reserva antecipada só limita as vagas. Corrigido no
  M1b.1 (abaixo).

Planejamento original do marco (mantido para referência):

| Item | Conteúdo |
|---|---|
| Objetivo | Garantir **≤ 20 msg/s no agregado do número** em coexistência, antes da produção |
| Arquivos | `backend/app/workers/sender.py` (bucket por `phone_number_id` sobre os buckets por campanha), `backend/app/workers/rate.py`, `backend/app/core/config.py` (`WA_COEXISTENCE`, validação fail-closed), `backend/app/schemas/campaigns.py` (teto dinâmico), UI do ritmo (teto e texto), `backend/.env.example` |
| Testes | Duas campanhas a 15 msg/s → agregado ≤ 20 msg/s (relógio falso); boot recusa `SEND_RATE_PER_SECOND=21` com coexistência; API recusa `rate_per_second > 20` com coexistência; 130429 repetido → alerta |
| Rollback | Variável; o bucket por campanha continua |
| Esforço | **6–10 h** |


### M1b.1 — Precisão do limitador global — ✅ executado em 06/11/2026

**Resultado** (desenho, prova e alternativas em `DECISOES.md`, D21 "Revisado no M1b.1"):
- **Autorização just-in-time da vaga do número.** É o último `UPDATE` da porta do sender, atômico e condicionado a `next_slot_at ≤ agora`.
  Vaga ocupada: nada é autorizado, a espera fica fora de transação e a porta inteira é refeita.
- **Cerca antes de cada POST** (`app/providers/permits.py`): passou de `WA_RATE_MAX_START_LAG_MS` (25 ms) desde a autorização, o POST não
  sai e o provedor devolve `RATE_DEFERRED`; a linha volta à fila sem gastar tentativa. A cerca fica em `post_message`, para Meta e
  360dialog, e no ponto equivalente do mock.
- **Mesmo controle para todos os POSTs:** o fallback `/messages` da 360dialog e `scripts/send_test.py` pedem vaga própria.
- **Intervalo entre vagas:** `(1 + L)/N`, o que torna estrito também o número de chamadas por janela de 1 s, sob as hipóteses de relógio
  registradas.
- **Sem migração nova:** a tabela `send_rate_slots` do M1b é reaproveitada.
- **UI:** o campo de ritmo da campanha aceita até 20. **CLAUDE.md:** ganhou a regra de ritmo global e coexistência.
- **Testes:** `tests/integration/test_throughput.py` foi reescrito (25 casos), e `tests/unit/test_send_test_script.py` ganhou 3 casos.
  Os testes medem separadamente reservas da campanha, autorizações do número e inícios de chamada.
- **Pendentes (M3):** alerta de 130429 repetido e ritmo no `/system/status`.
### M2 — Processador de eventos (P0; B10) — ✅ executado em 05/11/2026

**Resultado:**
- Processador (`backend/app/webhooks/processor.py`), parser puro, projeções (`services/delivery_state.py`, `services/inbound.py`,
  `services/conversations.py`), snapshot imutável por tentativa/mensagem (`services/send_snapshot.py`), candidatos a supressão do
  histórico (`services/suppression_candidates.py`), regras de resposta (`services/reply_rules.py`), quarentena estruturada com API de
  investigação/recuperação (`/admin/webhook-events`), conciliação D17 (`/suppression-candidates`), bytes brutos (D11) e modo
  `make e2e-up-webhooks`. Desenho final em `ARQUITETURA_EVENTOS.md` (revisão 2).
- `EVENT_PROCESSOR_ENABLED=false` por padrão; nenhuma mudança de UI.
- Migração única `a7d3c9e2f184_event_processing`, aditiva e reversível, aplicada **só** em bancos temporários de teste.
- Testes: 128 novos (os 20 casos obrigatórios + matriz de estados, desfechos, snapshot, migração, desempenho, E2E). Suíte: **1537
  aprovados** no banco isolado. Desempenho sintético: receptor p50 ≈ 60 ms / p95 ≈ 90 ms com 25 requisições simultâneas; processador
  ≈ 250 envelopes/s com 4 workers (300 envelopes).
- **Revisão pontual antes do encerramento (05/11/2026):**
  1. **131026 × 131050.** Antes, o 131026 gerava uma supressão global `undeliverable`, com efeito igual ao de um opt-out. Agora vira
     bloqueio técnico temporário do contato (`delivery_blocked_*`, `UNDELIVERABLE_BLOCK_DAYS`), sem supressão e sem mudar
     consentimento. O 131050 continua como supressão `marketing_opt_out`, com evidência na nota e auditoria
     (`ARQUITETURA_EVENTOS.md` §4.1.1).
  2. **Formato × canal no perfil direct.** Formato que impede verificar o canal vira `invalid_format` (sempre reenfileirável);
     `channel_mismatch` fica só para divergência comprovada. `webhook_events.auth_profile` garante que uma linha do direct nunca
     seja processada sem o canal conferido (`channel_unverifiable`). Detalhes em §2.1.
  3. **Smoke integrado** receptor → persistência → worker → projeções, com rollback operacional, em
     `tests/integration/test_event_smoke.py` (banco temporário, dados sintéticos, sem tocar no E2E existente).
  4. **Downgrade:** a destruição de dados está documentada na migração e em `CONTRATOS_E_DADOS.md` §4.
- **Não feito no M2 (pendente):** rota `GET /system/status` e alertas (o resumo já é gravado em `system_status["events"]`);
  atualização de `templates.status`/pausa por template (só registro, conforme aprovado); script de reconstrução de projeções;
  D12 (confirmação e `VOLTAR`); cálculo de custo (só `billable`/`pricing_category`); importador completo do histórico (M8).
- **Para usar no E2E existente:** o banco `disparador_e2e_tmp` ainda está na migração anterior. Reiniciar a API/worker do ambiente
  atual com o código novo exige `alembic upgrade` nesse banco, o que **não** foi feito (fora da autorização). Recriar com
  `make e2e-down` + `make e2e-up-webhooks` perderia o rascunho sintético #5, que deve ser preservado.

Planejamento original do marco (mantido para referência):

| Item | Conteúdo |
|---|---|
| Objetivo | Projetar `sent`, `delivered`, `read`, `failed`, mensagens recebidas, botões, opt-out e `smb_message_echoes`, com idempotência e eventos fora de ordem |
| Desenho | `ARQUITETURA_EVENTOS.md` (revisão 1) |
| Arquivos | `backend/app/webhooks/{parser,processor}.py`, `backend/app/services/{delivery_state,attribution,inbound}.py`, `backend/app/workers/run.py`, `backend/app/workers/sender.py` (snapshot `template_fingerprint` e `config_version_at_send`; `delivery_state.advance`), `backend/app/api/routes/system.py`, `backend/scripts/e2e_db.py` + `e2e_stack.sh` (modo `--webhooks`, D16), fixtures novas |
| Migrações | #1 e #2 (`CONTRATOS_E_DADOS.md` §4) |
| Decisões necessárias | D12, D13, D14, D15, D15b |
| Investigação inicial | Fixtures do sandbox para resposta de botão (payload e `context.id`) e para o botão de descadastramento de marketing (D13) |
| Aceite | Reprocessar o mesmo envelope 3× não altera nada; fora de ordem termina em `read` com `delivered_at`; `unknown` reconciliado por `r:<id>`; botão "Parar promoções" marcado como `rejection` **suprime**; botão resolvido pelo mapeamento congelado no envio, mesmo depois de trocar `button_outcomes`; payload × contexto divergentes → `needs_review`, sem desfecho; texto livre sem contexto → correlação fraca, fora do funil; entrega inferida não preenche `delivered_at`; wa_id sem o 9º dígito e BSUID casam; corrida sender × webhook resolvida |
| Demo | `make e2e-up --webhooks` → campanha sintética → status e respostas simulados; `GET /system/status` com o lag |
| Rollback | `EVENT_PROCESSOR_ENABLED=false`: os eventos acumulam sem perda (validado pelo smoke integrado). O downgrade da migração M2 **apaga** os dados das tabelas e colunas novas (`CONTRATOS_E_DADOS.md` §4): só com autorização expressa, backup verificado e restauração testada |
| Esforço | **56–72 h** |

### M3 — Funil real (B11 + aba Funil do F05) — ✅ executado em 06/11/2026 (M3b não iniciado: D9)

**Resultado:**
- **Funil** (`backend/app/services/funnel.py`, `GET /campaigns/{id}/funnel`, contrato em `CONTRATOS_E_DADOS.md` §1.1 revisão 3):
  - entregues = entrega **confirmada** (`delivered_at`/`read_at`) entre as aceitas (com `wamid`);
  - entrega inferida, respostas de correlação fraca e revisões ficam fora das etapas e das taxas, em blocos próprios;
  - taxa `null` com denominador 0; os desfechos particionam as respostas; o manual (exceto venda) prevalece;
  - vendas só manuais, no bloco `manual_sales`, fora do funil técnico (D15b);
  - custo: só o **estimado** pela tabela do `.env` sobre as entregues; `actual` = `null`, `actual_status` = `pending_d9`.
- **Aba Funil** (`frontend/src/pages/campaigns/FunnelTab.tsx`) no lugar do placeholder: mostra o que o servidor calcula,
  com o denominador de cada taxa, o selo "Simulação", os blocos fora das taxas e o custo real como "Indisponível".
  `schema.d.ts` regenerado do OpenAPI da app; a geração também trouxe as rotas do M2, que não tinham sido geradas.
- **`GET /system/status`** (operator+; `app/services/system_status.py`): todos os workers (ativo, sem sinal ou parado, com a
  configuração de ritmo de cada um e aviso de divergência), último webhook, fila (prontas, agendadas, reservas, autorizadas,
  `unknown`), eventos, limite de 24h, agenda de ritmo por número, 130429 repetido, erros de template e alertas. Tudo lido do
  banco; a configuração do processo da API vem rotulada `api_config`.
- **Revisão inicial pedida pelo Victor:**
  1. `TEMPLATE_FATAL` era contado em memória por processo e zerado só por sucesso no mesmo processo. Com N workers, a pausa podia
     exigir até 3·N erros, e "3 seguidos" não era verdade. Agora o contador fica no Postgres (`system_status`, chave
     `template_fatal:<campanha>`): incremento atômico, e um envio aceito em qualquer worker zera a sequência.
  2. O heartbeat era uma única chave, sobrescrita por cada worker. Agora há uma chave por worker (`worker:<id>`, relógio do banco),
     mais a chave legada. O primeiro alerta concorrente não se perde mais (linha criada antes do lock). O alerta de 130429
     repetido (3 em 5 min por número) sai uma única vez por janela em todo o sistema.
  3. **Defeito corrigido no fallback da 360dialog:** sem vaga para o 2º POST (limitador indisponível ou worker parando), o
     provedor devolvia a recusa do `/marketing_messages`, e o sender a gravava como **falha definitiva**. Agora devolve
     `RATE_DEFERRED`: o 1º POST foi recusado com prova e o 2º não começou, então a linha volta à fila sem gastar tentativa,
     sem supressão e sem `failed_at`. O teste novo falha no código antigo (verificado).
  4. Falhas dos contadores de monitoramento nunca mudam o resultado gravado do envio (registro depois do `_finish`, erro só
     no log).
  5. Ritmo: o padrão 19 e o teto 20 em coexistência não mudaram.
- **Testes novos:** `tests/integration/test_funnel.py` (14: Bodytech, zero entregues, inferidas e não aceitas, manual e
  vendas, d360 e preço por endpoint, propriedade com 6 sementes, ponta a ponta com o processador do M2 incluindo evento
  tardio, rota e atualização sem cache) e `tests/integration/test_system_status.py` (10). Ajustados:
  `test_worker.py` (heartbeat por worker) e `test_throughput.py` (fallback sem vaga = `RATE_DEFERRED`). Frontend:
  `FunnelTab.test.tsx` (3) e o teste da aba em `CampaignDetailPage.test.tsx`.
- **Sem migração, sem variável nova de ambiente e sem índice novo:** o funil faz uma agregação por campanha sobre o
  índice `(campaign_id, status)`. Os índices `(campaign_id, replied_at/delivered_at)` ficam para o M6 (série diária).
- **Pendentes:** M3b (moeda, `price_tables`, `cost_amount`; D9); custo real a partir do pricing dos webhooks (D9); API de
  desfecho/venda manual (D15b; hoje só o modelo lê o que existir em `outcomes`); tela do `/system/status`; D22.3.

Planejamento original do marco (mantido para referência):

| Item | Conteúdo |
|---|---|
| Objetivo | Denominadores explícitos; aceita ≠ entregue; **entrega confirmada e inferida separadas** (D15) |
| Arquivos | `backend/app/services/funnel.py`, `GET /campaigns/{id}/funnel`, `frontend/src/pages/campaigns/FunnelTab.tsx`, `frontend/src/api/campaigns.ts` |
| Contrato | `CONTRATOS_E_DADOS.md` §1.1 (revisão 1) |
| Testes | Cenário Bodytech do v1.2; zero entregues → `null`; inferidas **fora** de `delivered` e das taxas e listadas à parte; correlação fraca fora de `replied`; numerador ≤ denominador em toda etapa (teste de propriedade); manual prevalece; selo "Simulação" |
| Migrações | Índices (#4 parcial). **M3b**, bloqueado por D9: `price_tables`, `currency`, `cost_amount` |
| Rollback | Rota e aba novas; remover não afeta o resto |
| Esforço | **26–34 h** + M3b **12–16 h** |

### M4 — API de dados e camada de leitura (MVP-08, D5, D20)

| Item | Conteúdo |
|---|---|
| Objetivo | Leitura de conversas sem CSV, sem escrita, e uma **camada de leitura única** reutilizada pelo painel |
| Arquivos | `backend/app/services/read_models.py` (cursor, mascaramento por papel/escopo, nível de correlação, audit), `backend/app/api/routes/data.py`, `backend/app/api/routes/api_tokens.py`, `backend/app/core/security.py`, `backend/app/api/deps.py` |
| Migrações | #3 `api_tokens` |
| Testes | Escopos; 401/403; só GET; cursor estável; telefone mascarado sem `read:phones`; audit; 10 mil mensagens sem duplicar nem pular; `read:raw_events` separado |
| Rollback | `DATA_API_ENABLED=false`; revogar tokens |
| Esforço | **18–24 h** |

### M5 — Excel Bodytech + correções do assistente (MVP-01, MVP-11, B1, B2, B3, B5, B7, D2b, D20)

| Item | Conteúdo |
|---|---|
| Objetivo | Importar o `.xlsx` de 20 colunas e exportar no mesmo modelo, com consentimento e minimização respeitados |
| Arquivos | Como na primeira versão (`openpyxl`, `xlsx_import.py`, `xlsx_export.py`, `lead_profiles.py`, gerador de fixture sintética, `CsvDropzone`, `wizardReducer`/`wizardStorage`, `ValidationPanel`, `CampaignFileStep`) |
| Regras | D2b mantida: **nenhum marketing nem envio automático com a base Bodytech**; `Não`/`Não coletada`/vazio bloqueia template de marketing; `Consentimento sorteio` nunca vira opt-in de marketing; CPF/CEP/Sexo/Idade não são lidos; export **operacional** (analyst+, motivo, audit, completo) × **analítico** (minimizado e mascarado) (D20) |
| B5 | `autoComplete="off"` nos campos numéricos do formulário de campanha e texto de origem do valor ("valor salvo no rascunho"), conforme o §5 |
| Testes | Os da primeira versão, mais: export analítico sem nome e com telefone mascarado; export operacional recusado para operator/viewer e sem motivo; audit com sha256 do arquivo; contato suprimido sem link `wa.me` |
| Migrações | #5 |
| Esforço | **44–60 h** |

### M6 — Painel `/campanhas/:id/painel` (MVP-03, B6, D1)

| Item | Conteúdo |
|---|---|
| Depende de | M3 (funil) e **M4** (camada de leitura das respostas); M5 só para o botão Excel (atrás de flag) |
| Testes | Os da primeira versão, mais: "Entregues" mostra só confirmadas, e as inferidas aparecem num rótulo à parte; respostas fracas rotuladas "possivelmente relacionadas"; `viewer` só vê o export analítico |
| Migrações | #6 |
| Rollback | `DASHBOARD_ENABLED=false` |
| Esforço | **28–40 h** |

### M7 — Produção preparada (MVP-09; nada provisionado sem OK)

| Item | Conteúdo |
|---|---|
| Objetivo | Compose de produção ensaiado localmente, mais a **política de retenção executável** (D19) |
| Arquivos | Os da primeira versão (Dockerfiles, `docker-compose.prod.yml`, Caddy, backup criptografado fora da VPS com restauração testada, monitoramento, migração one-shot, runbook), mais `backend/app/workers/retention.py` (eliminação/anonimização por gatilho, parâmetros `RETENTION_*` sem default até a validação) |
| Testes | Os da primeira versão, mais: dado vencido eliminado ou anonimizado; supressão **nunca** eliminada pelo job; bytes brutos expirados somem e o JSONB fica; rotação de backup comprovada |
| Esforço | **36–50 h** |

### M8 — Importador de histórico: preparação e teste (MVP-06, D8, D17) — sem dados reais

| Item | Conteúdo |
|---|---|
| Pré-requisito | Formato do download do Hub confirmado pela 360dialog (pergunta 3); **não inventar o contrato** |
| Escopo | Só código e testes com **arquivo sintético no formato confirmado**. Nenhum download real, nenhum dado da loja |
| Arquivos | `backend/app/services/history_import.py`, `POST /history-imports`, `scripts/import_history.py`, conciliação de opt-out (`/suppression-candidates`, D17), reuso do `parser` e das projeções do M2 com `origin=history` |
| Migrações | #7 (`history_imports`, `suppression_candidates`) |
| Testes | Importar 2× → zero novas na segunda; mensagem já recebida por webhook não duplica; **nenhuma** alteração em `campaign_recipients` (funil intacto, comparado por impressão digital); "SAIR" no histórico → candidato + bloqueio provisório de marketing; descarte sem evidência posterior → recusado; descarte com opt-in posterior → aceito, com audit; "VOLTAR" histórico não reativa; ensaio cronometrado do procedimento completo com arquivo sintético, para caber na janela de 24 h do M9 |
| Aceite | Procedimento documentado e ensaiado; contagens do arquivo = novas + duplicadas declaradas |
| Esforço | **14–20 h** |

### M9 — Onboarding real e recuperação do histórico (MVP-04, MVP-06; somente com autorização expressa)

| Item | Conteúdo |
|---|---|
| Portões | M1, M1b, M2, M7 em produção com backup testado, M8 ensaiado (ou indisponibilidade do histórico aceita por escrito), respostas 1–6 da 360dialog, **autorização expressa** do Victor e da loja, runbook `06` revisado |
| Sequência | Gates 0 → 3 do `06`, com estes passos: webhook do número configurado **imediatamente** após o onboarding; T0 registrado; echo e resposta de teste; **download do histórico pelo Hub dentro da janela confirmada**; importação com o importador do M8; conciliação de todos os opt-outs encontrados (**zero pendentes** antes do primeiro marketing); checkpoint de 24 h |
| Aceite | Definição de pronto, itens 3–5; relatório de importação e de conciliação arquivado |
| Esforço | **12–18 h** + a janela operacional |

## 3. Esforço consolidado

| Marco | Horas | Depende de |
|---|---|---|
| M0 | ✅ concluído | — |
| M1 | 10–16 | M0; pergunta 2 (variante de autenticação), D10 |
| M1b | 6–10 | M0; D21 |
| M2 | 56–72 | M0; D12–D15b |
| M3 + M3b | 26–34 + 12–16 | M2; D9 |
| M4 | 18–24 | M2 |
| M5 | 44–60 | M0; D2b, D7b/c, D20 |
| M6 | 28–40 | **M3 + M4** (M5 opcional) |
| M7 | 36–50 | D4, D19 |
| M8 | 14–20 | M2; formato do Hub |
| M9 | 12–18 | Todos os portões |
| **Total restante** | **262–360 h** | Faixa larga por causa das respostas externas |

## 4. Matriz de testes por marco

| Marco | Unitários | Integração (banco isolado) | E2E mock | Manual / externo |
|---|---|---|---|---|
| M0 ✅ | Guarda `test_db` (29) | Suíte atual inteira (706) no banco temporário | B5 com perfil novo (§5) | B5 no perfil de uso do navegador (Victor) |
| M1 | Perfis × headers; boot | Receptor por perfil; quarentena; bytes + hash; latência | Envelope assinado e não assinado | 1 evento real, após autorização |
| M1b | Bucket agregado (relógio falso); validação | Duas campanhas simultâneas; teto da API | Ritmo exibido na UI | — |
| M2 | Parser (12 + 5 fixtures); `advance()`; resolução de botão (payload, contexto, snapshot, conflito) | Sequências normal e fora de ordem; duplicata 3×; corrida; `unknown`; 131049 (D14); 131026; opt-out por botão; BR; BSUID; echo; template `PAUSED`; quarentena; correlação forte/fraca/conflito; inferida sem `delivered_at` | `--webhooks` com campanha sintética | — |
| M3 | Fórmulas; `null`; numerador ≤ denominador | Bodytech; evento tardio; inferidas fora das taxas | Aba Funil = API | — |
| M4 | Escopos; cursor; máscara | 401/403; só GET; audit; 10 mil mensagens | Token sintético | `curl` sintético |
| M5 | Perfil Bodytech; `safe_cell`; opt-in por coluna | Fixture de 113 linhas; reimportação; minimização; export operacional × analítico | Upload → validação → export | LibreOffice e Excel |
| M6 | Fuso; dias vazios | Endpoints com 0/1/100 mil recipients (< 300 ms) | Playwright desktop e mobile, teclado, sem PII no snapshot | Revisão visual |
| M7 | Regras de retenção | Job de retenção (vencido some, supressão fica) | Compose local: kill do worker, queda do banco, restauração | Ensaio de restore |
| M8 | Parser do arquivo confirmado | Importar 2×; funil intacto; candidatos de opt-out; conciliação | Ensaio cronometrado com arquivo sintético | — |
| M9 | — | — | — | Gates do `06`; arquivo real; conciliação com zero pendentes |

## 5. B5 — reprodução no M0 (E2E mock, sem envios)

**Preflight:** `scripts.e2e_db check`, `api-check` e `worker-check` OK (banco `disparador_e2e_tmp` com marcador, provedor mock, `MOCK_EMIT_WEBHOOKS=false`, API e worker no banco descartável).

**Evidência do caso original:**
- A campanha #3 do E2E tem `budget_cap_usd = 5885.00`.
- O `audit_logs` mostra o valor já no **primeiro POST** (`campaign.create`, 05/11 16:42:47), sem nenhum `campaign.update` posterior mexendo no teto.
- **Isso descarta a hipótese (b), retomada de rascunho, para esse caso.** O valor estava no campo no momento da criação.
- `5885` não aparece em nenhuma outra campanha: nas atuais do E2E, no backup do E2E anterior (956, 958, 1250, 456, 15000) nem no banco de desenvolvimento (1, 10000).

**Reprodução automatizada (Playwright, perfil de navegador novo, só a etapa 1):**

| Cenário | Resultado |
|---|---|
| A — abrir Nova campanha | Campo vazio antes e depois do foco. O campo é `<input type="text" inputMode="decimal" name="budgetCapUsd">` **sem `autocomplete`** |
| B — rascunho sintético `B5-sintetico-B` (#5) com `123,45` → recarregar → "Retomar campanha" | O campo volta com `123,45`, igual ao rascunho. Uma única escrita: o POST de criação |

**Conclusão:**
- O aplicativo não injeta valor no campo: com perfil limpo, ele abre vazio, e a retomada devolve só o valor do próprio rascunho.
- A causa mais provável é o **preenchimento do navegador** no perfil de uso. O Chrome sugere valores já usados em campos com o mesmo `name` e pode completar o formulário junto com outro campo. Também é possível que o valor tenha sido digitado sem perceber.
- Confirmar exige o perfil de uso do Victor: abrir Nova campanha, clicar no campo de teto e ver se o Chrome sugere `5885`.
- A correção (`autoComplete="off"` e o texto de origem do valor) fica no M5 e não foi aplicada, porque o M0 não autoriza mudança no produto.

**Efeito nos dados:**
- Criados no `disparador_e2e_tmp`: a campanha #5 (`draft`, sintética, sem destinatários) e 3 linhas de `audit_logs` (2 `auth.login` e 1 `campaign.create`).
- Campanhas 1–4 sem alteração. Nenhum envio, nenhum upload ao servidor.
- A #5 fica como `draft` (decisão do Victor: preservar, sem cancelar nem apagar).

**Segundo login (investigado no M1):** o `auth.login` das 23:46:35Z é um `POST /auth/token` sem preflight CORS e sem `/auth/me` em seguida (log de acesso da API do E2E). É o `scripts.e2e_db api-check` da guarda, que faz login com o admin descartável para provar que a API usa o banco do E2E. O das 23:46:57Z vem com `OPTIONS` e `/auth/me`: o navegador do Playwright. O mesmo par aparece na subida do E2E (19:07:38Z guarda, 19:10:46Z navegador). Nenhum acesso inesperado.

**Estado do B5:** causa provável (preenchimento do navegador), **não confirmada**. A correção no frontend não foi aplicada.

## 6. Riscos e mitigação

| Risco | Prob. | Impacto | Mitigação | Marco |
|---|---|---|---|---|
| A 360dialog não assina webhooks de cliente direto | Alta | Bloqueia a produção | D10 (b), sem afrouxar | M1 |
| Ritmo agregado do número acima de 20 msg/s em coexistência | Média (config ou campanhas simultâneas) | Erros 130429, qualidade do número | Bucket por número + boot fail-closed (D21) | M1b |
| Corrida sender × webhook | Média | Status errado | `advance()` único, `FOR UPDATE` | M2 |
| Resposta atribuída à campanha errada | Média | Funil e desfecho falsos | Correlação forte obrigatória; fraca fora do funil; conflito → revisão (D13/D15) | M2/M3 |
| Botão interpretado com o mapeamento errado | Média | Desfecho errado | Mapeamento congelado por template/fingerprint/versão (D13) | M2 |
| Evento malformado trava o laço | Média | Funil atrasado | SAVEPOINT por envelope, quarentena, alerta | M2 |
| Opt-out antigo do histórico ignorado | Média | LGPD e política da Meta | Candidato + bloqueio provisório + zero pendentes antes do marketing (D17) | M8/M9 |
| Perda da janela de 24 h do histórico | Média | Sem histórico | Importador ensaiado e cronometrado no M8; responsável presente no M9 | M8/M9 |
| Exportação completa vazando dados | Média | LGPD | Operacional × analítica, motivo e audit (D20) | M5 |
| Retenção sem finalidade | Alta | LGPD | Política por gatilho, validada pelo controlador, com job testado (D19) | M7 |
| Base Bodytech usada para marketing | Média | Política e LGPD | D2/D2b, validação inalterada | M5 |
| Moeda errada | Média | Decisão errada | D9 + `price_tables` | M3b |
| Estimativas abaixo do real | Média | Prazo | Marcos independentes; caminho do painel explícito (128–170 h) | — |

## 7. Pontos que dependem da 360dialog

| # | Pergunta (`360dialog-capacidades.md` §6) | Bloqueia |
|---|---|---|
| 1 | Conta é cliente direto, Regular, sem parceiro? | M1, M8, M9 |
| 2 | `x-360dialog-signature` para cliente direto? Segredo? Alternativa? | Variante do M1 (os bytes brutos não dependem dela), M9 |
| 3 | Histórico: suporte prévio? Prazo, período, mídia, **formato do arquivo**, repetição do download | **M8** (formato) e **M9** (procedimento real) |
| 4 | `smb_app_state_sync` e echoes no webhook do número; eventos entre o onboarding e o cadastro do webhook | M2 (fixtures finais), M9 |
| 5 | Moeda da WAAC e caminho para BRL | M3b |
| 6 | O Inbox recebe echoes e histórico? Exporta tudo? | D18 |
| 7 (nova) | O limite de 20 msg/s em coexistência vale por número e é aplicado pela 360dialog também? Há um limite próprio deles abaixo disso? | Valor final do M1b |

## 8. Custos e infraestrutura (D4; nenhuma compra)

Sem mudanças em relação à primeira versão. Preços oficiais conferidos em 05/11/2026:
- **Magalu SE1** BV 2/4/40: R$ 102,99 por 730 h, com impostos.
- **Akamai SP** `g6-standard-2`: US$ 33,60/mês + backup US$ 7,00.
- **Vultr SP** `vc2-2c-4gb`: US$ 30/mês.

| Provedor | Plano | Preço oficial | Fonte | Lacunas | Mensal indicativo (R$ 5,30/US$) |
|---|---|---|---|---|---|
| Magalu Cloud SE1 | BV 2 vCPU / 4 GB / 40 GB | **R$ 102,99 por 730 h, impostos incluídos**; Object Storage R$ 0,10/GiB/mês; saída R$ 0,10/GiB | https://docs.magalu.cloud/docs/finops/bss/price/price-list | IP público, snapshot, SLA | **~R$ 105–110** |
| Akamai/Linode SP (`br-gru`) | `g6-standard-2`: 2 vCPU / 4 GB / 80 GB / 4 TB | **US$ 33,60/mês**; backup **US$ 7,00/mês** | `https://api.linode.com/v4/linode/types` | Impostos/IOF, câmbio | ~US$ 40,60 ≈ **R$ 215** + IOF |
| Vultr SP (`sao`) | `vc2-2c-4gb`: 2 vCPU / 4 GB / 80 GB / 3 TB | **US$ 30/mês** (global US$ 20) | `https://api.vultr.com/v2/plans` | Backup, impostos/IOF, câmbio | ~US$ 30 ≈ **R$ 159** + backup + IOF |

**Recomendação:**
1. Magalu SE1, se o checkout confirmar o preço do IP e do snapshot.
2. Vultr SP.
3. Akamai SP.

O backup externo fica em outro provedor. Fora da VPS: 360dialog Regular US$ 59/mês, e as mensagens Meta na moeda da WAAC (D9). Pela D19, o armazenamento não é fator de custo relevante no MVP.

## 9. Autoavaliação do plano revisado (0–10)

| Eixo | Nota | Justificativa |
|---|---|---|
| Cobertura dos MVP | 9 | MVP-01 a 11 mapeados. O throughput em coexistência, que faltava, entrou como M1b. MVP-04 e 06 seguem com portões externos. A recuperação real do histórico agora está explicitamente no M9 |
| Risco controlado | 9,5 | Opt-out histórico em fluxo seguro em vez de só relatório; inferido separado do confirmado; resposta sem correlação fora do funil; bytes brutos independentes de HMAC; exportação completa só com motivo e audit; M0 já provou as guardas em execução |
| Clareza dos passos | 9 | Caminho crítico com horas, dependência M6 → M4 explícita, M8 sem dado real, perguntas pendentes isoladas (D15b, pergunta 7) |

## 10. Próximo passo

- **Aguardar a revisão do M3 e a autorização separada para M4–M9.** M0, M1, M2, M1b, M1b.1 e M3 executados (M3b bloqueado pela D9).
- Sugestão de ordem: **M3** (funil real sobre as projeções do M2, com `GET /system/status`, os alertas do processador e o alerta de
  130429 do M1b) e o marco da D22.3 (escopo do 131050) antes do primeiro envio de utility.
- As perguntas à 360dialog (§7, agora 7 perguntas) são enviadas pelo Victor.
