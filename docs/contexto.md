# Pulso — Contexto para o MVP de disparos reais

Auditoria de inspeção em **31/10/2026**, sobre `main` em `e09d476`, atualizada na R2 (marco M1). Este documento
descreve o estado real e propõe um caminho. **Salvo a R1 (concluída, seção K), a C0, a R2 até o marco M1 (seção K) e o
adiamento de F03.5-B e F03.5-C (seção G.2), nada aqui foi aprovado nem implementado.** O plano `docs/PROMPTS_CLAUDE_CODE_v1.2.md` e seu PDF não foram alterados
e ainda indicam F03.5-B como próxima tarefa; a ordem do MVP aprovada pelo Victor é a da seção G, e os demais itens da
seção H seguem em aberto.

**Como ler a evidência.** O código prevalece sobre a documentação. Quatro níveis não se confundem: o que a
documentação promete, o que o código implementa, o que os testes verificam e o que foi validado no provedor real.
**Neste último nível não há nenhuma evidência:** nenhuma mensagem saiu por Meta ou 360dialog em validação registrada.

**Limites desta auditoria.**
- Sem chamadas externas: comportamento da 360dialog e da Meta que não esteja no código ou nos documentos do repositório
  aparece como "Não verificado", mesmo quando há conhecimento geral sobre o tema.
- `pytest` de integração **não foi reexecutado**: o `conftest.py` recria o schema e roda `alembic upgrade head` no banco
  de teste, e migrations estavam vedadas. A coleta (`pytest --collect-only`) confirmou 929 testes. Os números 929/688
  são da execução do fechamento da F03.5-A nesta mesma data; depois dela só mudaram arquivos de `docs/`.
- `backend/.env` foi consultado só para saber se cada chave está preenchida, sem exibir valores.

---

## A. Visão do produto

**Objetivo.** Disparar campanhas de WhatsApp em massa, personalizadas por contato, pela API oficial, com controle de
consentimento, limite, custo e duplicidade.

**Usuário principal.** Analista de campanhas da operação Pulso/Cluster. Papéis existentes: `admin`, `analyst` (cria e
inicia campanhas) e `operator` (só lê campanhas e registra opt-out).

**Problema resolvido.** Hoje o envio depende de automação via WhatsApp Web, que trava. O volume combinado no PRD é de
até 200 mensagens por dia (5 a 10 mil por mês) para uma base de cerca de 4 mil clientes da loja Cluster. O gargalo não é
vazão: é template aprovado, opt-in, qualidade do número e limites da Meta.

**Definição objetiva de MVP.** O cliente, sozinho pela interface e em produção, consegue:

1. criar uma campanha, importar e validar contatos;
2. escolher template aprovado, personalizar e revisar destinatários e custo;
3. agendar ou iniciar, com limites, consentimento e supressões respeitados antes de cada envio;
4. acompanhar o processamento e saber se a mensagem foi entregue ou falhou;
5. pausar, retomar, cancelar e parar tudo em emergência;
6. ter descadastros aplicados automaticamente, sem depender de alguém ler a conversa.

**Fora do MVP (Fase 2 pela nova direção).** Funil comercial completo, atribuição de venda, scoring, classificação,
inbox própria e agentes de IA, além de ecos e histórico da coexistência. Atenção: o `CLAUDE.md` e o plano ainda colocam
funil e inbox na Fase 1. Essa diferença está na decisão H1.

---

## B. Estado atual

| Item | Valor |
|---|---|
| Data da auditoria | 31/10/2026 |
| Branch e HEAD | `main`, `e09d476`; 8 commits à frente de `origin/main`, sem push |
| Última fase concluída | C0 (`34d124e`, cota do sandbox); antes dela, R1 (`2005ee0`, recuperação de envios interrompidos) |
| Fase em andamento | **R2 em M1:** implementada e testada localmente, aguardando revisão. **Não encerrada** (seção K) |
| Próxima tarefa do roadmap do MVP | **S1**, depois do aceite do M1 e com autorização por chamada. No plano v1.2, sem alteração, ainda consta F03.5-B |
| Testes | backend 1.233 (pytest), frontend 688 (vitest), **E2E automatizado: nenhum** |
| Migrations | 6, head `f2c9b6d1e5a3` |
| `.env` local | `APP_ENV=development`, `WA_PROVIDER=mock`, `D360_API_KEY` e todas as `META_*` vazias |

**Backend implementado.** Autenticação JWT com papéis e limite de login; usuários; templates (sincronização, análise,
preview); contatos (importação, normalização BR, opt-in, opt-out manual, supressão); campanhas (estados, upload, versões
D27/D28, idempotência D38, estimativa, start com travas, pause, resume, cancel, auditoria); worker com agendador, envio,
porta final antes de cada POST, retry, recuperação de `sending` e heartbeat.

**Frontend implementado.** Login; lista e detalhe de campanhas com progresso; assistente de 3 telas; destinatários e
falhas com exportação; templates; contatos e supressões.

**Integrações implementadas.** `MockProvider` completo. `D360Provider` e `MetaCloudProvider` implementados e testados
**só com HTTP simulado (respx)**.

**Não iniciado.**
- Processamento de webhook: o receptor grava (R2, M1), mas nada lê os eventos; `Worker._events` é placeholder
  (`backend/app/workers/run.py:77`). Fixtures atuais são sintéticas.
- Funil, inbox, `/system/status`, tela de Configurações.
- Dockerfile, compose de produção, proxy com TLS, backup, CI: só existe `docker-compose.yml` de desenvolvimento.
- Playwright: sem dependência, sem configuração e sem specs.

### B.1 Pendências conhecidas, verificadas no código

| Pendência | Situação | Evidência |
|---|---|---|
| Linhas que expiram em `sending` antes do POST | **Corrigida na R1.** Ver detalhe abaixo e seção K | `Sender.claim` cria reserva sem `locked_at`; `Sender._gate` autoriza; `Scheduler.recover_stale` separa os dois casos |
| Consentimento em `/contacts/import` | **Aberta.** Sem `keep_consent_of`: "sim" concede opt-in até a número suprimido | `api/routes/contacts.py:95`, `services/contacts.py:58` |
| Remoção de supressão | **Parcial.** Só admin e auditada, mas não muda o opt-in. Contato ainda `opted_in` fica elegível na hora. 131026 e 131050 usam `add_suppression`, sem `opt_out`, então esses contatos seguem `opted_in` | `contacts.py:276`, `sender.py:640` |
| Opt-out manual ao trocar botões | **Aberta** em `button_outcomes`. Regra de supressão independente ainda não existe no backend: `isOptOutButton` só está no frontend | `templateMapping.ts:176`, `suggestions.ts:60` |
| Reconciliação de `unknown` | **Aberta.** Não há processador. O texto da tela promete reconciliação que hoje não acontece | `scheduler.py:19`, `services/error_texts.py:27` |
| Scripts de envio manual | **Aberta.** `send_test.py` chama o provedor direto, sem consentimento, supressão, limite ou registro, e sem bloqueio em produção | `scripts/send_test.py:139` |
| Configurações fora de `config_version` | **Aberta.** Mudança no `.env` altera ritmo, janela, limite e preço de campanha já revisada | `schemas/campaigns.py:25` |
| Diferenças mock × 360dialog | **Aberta.** Ver seção J | `providers/mock.py`, `providers/d360.py` |
| Infraestrutura e deploy | **Aberta.** Nada de produção existe | `git ls-files` só traz `docker-compose.yml` |
| Testes no provedor real | **Não executados** | A8 do plano; chaves vazias no `.env` local |

