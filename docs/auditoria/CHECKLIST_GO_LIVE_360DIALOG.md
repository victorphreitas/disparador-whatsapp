# Pulso — Checklist de go-live com a 360dialog

- **Data:** 06/11/2026.
- **Base:** código do working tree atual: `main` em `4d5f874` + M1 a M3 não commitados.
- **Detalhes:** `GUIA_360DIALOG_SANDBOX_PRODUCAO_ATUALIZADO.md`.
- **Status:** usa a legenda do guia.
- **"Bloqueia produção?":** quer dizer que o item impede o **primeiro envio real a clientes**.
- **IDs:** são itens DESTE checklist (ex.: D1 a D7 = dados e consentimentos; HS1 a HS7 = histórico importado; H1 a H13 = etapas de homologação). Decisões de `DECISOES.md` aparecem sempre como "decisão Dn" (ex.: decisão D8 = recuperação do histórico; decisão D19 = retenção).

## 1. Implementação técnica

| ID | Requisito | Responsável | Evidência necessária | Status atual | Ação pendente | Bloqueia produção? |
|---|---|---|---|---|---|---|
| T1 | Provedor d360 com hosts fixos (sandbox/v2) e paths corretos | Dev | `app/providers/d360.py`, `tests/unit/providers/test_d360.py` | IMPLEMENTADO E TESTADO | — | não |
| T2 | Marketing por `/marketing_messages` com `STRICT`; fallback só com códigos listados; sem vaga → `RATE_DEFERRED` | Dev | `d360.py`, testes de fallback (M3) | IMPLEMENTADO E TESTADO | Manter `D360_MM_FALLBACK_ERROR_CODES` vazio até haver código comprovado | não |
| T3 | Receptor de webhook: autentica, grava evento + bytes, commit, 200 | Dev | `app/webhooks/whatsapp.py`, `tests/integration/test_webhook_receiver.py` | IMPLEMENTADO E TESTADO | — | não |
| T4 | Perfil `d360_production` (Basic + HMAC) | Dev | `app/webhooks/auth.py`, `tests/unit/test_webhook_auth.py` | IMPLEMENTADO E TESTADO | Validar com evento real de produção (homologação, etapa 5) | sim, até a etapa 5 passar |
| T5 | Perfil `d360_production_direct` (Basic + vínculo de canal) | Dev + 360dialog | `tests/unit/test_webhook_direct.py`; confirmação D10 | IMPLEMENTADO E TESTADO, gated por `D360_DIRECT_WEBHOOK_CONFIRMED` | Obter a D10 por escrito antes de ligar a flag | sim (se a conta for direta) |
| T6 | Processador de eventos (status, respostas, opt-out, 131026/131049/131050) | Dev | `tests/integration/test_event_processor.py` | IMPLEMENTADO E TESTADO; `EVENT_PROCESSOR_ENABLED=false` por padrão | Ligar em produção (etapa 6) | sim, até ser ligado |
| T7 | Limitador global por número (19/20 msg/s, cerca de 25 ms) | Dev | `tests/integration/test_throughput.py` (M1b.1) | IMPLEMENTADO E TESTADO | — | não |
| T8 | Idempotência e `unknown` sem reenvio | Dev | `tests/integration/test_worker.py` (R1) | IMPLEMENTADO E TESTADO | — | não |
| T9 | Funil e `/system/status` globais | Dev | `tests/integration/test_funnel.py`, `test_system_status.py` | IMPLEMENTADO E TESTADO | — | não |
| T10 | Envio de campanha por BSUID (`recipient`) | Dev | `app/workers/sender.py` (usa só `to`) | IMPLEMENTADO PARCIALMENTE | Implementar o fallback para `recipient=wa_user_id` (proposta; requer autorização) | não (os contatos do CSV têm telefone) |
| T11 | Trava global de envio real (`WA_REAL_SEND_ENABLED`, padrão `false`) | Dev | `app/core/config.py`, `app/providers/base.py`, `app/workers/sender.py`, `scripts/send_test.py`; `tests/unit/test_real_send_lock.py`, `tests/integration/test_real_send_lock.py` (06/11/2026, aguardando revisão) | IMPLEMENTADO E TESTADO | Revisão do Victor; na produção, ligar `true` só no worker, no momento do primeiro envio autorizado | sim, até a revisão |
| T12 | Custo real a partir de `pricing` dos webhooks | Dev + 360dialog | Funil devolve `actual: null` | DOCUMENTADO, MAS NÃO IMPLEMENTADO (D9) | Depende da moeda (D9) | não (o estimado está rotulado) |
| T13 | Atendimento das respostas: Inbox (B12/F05 do plano v1.2) ou, com coexistência, o próprio app WhatsApp Business. A camada de leitura/API de dados é o M4 | Dev + Cluster | Ver relatório, seção 13.2 | DOCUMENTADO, MAS NÃO IMPLEMENTADO (Inbox e M4); conversas, mensagens e echoes já são gravados (M2) | Decidir o canal de atendimento; o requisito varia por estágio (13.2) | não para o sandbox; sim para a operação comercial; para o piloto, depende da decisão C1 |
| T14 | Erro 368 (conta restrita) mapeado | Dev | Ausente de `ERROR_TABLE` | NÃO VERIFICADO | Mapear como `ACCOUNT_FATAL` (proposta) | não |
| T15 | Preço de utility dentro da janela | Dev + 360dialog | `app/services/pricing.py` (`price_for` cobra todo utility entregue); `pricing` de um webhook real; fatura | Regra do código coerente com a doc atual. A data da mudança na fatura da 360dialog é NÃO VERIFICADO (relatório, 13.1) | Confirmar na homologação (etapa 7, com um utility na janela) e na pergunta Q9 | não |
| T16 | `CLAUDE.md` e `MATRIZ_EVIDENCIAS.md` atualizados (bytes crus, processador, funil) | Dev | Texto atual divergente | IMPLEMENTADO PARCIALMENTE | Atualizar a documentação (proposta) | não |

