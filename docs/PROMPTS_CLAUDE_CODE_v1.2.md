<div class="cover">
<p class="kicker">Plano de construção + Prompts para o Claude Code</p>
<h1 class="title">Disparador de Campanhas WhatsApp · Pulso / Cluster</h1>
<p class="ver">Versão 1.2 · 30/10/2026 · Auditoria e reconciliação do estado real · Atualizada no fechamento da F03.5-A</p>
<p class="meta">Base: Plano v1.1 (29/10/2026), PRD v1.0 (28/10/2026), código e testes em 30/10/2026. Responsável técnico: Victor Freitas.
Stack: Python 3.12 · FastAPI · PostgreSQL 16 · React + TypeScript (Vite). Estratégia: construir tudo em sandbox, sem contratar a 360dialog.</p>
</div>

<div class="here">
<p class="here-k">VOCÊ ESTÁ AQUI</p>
<p class="here-t">➤ PRÓXIMA TAREFA: F03.5-B — E2E automatizado e desempenho</p>
<p class="here-s">F03.4 encerrado (D27–D37) e F03.5-A concluída (D38); o F03.5 segue PARCIAL até a F03.5-C. Nada disso autoriza disparos reais. Depois do F03.5: E2-VAL → B09.</p>
</div>

<h2 class="plain">STATUS ATUAL DO DESENVOLVIMENTO</h2>

<table class="status">
<thead><tr><th>Etapa</th><th>Tarefa</th><th>Situação</th><th>O que falta</th></tr></thead>
<tbody>
<tr><td rowspan="3">1. Backend: enviar</td><td>B00–B03, B06, B07</td><td><span class="st done">✔ CONCLUÍDO</span></td><td>—</td></tr>
<tr><td>B04, B05</td><td><span class="st part">◐ VALIDAR</span></td><td>Validado em mock e com HTTP simulado. Teste real na Meta e no sandbox 360dialog sem evidência.</td></tr>
<tr><td>B08</td><td><span class="st part">◐ VALIDAR</span></td><td>Validado em mock. Critério manual com <code>WA_PROVIDER=meta</code> sem evidência.</td></tr>
<tr><td rowspan="10">2. Frontend: enviar</td><td>F01, F02</td><td><span class="st done">✔ CONCLUÍDO</span></td><td>—</td></tr>
<tr><td>F03.0, F03.1</td><td><span class="st done">✔ CONCLUÍDO</span></td><td>—</td></tr>
<tr><td>F04</td><td><span class="st part">◐ VALIDAR</span></td><td>Commitado. Cenários integrados de cancelamento e estados excepcionais serão validados no E2-VAL.</td></tr>
<tr><td>F04.1</td><td><span class="st done">✔ CONCLUÍDO</span></td><td>—</td></tr>
<tr><td>F03.2, F03.2.1, F03.3</td><td><span class="st done">✔ CONCLUÍDO</span></td><td>—</td></tr>
<tr><td>F03.4 (A a B5)</td><td><span class="st done">✔ CONCLUÍDO</span></td><td>Encerrado (D27–D37); detalhe em A3. Não autoriza disparos reais.</td></tr>
<tr><td>F03.5-A</td><td><span class="st done">✔ CONCLUÍDO</span></td><td>Idempotência da criação de campanha (D38). O F03.5 segue parcial.</td></tr>
<tr class="rownext"><td><strong>F03.5-B</strong></td><td><span class="st next">➤ PRÓXIMA TAREFA</span></td><td>E2E automatizado e desempenho.</td></tr>
<tr><td>F03.5-C</td><td><span class="st todo">○ FUTURO</span></td><td>Revisão final; fecha o F03.5 e o Checkpoint C.</td></tr>
<tr><td>E2-VAL</td><td><span class="st todo">○ FUTURO</span></td><td>Homologação da Etapa 2; libera o B09.</td></tr>
<tr><td>3. Backend: escutar</td><td>B09, B10, B11, B12</td><td><span class="st todo">○ FUTURO</span></td><td>Webhook, processador, funil, inbox.</td></tr>
<tr><td>4. Frontend: escutar</td><td>F05, F06</td><td><span class="st todo">○ FUTURO</span></td><td>Funil, inbox, saúde.</td></tr>
<tr><td>5. Operação</td><td>Q01, Q02, Q03</td><td><span class="st todo">○ FUTURO</span></td><td>E2E, hardening, go-live.</td></tr>
<tr><td>Fase 2</td><td>P2-01 a P2-04</td><td><span class="st todo">○ FUTURO</span></td><td>Só após o go-live e com pedido explícito.</td></tr>
</tbody>
</table>

**Legenda:** <span class="st done">✔ VERDE</span> concluído e validado · <span class="st part">◐ LARANJA</span> implementado, validação pendente · <span class="st next">➤ AMARELO</span> próxima tarefa a executar · <span class="st todo">○ CINZA</span> pendente para etapas futuras.

**Qualidade em 31/10/2026:** backend 929 testes passando, ruff e mypy sem erros; frontend 688 testes passando, typecheck sem erros, oxlint sem erros (só avisos em `components/ui`), build concluído. **Testes E2E automatizados: nenhum.** Validação manual no navegador: só pelo ambiente isolado de `make e2e-up`.

<div class="pagebreak"></div>

## Sumário

**Parte A — Situação atual**