**Detalhe do falso `unknown` (situação da auditoria, antes da R1; a correção está na seção K).** O lote inteiro (até 20 linhas) fica em `sending` antes do POST. Se o processo morre por
SIGKILL, falta de memória ou queda de banco, as linhas que nunca foram postadas viram `unknown` em 10 minutos. O mesmo
ocorre com ritmo abaixo de cerca de 0,03 msg/s. Consequências: a mensagem nunca sai, conta no limite de 24 h, no orçamento
e no frequency cap, e **nenhum webhook virá para reconciliá-la**. O teste
`test_row_given_up_as_unknown_is_never_posted` (`tests/integration/test_worker.py:773`) fixava esse comportamento. A R1
mudou a expectativa dele, com aprovação e sem removê-lo, e o renomeou para
`test_slow_post_expires_only_the_reservations_and_each_row_goes_out_once`.

---

## C. Matriz de capacidades

Estados: **Confirmado no código e testes** · **Implementado, não validado de ponta a ponta** · **Validado somente em
mock** · **Parcial** · **Ausente** · **Dependência externa** · **Não verificado**.

| Capacidade | Backend | Frontend | Integração | Evidência | Estado | Lacuna |
|---|---|---|---|---|---|---|
| Login e papéis | JWT, 5 tentativas/min | Login, guardas | — | `test_auth`, `routes.test` | Confirmado no código e testes | Token em `localStorage` |
| Gestão de usuários | CRUD admin | Sem tela | — | `test_users` | Parcial | Sem Swagger em produção, só `make admin` ou `curl` |
| Normalização BR e duplicidade | Variantes do 9º dígito | Relatório | — | `test_phone`, `test_campaigns` | Confirmado no código e testes | — |
| Importação de contatos | CSV | Diálogo | — | `test_contacts`, `ImportContactsDialog.test` | Confirmado no código e testes | Política de consentimento (B.1) |
| Opt-in e prova de consentimento | Status, origem e data | Coluna e amostra | — | `services/contacts.py` | Parcial | Sem base legal registrada (RNF-05); base real não verificada |
| Supressão manual | Global, variantes BR | Aba Supressões | — | `test_contacts`, `ContactsPage.test` | Confirmado no código e testes | B.1 |
| Opt-out automático | **Inexistente** | — | Exige webhook | Sem processador | Ausente | Palavra-chave e botão |
| Frequency cap | Upload, reivindicação e porta | Relatório | — | `test_worker` | Validado somente em mock | Falso `unknown` corrigido na R1 |
| Templates: sincronização | Tudo ou nada | Tela e botão | 360 real sem paginação; não testado | `test_templates`, `test_d360:288` | Validado somente em mock | Paginação real não verificada; sem sincronização periódica |
| Templates: variáveis, mídia, botões | Lista positiva do que é enviável | Mapeamento | Payload real não validado | `test_template_payload_contract` | Validado somente em mock | URL dinâmica, carrossel e Flow não suportados |
| Criação de campanha | D38 | Tela 1 | — | `test_campaign_idempotency` | Confirmado no código e testes | — |
| Upload e validação | `replace`, versões | Telas 1 e 2 | — | `test_campaigns`, testes do assistente | Confirmado no código e testes | — |
| Personalização e preview | Por linha | Tela 3 | Render real não comparado | `test_templates`, 32 a 122 verificações manuais | Validado somente em mock | Conferir com template real |
| Estimativa de custo | Tabela do `.env` | `CostSummary` | Preço real não conferido | `test_pricing` | Validado somente em mock | Custo real não é gravado |
| Agendamento único | `scheduled_at` | `ScheduleField` | Worker real | `test_worker:881`, F03.4-B5 | Implementado, não validado de ponta a ponta | Assistente + worker nunca rodaram juntos |
| Start | Travas D27/D28 | `StartDialog` | — | `test_campaigns` | Confirmado no código e testes | Aviso existe só para mock |
| Reivindicação e concorrência | SKIP LOCKED + advisory lock | — | — | `test_two_concurrent_workers_never_send_twice` | Confirmado no código e testes | Um único worker no MVP |
| Ritmo, janela, limite 24 h | Por linha | Parcial | Limite real é manual | `test_worker` | Validado somente em mock | Motivo da espera não aparece |
| Orçamento | Efetivo por estimativa | Campo e aviso | — | `test_worker:1104+` | Validado somente em mock | Sem aumento após pausa |
| Retry e erros síncronos | Tabela + backoff | Aba Falhas | Códigos reais não vistos | `test_worker`, `test_errors` | Validado somente em mock | Sem disjuntor para falha em massa |
| Erros assíncronos (131049, 131026, 131050 em status) | **Inexistente** | — | Exige webhook | `grep` sem processador | Ausente | Ver E |
| Pausa, retomada, cancelamento | Porta serializada | Botões | Worker | `test_worker:438,713`, F04 no navegador | Validado somente em mock | Cancelamento integrado pendente (E2-VAL) |
| Recuperação após queda | Reserva volta à fila; POST autorizado vira `unknown` e nunca reenvia | Rótulo | — | `test_worker`, seção "recuperação de envios interrompidos (R1)" | Validado somente em mock | `unknown` só se resolve com P0-3 |
| Entrega, leitura, falha pós-aceite | Colunas existem, nada grava | Sem exibição | Exige webhook | `run.py:77` | Ausente | Tudo fica `sent` para sempre |
| Respostas recebidas | Tabelas existem | — | Exige webhook | Sem processador | Ausente | — |
| Monitoramento | Heartbeat e alertas gravados, **sem leitura** | Só `/health` | — | `workers/status.py` | Parcial | Operador não vê worker parado nem alertas |
| Parada de emergência global | Inexistente | — | — | Sem flag | Ausente | Só pausa por campanha ou parar worker |
| Provedor 360dialog produção | Implementado | — | Nunca chamado | `test_d360` (respx) | Implementado, não validado de ponta a ponta | Ver seção de integração abaixo |
| Provedor 360dialog sandbox | Implementado | Selo SANDBOX | Nunca chamado | `test_d360` | Implementado, não validado de ponta a ponta | Chave vazia |
| Marketing Messages e fallback | STRICT, lista vazia | Nota de custo | Nunca chamado | `test_d360:166+` | Implementado, não validado de ponta a ponta | Elegibilidade e códigos desconhecidos |
| Coexistência | Nada específico; enums preparados | — | Onboarding manual | `models/enums.py:126` | Dependência externa | Elegibilidade do número não confirmada |
| Automação recorrente, sequências, gatilhos | Inexistentes | — | — | `grep` sem ocorrência | Ausente | Ver D.4 |
| Deploy e backup | Inexistentes | — | — | `git ls-files` | Ausente | Tudo |