## 2. Infraestrutura

| ID | Requisito | Responsável | Evidência necessária | Status atual | Ação pendente | Bloqueia produção? |
|---|---|---|---|---|---|---|
| I1 | VPS | Cluster | Contrato/fatura | DECIDIDO (D24): Hetzner CX43, NBG1; disponibilidade a conferir no Console (incidente Hetzner desde 26/06/2026) | Contratar no M7.4, com autorização | sim |
| I2 | Dockerfiles, compose de produção, TLS (Caddy) | Dev | `docker-compose.prod.yml`, Dockerfiles, Caddyfile; `make prod-smoke` | IMPLEMENTADO E VALIDADO LOCALMENTE (M7.1, 07/11/2026, aguardando revisão); TLS real só no M7.4 | Revisão; M7.4 | sim |
| I3 | Domínio HTTPS válido, sem `_` e sem porta | Cluster + Dev | Certificado; teste de 200 em menos de 5 s | DEPENDENTE DE CONFIGURAÇÃO | Registrar domínio e DNS | sim |
| I4 | Banco de produção no head `a3e8c5f1b7d2` (M8.6; antes `f2c7d9e4a6b8`, M8.5) | Dev | `alembic current` | Não existe; os bancos protegidos estão atrás do head | Criar e migrar (com autorização) | sim |
| I5 | Backup automático + teste de restauração | Dev | Restauração comprovada | DOCUMENTADO, MAS NÃO IMPLEMENTADO | Implementar (M7) | sim |
| I6 | Processos supervisionados (API + worker) com reinício automático | Dev | Config de supervisão | IMPLEMENTADO E VALIDADO LOCALMENTE (M7.1): `restart: unless-stopped`, healthchecks (worker pelo heartbeat), reinício após SIGTERM comprovado no smoke | Repetir na VPS (M7.4) | sim |
| I7 | Alerta externo (e-mail/Slack) para worker silencioso, 130429 e webhook parado | Dev | — | IMPLEMENTADO PARCIALMENTE (só `/system/status`) | Proposta | não (com acompanhamento humano nas primeiras 24 h) |

## 3. Conta e autorização da 360dialog