- [A1. Como ler esta versão](#a1-como-ler-esta-versão)
- [A2. Histórico do desenvolvimento](#a2-histórico-do-desenvolvimento)
- [A3. Reconciliação por fase](#a3-reconciliação-por-fase)
- [A4. Ordem de execução v1.2](#a4-ordem-de-execução-v12)
- [A5. Checkpoints A–G](#a5-checkpoints-ag)
- [A6. Divergências encontradas](#a6-divergências-encontradas)
- [A7. Decisões complementares D15–D38](#a7-decisões-complementares-d15d38)
- [A8. Requisitos órfãos e decisões pendentes](#a8-requisitos-órfãos-e-decisões-pendentes)
- [A9. O que mudou da v1.1 para a v1.2](#a9-o-que-mudou-da-v11-para-a-v12)

**Parte B — Plano completo** (numeração original da v1.1)

- [Seções 1 a 6: como usar, sandbox, decisões, PRD, ordem, preparação](#1-como-usar-este-documento)
- [7. Etapa 1 — Backend (B00–B08)](#7-etapa-1--backend-fundação-e-envio-em-massa-b00b08)
- [8. Etapa 2 — Frontend (F01–F04, F04.1, E2-VAL)](#8-etapa-2--frontend-disparo-pela-interface-f01f04)
- [9. Etapa 3 — Backend (B09–B12)](#9-etapa-3--backend-webhook-funil-e-inbox-b09b12)
- [10. Etapa 4 — Frontend (F05–F06)](#10-etapa-4--frontend-funil-ao-vivo-inbox-e-saúde-f05f06)
- [11. Etapa 5 — Qualidade e go-live (Q01–Q03)](#11-etapa-5--qualidade-operação-e-go-live-q01q03)
- [12. Fase 2 (P2-01–P2-04)](#12-fase-2--inteligência-da-conversa-p2-01p2-04-não-executar-agora)
- [13. Apêndices, incluindo 13.5 Contrato do assistente e 13.6 Plano aprovado do F03](#13-apêndices)

**Parte C — Controle**

- [C1. Matriz de rastreabilidade](#c1-matriz-de-rastreabilidade)
- [C2. Comandos de validação](#c2-comandos-de-validação)
- [C3. Checklist final](#c3-checklist-final)

<div class="pagebreak"></div>

# Parte A — Situação atual

## A1. Como ler esta versão

Esta versão **não substitui** a v1.1: `docs/PROMPTS_CLAUDE_CODE.md` e `.pdf` continuam no repositório sem alteração. Ela reproduz o texto da v1.1 e acrescenta o que foi verificado no código.

- **Tarefas concluídas:** prompt original intacto, selo de situação e bloco de evidências.
- **Tarefas pendentes:** prompt original intacto, seguido do **Prompt v1.2**. Copie o Prompt v1.2: ele aponta para o original quando precisa dele.
- **Texto da v1.1:** aparece em blocos monoespaçados. Alterações nunca são feitas dentro deles; ficam em "Complemento v1.2", com justificativa.
- **Evidência:** código e testes provam implementação; git prova versionamento. Teste manual é evidência adicional, identificada como tal, e não conta como cobertura automatizada.

**Fontes auditadas em 30/10/2026:** PDF e Markdown da v1.1, PRD (30 páginas), fluxograma, modelo de dados, `docs/exemplos/`, CLAUDE.md, READMEs, os 12 commits, alterações locais, rotas, serviços, worker, testes e suítes reexecutadas.

## A2. Histórico do desenvolvimento

| Data | Commit | Conteúdo |
|---|---|---|
| 29/10 | `f2dd836` | B00: fundação do repositório |
| 29/10 | `8b8c0a3` | B01: FastAPI, settings e testes |
| 29/10 | `419b2ea` | B02 + B03: modelo de dados, migrações, autenticação, auditoria |
| 29/10 | `b8bd4a0` | B04: provedores e resultados seguros de envio |
| 29/10 | `986ab50` | B05: templates |
| 29/10 | `2a8dac3` | B06: contatos, telefone BR, supressão |
| 29/10 | `5ef2bef` | B07: ciclo de campanha, validação, segurança de templates |
| 30/10 | `01b9a24` | B08: worker confiável |
| 30/10 | `32b9e5d` | F02: backend preserva placeholder vazio no preview |
| 30/10 | `d1eacf1` | F03.0: replace atômico e trava de campanha |
| 30/10 | `ae4d284` | Documentação: opt-out obrigatório para o B10 |
| 30/10 | `a61c5fa` | F01, F02 e F03.1 no mesmo commit |
| 30/10 | `2315cbc` | F04: backend (falhas, relatório e CSV seguro) |
| 30/10 | `742afc1` | F04: frontend (lista e detalhe) |
| 30/10 | `8c609d4` | Documentação: auditoria e plano v1.2 |
| 30/10 | `b13773b` | F04.1: progresso operacional e estados claros |
| 30/10 | `0f48ead` | F03.2: precedência de consentimento no upload de campanha |
| 30/10 | `19f68d6` | F03.2: Telas 1 e 2 do assistente |
| 30/10 | `1940335` | F03.2.1: escolha explícita na retomada do rascunho |
| 31/10 | `0dd8ce4` | F03.3: `removed` na resposta do upload |
| 31/10 | `e65395f` | F03.3: validação, relatório, preview e integridade da validação |
| 31/10 | `68347b9` | Ambiente E2E isolado com guarda do banco descartável |
| 30/10 | `ab002f6` | F03.4-A: versão da lista conferida no `start` (D27) |
| 31/10 | `a9e8c58` | F03.4-A.2: versão da configuração conferida no `start` (D28) |
| 31/10 | `39824e7` | F03.4-B1: provedor, orçamento, limite de 24 h e frequência protegidos no worker (D29–D32) |
| 31/10 | `91e993d` | F03.4-B2: janela como hora local e `scheduled_at` como instante com fuso explícito (D33) |
| 31/10 | `06ce94f` | F03.4-B3: versões revisadas, estados de erro e PATCH de configuração protegido contra concorrência (D34) |
| 31/10 | `26c37fb` | F03.4-B4: estimativa, agendamento e confirmação do disparo (D35–D37) |
| 31/10 | `d54956c` | F03.4-B5: horário recusado exige correção e formatos pt-BR nas mensagens |
| 31/10 | `3fd68e9` | F03.5-A: idempotência da criação de campanha (D38) |

**O que explica a situação atual.** O F03 foi dividido em seis fases (F03.0 a F03.5). F03.0 a F03.3 foram feitas: a Tela 2 valida destinatários e a Tela 3 mostra o preview, ainda sem custo, agendamento ou disparo. O F04 e o F04.1 vieram antes do F03.2. A F03.4-A e a F03.4-A.2 protegeram o `start` no backend, sem mudar as telas; a F03.4-B1 protegeu o worker, a F03.4-B2 definiu a semântica de fuso, a F03.4-B3 fez o assistente guardar o que foi revisado e tratar a concorrência de configuração, a F03.4-B4 entregou custo, agendamento e confirmação do disparo na Tela 3, e a F03.4-B5 homologou o fluxo integrado e encerrou o F03.4. Resultado: a campanha é criada, mapeada, validada e iniciada pela interface, sempre em mock e sem worker nas validações feitas até aqui. A F03.5-A acrescentou a idempotência da criação (D38); a F03.5-B e a F03.5-C seguem pendentes. A Etapa 2 não está concluída, e isso não autoriza disparos reais.

**Execuções registradas (não são cobertura automatizada):**

- B08 em mock, informado pelo usuário: 10 importados, 8 válidos, 2 ignorados; dos válidos, 6 enviados, 1 falha, 1 adiado. Consistente com `campanha_exemplo.csv`, que tem finais 0000 e 1111.
- F02 no navegador contra a API real em mock, informado pelo usuário.
- F04 no navegador, execução pontual de 30/10 com banco descartável: 300 válidos, pausa em 59, retomada, 299 aceitas e 1 falha; polling parou ao pausar e ao concluir; filtro, CSV, aba Falhas e alerta conferidos. O usuário informou também testes manuais com 131026, 131049 e pausa.
- F04.1 no navegador, validação visual informada pelo usuário na campanha do B08: 7 de 8 processadas (87,5%), 6 de 8 aceitas (75%), "Aguardando próxima tentativa" e próxima tentativa exibida corretamente.
- F03.2 no navegador, em 30/10, com provedor mock e banco descartável: 25 verificações das Telas 1 e 2, com textos e rótulos do painel, selo de descadastro, Voltar e retomada do rascunho. Nenhum upload de destinatários.
- F03.2.1 no navegador, em 30/10, com provedor mock e banco descartável: 27 verificações de retomada, criação de nova campanha, recarregamento, teclado e tela de 390 px.
- F03.3 no navegador, em 31/10, com provedor mock e banco descartável, sem worker: CSV de exemplo em modo coluna deu 10 linhas, 8 válidos e 2 ignorados; arquivo misto com opt-in negativo e desconhecido, supressão, duplicado e variável vazia; dois arquivos com metadados idênticos e resposta segurada; falha de rede, reenvio, retomada, zero válidos, 409 e tela de 390 px. Nenhuma chamada de start.
- F03.4-B3 no navegador, em 31/10, com provedor mock e banco descartável, sem worker: duas abas reais, 36 verificações dos casos A a D, gravações simultâneas e segunda alteração durante a resolução. Nenhuma chamada de start.
- F03.4-B4 no navegador, em 31/10, com provedor mock e banco descartável, sem worker e com o navegador em `Asia/Tokyo`: 43 verificações do fluxo das três telas e 56 de cancelamento e acessibilidade. `start` chamado só nesse ambiente, sem nenhuma mensagem enviada.
- F03.4-B5 no navegador, em 31/10, com `make e2e-up`, banco descartável, provedor mock, sem worker e com o navegador em `Asia/Tokyo`: 122 verificações, as 108 da homologação integrada e 14 dos dois ajustes finais. `start` chamado só nesse ambiente, para conferir estados internos, sem nenhuma mensagem enviada.
- F03.5-A no navegador, em 31/10, com `make e2e-up`, banco descartável, provedor mock e sem worker: 32 verificações, em duas execuções, de R1 a R4, conflito 409, logout voluntário, expiração, troca de conta, descarte e UUID nulo. Nenhum `start` e nenhuma mensagem enviada.

**Correção de um relatório do F04.** Foi dito que houve só uma falha "apesar das taxas de 5% e 3%". Isso estava errado: no envio, o mock é determinístico pelo final do telefone, e as taxas `MOCK_*` só afetam webhooks emitidos. A única falha veio do único número terminado em 0000. Não há defeito.

## A3. Reconciliação por fase

| Fase | Status anterior | Status verificado | Evidência | Ajuste |
|---|---|---|---|---|
| B00 | Concluído | ✔ Concluído | `f2dd836`, Makefile, compose | — |
| B01 | Concluído | ✔ Concluído | `8b8c0a3`, `test_config`, `test_health` | — |
| B02 | Concluído | ✔ Concluído | `419b2ea`, `test_models`, `modelo_dados.md` | — |
| B03 | Concluído | ✔ Concluído | `419b2ea`, `test_auth`, `test_users` | — |
| B04 | Concluído | ◐ Validar | `b8bd4a0`, testes de `providers/` | Teste real Meta e 360dialog no Q01 |
| B05 | Concluído | ◐ Validar | `986ab50`, `test_templates` | Sincronizar da Meta real no Q01 |
| B06 | Concluído | ✔ Concluído | `2a8dac3`, `test_contacts`, `test_phone` | — |
| B07 | Concluído | ✔ Concluído | `5ef2bef`, `test_campaigns` | — |
| B08 | Concluído | ◐ Validar | `01b9a24`, `test_worker` (22 testes) | Critério manual Meta sem evidência |
| F01 | Concluído | ✔ Concluído | `a61c5fa`, `routes.test`, `client.test`, `format.test` | — |
| F02 | Concluído | ✔ Concluído | `a61c5fa`, `32b9e5d`, testes de templates e contatos | — |
| F03.0 | Concluído | ✔ Concluído | `d1eacf1`, `test_upload_with_replace_*`, `test_replace_*` | — |
| F03.1 | Concluído | ✔ Concluído | `a61c5fa`, testes em `pages/campaigns/new/` | Placeholders intencionais |
| F03.2 | Concluído | ✔ Concluído | `0f48ead`, `19f68d6`; 590 testes do backend, 339 do frontend; validação em banco descartável | Pendências herdadas nas fases F03.3, F03.5 e E2-VAL |
| F03.2.1 | Concluído | ✔ Concluído | `1940335`; 345 testes do frontend; validação em banco descartável | — |
| F03.3 | Concluído | ✔ Concluído | `0dd8ce4`, `e65395f`, `68347b9`; 603 testes do backend, 403 do frontend; validação em banco descartável | D27 resolvida na F03.4-A |
| F03.4-A | Concluído | ✔ Concluído | `ab002f6`; 640 testes do backend, 403 do frontend; migration validada em banco descartável | Encerrado na F03.4-B5 |
| F03.4-A.2 | Concluído | ✔ Concluído | `a9e8c58`; 683 testes do backend, 403 do frontend; migration e corrida HTTP validadas em banco descartável | Encerrado na F03.4-B5 |
| F03.4-B1 | Concluído | ✔ Concluído | `39824e7`; 751 testes do backend; frontend sem alteração; validação em banco de teste e banco descartável, só com mock | Encerrado na F03.4-B5 |
| F03.4-B2 | Concluído | ✔ Concluído | `91e993d`; 830 testes do backend; OpenAPI idêntico; frontend sem alteração; validação em banco de teste, só com mock | Encerrado na F03.4-B5 |
| F03.4-B3 | Concluído | ✔ Concluído | `06ce94f`; 875 testes do backend; 528 do frontend; OpenAPI e `schema.d.ts` atualizados; duas abas no navegador, em banco descartável e só com mock | Encerrado na F03.4-B5 |
| F03.4-B4 | Concluído | ✔ Concluído | `26c37fb`; 630 testes do frontend; backend sem alteração; navegador em banco descartável, só com mock e sem worker: 43/43 e 56/56 verificações | Encerrado na F03.4-B5 |
| F03.4-B5 | Concluído | ✔ Concluído | `d54956c`; 880 testes do backend; 643 do frontend; navegador em banco descartável, só com mock e sem worker: 122/122 verificações | F03.4 encerrado; não autoriza disparos reais |
| F03.5 | Parcial | ◐ Parcial | F03.5-A concluída; sem E2E automatizado | Prompt v1.2; fecha com a F03.5-C |
| F03.5-A | Concluído | ✔ Concluído | `3fd68e9`; 929 testes do backend; 688 do frontend; navegador em banco descartável, só com mock e sem worker: 32/32 verificações | Limitações em A8 |
| F03.5-B | Pendente | ➤ Próxima | E2E automatizado e desempenho | Respeitar o limite de login |
| F03.5-C | Pendente | ○ Pendente | Revisão final e Checkpoint C | Depende da F03.5-B |
| F04 | Implementado | ◐ Validar | Commits `2315cbc`, `742afc1`; testes de componente e integração passando | Cenários integrados no E2-VAL |
| F04.1 | A verificar | ✔ Concluído | `b13773b`; 233 testes do frontend; validação visual informada pelo usuário | — |
| B09–B12 | Pendente | ○ Pendente | Sem rotas de webhook, reports, conversations ou system; `event_loop` placeholder | Prompts v1.2 |
| F05, F06 | Pendente | ○ Pendente | Placeholders em `pages/placeholders.tsx` | Prompts v1.2 |
| Q01–Q03 | Pendente | ○ Pendente | Sem Playwright config, sem compose de produção | Prompts v1.2 |
| P2-01–04 | Futuro | ○ Futuro | — | Texto preservado |

## A4. Ordem de execução v1.2

Esta ordem complementa a seção 5, que fica preservada na Parte B.

| # | Tarefa | Depende de | Situação |
|---|---|---|---|
| 0 | Commit do F04 (`2315cbc`, `742afc1`) | — | ✔ Feito |
| 1 | F04.1 — Progresso e clareza operacional (`b13773b`) | F04 | ✔ Concluído |
| 2 | F03.2 — Dados, CSV e mapeamento (`0f48ead`, `19f68d6`) | F03.1, F04.1 | ✔ Concluído |
| 2.1 | F03.2.1 — Retomada de rascunho (`1940335`) | F03.2 | ✔ Concluído |
| 3 | F03.3 — Validação, relatório e preview (`0dd8ce4`, `e65395f`, `68347b9`) | F03.2 | ✔ Concluído |
| 4 | F03.4-A — Proteção transacional da lista aprovada (`ab002f6`) | F03.3 | ✔ Concluído |
| 4.1 | F03.4-A.2 — Proteção transacional da configuração revisada (`a9e8c58`) | F03.4-A | ✔ Concluído |
| 4.2 | F03.4-B1 — Segurança do provedor, orçamento e limite de envio (`39824e7`) | F03.4-A, F03.4-A.2 | ✔ Concluído |
| 4.3 | F03.4-B2 — Backend de agendamento e janela de envio (`91e993d`) | F03.4-B1 | ✔ Concluído |
| 4.4 | F03.4-B3 — Versão revisada e estados de erro no assistente (`06ce94f`) | F03.4-B2 | ✔ Concluído |
| 4.5 | F03.4-B4 — `CostSummary`, `ScheduleField` e `StartDialog` (`26c37fb`) | F03.4-B3 | ✔ Concluído |
| 4.6 | F03.4-B5 — Validação manual e fechamento do F03.4 (`d54956c`) | F03.4-B4 | ✔ Concluído |
| 5 | F03.5 — E2E e revisão do assistente | F03.4-B5 | ◐ Parcial |
| 5.1 | F03.5-A — Idempotência da criação (`3fd68e9`) | F03.4-B5 | ✔ Concluído |
| 5.2 | **F03.5-B — E2E automatizado e desempenho** | F03.5-A | ➤ **PRÓXIMA TAREFA** |
| 5.3 | F03.5-C — Revisão final e encerramento | F03.5-B | ○ |
| 6 | E2-VAL — Homologação da Etapa 2 | F03.5, F04.1 | ○ |
| 7 | B09 — Receptor de webhook | E2-VAL | ○ |
| 8 | B10 — Processador de eventos | B09 | ○ |
| 9 | B11 — Funil e relatórios | B10 | ○ |
| 10 | B12 — Inbox e status | B11 | ○ |
| 11 | F05 — Funil e Inbox | B11, B12 | ○ |
| 12 | F06 — Configurações e saúde | F05, B12 | ○ |
| 13 | Q01 — E2E em sandbox | F06 | ○ |
| 14 | Q02 — Hardening e operação | Q01 | ○ |
| 15 | Q03 — Go-live | Q02 + pré-requisitos manuais | ○ |
| — | P2-01 a P2-04 | Q03 + coexistência + pedido explícito | ○ |

**Por que F04.1 antes de F03.2.** A tarefa é pequena, só de frontend, e não depende do assistente. Vem antes porque o F03.4 redireciona para essa tela e o E2-VAL valida seus indicadores; invertendo, a homologação teria que ser refeita. Ela também corrige um sinal enganoso que já aparece hoje a quem acompanha campanhas.

## A5. Checkpoints A–G

| Checkpoint | Funcionalidades exigidas | Testes necessários | Evidência | Bloqueadores | Próximo passo |
|---|---|---|---|---|---|
| **A.** Backend de disparos em mock<br><span class="st done">✔ ALCANÇADO</span> | B00–B08 | pytest, ruff, mypy | 530 testes; `test_300_recipients_with_mock_failures`, `test_two_concurrent_workers_never_send_twice` | Nenhum em mock | Prova real Meta fica no Q01 |
| **B.** Templates e contatos no frontend<br><span class="st done">✔ ALCANÇADO</span> | F01, F02 | vitest + navegador | 233 testes do frontend; teste manual informado | Nenhum | — |
| **C.** Assistente completo<br><span class="st todo">○ PENDENTE</span> | F03.2–F03.5 | vitest + E2E | 12 critérios do F03.5 | E2E não feito | F03.5-B e F03.5-C |
| **D.** Campanha 100% pelo frontend<br><span class="st todo">○ PENDENTE</span> | Checkpoint C, F04, F04.1 | E2-VAL | `docs/homologacao_etapa2.md` | Checkpoint C | E2-VAL |
| **E.** Webhooks processados<br><span class="st todo">○ FUTURO</span> | B09–B12 | Fixtures, reprocessamento, Bodytech | Status e respostas no banco | Checkpoint D | B09 |
| **F.** Funil, inbox e monitoramento<br><span class="st todo">○ FUTURO</span> | F05, F06 | vitest + smoke Playwright | Banner em ≤ 60 s; funil confere | Checkpoint E | F05 |
| **G.** Qualidade e go-live<br><span class="st todo">○ FUTURO</span> | Q01–Q03 | e2e-mock, e2e-ui, restore, golive-check | Primeira campanha real de 50 | Conta 360dialog, número, termos, contrato | Q01 |

## A6. Divergências encontradas

| # | Onde | Divergência | Tratamento |
|---|---|---|---|
| 1 | Markdown × PDF v1.1 | O `.md` é extração do PDF num único bloco de texto. Difere do PDF só no comentário inicial e no parágrafo de opt-out por botão do B10 (`ae4d284`). | Texto base: `.md`. O parágrafo aparece como complemento datado |
| 2 | Apêndice 13.3 × código | "Sem opt-in = linha pulada" é incompleto. Vazio mantém o cadastro, e a linha é válida se o contato já tinha opt-in. "Sim" e "não" gravam no cadastro global | F03.2 e F03.3 explicam; regra na seção 13.5 |
| 3 | B07 × prática | Upload não é só validação: grava contatos e consentimento globalmente, mesmo sem disparo | Aviso obrigatório no F03.3 |
| 4 | B11 × F04 | `error_texts.py`, agrupamento de falhas e CSV já existem | B11 reutiliza |
| 5 | F03 original × plano aprovado | Preview na Tela 3, barras em CSS, campanha criada só depois de nome + arquivo | D21 |
| 6 | Plano F03 × execução | CSV Injection estava no F03.3 e foi resolvido no F04 | Registrado; `render_csv` é obrigatório daqui em diante |
| 7 | B04 × CLAUDE.md | Prompt: timeout é retentável e qualquer 4xx faz fallback. Código e CLAUDE.md: aceitação desconhecida vira `unknown`; fallback só para códigos listados; `product_policy=STRICT` | D19; CLAUDE.md prevalece |
| 8 | B00 × CLAUDE.md | O CLAUDE.md evoluiu além do texto colado no prompt B00 | CLAUDE.md prevalece; prompt preservado como histórico |
| 9 | F03/F06/Q01 | Três menções a Playwright sem dono da configuração | F03.5 cria; E2-VAL e F06 estendem; Q01 automatiza |
| 10 | B08 × mock | Sufixo 4444 (aceitação desconhecida) existe no código e não no prompt B04 | Documentado na seção 13.5 |
| 11 | PRD × plano | `send_jobs`, `/webhooks/whatsapp/{token}`, `wa_accounts`, Cloudflare Tunnel, custos em BRL | Decisões D1, D2, D3, D5, D9 já prevalecem |
| 12 | Seção 13.5 × código | Valor desconhecido passava quando o contato já tinha opt-in, e "não" só bloqueava porque revogava o cadastro global | Corrigido no backend durante o F03.2; D23 |
| 13 | F03.2 × idempotência | Se a resposta de `POST /campaigns` se perde depois de gravar, repetir cria outro rascunho: não há chave de idempotência | **Resolvida na F03.5-A** (`3fd68e9`, D38), com contrato novo aprovado |
| 14 | `/contacts/import` × upload de campanha | O importador convencional grava "sim" de número com supressão manual; removida a supressão, o contato já fica elegível | **Pendente: revisar antes do E2-VAL** |
| 15 | Relatório × precedência | Uma linha pode trazer vários motivos, como `NO_OPT_IN` e `SUPPRESSED` | Resolvido no F03.3: a tela mostra todos os motivos por linha e explica a soma |
| 16 | Plano F03.3 × API | O contrato listava `removed`, mas a resposta do upload não trazia o campo, embora o serviço o calculasse | Resolvido em `0dd8ce4`, com campo aditivo. Conta linhas, inclusive ignoradas e duplicadas |
| 17 | F03.4 × duas abas | `start` não identifica a lista aprovada: a Aba A pode disparar a lista que a Aba B acabou de gravar | Resolvido na F03.4-A (`ab002f6`, D27). O prompt diz "não mude regras de start"; o requisito prevaleceu, com contrato aprovado antes |
| 18 | F03.4 × configuração revisada | Ritmo, janela, orçamento e desfechos dos botões podem mudar por `PATCH` depois da revisão, e o `start` não identifica a configuração revisada | Resolvido na F03.4-A.2 (`a9e8c58`, D28) |
| 19 | F03.4 × worker | O worker não conferia o provedor da campanha nem o orçamento, e `unknown` ficava fora do limite de 24 h e do frequency cap | Resolvido na F03.4-B1 (`39824e7`, D29–D32) |
| 20 | F03.4 × janela de envio | O offset enviado na janela era descartado em silêncio, e `.env` com offset só quebraria no worker | Resolvido na F03.4-B2 (`91e993d`, D33) |
| 21 | F03.4 × `button_outcomes` | Toda validação reenviava os desfechos em PATCH sem pré-condição: a trava serializava as gravações, mas a aba desatualizada apagava o que outra gravou, inclusive Opt-out manual | Resolvido na F03.4-B3 (`06ce94f`, D34) |
| 22 | F03.4 × `ConfirmDialog` | Duplo clique em uma confirmação gerava dois POST: o segundo voltava 409, e a tela mostrava erro depois de uma operação bem-sucedida | Resolvido na F03.4-B4 (`26c37fb`) |
| 12 | PRD × `.env` | Ritmo padrão 5 msg/s no PRD; 2 msg/s no `.env` e no script original | Ver A8 |

## A7. Decisões complementares D15–D38

Continuam a tabela D1–D14 da seção 3. Nenhuma altera arquitetura, stack ou escopo do PRD.

| # | Decisão | Origem |
|---|---|---|
| D15 | Reenvio de destinatários com `replace=true`: quem sai do arquivo sai da campanha, só em `draft` | F03.0, aprovada pelo usuário |
| D16 | Upload trava a campanha (`FOR UPDATE`) e reconfere `draft`; se o start vencer, 409 `campaign_not_draft` | F03.0, teste demonstrou a falha |
| D17 | F04 executado antes de F03.2–F03.5; não será refeito | Fato registrado |
| D18 | E2-VAL é tarefa complementar de homologação, condição para o B09 | Auditoria v1.2 |
| D19 | Timeout depois do POST, 5xx de gateway sem erro da API e 2xx sem wamid viram `unknown`. MM API usa `product_policy=STRICT`; fallback só em `D360_MM_FALLBACK_ERROR_CODES` | Código e CLAUDE.md |
| D20 | Botão de descadastramento suprime independentemente de `button_outcomes` | `ae4d284` |
| D21 | Preview por destinatário na Tela 3; barras em CSS; campanha criada depois de nome + arquivo; `sessionStorage` sem CSV nem PII | Plano aprovado do F03 |
| D22 | Estado operacional é derivado na tela; "Concluída com falhas" não é status do backend | F04.1 |
| D23 | Upload de campanha: "não" ou valor desconhecido bloqueia a linha mesmo com opt-in anterior, sem alterar o consentimento histórico e sem ser opt-out global. Vazio ou coluna não mapeada consulta o cadastro: não concede nem revoga | Product Owner, F03.2 |
| D24 | Telefone suprimido segue bloqueado: o CSV de campanha não muda o consentimento, não remove a supressão e não reativa o contato, inclusive com `replace=true`. `/contacts/import` não muda | Product Owner, F03.2 |
| D25 | Com rascunho recuperável, o assistente mostra só a escolha entre retomar e criar nova campanha. Criar nova exige confirmação e cancela o rascunho, que depois não poderia mais ser retomado | Aprovada pelo usuário, F03.2.1 |
| D26 | Resultado de validação vale só para a seleção exata que validou: campanha, revisão do arquivo e mapeamento. Metadados do arquivo não bastam, e a resposta antiga é guardada sem autorizar a Tela 3 | Aprovada pelo usuário, F03.3 |
| D27 | Antes de iniciar, o backend confere atomicamente que a versão da lista é a apresentada na revisão, sob a mesma proteção transacional do `start`. Upload semanticamente idêntico preserva a versão; alteração efetiva da lista incrementa a versão; A → B → A produz três versões diferentes | Aprovada pelo usuário no fechamento do F03.3; regra definitiva no fechamento da F03.4-A |
| D28 | O início da campanha compara atomicamente a versão da lista e a versão da configuração revisada. A configuração abrange ritmo, janela, orçamento e desfechos dos botões. `config_version` sobe quando um desses valores muda de fato, e o `PATCH` usa a mesma trava do `start` | Definida pelo usuário no fechamento da F03.4-A; contrato aprovado na F03.4-A.2 |
| D29 | O worker confere `campaign.wa_provider` antes de cada POST. Divergência não chama o provedor: a linha volta à fila e a campanha pausa com `provider_mismatch` | Aprovada pelo Product Owner, F03.4-B1 |
| D30 | `budget_cap_usd` é limite efetivo durante a execução, conferido antes de cada POST contra o custo comprometido: `sending`, `sent`, `delivered`, `read`, `unknown` e qualquer linha com `wamid`. Custo máximo considera o fallback da 360dialog. Tudo é estimativa da tabela do sistema, não fatura | Aprovada pelo Product Owner, F03.4-B1 |
| D31 | `unknown` conta como possível envio no limite de 24 h e no frequency cap, a partir de `updated_at`, e nunca é reenviada. `failed` sem aceite não conta | Aprovada pelo Product Owner, F03.4-B1 |
| D32 | Exclusão mútua entre campanhas de marketing por contato: a reivindicação não pega marketing de quem já tem marketing em `sending` em outra campanha. A linha espera na fila, e a porta decide depois do resultado da primeira. Vale só com `MARKETING_FREQUENCY_CAP_DAYS > 0` | F03.4-B1, aprovada na revisão do usuário |
| D33 | `send_window_start` e `send_window_end` são hora local recorrente em `APP_TIMEZONE`, `HH:MM` ou `HH:MM:SS`, sem offset, com início inclusivo e fim exclusivo. `scheduled_at` é instante absoluto, ISO 8601 com fuso explícito; omitido significa início imediato, e passado é rejeitado. Offset na janela e `scheduled_at` sem fuso retornam 422 | Aprovada pelo Product Owner, F03.4-B2 |
| D34 | Proteção transacional do PATCH de configuração: todo PATCH com `rate_per_second`, `send_window_start`, `send_window_end`, `budget_cap_usd` ou `button_outcomes`, inclusive `null`, exige `expected_config_version`, inteiro estrito não negativo. A comparação ocorre sob o `FOR UPDATE`, antes de gravar. Versão divergente retorna 409 `campaign_config_changed`, no formato do `start`; ausente ou inválida retorna 422; nome e descrição não exigem versão; fora de draft segue 409 `campaign_not_draft`. Valor equivalente não sobe a versão nem audita. Não há sobrescrita automática: decidir pela alteração local é uma ação explícita, gravada com a versão exibida | Aprovada pelo Product Owner, F03.4-B3 |
| D35 | Horário local ambíguo, repetido no fim do horário de verão, é recusado, como o horário inexistente | Aprovada pelo Product Owner, F03.4-B4 |
| D36 | A confirmação do disparo exige digitar o nome da campanha | Aprovada pelo Product Owner, F03.4-B4 |
| D37 | Depois de um `start` confirmado, o assistente redireciona ao detalhe da campanha | Aprovada pelo Product Owner, F03.4-B4 |
| D38 | Idempotência da criação: `POST /campaigns` exige `Idempotency-Key` (UUID, não nulo) com escopo por `created_by`. Mesma chave e payload equivalente devolvem 200 com o estado atual; payload diferente devolve 409 `idempotency_key_conflict`; nenhuma repetição cria ou altera campanha. A chave e o snapshot pertencem ao usuário autenticado: logout voluntário limpa, expiração preserva para o mesmo usuário e outra conta nunca restaura | Aprovada pelo Product Owner, F03.5-A; exceção ao item 8 do prompt do F03.5 |

## A8. Requisitos órfãos e decisões pendentes

Itens do PRD sem fase responsável. **Nenhum foi retirado nem incluído nesta versão**: alterar escopo depende de aprovação. Até lá, ficam fora dos critérios de aceite.

| Requisito | O que falta | Menor correção proposta | Decisão |
|---|---|---|---|
| RF-01, US-01 | XLSX e view SQL do Arede; mapeamento por arrastar | CSV atende hoje (13.3). Tirar da Fase 1 ou criar tarefa depois do Q01 | Pendente |
| RF-09 | Exportação em PDF do funil | CSV no B11; PDF pela impressão do navegador ou fora da Fase 1 | Pendente |
| RF-11, US-07 | CRUD e submissão de templates | D6 já retirou do MVP; confirmar | Confirmar |
| RNF-04 | Chave D360 cifrada em repouso | D14 já retirou do MVP; confirmar | Confirmar |
| RNF-05 | Retenção de 24 meses, exportação e exclusão por titular | Acrescentar ao Q02 | Pendente |
| RF-06 | Ritmo padrão de 5 msg/s | Definir valor padrão do `.env` | Pendente |
| PRD 10.3 | Reprocessar evento com erro por endpoint administrativo | Acrescentar ao B12 ou ao F06 | Pendente |
| PRD risco 2 | Pausa automática se a taxa de bloqueio subir | Avaliar depois da primeira campanha real | Pendente |
| PRD 8 | Lint de template antes de submeter | Depende de RF-11 | Pendente |

**Também pendentes de confirmação do usuário:**

- Se os critérios Meta e 360dialog de B04, B05 e B08 foram executados. Sem evidência, seguem como ◐ e voltam no Q01.
- O prompt específico do F04.1 citado na tarefa de auditoria não está no repositório. O Prompt v1.2 foi reconstruído a partir da descrição da tarefa.

**Pendências técnicas registradas no fechamento do F04.1:**

- Acessibilidade: `components/ui/progress.tsx` não repassa corretamente o valor ao componente Radix, então a barra não expõe `aria-valuenow`. A correção deve ser avaliada na revisão de acessibilidade do F03.5.
- Os demais cenários integrados de cancelamento e estados excepcionais serão validados no E2-VAL.
- A API não expõe o motivo da espera (janela fechada ou limite de 24 h). A tela diz "Na fila para envio" sem inventar motivo; o detalhe entra no F06.

**Pendências registradas nos fechamentos do F03.2 e do F03.3:**

- **F03.5:** corrigir a idempotência da criação da campanha quando a resposta de `POST /campaigns` se perde. **Resolvida na F03.5-A** (`3fd68e9`, D38).
- **Antes do E2-VAL:** revisar a política de consentimento em `/contacts/import` e os efeitos posteriores da remoção de uma supressão.
- **Melhoria de UX, sem bloqueio:** apresentar o erro de upload quando ele ocorrer fora da Tela 2. Hoje a mensagem só aparece com a Tela 2 aberta; o relatório fica correto e a validação pode ser repetida.

**Registradas no fechamento da F03.4-A.2. Obrigatórias antes de habilitar disparos reais:**

- **Decisão pendente: teto de orçamento.** "O campo Teto de orçamento representa apenas uma validação da estimativa inicial ou um limite efetivo durante a execução?" Hoje o teto só é conferido contra a estimativa no `start`. A recomendação é garantir um limite efetivo, mas a implementação depende de auditoria do worker e das regras de contabilização de custos. Nada foi implementado. **Resolvida na F03.4-B1 (`39824e7`, D30): é um limite efetivo durante a execução.**
- **Verificação: janela de envio como horário local.** Confirmar a semântica da janela como horário local em `APP_TIMEZONE`, incluindo o tratamento de offsets. Hoje o offset enviado à API é descartado: `09:00:00-03:00` e `09:00:00Z` viram 09:00 local. **Resolvida na F03.4-B2 (`91e993d`, D33): a janela é hora local, e offset retorna 422.**

**Limitação registrada no fechamento da F03.4-A.2:** `config_version` protege os parâmetros persistidos da campanha, não todas as variáveis globais de ambiente. Uma mudança em `SEND_RATE_PER_SECOND`, `SEND_WINDOW_*`, `SEND_WINDOW_DAYS`, `MESSAGING_LIMIT_24H`, preços ou opções da 360dialog não gera `campaign_config_changed`, mesmo quando a campanha herda esses valores por ter o campo vazio.

**Registradas no fechamento da F03.4-B1:**

- **Orçamento é estimativa.** O limite usa a tabela de preços do sistema (`.env`), não valores efetivamente faturados.
- **Bloqueio conservador.** Linhas reivindicadas contam antes do POST; o bloqueio pode deixar orçamento disponível sem realizar novos envios.
- **Limite não aumenta depois do início.** Campanhas pausadas por orçamento não podem ter o limite aumentado nesta versão.

**Obrigatórias registradas no fechamento da F03.4-B1:**

- **A) Antes do E2-VAL:** corrigir linhas que expiram em `sending` antes do POST. Hoje elas viram `unknown` sem terem sido enviadas.
- **B) No B10:** reconciliar corretamente os timestamps de `unknown`. A linha confirmada precisa gravar `sent_at` e `last_marketing_sent_at`, senão o limite de 24 h e o frequency cap expiram no momento errado.
- **C) Antes do go-live:** revisar os scripts de envio manual e os controles operacionais do provedor. `scripts/send_test.py` chama o provedor sem passar pela porta final do worker.

**Registradas no fechamento da F03.4-B2:**

- **OpenAPI não expressa a proibição de offset.** `send_window_*` segue como `format: time`. A regra vale na validação e está no README; clientes gerados não a enxergam.
- **Entrada mais estrita.** Quem enviava offset na janela agora recebe 422. `scheduled_at` com espaço no lugar do `T` e timestamp numérico também são recusados.
- **`.env` com offset derruba o boot.** É proposital: antes, o erro só apareceria no worker.
- **Sem limite máximo de data.** `scheduled_at` muito distante é aceito.
- **Dias da semana são globais.** `SEND_WINDOW_DAYS` continua só no `.env`, e o `start` não compara o agendamento com a janela nem com os dias.
- **Campanha aguardando a janela.** Ela fica `running` sem enviar, e a API não expõe o motivo.
- **Mensagem de erro.** O detalhe do 422 traz o prefixo "Value error,", e a mensagem geral é genérica.
- **Validação integrada.** O caminho do agendamento fora da janela foi testado com API, `Scheduler` e `Sender` no banco de teste, sem subir o processo real do worker.

**Registradas no fechamento da F03.4-B3:**

- **Contrato mais estrito.** Cliente externo que envie campo de configuração sem versão passa a receber 422. No repositório, só o assistente usa esse PATCH.
- **Sugestão conta como alteração.** Na primeira validação, a classificação sugerida para os botões é gravada uma vez. Se outra aba já tiver gravado, ela aparece em "Sua alteração" no conflito, mesmo sem edição manual.
- **"Manter minha alteração" grava `button_outcomes` inteiro, não por botão.** A comparação fica na tela, mas um Opt-out de outra aba só sobrevive se o operador recusar a substituição.
- **Upload não confere a configuração.** Validar sem alteração de desfecho continua permitido durante um conflito; a Tela 3 bloqueia até confirmar. A lista segue protegida por `recipients_version`.
- **409 sem conseguir reler a campanha.** Aparece o erro com "Tentar de novo" no lugar do formulário. A alteração continua guardada e nada é enviado.
- **Rascunho antigo, sem base gravada.** Ao ser retomado, aparece como conflito e exige decisão. É proposital.
- **Opt-out por botão customizado.** Até o B10, a classificação manual depende de `button_outcomes`.
- **Validação em duas abas.** Foi feita por script temporário, fora do repositório. O E2E automatizado segue no F03.5.

**Registradas no fechamento da F03.4-B4:**

- **Janela padrão não detalhada pela API.** Quando a janela vem do ambiente, a interface apresenta "Padrão do sistema", porque a API não expõe seus valores efetivos. Os dias de envio também não são informados.
- **Foco de retorno nos demais `ConfirmDialog` não verificado.** O `ConfirmDialog` também abre sem `DialogTrigger`, então pode perder o foco ao fechar, como o `StartDialog` perdia. Isso não foi medido nem corrigido.
- **Texto "Close" ainda presente em `components/ui/sheet.tsx`.** A correção alcançou só `components/ui/dialog.tsx`.
- **Trava do `ConfirmDialog` nos demais fluxos.** Pausar, retomar, opt-out de contato e remoção de supressão recebem a correção, mas ela foi provada só no teste do componente, não nesses fluxos no navegador.
- **Falha ao descartar.** Na Tela 3, o diálogo fica aberto para nova tentativa; em `CampaignActions` e `ResumeChoice`, ele fecha. Não há perda de estado.
- **Cobertura das recusas.** No navegador, `campaign_not_draft`, `recipients_changed` e `campaign_config_changed` vieram da API. `scheduled_in_past`, `budget_exceeded`, `no_valid_recipients` e `template_*` foram cobertos no Vitest, com stub que imita as regras reais.
- **Sem worker na validação.** A saída real da fila não foi exercitada: a campanha fica `running` com os destinatários em `queued`.
- **Mutações.** As 29 mutações rodaram antes das correções finais e não foram repetidas depois delas; a suíte completa foi.
- **Validação no navegador.** Foi feita por scripts temporários, fora do repositório. O E2E automatizado segue no F03.5.

**Registradas no fechamento da F03.4-B5 e do F03.4:**

- **O F03.4 encerrado não autoriza disparos reais.** Toda a validação foi em mock, sem worker e sem credencial real. Disparo real continua dependendo das pendências de F03.5, E2-VAL, B10 e go-live, que seguem abertas, e de autorização explícita.
- **Revisão obrigatória antes de habilitar o consumo de `button_outcomes` no B10: perda da classificação manual de Opt-out.** Quando a troca de arquivo muda o conjunto de botões, `buttonsSignature` descarta as escolhas de desfecho. A perda aparece na Tela 2, mas um Opt-out manual em botão customizado pode cair sem que o operador perceba. Ver também o aviso no B10.
- **Cobertura das recusas, atualizando o registro da F03.4-B4.** `scheduled_in_past`, `budget_exceeded` e a recusa por template alterado ou pausado vieram agora da API real no navegador; `no_valid_recipients`, de chamada direta à API.
- **Sobretaxa.** O aviso foi verificado com o `surcharge_note` controlado em stub local, sem provedor real. A geração real da nota fica nos testes do backend. Durante uma nova consulta da mesma versão, inclusive nas repetições depois de erro, a estimativa anterior continua na tela com a confirmação bloqueada; ela sai quando a consulta falha ou quando a versão muda.
- **Horário recusado.** A API não informa o próprio relógio. Depois de uma recusa, só o horário recusado serve de referência: um horário posterior a ele, ainda vencido no servidor, passa pela tela e a API recusa de novo, sempre em novo clique.
- **Mesmo defeito em outra mensagem.** `budget_limit_reached` (`campaigns.py`) ainda mostra o `Decimal` cru. Fica fora do assistente e não foi alterado na correção mínima.
- **Tela 3 lista só os botões com desfecho definido.**
- **Preview carrega a URL de imagem do CSV direto no navegador do operador.**
- **"Removidos" conta linhas,** inclusive as ignoradas.
- **Horário de verão histórico.** Coberto por `timezone.test`, não pela interface.
- **RNF-08 não cronometrado.** O limite de 5 minutos e a repetição com `WA_PROVIDER=meta` seguem no F03.5.
- **Sem worker na validação.** A saída real da fila não foi exercitada: campanhas `running` com destinatários `queued` não representam entrega.
- **Mutações.** Não foram repetidas na F03.4-B5; a suíte completa foi.
- **Validação no navegador.** Foi feita por scripts temporários, fora do repositório. O E2E automatizado segue no F03.5.

**Registradas no fechamento da F03.5-A:**

- **A F03.5-A concluída não encerra o F03.5 nem autoriza disparos reais.** O F03.5 segue parcial até a F03.5-C. As pendências de F03.5, E2-VAL, B10 e go-live continuam obrigatórias, e toda a validação foi em mock, sem worker e sem nenhuma mensagem enviada.
- **Obrigatório na F03.5-B: respeitar o limite de login.** `POST /auth/token` aceita 5 tentativas a cada 60 segundos (`LOGIN_MAX_ATTEMPTS`, `LOGIN_WINDOW_SECONDS`). O roteiro manual da F03.5-A recebeu 429 por concentrar logins nesse intervalo, e nenhuma falha de produto foi envolvida. Os testes automatizados devem reaproveitar a sessão autenticada e reservar o login real aos cenários que o exercitam, sem alterar as regras de autenticação nem criar exceção para o ambiente de teste.
- **Fechar a aba perde a chave.** Uma nova aba é outra intenção e cria outra campanha. O rascunho órfão fica visível em `/campanhas`, cancelável, sem enviar nada.
- **Descartar não cancela.** Sem id confirmado, não há campanha que se possa cancelar. Se a tentativa tinha sido gravada, o rascunho continua no servidor, e uma nova criação gera uma segunda campanha. A confirmação avisa disso.
- **Resíduo depois da expiração.** Nome, descrição e mapeamento ficam no `sessionStorage` até outra conta abrir o assistente, a mesma conta retomar ou a aba fechar. Não aparecem na interface para outra conta, e o armazenamento não guarda CSV, telefones, token nem e-mail.
- **Snapshot anterior ao formato 3 é descartado.** Ele não tem dono, então uma aba aberta antes desta versão perde a retomada. O rascunho continua em `/campanhas`.
- **Aba duplicada copia a chave.** O desenho cobre o caso, com a mesma campanha ou o 409, mas não foi testado.
- **Aba com versão antiga do frontend** recebe 422 até recarregar: a chave é obrigatória.
- **Ids com lacunas.** Cada repetição consome a sequência de `campaigns`, sem efeito funcional.
- **A chave não expira,** e não há CHECK ligando `creation_key` a `creation_fingerprint`: as duas colunas só são gravadas juntas, pelo `create_idempotent`.
- **Mudar a representação do fingerprint** faz uma repetição em andamento durante o deploy cair em 409, nunca em duplicata. Um teste fixa o valor esperado.
- **Repetições também são auditadas.** Cada POST repetido ou recusado grava `campaign.create_replayed` ou `campaign.create_conflict`; `campaign.create` continua único.
- **Validação no navegador.** Foi feita por scripts temporários, fora do repositório, em duas execuções. A correção posterior foi só em um teste, e o navegador não foi repetido depois dela. O E2E automatizado segue na F03.5-B.

<p style="break-after: avoid"><strong>Obrigatórias na F03.4-B4, registradas no fechamento da F03.4-B2:</strong></p>

- **A)** Rejeitar horários locais inexistentes, incluindo casos históricos de horário de verão. `saoPauloLocalToIso` pode normalizá-los em silêncio; o `ScheduleField` deve converter o instante de volta ao fuso de origem e rejeitar diferenças.
- **B)** Exibir corretamente o horário agendado no fuso `America/Sao_Paulo`.
- **C)** Explicar quando a campanha está aguardando a abertura da janela de envio.
- **D)** Não converter horários locais usando interpretações implícitas de `new Date()`.

As quatro foram cumpridas na F03.4-B4 (`26c37fb`).

## A9. O que mudou da v1.1 para a v1.2

**Acrescentado:** painel de status; Parte A; prompts v1.2 de F03.2, F03.3, F03.4, F03.5, F04.1, E2-VAL, B09–B12, F05, F06 e Q01–Q03; apêndices 13.5 e 13.6; Parte C.

**Preservado:** todo o texto da v1.1, inclusive prompts concluídos, com verificação automática palavra a palavra.

**Reclassificado:** B04, B05, B08 e F04 como ◐.

**Reorganizado:** o Markdown agora tem títulos e blocos separados por tarefa, em vez de um único bloco.

**Não mudou:** arquitetura, stack, fases, escopo do PRD, regras do CLAUDE.md, ordem B09 → Q03.

<div class="pagebreak"></div>

# Parte B — Plano completo

Numeração original da v1.1. Prompts e textos originais estão nos blocos monoespaçados.


## Capa e sumário da v1.1

````text
Plano de construção + Prompts para o Claude Code
Disparador de Campanhas WhatsApp · Pulso / Cluster · v1.1
    Data: 29/10/2026 · Responsável técnico: Victor Freitas Base: PRD v1.0 (28/10/2026) + revisão de
    primeiros princípios de 29/10/2026 (seção 3). Stack: Python 3.12 · FastAPI · PostgreSQL 16 · React +
    TypeScript (Vite) Estratégia: construir tudo em sandbox, sem contratar a 360dialog. O go-live é só uma
    troca de configuração (seção 11).

Sumário
      1. Como usar este documento
      2. Dá para construir em sandbox sem a 360dialog? Sim — e por quê
      3. Decisões de arquitetura v1.1 (prevalecem sobre o PRD)
      4. O PRD decomposto em conceitos centrais
      5. Ordem de execução dos prompts
      6. Preparação manual antes do primeiro prompt (Fase 0 sandbox)
      7. Etapa 1 — Backend: fundação e envio em massa (B00–B08)
      8. Etapa 2 — Frontend: disparo pela interface (F01–F04)
      9. Etapa 3 — Backend: webhook, funil e inbox (B09–B12)
    10. Etapa 4 — Frontend: funil ao vivo, inbox e saúde (F05–F06)
    11. Etapa 5 — Qualidade, operação e go-live (Q01–Q03)
    12. Fase 2 — Inteligência da conversa (P2-01–P2-04, não executar agora)
    13. Apêndices: erros, payloads, CSV, glossário
````

## 1. Como usar este documento

````text
  1. Faça a preparação manual da seção 6 (≈ 1 hora): credenciais de teste da Meta, ngrok, ferramentas.
  2. Crie a pasta do projeto e copie para docs/ os três arquivos de referência: o PRD (PDF), o fluxograma
     (.md) e este arquivo.
  3. Abra o terminal na raiz do projeto e rode claude .
  4. Cole um prompt por vez, na ordem da seção 5. Cada prompt está num bloco que começa com
     ~~~~text ; copie só o conteúdo de dentro.

  5. Quando o Claude Code terminar, rode os comandos do quadro "Como validar (você)" daquele prompt.
  6. Se estiver tudo certo, faça commit ( git add -A && git commit -m "B04: camada de provedores" ) e rode
     /clear no Claude Code antes do próximo prompt. O CLAUDE.md é relido automaticamente, então o

     contexto do projeto não se perde.
  7. Se algo falhar, cole o erro no mesmo chat e peça a correção dentro do escopo daquele prompt. Não
     pule etapas.

Dica: nos prompts grandes (B07, B08, B10, F03), ative o modo de planejamento do Claude Code
(Shift+Tab) para ele mostrar o plano antes de escrever código. Aprove o plano e só então deixe
implementar.
````

## 2. Dá para construir em sandbox sem a 360dialog? Sim — e por quê

````text
O raciocínio de primeiros princípios
O que o sistema precisa provar na Fase 1 se resume a quatro perguntas:
      1. Monto o payload certo de um template (Meta Cloud API)?
      2. Envio em massa sem duplicar, respeitando limites e tratando erros?
      3. Recebo e interpreto os webhooks (status e respostas)?
      4. Calculo o funil corretamente?
Nenhuma dessas quatro perguntas depende da 360dialog. A 360dialog é só uma "tomada" diferente para a
mesma Cloud API: muda a URL base e o cabeçalho de autenticação, e o payload é idêntico. Por isso
construímos atrás de uma interface WhatsAppProvider com três implementações e testamos cada camada no
ambiente certo.

Três camadas de sandbox
  Camada               O que é                                  Custo Valida                              Não valida
  1. mock (no          Provedor falso que devolve wamid e       Zero   Fila, worker, idempotência,        Formato real da
  nosso código)        dispara webhooks simulados                      retries, webhook, funil, UI, com   Meta (isso a
                       (entregue, lida, falha 131049/131026,           milhares de mensagens e de         camada 2 cobre)
                       respostas, opt-out)                             forma repetível
  2. meta              Cloud API oficial, com número de         Zero   Payload real, erros reais,         Volume, limites
  (número de           teste gratuito para até 5                       templates reais ( hello_world ),   reais de produção,
  teste do app de      destinatários                                   webhooks reais com assinatura      coexistência
  vocês)
  3. d360              Sandbox gratuito da 360dialog (só        Zero   Cabeçalho D360-API-KEY ,           Marketing
  sandbox              envia para o seu próprio número,                cadastro de webhook na             Messages API,
                       máx. 200 mensagens, 3 templates                 360dialog                          coexistência,
                       fixos)                                                                             cobrança

O que só será validado no go-live (com a 360dialog contratada)
         Coexistência com o número da loja.
         Envio por /marketing_messages , a Marketing Messages API (exige aceitar os termos no portfólio da
         Meta).

         Limite real de mensagens/24h, qualidade do número e erro 131049 em escala.
         Cobrança real (saldo pré-pago em USD) e Basic Auth no webhook do número real.
Conclusão: comece hoje. ~95% do código fica pronto e testado em sandbox. O go-live (prompt Q03) é
configuração mais um teste de fumaça.
````

## 3. Decisões de arquitetura v1.1 (prevalecem sobre o PRD)

````text
#      Decisão                                                Por quê (primeiro princípio)
D1     Provedor plugável WA_PROVIDER = mock \| meta \|        A capacidade de enviar é a mesma Cloud API; só a
       d360                                                   "tomada" muda. Sandbox hoje, 360dialog amanhã, Meta
                                                              direta no futuro.
D2     A fila é a própria tabela campaign_recipients (não     Cada destinatário é a unidade de trabalho. Duas tabelas
       existe send_jobs )                                     para o mesmo estado geram inconsistência. Com FOR
                                                              UPDATE SKIP LOCKED o Postgres resolve concorrência.

D3     Um endpoint de webhook /webhooks/whatsapp com          A 360dialog não assina webhooks, mas aceita Basic Auth
       autenticação por provedor (Meta: HMAC X-Hub-           no cadastro. A Meta assina com o App Secret.
       Signature-256 ; 360dialog: Basic Auth; mock: token)

D4     Marketing pela 360dialog vai para                      Desde 01/01/2026 a 360dialog cobra +7% no marketing
       /marketing_messages , com fallback para /messages      enviado por /messages . Por /marketing_messages não
                                                              há sobretaxa, e o payload é o mesmo.
D5     Custos em USD, tabela no .env , conversão para BRL     A 360dialog cobra mensagens em USD/EUR (sem BRL)
       configurável                                           por saldo pré-pago.
D6     Templates são criados no WhatsApp Manager / Hub; o     Com ~100 mensagens/dia são poucos templates; um
       sistema só sincroniza                                  CRUD via API é escopo sem retorno no MVP.
D7     Frontend atualiza por polling (5 s), sem WebSocket     100 mensagens/dia não justificam infraestrutura de tempo
                                                              real.
D8     Contato é casado pelo wa_id devolvido no envio, com    No Brasil o wa_id pode vir sem o 9º dígito. Casar só pelo
       variantes do 9º dígito para números BR                 telefone digitado quebra a atribuição de respostas.
D9     ngrok (grátis, domínio fixo) para expor o webhook em   O túnel rápido do Cloudflare muda de URL a cada reinício.
       desenvolvimento
D10    Testes nunca chamam APIs reais (respx ou mock) e       Teste que gasta mensagem real ou depende de internet é
       usam o banco disparador_test                           frágil e caro.
D11    Worker separado da API: python -m                      O envio não pode depender de requisição HTTP. Reiniciar
       app.workers.run com três laços (agendador, envio,      a API não interrompe campanha.
       processador de eventos)
D12    Datas em UTC no banco; janela de envio em              Evita bugs de fuso e de horário de verão.
        America/Sao_Paulo

D13    Desfecho dos botões é definido por campanha            Lição da campanha Bodytech: "quero as fotos" ≠ "quero
       ( button_outcomes )                                    o produto". O significado do botão depende da
                                                              campanha.
D14 Sem chave de criptografia no MVP                          As chaves de API ficam no .env , não no banco. Segredo
                                                              sem uso é risco sem benefício.
````

## 4. O PRD decomposto em conceitos centrais

````text
Cada requisito do PRD foi reduzido ao conceito que ele realmente exige. Cada conceito vira um prompt.
  PRD (seção / requisito)                    Conceito central                                                          Prompt
  Stack, RNF-07, estrutura do                Ambiente reprodutível: um comando sobe o banco, um comando roda           B00, B01
  repositório                                testes
  Apêndice B (modelo de dados)               O banco é a fonte da verdade e a fila                                     B02
  RF-15, RF-16                               Quem fez o quê: autenticação, papéis, auditoria                           B03
  §10 arquitetura, D1, D4                    Toda conversa com o WhatsApp passa por uma interface; erro tem            B04
                                             "tipo de reação"
  RF-03, RF-11, §8 templates                 Mensagem proativa = template aprovado + parâmetros válidos                B05
  RF-01, RF-02, RF-12                        Identidade do contato = telefone normalizado + wa_id ; opt-out é          B06
                                             global
  US-01–03, RF-04, RF-05, RF-13,             Campanha é uma máquina de estados; só entra na fila o que é válido        B07
  RF-14
  US-04, RF-06, RNF-02, §10.2                Envio idempotente, com ritmo controlado e reação por tipo de erro         B08
  RF-07, RNF-01, §10.3                       Webhook é um log imutável de eventos: grava primeiro, processa            B09
                                             depois
  RF-08, §8 (131049/131026)                  Status só avança; eventos chegam fora de ordem e repetidos                B10
  §9 métricas, US-05, RF-09                  O denominador é "entregues"; custo real vem do webhook                    B11
  US-06, RF-10, janela de 24h                Texto livre só com janela aberta                                          B12
  RNF-08 (≤ 3 telas, ≤ 5 min)                Do CSV ao disparo sem ajuda                                               F01–F04
  US-05, US-06                               Ver o funil ao vivo e responder clientes                                  F05, F06
  RNF-06, §13 riscos                         Operação: saúde, alertas, backup, go-live                                 Q01–Q03
  US-20–25                                   Inteligência da conversa (Fase 2)                                         P2-01–P2-
                                                                                                                       04
````

## 5. Ordem de execução dos prompts

````text
  Etapa                 Prompts                                    Resultado ao final
  1. Backend:           B00 → B01 → B02 → B03 → B04 →              Campanha em massa enviada pela API (Swagger/curl) com o
  enviar                B05 → B06 → B07 → B08                      mock e com o número de teste da Meta
  2. Frontend:          F01 → F02 → F03 → F04                      Do CSV ao disparo pela interface; acompanhamento do envio
  enviar
  3. Backend:           B09 → B10 → B11 → B12                      Webhook recebendo status e respostas; funil corrigido; inbox
  escutar
  4. Frontend:          F05 → F06                                  Funil ao vivo, inbox com janela de 24h, tela de saúde
  escutar
  5. Operação           Q01 → Q02 → Q03                            Teste ponta a ponta, hardening, troca para a 360dialog

  Etapa                 Prompts                                 Resultado ao final
  Fase 2                P2-01 → P2-04                           Só depois do go-live

Estimativa com dedicação parcial: Etapas 1–2 ≈ 7–8 dias úteis; Etapas 3–4 ≈ 5 dias; Etapa 5 ≈ 2–3 dias.
````

## 6. Preparação manual antes do primeiro prompt (Fase 0 sandbox)

````text
6.1 Ferramentas na sua máquina (Linux)
          Python 3.12+, python3 -m venv disponível
          Node.js 20 LTS ou mais recente + npm
          Docker + Docker Compose
          Git
          ngrok (instalado e autenticado)
          Claude Code funcionando no terminal

6.2 Credenciais de teste da Meta (grátis, no app que vocês já têm)
  Credencial            Onde pegar                                                     Variável
  App ID e App          developers.facebook.com/apps → seu app → Configurações →       META_APP_ID ,
  Secret                Básico                                                         META_APP_SECRET

  Phone Number          App → WhatsApp → API Setup                                     META_PHONE_NUMBER_ID ,
  ID e WABA ID de                                                                      META_WABA_ID
  teste
  Até 5                 API Setup → campo "To" → Manage phone number list              — (anote os números)
  destinatários de
  teste
  Token                 business.facebook.com → Configurações do negócio → Usuários    META_ACCESS_TOKEN
  permanente            do sistema → criar usuário admin → atribuir o app e a conta
                        WhatsApp → Gerar token com whatsapp_business_messaging e
                        whatsapp_business_management , sem expiração

  Verify token do       Você inventa (string longa aleatória)                          META_WEBHOOK_VERIFY_TOKEN
  webhook

Teste antes de começar: na tela API Setup, envie o hello_world para o seu número. Se chegar, as credenciais
estão boas.

    Problema comum no Brasil: o erro 131030 ("recipient not in allowed list") ao enviar para o número de
    teste. Tente o mesmo número com e sem o 9º dígito. A lista de destinatários permitidos guarda o wa_id ,
    que pode estar sem o 9.

6.3 Sandbox da 360dialog (opcional, mas recomendado)
      1. Pelo WhatsApp do seu celular, envie START para +49 30 609859535.

      2. Você recebe a chave de teste → D360_API_KEY .
      3. No sandbox use D360_BASE_URL=https://waba-sandbox.360dialog.io e
         D360_MESSAGES_PATH=/v1/messages .

      4. Lembre: no máximo 200 mensagens, só para o seu número, 3 templates fixos. Use com moderação.

6.4 ngrok
      1. Crie a conta em dashboard.ngrok.com e copie o authtoken → NGROK_AUTHTOKEN .
      2. Rode ngrok config add-authtoken <token> .
      3. Em Domains, anote o domínio fixo grátis → WEBHOOK_PUBLIC_URL=https://<seu-dominio> .

6.5 Estrutura inicial

   mkdir -p ~/projetos/disparador-whatsapp/docs && cd ~/projetos/disparador-whatsapp
   # copie para docs/: PRD_Disparador_WhatsApp_Pulso_Cluster.pdf, fluxograma_disparador_whatsapp.md,
   PROMPTS_CLAUDE_CODE.md
   claude
````

## 7. Etapa 1 — Backend: fundação e envio em massa (B00–B08)

### B00 — Repositório, CLAUDE.md, Docker e Makefile

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

Objetivo: criar o esqueleto do monorepo e as regras permanentes do projeto ( CLAUDE.md ), que o Claude Code relê em toda sessão. Conceitos: ambiente reprodutível; regras explícitas evitam que a IA "assuma" coisas erradas; o banco de testes é separado do banco de dev.

<div class="evidence"><strong>Evidência:</strong> <code>f2dd836</code>. Makefile, <code>docker-compose.yml</code>, CLAUDE.md, README.</div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1, executado)

````text
Você é um engenheiro sênior Python/TypeScript. Vamos construir do zero o "Disparador WhatsApp
Pulso/Cluster".
Os documentos de referência estão em docs/: o PRD (PDF), o fluxograma (fluxograma_disparador_whatsapp.md)
e o plano PROMPTS_CLAUDE_CODE.md. A seção 3 do plano ("Decisões de arquitetura v1.1") prevalece sobre o
PRD. Leia a seção 2, 3 e 4 do PROMPTS_CLAUDE_CODE.md antes de começar.

TAREFA B00 — Criar a fundação do repositório. NÃO escreva código de aplicação ainda.

1) Estrutura de pastas na raiz:
    - backend/       (vazio por enquanto, com um README.md curto)
    - frontend/      (vazio por enquanto, com um README.md curto)
    - docs/          (já existe; crie docs/README.md listando os documentos)
    - infra/postgres/init/01-create-test-db.sql             → cria o banco "disparador_test" se não existir (owner =
usuário do POSTGRES_USER)

2) docker-compose.yml na raiz, apenas com o serviço "db":
    - image postgres:16-alpine, container_name disparador-db

    - variáveis POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB vindas por interpolação (${POSTGRES_USER:-
disparador} etc.)
    - porta ${POSTGRES_PORT:-5432}:5432, volume nomeado pgdata, monta infra/postgres/init em /docker-
entrypoint-initdb.d
    - healthcheck com pg_isready
    O compose será executado com: docker compose --env-file backend/.env up -d db

3) Makefile na raiz com alvos (use .PHONY e comentários):
    db-up, db-down, db-logs, db-psql,
    venv (cria backend/.venv e instala requirements + requirements-dev),
    api (uvicorn app.main:app --reload --port 8000, rodando dentro de backend/),
    worker (python -m app.workers.run, dentro de backend/),
    migrate (alembic upgrade head), migration (alembic revision --autogenerate -m "$(m)"),
    test (pytest), lint (ruff check . && ruff format --check . && mypy app),
    fmt (ruff format . && ruff check --fix .),
    fe-install, fe-dev, fe-build, fe-test (dentro de frontend/),
    ngrok (ngrok http 8000).
    Todos os alvos do backend devem usar o python de backend/.venv.

4) .gitignore na raiz cobrindo Python (.venv, __pycache__, .pytest_cache, .mypy_cache, .ruff_cache,
.coverage, htmlcov), Node (node_modules, dist), arquivos .env (mas NÃO .env.example), .DS_Store, *.log e
a pasta backend/var/.

5) CLAUDE.md na raiz com EXATAMENTE este conteúdo (pode corrigir só formatação):

```markdown
# Disparador WhatsApp — Pulso / Cluster

## O que é
Sistema que dispara campanhas de WhatsApp em massa, personalizadas por contato, pela API oficial
(WhatsApp Cloud API), e mede o funil (enviadas → entregues → respostas → interesse → venda).
Fase 1 = disparo + webhook + funil + inbox. Fase 2 = inteligência de conversa (NÃO implementar sem pedido
explícito).
Documentos: docs/PRD_Disparador_WhatsApp_Pulso_Cluster.pdf, docs/fluxograma_disparador_whatsapp.md,
docs/PROMPTS_CLAUDE_CODE.md (a seção 3 "Decisões v1.1" prevalece sobre o PRD).

## Stack
- backend/: Python 3.12, FastAPI, SQLAlchemy 2 (async) + asyncpg, Alembic, Pydantic v2 + pydantic-
settings, httpx, PostgreSQL 16. venv em backend/.venv; dependências em requirements.txt e requirements-
dev.txt.
- frontend/: React + TypeScript (Vite), TanStack Query, React Router, Tailwind + shadcn/ui, React Hook
Form + Zod, Papaparse, Recharts.
- Dev: docker compose (só Postgres), ngrok para expor o webhook.

## Comandos
make db-up · make venv · make migrate · make api · make worker · make test · make lint · make fe-dev ·
make ngrok

## Arquitetura (resumo)
- app/providers: interface WhatsAppProvider + implementações mock | meta | d360 (WA_PROVIDER no .env).
- A fila é a tabela campaign_recipients (FOR UPDATE SKIP LOCKED). Não existe tabela send_jobs.

- Webhook: POST /webhooks/whatsapp grava o corpo bruto em webhook_events e responde 200; o worker
processa depois.
- Worker separado (python -m app.workers.run) com laços: agendador, envio, processador de eventos,
heartbeat.

## Regras invioláveis
1. Nunca commitar segredos. Toda config vem de app/core/config.py (Settings). Toda variável nova entra no
backend/.env.example com comentário em português.
2. Testes nunca chamam APIs reais (use respx ou o MockProvider) e usam o banco de TEST_DATABASE_URL.
3. Toda chamada HTTP ao WhatsApp passa por app/providers. Proibido usar httpx para Meta/360dialog fora
dessa pasta.
4. Envio idempotente: no máximo 1 envio por (campaign_id, contact_id). Linha presa em 'sending' além do
limite vira 'unknown' e NUNCA é reenviada automaticamente; é reconciliada pelo webhook
(biz_opaque_callback_data).
5. Webhook: gravar bruto e responder 200 em < 100 ms; nada de regra de negócio no request.
6. Status de entrega só avança (sent < delivered < read). Evento fora de ordem ou repetido não regride
nem duplica.
7. Datas em UTC no banco (timestamptz). Janela de envio calculada em America/Sao_Paulo (APP_TIMEZONE).
8. Código, nomes de tabelas e de variáveis em inglês. Textos de UI e mensagens de erro ao usuário em
português do Brasil.
9. Tipagem completa (mypy), ruff sem erros, pytest verde antes de dizer que terminou.
10. Ao terminar cada tarefa: liste arquivos criados/alterados, comandos para validar e pendências. Não
avance para a próxima tarefa sem pedido.
11. Se algo estiver ambíguo ou conflitar com o PRD/plano, PERGUNTE antes de implementar.

## Regras do WhatsApp que o código respeita
- Fora da janela de 24h só sai template APROVADO; texto livre só com janela aberta.
- Limite de contatos únicos por 24h (MESSAGING_LIMIT_24H, começa em 250).
- 131049 → reagendar após ≥ 24h, uma única vez. 131026 e 131050 → suprimir contato. 130429, 131056, 5xx e
timeout → backoff exponencial.
- Parâmetros de template sem \n, \t ou 4+ espaços seguidos (sanitizar).
- Opt-out (botão "Parar promoções" ou palavras SAIR/PARAR/STOP/CANCELAR/DESCADASTRAR) → supressão global
imediata.
- Números BR: o wa_id pode vir sem o 9º dígito. Guardar o wa_id da resposta de envio e casar contato por
ele (com variantes BR).
- Marketing pela 360dialog vai para /marketing_messages (sem sobretaxa); fallback /messages (+7%).

## Funil (definições oficiais)
- enviadas = aceitas pela API (têm wamid)
- entregues = delivered (ÚNICA métrica comparada com enviadas)
- leitura mínima = read OU respondeu (indicativo, fora da cadeia de conversão)
- respostas, interesse, rejeição, opt-out, vendas = sobre entregues; interesse também sobre respostas
- custo real = soma do pricing dos webhooks; custo estimado = tabela de preços do .env
```

6) README.md na raiz: o que é o projeto, pré-requisitos (Python 3.12, Node 20+, Docker, ngrok), passo a
passo de primeira execução (cp backend/.env.example backend/.env; make db-up; make venv; make migrate;
make api; make worker; make fe-dev) e onde estão os docs. Marque com "(disponível após B01/F01)" o que
ainda não existe.

7) git init (se ainda não houver), branch main, e um commit "B00: fundação do repositório".

Critérios de aceite:
- docker compose --env-file backend/.env.example up -d db sobe o Postgres saudável e existem os bancos
"disparador" e "disparador_test".
- make -n de cada alvo mostra o comando esperado.
- CLAUDE.md existe com o conteúdo acima.
Ao final, mostre a árvore de pastas e os comandos para eu validar.
````

**Texto original: validação**

````text
Como validar (você):

   docker compose --env-file backend/.env.example up -d db              # B01 cria o .env.example; até lá use variáveis
   padrão
   docker exec -it disparador-db psql -U disparador -c "\l"             # deve listar disparador e disparador_test

    Se o backend/.env.example ainda não existir, rode só docker compose up -d db ; os valores padrão do
    compose funcionam.
````


### B01 — Backend: esqueleto FastAPI, configuração, .env.example e requirements

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

Objetivo: API que sobe, lê toda a configuração tipada, conecta no Postgres e tem testes rodando. Conceitos: a configuração é um contrato (Settings valida tudo no boot, não no meio de uma campanha); o venv isola dependências; o .env.example é a documentação viva das chaves.

<div class="evidence"><strong>Evidência:</strong> <code>8b8c0a3</code>. <code>app/core/config.py</code>, <code>/health</code>, <code>test_config</code>, <code>test_health</code>.</div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1, executado)

````text
TAREFA B01 — Esqueleto do backend FastAPI. Leia CLAUDE.md antes.

1) backend/requirements.txt (produção) — use versões estáveis atuais com limite inferior (>=), sem
pinagem exata:
    fastapi, uvicorn[standard], pydantic>=2, pydantic-settings, sqlalchemy[asyncio]>=2.0, asyncpg,
alembic,
    httpx, tenacity, phonenumbers, python-multipart, pyjwt, pwdlib[argon2], structlog, orjson, tzdata
    backend/requirements-dev.txt: -r requirements.txt, pytest, pytest-asyncio, pytest-cov, respx, ruff,
mypy, faker, types-python-dateutil (se necessário)
    Depois de instalar, gere backend/requirements.lock.txt com pip freeze (documente no README que é o
snapshot exato).

2) backend/pyproject.toml com configuração de:
    - ruff (line-length 110, target py312, regras E,F,I,UP,B,SIM,ASYNC)
    - mypy (strict razoável: disallow_untyped_defs=true, plugins pydantic)
    - pytest (asyncio_mode = "auto", testpaths = ["tests"])

3) backend/.env.example com EXATAMENTE estas chaves, agrupadas e comentadas em português (ajuste só os
comentários):

```dotenv
# ================= APLICAÇÃO =================
APP_ENV=development                            # development | test | production
APP_NAME=disparador-whatsapp

APP_BASE_URL=http://localhost:8000             # URL interna da API
FRONTEND_ORIGIN=http://localhost:5173
LOG_LEVEL=INFO
APP_TIMEZONE=America/Sao_Paulo

# ================= BANCO (Postgres via docker compose) =================
POSTGRES_USER=disparador
POSTGRES_PASSWORD=troque-esta-senha
POSTGRES_DB=disparador
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
DATABASE_URL=postgresql+asyncpg://disparador:troque-esta-senha@localhost:5432/disparador
TEST_DATABASE_URL=postgresql+asyncpg://disparador:troque-esta-senha@localhost:5432/disparador_test

# ================= SEGURANÇA =================
JWT_SECRET=gere-com: python -c "import secrets;print(secrets.token_hex(32))"
JWT_EXPIRES_MINUTES=720
ADMIN_EMAIL=victor@exemplo.com
ADMIN_PASSWORD=troque-esta-senha
ADMIN_NAME=Victor Freitas

# ================= PROVEDOR WHATSAPP =================
WA_PROVIDER=mock                               # mock | meta | d360
WA_BUSINESS_PHONE=5521900000000                # número remetente (referência/exibição)

# --- Meta Cloud API direta (número de TESTE do app agora) ---
META_GRAPH_BASE_URL=https://graph.facebook.com
META_GRAPH_VERSION=v24.0
META_APP_ID=
META_APP_SECRET=
META_ACCESS_TOKEN=
META_PHONE_NUMBER_ID=
META_WABA_ID=
META_WEBHOOK_VERIFY_TOKEN=
META_USE_MARKETING_MESSAGES_API=false
META_IS_TEST_NUMBER=true                       # true enquanto usar o número de teste do app

# --- 360dialog (sandbox agora; produção no go-live) ---
# sandbox:     D360_BASE_URL=https://waba-sandbox.360dialog.io         e   D360_MESSAGES_PATH=/v1/messages
# produção: D360_BASE_URL=https://waba-v2.360dialog.io                 e   D360_MESSAGES_PATH=/messages
D360_BASE_URL=https://waba-sandbox.360dialog.io
D360_MESSAGES_PATH=/v1/messages
D360_API_KEY=
D360_USE_MARKETING_MESSAGES_API=true
D360_MM_FALLBACK_TO_MESSAGES=true

# ================= WEBHOOK =================
WEBHOOK_PUBLIC_URL=https://seu-dominio.ngrok-free.app
WEBHOOK_BASIC_USER=disparador
WEBHOOK_BASIC_PASS=gere-um-segredo-longo
WEBHOOK_MAX_BODY_BYTES=1048576

NGROK_AUTHTOKEN=

# ================= MOCK (simulação local) =================
MOCK_EMIT_WEBHOOKS=false                       # ligue (true) a partir do B09/B10, quando o endpoint de webhook
existir
MOCK_WEBHOOK_TARGET=http://localhost:8000/webhooks/whatsapp
MOCK_WEBHOOK_DELAY_SECONDS=2
MOCK_DELIVERY_RATE=0.79
MOCK_READ_RATE=0.29
MOCK_REPLY_RATE=0.19
MOCK_FAIL_131049_RATE=0.03
MOCK_FAIL_131026_RATE=0.05

# ================= ENVIO =================
SEND_RATE_PER_SECOND=2
SEND_WINDOW_START=09:00
SEND_WINDOW_END=20:00
SEND_WINDOW_DAYS=mon,tue,wed,thu,fri,sat
MESSAGING_LIMIT_24H=250
MARKETING_FREQUENCY_CAP_DAYS=7
MAX_SEND_ATTEMPTS=5
RETRY_BASE_SECONDS=30
DEFER_131049_HOURS=24
STALE_SENDING_MINUTES=10
ATTRIBUTION_WINDOW_DAYS=7
WORKER_BATCH_SIZE=20
WORKER_POLL_SECONDS=2
OPT_OUT_KEYWORDS=SAIR,PARAR,STOP,CANCELAR,DESCADASTRAR

# ================= PREÇOS (USD por mensagem ENTREGUE, Brasil) =================
PRICE_MARKETING_USD=0.0625
PRICE_UTILITY_USD=0.0068
PRICE_SERVICE_USD=0.0068
FREE_SERVICE_MESSAGES_PER_MONTH=1000
D360_MARKETING_SURCHARGE_PCT=7
USD_BRL_RATE=5.30
EXPECTED_DELIVERY_RATE=0.79

# ================= FASE 2 (não usar ainda) =================
ANTHROPIC_API_KEY=
LLM_MODEL=
```

4) app/core/config.py: classe Settings (pydantic-settings) com TODOS os campos acima, tipados (Literal
para APP_ENV e WA_PROVIDER, SecretStr para segredos, time para janelas, list[str] para listas separadas
por vírgula, Decimal para preços).
      Validações no boot:
      - WA_PROVIDER=meta exige META_ACCESS_TOKEN, META_PHONE_NUMBER_ID, META_WABA_ID, META_APP_SECRET,