### C.1 Ações do operador: o que cada uma realmente faz

Colunas: **Visual** (só tela), **API** (chama API real), **Persiste**, **Worker** (efeito executado), **Tela** (resultado
aparece). `n/a` = não se aplica. Tudo isto vale **somente com provedor mock**.

| Ação | Visual | API | Persiste | Worker | Tela |
|---|---|---|---|---|---|
| Login, logout | não | sim | sim, auditado | n/a | sim |
| Criar campanha | não | sim | sim | n/a | sim |
| Ler CSV e mapear colunas | sim, no navegador | ao validar | ao validar | n/a | sim |
| Escolher template e variáveis | não | sim | ao validar | usados no envio | sim |
| Conferir consentimento | não | sim | sim, pode gravar opt-in | porta reconfere | sim |
| Validar e relatório de exclusão | não | sim | sim | n/a | sim, com CSV |
| Preview por destinatário | não | sim | n/a | n/a | sim |
| Estimativa | não | sim | gravada no start | orçamento na porta | sim |
| Agendar | não | sim | sim | agendador liga | sim |
| Iniciar | não | sim | sim | **provado em pytest; pelo assistente, nunca com worker** | sim |
| Acompanhar progresso | não | polling | n/a | contadores | sim, até "aceita" |
| Pausar | não | sim | sim | sim, na porta | sim |
| Retomar | não | sim | sim | sim | sim |
| Cancelar | não | sim | sim | sim | sim; integrado pendente |
| Exportar destinatários | não | sim | n/a | n/a | sim |
| Listar contatos, importar | não | sim | sim | n/a | sim |
| Marcar opt-out | não | sim | sim | porta bloqueia | sim |
| Adicionar e remover supressão | não | sim | sim | porta bloqueia | sim |
| Reativar contato | **sem tela** | só API | sim | n/a | não |
| Listar, sincronizar, ver template | não | sim | sim | fingerprint na porta | sim |
| Aba Funil | **sim, placeholder** | não | não | não | "Disponível após o webhook" |
| Inbox | **sim, menu desabilitado** | não | não | não | não |
| Configurações | **sim, menu desabilitado** | não | não | não | não |

### C.2 Integração real com a 360dialog

| Dependência | Tipo | Situação |
|---|---|---|
| Conta e plano Regular | Manual | Não verificado |
| Coexistência | Manual + 360dialog | Não verificado. PRD pede Business App ≥ 2.24.17 e tempo de uso; risco 1 prevê número novo se inelegível |
| Dono do portfólio Meta, verificação do negócio | Manual do cliente | Pendente desde o PRD (premissa 4) |
| WABA e Phone Number ID | Manual | A 360dialog usa só `D360-API-KEY`; o código não precisa do ID |
| Chave de API | Configuração | Vazia. Aparece uma vez; gerar outra revoga a anterior |
| `D360_BASE_URL`, `D360_MESSAGES_PATH` | Configuração | **Sem validação cruzada.** Padrão é sandbox. Base de produção com path padrão vira URL errada, e o erro é tratado linha a linha |
| Webhook obrigatório em produção | Código | Validado no boot desde a R2: com `d360`, host exato, Basic forte e, em `waba-v2`, segredo de assinatura. O restante da P0-6 segue na R4 |
| Templates aprovados | Manual do cliente | Só existem os 3 do mock e os 3 do sandbox |
| Limite real de mensagens | Configuração | `MESSAGING_LIMIT_24H` é manual; PRD diz 250 iniciais. Não há leitura do limite real |
| Preços e saldo | Manual + configuração | Tabela no `.env` não conferida; saldo pré-pago |
| Termos da Marketing Messages | Manual | Não verificado. Conta sem MM falharia por código desconhecido, com lista de fallback vazia |
| Endpoint de envio | Código | `/messages` e `/marketing_messages` só em respx |
| Webhook e autenticação | Código + configuração | Receptor e `register_webhook.py` existem (R2, M1), só com testes locais. **Nenhum cadastro foi feito.** Basic e assinatura seguem não comprovados com a 360dialog |
| Domínio HTTPS | Infraestrutura | Ausente. `ngrok` só para desenvolvimento e `NGROK_AUTHTOKEN` vazio |
| Logs e monitoramento | Infraestrutura + código | Logs estruturados e mascarados existem; agregação e alertas, não |
| Teste controlado | Código + procedimento | `golive_check.py` e roteiro não existem |
| Parada de emergência | Código + procedimento | Ausente; ver P0-7 |

**Não verificado sem consultar o provedor:** formato exato dos webhooks reais; se `biz_opaque_callback_data` volta em
envios por `/marketing_messages`; se `/v1/configs/webhook` cobre os eventos de coexistência; se `/v1/configs/templates`
pagina; quais erros chegam na resposta do POST e quais só por webhook; `message_status` diferente de `accepted`, que o
código ignora (`providers/base.py:58`).

---

## D. Arquitetura atual

### D.1 Componentes

```
Navegador (React) ──HTTP──> API FastAPI ──> PostgreSQL 16 <── Worker (processo único)
                                  │                               │
                                  └── /templates/sync             └── send_template
                                             └──── app/providers ─────┘
                                                        │
                                       mock | meta | d360 ──> Cloud API

360dialog ──webhook──> receptor (grava; sem processador)
```

### D.2 Fluxo da campanha

`draft` → upload valida e grava `skipped` ou `draft` → revisão com versões → `start` confere versões, templates e teto,
e coloca linhas em `queued` → `scheduled` ou `running` → worker envia → `completed` quando não restam
`queued`, `sending` ou `deferred`. `paused` e `cancelled` em qualquer ponto permitido. **O `sent` significa aceito pela
API**, e hoje esse é o último estado que uma linha aceita alcança.

### D.3 Fila, worker, provedor e banco