| ID | Requisito | Responsável | Evidência necessária | Status atual | Ação pendente | Bloqueia produção? |
|---|---|---|---|---|---|---|
| A1 | Tipo de conta definido (direta ou parceiro) | Cluster + 360dialog | Contrato/Hub; chamado 215476743122080 | PROVISÓRIO: o atendimento inicial (06/11/2026) disse **cliente direto**; falta a confirmação escrita do especialista | Arquivar a resposta escrita | sim |
| A2 | Canal criado e plano contratado (US$ 59/119/299) | Cluster | Hub | DEPENDENTE DA 360DIALOG | Contratar | sim |
| A3 | Chave da API gerada e guardada em cofre (aparece uma vez; uma nova revoga as outras) | Cluster | Registro de geração (sem o valor) | DEPENDENTE DA 360DIALOG | Gerar no momento do deploy | sim |
| A4 | Confirmação de como os webhooks da conta são autenticados (D10: Basic/headers, assinatura para cliente direto?) | 360dialog | Resposta por escrito (chamado 215476743122080) | PROVISÓRIO: o atendimento inicial recomendou HTTPS + Basic; a finalidade do segredo HMAC visto no Hub está em aberto com o especialista. Perfil do M1 inalterado; `D360_DIRECT_WEBHOOK_CONFIRMED=false` | Aguardar o especialista | sim |
| A5 | Termos do Marketing Messages API aceitos pelo admin do portfólio | Cluster | Hub/Meta | DEPENDENTE DA 360DIALOG | Aceitar | não (sem isso, `STRICT` recusa e nada é pago a mais) |
| A6 | Templates de marketing aprovados (pt_BR) | Cluster | `GET /v1/configs/templates` | DEPENDENTE DA 360DIALOG | Criar e aprovar | sim |
| A7 | Faixa do limite de 24 h conhecida e refletida em `MESSAGING_LIMIT_24H` | Cluster | Painel Meta/360dialog | DEPENDENTE DE CONFIGURAÇÃO | Conferir antes de cada campanha grande | sim |
| A8 | Verificação da empresa (sobe para 2.000) | Cluster | Business Manager | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE | Opcional | não |
| A9 | As 13 perguntas de `PERGUNTAS_SUPORTE_360DIALOG.md` | 360dialog | Respostas por escrito | EM ANDAMENTO: chamado 215476743122080 aberto pelo Victor; respostas iniciais a Q1, Q2 e Q4/Q5 registradas como PROVISÓRIAS | Aguardar o especialista e arquivar | sim (A4 e D8 dependem delas) |

## 4. Coexistência

| ID | Requisito | Responsável | Evidência necessária | Status atual | Ação pendente | Bloqueia produção? |
|---|---|---|---|---|---|---|
| C1 | Decidir se o número será coexistência | Cluster | Decisão registrada | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE | Decidir | sim |
| C2 | Teto de 20 msg/s respeitado | Dev | `WA_COEXISTENCE=true`, validação no boot/API | IMPLEMENTADO E TESTADO | — | não |
| C3 | Histórico de 6 meses sincronizado em até 24 h após o onboarding | Cluster | **Download no Hub (caminho principal, decisão de 06/11/2026)**; webhook `history` secundário | DEPENDENTE DA 360DIALOG; a resposta inicial do suporte sobre `history` para cliente direto diverge da documentação (aguarda especialista) | Planejar a janela do onboarding (`06_RUNBOOK_JANELA_24H.md`) | não para envio; sim para inbox histórica |
| C4 | Importação do histórico no Pulso (decisão D8 / M8) | Dev | `scripts/import_history.py`, `test_history_import_runner.py`, `test_history_report.py` | IMPLEMENTADO PARCIALMENTE: importador do formato canônico (M8.3) relatório técnico × provedor com consulta admin (M8.4), referências de mídia sem download (M8.5) agenda do app + echoes conferidos (M8.6), ensaio de 104 mil mensagens, recuperação e reconciliação por conversa (M8.7, aguardando revisão), testados com dados sintéticos; leitor do arquivo do Hub NÃO IMPLEMENTADO (HS2) | Ver HS1 a HS7; M7 e M9 | não para envio; ver HS1 a HS7 |
| C5 | Rotina de abrir o app a cada ≤ 13 dias; não desinstalar | Cluster | Responsável nomeado | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE | Nomear | sim (se for coexistência) |
| C6 | Cluster ciente das perdas (grupos, ver uma vez, temporárias, listas de transmissão) | Cluster | Aceite registrado | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE | Comunicar | sim (se for coexistência) |

## 5. Dados e consentimentos