META_WEBHOOK_VERIFY_TOKEN.
      - WA_PROVIDER=d360 exige D360_API_KEY.
      - Propriedade is_d360_sandbox = "sandbox" in D360_BASE_URL.

    - get_settings() com lru_cache.

5) app/core/logging.py: structlog (console colorido em development, JSON em production), sempre
mascarando tokens, senhas e chaves.

6) app/core/db.py: async engine + async_sessionmaker + dependência get_session; Base declarativa
(SQLAlchemy 2, Mapped[]); naming convention para constraints.

7) app/main.py: create_app() com lifespan, CORS liberado só para FRONTEND_ORIGIN, routers vazios por
enquanto, GET /health que retorna {status, env, provider, sandbox, db: ok|erro} (faz SELECT 1; sandbox =
provider mock, ou d360 com is_d360_sandbox, ou meta com META_IS_TEST_NUMBER), handlers de erro
padronizados {error: {code, message, details}}.

8) Estrutura de pacotes vazia, com __init__.py:
app/{core,models,schemas,api/routes,providers,services,webhooks,workers}, scripts/,
tests/{unit,integration,fixtures/webhooks}.

9) tests/conftest.py: usa TEST_DATABASE_URL; fixture de sessão async; fixture de client
(httpx.AsyncClient com ASGITransport); por enquanto cria/derruba o schema com Base.metadata (B02 troca
para alembic). Teste tests/unit/test_config.py (validações por provedor) e
tests/integration/test_health.py.

10) Atualize o Makefile se necessário e o README do backend com: python3.12 -m venv .venv; source
.venv/bin/activate; pip install -r requirements-dev.txt; cp .env.example .env.

Critérios de aceite: make venv funciona; make api sobe em :8000; GET /health retorna db "ok"; make test e
make lint verdes.
````

**Texto original: validação**

````text
Como validar (você):

   cp backend/.env.example backend/.env                 # edite a senha do Postgres
   make db-up && make venv && make test && make api
   curl -s localhost:8000/health
````


### B02 — Modelo de dados e migrações (Alembic)

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

Objetivo: todas as tabelas da Fase 1, com constraints que garantem as regras de negócio no próprio banco. Conceitos: a idempotência mora numa constraint UNIQUE , não em um if no código; enum como texto com CHECK (evita ALTER TYPE doloroso no Postgres); o índice certo deixa a fila rápida.

<div class="evidence"><strong>Evidência:</strong> <code>419b2ea</code>. <code>app/models/</code>, Alembic, <code>test_models</code>, <code>docs/modelo_dados.md</code>.</div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1, executado)

````text
TAREFA B02 — Modelos SQLAlchemy 2 + Alembic. Leia CLAUDE.md e o Apêndice B do PRD; onde este prompt
divergir, vale este prompt.

Regras gerais:
- SQLAlchemy 2 tipado (Mapped, mapped_column). PK id BIGINT identity. created_at/updated_at timestamptz
com default now().
- Enums como sqlalchemy.Enum(..., native_enum=False, create_constraint=True, length=32) a partir de
enum.StrEnum em app/models/enums.py.

- Um arquivo por agregado em app/models/ e um __init__ que importa todos (para o autogenerate).

Tabelas:
1) users: email (unique, lower), password_hash, name, role (admin|analyst|operator), is_active.
2) contacts: phone_e164 (unique; só dígitos, ex. 5521999998888), wa_id (index, nullable), name,
attributes JSONB default {}, opt_in_status (unknown|opted_in|opted_out), opt_in_source, opt_in_at,
opted_out_at, last_inbound_at, last_marketing_sent_at.
3) suppressions: phone_e164 (unique), reason (opt_out|undeliverable|marketing_opt_out|manual), source
(button|keyword|webhook_error|manual|import), note.
4) templates: provider (mock|meta|d360), name, language, category (MARKETING|UTILITY|AUTHENTICATION),
status (APPROVED|PENDING|REJECTED|PAUSED|DISABLED|IN_APPEAL|UNKNOWN), parameter_format
(POSITIONAL|NAMED), components JSONB, body_text, header_type (NONE|TEXT|IMAGE|VIDEO|DOCUMENT),
header_param_count, body_param_count, body_param_names JSONB, buttons JSONB (lista {index,type,text}),
provider_template_id, quality, rejected_reason, synced_at. UNIQUE(provider, name, language).
5) campaigns: name, description, status (draft|scheduled|running|paused|completed|cancelled),
wa_provider, scheduled_at, started_at, finished_at, rate_per_second (numeric), send_window_start/end
(time, nullable = usa .env), button_outcomes JSONB (ex. {"0":"interest","1":"rejection","2":"opt_out"}),
budget_cap_usd, estimated_cost_usd, created_by (FK users), approved_by (FK users, nullable),
pause_reason.
6) campaign_recipients (É A FILA): campaign_id FK, contact_id FK, template_id FK, params JSONB (lista
para POSITIONAL ou dict para NAMED), header_media_url, status
(draft|skipped|queued|sending|sent|delivered|read|failed|deferred|suppressed|cancelled|unknown),
validation_errors JSONB, wamid (unique, nullable), wa_id, attempts int, deferred_count int,
next_attempt_at, locked_at, last_error_code int, last_error_title, last_error_detail, endpoint_used
(messages|marketing_messages|mock), sent_at, delivered_at, read_at, failed_at, replied_at, outcome
(nullable: interest|rejection|sale|opt_out|photos|other), pricing_category, billable bool, cost_usd
numeric(12,6).
    UNIQUE(campaign_id, contact_id). Índice parcial para a fila: (next_attempt_at, id) WHERE status IN
('queued','deferred'). Índice em (campaign_id, status).
7) conversations: contact_id (unique — um número de negócio = uma conversa por contato), last_inbound_at,
window_expires_at, last_message_at, unread_count, assigned_user_id (nullable).
8) messages: wamid (unique, nullable), conversation_id FK, contact_id FK, campaign_recipient_id FK
nullable, direction (in|out), origin (api|app_echo|history|mock), type
(text|template|button|interactive|image|...|unknown), body text, payload JSONB, status (nullable),
status_updated_at, wa_timestamp timestamptz.
9) outcomes: campaign_recipient_id FK nullable, conversation_id FK, contact_id FK, type
(interest|rejection|sale|opt_out|photos|other), source (button|keyword|manual|llm|coupon), value_brl
numeric nullable, note, created_by nullable.
10) webhook_events: body_sha256 (unique), provider, received_at, headers JSONB (sem
Authorization/assinatura), payload JSONB, processed_at, attempts int, error text. Índice parcial WHERE
processed_at IS NULL.
11) system_status: key (PK text), value JSONB, updated_at. (Heartbeat do worker, último webhook,
alertas.)
12) audit_logs: user_id nullable, action, entity, entity_id, data JSONB.

Alembic:
- alembic init -t async (em backend/), env.py lendo DATABASE_URL de Settings e target_metadata =
Base.metadata.
- Primeira migração autogerada "initial schema"; revise o arquivo (enums/checks/índices parciais) antes
de aplicar.
- conftest passa a rodar alembic upgrade head no banco de teste (uma vez por sessão) e limpar as tabelas

entre testes (TRUNCATE ... RESTART IDENTITY CASCADE).

Testes (tests/integration/test_models.py):
- UNIQUE(campaign_id, contact_id) impede duplicata.
- Enum inválido é rejeitado pelo CHECK.
- upgrade → downgrade → upgrade funciona.

Ao final, mostre o diagrama das tabelas em Mermaid (erDiagram) em docs/modelo_dados.md.
````

**Texto original: validação**

````text
Como validar (você): make migrate && make test , depois make db-psql e \dt (12 tabelas). Abra
docs/modelo_dados.md .
````


### B03 — Autenticação, papéis e auditoria

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

Objetivo: login com JWT, três papéis e registro de quem aprovou cada campanha. Conceitos: disparar mensagem custa dinheiro e reputação, então aprovação exige papel; a auditoria responde "quem mandou isso?".

<div class="evidence"><strong>Evidência:</strong> <code>419b2ea</code>. <code>app/core/security.py</code>, <code>app/api/deps.py</code>, <code>test_auth</code>, <code>test_users</code>, <code>test_create_admin</code>.</div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1, executado)

````text
TAREFA B03 — Auth. Leia CLAUDE.md.

1) app/core/security.py: hash/verify com pwdlib (argon2); create_access_token/decode com PyJWT HS256
(sub=user_id, role, exp por JWT_EXPIRES_MINUTES).
2) app/api/deps.py: get_current_user (OAuth2PasswordBearer tokenUrl=/auth/token), require_roles(*roles).
    Papéis: admin (tudo), analyst (cria/aprova/inicia campanha, importa, sincroniza templates), operator
(inbox e marcação de desfechos; só leitura de campanhas).
3) Rotas app/api/routes/auth.py: POST /auth/token (form OAuth2), GET /auth/me. Rotas
app/api/routes/users.py (admin): GET /users, POST /users, PATCH /users/{id} (ativar/desativar, papel).
4) app/services/audit.py: log_action(session, user, action, entity, entity_id, data).
5) scripts/create_admin.py: cria ou atualiza o admin a partir de ADMIN_EMAIL/ADMIN_PASSWORD/ADMIN_NAME
(idempotente). Alvo make admin.
6) Rate limit simples no /auth/token (5 tentativas/minuto por IP, em memória) para evitar força bruta.
7) Testes: login ok/erro, token expirado, require_roles bloqueando operator em rota de analyst,
create_admin idempotente.
Critérios: /docs mostra o cadeado e o fluxo funciona pelo Swagger.
````

**Texto original: validação**

````text
Como validar (você): make admin , abra localhost:8000/docs , clique em Authorize, faça login e teste GET
/auth/me .
````


### B04 — Camada de provedores WhatsApp (mock · meta · d360)

<div class="tstatus"><span class="st part">◐ IMPLEMENTADO · VALIDAÇÃO PENDENTE</span></div>

Objetivo: uma única interface para enviar templates, texto, listar templates e cadastrar webhook. Três implementações. Erros classificados por tipo de reação. Conceitos: a Cloud API é a mesma para todos e só a "tomada" muda; o payload é construído uma vez e compartilhado; cada código de erro mapeia para uma reação (tentar de novo, adiar, suprimir, falhar, pausar).

<div class="evidence"><strong>Evidência:</strong> <code>b8bd4a0</code>. <code>app/providers/</code>, testes com respx em <code>tests/unit/providers/</code>. <strong>Pendente:</strong> "Como validar" itens 2 e 3 (Meta e 360dialog reais) sem evidência. Evolução registrada em D19.</div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1, executado)

````text
TAREFA B04 — Camada de provedores. Leia CLAUDE.md, seção 3 (D1, D3, D4) e o Apêndice 13.1 (erros) e 13.2
(payloads) do PROMPTS_CLAUDE_CODE.md.

1) app/providers/types.py (dataclasses ou modelos Pydantic):
    - SendTemplateRequest: to (dígitos), template_name, language, category, parameter_format, body_params
(list[str] | dict[str,str]), header (None | {type: text|image|video|document, value}), buttons
(list[{index:int, payload:str}]), callback_data (str ≤ 512).
    - SendTextRequest: to, body, reply_to_wamid (opcional).
    - SendResult: ok, wamid, wa_id, http_status, endpoint_used (messages|marketing_messages|mock), error:
ProviderError | None, raw (dict).
    - ProviderError: code (int|None), title, message, details, http_status, kind (ErrorKind).
    - ErrorKind (StrEnum): RETRYABLE, DEFER_24H, SUPPRESS_CONTACT, RECIPIENT_FATAL, TEMPLATE_FATAL,
ACCOUNT_FATAL, UNKNOWN.
    - ProviderTemplate: name, language, category, status, parameter_format, components (raw),
provider_template_id, quality, rejected_reason.

2) app/providers/errors.py: tabela configurável código → ErrorKind exatamente como no Apêndice 13.1.
Código não mapeado → UNKNOWN (o worker trata como RECIPIENT_FATAL e loga warning). HTTP
5xx/timeout/conexão → RETRYABLE. Função parse_error(http_status, body) → ProviderError, lendo o formato
{"error": {"code", "message", "type", "error_data": {"details"}}}.

3) app/providers/payload.py: build_template_payload(req) → dict no formato Cloud API:
    {"messaging_product":"whatsapp","recipient_type":"individual","to":..., "type":"template",
     "biz_opaque_callback_data": callback_data,
     "template":{"name":..., "language":{"code":...}, "components":[header?, body?, buttons...]}}
    - body POSITIONAL: {"type":"body","parameters":[{"type":"text","text":v},...]}; NAMED: inclua
"parameter_name".
    - header image/video/document: {"type":"header","parameters":[{"type":"image","image":{"link":url}}]};
header text: {"type":"text","text":v}.
    - botões quick reply: {"type":"button","sub_type":"quick_reply","index":"<i>","parameters":
[{"type":"payload","payload":p}]}.
    - Omitir componentes sem parâmetros.
    sanitize_param(v): troca \n e \t por espaço, colapsa 4+ espaços, strip, limita a 1024 chars. Retorna
(valor, foi_alterado).
    build_text_payload(req) para texto livre (com "context":{"message_id":...} se reply_to_wamid).

4) app/providers/base.py: Protocol WhatsAppProvider com: name; async send_template(req) → SendResult;
async send_text(req) → SendResult; async list_templates() → list[ProviderTemplate]; async
set_webhook(url, basic_user, basic_pass) → None; async health_check() → dict. Implementações recebem um
httpx.AsyncClient injetado (timeout 15 s).

5) app/providers/meta_cloud.py (MetaCloudProvider):
    - Envio: POST {META_GRAPH_BASE_URL}/{META_GRAPH_VERSION}/{META_PHONE_NUMBER_ID}/messages com
Authorization: Bearer {META_ACCESS_TOKEN}. Se META_USE_MARKETING_MESSAGES_API=true e categoria MARKETING,
usar /marketing_messages.
    - Resposta de sucesso: {"messages":[{"id":"wamid..."}], "contacts":[{"input":..., "wa_id":...}]} →
wamid e wa_id.
    - list_templates: GET /{ver}/{META_WABA_ID}/message_templates?
fields=name,status,category,language,components,parameter_format,quality_score,rejected_reason&limit=100,
seguindo paging.next.
    - set_webhook: levanta NotSupported com instruções (o webhook da Meta direta é configurado no App

Dashboard). Crie também subscribe_app_to_waba(): POST /{ver}/{META_WABA_ID}/subscribed_apps.
    - health_check: GET /{ver}/{META_PHONE_NUMBER_ID}?
fields=display_phone_number,verified_name,quality_rating.

6) app/providers/d360.py (D360Provider):
    - Header D360-API-KEY: {D360_API_KEY}. Envio em {D360_BASE_URL}{D360_MESSAGES_PATH}.
    - Se categoria MARKETING, D360_USE_MARKETING_MESSAGES_API=true e NÃO for sandbox: POST
{D360_BASE_URL}/marketing_messages com o mesmo payload + template.language.policy="deterministic". Se der
erro 4xx indicando conta não habilitada (não há código documentado: trate qualquer 4xx não mapeado vindo
do /marketing_messages) e D360_MM_FALLBACK_TO_MESSAGES=true, reenvie UMA vez por /messages e marque
endpoint_used="messages" (o custo terá +7%).
    - list_templates: GET {D360_BASE_URL}/v1/configs/templates (campo waba_templates). No sandbox, retorne
a lista fixa de app/providers/d360_sandbox_templates.py (disclaimer, first_welcome_messsage,
interactive_template_sandbox — confira na doc da 360dialog o idioma e a estrutura e documente a fonte no
arquivo).
    - set_webhook: POST {D360_BASE_URL}/v1/configs/webhook com {"url": url, "headers": {"Authorization":
"Basic <base64 user:pass>"}}; no sandbox envie só {"url": url}.
    - health_check: chama list_templates e retorna ok/erro.

7) app/providers/mock.py (MockProvider) — essencial para desenvolver sem custo:
    - send_template/send_text: gera wamid "wamid.MOCK.<uuid4hex>" e wa_id = to. Falhas determinísticas
pelo final do número: ...0000 → 131026; ...1111 → 131049; ...2222 → 130429 (só na 1ª tentativa); ...3333
→ 132000. Senão, sucesso.
    - Após cada sucesso, agenda (asyncio.create_task) a emissão de webhooks simulados NO FORMATO DA META
(Apêndice 13.2): sent; delivered com prob. MOCK_DELIVERY_RATE (senão failed 131026 ou 131049 conforme as
taxas); read com prob. MOCK_READ_RATE; resposta com prob. MOCK_REPLY_RATE (sorteia entre: clicar no botão
0, clicar no botão 1, texto "Quero sim!", texto "SAIR"). O payload do botão deve ecoar o payload enviado.
Inclua biz_opaque_callback_data e pricing {billable:true, pricing_model:"PMP", category:"marketing"} nos
status.
    - Emissão (só se MOCK_EMIT_WEBHOOKS=true; o endpoint de webhook só existe a partir do B09): POST para
MOCK_WEBHOOK_TARGET com header X-Mock-Token = WEBHOOK_BASIC_PASS, com atraso MOCK_WEBHOOK_DELAY_SECONDS
entre eventos. Em testes, permita injetar um emissor que chama uma função local em vez de HTTP.
    - list_templates: retorna 3 templates demo pt_BR APROVADOS:
      a) convite_evento_fotos — MARKETING, header IMAGE, body "Oi, {{1}}! Separamos as fotos do evento na
{{2}} pra você. Passa na Cluster do Shopping Leblon até {{3}} pra retirar e conhecer as novidades.",
botões quick reply ["Quero minhas fotos", "Agora não", "Parar promoções"].
      b) oferta_produto — MARKETING, sem header, body "{{1}}, chegou {{2}} na Cluster com condição
especial até {{3}}. Quer que a gente separe um pra você?", botões ["Quero!", "Não, obrigado", "Parar
promoções"].
      c) reativacao_cliente — MARKETING, body "Oi, {{1}}! Faz tempo que você não passa na Cluster. Tem
novidade esperando por você.", botões ["Quero saber", "Parar promoções"].
    - set_webhook: no-op; health_check: ok.

8) app/providers/factory.py: get_provider(settings, client) conforme WA_PROVIDER; dependência FastAPI.

9) scripts/send_test.py (CLI, argparse) — teste manual com o provedor do .env:
    python -m scripts.send_test --to 5521999998888 --template hello_world --lang en_US [--param "Ana" ...]
[--header-image URL] [--button-payload "x"]
    Imprime o payload enviado (com segredos mascarados) e o SendResult. Alvo: make send-test ARGS="...".

10) Testes (respx, nenhum acesso real):

    - payload: posicional, nomeado, header imagem, botões, sanitização.
    - meta: sucesso (extrai wamid/wa_id), erro 131049 → DEFER_24H, 131026 → SUPPRESS_CONTACT, 130429 →
RETRYABLE, 190 → ACCOUNT_FATAL, timeout → RETRYABLE, uso de /marketing_messages com a flag.
    - d360: header correto, /marketing_messages com fallback para /messages, sandbox usa /v1/messages e
lista fixa.
    - mock: falhas determinísticas pelos finais de número.
Critérios: make test e make lint verdes; README do backend explica como rodar send_test com cada
provedor.
````

**Texto original: validação**

````text
Como validar (você):

   # 1) mock (sem internet)
   WA_PROVIDER=mock make send-test ARGS="--to 5521999990000 --template oferta_produto --lang pt_BR --param
   Ana --param 'JBL Flip' --param sexta"
   # 2) número de TESTE da Meta (gratuito; destino precisa estar na lista de até 5)
   WA_PROVIDER=meta make send-test ARGS="--to 55219XXXXXXXX --template hello_world --lang en_US"
   # 3) sandbox 360dialog (só para o seu número)
   WA_PROVIDER=d360 make send-test ARGS="--to 55219XXXXXXXX --template disclaimer --lang en"

O 2 e o 3 devem chegar no seu WhatsApp. Este é o primeiro marco real.
````


### B05 — Templates: sincronização, análise e preview

<div class="tstatus"><span class="st part">◐ IMPLEMENTADO · VALIDAÇÃO PENDENTE</span></div>

Objetivo: o sistema conhece os templates aprovados, sabe quantas variáveis cada um tem e renderiza o preview. Conceitos: um template é um contrato (parâmetros em número e formato fixos); validar contra o contrato antes de enfileirar evita os erros 132000/132012 em massa.

<div class="evidence"><strong>Evidência:</strong> <code>986ab50</code>. <code>app/services/templates.py</code>, <code>test_templates</code>, seed de mock. <strong>Pendente:</strong> sincronização com a Meta real sem evidência.</div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1, executado)

````text
TAREFA B05 — Templates. Leia CLAUDE.md.

1) app/services/templates.py:
    - parse_components(components) → header_type, header_param_count, body_text, body_param_count,
body_param_names (NAMED), buttons [{index, type, text}]. Suporte {{1}} e {{nome}}.
    - sync_templates(session, provider) → upsert por (provider, name, language); marca synced_at;
templates que sumiram no provedor ficam com status UNKNOWN (não apagar, pois campanhas antigas
referenciam).
    - render_preview(template, params, header_value) → {header:{type,value}, body: texto com variáveis
aplicadas, footer, buttons:[text]}; usa sanitize_param do provider.
    - validate_params(template, params, header_value) → lista de erros em português (quantidade, nomes
faltando, header de mídia sem URL, URL não https, parâmetro vazio).
2) Seed: na inicialização, se WA_PROVIDER=mock e não houver templates, sincroniza os 3 demo do
MockProvider. Para d360 sandbox, o sync usa a lista fixa.
3) Rotas app/api/routes/templates.py: GET /templates (filtros status, category, provider), GET
/templates/{id}, POST /templates/sync (analyst+), POST /templates/{id}/preview {params, header_value} →
render + erros.
4) Testes: parse de template com header imagem + 3 variáveis + 3 botões; NAMED; preview; validação; sync
idempotente; template removido vira UNKNOWN.
````

**Texto original: validação**

````text
Como validar (você): POST /templates/sync com WA_PROVIDER=meta deve trazer o hello_world (e outros da
WABA de teste). Com mock , os 3 demo. Teste o preview pelo Swagger.

    Se quiser templates próprios no número de teste da Meta, crie no WhatsApp Manager da WABA de teste.
    Se a Meta não permitir na conta de teste, siga com hello_world + mock.
````


### B06 — Contatos, normalização de telefone BR, opt-in e supressão

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

Objetivo: identidade de contato confiável e lista de supressão global. Conceitos: o telefone digitado não é a identidade no WhatsApp, o wa_id é; opt-out é global, imediato e vale para todas as campanhas futuras.

<div class="evidence"><strong>Evidência:</strong> <code>2a8dac3</code>. <code>app/services/{phone,contacts,csv_import}.py</code>, <code>test_contacts</code>, <code>test_phone</code>, <code>test_csv_import</code>.</div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1, executado)

````text
TAREFA B06 — Contatos. Leia CLAUDE.md (regra dos números BR).

1) app/services/phone.py (phonenumbers, região padrão BR):
    - normalize_phone(raw) → "55DDXXXXXXXXX" (só dígitos) ou erro em português ("telefone inválido",
"falta DDD", "fixo sem WhatsApp provável" como aviso, não erro).
    - br_variants(digits) → {com 9º dígito, sem 9º dígito} para celulares BR (55 + DDD + 9 + 8 dígitos ⇄
55 + DDD + 8 dígitos).
    - Testes com: (21) 99743-6706, 21997436706, +55 21 99743-6706, 5521997436706, 552197436706, número de
10 dígitos sem 9, entrada com letras.
2) app/services/contacts.py:
    - upsert_contact(phone, name, attributes, opt_in) por phone_e164; não sobrescrever opt_out com opt_in
vindo de importação (opt-out vence).
    - find_contact_by_wa(wa_id): procura por contacts.wa_id e, se não achar, por phone_e164 em
br_variants(wa_id).
    - opt_out(contact, source): seta opted_out, insere suppression, audit.
    - is_suppressed(phone) considerando as variantes BR.
3) app/services/csv_import.py (reutilizado em B07):
    - read_csv(bytes) com detecção de encoding (utf-8-sig → latin-1) e delimitador (csv.Sniffer entre , ;
\t), máx. 20.000 linhas e 5 MB.
    - parse_opt_in(valor): sim/s/yes/y/1/true/x/opt-in → True; não/n/no/0/false → False; vazio → None.
4) Rotas app/api/routes/contacts.py:
    - POST /contacts/import (multipart: file + mapping JSON {phone_col, name_col?, opt_in_col?,
attribute_cols?: [..]}) → {created, updated, skipped, invalid:[{row, phone, reason}]}.
    - GET /contacts (q, opt_in_status, suppressed, page, page_size), GET /contacts/{id}, PATCH
/contacts/{id}, POST /contacts/{id}/opt-out.
    - GET /suppressions, POST /suppressions {phone, reason, note}, DELETE /suppressions/{id} (admin;
registra audit).
5) Testes cobrindo as variantes BR, a precedência do opt-out e a importação com ; e latin-1.
````

**Texto original: validação**

````text
Como validar (você): importe um CSV com 5 linhas (inclua uma inválida e uma com ; ) pelo Swagger e confira
o relatório.
````


### B07 — Campanhas: destinatários, validação, preview, custo e máquina de estados

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