- **Fila:** `campaign_recipients`, unicidade por campanha e contato, `FOR UPDATE SKIP LOCKED` sob advisory lock.
- **Laços:** agendador 5 s, envio `WORKER_POLL_SECONDS`, eventos 30 s (placeholder), heartbeat 15 s.
- **Porta final**, antes de cada POST: status, janela, provedor, supressão, opt-in, template, frequência e orçamento.
- **Nunca reenvia** resultado incerto: timeout após o POST, 5xx de gateway e 2xx sem wamid viram `unknown`.
- **Provedor:** interface única; payload único; erro classificado em `ErrorKind`.
- **Banco:** 12 tabelas, timestamptz, enums como VARCHAR + CHECK. `webhook_events`, `messages`, `conversations` e `outcomes`
  já existem; os três últimos só recebem dados de saída hoje.
- **Dependências operacionais:** Postgres, um processo de API, um processo de worker, `.env`. Reinício de worker por
  SIGTERM devolve o lote à fila; queda abrupta deixa reservas, devolvidas à fila pelo agendador após
  `STALE_SENDING_MINUTES` (R1).

### D.4 "Automação": o que existe

| Conceito | Situação |
|---|---|
| Campanha agendada uma vez | **Existe:** `scheduled_at` único, cumprido pelo agendador |
| Janela de envio diária | Existe, mas é restrição de horário, não automação |
| Retentativa automática | Existe para falhas técnicas; não é mensagem nova ao cliente |
| Disparo recorrente | **Ausente.** Sem modelo, sem rota |
| Sequência de mensagens | **Ausente.** A unicidade por campanha e contato impede duas mensagens na mesma campanha |
| Automação por evento | **Ausente.** Depende de eventos processados |

### D.5 Primeiros princípios: cadeia de dependências

| Pergunta | O que precisa existir | Situação |
|---|---|---|
| A. Criar campanha | Identidade do operador, entidade com estados, criação idempotente | Pronto |
| B. Virar mensagens válidas | Contato normalizado, consentimento, template aprovado, parâmetros válidos, preview, versões da lista | Pronto em mock; falta template real |
| C. Worker enviar | Fila, reivindicação, porta, ritmo, janela, limite, resultado em três estados | Pronto em mock; falso `unknown` corrigido na R1 |
| D. Conectar à 360dialog | Conta, número, chave, configuração validada, endpoint provado, template real | Código pronto, nunca provado |
| E. Seguro, controlável, observável | Parada, visão de saúde, alertas, disjuntor, backup, ambiente de produção | Quase tudo ausente |
| F. Webhook mínimo | Receber, autenticar, gravar bruto, atualizar status, aplicar falha assíncrona, reconciliar `unknown`, opt-out | Ausente |
| G. Pode esperar | Funil, atribuição, inbox, scoring, IA, ecos | Decidido abaixo |
| H. Automação | Só agendamento único existe | D.4 |

```
Conta/número/templates (externo) ───────────────────────────────┐
Falso unknown ─> Webhook recebe ─> Eventos processados ─┐       │
Infra com HTTPS ────────┘                               ├─> Smoke de segurança
Consentimento e config. de produção ────────────────────┤       │
Parada + saúde visível ─────────────────────────────────┘       v
                                       Sandbox 360dialog ─> 1 interno ─> piloto 50 ─> E2E completo ─> liberação
```

---

## E. Bloqueadores para o MVP

Em ordem de prioridade, para o primeiro disparo real seguro:

1. **Sem descadastro automático.** Regra do `CLAUDE.md`, RF-12 Must e US-08. Sem processador, "Parar promoções" e SAIR
   não têm efeito.
2. **Falhas pós-aceite invisíveis.** Pelo Apêndice 13.2, o `failed` vem por webhook. Número inválido segue sem supressão,
   131049 segue sem reagendamento e a tela só mostra "aceita".
3. **`unknown` sem saída.** Falsos e verdadeiros se misturam, e nenhum é resolvido.
4. **Sem ambiente de produção.** Sem deploy, HTTPS ou backup, e o webhook exige URL estável.
5. **Provedor real nunca exercitado.** Nem o sandbox gratuito foi usado.
6. **Sem parada global nem visão de saúde.** O operador não sabe se o worker morreu nem vê alertas gravados.
7. **Configuração de produção sem proteção.** Base sandbox por padrão, URL incoerente, webhook opcional, script de envio
   sem porta.
8. **Consentimento.** Importação pode conceder opt-in a número suprimido, e a prova de consentimento da base real não
   foi confirmada.
9. **Dependências externas.** Conta, número, templates, saldo e contrato de dados.

### E.1 Decisão arquitetural: webhook mínimo

**Alternativa A — sem webhook próprio.**
- **Funcionaria:** criar, validar, enviar, limitar e pausar; ver aceite e erros síncronos.
- **Não seria observável:** entrega, leitura, falha pós-aceite, custo real, status de template.
- **Status e respostas:** aceite vira o estado final; respostas ficam só no app, com coexistência. Sem coexistência, a
  API fica sem destino para elas.
- **Descadastro:** alguém lê o app e registra à mão em `/contatos`. Clique em "Parar promoções" depende de atenção humana.
- **Riscos:** viola regra inviolável, e o tempo entre pedido e supressão fica indefinido. Campanha seguinte pode atingir
  quem pediu para sair, com efeito direto na qualidade do número no risco 2 do PRD. `unknown` nunca se resolve. O evento
  não recebido não pode ser recuperado por este sistema, e a Fase 2 perde o histórico, contra o princípio P4 do PRD.
- **Conclusão:** impede o piloto com clientes reais. Serve, no máximo, para testes com números internos.

**Alternativa B — webhook mínimo (recomendada).** Menor solução segura:

| Entra | Fica para depois |
|---|---|
| `POST /webhooks/whatsapp` autenticado, 200 rápido só após commit | Funil comercial |
| `webhook_events` com idempotência por `body_sha256`, **guardando todos os campos, inclusive ecos** | Atribuição, `outcomes`, `replied_at` |
| Laço do worker com `FOR UPDATE SKIP LOCKED`, tentativas e erro por evento | Scoring e classificação |
| Status monotônico, por wamid e, se ausente, por `r:<id>` | Inbox, janela de 24 h |
| Falha assíncrona: reação pelo `ErrorKind` | `messages` de entrada completas |
| Reconciliação de `unknown` com `sent_at` e `last_marketing_sent_at` | Ecos e histórico |
| Opt-out por palavra exata e por botão, independente de `button_outcomes`, com variantes BR | VOLTAR, IA |
| `last_webhook_at` para a visão de saúde | Análises |