| ID | Requisito | Responsável | Evidência necessária | Status atual | Ação pendente | Bloqueia produção? |
|---|---|---|---|---|---|---|
| D1 | Base com opt-in comprovado | Controlador | Origem do consentimento por contato | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE | Fornecer | sim |
| D2 | Regras de `opt_in` do CSV (13.5) | Dev | `tests/unit/test_csv_import.py` | IMPLEMENTADO E TESTADO | — | não |
| D3 | Opt-out por botão ou palavra → supressão global | Dev | `test_event_processor.py` | IMPLEMENTADO E TESTADO (só com o processador ligado) | Testar em homologação (etapa 8) | sim, até a etapa 8 passar |
| D4 | Política de retenção (decisão D19) | Controlador | Decisão escrita | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE | Decidir | sim |
| D5 | Expurgo automático. Bytes crus do webhook: já existe (`purge_raw_bodies`, com o processador ligado). Conversas, mensagens e contatos: `workers/retention.py` (M7) | Dev | `tests/integration/test_event_processor.py` (bytes); M7 (resto) | IMPLEMENTADO PARCIALMENTE | Implementar o M7 após a D19 | sim |
| D6 | Dados reais do sandbox (evento id 13) tratados conforme a D19 | Controlador | Decisão | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE | Decidir se apaga (exige autorização) | não |
| D7 | Candidatos a supressão revisados (D17) | Operação | `/suppression-candidates` | IMPLEMENTADO E TESTADO | Revisão operacional | não |

### 5.1 Histórico importado (M8)

Aqui a última coluna diz **qual etapa** o item bloqueia (A conexão, B captura, C processamento, D primeiro envio comercial; ver a seção 10), não o "primeiro envio" em geral.

| ID | Requisito | Responsável | Evidência necessária | Status atual | Ação pendente | Bloqueia produção? |
|---|---|---|---|---|---|---|
| HS1 | Proteção contra liberação administrativa indevida de contatos com evidência histórica de descadastro (`DELETE /contacts/suppressions/{id}` hoje não consulta o histórico). *Antes rotulado "D8" neste checklist; renomeado por colidir com a decisão D8 (e H1 já é etapa de homologação)* | Dev | Teste: liberar contato com candidato de descadastro pendente ou `already_suppressed` é recusado ou exige justificativa auditada | NÃO IMPLEMENTADO (registrado no M8.3, PLANO_M8 §16.5) | Implementar antes do go-live | sim — **D** (primeiro envio comercial); não bloqueia A, B nem C |
| HS2 | Leitor do arquivo do Hub (mapeamento para o formato canônico, inclusive "sincronização sem mensagens") | Dev + 360dialog | Amostra oficial do arquivo (Q4/Q16) e teste com ela, sem dado real no repositório | NÃO IMPLEMENTADO; formato do Hub NÃO VERIFICADO | Obter a amostra oficial | sim — **C** (processamento definitivo); não bloqueia A nem B |
| HS3 | Memória e desempenho com histórico volumoso (arquivo hoje lido inteiro na memória) | Dev | Ensaio do M8.7 (2 mil conversas, 100 mil mensagens) com tempo, pico de memória e retomada medidos | VALIDADO LOCALMENTE no M8.7 (07/11/2026, aguardando revisão): 104 282 itens em 359 s (≈ 291 msg/s), pico de 364 MB, retomada após SIGKILL equivalente (PLANO_M8 §20.1). Repetir no hardware da VPS (M7.5) | M7.5 | sim — **C**; não bloqueia A nem B |
| HS4 | Retenção e proteção dos dados reais do histórico (bytes em `history_import_raw` sem prazo, mensagens, relatórios) | Controlador | Decisão D19 escrita e aplicada aos dados do histórico | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE (ver D4) | Decidir a D19 | sim — **A, B e C** (nenhum dado real entra sem a proteção aprovada) |
| HS5 | Relatório de reconciliação **por conversa** (sem telefone nem texto) | Dev | Relatório testado com dados sintéticos | IMPLEMENTADO E TESTADO no M8.7 (aguardando revisão): `GET /admin/history-imports/{id}/conversations` e `--reconcile`; integridade técnica × provedor × não comprovável separadas (PLANO_M8 §20.3) | Revisão | sim — **C** |
| HS6 | Encerramento da importação por webhook (conclusão do provedor e eventos tardios) | Dev + Victor | Regra escrita e testada | DEPENDENTE DE DECISÃO; decidido: **definir no M9** | M9 | sim — **C** |
| HS7 | Procedimento de captura e preservação do arquivo original do Hub (download, SHA-256, guarda cifrada, backup) | Dev + Cluster | Runbook da janela de 24 h aprovado (`06_RUNBOOK_JANELA_24H.md` / PLANO_M8 §10) | DOCUMENTADO COMO PLANO; NÃO APROVADO. Cofre do arquivo original ainda não existe (`PLANO_M7_ONBOARDING.md` §3, item 5) | Aprovar o runbook; M7.2 (cofre) e M7.5 (ensaio) | sim — **A e B** |