Objetivo: do CSV do Arede a uma campanha validada, com preview por linha, custo estimado e checagem de limite, pronta para iniciar. Conceitos: só entra na fila o que é válido; campanha é uma máquina de estados com transições explícitas; o significado dos botões é definido por campanha.

<div class="evidence"><strong>Evidência:</strong> <code>5ef2bef</code>. <code>campaign_state.py</code>, <code>campaign_recipients.py</code>, <code>campaigns.py</code>, <code>pricing.py</code>, <code>messaging_limit.py</code>, <code>test_campaigns</code>.</div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1, executado)

````text
TAREFA B07 — Campanhas. Use o modo de planejamento: mostre o plano antes de codar. Leia CLAUDE.md e o
Apêndice 13.3 (formato do CSV).

1) Máquina de estados (app/services/campaign_state.py) com transições permitidas:
    draft → scheduled | running | cancelled; scheduled → running | paused | cancelled; running → paused |
completed | cancelled; paused → running | cancelled.
    Qualquer outra transição → erro 409 em português. Toda transição gera audit_log.

2) Rotas app/api/routes/campaigns.py (analyst+ para escrita; operator lê):
    - POST /campaigns {name, description?, rate_per_second?, send_window_start?, send_window_end?,
budget_cap_usd?, button_outcomes?} → draft.
    - GET /campaigns (lista com contadores por status de destinatário), GET /campaigns/{id}, PATCH
/campaigns/{id} (só em draft).
    - POST /campaigns/{id}/recipients (multipart: file + mapping JSON) — mapping:
      {phone_col, name_col?, opt_in_col?, template: {mode:"fixed", template_id} | {mode:"column", column,
language_column?},
        params: {mode:"positional", columns:[...]} | {mode:"named", map:{nome_var: coluna}}, fixed_params?:
{index|nome: valor},
        header_media_col? | header_media_fixed?, attribute_cols?: [...]}
      Para cada linha: normaliza telefone, upsert de contato (B06), resolve template, monta params,
sanitiza, valida e cria campaign_recipient:
         válido → status draft; inválido → status skipped com validation_errors (lista de {code, message}).
      Regras de validação (códigos estáveis): INVALID_PHONE, NO_OPT_IN (opt_in_status ≠ opted_in),
SUPPRESSED, DUPLICATE_IN_CAMPAIGN, TEMPLATE_NOT_FOUND, TEMPLATE_NOT_APPROVED, PARAM_COUNT_MISMATCH,
PARAM_EMPTY, HEADER_MEDIA_MISSING, FREQUENCY_CAP (marketing para o mesmo contato há <
MARKETING_FREQUENCY_CAP_DAYS dias), PARAM_SANITIZED (aviso, não bloqueia).
      Reenvio do mesmo arquivo é idempotente (UNIQUE campaign_id+contact_id: atualiza a linha em
draft/skipped).
      Resposta: {total, valid, skipped, by_reason:{code:count}, sample_invalid:[até 50]}.
    - GET /campaigns/{id}/recipients?status=&q=&page= ; GET /campaigns/{id}/recipients/export.csv
(inválidos com motivo).
    - GET /campaigns/{id}/preview?recipient_id= (ou ?index=n) → render_preview do B05 + dados do contato.
    - GET /campaigns/{id}/estimate → {valid, by_category, expected_delivered (× EXPECTED_DELIVERY_RATE),
cost_usd_expected, cost_usd_max, cost_brl_expected (× USD_BRL_RATE), surcharge_note (se d360 sem MM API),
messaging_limit: {limit, used_last_24h, available_now, days_needed}, budget_ok}.
    - POST /campaigns/{id}/start {scheduled_at?: datetime} → valida que há ≥1 válido, que template(s)
seguem APPROVED e que budget_cap (se houver) cobre cost_usd_max; draft→queued (next_attempt_at =
scheduled_at ou agora); campanha → scheduled ou running; approved_by = usuário.
    - POST /campaigns/{id}/pause {reason?} | /resume | /cancel (cancel: queued/deferred → cancelled).
3) app/services/pricing.py: price_for(category, provider, endpoint_used) usando PRICE_MARKETING_USD /
PRICE_UTILITY_USD / PRICE_SERVICE_USD, com a sobretaxa D360_MARKETING_SURCHARGE_PCT quando provider=d360,
categoria MARKETING e endpoint_used="messages"; mensagens de serviço só custam acima de
FREE_SERVICE_MESSAGES_PER_MONTH no mês; provider mock calcula como se fosse d360 sem sobretaxa (para

simular custo); to_brl() com USD_BRL_RATE.
4) app/services/messaging_limit.py: used_last_24h(session) = contatos distintos com template enviado
(sent_at) nas últimas 24h; available = MESSAGING_LIMIT_24H − used.
5) Arquivo docs/exemplos/campanha_exemplo.csv com 10 linhas fictícias no formato do Apêndice 13.3 (inclua
2 inválidas de propósito e números terminados em 0000/1111 para exercitar o mock).
6) Testes: cada regra de validação; idempotência do upload; estimativa (bate com cálculo manual);
transições válidas e inválidas; start bloqueado sem válidos ou com template não aprovado; cancel.
````

**Texto original: validação**

````text
Como validar (você): pelo Swagger: criar campanha → subir docs/exemplos/campanha_exemplo.csv → ver o
relatório → preview → estimate . Ainda não inicie (o worker vem no B08).
````


### B08 — Worker de envio em massa

<div class="tstatus"><span class="st part">◐ IMPLEMENTADO · VALIDAÇÃO PENDENTE</span></div>

Objetivo: o coração da Fase 1. Envia a fila com ritmo controlado, sem duplicar, reagindo a cada tipo de erro, respeitando janela e limite de 24h, e sobrevivendo a reinícios. Conceitos: SKIP LOCKED permite vários workers sem conflito; idempotência = constraint + estado sending + unknown em vez de reenviar; o ritmo vem de um token bucket; o encerramento é gracioso.

<div class="evidence"><strong>Evidência:</strong> <code>01b9a24</code>. <code>app/workers/</code>, <code>test_worker</code> (22 testes), inclusive 300 destinatários e dois workers concorrentes. Execução em mock informada pelo usuário. <strong>Pendente:</strong> critério manual com <code>WA_PROVIDER=meta</code> sem evidência.</div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1, executado)

````text
TAREFA B08 — Worker. Use o modo de planejamento. Leia CLAUDE.md (regras 4, 6, 7) e o Apêndice 13.1.

1) app/workers/run.py: python -m app.workers.run. Sobe, com asyncio.TaskGroup:
    - scheduler_loop (a cada 5 s): scheduled → running quando scheduled_at ≤ agora; running → completed
quando não restar recipient em queued|sending|deferred; recupera linhas presas: status 'sending' com
locked_at < agora − STALE_SENDING_MINUTES → 'unknown' (NUNCA reenvia).
    - sender_loop (a cada WORKER_POLL_SECONDS).
    - event_loop: placeholder que só loga (B10 implementa).
    - heartbeat_loop (15 s): system_status["worker_heartbeat"] = {at, pid, version}.
    - Encerramento gracioso em SIGINT/SIGTERM: termina o envio em curso; linhas reivindicadas e não
enviadas voltam para queued.

2) sender_loop:
    a) Para cada campanha running: se fora da janela (APP_TIMEZONE, SEND_WINDOW_DAYS e janela da campanha
ou do .env) → pula.
    b) Limite de 24h: available = MESSAGING_LIMIT_24H − used_last_24h. Se ≤ 0 → pula e grava
system_status["messaging_limit"] com o próximo horário provável.
    c) Reivindica até min(WORKER_BATCH_SIZE, available):
        UPDATE campaign_recipients SET status='sending', locked_at=now(), attempts=attempts+1
        WHERE id IN (SELECT r.id FROM campaign_recipients r JOIN campaigns c ON c.id=r.campaign_id
                         WHERE c.status='running' AND r.status IN ('queued','deferred') AND r.next_attempt_at
<= now()
                         ORDER BY r.next_attempt_at, r.id LIMIT :n FOR UPDATE OF r SKIP LOCKED)
        RETURNING ...
    d) Para cada linha: re-checa supressão (variantes BR) → 'suppressed'; monta SendTemplateRequest:
        callback_data = f"r:{recipient.id}"; botões quick reply do template com payload
f"r{recipient.id}|b{index}".
        Respeita um token bucket (rate = min(campanha.rate_per_second, SEND_RATE_PER_SECOND)).
    e) Trata o resultado por ErrorKind:
        - ok → status 'sent', wamid, wa_id (salva também em contacts.wa_id), sent_at, endpoint_used; cria

messages(out, origin api|mock, type template, body = texto renderizado); contacts.last_marketing_sent_at
se MARKETING.
        - RETRYABLE → 'queued', next_attempt_at = agora + RETRY_BASE_SECONDS × 2^(attempts−1) + jitter(0–10
s); se attempts ≥ MAX_SEND_ATTEMPTS → 'failed'.
        - DEFER_24H → se deferred_count = 0: 'deferred', deferred_count = 1, next_attempt_at = agora +
DEFER_131049_HOURS; senão 'failed'.
        - SUPPRESS_CONTACT → 'failed' + suppression (reason undeliverable ou marketing_opt_out para
131050).
        - RECIPIENT_FATAL / UNKNOWN → 'failed' (UNKNOWN loga warning com o código).
        - TEMPLATE_FATAL → 'failed'; se 3 erros de template seguidos na campanha → pausa a campanha
(pause_reason) e grava alerta em system_status["alerts"].
        - ACCOUNT_FATAL → devolve a linha para 'queued' (attempts−1), pausa a campanha com o motivo e grava
alerta.
        Sempre grava last_error_code/title/detail.
    f) Cada linha é atualizada na sua própria transação curta. A chamada HTTP NUNCA fica dentro de
transação aberta.

3) Logs estruturados por envio: campaign_id, recipient_id, to (mascarado: 5521*****6706), result, code,
latency_ms.

4) Testes (WA_PROVIDER=mock com emissor de webhooks desligado):
    - 300 destinatários: todos 'sent' exceto os finais 0000 (failed + supressão), 1111 (deferred) e 2222
(sent na 2ª tentativa).
    - Dois workers concorrentes no mesmo banco → zero envios duplicados (contar chamadas ao provider por
recipient).
    - Janela fechada → nada enviado. Limite 24h = 5 → só 5 enviados.
    - pause no meio → para de reivindicar; resume → continua.
    - Linha 'sending' antiga → 'unknown', não reenviada.
    - TEMPLATE_FATAL 3× → campanha pausada.
    - Ritmo: 20 envios com rate 10/s levam ≥ ~1,9 s.

Critério de aceite final (manual): com WA_PROVIDER=meta, uma campanha com 2–5 destinatários da lista de
teste usando hello_world chega nos celulares, e cada recipient fica 'sent' com wamid.
````

**Texto original: validação**

````text
Como validar (você), o marco da Etapa 1:

   make api          # terminal 1
   make worker       # terminal 2
   # Swagger: criar campanha → subir CSV → start → acompanhar GET /campaigns/{id}

      1. Com mock ( WA_PROVIDER=mock ): use o CSV de exemplo; veja os status mudarem e os finais 0000/1111
         falharem como esperado.
      2. Com meta ( WA_PROVIDER=meta ): um CSV com seus 2–5 números de teste e hello_world (sem variáveis).
         As mensagens chegam no WhatsApp.
````


## 8. Etapa 2 — Frontend: disparo pela interface (F01–F04)

````text
Pré-requisito: Etapa 1 concluída e a API rodando em :8000 .
````

### F01 — Bootstrap React + TypeScript, autenticação e layout

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

Objetivo: app React com login, layout, cliente de API tipado a partir do OpenAPI e padrões de UI. Conceitos: tipos gerados do OpenAPI = um único contrato entre front e back; o estado do servidor fica no TanStack Query, não em useState espalhado.

<div class="evidence"><strong>Evidência:</strong> <code>a61c5fa</code>. <code>src/api/client.ts</code>, <code>src/auth/</code>, layout, <code>routes.test</code>, <code>client.test</code>, <code>format.test</code>.</div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1, executado)

````text
TAREFA F01 — Bootstrap do frontend em frontend/. Leia CLAUDE.md.

1) Vite + React + TypeScript (template react-ts). Instale e configure: react-router-dom, @tanstack/react-
query (+ devtools em dev), tailwindcss (versão atual com o plugin oficial do Vite), shadcn/ui (init +
componentes: button, input, label, card, table, badge, dialog, dropdown-menu, select, tabs, toast/sonner,
form, skeleton, progress, alert, tooltip, sheet), react-hook-form, zod, @hookform/resolvers, papaparse (+
tipos), recharts, date-fns (+ locale pt-BR), lucide-react, openapi-typescript (dev), vitest + @testing-
library/react (dev), @playwright/test (dev).
2) frontend/.env.example:
    VITE_API_URL=http://localhost:8000
    VITE_APP_NAME=Disparador WhatsApp · Cluster
    VITE_POLL_INTERVAL_MS=5000
3) Script "gen:api": openapi-typescript $VITE_API_URL/openapi.json -o src/api/schema.d.ts. Cliente
src/api/client.ts (fetch tipado com base no schema, injeta Bearer, 401 → logout e redirect /login, erro
padrão {error:{code,message}} vira exceção com mensagem em português).
4) Auth: src/auth/AuthProvider.tsx (token em memória + localStorage, /auth/me no boot), rota protegida,
página /login (RHF + zod), logout. Ocultar itens de menu conforme o papel (admin/analyst/operator).
5) Layout: sidebar com Campanhas, Nova campanha, Templates, Contatos, Inbox (desabilitado até F05),
Configurações (até F06); topo com nome do usuário, provedor ativo (badge mock/meta/d360 lido de /health;
"SANDBOX" em destaque quando não for produção).
6) Utilitários pt-BR: formatDateTime (America/Sao_Paulo), formatUSD, formatBRL, formatPercent, maskPhone
(5521*****6706 / (21) 99743-6706).
7) Páginas vazias com título para cada rota. ErrorBoundary global e toasts.
8) Makefile na raiz: fe-install, fe-dev, fe-build, fe-test já apontando para frontend/.
9) Testes: vitest para os utilitários e para o redirecionamento do login.
Critério: npm run dev abre em :5173, login funciona contra a API, o badge do provedor aparece.
````

**Texto original: validação**

````text
Como validar (você): make fe-install && make fe-dev , faça login com o admin do B03 e veja o badge MOCK
ou META · SANDBOX.
````


### F02 — Templates e Contatos

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

Objetivo: ver os templates sincronizados com preview estilo WhatsApp; importar e gerenciar contatos e supressões.

<div class="evidence"><strong>Evidência:</strong> <code>a61c5fa</code>, <code>32b9e5d</code>. Páginas de templates e contatos, <code>WhatsAppBubble.test</code>, <code>ImportContactsDialog.test</code>, <code>ContactsPage.test</code>, <code>TemplatesPage.test</code>. Testes no navegador informados pelo usuário.</div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1, executado)

````text
TAREFA F02 — Páginas Templates e Contatos. Leia CLAUDE.md.

1) Componente <WhatsAppBubble> reutilizável: renderiza header (texto ou imagem), corpo com quebras de
linha e *negrito* do WhatsApp, rodapé, botões quick reply como chips e horário. Visual de balão verde-
claro sobre fundo bege, parecido com o app.
2) /templates: tabela (nome, idioma, categoria, status com badge colorido, nº de variáveis, header,
botões, sincronizado em). Botão "Sincronizar" (analyst+) → POST /templates/sync com toast do resultado.
Clique abre um Sheet com <WhatsAppBubble> e um formulário para preencher as variáveis e ver o preview ao
vivo (POST /templates/{id}/preview, mostrando erros de validação).
3) /contatos: busca, filtros (opt-in, suprimidos), paginação. Ação "Marcar opt-out". Importação: upload
CSV → preview das 10 primeiras linhas com Papaparse → mapeamento de colunas (telefone, nome, opt-in,
atributos) → POST /contacts/import → relatório (criados, atualizados, inválidos com motivo e botão
"baixar inválidos").
4) Aba "Supressões" em /contatos: lista, adicionar manual, remover (admin, com confirmação).
5) Estados de carregamento (skeleton), vazio e erro em todas as listas.
6) Testes: <WhatsAppBubble> (variáveis, negrito, botões) e o fluxo de mapeamento de colunas.
````

**Texto original: validação**

````text
Como validar (você): sincronize os templates e preencha as variáveis do convite_evento_fotos (mock) vendo
o balão mudar.
````


### F03 — Assistente "Nova campanha" (do CSV ao disparo)

<div class="tstatus"><span class="st part">◐ PARCIAL: F03.0 a F03.4 e F03.5-A concluídas; F03.5-B e F03.5-C pendentes</span></div>

Objetivo: cumprir o RNF-08: do CSV ao disparo em ≤ 3 telas e ≤ 5 minutos, sem ajuda. Conceitos: o assistente espelha a máquina de estados do backend; nada é enviado sem preview e confirmação explícita; o custo e o limite aparecem antes do clique.

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1)

````text
TAREFA F03 — Assistente /campanhas/nova. Use o modo de planejamento. Leia CLAUDE.md e o Apêndice 13.3.

Passos (stepper no topo, estado preservado ao voltar):
1) Dados: nome, descrição, ritmo (msgs/s, padrão do .env), janela de envio (opcional), teto de orçamento
(USD, opcional). Cria a campanha (POST /campaigns) ao avançar.
2) Arquivo: upload do CSV (arrastar e soltar), preview das 10 primeiras linhas (Papaparse), contagem de
linhas. Link "baixar modelo de CSV" (docs/exemplos/campanha_exemplo.csv servido pelo front como asset).
3) Mapeamento:
    - telefone, nome, opt-in (selects das colunas, com auto-sugestão por nome: telefone/phone/celular,
nome/name, opt_in/optin/consentimento).
    - Template: "um template para todos" (select dos APPROVED) OU "coluna do CSV".
    - Para cada variável do template ({{1}}, {{2}}… ou nomes): escolher coluna OU texto fixo.
    - Header de mídia (se o template tiver): coluna com URL OU URL fixa.
    - Botões quick reply do template → desfecho de cada um (Interesse, Rejeição, Fotos, Opt-out, Outro).
Sugira automaticamente: textos com "parar"/"sair" → Opt-out; "não"/"agora não" → Rejeição; "foto" →
Fotos; demais → Interesse.
    - Preview ao vivo da 1ª linha com <WhatsAppBubble> enquanto mapeia.
4) Validação: envia arquivo + mapping (POST /campaigns/{id}/recipients); mostra válidos x pulados,
gráfico de barras dos motivos (by_reason, com textos em português), tabela de amostra dos inválidos,
botão "baixar inválidos". Permite voltar e corrigir o mapeamento (reenvio idempotente).
5) Preview: navegação ‹ › entre destinatários válidos (GET /preview?index=n) mostrando o balão e os dados
do contato. Botão "ver 5 aleatórios".

6) Revisão e disparo: cards com válidos, custo esperado e máximo (USD e BRL), aviso de sobretaxa quando
houver, limite de 24h (disponível agora e dias necessários), janela de envio, ritmo. Opções "Enviar
agora" ou "Agendar" (data/hora America/Sao_Paulo).
    Confirmação final num Dialog que exige DIGITAR o nome da campanha para habilitar o botão "Disparar N
mensagens". Se o provedor ativo for mock, mostre "Simulação — nenhuma mensagem real será enviada".
    Após o start, redirecione para /campanhas/{id}.
Regras: só analyst/admin acessam; todos os erros da API aparecem em português; nada de enviar sem passar
pelo passo 6.
Testes: vitest do reducer do assistente e do mapeamento automático; Playwright do caminho feliz com a API
em mock (pode ficar marcado como e2e e rodar no Q01).
````

**Texto original: validação**

````text
Como validar (você): cronometre: suba o CSV de exemplo e dispare em mock. Meta do PRD: ≤ 5 minutos.
Depois repita com WA_PROVIDER=meta e seus números de teste.
````


<div class="evidence"><strong>Requisitos do F03 distribuídos nas fases</strong> (máximo de 3 telas): A. Dados e B. Importação → F03.2. C. Mapeamento → F03.2. D. Validação → F03.3. E. Preview → F03.3. F. Revisão e disparo → F03.4. Prova ponta a ponta → F03.5. Tela 1 = A, B. Tela 2 = C, D. Tela 3 = E, F.</div>

### F03.0 — Backend: substituição segura dos destinatários

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

Executado pelo plano aprovado (seção 13.6), não por prompt da v1.1. **Não reimplementar.**

<div class="evidence"><strong>Evidência:</strong> <code>d1eacf1</code>. <code>replace</code> em <code>POST /campaigns/{id}/recipients</code>, trava <code>FOR UPDATE</code> + <code>ensure_draft</code>, <code>test_upload_with_replace_*</code>, <code>test_replace_rolls_back_everything_when_it_fails</code>, <code>test_identical_upload_with_replace_changes_nothing</code>, <code>test_replace_does_not_touch_the_queue_when_start_wins_the_race</code>, <code>test_start_waits_for_replace_and_queues_only_the_new_list</code>.</div>

### F03.1 — Contratos, estado e estrutura do assistente

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

Executado pelo plano aprovado (seção 13.6). As três telas mostram "Esta etapa ainda está em construção." de propósito; o assistente ainda não cria campanhas.

<div class="evidence"><strong>Evidência:</strong> <code>a61c5fa</code>. <code>pages/campaigns/new/</code> (<code>wizardReducer</code>, <code>wizardStorage</code>, <code>recipientMapping</code>, <code>suggestions</code>, <code>reasons</code>, <code>WizardStepper</code>, <code>NewCampaignPage</code>), <code>lib/csv.ts</code>, <code>lib/timezone.ts</code>, <code>components/csv/</code>, com testes.</div>

### F03.2 — Dados da campanha, CSV e mapeamento

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

<div class="evidence"><strong>Evidência:</strong> <code>0f48ead</code> (backend) e <code>19f68d6</code> (frontend). 590 testes do backend e 339 do frontend; ruff, mypy, typecheck, oxlint e build sem erros. Validação no navegador com provedor mock e banco descartável, removido em seguida. Na tela, as categorias do painel passaram a descrever só o que o arquivo informa: "Com opt-in indicado no arquivo", "Com negativa indicada no arquivo", "Sem informação no arquivo" e "Valor desconhecido". Decisões D23 e D24. O prompt abaixo foi preservado; só o item 9 recebeu as decisões de consentimento tomadas nesta fase.</div>


**Prompt v1.2 — F03.2**

````text
TAREFA F03.2 — Assistente: dados da campanha, CSV e mapeamento (Telas 1 e 2).
Leia CLAUDE.md e, em docs/PROMPTS_CLAUDE_CODE_v1.2.md, as seções "F03", "13.5" e "13.6".

1. IDENTIFICADOR: F03.2.

2. OBJETIVO DE NEGÓCIO: quem nunca usou o sistema transforma um CSV em uma campanha mapeada, entendendo como
cada coluna será usada e o que o sistema entendeu do consentimento (RNF-08, ≤ 3 telas e ≤ 5 min).

3. ESTADO ATUAL: F03.1 entregou stepper, reducer, sessionStorage, recipientMapping, suggestions, reasons,
lib/csv.ts, lib/timezone.ts e hooks de api/campaigns.ts. As telas são placeholders: nada cria campanha ainda.

4. PRÉ-REQUISITOS: F04.1 concluído. Templates sincronizados no ambiente de teste.

5. ESCOPO EXATO:
Tela 1 (CampaignFileStep):
- Nome (pré-preenchido com o nome do arquivo, se vazio), descrição, ritmo, janela (início e fim juntos), teto.
- CsvDropzone, contagem total pelo parse completo, CsvPreviewTable com 10 linhas, link "Baixar modelo de CSV".
- Limites de 5 MB e 20.000 linhas, com erro em português.
- "Continuar" exige nome e arquivo; só então POST /campaigns (uma única vez). Com campaignId, PATCH só do diff.
Tela 2 (MappingStep, duas colunas, balão fixo à direita):
- Colunas: telefone, nome, opt-in, atributos (desmarcados por padrão), com auto-sugestão.
- Template: "um para todos" ou "coluna do CSV" (+ idioma e template padrão). Sugere o modo coluna se existir
  coluna template. Lista: GET /templates?status=APPROVED&provider=<campaign.wa_provider>, sem AUTHENTICATION e
  sem templates com issues (detalhe via useQueries).
- Variáveis: cada uma com coluna OU texto fixo, sugerindo varN ou o nome da variável.
- Header: coluna OU valor fixo; mídia exige URL https.
- Botões: desfecho por índice (Interesse, Rejeição, Fotos, Opt-out, Outro) e "Automático pelo texto" nos
  índices divergentes do modo coluna.
- Balão ao vivo da 1ª linha via POST /templates/{id}/preview, sem regra de montagem no frontend.
- Painel "Como o opt-in foi entendido" (seção 9).

6. JÁ EXISTE E DEVE SER REUTILIZADO: components/csv/{CsvDropzone,CsvPreviewTable,ColumnSelect},
WhatsAppBubble, useTemplatePreview, useDebouncedValue, buildButtonSlots, isOptOutButton, suggestOutcome,
toRecipientMapping, wizardReducer, useCreateCampaign, usePatchCampaign, RequireRole/CAMPAIGN_CREATORS.

7. ARQUIVOS PROVÁVEIS: frontend/src/pages/campaigns/new/steps/{CampaignFileStep,MappingStep}.tsx;
new/mapping/{ColumnsSection,TemplateSection,VariablesSection,HeaderSection,ButtonsSection,LivePreview,
OptInSample}.tsx; new/optIn.ts; frontend/public/modelo_campanha.csv.

8. CONTRATOS DE API: POST /campaigns, PATCH /campaigns/{id} (409 campaign_not_draft fora de draft),
GET /templates, GET /templates/{id}, POST /templates/{id}/preview. Mapping na seção 13.5 do documento.
Sem mudança de backend. Decimais chegam como string.

9. REGRAS DE DOMÍNIO:
Opt-in (espelhar backend/app/services/csv_import.py parse_opt_in e contacts.py):
- Compara em minúsculas e sem acento.
- sim, s, yes, y, 1, true, x, opt-in, optin, opt in → "Autorizado": grava opt-in no cadastro GLOBAL do
  contato, exceto se ele tiver opt-out ou estiver suprimido (D24).
- nao, n, no, 0, false → "Não autorizado": a linha sai como NO_OPT_IN nesta campanha, mesmo com opt-in anterior. O
  cadastro não muda (D23) e não é descadastramento: opt-out é pelo fluxo explícito de supressão. Só POST
  /contacts/import rebaixa opted_in para unknown.
- Vazio → "Sem informação": não altera o cadastro. A linha só será válida se o contato JÁ tiver opt-in
  registrado; caso contrário, NO_OPT_IN. Nunca assuma autorização por falta de informação.
- Qualquer outro valor → "Valor desconhecido": a linha é inválida, mesmo com opt-in anterior, e o cadastro não muda.
- Sem coluna de opt-in mapeada: todos caem em "Sem informação"; a tela deve dizer isso com destaque.
O painel mostra contagem por categoria e até 3 valores de exemplo de cada, sem telefones. O resultado oficial
continua sendo o relatório do backend (F03.3).
Opt-out por botão (regra do CLAUDE.md): botão com texto de descadastramento recebe selo visível "Descadastro";
se o usuário escolher outro desfecho, aparece aviso: "Este botão continuará descadastrando o contato; a escolha
só altera o funil". Palavras: parar, sair, stop, cancelar, descadastrar, incluindo "Parar promoções" e
"Cancelar recebimento". No modo coluna, o índice divergente fica "Automático pelo texto" e o selo aparece se
algum texto daquele índice for de descadastro.
Modo coluna: variáveis pela maior contagem entre os templates do arquivo; arquivo misturando POSITIONAL e NAMED
gera aviso antes de validar, porque params.mode é único.
Ritmo: texto "o ritmo nunca passa do limite global" (worker usa min(campanha, SEND_RATE_PER_SECOND)).
Vazio em ritmo ou janela aparece como "Padrão do sistema".

10. SEGURANÇA: CSV e linhas nunca vão para sessionStorage nem logs (wizardStorage.ts já garante; não enfraqueça).
Sem telefones no painel de opt-in. Sem exibir tokens. Só analyst/admin acessam.

11. CASOS DE BORDA: CSV vazio; só cabeçalho; separador ; ou ,; Latin-1; BOM; cabeçalho repetido; arquivo trocado
depois do mapeamento (colunas somem); voltar preserva tudo; recarregar a página sem o arquivo; duplo clique em
Continuar; falha de rede no POST /campaigns; template sem variáveis; header de texto; mais botões que o padrão;
valor de opt-in com espaços ou maiúsculas ("SIM ", "Não").

12. TESTES UNITÁRIOS: optIn.ts em todas as categorias, com acento, maiúsculas e espaços; Zod da Tela 1; seleção de
templates (exclui AUTHENTICATION e issues); variáveis posicionais e nomeadas; desfechos; aviso de opt-out trocado;
divergência no modo coluna; igualdade entre public/modelo_campanha.csv e docs/exemplos/campanha_exemplo.csv.

13. TESTES DE INTEGRAÇÃO (componente com API simulada): Continuar não duplica POST; segundo avanço faz PATCH só do
diff; erro da API em português; balão muda ao trocar variável; operador recebe Acesso negado.

14. TESTES E2E: cobertos no F03.5.

15. VALIDAÇÃO MANUAL: subir o CSV de exemplo; conferir sugestões, painel de opt-in (9 autorizados e 1 não
autorizado) e o selo em "Parar promoções"; trocar o desfecho e ver o aviso; voltar e conferir que nada se perdeu.

16. CRITÉRIOS DE ACEITE:
- Dados A e B e mapeamento C da seção "F03" estão completos, em no máximo 2 telas.
- Nenhuma ação cria duas campanhas.
- Painel de opt-in mostra as quatro categorias e suas consequências.
- Botões de descadastro identificados, com aviso quando reclassificados.
- Balão ao vivo funciona sem regra de negócio no frontend.
- vitest, typecheck, oxlint e build verdes; testes do F01/F02/F04 sem regressão.

17. RESTRIÇÕES: não envie o arquivo ao backend ainda (F03.3). Não implemente preview por destinatário, custo,
agendamento ou disparo. Não mude o backend. Sem commit ou push.

18. RELATÓRIO FINAL: arquivos, comandos com resultado real, decisões tomadas, pendências.

19. CONDIÇÃO PARA AVANÇAR: critérios aceitos pelo usuário. Próxima tarefa: F03.3.
````


### F03.2.1 — Retomada de rascunho

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

Correção de experiência encontrada na validação do F03.2. Com rascunho recuperável, o stepper e o formulário não aparecem, e a tela pede uma escolha explícita (D25):

- **Retomar campanha existente:** preserva dados e mapeamento, pede o CSV de novo e não faz `POST /campaigns`.
- **Criar nova campanha:** depois de confirmar, cancela o rascunho e abre o formulário vazio. Se o cancelamento falhar, o rascunho continua guardado.

<div class="evidence"><strong>Evidência:</strong> <code>1940335</code>. <code>ResumeChoice.tsx</code> e testes em <code>NewCampaignPage.test.tsx</code>. 345 testes do frontend, typecheck, oxlint e build sem erros; backend sem alteração. 27 verificações no navegador, com provedor mock e banco descartável, removido em seguida.</div>

### F03.3 — Validação, relatório e preview

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

<div class="evidence"><strong>Pendência herdada do F03.2, resolvida:</strong> a validação definitiva explica os motivos de exclusão, inclusive múltiplos motivos na mesma linha, como <code>NO_OPT_IN</code> e <code>SUPPRESSED</code>.</div>

Garantias implementadas:

- **Identidade por revisão do arquivo selecionado:** cada escolha de arquivo recebe uma revisão própria, então dois arquivos com nome, tamanho e `lastModified` iguais continuam diferentes. A chave do envio une campanha, revisão e mapeamento (D26).
- **Invalidação de respostas antigas:** a resposta de um envio anterior é guardada, porque informa o que a API gravou, mas não autoriza a Tela 3.
- **Proteção contra uploads simultâneos na mesma sessão:** só um upload roda por vez, mesmo saindo da Tela 2, e a Tela 3 não abre durante o envio. Duas abas ficam fora desta proteção (ver D27).
- **Relatório desatualizado após alterações:** mudar arquivo ou mapeamento marca o relatório e trava o avanço. A falha de outro envio também invalida, e recarregar a página não recupera relatório vencido.
- **Procedimento E2E isolado com banco descartável:** `make e2e-up` e `make e2e-down`. Antes de escrever, `backend/scripts/e2e_db.py` confere a URL efetiva, pergunta ao servidor em qual banco a conexão caiu e exige um marcador gravado na criação; o login com admin aleatório prova o banco da API em execução. Na dúvida, interrompe sem escrever. Roda com o mock e sem worker.

<div class="evidence"><strong>Evidência:</strong> <code>0dd8ce4</code>, <code>e65395f</code>, <code>68347b9</code>. 403 testes do frontend e 603 do backend, ruff, mypy, typecheck, oxlint e build sem erros. O teste concorrente com arquivos de metadados iguais falhou antes da correção e passou depois; cada proteção foi removida uma vez para confirmar que os testes a detectam. No navegador, com mock e banco descartável, removido em seguida: fluxo real das Telas 1 e 2 até a Tela 3, sem nenhum disparo. O guarda recusou 25 execuções com configuração vazia, errada ou ambígua, e o banco de desenvolvimento ficou igual antes e depois.</div>

**Prompt v1.2 — F03.3**

````text
TAREFA F03.3 — Assistente: validação, relatório e preview por destinatário.
Leia CLAUDE.md e, em docs/PROMPTS_CLAUDE_CODE_v1.2.md, as seções "F03", "13.5" e "13.6".

1. IDENTIFICADOR: F03.3.

2. OBJETIVO DE NEGÓCIO: mostrar quem vai e quem não vai receber, por quê, e como cada mensagem ficará, antes de
qualquer disparo, permitindo corrigir sem efeitos duplicados.

3. ESTADO ATUAL: backend completo (upload com replace, relatório, preview, export.csv protegido contra fórmulas).
Frontend tem useUploadRecipients, useRecipientPreview, downloadInvalidRecipients e reasons.ts, sem tela.

4. PRÉ-REQUISITOS: F03.2 concluído.

5. ESCOPO EXATO:
- Antes de validar, aviso: "Validar atualiza o cadastro global de contatos, incluindo o consentimento, mesmo que a
  campanha nunca seja disparada." Junto ao resumo do painel de opt-in e uma confirmação marcada pelo usuário.
- "Validar destinatários": PATCH dos button_outcomes, depois POST /recipients sempre com replace=true.
- ValidationReport na Tela 2: total, válidos, ignorados, motivos com barras em CSS e textos de reasons.ts, avisos
  separados dos erros (PARAM_SANITIZED não conta como ignorado), amostra de inválidos com telefone mascarado,
  botão "Baixar inválidos" (GET /recipients/export.csv, com todos os inválidos, não só os 50 da amostra).
- Mudou arquivo ou mapeamento: relatório marcado como desatualizado (signature) e Continuar trava até revalidar.
- Tela 3 (RecipientPreview): balão por destinatário com ‹ ›, "Ver 5 aleatórios", nome, telefone mascarado,
  template, erros e avisos. Total de navegação = counts.draft da campanha.

6. JÁ EXISTE E DEVE SER REUTILIZADO: useUploadRecipients, useRecipientPreview, useCampaign,
downloadInvalidRecipients, downloadBlob, reasonLabel, isWarningCode, WhatsAppBubble, maskPhone, assinatura de
upload do reducer (lastUpload.signature), estado UPLOAD_DONE.

7. ARQUIVOS PROVÁVEIS: new/validation/ValidationReport.tsx; new/review/RecipientPreview.tsx; ajustes em
steps/MappingStep.tsx e steps/ReviewStep.tsx.

8. CONTRATOS DE API: POST /campaigns/{id}/recipients, multipart com file, mapping (JSON) e replace → {total, valid,
skipped, removed, by_reason, sample_invalid}. GET /recipients/export.csv. GET /preview?index=n, n-ésimo não
skipped; 404 recipient_not_found fora do intervalo; campo preview genérico, validar o formato antes de renderizar.
Erros 409 campaign_not_draft e 422 invalid_mapping.