**Por que é seguro adiar o resto:** o conteúdo JSON do evento fica guardado. Os bytes originais não (seção K). Funil e conversas podem ser derivados depois
reprocessando `webhook_events`, desde que a purga de 90 dias do Q02 não apague esses dados antes (decisão H12).

---

## F. Backlog reclassificado

O identificador existente é mantido. `P0-n` é rótulo proposto nesta auditoria e não altera o plano histórico.

### P0 — Obrigatório antes do primeiro envio real

| ID | Descrição | Estado | Depende de | Risco de adiar | Evidência | Aceite |
|---|---|---|---|---|---|---|
| P0-1 (F03.4-B1, A) | Separar reivindicada de POST iniciado; linha sem POST volta à fila | **Concluído na R1** (seção K) | — | Mensagem perdida e limites distorcidos | `sender.py:243`, `scheduler.py:47` | Morte com lote reivindicado: linhas sem POST voltam e saem uma vez; linha com POST iniciado segue `unknown` |
| P0-2 (B09 reduzido) | Receptor autenticado, gravação do evento, registro no provedor | **M1:** local; aguarda revisão e S1 | R1 pela ordem do roadmap; URL pública para teste real | Eventos perdidos desde o primeiro envio | Sem rota | Basic inválido 401; mesmo corpo gera 1 linha; banco fora não responde 200; média < 100 ms |
| P0-3 (B10 reduzido) | Status, falha assíncrona, reconciliação | Não iniciado | P0-1, P0-2, H8 | Aceita tratada como entregue | `run.py:77` | Fora de ordem não regride; repetir 3× não muda nada; `unknown` por `r:<id>` vira aceita com timestamps |
| P0-4 (B10 + `ae4d284`) | Opt-out automático por palavra e botão | Não iniciado | P0-3 | Violação da regra de descadastro | `suggestions.ts:60` só no frontend | Evento aplica supressão global; "Parar promoções" marcado como rejeição suprime; wa_id sem 9º dígito casa; próxima porta bloqueia |
| P0-5 (Div. 14) | Política de `/contacts/import` e remoção de supressão | Aberto | H4 | Envio a quem não devia | `contacts.py:95` | Número suprimido nunca ganha opt-in por importação; remoção não reativa sozinha quem pediu para sair |
| P0-6 (F03.4-B1, C) | Validar configuração de produção e travar `send_test` | Parcial: host exato e webhook no boot vieram na R2 | — | Envio real acidental ou URL errada | `config.py:221`, `send_test.py:139` | Boot recusa combinação incoerente e webhook sem Basic em produção; script real exige confirmação explícita |
| P0-7 (B12 + F06, parcial) | `/system/status`, banner e parada global | Parcial | P0-2 | Operação às cegas | `workers/status.py` sem leitura | Worker parado aparece em até 60 s; parada global impede novo POST na porta, com teste |
| P0-8 (Q02 reduzido) | Deploy, HTTPS, segredos, backup testado | Não iniciado | H6 | Sem URL de webhook e sem recuperação | Só compose de dev | Sobe com healthchecks em servidor; restauração comprovada; reinício durante campanha não duplica |
| P0-9 (Q01/Q03 reduzidos) | Smoke de segurança, sandbox 360 e `golive_check` | Não iniciado | P0-1 a P0-8 | Primeiro teste real com cliente | Sem script | Todos os itens de G.3 verdes; envio a número interno confirma endpoint, delivered e webhook |
| P0-10 (Q03, manuais) | Conta, número, chave, templates, saldo, termos, contrato | Não verificado | Cliente e 360dialog | Bloqueio total | PRD e Q03 | Checklist I preenchido |

### P1 — Necessário para o MVP operacional

| ID | Descrição | Estado | Depende de | Risco de adiar | Evidência | Aceite |
|---|---|---|---|---|---|---|
| F03.5-B | E2E e cronometragem | Reordenar | P0 | Regressão visual tardia | Sem Playwright | Caminho feliz verde; limite de login respeitado; RNF-08 medido |
| F03.5-C | Revisão e `aria-valuenow` | Pendente | F03.5-B | Dívida de acessibilidade | A8 | 12 critérios com evidência |
| E2-VAL | Homologação com worker, 300 linhas | Reordenar | F03.5-B | Estados combinados sem prova | Sem spec | Critérios do plano |
| P1-1 | Disjuntor de falha em massa | Novo | P0-3 | Lista inteira falha sem pausa | `sender.py:525` | N falhas consecutivas não mapeadas pausam com motivo |
| P1-2 (B10, item 5) | Status de template por evento e sincronização periódica | Parcial | P0-3 | Template pausado só notado no erro | `run.py` | Evento PAUSED pausa campanhas afetadas |
| P1-3 (B11, parte) | Custo real por `pricing` | Não iniciado | P0-3 | Orçamento só estimado | `cost_usd` nunca gravado | Linha entregue grava custo; tela mostra estimado × real |
| P1-4 (F04.1, A8) | Motivo da espera: janela, limite, dias | Aberto | P0-7 | Campanha parece travada | `CampaignProgress` | Tela informa o motivo real |
| P1-5 | Exibir entregues, lidas e falhas pós-aceite | Não iniciado | P0-3 | Valor do webhook invisível | Só "aceitas" | Contadores conferem com o banco |
| P1-6 | Reprocessar evento com erro | Aberto (A8) | P0-3 | Evento preso | PRD 10.3 | Admin reprocessa e audita |
| P1-7 | Confirmação automática de opt-out | Decidir | H7 | Cliente sem retorno | B10 item 4 | Se aprovada: só com janela aberta |
| P1-8 | Aumentar teto em campanha pausada | Aberto (F03.4-B1) | H9 | Campanha só cancelável | A8 | Alteração auditada e versionada |
| P1-9 | Documentação de operação (`docs/operacao.md`) | Não iniciado | P0-8 | Dependência de uma pessoa | Sem `docs/operacao.md` | Cobre alertas, chaves e parada |

### P2 — Importante, mas adiável

| ID | Descrição | Estado | Depende de | Risco de adiar | Evidência | Aceite |
|---|---|---|---|---|---|---|
| F06 (restante) | Configurações, usuários e provedor em tela | Não iniciado | P0-7 | Admin por linha de comando | Placeholder | Critérios do F06 |
| Q01 (restante) | `e2e-mock` de 500 linhas e CI | Não iniciado | F03.5-B | Regressão só local | Sem `.github` | Relatório verde |
| Q02 (restante) | Purga, headers e menor privilégio | Parcial | H12 | Dívida LGPD | RNF-05 | Critérios do Q02 |
| P2-1 | Reativar contato pela tela | Só API | P0-5 | Uso de `curl` | Sem hook | Fluxo admin auditado |
| P2-2 | Vários workers, ritmo distribuído | Limitação | — | Só importa com volume | `rate.py` | Não necessário a 200/dia |
| P2-3 | XLSX, view SQL, PDF, lint de template | A8 | — | CSV atende | A8 | Decisão de escopo |
| P2-4 | Sessão fora do `localStorage` | Novo | — | Exposição em caso de XSS | `tokenStore.ts` | Revisão de segurança |
| P2-5 | Limpezas de UX de F03.4 e F03.5 | A8 | — | Baixo | A8 | Itens listados |
| P2-6 | Exigir versão ao mudar `.env` crítico ou registrar snapshot | Aberto | — | Campanha sai com valor não revisado | `schemas/campaigns.py:25` | Snapshot na auditoria do start |