## 6. Segurança

| ID | Requisito | Responsável | Evidência necessária | Status atual | Ação pendente | Bloqueia produção? |
|---|---|---|---|---|---|---|
| S1 | Segredos fora do git; `.env` com modo 0600 | Dev | `.gitignore`, permissões | IMPLEMENTADO | Repetir na VPS | sim (na VPS) |
| S2 | Basic forte (32+ caracteres) e HMAC/vínculo de canal | Dev | `tests/unit/test_config.py`, `test_webhook_auth.py` | IMPLEMENTADO E TESTADO | — | não |
| S3 | `JWT_SECRET` com 32+ caracteres em produção | Dev | Validação de boot | IMPLEMENTADO E TESTADO | Gerar na VPS | sim (na VPS) |
| S4 | Senha do admin forte; acesso à UI só por HTTPS | Cluster + Dev | — | DEPENDENTE DE CONFIGURAÇÃO | M7 | sim |
| S5 | Procedimento de rotação da chave 360dialog | Cluster + Dev | Runbook | DOCUMENTADO, MAS NÃO IMPLEMENTADO | Escrever o runbook | não |
| S6 | Trava de envio real (T11) | Dev | Ver T11 | IMPLEMENTADO E TESTADO (aguardando revisão) | Ver T11 | sim, até a revisão |

## 7. Financeiro

| ID | Requisito | Responsável | Evidência necessária | Status atual | Ação pendente | Bloqueia produção? |
|---|---|---|---|---|---|---|
| F1 | Forma de pagamento da 360dialog (Pix/boleto existe para o Brasil). Sem ela, mensagens de serviço acima das 1.000 gratuitas do mês **não são entregues** ("Free vs Billed Messaging") | Cluster | Hub → Billing | DEPENDENTE DA 360DIALOG | Configurar antes de qualquer atendimento por texto livre | sim |
| F2 | Moeda das mensagens (EUR/USD/INR; BRL via 360dialog NÃO VERIFICADO) — D9 | Cluster + 360dialog | Fatura/contrato | DEPENDENTE DA 360DIALOG | Confirmar | não (o custo real fica null) |
| F3 | `PRICE_*_USD` e `USD_BRL_RATE` atualizados (tabela Meta de 01/10/2026) | Dev + Cluster | `.env` revisado | DEPENDENTE DE CONFIGURAÇÃO | Revisar | não |
| F4 | Orçamento aprovado para a primeira campanha (≤ 250 contatos × preço de marketing BR) | Cluster | Aprovação | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE | Aprovar | sim |

## 8. Testes de homologação (Parte F do guia)

| ID | Requisito | Responsável | Evidência necessária | Status atual | Ação pendente | Bloqueia produção? |
|---|---|---|---|---|---|---|
| H1 | Etapa 1: portão de código | Dev | `make test`, `make lint` e `make fe-test` verdes + commit | `make test` (1612) e `make lint` verdes em 06/11/2026; `fe-test` não rodado; versão não commitada | Commit pelo usuário | sim |
| H2 | Etapa 2: banco e backup | Dev | `alembic current` + restauração | Não executado | — | sim |
| H3 | Etapa 3: boot fail-closed em produção | Dev | Log de boot + `/system/status` | Não executado | — | sim |
| H4 | Etapa 4: templates reais | Dev + Cluster | Tela de templates | Não executado | — | sim |
| H5 | Etapa 5: webhook real autenticado | Dev | Evento com o `auth_profile` correto, sem quarentena | Não executado (no sandbox: S1.4 ok) | — | sim |
| H6 | Etapa 6: processamento | Dev | `/admin/webhook-events` limpo | Não executado | — | sim |
| H7 | Etapa 7: envio unitário interno | Dev | `wamid` + `delivered` + `pricing` | Não executado (no sandbox também não) | — | sim |
| H8 | Etapa 8: opt-out e campanha interna | Dev + Cluster | Supressões + funil coerente | Não executado | — | sim |
| H9 | Etapa 9: piloto com 20 a 50 contatos | Cluster | Entregues/aceitas ≥ 90% | Não executado | — | sim |
| H10 | Etapa 10: primeira campanha real | Cluster | Funil igual ao painel (≤ 2%) | Não executado | — | — (é o próprio go-live) |

## 9. Autorização final