9. REGRAS DE DOMÍNIO:
- A validação é do backend; o frontend só apresenta.
- Upload não é simulação: grava contatos e consentimento globalmente.
- Reenvio com replace=true substitui tudo: quem saiu do arquivo some da campanha. Só funciona em draft.
- CSV Injection: já resolvido em render_csv (F04). Não reimplemente; todo novo CSV do backend passa por render_csv.
- Só linhas válidas (draft) são navegáveis no preview.

10. SEGURANÇA: telefone mascarado na amostra e no preview; sample_invalid não vai para sessionStorage; relatório não
loga conteúdo do arquivo.

11. CASOS DE BORDA: 0 válidos (Continuar trava e explica); todos inválidos; 409 porque outra aba iniciou a campanha
(mensagem e link para /campanhas/{id}); falha de rede no upload; preview_unavailable; índice fora do intervalo depois
de revalidar; arquivo perdido no reload (pedir de novo); telefone duplicado no arquivo; aleatórios com menos de 5
válidos; sobrescrever arquivo com mesma assinatura.

12. TESTES UNITÁRIOS: separação de erros e avisos; ordenação de motivos; rótulos dos 12 códigos; desatualização por
assinatura; escolha de índices aleatórios sem repetição.

13. TESTES DE INTEGRAÇÃO (componente com API simulada): confirmação obrigatória antes do upload; upload com
replace=true; reenvio após correção; 0 válidos trava; ‹ › e 5 aleatórios; preview_unavailable; download chama
export.csv; 409 leva à campanha.

14. TESTES E2E: cobertos no F03.5.

15. VALIDAÇÃO MANUAL: CSV de exemplo em modo coluna deve dar 10 total, 8 válidos, 2 ignorados (INVALID_PHONE, NO_OPT_IN).
Remova linhas, revalide e veja a contagem cair. Abra o CSV de inválidos no LibreOffice.

16. CRITÉRIOS DE ACEITE:
- Itens D e E da seção "F03" completos.
- Aviso de gravação global aparece antes de qualquer upload.
- Relatório desatualizado impede avançar.
- Reenvio não deixa destinatários antigos na campanha.
- vitest, typecheck, oxlint e build verdes.

17. RESTRIÇÕES: não implemente custo, agendamento nem disparo. Não crie simulação sem gravação (exigiria mudar o
backend e o plano). Sem commit ou push.

18. RELATÓRIO FINAL: arquivos, comandos com resultado real, pendências.

19. CONDIÇÃO PARA AVANÇAR: critérios aceitos pelo usuário. Próxima tarefa: F03.4.
````


### F03.4 — Estimativa, agendamento e confirmação

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

<div class="evidence"><strong>Divisão registrada no fechamento da F03.4-A.</strong> F03.4-A: versão da lista no <code>start</code> (D27), concluída. F03.4-A.2: configuração revisada (D28), concluída. F03.4-B: o restante do prompt abaixo, próxima tarefa. O F03.4 só fecha com as três.</div>

<div class="evidence"><strong>Divisão da F03.4-B, aprovada pelo Product Owner depois da auditoria F03.4-B0.</strong> B1: segurança do provedor, orçamento e limite, concluída. B2: backend de agendamento e janela, concluída. B3: versão revisada e estados de erro no assistente, concluída. B4: <code>CostSummary</code>, <code>ScheduleField</code> e <code>StartDialog</code>, concluída. B5: validação manual e fechamento, próxima tarefa. O F03.4 só fecha com a B5.</div>

<div class="evidence"><strong>Dependência obrigatória de segurança (D27), acrescentada no fechamento do F03.3.</strong> Prevalece sobre "não mude regras de start" e "backend completo" no prompt abaixo, que fica preservado. O F03.4 não fecha sem ela.</div>

**Requisito.** Antes de iniciar uma campanha, o backend verifica atomicamente que a versão da lista de destinatários corresponde à versão apresentada ao usuário na revisão. A verificação ocorre dentro da mesma proteção transacional do `start`, sem corrida entre conferir a versão e iniciar o disparo.

**Cenário obrigatório:**

1. A Aba A valida a lista A.
2. A Aba B substitui pela lista B.
3. A Aba A tenta iniciar a campanha.
4. O backend impede o disparo de B com base na aprovação da lista A.

**Regra definitiva da versão.** Corrige a proposta anterior, que incrementava a cada upload mesmo com conteúdo repetido:

- Upload semanticamente idêntico preserva a versão.
- Alteração efetiva da lista incrementa a versão.
- A → B → A produz três versões diferentes.

**Contrato implementado na F03.4-A (`ab002f6`):**

- Coluna `campaigns.recipients_version`, alterada sob o `with_for_update` que o upload já usa. A migration começa em 1 os rascunhos com destinatários e em 0 as demais campanhas.
- `recipients_version` na resposta do upload e em `GET /campaigns/{id}`.
- `POST /campaigns/{id}/start` exige `expected_recipients_version` no corpo (e `expected_config_version`, desde a F03.4-A.2), então o item "Enviar agora = sem corpo" do prompt muda.
- Comparação em `start`, logo depois do `with_for_update` e de `ensure_draft`, antes das demais regras. Divergência devolve 409 `recipients_changed`, sem alterar a campanha.

**Fica para a F03.4-B:** o frontend guarda a versão da resposta do upload que gerou o relatório, e não a do momento de abrir a revisão, e a preserva na retomada. A tela oferece "Voltar e revalidar" no 409.

**Testes:** o cenário acima pela API, com lista de mesmo tamanho; `start` e upload concorrentes; upload idêntico preserva a versão; A → B → A produz três versões; `start` sem versão é recusado.

### F03.4-A.2 — Proteção transacional da configuração revisada

<div class="tstatus"><span class="st done">✔ CONCLUÍDA</span></div>

<div class="evidence"><strong>Evidência:</strong> <code>a9e8c58</code>. 683 testes do backend e 403 do frontend, ruff, mypy, typecheck, oxlint e build sem erros, <code>schema.d.ts</code> idêntico ao OpenAPI. Migration <code>e8f3a1b94c72</code> validada em upgrade, downgrade e upgrade com campanhas preexistentes, em banco descartável protegido. 30 corridas por HTTP real sem estado inválido; a suíte também cobre a corrida com sessões de banco independentes. Nenhuma mensagem enviada.</div>

**Requisito.** Alterações em ritmo, janela, orçamento e desfechos dos botões feitas depois da revisão não podem ser disparadas com base na aprovação da configuração anterior.

**`config_version`.** Inteiro não negativo em `campaigns`, com valor inicial 0, exposto em `CampaignOut`. Campanhas anteriores à migration ficam em 0.

**Campos protegidos:** `rate_per_second`, `send_window_start`, `send_window_end`, `budget_cap_usd` e `button_outcomes`. Nome e descrição ficam fora, porque não afetam o disparo.

**Regras de incremento:**

- Sobe uma vez por `PATCH` que mude de fato um campo protegido, na mesma transação da mudança.
- PATCH semanticamente idêntico não incrementa: a comparação é por valor, então `10` e `10.00`, ou os mesmos desfechos em outra ordem, são iguais. Limpar o que já está vazio também não incrementa.
- Nunca volta: A → B → A produz três versões diferentes.
- Upload de destinatários não altera `config_version`, e `PATCH` não altera `recipients_version`.
- Falha com rollback não incrementa.

**Verificação atômica no `start`.** Sob o `with_for_update` da campanha, depois de `ensure_draft`, o `start` compara `recipients_version` e depois `config_version`, na mesma transação que aprova e enfileira ou agenda.

**Proteção do `PATCH` contra concorrência.** O `PATCH` obtém a mesma trava antes de ler o status, validar e gravar. Se ele vencer, o `start` vê a versão nova e recusa. Se o `start` vencer, o `PATCH` encontra a campanha fora de rascunho e não altera nada.

**Respostas:**

| Situação | Resposta |
|---|---|
| Versão da lista divergente (tem prioridade quando as duas divergem) | 409 `recipients_changed` |
| Versão da configuração divergente | 409 `campaign_config_changed`, com `expected_config_version` e `config_version` em `details` |
| `PATCH` ou `start` em campanha fora de rascunho | 409 `campaign_not_draft` |
| Versão ausente ou inválida no `start` (nula, texto, booleana, real ou negativa) | 422, sem efeitos colaterais |

**Limitações:** ver A8. `config_version` protege os parâmetros persistidos da campanha, não todas as variáveis globais de ambiente.

### F03.4-B1 — Segurança do provedor, orçamento e limite de envio

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

<div class="evidence"><strong>Evidência:</strong> commit <code>39824e7</code>; 751 testes do backend, ruff e mypy sem erros; frontend sem alteração. Testes em <code>test_worker.py</code>, com concorrência em sessões independentes, e <code>test_e2e_stack.py</code>. Validação só com mock, em banco de teste e banco descartável. Nenhuma migration, variável nova ou mudança de contrato.</div>

**Garantias implementadas:**

- **Divergência de provedor (D29).** Antes de cada POST, o worker compara `campaign.wa_provider` com o próprio provedor. Se divergir, não há chamada nem marcação de envio, e a campanha pausa com `provider_mismatch`.
- **Estimativa conservadora com fallback.** `cost_usd_max` inclui o acréscimo de `/messages` quando o fallback da 360dialog pode ocorrer, sem contá-lo duas vezes. Esperado, máximo e cobrado seguem distintos, e o sistema não afirma conhecer a fatura.
- **Orçamento no worker (D30).** O custo comprometido é conferido antes de cada POST, inclusive em campanhas agendadas e retomadas. Chegar exatamente ao limite passa; ultrapassar pausa com `budget_limit_reached`. Categoria sem preço pausa com `budget_unverifiable`.
- **Pausa segura.** A linha volta a `queued` antes da pausa, com a tentativa restaurada: uma queda entre as duas operações não gera `unknown` sem POST. A pausa fica auditada com `reason_code` e alerta. A campanha pode ser retomada ou cancelada.
- **`unknown` no limite de 24 h (D31).** Conta como possível envio e expira 24 h depois da última atualização da linha. Nunca é reenviada.
- **`unknown` no frequency cap (D31).** Bloqueia novo marketing dentro da janela, que depois volta a valer normalmente. `failed` sem aceite não bloqueia.
- **Exclusão mútua entre campanhas (D32).** Duas campanhas de marketing nunca têm POST simultâneo para o mesmo contato. A segunda espera o resultado da primeira na fila.

**Limitações e obrigações:** ver A8.

### F03.4-B2 — Backend de agendamento e janela de envio

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

<div class="evidence"><strong>Evidência:</strong> commit <code>91e993d</code>; 830 testes do backend, ruff e mypy sem erros; 403 testes do frontend, sem alteração. OpenAPI idêntico ao anterior, logo <code>schema.d.ts</code> não muda. 14 mutações detectadas pela suíte. Validação só em banco de teste, com mock e relógio controlado. Nenhuma migration, variável nova, mudança de máquina de estados ou disparo real. O teste que exigia o descarte do offset foi substituído, conforme aprovado na auditoria F03.4-B0.</div>

**Escopo definido na divisão da F03.4-B:** recusar offset na janela de envio, que era descartado (A8), e completar os testes de agendamento. Só backend, sem interface.

**Causa corrigida.** O tipo `time` do Pydantic aceita offset, e a validação anterior apagava o fuso em silêncio: `12:00:00Z` virava 12:00 local. A janela é hora recorrente; `scheduled_at` é instante. São duas categorias, e cada uma tem agora um contrato próprio (D33).

**Contrato definitivo de `send_window_start` e `send_window_end`:**

- Horário local em `APP_TIMEZONE`.
- `HH:MM` ou `HH:MM:SS`.
- Sem offset. Offset presente retorna 422 `validation_error`, sem descartar nada. O mesmo vale para `Z`, fração de segundo, número e formatos como `9:00`.
- Início inclusivo e fim exclusivo, sem cruzar a meia-noite (`invalid_send_window`).
- `null` nos dois campos limpa a janela, que volta ao padrão do `.env`.
- A resposta da API traz sempre `HH:MM:SS`.
- `SEND_WINDOW_START` e `SEND_WINDOW_END` seguem a mesma regra: valor inválido falha no boot, e não no worker.

**Contrato definitivo de `scheduled_at`:**

- Instante absoluto, gravado em UTC.
- ISO 8601 com data, hora, separador `T` e offset explícito ou `Z`: `2030-07-01T09:00:00-03:00` e `2030-07-01T12:00:00Z` são o mesmo instante.
- Sem fuso retorna 422 `validation_error`. Só data, só hora, timestamp numérico e texto também.
- Omitido ou `null` significa início imediato.
- Agendamento no passado é rejeitado com 422 `scheduled_in_past`. A comparação é por instante, não pelo texto recebido.
- Agendamento fora da janela é aceito: a campanha entra em `running` na hora marcada, e o envio espera a janela abrir e retoma sozinho.

**Preservado:** proteções de orçamento, provedor e frequência, D27, D28, permissões e auditoria. Entrada inválida não tem efeito parcial: a campanha segue em rascunho, sem aprovação, auditoria ou fila.

**Limitações e obrigações do frontend:** ver A8.

### F03.4-B3 — Versão revisada e estados de erro no assistente

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

<div class="evidence"><strong>Evidência:</strong> commit <code>06ce94f</code>; 875 testes do backend, ruff e mypy sem erros; 528 testes do frontend, typecheck sem erros, oxlint sem erros (só avisos em <code>components/ui</code>), build concluído. <code>schema.d.ts</code> idêntico ao OpenAPI atual, conferido por diff. 36/36 verificações em duas abas reais, com <code>make e2e-up</code>, banco descartável e mock, sem worker. 29 defeitos reintroduzidos: 28 detectados pela suíte; o outro era código morto, removido. Nenhuma migration, variável nova, chamada de <code>start</code> ou disparo.</div>

**Escopo definido na divisão da F03.4-B:** versão revisada e estados de erro no assistente, ainda sem o diálogo final. A proteção concorrente do PATCH entrou no escopo por autorização do Product Owner, depois da investigação de `button_outcomes`.

**Causa corrigida.** `ValidationPanel` enviava `PATCH {button_outcomes}` em toda validação, sem pré-condição. O `FOR UPDATE` serializava as gravações, mas não impedia que a última vencesse: uma aba com leitura antiga apagava o que outra tinha gravado. A pré-condição `expected_config_version` sob a trava fecha essa janela (D34).

**Garantias do assistente:**

- **Versões revisadas.** `reviewedRecipientsVersion` só é escrita por uma validação, e `reviewedConfigVersion` só por "Confirmar configuração". Abrir a Tela 3, refetch e PATCH não aprovam nada.
- **`baseConfigVersion`.** É a versão sobre a qual o assistente grava. Vem da resposta do POST, da resposta de PATCH protegido ou de uma decisão explícita do usuário. Refetch e PATCH só de nome nunca a movem. Toda gravação protegida a envia, inclusive na Tela 1.
- **`savedOutcomes`.** São os desfechos que o servidor tem para essa base. Só há PATCH de `button_outcomes` quando `mapping.outcomes` difere deles; revalidar sem mudança não envia PATCH.
- **Confirmação explícita.** Qualquer mudança relevante de configuração invalida a confirmação anterior, e gravar nunca vale como revisão: "Manter minha alteração" deixa `reviewedConfigVersion` nula.
- **Persistência.** A base segue no `sessionStorage`, com valores inválidos descartados. Rascunho sem base é tratado como conflito.

<p style="break-after: avoid"><strong>Tratamento de conflitos:</strong></p>

- Há conflito quando a versão do servidor é maior que a base. Versão menor é só GET atrasado.
- A alteração local é preservada, e a tela mostra os valores atuais e o resultado de manter a alteração.
- "Usar os valores atuais" não grava nada: adota o servidor, sem aprovar. "Manter minha alteração" grava com a versão exibida.
- O 409 na validação impede o upload. Novo 409 durante a resolução mostra os valores novos e repete a decisão; nenhum 409 é ignorado.
- Durante o conflito, "Continuar" fica travado na Tela 1, e "Validar destinatários" trava se houver alteração pendente. Sem alteração, validar é permitido e a Tela 3 exige confirmar.
- `useStartRecovery` e `wizardRecovery` tratam os erros do `start` e conferem o estado depois de falha ambígua, sem repetir o pedido às cegas.

**Validado em duas abas:** A) a outra aba altera e esta revalida sem PATCH, com desfechos intactos e revisão exigida; B) alteração intencional persistida, versionada e com confirmação invalidada; C) gravações simultâneas com uma resposta 200 e uma 409, sem upload do perdedor; D) Opt-out manual preservado até decisão explícita; segunda alteração durante a resolução com novo 409 e nova decisão.

**Limitações:** ver A8.

### F03.4-B4 — `CostSummary`, `ScheduleField` e `StartDialog`

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

<div class="evidence"><strong>Evidência:</strong> commit <code>26c37fb</code>; 630 testes do frontend, typecheck sem erros, oxlint sem erros (só avisos em <code>components/ui</code>), build concluído. Backend sem alteração: pytest, ruff e mypy não foram repetidos. Navegador com <code>make e2e-up</code>, banco descartável, provedor mock e nenhum worker: 43/43 verificações do fluxo e 56/56 de cancelamento e acessibilidade. No banco: zero <code>sent_at</code>, zero <code>wamid</code> e nenhum destinatário além de <code>draft</code>, <code>queued</code> e <code>cancelled</code>. O F03.4 foi encerrado na F03.4-B5.</div>

**Escopo definido na divisão da F03.4-B:** custo, agendamento e disparo na Tela 3, pelo prompt do F03.4 abaixo, com as obrigações registradas nos fechamentos anteriores. O `start` envia as versões revisadas guardadas pelo assistente; `baseConfigVersion` nunca substitui `reviewedConfigVersion`.

**Garantias da Tela 3:**

- **Estimativa.** Vem do endpoint real, com as versões da lista e da configuração na chave da query. Resposta antiga não substitui a nova, e estimativa de outra versão não autoriza o início. O frontend não calcula preço e distingue estimado de cobrado.
- **Horário.** Exibido e digitado em `America/Sao_Paulo`, enviado em ISO 8601 com offset explícito, sem depender do fuso do navegador. Horário inexistente é recusado, sem deslocar. A tela explica que iniciar não é envio instantâneo e que as mensagens aguardam a janela.
- **Conferência ao abrir.** O diálogo relê a campanha, cancelando qualquer GET em andamento, e refaz a estimativa. Só o clique na confirmação chama o `start`.
- **Sem repetição.** Trava síncrona contra duplo clique e nenhuma nova tentativa automática. Resposta perdida passa pela recuperação da F03.4-B3.
- **Recusas.** `recipients_changed` volta a exigir validação, `campaign_config_changed` exige nova revisão, e `campaign_not_draft` leva à campanha. Nenhuma recusa cria outra campanha.
- **Simulação.** Com provedor mock, o diálogo avisa que nenhuma mensagem real será enviada.

<p style="break-after: avoid"><strong>Decisões de UX aprovadas pelo Product Owner:</strong></p>

- **D35.** Horário local ambíguo, repetido no fim do horário de verão, é recusado.
- **D36.** A confirmação exige digitar o nome da campanha.
- **D37.** Depois de um `start` confirmado, o assistente redireciona ao detalhe da campanha.

<p style="break-after: avoid"><strong>Correções adicionais, identificadas na validação no navegador e aprovadas pelo Product Owner:</strong></p>

- **Duplo clique no `ConfirmDialog`.** Gerava dois POST de cancelamento: o segundo voltava 409, e a tela mostrava erro embora a campanha estivesse cancelada. A causa era `isPending` chegar depois do segundo clique. Agora há trava síncrona no componente. Evidência: `ConfirmDialog.test.tsx`, que falhava sem a correção, e um único pedido por fluxo no navegador.
- **Foco ao fechar o `StartDialog`.** Caía no `BODY`, porque o diálogo abre sem `DialogTrigger`. Agora volta ao botão de revisão; depois de uma recusa, vai ao aviso. Evidência: testes de Esc e de recusa, e foco conferido no navegador após Cancelar, Esc e recusa.
- **Abertura em 390 px.** O foco no campo do nome escondia o resumo. Agora o foco vai ao próprio diálogo, e o primeiro Tab leva ao campo. Evidência: `scrollTop` 0 no navegador e captura de tela conferida.
- **Nome acessível do botão de fechar.** Era "Close". Agora é "Fechar" em `components/ui/dialog.tsx`. Evidência: ordem de Tab conferida no navegador.

**Correção da própria validação.** "Descartar" podia cancelar no servidor e deixar a tela em `/campanhas/nova`, porque a recarga desmontava a Tela 3 antes do callback de `mutate`. `ReviewStep` usa `mutateAsync`, e `useCancelCampaign` não espera mais a recarga. O teste de regressão falha no código antigo.

**Validado no navegador, com o navegador em `Asia/Tokyo`:** fluxo completo das três telas; envio imediato com duplo clique, um POST e um início auditado; agendamento de 09:30 em São Paulo gravado como 12:30 UTC, na campanha e na fila; passado e 04/11/2018 00:30 recusados; teto insuficiente; resposta perdida sem repetição; as três recusas com o diálogo aberto; desktop e 390 px. Cancelamento em `CampaignActions`, `ResumeChoice` e "Descartar": confirmado, recusado, falha da API e duplo clique, sem perda de estado. `StartDialog`: Tab e Shift+Tab presos, Esc, Enter sem confirmação acidental, bloqueio durante a operação e foco ao fechar.

**Mutações:** 29 aplicadas na implementação. 27 foram detectadas de início; uma passou a ser detectada com teste novo, e a outra revelou uma proteção inalcançável, removida.

**Limitações:** ver A8.

<div class="nextsec">

### F03.4-B5 — Validação manual e fechamento do F03.4

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

</div>

**Escopo definido na divisão da F03.4-B:** validação manual e fechamento. O F03.4 só fecha com a B5.

<div class="evidence"><strong>Evidência:</strong> commit <code>d54956c</code>. 880 testes do backend, ruff e mypy sem erros; 643 testes do frontend, typecheck sem erros, oxlint sem erros (só avisos em <code>components/ui</code>), build concluído. Navegador com <code>make e2e-up</code>, banco descartável, provedor mock, nenhum worker e fuso <code>Asia/Tokyo</code>: 122/122 verificações, com as Telas 1 a 3, recarga, concorrência em duas abas (casos A a F), agendamento, orçamento e UX em desktop e 390 px.</div>

<div class="evidence"><strong>Banco e API.</strong> 20 campanhas; 11 inícios, no máximo 1 por campanha, com as versões da auditoria iguais às da campanha; 345 destinatários, nenhum <code>sent_at</code>, nenhum <code>wamid</code> e nenhum evento de webhook. Campanhas <code>running</code> com destinatários <code>queued</code> não representam entrega: não havia worker. No log da API, 20 chamadas de <code>start</code> (11 com 200, 7 com 409, 2 com 422), nenhuma menção a provedor e nenhuma conexão externa. Ambiente encerrado sem banco, processo ou contêiner temporário.</div>

<div class="evidence"><strong>Defeitos corrigidos.</strong> D-B5-1: o ritmo aparecia como <code>1.5 msg/s</code> na revisão; agora segue o formato brasileiro. D-B5-2: o aviso de <code>budget_exceeded</code> mostrava <code>US$ 0.125000</code>; agora mostra <code>US$ 0,125</code>, sem mudar <code>code</code>, <code>status</code> ou <code>details</code>.</div>

<div class="evidence"><strong>Verificações adicionais, pedidas na revisão do Product Owner.</strong> 1) <code>scheduled_in_past</code>: o erro aparece em português no campo, com foco nele, e os dados são preservados. A confirmação fica bloqueada para o horário recusado e para qualquer horário igual ou anterior, inclusive com relógio local atrasado e depois de recarregar, e só volta com horário posterior ou com "Enviar agora". A nova tentativa exige novo clique e novo nome digitado; nada é repetido sozinho. 2) <code>surcharge_note</code>: com estimativa em stub local, a nota preenchida aparece com o texto da API, a nula não gera aviso, os valores continuam os da API, e uma nova versão retira o aviso antes de a nova estimativa chegar. Estimativa com erro também não mantém o aviso.</div>

<div class="evidence"><strong>A conclusão do F03.4 não autoriza disparos reais.</strong> As pendências de F03.5, E2-VAL, B10 e go-live continuam obrigatórias, conforme a seção A8.</div>

### F03.4-B — Estimativa, agendamento e confirmação

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

<div class="evidence"><strong>Obrigatórias na F03.4-B4, registradas no fechamento da F03.4-B2.</strong> A) Rejeitar horários locais inexistentes, incluindo casos históricos de horário de verão: <code>saoPauloLocalToIso</code> pode normalizá-los em silêncio, e o <code>ScheduleField</code> deve converter o instante de volta ao fuso de origem e rejeitar diferenças. B) Exibir corretamente o horário agendado no fuso <code>America/Sao_Paulo</code>. C) Explicar quando a campanha está aguardando a abertura da janela de envio. D) Não converter horários locais usando interpretações implícitas de <code>new Date()</code>.</div>

<div class="evidence"><strong>Contrato vigente para o prompt abaixo, que fica preservado.</strong> O <code>start</code> exige <code>expected_recipients_version</code> e <code>expected_config_version</code>. A F03.4-B guarda a versão da configuração apresentada na revisão, envia as duas versões e trata 409 <code>recipients_changed</code> e 409 <code>campaign_config_changed</code>.</div>

**Prompt v1.2 — F03.4**

````text
TAREFA F03.4 — Assistente: estimativa, agendamento e confirmação do disparo.
Leia CLAUDE.md e, em docs/PROMPTS_CLAUDE_CODE_v1.2.md, as seções "F03", "13.5" e "13.6".

1. IDENTIFICADOR: F03.4.

2. OBJETIVO DE NEGÓCIO: nada é enviado sem o usuário ver custo, limites e horário, e sem confirmar explicitamente.

3. ESTADO ATUAL: backend completo (estimate, start com travas, scheduled_in_past). Frontend tem useCampaignEstimate,
useStartCampaign e lib/timezone.ts com testes. A tela é placeholder.

4. PRÉ-REQUISITOS: F03.3 concluído. F04.1 concluído (o disparo redireciona para o detalhe).

5. ESCOPO EXATO:
- CostSummary na Tela 3: válidos, ignorados, custo esperado e máximo em USD, custo esperado em BRL, teto, sobretaxa
  (surcharge_note), limite de 24 h (disponível agora, dias necessários), janela e ritmo ("Padrão do sistema" se vazio).
- ScheduleField: "Enviar agora" ou "Agendar" com data e hora de São Paulo, informando o fuso na tela.
- StartDialog: resumo, aviso "SIMULAÇÃO — Nenhuma mensagem real será enviada." quando campaign.wa_provider = mock,
  digitação exata do nome da campanha, botão "Disparar N mensagens".
- Estimativa refeita ao entrar na tela e ao abrir o Dialog; N vem da estimativa mais recente.
- Depois do start: limpar o sessionStorage e redirecionar para /campanhas/{id}.
- "Voltar e revalidar" nos erros que exigem nova validação. "Descartar" chama /cancel.

6. JÁ EXISTE E DEVE SER REUTILIZADO: useCampaignEstimate, useStartCampaign, useCancelCampaign, saoPauloLocalToIso,
nowInSaoPaulo, formatUSD, formatBRL, ConfirmDialog como referência visual, clearWizard.

7. ARQUIVOS PROVÁVEIS: new/review/{CostSummary,ScheduleField,StartDialog}.tsx; steps/ReviewStep.tsx.

8. CONTRATOS DE API: GET /campaigns/{id}/estimate (valores decimais em string; budget_ok; messaging_limit {limit,
used_last_24h, available_now, days_needed}; surcharge_note). POST /campaigns/{id}/start com corpo opcional;
scheduled_at exige fuso. Erros: 422 scheduled_in_past, 422 no_valid_recipients, 409 budget_exceeded, 409
template_changed, 409 template_not_approved, 409 template_category_unsupported, 409 campaign_not_draft.

9. REGRAS DE DOMÍNIO:
- Enviar agora = sem corpo. Agendar = ISO com offset explícito, ex. 2026-11-01T09:00:00-03:00, nunca com sufixo Z
  aplicado a horário local. Este foi o erro anterior de "scheduled in past".
- Banco em UTC; tela em America/Sao_Paulo, independente do fuso do navegador.
- Offset vem de Intl para a data escolhida, nunca -03:00 fixo, para valer se o horário de verão voltar.
- Decisões usam os campos do backend (budget_ok); Number() só para exibir.
- O botão fica bloqueado com budget_ok=false, zero válidos, estimate.valid ≠ upload.valid ou estimativa com erro.
- start só é chamado por clique no Dialog. Nenhum efeito na montagem da tela dispara escrita.
- Falha de rede no start: NÃO reenvia. Consulta GET /campaigns/{id}; se não for draft, redireciona; se for, permite
  nova tentativa manual.

10. SEGURANÇA: papel analyst+; backend continua decidindo. Não crie caminho que contorne opt-out, supressão,
frequência, orçamento, aprovação de template, fingerprints ou janela. Nenhum log com token ou telefone.

11. CASOS DE BORDA: data passada (erro claro no campo); data inválida; horário fora da janela (avisar sem bloquear,
porque send_window_days não é exposto: o envio aguarda a janela); hora inexistente ou ambígua em transição de horário
de verão; navegador em outro fuso; limite de 24 h insuficiente (days_needed > 1, avisar); duplo clique; Dialog aberto e
template muda; orçamento estoura entre etapas; F5 no meio; nome com espaços nas pontas; campanha iniciada em outra aba.

12. TESTES UNITÁRIOS: conversão de fuso com navegador em UTC e em outro fuso; offset histórico; validação de futuro e
passado; condição de habilitação do botão; regra de nome exato.

13. TESTES DE INTEGRAÇÃO (componente com API simulada): bloqueio por orçamento; divergência de contagem; Enviar agora
sem scheduled_at; Agendar com offset; simulação só em mock; duplo clique envia 1 start; rede cai sem reenvio; reload não
dispara; cada erro da seção 8 mostra a saída certa; redirecionamento e limpeza do sessionStorage.
Backend: acrescentar teste de scheduled_at com offset -03:00 igual ao futuro em UTC, se ainda não houver.

14. TESTES E2E: cobertos no F03.5.

15. VALIDAÇÃO MANUAL: teto baixo trava o disparo; agendar para 10 min à frente e conferir horário em /campanhas/{id} e
UTC no banco de teste descartável; data passada mostra erro; F5 na Tela 3 não dispara nada.

16. CRITÉRIOS DE ACEITE:
- Item F da seção "F03" completo.
- Confirmação digitada exigida; 1 clique gera 1 start.
- Horário gravado corresponde ao escolhido, sem o erro scheduled_in_past indevido.
- vitest, typecheck, oxlint, build e pytest verdes.

17. RESTRIÇÕES: não mude regras de start. Não implemente webhook nem funil. Sem commit ou push.

18. RELATÓRIO FINAL: arquivos, comandos com resultado real, pendências.

19. CONDIÇÃO PARA AVANÇAR: critérios aceitos pelo usuário. Próxima tarefa: F03.5.
````


### F03.5 — Testes e revisão final

<div class="tstatus"><span class="st part">◐ PARCIAL: F03.5-A concluída; F03.5-B e F03.5-C pendentes</span></div>

**Divisão aprovada na auditoria:** F03.5-A (idempotência), F03.5-B (E2E automatizado e desempenho) e F03.5-C (revisão final). As três seções vêm depois do prompt abaixo, que continua valendo sem alteração.

<div class="evidence"><strong>Pendência herdada do F04.1:</strong> na revisão de acessibilidade, avaliar <code>components/ui/progress.tsx</code>, que não repassa corretamente o valor ao componente Radix.</div>

<div class="evidence"><strong>Pendência herdada do F03.2, resolvida na F03.5-A:</strong> a idempotência da criação quando a resposta de <code>POST /campaigns</code> se perde (<code>3fd68e9</code>, D38). O item 8 do prompt abaixo diz "nenhum novo": o contrato novo foi aprovado como exceção.</div>

<div class="evidence"><strong>Melhoria de UX herdada do F03.3, sem bloqueio:</strong> apresentar o erro de upload quando ele ocorrer fora da Tela 2.</div>

**Prompt v1.2 — F03.5**

````text
TAREFA F03.5 — Assistente: testes de ponta a ponta e revisão final.
Leia CLAUDE.md e, em docs/PROMPTS_CLAUDE_CODE_v1.2.md, as seções "F03" e "13.6".

1. IDENTIFICADOR: F03.5.

2. OBJETIVO DE NEGÓCIO: provar no navegador real que o assistente cumpre RNF-08, do CSV ao disparo em ≤ 3 telas e ≤ 5 min.

3. ESTADO ATUAL: @playwright/test está instalado, mas não há playwright.config nem pasta e2e. Nenhum teste E2E existe.

4. PRÉ-REQUISITOS: F03.2, F03.3 e F03.4 concluídos.

5. ESCOPO EXATO:
- Criar frontend/playwright.config.ts, frontend/e2e/ e script npm run e2e.
- E2E do caminho feliz com o CSV de exemplo em modo coluna.
- Documentar em frontend/README.md como subir o ambiente E2E.
- Revisar os 12 critérios abaixo e cronometrar o fluxo.

6. JÁ EXISTE E DEVE SER REUTILIZADO: docs/exemplos/campanha_exemplo.csv, MockProvider, scripts/create_admin.py, seed de
templates mock (app/services/templates.py), make api/worker.

7. ARQUIVOS PROVÁVEIS: frontend/playwright.config.ts, frontend/e2e/nova-campanha.spec.ts, frontend/package.json (script),
frontend/README.md, Makefile (alvo e2e-ui, se simples).

8. CONTRATOS DE API: todos os do assistente; nenhum novo.

9. REGRAS DE DOMÍNIO: WA_PROVIDER=mock; banco próprio e descartável (nunca o de dev nem disparador_test), recriado por
execução, porque o limite de frequência (FREQUENCY_CAP, 7 dias) reprova números já usados. Sem números reais de terceiros.

10. SEGURANÇA: credenciais de teste só em variáveis de ambiente; nada de segredos versionados; o spec recusa rodar se o
provedor reportado em /health não for mock.

11. CASOS DE BORDA: limpeza do ambiente em falha; porta ocupada; execução em horário fora da janela (definir
SEND_WINDOW_* do ambiente E2E para não depender do relógio); dia não permitido.

12. TESTES UNITÁRIOS: não há novos, salvo lacunas encontradas na revisão.

13. TESTES DE INTEGRAÇÃO: revisar se os erros do start têm cobertura; completar lacunas.

14. TESTES E2E (nova-campanha.spec.ts):
login → /campanhas/nova → dados → CSV de exemplo → modo coluna → painel de opt-in → validar → 10 total, 8 válidos, 2
ignorados (INVALID_PHONE, NO_OPT_IN) → preview → custo US$ 0,50 → digita o nome → redireciona para /campanhas/{id} com
aviso de simulação tendo aparecido.

15. VALIDAÇÃO MANUAL: cronometrar uma pessoa que não participou do desenvolvimento, se possível; registrar o tempo.
Repetir com WA_PROVIDER=meta e números de teste próprios, se as credenciais estiverem disponíveis.

16. CRITÉRIOS DE ACEITE (todos verificáveis):
1) no máximo 3 telas; 2) ≤ 5 minutos; 3) cria 1 campanha; 4) opt-in explicado antes de validar; 5) descadastro
identificado; 6) relatório com motivos e inválidos para baixar; 7) reenvio substitui; 8) preview navegável e aleatório;
9) custo, limites, janela e ritmo visíveis; 10) agendamento correto; 11) confirmação digitada; 12) redireciona ao detalhe.

17. RESTRIÇÕES: não configure CI (Q01). Não crie homologação de 300 destinatários (E2-VAL). Sem commit ou push.

18. RELATÓRIO FINAL: tabela dos 12 critérios com evidência, tempo medido, comandos com resultado real, pendências.