### Fase 2

| ID | Descrição | Estado | Depende de | Risco de adiar | Evidência | Aceite |
|---|---|---|---|---|---|---|
| B10 (restante) | Atribuição, `outcomes`, conversa, VOLTAR | Não iniciado | P0-3 | Baixo: bruto guardado | Prompt B10 | Critérios do B10 |
| B11 (restante) | Funil corrigido e relatórios | Não iniciado | B10 | Sem funil comercial | Sem rota | Critérios do B11 |
| B12 (restante) | Inbox e janela de 24 h | Não iniciado | B10 | Resposta segue pelo app | Sem rota | Critérios do B12 |
| F05 | Funil ao vivo e Inbox | Não iniciado | B11, B12 | Baixo | Placeholder | Critérios do F05 |
| Novo | Recorrência, sequências, gatilhos | Sem requisito | H14 | Baixo | D.4 | Definir antes |
| P2-01 a P2-04 | Ecos, IA, cockpit, atribuição | Futuro | Go-live e pedido | — | Seção 12 do plano | Pedido explícito |

---

## G. Roadmap proposto

Etapas pequenas, cada uma revisada antes da seguinte. Trilha externa corre em paralelo desde já.

| Etapa | Entrega | Depende de | Critério verificável |
|---|---|---|---|
| E0 (paralela) | Decisões H e P0-10 | Victor, cliente, 360dialog | H1 a H6 respondidas; conta e número definidos |
| R1 | P0-1 | — | **Concluída** (`2005ee0`); aceite de P0-1 e suítes verdes |
| C0 | Cota do sandbox: 25 requisições, incluindo recusadas | — | **Concluída** (`34d124e`) |
| R2 | P0-2 | R1, C0 | **Em M1, não encerrada.** Encerra no M3, com as evidências da S1 revisadas. Aceite de P0-2 |
| S1 | Homologação no sandbox, antecipada para antes da R3 | M1 e autorização por chamada | Primeira requisição real autenticada; teto de 5 das 25 requisições; fixtures sanitizadas |
| R3 | P0-3 e P0-4 | R2 encerrada, H8 | Aceite de ambos, com mock emitindo webhooks e idempotência semântica por evento |
| R4 | P0-5 e P0-6 | H4 | Aceite de ambos |
| R5 | P0-7 | R3 | Banner e parada comprovados |
| R6 | P0-8 | H6 | Sistema no servidor, ainda em mock |
| R7 | Rodada integrada com worker real em mock + smoke G.3, com SIGKILL real e worker e agendador em processos separados | R1 a R6 | Todos os itens verdes em banco descartável, exclusivamente com provedor mock |
| R8 | Sandbox 360dialog, depois `golive_check` | R7, E0 | 3 templates, webhook real e formatos registrados como fixtures |
| R9 | Número interno → 5 internos → piloto de 50 | R8 + autorização explícita | Acompanhado; sem duplicata; descadastro testado com pessoa real |
| R10 | P1, incluindo F03.5-B e F03.5-C (adiadas, não concluídas) e E2-VAL | R9 | Critérios do plano; liberação operacional |

### G.1 Avaliação da ordem de testes proposta

**Aprovada, com um ajuste.** A ordem sugerida é coerente: implementar, manter testes de cada mudança, smoke de segurança
antes do real, E2E completo antes da liberação. O ajuste é a **etapa R7**: assistente completo e worker real nunca rodaram
juntos, e isso precisa acontecer antes do provedor real, mesmo que o E2E automatizado fique para depois.

### G.2 F03.5-B: reordenar

**Decisão do Victor no fechamento da R1: F03.5-B e F03.5-C ficam adiadas, não concluídas, e a próxima tarefa do MVP é a
R2.** O motivo registrado na auditoria segue abaixo. A F03.5-B automatiza um assistente que já tem cobertura de componente
e 200+ verificações manuais, em mock e sem worker. Não reduz nenhum risco de P0: o defeito mais perigoso está no que fica
depois do envio. Além disso, as telas de acompanhamento vão mudar com os novos estados, então os specs feitos agora
seriam refeitos.
**Custo de adiar:** sem proteção automática contra regressão no assistente até R10, e RNF-08 segue sem medição. Risco
aceitável porque R1 a R6 quase não tocam nele. Se tocarem, a tarefa de cada etapa cobre com vitest. O plano condiciona B09
ao E2-VAL; mudar isso depende de H2. A regra do limite de login continua valendo quando a F03.5-B voltar.

### G.3 Testes que não podem ser adiados

Unitários e de integração entram em cada etapa. O smoke roda em banco descartável, com provedor simulado, antes de R8.

| Tema | Prova obrigatória |
|---|---|
| Duplicidade | Dois workers, morte em cada ponto do ciclo e webhook repetido: no máximo 1 POST por linha |
| Consentimento | Opt-out, supressão ou revogação depois do `start` impedem o POST; importação não concede a suprimido |
| Descadastro | Palavra e botão, com e sem 9º dígito, inclusive com `button_outcomes` divergente, chegam à porta |
| Custos | Teto para na porta; estimativa e fallback; simulação nunca chama o provedor real |
| Limites | 24 h, janela, dias e frequência com `unknown` contando; regras reais no relógio de São Paulo |
| Concorrência | Pausa e cancelamento durante o lote; start duplo; evento e worker na mesma linha |
| Retentativas | Backoff e `MAX_SEND_ATTEMPTS`; 131049 uma vez só, síncrono e assíncrono |
| Falhas de provedor | 401, 403, 429, 5xx, timeout antes e depois do POST, 2xx sem wamid, HTML de gateway |
| Recuperação | SIGTERM, SIGKILL e banco fora; sem linha presa; nenhuma mensagem perdida ou duplicada |
| Processos reais (R7) | `kill -9` real no worker em cada ponto do ciclo, com worker e agendador em processos separados, banco descartável e **exclusivamente provedor mock** |

A R1 simulou a morte dentro do processo do pytest. **SIGKILL real e processos separados continuam obrigatórios e estão
reservados para a R7.** Nenhum teste existente será removido. Na R1, dois mudaram de expectativa (seção K).