| ID | Requisito | Responsável | Evidência necessária | Status atual | Ação pendente | Bloqueia produção? |
|---|---|---|---|---|---|---|
| Z1 | Todos os itens "sim" acima resolvidos | Dev | Este checklist atualizado | Não | — | sim |
| Z2 | Aceite do controlador (consentimento, retenção, conteúdo) | Controlador | Registro escrito | Não | — | sim |
| Z3 | Autorização explícita do responsável técnico para o primeiro envio | Victor | Mensagem/registro | Não | — | sim |

## 10. Portões por etapa: coexistência e histórico

As quatro etapas são **separadas**. Uma pendência só bloqueia a etapa indicada; nem tudo que bloqueia o primeiro envio
comercial bloqueia a conexão do canal, e vice-versa.

### A. Conexão do canal em coexistência (onboarding do número no app)

A conexão continua **bloqueada** até estarem aprovados a infraestrutura mínima, a proteção dos dados e o procedimento de
captura. Conectar abre a janela de 24 h do histórico e faz dados reais chegarem: não há como desfazer.

| Requisito | Itens |
|---|---|
| Decisão de usar coexistência e responsáveis | C1, C5, C6 |
| Conta e webhook autenticado | A1 a A4, S2, S5 |
| Infraestrutura mínima (produção, HTTPS, banco no head, backup testado, supervisão) | I1 a I6, S1, S3, S4 |
| Proteção dos dados reais (decisão D19 aplicada, inclusive ao histórico) | D4, D5, HS4 |
| Procedimento de captura aprovado | HS7 |

**Não** bloqueiam a conexão: HS1 (etapa D), HS2, HS3, HS5, HS6 (etapa C).

### B. Captura e preservação do arquivo original do histórico

| Requisito | Itens |
|---|---|
| Etapa A concluída | — |
| Download dentro da janela, SHA-256 registrado, bytes guardados cifrados e no backup, sem processar | HS7, I5 |
| Proteção e retenção dos bytes | HS4 |

Não exige o leitor do Hub (HS2) nem o ensaio de volume (HS3): o arquivo original é preservado como veio e processado
depois.

### C. Processamento definitivo do histórico

| Requisito | Itens |
|---|---|
| Leitor definitivo do Hub, a partir do arquivo oficial | HS2 |
| Memória e desempenho com volume | HS3 |
| Reconciliação por conversa | HS5 |
| Encerramento da importação por webhook (M9) | HS6 |
| Proteção dos dados | HS4 |
| Contatos do app e echoes (M8.6) | C4 |

### D. Primeiro envio comercial

| Requisito | Itens |
|---|---|
| Todos os "sim" das seções 1 a 9 | Z1 |
| Proteção contra liberação administrativa indevida de supressão com evidência histórica de descadastro | **HS1** |
| Candidatos de opt-out do histórico revisados (nenhum pendente) | D7 |
| Consentimento comprovado, trava de envio revisada, homologação | D1, T11/S6, H1 a H10 |

## O Pulso está pronto para enviar uma campanha real hoje?

**Não.** O núcleo de envio e de recepção está implementado e testado: limitador, idempotência, receptor autenticado, processador, funil e status. Ainda assim, faltam condições objetivas, todas comprovadas acima:

1. **Não existe ambiente de produção** (I1 a I6). Não há VPS, Dockerfile, TLS, backup nem banco no head. Nenhum banco existente está no head das migrations.
2. **A conta 360dialog não existe ou não está definida** (A1 a A4, A6). O tipo de conta decide o perfil do webhook, e a D10 não foi confirmada.
3. **Nenhum envio real foi testado.** Nem no sandbox houve envio de template ou status (H7). A recepção só foi provada no sandbox, com um único evento (S1.4).
4. **Consentimento e retenção sem decisão** (D1, D4, D5).
5. **A trava global de envio real (T11/S6) foi implementada em 06/11/2026 e aguarda revisão.** Falta uma decisão sobre como as respostas serão atendidas (Inbox B12/F05 ou app Business em coexistência; relatório, 13.2).

O próximo passo seguro é o sandbox controlado (`PLANO_SANDBOX_CONTROLADO.md`), num banco temporário isolado, sem migrar `disparador_sandbox`, mediante as autorizações da seção 8 daquele plano.

## Última verificação

06/11/2026. Fontes: código do working tree, `make test` num banco temporário e a documentação oficial da 360dialog e da Meta (URLs no guia e no relatório, seção 8). Nenhuma resposta do suporte da 360dialog foi usada.