19. CONDIÇÃO PARA AVANÇAR: 12 critérios atendidos. Checkpoint C alcançado. Próxima tarefa: E2-VAL.
````


<div class="pagebreak"></div>

### F03.5-A — Idempotência da criação de campanha

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

**Decisão:** D38.

<p style="break-after: avoid"><strong>Contrato de <code>POST /campaigns</code>, com o cabeçalho <code>Idempotency-Key: UUID</code>:</strong></p>

| Situação | Resposta |
|---|---|
| Primeira criação | 201 + `CampaignOut` |
| Mesma chave e payload equivalente | 200 + `CampaignOut` no estado atual, em qualquer status, sem recriar nem alterar |
| Mesma chave e payload diferente | 409 `idempotency_key_conflict`, com `details.campaign_id`, sem alterar nada |
| Chave ausente, inválida ou UUID nulo | 422 |
| Usuário sem permissão | 403, antes de olhar a chave |

<p style="break-after: avoid"><strong>Migration e constraints.</strong> Revisão <code>f2c9b6d1e5a3</code>, aditiva e reversível, sem backfill:</p>

- `campaigns.creation_key`, UUID anulável.
- `campaigns.creation_fingerprint`, 64 caracteres, anulável.
- Índice único parcial `uq_campaigns_created_by_creation_key` em `(created_by, creation_key)`, `WHERE creation_key IS NOT NULL`.

<p style="break-after: avoid"><strong>Garantias:</strong></p>

- **Transação.** `INSERT ... ON CONFLICT DO NOTHING` dirigido só a esse índice: outras constraints continuam levantando. O concorrente espera o vencedor; se ele desfizer, o concorrente cria.
- **Auditoria.** `campaign.create` só para o vencedor, na mesma transação. `campaign.create_replayed` e `campaign.create_conflict` registram as demais tentativas.
- **Fingerprint.** SHA-256 do corpo validado, com `Decimal` canônico e serialização determinística, gravado na criação e nunca recalculado. `1.50` e `1.5`, `09:00` e `09:00:00`, ausente, `null` e o padrão coincidem. Texto vale como veio.
- **Isolamento.** A chave vale por `created_by`, e a mesma chave de outro usuário cria outra campanha, sem revelar nada.
- **Persistência.** A chave nasce antes do primeiro POST e é gravada de forma síncrona: se a gravação falhar, não há POST. Sobrevive a perda da resposta, timeout, novo clique, F5 e edição do formulário.
- **Depois do F5.** O formulário volta, nada é chamado ao montar, o CSV é pedido de novo e o próximo clique explícito repete a chave.
- **Recuperação.** 201, 200 e 409 passam pela mesma adoção. Com dados diferentes, o assistente lê a campanha, mostra "Campanha original recuperada" e preserva as edições locais; quem aplica é o próximo clique, pelo PATCH com `expected_config_version`. Fora de draft, usa a interrupção existente. D27, D28 e D34 continuam valendo.
- **Conta.** Snapshot e chave guardam só o id do usuário. Outra conta nunca os restaura e apaga o que encontrar.
- **Logout e expiração.** O logout voluntário apaga snapshot e chave, sem cancelar campanha. A expiração preserva a tentativa para o mesmo usuário.
- **Descarte.** Com criação em aberto e sem `campaignId`, "Descartar tentativa" pede confirmação, avisa que um rascunho pode existir, não chama a API e limpa snapshot e chave. A próxima criação usa chave nova.

<div class="evidence" style="break-inside: avoid"><strong>Evidência:</strong> commit <code>3fd68e9</code>. 929 testes do backend, ruff e mypy sem erros; 688 testes do frontend, typecheck sem erros, oxlint sem erros (só avisos em <code>components/ui</code>), build concluído. Concorrência com sessões independentes: 10 POST simultâneos em 5 rodadas, cada uma com um 201, nove 200, 1 campanha e 1 <code>campaign.create</code>; 6 POST com payloads diferentes, com um 201, cinco 409 e 1 campanha.</div>

<div class="evidence" style="break-inside: avoid"><strong>Navegador.</strong> <code>make e2e-up</code>, banco descartável, provedor mock, sem worker: 32/32 verificações em duas execuções, cobrindo R1 a R4, conflito 409, logout voluntário, expiração, troca de conta, descarte e UUID nulo. Nenhum destinatário na fila, nenhum traceback na API e ambiente encerrado sem banco ou processo restante.</div>

<div class="evidence" style="break-inside: avoid"><strong>Defeito corrigido na validação visual.</strong> O aviso de recuperação ficava atrás do cabeçalho fixo, embora os testes passassem. A página agora rola até o aviso, inclusive nos demais avisos do assistente.</div>

**Limitações:** ver A8.

<div class="nextsec">

### F03.5-B — E2E automatizado e desempenho

<div class="tstatus"><span class="st next">➤ PRÓXIMA TAREFA A EXECUTAR</span></div>

</div>

**Escopo proposto na auditoria:** infraestrutura Playwright, caminho feliz do item 14 do prompt, amostra de concorrência e recuperação, cronometragem, janela do ambiente E2E independente do relógio e recusa de rodar sem provedor mock. Sem CI (Q01) e sem os 300 destinatários (E2-VAL).

<div class="evidence" style="break-inside: avoid"><strong>Obrigatório: os testes automatizados precisam respeitar o limite de login.</strong> São 5 tentativas a cada 60 segundos em <code>POST /auth/token</code>, e o roteiro manual da F03.5-A recebeu 429 ao concentrar logins. Reaproveite a sessão autenticada e reserve o login real aos cenários que o exercitam. As regras de autenticação não mudam.</div>

<div class="evidence" style="break-inside: avoid"><strong>A confirmar com o Product Owner antes de iniciar:</strong> a amostra E2E além do caminho feliz; deixar <code>WA_PROVIDER=meta</code> fora do F03.5; quem cronometra o RNF-08. O item 14 cita custo de US$ 0,50, que é o custo máximo: o esperado é US$ 0,395, e o spec deve conferir os dois.</div>

### F03.5-C — Revisão final e encerramento

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

**Escopo proposto na auditoria:** tabela dos 12 critérios com evidência, `aria-valuenow` em `components/ui/progress.tsx`, revisão do item 13 do prompt, medição humana, documentação e Checkpoint C. Próxima tarefa depois dela: E2-VAL.

### F04 — Lista e detalhe de campanha (acompanhamento do envio)

<div class="tstatus"><span class="st part">◐ IMPLEMENTADO · VALIDAÇÃO PENDENTE</span></div>

Objetivo: ver o envio progredir e controlar pausa, retomada e cancelamento. O funil completo entra no F05, depois do webhook.

<div class="evidence"><strong>Evidência:</strong> Commits <code>2315cbc</code> (backend), <code>742afc1</code> (frontend) e <code>8c609d4</code> (documentação v1.2). <code>CampaignsPage</code>, <code>CampaignDetailPage</code>, <code>CampaignActions</code>, <code>CampaignProgress</code>, <code>RecipientsTab</code>, <code>FailuresTab</code>; backend <code>error_texts.py</code>, <code>csv_export.py</code>, <code>GET /campaigns/{id}/failures</code>, <code>/recipients/report.csv</code>; <code>CampaignProgress.test</code>, <code>CampaignDetailPage.test</code>, <code>CampaignsPage.test</code>, testes em <code>test_campaigns</code>. Execução no navegador registrada em A2. <strong>Pendente:</strong> cancelamento e estados excepcionais em validação integrada (E2-VAL). Ampliações de API aprovadas pelo usuário.</div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1, executado)

````text
TAREFA F04 — /campanhas e /campanhas/{id}. Leia CLAUDE.md.

1) /campanhas: tabela (nome, status com badge, criada em, válidos, enviados, falhas, progresso %),
filtros por status, botão "Nova campanha".
2) /campanhas/{id}:
    - Cabeçalho: nome, status, provedor, quem aprovou e quando, janela, ritmo, ações
Pausar/Retomar/Cancelar (com confirmação; respeita o papel) e motivo de pausa quando houver.
    - Progresso: barra (enviadas/válidas) e contadores por status (queued, sending, sent, delivered, read,
failed, deferred, suppressed, unknown, cancelled). Polling a cada VITE_POLL_INTERVAL_MS só enquanto
status for running ou scheduled.
    - Aba "Destinatários": tabela paginada com telefone mascarado, nome, status, tentativas, último erro
(código + título em português), horários; filtros por status; exportar CSV.
    - Aba "Falhas": agrupadas por código (contagem, significado em português, ação recomendada) a partir
dos dados dos destinatários.
    - Aba "Funil": placeholder "disponível após o webhook (F05)".
3) Alerta visível no topo quando a campanha estiver pausada com pause_reason (ex.: erro de conta,
template pausado). Os alertas globais do sistema entram no F06.
4) Testes: componente de progresso e o polling liga/desliga.
````

**Texto original: validação**

````text
Como validar (você): dispare em mock 300 linhas (gere com o faker ou duplique o CSV) e veja o progresso;
pause e retome no meio. Fim da Etapa 2: envio em massa pela interface funcionando.
````


### F04.1 — Progresso e clareza operacional

<div class="tstatus"><span class="st done">✔ CONCLUÍDO</span></div>

Complemento do F04, sem prompt na v1.1. **Justificativa:** o cálculo 6/8 = 75% está certo como proporção de enviadas, mas não representa o andamento da operação.

<div class="evidence"><strong>Evidência:</strong> <code>b13773b</code>. <code>describeCampaign</code>, usada na lista e no detalhe. 233 testes do frontend, typecheck, oxlint e build sem erros; backend sem alteração. Validação visual informada pelo usuário na campanha do B08: 7 de 8 processadas (87,5%), 6 de 8 aceitas (75%), "Aguardando próxima tentativa" e próxima tentativa exibida corretamente. <strong>Pendente:</strong> demais cenários integrados no E2-VAL; <code>components/ui/progress.tsx</code> na revisão do F03.5.</div>

**Prompt v1.2 — F04.1**

````text
TAREFA F04.1 — Progresso e clareza operacional da campanha.
Leia CLAUDE.md e, em docs/PROMPTS_CLAUDE_CODE_v1.2.md, as seções "F04" e "F04.1".

1. IDENTIFICADOR: F04.1 (complemento do F04; só frontend).

2. OBJETIVO DE NEGÓCIO: o usuário precisa entender, sem interpretar números, se a campanha ainda está
trabalhando, o que aconteceu com as mensagens e por que ela está parada. Caso real: "Teste E2E B08 - Mock",
8 válidos, 6 enviados, 1 falha, 1 adiado, 2 ignorados: a tela mostrava "Em andamento" e "75%", que parece
travado, quando na verdade só falta a nova tentativa do adiado.

3. ESTADO ATUAL: o F04 mostra uma única barra enviadas/válidas (campaignProgress.ts). O backend mantém a
campanha 'running' enquanto houver queued, sending ou deferred (PENDING em app/workers/scheduler.py), então
um único deferred a segura por até 24 h. 'unknown' não segura a conclusão. Uma campanha 'completed' com
falhas nunca chega a 100% e parece incompleta para sempre.

4. PRÉ-REQUISITOS: F04 commitado. Nenhuma dependência do F03.

5. ESCOPO EXATO:
a) Em campaignProgress.ts, nova função pura que recebe status da campanha e counts e devolve três blocos:
   - Processamento: processed = válidas − (draft + queued + sending + deferred); percent = processed/válidas.
     Termina em 100% quando não há pendências, mesmo com falhas.
   - Resultado: aceitas (sent + delivered + read), falhas definitivas (failed), suprimidas (suppressed),
     canceladas (cancelled), resultado desconhecido (unknown), pendentes e adiadas.
   - Estado operacional: um texto derivado, conforme a tabela da seção 9 abaixo.
b) CampaignProgress passa a mostrar o estado operacional, a barra de PROCESSAMENTO e o resultado.
   "Aceitas: 6 de 8 (75%)" continua visível, com o rótulo de aceitas, nunca de entregues.
c) /campanhas: a coluna Progresso usa processamento; abaixo do badge aparece o estado derivado quando ele
   acrescentar informação (ex.: "Concluída com falhas").
d) RecipientsTab: nova coluna ou linha "Próxima tentativa" com next_attempt_at para queued/deferred que já
   tiveram tentativa (attempts > 0).
e) Textos explicativos (tooltip ou legenda) para Adiada, Desconhecido, Falhou e Suprimido.

6. JÁ EXISTE E DEVE SER REUTILIZADO: summarizeProgress, PROGRESS_STATUSES, RECIPIENT_STATUS_LABELS,
CampaignStatusBadge, useLiveCampaign, isLiveStatus, formatDateTime, formatPercent, ui/tooltip.
RecipientOut já traz next_attempt_at e deferred_count: não é preciso mudar a API.

7. ARQUIVOS PROVÁVEIS: frontend/src/pages/campaigns/{campaignProgress.ts, CampaignProgress.tsx,
CampaignsPage.tsx, RecipientsTab.tsx, labels.ts} e os testes correspondentes.

8. CONTRATOS DE API: nenhum novo. Usa CampaignOut.counts, status, pause_reason, scheduled_at e
RecipientOut.next_attempt_at. Não existe na API a menor data de próxima tentativa da campanha: não calcule
isso a partir de uma página, porque o resultado seria errado com muitas linhas. A data aparece por linha.

9. REGRAS DE DOMÍNIO (estado operacional; o status do backend não muda):
   status          | condição nos counts                      | texto
   draft           | —                                        | Rascunho
   scheduled       | —                                        | Agendada para <data em São Paulo>
   running         | queued + sending > 0                     | Enviando mensagens
   running         | só deferred pendente                     | Aguardando próxima tentativa
   running         | sem pendências                           | Finalizando
   paused          | —                                        | Pausada + pause_reason se houver
   completed       | failed = 0 e unknown = 0                 | Concluída
   completed       | unknown > 0                              | Concluída · N envio(s) aguardando reconciliação
   completed       | failed > 0 e unknown = 0                 | Concluída com falhas
   cancelled       | —                                        | Cancelada
- "Concluída com falhas" é rótulo de tela. NÃO crie status novo no backend.
- Aceita não é entregue: até o B10 só existe aceite pela API. Nunca use "entregue" para sent.
- unknown NUNCA é reenviado automaticamente (regra 4). O texto deve dizer que o provedor pode ter aceitado,
  que não haverá reenvio e que a reconciliação depende do webhook (B10).
- deferred: nova tentativa automática, uma única vez, após pelo menos 24 h.
- Falha 131026 fica 'failed' e o contato vai para a supressão; 'suppressed' é quem foi bloqueado antes do envio.

10. SEGURANÇA: telefone continua mascarado; sem PII em logs; nenhuma ação nova; papéis do F04 mantidos.

11. CASOS DE BORDA: zero válidas (0%, sem dividir por zero); counts vazio; só skipped; status de contagem
desconhecido pela tela não pode quebrar; campanha pausada mantém processamento correto; cancelada com
canceladas contadas como processadas; failed junto com unknown em 'completed' (mostra a reconciliação);
janela fechada ou limite de 24 h esgotado continuam como "Enviando mensagens" porque a API ainda não expõe
esse motivo (entra no F06): registre isso, não invente.

12. TESTES UNITÁRIOS (vitest, tabela de casos): todas as linhas da seção 9; o caso real 8/6/1/1 dá
processamento 7/8 = 87,5%, aceitas 6, "Aguardando próxima tentativa"; depois de resolvido o adiado com falha,
dá 100%, "Concluída com falhas"; zero válidas; 'draft' não conta como processada.

13. TESTES DE INTEGRAÇÃO (componente com API simulada): detalhe e lista exibem estado derivado; próxima
tentativa aparece só onde se aplica; polling do F04 continua ligando e desligando como antes.

14. TESTES E2E: não há nesta tarefa; os indicadores são cobertos no E2-VAL.

15. VALIDAÇÃO MANUAL: com mock, campanha com números terminados em 1111 e 0000: conferir "Aguardando próxima
tentativa" e a data na aba Destinatários; campanha só com 0000 e válidos: conferir "Concluída com falhas" e 100%.

16. CRITÉRIOS DE ACEITE:
- A campanha 8/6/1/1 deixa de parecer travada e explica o que aguarda.
- Campanha sem pendências sempre mostra processamento em 100%, com ou sem falhas.
- Nenhum texto confunde aceita com entregue.
- Nenhuma alteração em backend, migrations ou schema.d.ts.
- vitest, typecheck, oxlint e build verdes.

17. RESTRIÇÕES: não altere máquina de estados, regras de idempotência do B08 nem a API. Não redesenhe as
telas. Não implemente F03, B09 ou alertas do F06. Sem commit ou push.

18. RELATÓRIO FINAL: arquivos alterados, comandos rodados com o resultado real, tabela do estado operacional
como ficou, pendências.

19. CONDIÇÃO PARA AVANÇAR: critérios da seção 16 atendidos e aprovados pelo usuário. Próxima tarefa: F03.2.
````

**Comportamento implementado (`b13773b`).** O prompt acima fica preservado como registro; onde divergir, vale o que segue.

| Status | Condição (avaliada de cima para baixo) | Texto |
|---|---|---|
| `draft` | — | Rascunho |
| `scheduled` | — | Agendada para \<data em São Paulo\> |
| `running` | `sending > 0` | Enviando mensagens |
| `running` | `queued > 0` | Na fila para envio |
| `running` | `draft > 0` ou status não reconhecido pela tela | Em andamento |
| `running` | só `deferred` pendente | Aguardando próxima tentativa |
| `running` | sem pendências | Finalizando |
| `paused` | — | Pausada; motivo no alerta do detalhe e na lista |
| `completed` | zero válidas | Concluída sem envios |
| `completed` | sem `failed` e sem `unknown` | Concluída |
| `completed` | `failed > 0` | Concluída com falhas |
| `completed` | `unknown > 0` | Concluída · N envio(s) aguardando reconciliação |
| `completed` | `failed > 0` e `unknown > 0` | Concluída com falhas · N envio(s) aguardando reconciliação |
| `cancelled` | nada deixou de sair | Cancelada |
| `cancelled` | `draft + queued + deferred + cancelled > 0` | Cancelada · N não enviada(s) |

- **Processamento:** soma explícita de aceitas, `failed`, `suppressed`, `cancelled` e `unknown`, sem subtração. Status que a tela não conhece fica em "Não reconhecidos" e nunca conta como processado; não se confunde com `unknown`.
- **Percentual:** o valor real é mantido. O teto de 99,9% com pendência aberta existe só na exibição.
- **Zero válidas e cancelada com `draft`:** 0%, sem 100% artificial. Campanha cancelada mostra "Não enviadas" em vez de pendentes.
- **Próxima tentativa:** linha na coluna Horários, para `queued` e `deferred` com tentativa. Data futura: "Próxima tentativa: a partir de ...". Data vencida: "Elegível para nova tentativa desde ...". A data é elegibilidade, não garantia de envio.
- **Ignorados:** aparecem à parte, fora das válidas. As explicações de status são legendas condicionais.


### E2-VAL — Homologação da Etapa 2

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

<div class="evidence"><strong>Pendência herdada do F03.2, a resolver antes desta tarefa:</strong> revisar a política de consentimento no endpoint <code>/contacts/import</code> e os efeitos posteriores da remoção de uma supressão. A idempotência do F03.5 foi resolvida na F03.5-A (D38).</div>

<div class="evidence"><strong>Obrigatória antes desta tarefa, registrada no fechamento da F03.4-B1:</strong> corrigir linhas que expiram em <code>sending</code> antes do POST. Hoje elas viram <code>unknown</code> sem terem sido enviadas.</div>

<div class="evidence"><strong>Ambiente:</strong> a validação manual usa <code>make e2e-up</code> e <code>make e2e-down</code>, com banco descartável conferido antes de cada escrita.</div>

Tarefa complementar (D18). **Justificativa:** F03 e F04 foram feitos em ordem invertida, e a prova conjunta não cabe em nenhum deles. É o critério principal para concluir a Etapa 2 e iniciar o B09.

**Prompt v1.2 — E2-VAL**

````text
TAREFA E2-VAL — Homologação integrada da Etapa 2.
Leia CLAUDE.md e, em docs/PROMPTS_CLAUDE_CODE_v1.2.md, as seções "F03", "F04", "F04.1" e "E2-VAL".
Use o modo de planejamento.

1. IDENTIFICADOR: E2-VAL (complementar; não adiciona funcionalidade de produto).

2. OBJETIVO DE NEGÓCIO: demonstrar que uma campanha nasce, dispara e é gerenciada só pelo frontend, com todos os estados
excepcionais comprovados de forma repetível. É o critério principal para considerar a Etapa 2 concluída.

3. ESTADO ATUAL: o backend tem testes determinísticos de pausa, retomada, cancelamento no lote, unknown, 131049 e 131050.
Faltam: testes de papel para start, pause, resume e cancel; execução integrada pelo navegador; cancelamento e estados
excepcionais vistos na interface real.

4. PRÉ-REQUISITOS: F03.5 concluído (Checkpoint C). F04 e F04.1 commitados.

5. ESCOPO EXATO:
a) Testes de integração que faltam no backend: operator recebe 403 em start, pause, resume e cancel; analyst e admin
   passam; matriz de estados.
b) Gerador de CSV determinístico em frontend/e2e (300 válidos e distintos + casos negativos).
c) frontend/e2e/etapa2.spec.ts com o cenário abaixo, sem abrir o Swagger.
d) Relatório da execução em docs/homologacao_etapa2.md com data, versão (commit), resultados e tempo.

Cenário: 1 Postgres; 2 API mock; 3 worker mock; 4 frontend; 5 login; 6 sincronizar templates; 7 Nova campanha;
8 dados; 9 importar CSV; 10 mapear; 11 conferir opt-in; 12 validar; 13 revisar mensagens; 14 conferir custos e limites;
15 confirmar disparo; 16 acompanhar; 17 pausar; 18 retomar; 19 cancelar em campanha descartável; 20 conferir resultados
e falhas.

6. JÁ EXISTE E DEVE SER REUTILIZADO: MockProvider, determinístico pelo final do telefone no envio:
0000→131026, 1111→131049, 2222→130429 só na 1ª tentativa, 3333→132000, 4444→aceitação desconhecida.
playwright.config e padrões do F03.5, tests/integration/test_worker.py, helpers de test_campaigns.py.
As taxas MOCK_* afetam só os webhooks emitidos, que seguem desligados nesta etapa.

7. ARQUIVOS PROVÁVEIS: frontend/e2e/etapa2.spec.ts, frontend/e2e/fixtures/csv.ts, backend/tests/integration/test_campaigns.py,
docs/homologacao_etapa2.md.

8. CONTRATOS DE API: nenhum novo.

9. REGRAS DE DOMÍNIO — casos determinísticos obrigatórios:
   caso                 | como produzir                             | resultado esperado
   envio aceito         | final comum                               | sent com wamid
   falha definitiva     | final 0000                                | failed, 131026, contato suprimido
   adiado               | final 1111                                | deferred, com next_attempt_at ≥ 24 h
   retry                | final 2222                                | sent na 2ª tentativa
   template             | final 3333 (no máx. 2 na campanha)        | failed 132000 sem pausar
   desconhecido         | final 4444                                | unknown, nunca reenviado
   opt-in ausente       | opt_in vazio em número novo               | skipped NO_OPT_IN
   não autorizado       | opt_in = não                              | skipped NO_OPT_IN
   telefone inválido    | número curto                              | skipped INVALID_PHONE
   supressão no upload  | número suprimido em /contatos             | skipped SUPPRESSED
   supressão pré-envio  | suprimir depois de validar                | suppressed sem POST ao provedor
   cancelamento         | campanha descartável com fila             | queued/deferred viram cancelled
Atenção: 3 erros de template seguidos pausam a campanha. Um deferred mantém a campanha "running" até a nova tentativa:
na campanha de 300 o resultado esperado é "Aguardando próxima tentativa"; use uma campanha pequena, sem final 1111, para
provar "Concluída com falhas".

10. SEGURANÇA: só provedor mock (o spec aborta se /health disser outra coisa); números fictícios, jamais de terceiros;
banco descartável; nada de segredos no relatório.

11. CASOS DE BORDA: limite de 24 h (usar MESSAGING_LIMIT_24H=1000 no ambiente, senão o envio para em 250); FREQUENCY_CAP de
7 dias (banco recriado a cada execução); janela (definir SEND_WINDOW_* e dias do ambiente); ritmo (SEND_RATE_PER_SECOND=10
para o teste durar menos de 1 minuto); pausa acontecendo durante o lote (a contagem pode subir pouco e depois estabiliza);
polling de 5 s (usar VITE_POLL_INTERVAL_MS=1000 no ambiente).

12. TESTES UNITÁRIOS: gerador de CSV (300 distintos, sufixos corretos).

13. TESTES DE INTEGRAÇÃO: matriz de papéis da seção 5a; cancelar com queued e deferred; retomar depois de pausa.

14. TESTES E2E: cenário completo da seção 5, com asserts em contadores, estado operacional, aba Destinatários, aba Falhas,
exportação CSV e alerta de pausa com motivo. Não usar sleep fixo: aguardar condições da tela.

15. VALIDAÇÃO MANUAL: repetir o roteiro uma vez, à mão, contra o mesmo ambiente; registrar capturas em homologação.

16. CRITÉRIOS DE ACEITE:
- Spec verde duas vezes seguidas, com banco recriado.
- Todos os casos da seção 9 comprovados.
- Zero chamadas duplicadas ao provedor por destinatário.
- Nenhum passo exige o Swagger.
- pytest, ruff, mypy, vitest, typecheck, oxlint e build verdes.
- Relatório com evidências publicado em docs/.

17. RESTRIÇÕES: não antecipe B09–B12. Não altere regras de idempotência. Não use provedor real. Se aparecer defeito,
registre, corrija em tarefa pequena aprovada pelo usuário e repita a homologação. Sem commit ou push.

18. RELATÓRIO FINAL: tabela de cenários com resultado, defeitos encontrados, comandos e tempos reais.

19. CONDIÇÃO PARA AVANÇAR: critérios atendidos e aprovados. Checkpoint D alcançado. Próxima tarefa: B09.
````


## 9. Etapa 3 — Backend: webhook, funil e inbox (B09–B12)

### B09 — Receptor de webhook (Meta · 360dialog · mock)

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

Objetivo: receber todos os eventos com segurança, gravar bruto e responder rápido. Conceitos: o webhook é um log imutável: grava primeiro, processa depois; o mesmo evento pode chegar mais de uma vez (hash do corpo); a autenticação depende do provedor.

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1)

````text
TAREFA B09 — Webhook. Leia CLAUDE.md (regra 5), D3 e o Apêndice 13.2.

1) app/api/routes/webhooks.py:
    - GET /webhooks/whatsapp (verificação da Meta): se hub.mode == "subscribe" e hub.verify_token ==
META_WEBHOOK_VERIFY_TOKEN → responde hub.challenge em text/plain; senão 403.
    - POST /webhooks/whatsapp: lê o corpo BRUTO (bytes) antes de qualquer parse; rejeita >
WEBHOOK_MAX_BODY_BYTES (413).
      Autenticação conforme WA_PROVIDER:
         meta → header X-Hub-Signature-256 = "sha256=" + HMAC_SHA256(META_APP_SECRET, corpo);
compare_digest; inválido → 401.
         d360 → se WEBHOOK_BASIC_USER/PASS definidos, exige Authorization Basic correspondente
(compare_digest); senão aceita e loga warning (sandbox).
         mock → header X-Mock-Token == WEBHOOK_BASIC_PASS.
      Grava em webhook_events (body_sha256, provider, headers sem Authorization/assinatura, payload JSON)
com INSERT ... ON CONFLICT (body_sha256) DO NOTHING; atualiza system_status["last_webhook_at"]; responde
200 {"ok": true}.
      NENHUMA regra de negócio aqui. Meta de latência: < 100 ms.
2) scripts/register_webhook.py (make register-webhook):
    - d360: provider.set_webhook(WEBHOOK_PUBLIC_URL + "/webhooks/whatsapp", WEBHOOK_BASIC_USER,
WEBHOOK_BASIC_PASS) e mostra a resposta.
    - meta: chama subscribe_app_to_waba() e imprime o passo a passo do App Dashboard (Callback URL =
WEBHOOK_PUBLIC_URL/webhooks/whatsapp; Verify token = META_WEBHOOK_VERIFY_TOKEN; assinar o campo
"messages" e também "message_template_status_update").
    - mock: informa que não precisa.
3) Fixtures em tests/fixtures/webhooks/ (formato Meta, Apêndice 13.2): status_sent.json,
status_delivered.json, status_read.json, status_failed_131049.json, status_failed_131026.json,
inbound_text.json, inbound_text_optout.json, inbound_button_reply.json, inbound_reply_with_context.json,
template_status_update.json, smb_message_echo.json.
4) Testes: challenge ok/403; assinatura válida/inválida; basic auth; mock token; idempotência (mesmo
corpo 2× → 1 linha); corpo grande → 413; tempo de resposta medido < 100 ms (média em 50 requisições
locais).
````

**Texto original: validação**

````text
Como validar (você), número de teste da Meta:

   make api && make ngrok                    # em terminais separados
   make register-webhook                     # imprime o passo a passo do App Dashboard
   # No App Dashboard: WhatsApp → Configuration → Callback URL + Verify token → Verificar e salvar → assinar
   "messages"
   # Responda do seu celular ao número de teste → confira em make db-psql: SELECT count(*) FROM
   webhook_events;
````

**Prompt v1.2 — B09**

````text
TAREFA B09 — Receptor de webhook. Leia CLAUDE.md (regra 5), D3 e, em docs/PROMPTS_CLAUDE_CODE_v1.2.md, a seção "B09",
cujo prompt original é parte obrigatória desta tarefa, e o Apêndice 13.2.