---

## H. Decisões pendentes

Recomendação entre parênteses.

1. **Redefinir fases:** funil e inbox saem da Fase 1 e passam à Fase 2, contra o `CLAUDE.md` e o plano? Precisa atualizar
   os dois depois. (Sim.)
2. **Reordenar:** webhook mínimo antes de F03.5-B e E2-VAL, quebrando "E2-VAL → B09"? (Sim. **Decidido pelo Victor** quanto
   a F03.5-B e F03.5-C, adiadas; E2-VAL segue reordenado para R10 na seção G.)
3. **Alternativa de webhook:** aprovar a B. (Sim.)
4. **Consentimento:** existe prova da base? Importação pode conceder opt-in? (Conceder só a quem não está suprimido; exigir
   origem declarada.)
5. **Número e portfólio:** número da loja em coexistência ou número novo? Quem é o dono do portfólio? (Definir por
   elegibilidade; PRD recomenda Cluster como dono.)
6. **Hospedagem:** VPS, domínio, quem opera. (VPS antes de qualquer cliente real; ngrok só para sandbox.)
7. **Confirmação de opt-out** por mensagem automática entra no MVP? (Não no piloto, sim em P1.) VOLTAR fica para a Fase 2?
   (Sim; reativação administrativa continua.)
8. **131049 por webhook com campanha já `completed`:** a máquina de estados não permite reabrir. (Falha definitiva
   identificada, sem reenvio. Com campanha ainda `running`, adiar uma vez. Desvia da regra do `CLAUDE.md` e precisa de aprovação.)
9. **Teto de orçamento** pode subir em campanha pausada? (Sim, em P1.)
10. **Ritmo padrão:** 2 msg/s do `.env` ou 5 do PRD? (2 no piloto.)
11. **Parada global:** flag no sistema ou só procedimento? (Flag, conferida na porta.)
12. **Retenção:** a purga de 90 dias vale antes da Fase 2? (Adiar a purga até decidir retenção com o contrato de dados.)
13. **Marketing Messages no piloto:** se a conta não for elegível, usar `/messages` com +7%? (Sim, por decisão explícita, com
    `D360_USE_MARKETING_MESSAGES_API=false`, e não por fallback automático.)
14. **Automação:** MVP fica só com agendamento único? (Sim.)
15. **Provedor de prova:** dispensar número de teste da Meta e usar só sandbox 360dialog? (Sim: o sandbox é o que mais se
    aproxima do alvo. Marca os critérios Meta de B04, B05 e B08 como fora do MVP.)

---

## I. Checklist de prontidão real

`[x]` só com evidência nesta auditoria.

**Código**
- [x] Idempotência por campanha e contato; reenvio incerto bloqueado
- [x] Porta final por envio
- [x] Falso `unknown` corrigido (R1, validado em mock)
- [ ] Opt-out automático e falhas assíncronas

**Banco**
- [x] Migrations lineares, head único
- [ ] Banco de produção criado, com usuário de menor privilégio
- [ ] Backup e restauração comprovados

**Worker**
- [x] Encerramento por SIGTERM devolve o lote
- [ ] Rodando como serviço com reinício automático
- [ ] Laço de eventos real

**Frontend**
- [x] Assistente, acompanhamento e controles em mock
- [ ] Rodada com worker real depois do assistente completo
- [ ] Banner de saúde e entregas visíveis
- [ ] Build servido em produção

**360dialog**
- [ ] Conta, plano e saldo
- [ ] Número conectado; coexistência confirmada ou número novo
- [ ] Chave em segredo de produção
- [ ] Sandbox exercitado
- [ ] **Bloqueio de go-live:** compatibilidade de Basic + HMAC demonstrada com a 360dialog para a conta de cliente direto
- [ ] Termos de Marketing Messages decididos

**Templates**
- [ ] Templates reais aprovados, com botão de saída no marketing
- [ ] Sincronizados e conferidos no preview

**Consentimento**
- [ ] Prova da base recebida
- [ ] Política de importação aprovada e implementada
- [ ] Contrato de dados com a 360dialog

**Webhook mínimo**
- [ ] Receptor autenticado no ar (código pronto em M1; ainda não exposto)
- [ ] Registro feito no provedor
- [ ] Formatos reais capturados como fixtures

**Infraestrutura**
- [ ] Servidor, domínio e TLS
- [ ] `.env` de produção fora do repositório

**Segurança**
- [x] Segredos fora do git; `.env` ignorado
- [x] Papéis por rota; login limitado
- [x] Docs desligados em produção
- [ ] Validação cruzada de configuração de produção
- [ ] `send_test` travado

**Monitoramento**
- [x] Logs estruturados com telefone mascarado
- [ ] Leitura de heartbeat, alertas e último webhook
- [ ] Parada global e procedimento

**Testes de fumaça**
- [ ] Todos os itens de G.3

**Piloto controlado**
- [ ] Autorização explícita do Victor no momento
- [ ] 1 interno → 5 internos → 50 com opt-in
- [ ] Descadastro real testado
- [ ] Avaliação de entrega e bloqueios antes de ampliar

---

## J. Riscos e limitações

| Risco | Impacto | Situação |
|---|---|---|
| Mock diverge do real | Alto | No mock, 131026 e 131049 voltam no POST; a expectativa documentada é vir por status, e o tratamento real só existirá com P0-3. `MOCK_EMIT_WEBHOOKS` nunca foi usado em validação |
| Erro em massa sem disjuntor | Médio | Código não mapeado ou 404 de URL errada marca cada linha como `failed` sem pausar (`sender.py:525`). Sem custo, mas consome a lista. Mitigar com envio interno antes |
| Marketing Messages indisponível | Médio | Lista de fallback vazia: toda linha de marketing falharia. Descobrir em R8 |
| Qualidade do número | Alto | Número principal da loja em marketing; pausa automática por bloqueio não existe (A8) |
| Coexistência | Alto | Elegibilidade, vazão menor e limitações do app não validadas; PRD cita 20 msg/s |
| Limite real da Meta | Médio | Configuração manual; envios fora do sistema não contam |
| Worker único e estado em memória | Baixo | Adequado ao volume; bucket e contador zeram no reinício |
| Limite de login em memória | Baixo | Por processo; o Q02 propõe 2 workers de API, o que dobraria o limite |
| Banco compartilhado com dados mock | Médio | `used_last_24h` não filtra provedor: produção precisa de banco limpo |
| Preços | Médio | Tabela manual, não conferida; piloto de 50 custa até cerca de US$ 3,13 por essa tabela |
| Dependência de uma pessoa | Alto | Risco 9 do PRD; sem documentação de operação |
| LGPD | Alto | Retenção, exportação e exclusão por titular não existem; base legal não é registrada |
| Telas prometem reconciliação | Baixo | Texto de `unknown` só será verdade com P0-3 |
| Validações por scripts temporários | Médio | Verificações no navegador não estão no repositório e não são repetíveis |

**Restrições ainda não validadas:** todos os itens "Não verificado" de C.2.

---

## K. Próxima ação recomendada

**R2: webhook mínimo (P0-2), em M1: implementada e testada localmente, sem commit, aguardando revisão do Victor. Não
encerrada.** Próximo passo depois do aceite: S1, com autorização a cada chamada externa.

| Marco | Significa | Situação |
|---|---|---|
| M0 | C0 concluída | **Feito** (`34d124e`) |
| M1 | R2 implementada e testada localmente | **Aguardando revisão** |
| M2 | S1 homologada no sandbox | Não iniciada |
| M3 | R2 encerrada com evidências revisadas | Não iniciada |

Se a S1 parar, a R2 continua aberta, e a R3 não começa sem nova decisão do Victor.

**Decisões da R2, aprovadas pelo Victor.**
- **D3 superada.** "A 360dialog não assina webhooks" não vale mais como premissa: existe `x-360dialog-signature`, ainda não
  confirmado para cliente direto nem para o sandbox. O plano v1.2 mantém o texto antigo de propósito.
- **Perfis fixos por ambiente**, derivados de provedor e host exato, sem variável de escolha e sem downgrade. Em produção,
  Basic e HMAC são cumulativos. Contrato completo no `backend/README.md`.
- **Implementar Basic + HMAC não comprova compatibilidade** com a conta de cliente direto. Isso é bloqueio de go-live.
- **Sem segredo na URL e sem receptor público sem autenticação**, mesmo temporários.
- **No sandbox, o suporte a headers extras não é presumido.** Cadastro aceito não prova envio do header. Se a primeira
  requisição real não autenticar, a S1 para e apresenta evidências, sem expor segredos.
- **Fora da R2:** `GET` de verificação e `X-Hub-Signature-256` da Meta (`WA_PROVIDER=meta` recebe 401).

**Limitação temporária de persistência.** O evento fica em JSONB, com SHA-256 calculado sobre os bytes originais, sem migration:
- O conteúdo JSON é preservado para reprocessamento.
- A representação original em bytes **não** é preservada.
- **Não** será possível recalcular depois o HMAC sobre os bytes exatos da requisição.
- O evento só recebe HTTP 200 após commit durável.

**Idempotência.** `body_sha256` basta só para requisições byte a byte idênticas. A R3 deve tratar a idempotência semântica dos
eventos individuais. A assinatura não tem timestamp, então a purga de 90 dias (H12) reabre o replay de corpos antigos.

**A R1 abaixo segue como registro.**

**R1 concluída e aprovada pelo Victor** (`2005ee0`): corrigiu as linhas que expiravam em `sending` antes do POST (P0-1,
pendência A da F03.4-B1). Ela veio antes do webhook porque a reconciliação só faz sentido se `unknown` significar que o
POST pode ter saído, e porque o falso `unknown` distorcia limite de 24 h, orçamento e frequency cap.

**A R1 não exigiu migration.** Esta seção sugeria nova coluna e migration aditiva. A
inspeção mostrou que a porta já gravava `locked_at` antes do POST; o defeito era a reivindicação preenchê-lo antes da
hora. O Victor aprovou a solução com os campos existentes.

**Nova semântica.**
- `sending` com `locked_at` nulo é **reserva**: a porta ainda não autorizou e o POST comprovadamente não começou. A idade
  da reserva é medida por `updated_at`, gravado pela reivindicação no relógio do worker.
- `locked_at` preenchido é **POST autorizado**, com commit antes do HTTP. Marcador e HTTP não são atômicos: ele prova que
  o POST **pode** ter saído, nunca que saiu.
- `unknown` passa a significar "o POST autorizado pode ter saído". Não é reenviado, e `locked_at` fica preservado.
- Reserva expirada volta à fila com `attempts - 1`, ou vira `cancelled` se a campanha foi cancelada. Fica fora do limite
  de 24 h, do orçamento e da frequência até nova reivindicação.
- Só o resultado do próprio POST limpa `locked_at`, e apenas com aceite ou recusa comprovada. Nenhuma outra porta
  autoriza a linha enquanto ele estiver preenchido, e `_release_many` e os desfechos da porta não o sobrescrevem.

**Resultado final.** Backend com **1.034 testes aprovados** (929 antes), ruff e mypy limpos, somente banco de teste e
provedor mock. Dois testes antigos mudaram de expectativa, sem remoção.

**Evidências de concorrência.** Seção "recuperação de envios interrompidos (R1)" de
`backend/tests/integration/test_worker.py`, com sessões independentes do PostgreSQL:
- Ordem forçada por travas reais, 5 repetições por caso: porta × recuperação, recuperação × nova reivindicação e
  `_release_many` × autorização, além de cancelamento × recuperação nas duas ordens e duas recuperações simultâneas.
- Worker antigo × novo nas duas ordens e em corrida simultânea (8 repetições): 1 POST.
- Teste caótico com lotes abandonados e agendador correndo junto (8 repetições): 15 contatos, 15 POSTs, 1 por contato.
- Dez proteções desativadas uma a uma: todas derrubaram testes.
- Frequência, orçamento, limite de 24 h, tentativas e registro em log verificados nos mesmos cenários de recuperação.

**Limitações remanescentes.**
- Queda entre o commit da autorização e o HTTP deixa `unknown` uma linha que não saiu. É o custo inevitável de não
  duplicar: nenhum webhook virá para ela, e ela conta no limite por 24 h e na frequência por 7 dias.
- `unknown` continua sem reconciliação até P0-3.
- Em ritmo abaixo de cerca de 0,03 msg/s (lote de 20), o fim do lote expira e volta à fila. Não perde nem duplica, mas
  reduz a vazão.
- Recusa comprovada que chega depois de a linha virar `unknown` continua `unknown`.
- Reserva abandonada leva até `STALE_SENDING_MINUTES` para voltar à fila, e campanha nessa situação não conclui antes.
- A morte foi simulada dentro do processo do pytest. SIGKILL real e worker e agendador em processos separados ficam
  para a R7, exclusivamente com mock.
- Nada foi validado em provedor real.
- A regra 4 do `CLAUDE.md` já traz a distinção entre reserva e POST autorizado. Os 79 prompts históricos e o plano v1.2
  mantêm o texto antigo de propósito e foram preservados.

Enquanto isso, o Victor pode avançar H1 a H6 e a trilha externa, que são as únicas coisas que nenhum código resolve.