1. IDENTIFICADOR: B09.
2. OBJETIVO DE NEGÓCIO: nenhum evento do WhatsApp se perde; cada status e resposta fica guardado antes de qualquer
processamento (RF-07, RNF-01, P4 do PRD).
3. ESTADO ATUAL: não iniciado. Tabela webhook_events existe (B02). app/webhooks/ e tests/fixtures/webhooks/ estão vazios.
Não há rota de webhook.
4. PRÉ-REQUISITOS: Checkpoint D (E2-VAL aprovado).
5. ESCOPO EXATO: itens 1 a 4 do prompt original: GET e POST /webhooks/whatsapp, scripts/register_webhook.py, fixtures e testes.
6. JÁ EXISTE E DEVE SER REUTILIZADO: Settings (META_*, WEBHOOK_*), modelo WebhookEvent, chave system_status, providers
set_webhook e subscribe_app_to_waba, AppError, mascaramento de logging.
7. ARQUIVOS PROVÁVEIS: app/api/routes/webhooks.py, app/api/router.py, scripts/register_webhook.py, Makefile,
tests/fixtures/webhooks/*.json, tests/integration/test_webhooks.py.
8. CONTRATOS DE API: GET /webhooks/whatsapp (hub.*; 200 text/plain ou 403). POST /webhooks/whatsapp → 200 {"ok": true},
401 auth inválida, 413 corpo grande. Caminho sem {token} (D3 prevalece sobre o PRD).
9. REGRAS DE DOMÍNIO: gravar bruto e responder; nenhuma regra de negócio no request; idempotência por body_sha256.
10. SEGURANÇA: ler bytes brutos antes do parse; compare_digest; headers sem Authorization e assinatura; d360 sem Basic só
com warning em sandbox; não logar payload com telefone completo.
11. CASOS DE BORDA: corpo vazio; JSON inválido com assinatura válida (gravar ou rejeitar: decidir e testar); mesmo corpo
com headers diferentes; corpo no limite exato; banco indisponível (não responder 200 falso).
12. TESTES UNITÁRIOS: cálculo de assinatura; remoção de headers sensíveis.
13. TESTES DE INTEGRAÇÃO: os do item 4 do prompt original, incluindo < 100 ms em média em 50 requisições.
14. TESTES E2E: nenhum; o ponta a ponta do webhook entra no B10.
15. VALIDAÇÃO MANUAL: quadro "Como validar" do prompt original, com número de teste da Meta.
16. CRITÉRIOS DE ACEITE: desafio da Meta responde; assinatura inválida é recusada; evento repetido gera 1 linha;
latência < 100 ms; pytest, ruff e mypy verdes.
17. RESTRIÇÕES: não processe eventos (B10). Não mude providers além do necessário. Sem commit ou push.
18. RELATÓRIO FINAL: arquivos, comandos com resultado real, latência medida, pendências.
19. CONDIÇÃO PARA AVANÇAR: critérios aceitos pelo usuário. Próxima tarefa: B10.
````


### B10 — Processador de eventos (status, respostas, opt-out, atribuição)

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

<div class="evidence"><strong>Revisão obrigatória antes de habilitar o consumo de <code>button_outcomes</code>, registrada no fechamento do F03.4:</strong> a troca de arquivo que muda o conjunto de botões descarta as escolhas de desfecho, e um Opt-out manual em botão customizado pode se perder. Decidir como isso se resolve antes de o B10 passar a usar esse campo. Vale a regra do CLAUDE.md: <code>button_outcomes</code> define o desfecho do funil, nunca decide se o contato sai.</div>

<div class="evidence"><strong>Obrigatória nesta tarefa, registrada no fechamento da F03.4-B1:</strong> reconciliar corretamente os timestamps de <code>unknown</code>. A linha confirmada grava <code>sent_at</code> e <code>last_marketing_sent_at</code>, para que o limite de 24 h e o frequency cap (D31) sigam corretos.</div>

Objetivo: transformar eventos brutos em estado de negócio: status das mensagens, custo real, respostas atribuídas à campanha, desfechos por botão e opt-out. Conceitos: status é monotônico (não regride); eventos chegam fora de ordem e duplicados; a atribuição segue uma hierarquia de evidências (contexto > payload do botão > último envio).

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1)

````text
TAREFA B10 — Processador de eventos no worker (substitui o placeholder event_loop do B08). Use o modo de
planejamento. Leia CLAUDE.md (regras 6 e números BR) e o Apêndice 13.2.

1) app/webhooks/parser.py: parse(payload) → lista de eventos tipados:
    StatusEvent(wamid, status, timestamp, recipient_wa_id, callback_data, pricing{billable, category},
errors[{code,title,message,details}]),
    InboundMessageEvent(wamid, from_wa_id, profile_name, timestamp, type, text, button_payload,
button_text, interactive_reply_id, context_wamid, raw),
    TemplateStatusEvent(name, language, event, reason), EchoEvent(...), UnknownEvent(field).
    Percorre entry[].changes[] por "field": messages (statuses[], messages[], contacts[], errors[]),
message_template_status_update, smb_message_echoes.

2) app/webhooks/processor.py, laço no worker:
    SELECT ... FROM webhook_events WHERE processed_at IS NULL ORDER BY received_at LIMIT 50 FOR UPDATE
SKIP LOCKED;
    cada evento numa transação; sucesso → processed_at; exceção → attempts+1 e error (para de tentar após
5; aparece em system_status["alerts"]).

3) handle_status:
    - Acha o recipient por wamid; se não achar e callback_data começar com "r:", acha por id e preenche o
wamid (reconciliação de 'unknown').
    - Ranking: sent=1, delivered=2, read=3. Só avança. read sem delivered antes → preenche delivered_at =
read_at. Timestamps vindos do evento (unix → UTC).
    - failed: só se o rank atual < delivered; aplica o ErrorKind (Apêndice 13.1): 131049 → deferred +24h
se deferred_count = 0 (senão failed); 131026/131050 → failed + supressão; demais → failed com o código.
    - pricing: billable, pricing_category e cost_usd = pricing.price_for(...) (sobretaxa só se
endpoint_used = "messages" e provider = d360 e MARKETING).
    - Atualiza também messages.status pelo wamid.

4) handle_inbound:
    - Contato: find_contact_by_wa(from_wa_id) (variantes BR); se não existir, cria (opt_in unknown, origem
inbound); atualiza wa_id e last_inbound_at.
    - Conversa: upsert (last_inbound_at = agora do evento, window_expires_at = +24h, unread_count+1,
last_message_at).
    - Mensagem: insere messages(in, origin api) com dedupe por wamid.
    - Atribuição, em ordem: (a) context_wamid → recipient por wamid; (b) button_payload no formato
"r{id}|b{index}" → recipient por id; (c) último recipient do contato com sent_at nos últimos
ATTRIBUTION_WINDOW_DAYS. Se achar: replied_at (se vazio) e messages.campaign_recipient_id.
    - Desfechos: botão → button_outcomes da campanha pelo índice (sem mapeamento → heurística pelo texto:
parar/sair → opt_out; não/agora não → rejection; foto → photos; senão interest). Cria
outcome(source=button) e recipient.outcome (opt_out > rejection > interest; um desfecho manual posterior
prevalece).
    - Opt-out por texto: mensagem cujo texto normalizado (sem acento, maiúsculo, sem pontuação) seja
exatamente uma das OPT_OUT_KEYWORDS → opt_out global (B06) + outcome opt_out + resposta automática de
confirmação via send_text ("Pronto, você não vai mais receber nossas promoções. Se mudar de ideia, é só
mandar VOLTAR.") — essa resposta é service message dentro da janela.
    - Palavra VOLTAR de um contato opted_out → opt_in de novo (source keyword) + remove a supressão +

audit.

5) handle_template_status: atualiza status/rejected_reason do template; se PAUSED ou DISABLED → alerta em
system_status e pausa campanhas running que usam o template.
6) handle_echo (Fase 2 pronta): grava messages(out, origin app_echo) na conversa do contato, sem efeito
no funil.

7) Testes com as fixtures do B09:
    - Sequência sent → delivered → read; e fora de ordem read → delivered → sent (final = read com
delivered_at preenchido).
    - Mesmo evento 2× → sem efeito duplicado.
    - Reconciliação de 'unknown' por callback_data.
    - 131049 → deferred; 2º 131049 → failed. 131026 → supressão.
    - Resposta com contexto, com botão e sem nada (janela de atribuição).
    - wa_id sem o 9º dígito casa com contato cadastrado com 9.
    - Opt-out por botão e por "sair", e retorno com "VOLTAR".
    - Teste ponta a ponta com MockProvider + emissor ligado: campanha de 100 → os status e respostas
simuladas aparecem no banco.
````

**Texto original: validação**

````text
Como validar (você): ligue MOCK_EMIT_WEBHOOKS=true no .env , reinicie API e worker, dispare 100 em mock e
veja delivered/read/respostas chegando. Com meta , responda e clique nos botões no seu celular e confira
replied_at e outcome no banco.
````

**Complemento (`ae4d284`, 30/10/2026): opt-out por botão.** Justificativa: garantir que um mapeamento errado nunca impeça o descadastramento. Entra no item 4 do prompt original.

````text
    - Opt-out por botão: antes de ler button_outcomes, se o texto do botão indicar descadastramento (mesmas
palavras do opt-out: parar, sair, stop, cancelar, descadastrar), aplique o opt_out global (B06). A
supressão independe da classificação comercial: vale mesmo que button_outcomes marque esse índice como
rejection/interest ou que o índice mude de sentido entre templates da mesma campanha. button_outcomes
decide só o desfecho do funil (ver frontend/src/pages/campaigns/new/suggestions.ts, isOptOutButton).
````

**Prompt v1.2 — B10**

````text
TAREFA B10 — Processador de eventos. Use o modo de planejamento. Leia CLAUDE.md (regras 4 e 6, números BR, opt-out) e, em
docs/PROMPTS_CLAUDE_CODE_v1.2.md, a seção "B10", cujo prompt e complemento são parte obrigatória, e o Apêndice 13.2.

1. IDENTIFICADOR: B10.
2. OBJETIVO DE NEGÓCIO: transformar eventos em estado de negócio: entrega, custo real, respostas atribuídas, desfechos e
opt-out, que é obrigação legal e da Meta (RF-08, RF-12, US-08).
3. ESTADO ATUAL: não iniciado. event_loop é placeholder em app/workers/run.py. unknown aguarda esta tarefa para ser
reconciliado. isOptOutButton existe só no frontend (F03.1).
4. PRÉ-REQUISITOS: B09 concluído.
5. ESCOPO EXATO: itens 1 a 7 do prompt original, incluindo o complemento de opt-out por botão.
6. JÁ EXISTE E DEVE SER REUTILIZADO: providers/errors.py (ErrorKind), services/contacts.py (opt_out, find_contact_by_wa),
services/phone.py, pricing.price_for, fixtures do B09, MockProvider com emissor, callback_data "r:<id>" e payload
"r<id>|b<index>" do sender.
7. ARQUIVOS PROVÁVEIS: app/webhooks/{parser,processor}.py, app/workers/run.py, app/services/attribution.py,
tests/unit/test_webhook_parser.py, tests/integration/test_event_processor.py.
8. CONTRATOS DE API: sem rota nova. Formatos do Apêndice 13.2.
9. REGRAS DE DOMÍNIO:
- Status só avança (sent < delivered < read); evento repetido não duplica; read sem delivered preenche delivered_at.
- unknown é reconciliado por biz_opaque_callback_data; NUNCA reenviado.
- Opt-out por botão antes de ler button_outcomes: a supressão não depende da classificação comercial.
- Mesma lista de palavras do opt-out por texto (OPT_OUT_KEYWORDS); a heurística deve bater com isOptOutButton.
- Marketing fallback não entra aqui.
10. SEGURANÇA: payload bruto é PII: não logar; resposta automática de opt-out só na janela; audit em opt-in via VOLTAR.
11. CASOS DE BORDA:
- PERGUNTE ANTES DE IMPLEMENTAR: 131049 chegando por webhook em linha 'sent' de campanha já 'completed'. O worker só
  reivindica linhas de campanhas 'running' e a máquina de estados não tem completed → running, então a linha ficaria
  deferred para sempre. Defina com o usuário: falha definitiva, ou outra saída, sem violar "reagendar uma única vez".
- failed depois de delivered é ignorado; eventos fora de ordem; contato desconhecido; botão com índice inexistente;
  índice com sentidos diferentes entre templates; wa_id sem o 9º dígito; evento com erro após 5 tentativas.
12. TESTES UNITÁRIOS: parser para cada fixture; normalização de texto do opt-out; heurística de botões.
13. TESTES DE INTEGRAÇÃO: lista do item 7 do prompt original, mais: botão "Parar promoções" marcado como rejection ainda
suprime; "Cancelar recebimento" suprime; unknown reconciliado aparece como aceito.
14. TESTES E2E: campanha de 100 com MockProvider e emissor ligado.
15. VALIDAÇÃO MANUAL: quadro "Como validar" do prompt original.
16. CRITÉRIOS DE ACEITE: reprocessar o mesmo evento 3× não altera o resultado (PRD 1B); opt-out por botão e por palavra
imediato e global; reconciliação de unknown comprovada; pytest, ruff e mypy verdes.
17. RESTRIÇÕES: sem funil (B11), sem inbox (B12), sem IA. Sem commit ou push.
18. RELATÓRIO FINAL: arquivos, comandos com resultado real, decisão do caso de borda, pendências.
19. CONDIÇÃO PARA AVANÇAR: critérios aceitos pelo usuário. Próxima tarefa: B11.
````


### B11 — Funil corrigido e relatórios

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

Objetivo: as métricas da seção 9 do PRD, com as correções da reunião, mais o custo real. Conceitos: o denominador é "entregues"; "lida" é indicativo; custo por etapa responde "quanto custa um interessado".

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1)

````text
TAREFA B11 — Funil. Leia CLAUDE.md (seção Funil).

1) app/services/funnel.py: compute_funnel(campaign_id | período) → {
    sent, delivered, delivery_rate (delivered/sent),
    read_min (read OU replied) e read_min_rate (/delivered), com flag indicative=true,
    replied, reply_rate (/delivered),
    interest, interest_rate (/delivered), interest_over_replies (/replied),
    rejection, rejection_rate, photos, opt_out, sales, sales_value_brl, sales_rate (/delivered) e
sales_over_interest,
    failures_by_code [{code, title_pt, kind, count, recommended_action_pt}],
    cost: {estimated_usd, actual_usd (soma cost_usd), actual_brl, per_delivered, per_reply, per_interest,
per_sale (None se 0)} }
    Desfecho por recipient = o mais "forte": sale > opt_out > interest > photos > rejection > other
(manual prevalece sobre botão).
2) Rotas app/api/routes/reports.py: GET /reports/campaigns/{id}/funnel, GET
/reports/campaigns/{id}/failures, GET /reports/campaigns/{id}/export.csv (um recipient por linha:
telefone mascarado, nome, status, horários, outcome, custo), GET /reports/overview?from=&to= (agregado do
período e por campanha).
3) Textos em português dos códigos de erro em app/services/error_texts.py (Apêndice 13.1).

4) Teste obrigatório "cenário Bodytech": monte 87 recipients enviados, 69 entregues, 20 lidos, 13 com
resposta, 9 interest, 4 rejection, 0 sale e verifique: delivery_rate 79,3%; read_min_rate 29,0%;
reply_rate 18,8%; interest_rate 13,0%; interest_over_replies 69,2%; rejection_rate 5,8%; per_interest
calculado.
````

**Texto original: validação**

````text
Como validar (você): GET /reports/campaigns/{id}/funnel de uma campanha mock deve bater com as taxas
configuradas em MOCK_* (com variação estatística).
````

**Prompt v1.2 — B11**

````text
TAREFA B11 — Funil e relatórios. Leia CLAUDE.md (seção Funil) e, em docs/PROMPTS_CLAUDE_CODE_v1.2.md, a seção "B11", cujo
prompt original é parte obrigatória.

1. IDENTIFICADOR: B11.
2. OBJETIVO DE NEGÓCIO: responder "quanto custa um interessado" com o funil corrigido (RF-09, US-05, PRD seção 9).
3. ESTADO ATUAL: não iniciado. O F04 já criou app/services/error_texts.py, csv_export.py e GET /campaigns/{id}/failures.
4. PRÉ-REQUISITOS: B10 concluído.
5. ESCOPO EXATO: itens 1, 2 e 4 do prompt original. O item 3 já existe: complete a tabela só se faltar código.
6. JÁ EXISTE E DEVE SER REUTILIZADO: error_text(), render_csv(), mask_phone(), agrupamento de falhas de list_failures,
pricing, cost_usd dos recipients. NÃO crie outra tabela de textos.
7. ARQUIVOS PROVÁVEIS: app/services/funnel.py, app/api/routes/reports.py, app/api/router.py, tests/integration/test_funnel.py.
8. CONTRATOS DE API: GET /reports/campaigns/{id}/funnel, /failures, /export.csv, GET /reports/overview?from=&to=.
/reports/.../failures delega ao mesmo serviço de /campaigns/{id}/failures, que continua existindo.
9. REGRAS DE DOMÍNIO: entregues é o denominador; só entregues se compara com enviadas; leitura mínima é indicativa; desfecho
mais forte: sale > opt_out > interest > photos > rejection > other; manual prevalece; custo real = soma de cost_usd.
10. SEGURANÇA: export com telefone mascarado e passando por render_csv (CSV Injection); operador só lê.
11. CASOS DE BORDA: zero entregues (taxa None, sem dividir por zero); custo por etapa com zero; período sem campanha;
evento tardio; campanha cancelada; período em America/Sao_Paulo.
12. TESTES UNITÁRIOS: fórmulas e desfecho mais forte.
13. TESTES DE INTEGRAÇÃO: cenário Bodytech do prompt original; export neutraliza fórmula.
14. TESTES E2E: nenhum.
15. VALIDAÇÃO MANUAL: quadro "Como validar" do prompt original.
16. CRITÉRIOS DE ACEITE: Bodytech reproduzido (79,3%, 29,0%, 18,8%, 13,0%, 69,2%, 5,8%); export seguro; pytest, ruff e mypy verdes.
17. RESTRIÇÕES: sem tela (F05). Exportação em PDF do RF-09 é decisão pendente (requisito órfão): não implemente sem aprovação.
Sem commit ou push.
18. RELATÓRIO FINAL: arquivos, comandos com resultado real, pendências.
19. CONDIÇÃO PARA AVANÇAR: critérios aceitos pelo usuário. Próxima tarefa: B12.
````


### B12 — Inbox (conversas, janela de 24h, desfechos manuais) e status do sistema

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

Objetivo: ler as respostas, responder dentro da janela e marcar desfechos; expor a saúde do sistema para a UI. Conceitos: texto livre só com janela aberta (fora dela a API devolve 131047); marcação manual é a fonte de verdade de "venda" na Fase 1.

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1)

````text
TAREFA B12 — Inbox e status. Leia CLAUDE.md.

1) Rotas app/api/routes/conversations.py (operator+):
    - GET /conversations?campaign_id=&unread=&outcome=&window_open=&q=&page= → contato (telefone
mascarado, nome), última mensagem, window_open, window_expires_at, unread_count, último
recipient/campanha atribuído e outcome.
    - GET /conversations/{id}/messages (ordem cronológica; mensagens out de template mostram o texto
renderizado).
    - POST /conversations/{id}/reply {text} → se agora ≥ window_expires_at: 409 "A janela de 24h está
fechada. Para falar com este cliente, use um template." Senão provider.send_text e grava messages(out).
Trate 131047 do provedor com a mesma mensagem.
    - POST /conversations/{id}/read → unread_count = 0.
    - POST /conversations/{id}/outcomes {type, value_brl?, note?} (source manual, created_by) e DELETE
/outcomes/{id}; atualiza recipient.outcome atribuído.
2) Rota app/api/routes/system.py: GET /system/status → {provider, is_sandbox, worker: {last_heartbeat,
alive (< 60 s)}, webhook: {last_received_at, stale (> 15 min com campanha running)}, queue: {queued,
sending, deferred, unknown}, messaging_limit: {limit, used_last_24h, available}, alerts: [...]}. POST
/system/alerts/{key}/ack (admin).
3) Testes: reply com janela aberta/fechada; 131047; outcome manual sobrescrevendo o de botão; status do
sistema com worker parado.
````

**Texto original: validação**

````text
Como validar (você): responda pelo celular ao número de teste, abra GET /conversations e responda pela API
dentro da janela. Fim da Etapa 3.
````

**Prompt v1.2 — B12**

````text
TAREFA B12 — Inbox e status do sistema. Leia CLAUDE.md e, em docs/PROMPTS_CLAUDE_CODE_v1.2.md, a seção "B12", cujo prompt
original é parte obrigatória.

1. IDENTIFICADOR: B12.
2. OBJETIVO DE NEGÓCIO: ler respostas, responder na janela de 24 h, marcar desfechos e expor a saúde do sistema (RF-10, US-06).
3. ESTADO ATUAL: não iniciado. Tabelas conversations, messages, outcomes e system_status existem; heartbeat é gravado pelo worker.
4. PRÉ-REQUISITOS: B11 concluído.
5. ESCOPO EXATO: itens 1 a 3 do prompt original.
6. JÁ EXISTE E DEVE SER REUTILIZADO: provider.send_text, mask_phone, app/workers/status.py, messaging_limit, require_roles.
7. ARQUIVOS PROVÁVEIS: app/api/routes/{conversations,system}.py, app/schemas/, tests/integration/test_conversations.py, test_system.py.
8. CONTRATOS DE API: rotas do prompt original. 409 com texto em português para janela fechada.
9. REGRAS DE DOMÍNIO: texto livre só com janela aberta; 131047 tem o mesmo tratamento; desfecho manual prevalece;
worker vivo se heartbeat < 60 s; webhook parado se > 15 min com campanha running.
10. SEGURANÇA: operator+ no inbox; admin no ack; POST de reply passa por app/providers; telefone mascarado nas listas.
11. CASOS DE BORDA: janela expira durante a digitação; contato com opt-out; reply duplicado; desfecho sem recipient; DELETE
de desfecho que recalcula recipient.outcome; sem heartbeat ainda.
12. TESTES UNITÁRIOS: cálculo de janela; cálculo de alive e stale.
13. TESTES DE INTEGRAÇÃO: lista do item 3 do prompt original, mais papéis.
14. TESTES E2E: nenhum.
15. VALIDAÇÃO MANUAL: quadro "Como validar" do prompt original.
16. CRITÉRIOS DE ACEITE: janela fechada bloqueia; outcome manual sobrescreve; /system/status reflete worker parado; pytest, ruff e mypy verdes.
17. RESTRIÇÕES: sem tela (F05/F06). Sem commit ou push.
18. RELATÓRIO FINAL: arquivos, comandos com resultado real, pendências.
19. CONDIÇÃO PARA AVANÇAR: critérios aceitos. Checkpoint E alcançado. Próxima tarefa: F05.
````


## 10. Etapa 4 — Frontend: funil ao vivo, inbox e saúde (F05–F06)

### F05 — Funil ao vivo e Inbox

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1)

````text
TAREFA F05 — Funil na campanha e Inbox. Leia CLAUDE.md.

1) /campanhas/{id}, aba "Funil" (substitui o placeholder):
    - Barras horizontais (Recharts) do funil corrigido: Enviadas → Entregues → Responderam → Interesse →
Vendas, com o valor absoluto e a taxa SOBRE ENTREGUES; "Entregues" mostra a taxa sobre enviadas.
    - "Leitura mínima" separada, com tooltip: "Indicativo: quem desativou a confirmação de leitura não
aparece como lida."
    - Cards de custo: estimado x real (USD e BRL), custo por entregue, por resposta, por interessado e por
venda.
    - Falhas por código com texto em português e ação recomendada.
    - Botão exportar CSV (B11).
    - Polling enquanto a campanha estiver running ou houver eventos nas últimas 2 h.
2) /inbox (operator+): layout de 2 colunas (lista de conversas | conversa).
    - Lista: filtros (campanha, não lidas, desfecho, janela aberta), busca, badge de não lidas, ícone de
janela aberta com tempo restante.
    - Conversa: balões in/out (<WhatsAppBubble> para templates), horários, campanha atribuída; contador da
janela de 24h ("fecha em 3h12"); caixa de resposta desabilitada com explicação quando a janela estiver
fechada; botões de desfecho em 1 clique (Interesse, Rejeição, Fotos, Venda com campo de valor R$, Opt-out
com confirmação) e histórico de desfechos.
    - Abrir a conversa chama /read. Polling da conversa aberta a cada 5 s.
3) Testes: cálculo/rotulagem das taxas no componente do funil; contador da janela; botões de desfecho.
````

**Prompt v1.2 — F05**

````text
TAREFA F05 — Funil e Inbox. Leia CLAUDE.md e, em docs/PROMPTS_CLAUDE_CODE_v1.2.md, a seção "F05", cujo prompt original é
parte obrigatória.

1. IDENTIFICADOR: F05.
2. OBJETIVO DE NEGÓCIO: ver o funil corrigido ao vivo e atender clientes sem sair do sistema (US-05, US-06, RF-09, RF-10).
3. ESTADO ATUAL: a aba Funil é placeholder; /inbox é placeholder e o item de menu está desabilitado.
4. PRÉ-REQUISITOS: B11 e B12 concluídos.
5. ESCOPO EXATO: itens 1 a 3 do prompt original.
6. JÁ EXISTE E DEVE SER REUTILIZADO: Tabs do detalhe, FailuresTab, downloadBlob, WhatsAppBubble, recharts, polling de
useLiveCampaign, Pagination, ListStates, env.pollIntervalMs.
7. ARQUIVOS PROVÁVEIS: pages/campaigns/FunnelTab.tsx, api/reports.ts, pages/inbox/*, api/conversations.ts, app/navigation.
8. CONTRATOS DE API: rotas /reports (B11) e /conversations (B12), com schema.d.ts regenerado.
9. REGRAS DE DOMÍNIO: taxas sobre entregues; entregues sobre enviadas; leitura mínima fora da cadeia; indicadores do F04.1
passam a separar aceitas de entregues reais; US-05 exige atualização em até 10 s após o webhook.
10. SEGURANÇA: papéis; telefone mascarado; opt-out manual com confirmação; texto do cliente renderizado sem HTML.
11. CASOS DE BORDA: zero entregues; janela fechando com a caixa aberta; conversa sem campanha; polling sem piscar a lista.
12. TESTES UNITÁRIOS: cálculo e rotulagem das taxas; contador da janela.
13. TESTES DE INTEGRAÇÃO: botões de desfecho; resposta bloqueada com janela fechada; abrir conversa chama /read.
14. TESTES E2E: fica no smoke do F06.
15. VALIDAÇÃO MANUAL: campanha mock com MOCK_EMIT_WEBHOOKS=true; funil confere com GET /reports.
16. CRITÉRIOS DE ACEITE: placeholder substituído; Bodytech mostra as taxas oficiais; inbox completa em 1 clique; vitest,
typecheck, oxlint e build verdes.
17. RESTRIÇÕES: sem configurações (F06) nem IA. Sem commit ou push.
18. RELATÓRIO FINAL: arquivos, comandos com resultado real, pendências.
19. CONDIÇÃO PARA AVANÇAR: critérios aceitos. Próxima tarefa: F06.
````


### F06 — Configurações, saúde do sistema e acabamento

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1)

````text
TAREFA F06 — /configuracoes e acabamento. Leia CLAUDE.md.

1) /configuracoes (admin):
    - Card "Provedor": provedor ativo, sandbox ou produção, número remetente, resultado do health_check do
provedor.
    - Card "Saúde": worker (vivo/parado, último heartbeat), webhook (último evento, alerta se parado),
fila (contadores), limite de 24h (usado/disponível com barra).
    - Lista de alertas com "reconhecer".
    - Card "Usuários": listar, criar, ativar/desativar, mudar papel.
2) Banner global no topo quando houver alerta ativo ou o worker estiver parado.
3) Acabamento: títulos de página, favicon, estados vazios com orientação ("Sincronize os templates antes
de criar campanha"), acessibilidade (labels, foco, contraste), responsivo no mínimo para o Inbox no
celular.
4) Playwright (smoke, contra a API em mock): login → nova campanha com o CSV de exemplo → disparo → ver
progresso → abrir o funil → abrir o inbox.
````

**Texto original: validação**

````text
Como validar (você): pare o worker e veja o banner aparecer em até 60 s; religue e veja sumir. Fim da Etapa
4: MVP completo em sandbox.
````

**Prompt v1.2 — F06**

````text
TAREFA F06 — Configurações, saúde e acabamento. Leia CLAUDE.md e, em docs/PROMPTS_CLAUDE_CODE_v1.2.md, a seção "F06", cujo
prompt original é parte obrigatória.

1. IDENTIFICADOR: F06.
2. OBJETIVO DE NEGÓCIO: o administrador percebe problemas sem olhar logs (RNF-06) e o MVP fica completo em sandbox.
3. ESTADO ATUAL: /configuracoes é placeholder; alertas são gravados em system_status, sem tela. Rotas /users existem desde o B03.
4. PRÉ-REQUISITOS: F05 e B12 concluídos.
5. ESCOPO EXATO: itens 1 a 4 do prompt original. Acrescentar ao detalhe da campanha o motivo de espera por janela fechada ou
limite de 24 h, limitação registrada no F04.1, se /system/status já trouxer o dado.
6. JÁ EXISTE E DEVE SER REUTILIZADO: RequireRole, /health, /system/status, Alert, Progress, playwright.config e specs do F03.5/E2-VAL.
7. ARQUIVOS PROVÁVEIS: pages/settings/*, api/system.ts, api/users.ts, layout (banner), e2e/smoke.spec.ts.
8. CONTRATOS DE API: GET /system/status, POST /system/alerts/{key}/ack, /users.
9. REGRAS DE DOMÍNIO: alerta de worker parado em até 60 s; alerta de webhook parado > 15 min.
10. SEGURANÇA: só admin em /configuracoes; não exibir chaves; não permitir que o admin se desative sozinho sem aviso.
11. CASOS DE BORDA: API fora do ar; alerta reconhecido volta se persistir; inbox no celular; muitos alertas.
12. TESTES UNITÁRIOS: regras de exibição do banner.
13. TESTES DE INTEGRAÇÃO: cards, reconhecer alerta, gestão de usuários por papel.
14. TESTES E2E: smoke do prompt original, reaproveitando o ambiente do F03.5.
15. VALIDAÇÃO MANUAL: quadro "Como validar" do prompt original.
16. CRITÉRIOS DE ACEITE: banner aparece em até 60 s e some ao religar; acessibilidade básica; smoke verde; vitest, typecheck, oxlint e build verdes.
17. RESTRIÇÕES: sem novas telas fora do prompt. Sem commit ou push.
18. RELATÓRIO FINAL: arquivos, comandos com resultado real, pendências.
19. CONDIÇÃO PARA AVANÇAR: critérios aceitos. Checkpoint F alcançado. Próxima tarefa: Q01.
````


## 11. Etapa 5 — Qualidade, operação e go-live (Q01–Q03)

### Q01 — Teste ponta a ponta em sandbox

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1)

````text
TAREFA Q01 — E2E. Leia CLAUDE.md.

1) scripts/e2e_mock.py (make e2e-mock): com WA_PROVIDER=mock e API + worker rodando, via HTTP: login →
sincroniza templates → cria campanha → sobe CSV gerado com faker (500 linhas, ~10% inválidas, finais
0000/1111/2222 espalhados) → estimate → start → espera concluir (timeout 10 min) → valida: zero
duplicatas (adicione em /system/status, só quando WA_PROVIDER=mock, o contador de chamadas do
MockProvider por recipient), funil coerente com as taxas MOCK_* (tolerância ±5 p.p.), supressões criadas,
deferred reagendados, nenhum recipient preso em sending. Gera relatório markdown em
backend/var/e2e_report.md.
2) docs/roteiro_teste_meta.md: roteiro manual com o número de teste da Meta (até 5 destinatários):
hello_world, resposta de texto, opt-out "SAIR" e retorno "VOLTAR", reply dentro da janela pelo Inbox,
verificação dos webhooks e do funil. Inclua o que observar em cada passo.
3) Rode o Playwright do F06 no CI local (make e2e-ui).
````

**Prompt v1.2 — Q01**

````text
TAREFA Q01 — Teste ponta a ponta em sandbox. Leia CLAUDE.md e, em docs/PROMPTS_CLAUDE_CODE_v1.2.md, a seção "Q01", cujo prompt
original é parte obrigatória.

1. IDENTIFICADOR: Q01.
2. OBJETIVO DE NEGÓCIO: provar o MVP inteiro, repetidamente, antes de tocar produção.
3. ESTADO ATUAL: não iniciado. Specs do F03.5, E2-VAL e F06 já existem nesta altura.
4. PRÉ-REQUISITOS: Checkpoint F.
5. ESCOPO EXATO: itens 1 a 3 do prompt original, e a automação de CI dos specs Playwright adiada pelo F03.5.
6. JÁ EXISTE E DEVE SER REUTILIZADO: specs e2e, sufixos do mock, faker (requirements-dev), /system/status.
7. ARQUIVOS PROVÁVEIS: backend/scripts/e2e_mock.py, Makefile, docs/roteiro_teste_meta.md, workflow de CI.
8. CONTRATOS DE API: contador de chamadas do mock em /system/status só com WA_PROVIDER=mock.
9. REGRAS DE DOMÍNIO: zero duplicatas; funil coerente com MOCK_* em ±5 p.p.; supressões criadas; nada preso em sending.
10. SEGURANÇA: contador do mock inacessível fora do mock; sem credenciais no relatório.
11. CASOS DE BORDA: timeout de 10 min; limite de 24 h no ambiente; variação estatística; reinício do worker durante a execução.
12. TESTES UNITÁRIOS: gerador do CSV e validações do relatório.
13. TESTES DE INTEGRAÇÃO: contador do mock só existe com mock.
14. TESTES E2E: make e2e-mock e make e2e-ui.
15. VALIDAÇÃO MANUAL: roteiro com número de teste da Meta, incluindo os critérios de B04, B05 e B08 ainda sem evidência.
16. CRITÉRIOS DE ACEITE: relatório backend/var/e2e_report.md gerado e verde; roteiro Meta executado; RNF-03 avaliado.
17. RESTRIÇÕES: sem go-live. Sem commit ou push.
18. RELATÓRIO FINAL: resultados, tempos, defeitos, pendências.
19. CONDIÇÃO PARA AVANÇAR: critérios aceitos. Próxima tarefa: Q02.
````


### Q02 — Hardening e operação

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1)

````text
TAREFA Q02 — Operação. Leia CLAUDE.md.

1) docker-compose.prod.yml com serviços db, api (gunicorn+uvicorn workers=2), worker, frontend (build
estático servido por Caddy) e caddy (TLS automático com domínio próprio; reverse proxy /api → api,
/webhooks → api, / → frontend). Dockerfile multi-stage para backend e frontend. Healthchecks em tudo.
2) Backup: infra/backup/pg_backup.sh (pg_dump diário, retenção de 14 dias, compactado) + instrução de
cron; script de restore testado.
3) Segurança: headers de segurança no Caddy; CORS só para o domínio; docs/redoc desligados em produção;
rate limit no login já existente; logs sem PII (telefone mascarado).
4) Retenção LGPD: comando make purge-old (apaga payload bruto de webhook_events com mais de 90 dias e
mensagens de contatos que pediram exclusão), documentado.
5) docs/operacao.md: como subir, atualizar, ver logs, restaurar backup, rotacionar chaves (lembrando que
gerar nova chave na 360dialog revoga a anterior), e o que fazer em cada alerta.
````

**Prompt v1.2 — Q02**

````text
TAREFA Q02 — Hardening e operação. Leia CLAUDE.md e, em docs/PROMPTS_CLAUDE_CODE_v1.2.md, a seção "Q02", cujo prompt original é
parte obrigatória.

1. IDENTIFICADOR: Q02.
2. OBJETIVO DE NEGÓCIO: operar sem depender da máquina do desenvolvedor (RNF-04, RNF-05, RNF-06, RNF-07, risco 5 do PRD).
3. ESTADO ATUAL: não iniciado. Só existe compose de dev.
4. PRÉ-REQUISITOS: Q01 concluído.
5. ESCOPO EXATO: itens 1 a 5 do prompt original.
6. JÁ EXISTE E DEVE SER REUTILIZADO: /health, configuração por Settings, mascaramento de logs, rate limit do login.
7. ARQUIVOS PROVÁVEIS: docker-compose.prod.yml, Dockerfiles, Caddyfile, infra/backup/*, Makefile, docs/operacao.md.
8. CONTRATOS DE API: docs e redoc desligados em produção.
9. REGRAS DE DOMÍNIO: backup diário com retenção de 14 dias; purga de 90 dias do payload bruto. Retenção de 24 meses e
exportação/exclusão por titular do RNF-05 são decisão pendente: implemente só o que for aprovado.
10. SEGURANÇA: headers, CORS restrito, segredos fora da imagem, HTTPS, logs sem PII, usuário de banco com menor privilégio.
11. CASOS DE BORDA: restauração testada de verdade; disco cheio; reinício durante campanha; renovação de TLS.
12. TESTES UNITÁRIOS: configuração de produção recusa valores inseguros.
13. TESTES DE INTEGRAÇÃO: purga apaga só o que deve; docs desligados.
14. TESTES E2E: subir compose de produção localmente e rodar o smoke.
15. VALIDAÇÃO MANUAL: restaurar um backup em banco limpo.
16. CRITÉRIOS DE ACEITE: compose sobe com healthchecks; backup e restore comprovados; docs/operacao.md cobre cada alerta.
17. RESTRIÇÕES: sem go-live. Sem commit ou push.
18. RELATÓRIO FINAL: arquivos, comandos com resultado real, pendências.
19. CONDIÇÃO PARA AVANÇAR: critérios aceitos. Próxima tarefa: Q03, só com os pré-requisitos manuais cumpridos.
````


### Q03 — Go-live: trocar o sandbox pela 360dialog (quando contratar)

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

<div class="evidence"><strong>Obrigatória antes do go-live, registrada no fechamento da F03.4-B1:</strong> revisar os scripts de envio manual, como <code>scripts/send_test.py</code>, que não passa pela porta final do worker, e os controles operacionais do provedor.</div>

Pré-requisitos manuais: conta 360dialog (plano Regular) criada; número da loja conectado com coexistência; chave D360_API_KEY gerada (aparece uma única vez); saldo pré-pago com recarga automática; termos da Marketing Messages API aceitos no portfólio; templates reais aprovados.

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1)

````text
TAREFA Q03 — Go-live 360dialog. Leia CLAUDE.md e docs/operacao.md.

1) Ajuste o .env de produção: WA_PROVIDER=d360, D360_BASE_URL=https://waba-v2.360dialog.io,
D360_MESSAGES_PATH=/messages, D360_API_KEY, D360_USE_MARKETING_MESSAGES_API=true, WEBHOOK_PUBLIC_URL

(domínio da VPS), WEBHOOK_BASIC_USER/PASS novos, MESSAGING_LIMIT_24H conforme o painel.
2) Crie scripts/golive_check.py (make golive-check) que valida, em ordem, e para no primeiro erro com
explicação em português:
    health_check do provedor → register_webhook com Basic Auth → sync de templates (lista os APPROVED) →
envio de 1 template de marketing para um número interno por /marketing_messages (mostra endpoint_used) →
espera o webhook "sent"/"delivered" desse wamid (timeout 2 min) → confere que o custo calculado usa a
tabela sem sobretaxa.
3) Se o /marketing_messages falhar e cair no fallback, o script avisa: "Termos da Marketing Messages API
não aceitos? O custo deste envio terá +7%."
4) Atualize README e docs/operacao.md com o checklist de go-live e o plano de primeira campanha real: 50
contatos com opt-in → avaliar funil e bloqueios → então 100/dia.
````

**Prompt v1.2 — Q03**

````text
TAREFA Q03 — Go-live 360dialog. Leia CLAUDE.md, docs/operacao.md e, em docs/PROMPTS_CLAUDE_CODE_v1.2.md, a seção "Q03", cujo prompt
original é parte obrigatória.

1. IDENTIFICADOR: Q03.
2. OBJETIVO DE NEGÓCIO: trocar o sandbox pela operação real por configuração, com teste de fumaça.
3. ESTADO ATUAL: não iniciado. D360Provider implementado e testado com respx, nunca em produção.
4. PRÉ-REQUISITOS: Q02; e os manuais do prompt: conta Regular, número conectado, chave, saldo, termos da MM API, templates reais.
Contrato de tratamento de dados (RNF-05) assinado.
5. ESCOPO EXATO: itens 1 a 4 do prompt original.
6. JÁ EXISTE E DEVE SER REUTILIZADO: provedores, scripts/register_webhook.py, make send-test, docs/operacao.md.
7. ARQUIVOS PROVÁVEIS: scripts/golive_check.py, Makefile, README.md, docs/operacao.md.
8. CONTRATOS DE API: /marketing_messages com product_policy=STRICT; fallback /messages só para códigos em
D360_MM_FALLBACK_ERROR_CODES (vazio = nunca). Prevalece sobre o texto original do B04 (ver D19).
9. REGRAS DE DOMÍNIO: primeira campanha real: 50 contatos com opt-in, avaliar funil e bloqueios, depois 100/dia.
10. SEGURANÇA: chave aparece uma vez e nova chave revoga a anterior; .env de produção fora do repositório; número interno no teste.
11. CASOS DE BORDA: termos da MM API não aceitos; webhook sem Basic; template não aprovado; timeout do status; saldo zerado.
12. TESTES UNITÁRIOS: mensagens do golive_check com respx.
13. TESTES DE INTEGRAÇÃO: fluxo com provedor simulado; para no primeiro erro.
14. TESTES E2E: 1 template real para número interno, somente com autorização explícita do usuário no momento.
15. VALIDAÇÃO MANUAL: checklist do prompt, conferindo endpoint_used e custo sem sobretaxa.
16. CRITÉRIOS DE ACEITE: make golive-check verde; primeira campanha de 50 acompanhada; Checkpoint G.
17. RESTRIÇÕES: nenhum disparo real sem autorização explícita. Sem commit ou push.
18. RELATÓRIO FINAL: resultado de cada passo, pendências.
19. CONDIÇÃO PARA AVANÇAR: go-live concluído; P2-01 só com pedido explícito e coexistência ativa.
````


## 12. Fase 2 — Inteligência da conversa (P2-01–P2-04, não executar agora)

````text
Execute só após o go-live e com a coexistência ativa. Os prompts estão resumidos de propósito e devem
ser detalhados quando chegar a hora, com o mapa de KPIs do Arede em mãos.
````

Os prompts continuam resumidos, como o próprio plano determina. Critério de entrada: go-live concluído, coexistência ativa e pedido explícito. Regra do CLAUDE.md: a Fase 2 não é implementada sem pedido.

### P2-01

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1)

````text
P2-01 — Ecos e histórico da coexistência: processar smb_message_echoes (mensagens do vendedor pelo app)
e, se a 360dialog entregar a cliente direto, os webhooks history e smb_app_state_sync; conversa unificada
API + app; métricas do vendedor (tempo da 1ª resposta, nº de follow-ups). Testes com fixtures reais
capturadas.
````

### P2-02

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1)

````text
P2-02 — Classificação com LLM (ANTHROPIC_API_KEY): serviço app/ai/classifier.py que, para cada conversa
com nova mensagem, gera JSON validado por schema {intent, objections[], products[], sentiment, next_step,
confidence}; prompts versionados em app/ai/prompts/; fila própria no worker; conjunto de avaliação com
100 conversas rotuladas e meta ≥ 85% de concordância; nunca responde ao cliente sozinho (a IA é
acessória, conforme a política da Meta).
````

### P2-03

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1)

````text
P2-03 — Cockpit do vendedor (PWA mobile): papel "seller"; fila de próximas ações (quem, o quê oferecer,
script sugerido e editável) gerada do mapa de KPIs; botão wa.me com texto pré-preenchido que abre o
WhatsApp Business App (coexistência); registro de resultado (vendeu/agendou/sem interesse); SLA e ranking
semanal.
````

### P2-04

<div class="tstatus"><span class="st todo">○ FUTURO</span></div>

**PROMPT — copie este bloco para o Claude Code** (prompt original v1.1)

````text
P2-04 — Atribuição de venda e retroalimentação: cupom único por campanha/contato, venda marcada pelo
vendedor ou por cupom, custo por venda; exportação diária de features por contato (respondeu, objeções,
interesse por categoria) para o banco do Arede (view ou tabela de saída).
````

## 13. Apêndices

### 13.1 Códigos de erro → reação do sistema

````text
  Fonte: códigos públicos da Cloud API, conferidos em 29/10/2026. Mantenha esta tabela em
  app/providers/errors.py e revise na documentação oficial da Meta quando aparecer um código novo
  nos logs.

Código                Significado (pt-BR)                                  ErrorKind          Reação
130429                Limite de throughput atingido                        RETRYABLE          Backoff
131056                Muitas mensagens para o mesmo destinatário em        RETRYABLE          Backoff (intervalo maior)
                      pouco tempo
131000, 131016,       Erro temporário do serviço                           RETRYABLE          Backoff
5xx, timeout
80007, 4              Limite de chamadas da conta/app                      RETRYABLE          Backoff
131049                A Meta não entregou para preservar o                 DEFER_24H          Reagendar ≥ 24h, uma vez
                      engajamento (limite de marketing por usuário)
131026                Mensagem não entregável (sem WhatsApp, app           SUPPRESS_CONTACT Falha + supressão
                      antigo, termos não aceitos)
131050                Usuário parou de receber marketing desta             SUPPRESS_CONTACT Falha + supressão
                      empresa                                                               (marketing_opt_out)
131030                Destinatário fora da lista permitida (só número de   RECIPIENT_FATAL    Falha (adicionar na lista de
                      teste)                                                                  teste)
131047                Mais de 24h desde a última resposta (texto livre     RECIPIENT_FATAL    Usar template
                      fora da janela)
131021                Remetente e destinatário são o mesmo número          RECIPIENT_FATAL    Falha
130472                Contato em experimento da Meta                       RECIPIENT_FATAL    Falha
132000                Quantidade de parâmetros diferente do template       TEMPLATE_FATAL     Falha; 3× pausa a
                                                                                              campanha
132001                Template inexistente no idioma ou não aprovado       TEMPLATE_FATAL     Idem
132005                Texto final do template longo demais                 TEMPLATE_FATAL     Idem
132007                Template viola política de formatação                TEMPLATE_FATAL     Idem
132012                Formato de parâmetro incompatível                    TEMPLATE_FATAL     Idem
132015 / 132016       Template pausado / desativado por baixa              TEMPLATE_FATAL     Idem + alerta
                      qualidade
131008 / 131009       Parâmetro obrigatório ausente / valor inválido       TEMPLATE_FATAL     Idem
/ 100
190                   Token de acesso expirado ou inválido                 ACCOUNT_FATAL      Pausar + alerta
131005                Acesso negado (permissão)                            ACCOUNT_FATAL      Pausar + alerta
131031                Conta bloqueada                                      ACCOUNT_FATAL      Pausar + alerta

Código                Significado (pt-BR)                           ErrorKind            Reação
131042                Problema de pagamento (saldo/forma de         ACCOUNT_FATAL        Pausar + alerta
                      pagamento)
131048                Limite antispam (muitas mensagens             ACCOUNT_FATAL        Pausar + alerta
                      bloqueadas/denunciadas)
131057                Conta em manutenção                           RETRYABLE            Backoff
133010                Número não registrado na Cloud API            ACCOUNT_FATAL        Pausar + alerta
outros                Não mapeado                                   UNKNOWN              Falha + log de revisão
````

### 13.2 Formatos de referência (Cloud API)

````text
Envio de template (o mesmo para Meta e 360dialog):

   {
       "messaging_product": "whatsapp",
       "recipient_type": "individual",
       "to": "5521999998888",
       "type": "template",
       "biz_opaque_callback_data": "r:1234",
       "template": {
           "name": "convite_evento_fotos",
           "language": { "code": "pt_BR" },
           "components": [
               { "type": "header", "parameters": [ { "type": "image", "image": { "link":
   "https://exemplo.com/foto.jpg" } } ] },
               { "type": "body", "parameters": [
                   { "type": "text", "text": "Ana" },
                   { "type": "text", "text": "Bodytech" },
                   { "type": "text", "text": "sábado" } ] },
               { "type": "button", "sub_type": "quick_reply", "index": "0", "parameters": [ { "type": "payload",
   "payload": "r1234|b0" } ] },
               { "type": "button", "sub_type": "quick_reply", "index": "1", "parameters": [ { "type": "payload",
   "payload": "r1234|b1" } ] },
               { "type": "button", "sub_type": "quick_reply", "index": "2", "parameters": [ { "type": "payload",
   "payload": "r1234|b2" } ] }
           ]
       }
   }

Resposta de sucesso:

   { "messaging_product": "whatsapp",
       "contacts": [ { "input": "5521999998888", "wa_id": "552199998888" } ],
       "messages": [ { "id": "wamid.HBgM...", "message_status": "accepted" } ] }

       Repare: o wa_id pode vir sem o 9º dígito (D8).

Webhook de status:

   { "object": "whatsapp_business_account",
      "entry": [ { "id": "WABA_ID", "changes": [ { "field": "messages", "value": {
          "messaging_product": "whatsapp",
          "metadata": { "display_phone_number": "5521...", "phone_number_id": "PHONE_NUMBER_ID" },
          "statuses": [ {
            "id": "wamid.HBgM...", "status": "delivered", "timestamp": "1761750000",
            "recipient_id": "552199998888", "biz_opaque_callback_data": "r:1234",
            "pricing": { "billable": true, "pricing_model": "PMP", "category": "marketing" }
          } ] } } ] } ] }

Falha: "status": "failed" com "errors": [ { "code": 131049, "title": "...", "message": "...",
"error_data": { "details": "..." } } ] .

Webhook de mensagem recebida (clique em botão quick reply de template):

   { "object": "whatsapp_business_account",
      "entry": [ { "id": "WABA_ID", "changes": [ { "field": "messages", "value": {
          "messaging_product": "whatsapp",
          "metadata": { "display_phone_number": "5521...", "phone_number_id": "PHONE_NUMBER_ID" },
          "contacts": [ { "profile": { "name": "Ana" }, "wa_id": "552199998888" } ],
          "messages": [ {
            "from": "552199998888", "id": "wamid.HBgN...", "timestamp": "1761750100",
            "type": "button",
            "context": { "from": "5521...", "id": "wamid.HBgM..." },
            "button": { "payload": "r1234|b0", "text": "Quero minhas fotos" }
          } ] } } ] } ] }

Texto simples: "type": "text", "text": { "body": "Quero sim!" } .
Ecos da coexistência (Fase 2): "field": "smb_message_echoes" , com as mensagens enviadas pelo app do
vendedor.
````

### 13.3 Formato do CSV de campanha (contrato com o Arede)

````text
  Coluna                  Obrigatória                   Exemplo                Observação
   telefone               sim                           (21) 99743-6706        Qualquer formato BR; o sistema normaliza
   nome                   não                           Ana Souza              Usado nas variáveis e no inbox
   opt_in                 sim*                          sim                    *Sem opt-in = linha pulada (NO_OPT_IN)
   template               não                           convite_evento_fotos   Se vazio, usa o template fixo escolhido no
                                                                               assistente
   idioma                 não                           pt_BR                  Padrão pt_BR
   var1 , var2 ,          conforme template             Ana , Bodytech ,       Ordem = {{1}}, {{2}}…; para templates NAMED
   var3 …                                               sábado                 use o nome da variável como coluna
   imagem_url             se o template tiver           https://…/ana.jpg      URL pública HTTPS
                          header de mídia
   segmento (e            não                           academia               Viram attributes do contato
  outras)

Separador , ou ; ; codificação UTF-8 ou Latin-1 (detectadas automaticamente); até 20.000 linhas.
````

### 13.4 Glossário rápido

````text
WABA: WhatsApp Business Account, a conta que contém números e templates.
wamid: id de uma mensagem no WhatsApp; liga o envio aos webhooks.
wa_id: id do usuário no WhatsApp (geralmente o telefone; no BR pode vir sem o 9).
Janela de 24h: período após a última mensagem do cliente em que se pode mandar texto livre.
Template: mensagem pré-aprovada pela Meta; obrigatória para iniciar conversa.
MM API: Marketing Messages API ( /marketing_messages ); na 360dialog evita a sobretaxa de 7%.
Coexistência: o mesmo número no WhatsApp Business App e na API ao mesmo tempo.
Opt-in / opt-out: consentimento para receber / pedido para parar de receber.
SKIP LOCKED: recurso do Postgres que deixa vários workers pegarem linhas diferentes da fila sem
conflito.
````

### 13.5 Contrato do assistente e regras verificadas (novo na v1.2)

**`RecipientMappingIn`** (vai como JSON dentro do multipart, por isso não aparece no OpenAPI):

````text
{ phone_col, name_col?, opt_in_col?, attribute_cols: string[],
  template: { mode:'fixed', template_id } | { mode:'column', column, language_column?, template_id? },
  params?: { mode:'positional', columns: string[] } | { mode:'named', map: Record<string,string> } | null,
  fixed_params: Record<string,string>,    // chave = índice "1" ou nome da variável
  header_media_col?, header_media_fixed? } // no máximo um dos dois
````

- **Fixo misturado com coluna (posicional):** usar `""` em `columns` na posição do valor fixo, por exemplo `columns:['', 'var2']` com `fixed_params:{'1':'x'}`.
- **`button_outcomes`:** `{"0".."9": interest | rejection | photos | opt_out | other | sale}`, por índice e por campanha.
- **Códigos de `by_reason` (12):** INVALID_PHONE, NO_OPT_IN, SUPPRESSED, DUPLICATE_IN_CAMPAIGN, TEMPLATE_NOT_FOUND, TEMPLATE_NOT_APPROVED, TEMPLATE_CATEGORY_UNSUPPORTED, PARAM_COUNT_MISMATCH, PARAM_EMPTY, HEADER_MEDIA_MISSING, FREQUENCY_CAP e PARAM_SANITIZED (este é aviso e não bloqueia).

**Opt-in** (`csv_import.parse_opt_in`, `contacts.py`, `campaign_recipients._validate_row`):

| Valor na célula | Categoria | Efeito no cadastro global | Efeito na linha |
|---|---|---|---|
| sim, s, yes, y, 1, true, x, opt-in, optin, opt in | Com opt-in indicado no arquivo | Grava `opted_in`, exceto se houver opt-out ou supressão (D24) | Válida, se o resto passar |
| não, nao, n, no, 0, false | Com negativa indicada no arquivo | Nenhum no upload de campanha (D23); em `/contacts/import`, `opted_in` vira `unknown` | NO_OPT_IN, mesmo com opt-in anterior |
| Vazio, ou coluna não mapeada | Sem informação no arquivo | Nenhum | Válida só se já havia opt-in; senão NO_OPT_IN |
| Qualquer outro | Desconhecido | Nenhum | NO_OPT_IN "opt-in inválido", mesmo com opt-in anterior |
| Contato com opt-out | Opt-out vence | Nenhum | NO_OPT_IN |

Telefone repetido no arquivo: vale o opt-in mais restritivo. No upload de campanha, recusa ("não" ou valor desconhecido) em qualquer linha bloqueia o contato e impede que um "sim" do mesmo arquivo grave consentimento.

**Precedência no upload de campanha** (a primeira regra que se aplica decide):

1. **Supressão ou opt-out:** a linha é bloqueada e o CSV não muda o consentimento, não remove a supressão e não reativa o contato. A variante do 9º dígito conta como o mesmo número.
2. **Recusa no arquivo** ("não" ou valor desconhecido, em qualquer linha do telefone): bloqueia nesta campanha, mesmo com opt-in anterior, sem alterar o cadastro.
3. **"Sim":** grava o opt-in, e a linha segue para as demais validações.
4. **Vazio ou coluna não mapeada:** não concede nem revoga. A linha só é elegível se já houver opt-in registrado.
5. **Demais validações:** telefone, template, variáveis, cabeçalho e limite de frequência.

**"Não" no CSV × opt-out.** O valor "não" na coluna `opt_in` vale só para a campanha daquele arquivo e não é descadastramento. Pedido efetivo de opt-out segue o fluxo explícito: botão ou palavra-chave do cliente, ação "Marcar opt-out" ou lista de supressão. Esse fluxo tem efeito global e imediato.

`POST /contacts/import` tem regras próprias e não segue esta precedência: "não" rebaixa `opted_in` para `unknown`, e "sim" grava o opt-in de contato sem opt-out, mesmo com supressão manual. A supressão continua bloqueando o envio.

**MockProvider no envio** (determinístico pelo final do número; é assim que os estados excepcionais são produzidos):

| Final | Efeito |
|---|---|
| 0000 | 131026: falha e supressão |
| 1111 | 131049: adiado por 24 h |
| 2222 | 130429 só na 1ª tentativa |
| 3333 | 132000: erro de template; 3 seguidos pausam a campanha |
| 4444 | Aceitação desconhecida: `unknown`, nunca reenviado |

`MOCK_DELIVERY_RATE`, `MOCK_READ_RATE`, `MOCK_REPLY_RATE` e `MOCK_FAIL_*` só afetam os webhooks simulados, com `MOCK_EMIT_WEBHOOKS=true`.

**Conclusão da campanha:** `running` → `completed` quando não há `queued`, `sending` nem `deferred`. `unknown` não impede a conclusão.

**Ao usar 300 destinatários em mock:** `MESSAGING_LIMIT_24H` padrão (250) segura o restante; `SEND_RATE_PER_SECOND` padrão (2) leva cerca de 2,5 minutos; o envio só sai dentro da janela; e `FREQUENCY_CAP` reprova os mesmos números por 7 dias.

**Telas:** Tela 1 = dados e arquivo (A, B). Tela 2 = mapeamento e validação (C, D). Tela 3 = preview, revisão e disparo (E, F).

### 13.6 Plano aprovado do F03 (histórico)

Plano aprovado pelo usuário em 30/10/2026, reproduzido na parte que orienta as fases. O texto integral do prompt usado na sessão não foi arquivado no repositório; o prompt F03 da seção 8 e este plano são as referências.

**Estado de partida e diferenças entre prompt e backend**

| # | Prompt / PRD | Realidade | Tratamento |
|---|---|---|---|
| 1 | `button_outcomes` por botão de template | Por índice e por campanha; no CSV de exemplo o índice 1 tem textos diferentes, inclusive "Parar promoções" | Índice divergente fica em "Automático pelo texto" |
| 2 | Filtrar templates por recursos | `TemplateOut` não traz `issues`; só `GET /templates/{id}` | Lista filtrada + detalhe por `useQueries` |
| 3 | Ritmo editável | Worker aplica `min(campanha, SEND_RATE_PER_SECOND)` | Texto de ajuda |
| 4 | Mostrar janela e ritmo | Padrões do `.env` não são expostos | "Padrão do sistema" |
| 5 | Custo em USD e BRL | Só existe BRL esperado | USD esperado e máximo + BRL esperado |
| 6 | Gráfico de motivos | — | Barras em CSS; Recharts fica para o F05 |
| 7 | `Decimal` | JSON traz string | `Number()` só para exibir; decidir por `budget_ok` |
| 8 | Mock | Sem campo dedicado | `campaign.wa_provider === 'mock'` |
| 9 | Códigos do prompt | Faltavam 5 | Rótulos para os 12 |
| 10 | Vários templates no modo coluna | `params.mode` é único | Avisar antes de validar |

**Ajustes obrigatórios pedidos pelo usuário**

1. F03.0: cobrir com testes rollback, reenvio idêntico, concorrência, fingerprints e auditoria. **Concluído.**
2. Antes da validação que grava contatos, mostrar como os valores de `opt_in` foram interpretados. **Painel concluído no F03.2; aviso e confirmação pendentes no F03.3.**
3. Botões de descadastramento identificados na tela. **Concluído no F03.2.** Regra do B10 documentada.
4. CSV Injection no export de inválidos, com testes. **Concluído no F04.**
5. Git: não misturar blocos silenciosamente; listar arquivos, testes e fase. **Regra permanente.**

**Fases**

- **F03.0 — Backend `replace`.** `replace: bool = Form(False)`; com `true`, apaga as linhas não tocadas pelo upload, antes de `_merge_fingerprints`; só alcança `draft`; audita a contagem; sem migração. **Concluído.**
- **F03.1 — Contratos, estado e estrutura.** Esqueleto navegável e lógica pura testada: `api/campaigns.ts`, `api.download`, `wizardReducer`, `wizardStorage`, `recipientMapping`, `suggestions`, `reasons`, `lib/timezone`, extrações do F02, `NewCampaignPage`, rotas lazy. **Concluído.**
- **F03.2.** Telas 1 e 2 e precedência de consentimento. **Concluído.**
- **F03.3 a F03.5.** Ver os prompts v1.2 na seção 8.

**Riscos registrados no plano:** estimativa desatualizada entre etapas; rascunhos abandonados, pois não existe exclusão de campanha ("Descartar" chama `/cancel`); janela × horário agendado não validados no frontend, porque `send_window_days` não é exposto.

**Recarregar a página:** banner "Continuar a campanha X / Descartar", depois de `GET /campaigns/{id}` confirmar `draft`. Se não for mais rascunho, limpa e redireciona. O arquivo não sobrevive ao reload. Nenhuma API de escrita roda ao montar.

**Evitar duplicidade:** `campaignId` no reducer; se existe, `PATCH` do diff, nunca outro `POST`. Start só no clique do Dialog, com `useRef` + `isPending`, sem retry.

**Modelo de CSV:** copiar para `frontend/public/modelo_campanha.csv`, com teste que compara com `docs/exemplos/campanha_exemplo.csv`.

<div class="wide">

# Parte C — Controle

## C1. Matriz de rastreabilidade

Situação: Concluído, Parcial, Pendente ou Bloqueado. DR = requisito derivado (itens da tarefa de auditoria). Requisitos sem fase estão em A8.

| Requisito | Funcionalidade | Backend | Frontend | Teste | Fase | Situação | Critério de aceite |
|---|---|---|---|---|---|---|---|
| RF-01 | Importar destinatários por CSV (XLSX e view SQL órfãos) | `POST /campaigns/{id}/recipients`, `csv_import` | Tela 1 do assistente | `test_campaigns`, `test_csv_import` | F03.2, F03.3 | Parcial | CSV importado; XLSX e SQL dependem de A8 |
| RF-02 | Normalizar telefone e deduplicar | `phone.py`, `contacts.py` | Relatório de validação | `test_phone`, `test_contacts` | B06 | Concluído | Variantes BR casam; duplicado vira DUPLICATE_IN_CAMPAIGN |
| RF-03 | Validar opt-in, supressão, template, variáveis | `campaign_recipients.py` | ValidationReport | `test_campaigns` | B07, F03.3 | Parcial | Backend pronto; relatório na tela pendente |
| RF-04 | Preview por linha e custo | `/preview`, `/estimate` | RecipientPreview, CostSummary | `test_campaigns` | B07, F03.3, F03.4 | Parcial | Tela 3 navega e mostra custo |
| RF-05 | Ciclo da campanha | `campaign_state.py`, rotas start/pause/resume/cancel | CampaignActions, ScheduleField | `test_pause_resume_cancel_and_invalid_transitions` | B07, F04, F03.4 | Parcial | Agendamento pela Tela 3 entregue; falta o fechamento do F03.4 |
| RF-06 | Fila, ritmo, retries | `workers/sender.py`, `rate.py` | — | `test_worker` | B08 | Concluído | Padrão de ritmo em A8 |
| RF-07 | Webhook grava bruto e responde 200 | `webhooks.py` (B09) | — | `test_webhooks` (B09) | B09 | Pendente | Idempotente, < 100 ms |
| RF-08 | Processar status e respostas | `webhooks/processor.py` | — | `test_event_processor` | B10 | Pendente | Reprocessar 3× não altera |
| RF-09 | Funil, falhas, custo, export CSV (PDF órfão) | `funnel.py`, `reports.py` | FunnelTab, FailuresTab | `test_funnel` | B11, F05 | Parcial | Falhas por código prontas; funil pendente |
| RF-10 | Inbox com janela de 24 h | `conversations.py` | `/inbox` | `test_conversations` | B12, F05 | Pendente | Janela fechada bloqueia |
| RF-11 | CRUD de templates | Só sincronização | `/templates` | `test_templates` | B05, F02 | Parcial | CRUD fora do MVP (D6), confirmar em A8 |
| RF-12 | Opt-out automático e supressão global | `contacts.opt_out`, processador B10 | Selo no F03.2; inbox | `test_contacts`; `test_event_processor` | B06, B10, F03.2 | Parcial | Botão e palavra suprimem na hora |
| RF-13 | Limite de frequência | `FREQUENCY_CAP`, recheck no sender | Motivo no relatório | `test_frequency_cap_is_rechecked_before_send` | B07, B08 | Concluído | Reprovado no upload e no envio |
| RF-14 | Limite de 24 h, dividir em dias | `messaging_limit.py`, sender | CostSummary | `test_messaging_limit_caps_sends` | B07, B08, F03.4 | Parcial | Aviso na tela pendente |
| RF-15 | JWT e papéis | `security.py`, `deps.py` | guards, `roles.ts` | `test_auth`, `routes.test` | B03, F01 | Concluído | Papel vendedor é Fase 2 |
| RF-16 | Auditoria | `audit.py`, transições | Aprovado por | `test_campaign_exposes_who_approved_and_when` | B03, B07, F04 | Concluído | Quem aprovou e quando |
| RNF-01 | Webhook < 100 ms | B09 | — | Medição B09 | B09 | Pendente | Média em 50 requisições |
| RNF-02 | Zero envios duplicados | UNIQUE, SKIP LOCKED, unknown | — | `test_two_concurrent_workers_never_send_twice` | B08, E2-VAL | Parcial | Reconciliação depende do B10 |
| RNF-03 | Capacidade | Worker único | — | e2e-mock | Q01 | Pendente | 500 linhas sem erro; avaliar folga |
| RNF-04 | Segurança (cifra órfã) | Assinatura, HTTPS | — | Testes B09, Q02 | B09, Q02 | Pendente | Cifra em repouso em A8 |
| RNF-05 | LGPD (parte órfã) | `opt_in_source`, `opt_in_at`, purga | — | Q02 | B06, Q02 | Parcial | Retenção e titular em A8 |
| RNF-06 | Observabilidade | structlog, `/system/status`, backup | `/configuracoes` | B12, F06, Q02 | B12, F06, Q02 | Parcial | Logs prontos; alertas pendentes |
| RNF-07 | Portabilidade | Compose, `WA_PROVIDER` | — | `test_factory` | B00, Q02 | Parcial | Compose de produção pendente |
| RNF-08 | ≤ 3 telas e ≤ 5 min | — | Assistente | `nova-campanha.spec` | F03.2–F03.5 | Pendente | Cronometrado |
| US-01 | Subir lista | Igual a RF-01, RF-03 | Assistente | F03.5 | F03.2, F03.3 | Parcial | Relatório com motivos |
| US-02 | Preview e custo | Igual a RF-04 | Tela 3 | F03.5 | F03.3, F03.4 | Parcial | Alerta de limite |
| US-03 | Aprovar, agendar, pausar, retomar | Igual a RF-05 | F04, F03.4 | E2-VAL | F03.4, F04 | Parcial | Janela padrão 9h–20h seg–sáb |
| US-04 | Enviar sem duplicar | Worker | — | `test_300_recipients_with_mock_failures` | B08 | Concluído | 131049 após 24 h; 131026 suprime |
| US-05 | Acompanhar ao vivo e funil | Reports | F04, F04.1, F05 | Polling; `CampaignDetailPage.test` | F04, F05 | Parcial | ≤ 10 s depois do webhook |
| US-06 | Ler respostas e marcar | Conversations | `/inbox` | B12, F05 | B12, F05 | Pendente | 1 clique |
| US-07 | Criar e submeter templates | — | — | — | Órfão (A8) | Bloqueado | Depende de decisão |
| US-08 | Parar de receber | B10 | Selo F03.2 | `test_event_processor` | B10 | Pendente | Botão e palavras |
| US-20 | Ecos e histórico | — | — | — | P2-01 | Pendente | Fase 2 |
| US-21 | Classificação LLM | — | — | — | P2-02 | Pendente | Fase 2 |
| US-22 | Mapa de KPIs | — | — | — | P2-01, P2-02 | Pendente | Fase 2 |
| US-23 | Cockpit do vendedor | — | — | — | P2-03 | Pendente | Fase 2 |
| US-24 | Atribuir vendas | — | — | — | P2-04 | Pendente | Fase 2 |
| US-25 | Retroalimentar base | — | — | — | P2-04 | Pendente | Fase 2 |
| DR-01 | Consentimento: amostra e aviso global (7.1) | `parse_opt_in` | OptInSample, confirmação | `optIn.test` | F03.2, F03.3 | Parcial | 4 categorias explicadas; aviso e confirmação no F03.3 |
| DR-02 | Supressão no upload e antes do envio | `campaign_recipients`, sender | Aba Supressões | `test_consent_is_rechecked_before_each_send` | B06, B08, E2-VAL | Parcial | Interface validada no E2-VAL |
| DR-03 | Botões de descadastro (7.2) | Processador B10 | ButtonsSection | `suggestions.test`, `test_event_processor` | F03.2, B10 | Parcial | Tela pronta; B10 pendente |
| DR-04 | Importação CSV: limites e codificação | `csv_import` | `lib/csv.ts` | `test_csv_import` | B06, F03.2 | Parcial | 5 MB, 20.000 linhas |
| DR-05 | Mapeamento completo | `RecipientMappingIn` | MappingStep | `recipientMapping.test` | F03.1, F03.2 | Parcial | Coluna ou fixo; header; botões |
| DR-06 | Reenvio seguro | `replace`, trava | F03.3 | `test_replace_*` | F03.0, F03.3 | Parcial | Backend pronto |
| DR-07 | CSV Injection (7.3) | `render_csv`, `safe_cell` | `escapeFormulae` | `test_csv_exports_neutralize_formulas_from_the_file` | F02, F04, B11 | Parcial | Pronto (`2315cbc`); B11 reutiliza |
| DR-08 | Agendamento e fuso (7.4) | `scheduled_in_past`, `StartIn` | `lib/timezone.ts`, ScheduleField | `timezone.test`, `test_start_scheduled`, `test_scheduled_at_is_stored_as_the_same_instant` | F03.1, F03.4-B2, F03.4-B4 | Concluído | D33 e D35; `26c37fb`; horário recusado em `d54956c` |
| DR-09 | Privacidade do sessionStorage (7.5) | — | `wizardStorage.ts` | `wizardStorage.test` | F03.1 | Concluído | Sem CSV nem linhas inválidas |
| DR-10 | Retry, deferred, unknown explicados (7.6) | `next_attempt_at` já exposto | RecipientsTab, labels | `CampaignProgress.test` | F04.1 | Concluído | Textos e próxima tentativa |
| DR-11 | Operações críticas (7.7): pausa, retomada, cancelamento | Serviços e worker | CampaignActions | `test_pause_or_cancel_during_batch`, E2-VAL | F04, E2-VAL | Parcial | Determinístico no navegador |
| DR-12 | Limites por papel em start/pause/resume/cancel | `AnalystUser` | `useHasRole` | Lacuna: sem teste de 403 nessas rotas | E2-VAL | Parcial | 403 para operator |
| DR-13 | Indicadores de progresso (7.8) | — | `campaignProgress.ts` | `CampaignProgress.test` | F04.1 | Concluído | Sem pendências = 100% processado; 0% sem válidas ou cancelada com `draft` |
| DR-14 | Status desconhecido | `recover_stale`, sender | Texto do F04.1 | `test_stale_sending_becomes_unknown_and_is_never_resent` | B08, F04.1, B10 | Parcial | Reconciliação no B10 |
| DR-15 | Retentativas | Sender, backoff | Próxima tentativa | `test_retryable_gives_up_after_max_attempts` | B08, F04.1 | Concluído | Tela pronta |
| DR-16 | Aprovação | `start`, `approved_by` | F04 | `test_campaign_exposes_who_approved_and_when` | B07, F04 | Concluído | Só analyst+ |
| DR-17 | Operação | Compose, backup | F06 | Q02 | Q02, F06 | Pendente | Restore comprovado |
| DR-18 | Go-live | `golive_check.py` | — | Q03 | Q03 | Bloqueado | Depende de conta 360dialog e termos |
| DR-19 | Lista revisada no início (D27) | `recipients_version`, `start` | `reviewedRecipientsVersion`, `useStartFlow` | `test_replace_and_start_at_the_same_time_never_queue_an_unreviewed_list` | F03.4-A, F03.4-B3, F03.4-B4 | Concluído | 409 `recipients_changed` |
| DR-20 | Configuração revisada no início (D28) | `config_version`, `update_draft`, `start` | `reviewedConfigVersion`, `ConfigReview`, `useStartFlow` | `test_patch_and_start_at_the_same_time_never_mix_configurations` | F03.4-A.2, F03.4-B3, F03.4-B4 | Concluído | 409 `campaign_config_changed`; não cobre variáveis globais |
| DR-21 | Teto de orçamento como limite efetivo | `check_budget_for_send`, `committed_cost`, sender | `CostSummary` | `test_two_workers_never_authorize_more_than_the_limit` | F03.4-B1, F03.4-B4 | Concluído | `39824e7`, D30, `26c37fb`; estimativa, não fatura |
| DR-22 | Janela de envio como horário local (D33) | `local_time_input`, `is_open` | Explicação da espera em `ScheduleField` | `test_create_rejects_a_window_that_is_not_local_time`, `test_scheduling_outside_the_window_waits_for_it_to_open`, `test_worker_respects_the_window_edges` | F03.4-B2 | Concluído | `91e993d`; offset retorna 422 |
| DR-23 | Provedor da campanha conferido no worker (D29) | `_gate` em `sender.py` | — | Testes de provedor em `test_worker` | F03.4-B1 | Concluído | `provider_mismatch` |
| DR-24 | `unknown` no limite de 24 h e no frequency cap (D31) | `maybe_sent_since` | — | `test_frequency_cap_counts_what_may_have_been_sent` | F03.4-B1, B10 | Parcial | Reconciliar timestamps no B10 |
| DR-25 | Exclusão mútua de marketing entre campanhas (D32) | `claim` em `sender.py` | — | `test_two_workers_send_one_marketing_message_per_contact` | F03.4-B1 | Concluído | Sem POST simultâneo por contato |
| DR-26 | PATCH de configuração protegido contra concorrência (D34) | `CampaignPatch`, `ensure_config_version`, `update_draft` | `baseConfigVersion`, `savedOutcomes`, `useConfigResolution`, `ConfigConflict` | `test_concurrent_patches_have_one_winner`, `test_stale_tab_cannot_remove_a_manual_opt_out`, casos A a D em `NewCampaignPage.test` | F03.4-B3 | Concluído | `06ce94f`; 409 `campaign_config_changed` |
| DR-27 | Confirmação e início pela Tela 3 (D35–D37) | `estimate`, `start` | `CostSummary`, `ScheduleField`, `StartDialog`, `useStartFlow` | `NewCampaignPage.test`, `startChecks.test`, `ConfirmDialog.test` | F03.4-B4 | Concluído | `26c37fb`, `d54956c`; validação manual concluída na F03.4-B5 |
| DR-28 | Criação idempotente de campanha (D38) | `create_idempotent`, `creation_fingerprint`, `uq_campaigns_created_by_creation_key` | `creationKey`, `wizardStorage`, `sessionData`, `CampaignFileStep` | `test_campaign_idempotency`, `NewCampaignPage.idempotency.test`, `wizardStorage.test` | F03.5-A | Concluído | `3fd68e9`; E2E automatizado na F03.5-B |

</div>

## C2. Comandos de validação

**Backend** (o pytest usa só `TEST_DATABASE_URL`):

````text
make db-up
make test                     # pytest
make lint                     # ruff check, ruff format --check, mypy
````

**Frontend:**

````text
cd frontend
npm test
npm run typecheck
npm run lint
npm run build
npm run gen:api               # depois de mudar a API
````

**Aplicação em mock:**

````text
make api          # terminal 1
make worker       # terminal 2
make fe-dev       # terminal 3
````

**Situação do repositório:**

````text
git status --short
git log --oneline -15
````

**Regenerar o PDF deste documento** (a partir da raiz):

````text
node docs/tools/build_prompts_pdf.mjs
````

<div class="pagebreak"></div>

## C3. Checklist final

**Antes de cada tarefa**

- [ ] Tarefa anterior aprovada e commitada pelo usuário
- [ ] CLAUDE.md lido; Prompt v1.2 copiado para a sessão
- [ ] Banco e provedor conferidos: testes destrutivos só em banco descartável, nunca no de dev

**Ao terminar cada tarefa**

- [ ] pytest, ruff, mypy, vitest, typecheck, oxlint e build verdes, conforme a área tocada
- [ ] Arquivos, comandos, resultados reais e pendências relatados
- [ ] Sem commit ou push sem pedido; sem avançar sem aprovação
- [ ] Status deste documento atualizado: mover o selo ➤ e a chamada "VOCÊ ESTÁ AQUI"

**Fim da Etapa 2 (antes do B09)**

- [x] F04 e F04.1 commitados
- [ ] Linhas que expiram em `sending` antes do POST corrigidas (antes do E2-VAL)
- [ ] Os 12 critérios do F03.5 atendidos
- [ ] E2-VAL verde duas vezes, com relatório em `docs/homologacao_etapa2.md`
- [ ] Nenhuma etapa do roteiro exige o Swagger

**Antes do go-live**

- [ ] Decisões de A8 tomadas
- [x] Teto de orçamento definido: validação da estimativa ou limite efetivo durante a execução (D30: limite efetivo)
- [ ] Scripts de envio manual e controles operacionais do provedor revisados
- [x] Semântica da janela de envio verificada como horário local, incluindo offsets (D33: offset retorna 422)
- [ ] Critérios Meta de B04, B05 e B08 executados
- [ ] Backup e restore comprovados
- [ ] Conta 360dialog, número, saldo, termos da MM API, templates reais e contrato de dados
- [ ] Primeira campanha real limitada a 50 contatos com opt-in, com autorização explícita


---

Prompts Claude Code · Disparador WhatsApp Pulso/Cluster · v1.2 · 30/10/2026
