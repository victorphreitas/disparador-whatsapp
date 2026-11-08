# Relatório de revisão do guia 360dialog do Pulso

| Campo | Valor |
|---|---|
| Documento revisado | `docs/auditoria/Pulso_360dialog_Guia_Completo_Sandbox_Producao (1).pdf` (11 páginas, 01/11/2026). Preservado, sem alteração |
| Documentos novos | `GUIA_360DIALOG_SANDBOX_PRODUCAO_ATUALIZADO.md`, `CHECKLIST_GO_LIVE_360DIALOG.md`, este relatório, `Pulso_360dialog_Guia_Completo_Sandbox_Producao_v2.pdf` e, na revisão 1, `PLANO_SANDBOX_CONTROLADO.md` e `PERGUNTAS_SUPORTE_360DIALOG.md` |
| Data | 06/11/2026 |
| Escopo | Só auditoria e documentação. Nenhum código, `.env`, banco, webhook externo ou credencial foi tocado |

## 1. Resumo executivo

O PDF de 01/11/2026 era correto como **plano**, mas está desatualizado como **retrato do sistema**. Ele dizia que a R2 (receptor seguro) e a R3 (processamento) não existiam. Hoje as duas existem, junto com M1 a M3, todas implementadas e testadas:

- R2: receptor seguro;
- R3/M2: processamento;
- perfis de autenticação por tipo de conta;
- limitador global de ritmo no Postgres;
- funil real e estado global.

O PDF também trazia um exemplo de `.env` que hoje **contraria** os padrões do código e propunha variáveis com outro significado. A principal: `WA_REAL_SEND_ENABLED`, que ainda **não existe**.

Na documentação oficial, quatro fatos novos importam:

- o sandbox pode emitir a chave com um **BSUID** que precisa ir em `recipient`, e a campanha do Pulso só envia por `to`;
- a coexistência tem ritmo **fixo de 20 msg/s** e um prazo de **24 h** para sincronizar 6 meses de histórico;
- utility dentro da janela é cobrado: a Meta data a mudança em 01/10/2026, e a 360dialog confirma a cobrança sem data (divergência na seção 13.1);
- a 360dialog documenta a assinatura `x-360dialog-signature` só para **parceiros**.

Veredito:

| Alvo | Decisão |
|---|---|
| Sandbox controlado | **GO condicionado** |
| Onboarding de produção | **NO-GO** |
| Primeiro envio real | **NO-GO** |

Justificativas na seção 12.

## 2. Estado atual confirmado (06/11/2026)

| Área | Estado | Evidência |
|---|---|---|
| Receptor de webhook (R2), 5 perfis, fail-closed | IMPLEMENTADO E TESTADO | `app/webhooks/auth.py`, `whatsapp.py`, `channel.py`; `tests/integration/test_webhook_receiver.py` (47 testes), `tests/unit/test_webhook_auth.py` (33), `tests/unit/test_webhook_direct.py` |
| Bytes crus (D11) | IMPLEMENTADO E TESTADO | migration `a7d3c9e2f184`, tabela `webhook_raw_bodies` |
| Processador (M2) | IMPLEMENTADO E TESTADO, desligado por padrão | `app/webhooks/processor.py`; `tests/integration/test_event_processor.py` (40); `event_processor_enabled: bool = False` (`app/core/config.py:166`) |
| Limitador global (M1b/M1b.1) | IMPLEMENTADO E TESTADO | migration `b4e8f1c2d9a7`; `tests/integration/test_throughput.py` |
| Funil e `/system/status` (M3) | IMPLEMENTADO E TESTADO | `app/services/funnel.py`, `app/services/system_status.py` |
| MM API + fallback controlado | IMPLEMENTADO E TESTADO | `app/providers/d360.py`; `tests/unit/providers/test_d360.py` |
| BSUID | IMPLEMENTADO PARCIALMENTE (recebe e casa; a campanha não envia por `recipient`) | `app/webhooks/parser.py:222,259`; `scripts/send_test.py:83`; `app/workers/sender.py` |
| Webhook do sandbox | Cadastrado em 02/11/2026 (1 de 25 da cota); 1 evento real recebido com Basic, sem assinatura | Memória S1.3/S1.4; evento id 13 em `disparador_sandbox` (contém dados pessoais, não exposto) |
| Envio no sandbox | NÃO VERIFICADO (nunca executado) | — |
| Bancos protegidos | Todos atrás do head | `disparador` = `c72b3f1e9a40`; `disparador_sandbox`, `disparador_e2e_tmp`, `disparador_test` = `f2c9b6d1e5a3`; head = `b4e8f1c2d9a7` |
| Inbox (B12/F05) e M4 a M9 (API de dados, Excel, painel, produção e retenção, importador de histórico, onboarding) | DOCUMENTADO, MAS NÃO IMPLEMENTADO | Arquivos ausentes: `read_models.py`, `routes/data.py`, `workers/retention.py`, `history_import.py`, `docker-compose.prod.yml`, Dockerfiles |

## 3. Afirmações desatualizadas do PDF

| # | O PDF dizia | Realidade (código) | Evidência |
|---|---|---|---|
| 3.1 | R2 (receptor seguro) não implementada | Implementada, com 5 perfis e fail-closed | `app/webhooks/auth.py`, commit `4d5f874` |
| 3.2 | R3 (processamento) não implementada | Implementada (M2), atrás de `EVENT_PROCESSOR_ENABLED` | `app/webhooks/processor.py` |
| 3.3 | `D360_WEBHOOK_SIGNING_SECRET`, `D360_PHONE_NUMBER_ID` e `D360_WABA_ID` "propostas, não implementadas" | Existem e são validadas no boot | `app/core/config.py:142-150` |
| 3.4 | `.env` com `D360_USE_MARKETING_MESSAGES_API=false` e `D360_MM_FALLBACK_TO_MESSAGES=false` | Padrão `true`/`true`, com `D360_MM_FALLBACK_ERROR_CODES` vazio, o que torna o fallback inerte. MM é desligado pelo código no sandbox | `.env.example:50-52`; `_use_marketing_messages` |
| 3.5 | Uma única forma de autenticar o webhook em produção | Dois perfis, parceiro (HMAC) e direto (vínculo de canal), escolhidos por `D360_CLIENT_TYPE` | `Settings.webhook_auth_profile` |
| 3.6 | Webhook guardado só como JSON (regra R2 temporária) | Bytes crus preservados (D11). O `CLAUDE.md` ainda tem a frase antiga | migration `a7d3c9e2f184` |
| 3.7 | Ritmo sem controle global | Vaga por número no Postgres; 19/s padrão, teto 20 com coexistência | `send_rate_slots` |
| 3.8 | Sandbox: chave por START e envio por número | Agora também pode vir **BSUID** para `recipient` | <https://docs.360dialog.com/docs/waba-messaging/sandbox> |
| 3.9 | Sem funil real | `GET /campaigns/{id}/funnel` com denominadores explícitos | `app/services/funnel.py` |

`docs/auditoria/MATRIZ_EVIDENCIAS.md` também está desatualizada em vários itens:

- item 2: sem processador;
- item 3: sem funil;
- item 7;
- item 22: diz 80 msg/s, quando o código usa 19/20 em coexistência;
- item 39: contatos sem `user_id`, quando hoje existe `contacts.wa_user_id`.

Recomenda-se atualizá-la. Este ciclo não a alterou.

## 4. Instruções antigas potencialmente perigosas

| # | Instrução do PDF | Risco | Correção no guia v2 |
|---|---|---|---|
| 4.1 | Copiar o exemplo de `.env` com MM e fallback `false` | Marketing sai por `/messages` com +7% sem necessidade | Exemplo novo com os padrões reais (Parte E.3) |
| 4.2 | Pôr `WA_REAL_SEND_ENABLED=false` no `.env` como proteção | **Falsa segurança**: o código não lê essa variável, e o envio real continua possível | Marcada como PROPOSTA; item bloqueante T11/S6. **Atualização (06/11/2026):** a T11 implementou a variável; agora o código a lê e o padrão `false` bloqueia |
| 4.3 | Gerar uma nova chave da API no Hub sem aviso | Revoga **todas** as chaves anteriores e derruba o ambiente em uso | Aviso explícito (Partes E.2 e H) |
| 4.4 | Cadastrar o webhook de produção com o mesmo script do sandbox | O script recusa produção de propósito; contorná-lo pularia a validação do perfil | Cadastro manual, como etapa 5 autorizada |
| 4.5 | Usar a cota do sandbox livremente | São 25 requisições **por conta**, recusadas inclusive; esgotada, só resta 429 | Orçamento de 5 a 6 requisições (D.3) |
| 4.6 | Assumir que produção sempre assina com HMAC | Conta direta: 401 em todo evento, ou, pior, desligar a checagem para "funcionar" | Perfil decidido pelo tipo de conta (D10); não afrouxar a validação |
| 4.7 | ngrok na 8000 com a API do sandbox | Nesta máquina a API do sandbox usa a 8001; o túnel errado não entrega | Nota em B5 e D.2 |
| 4.8 | Ligar coexistência sem planejar a janela | Perder o prazo de 24 h do histórico obriga a refazer o onboarding | E.4 + `06_RUNBOOK_JANELA_24H.md` |

## 5. Informações corretas preservadas

- Host e paths do sandbox (`waba-sandbox`, `/v1/messages`) e de produção (`waba-v2`, `/messages`).
- A chave do sandbox via START para 551146733492.
- A cota de 25 requisições.
- Os três templates do sandbox, inclusive a grafia `first_welcome_messsage`.
- O cabeçalho `D360-API-KEY` e o cadastro de webhook por `POST /v1/configs/webhook` com `headers.Authorization`.
- Os planos Regular, Premium e Higher Throughput: US$ 59/119/299 ou € 49/99/249.
- A sobretaxa de 7% do marketing por `/messages`.
- Os passos do Hub (canal, plano, QR da coexistência, chave), agora com os avisos de revogação.
- As duas perguntas abertas do PDF (titular do número; Cluster como remetente), que seguem abertas (B7/E1.3).
- A lista de referências, atualizada com as URLs novas (seção 8).

## 6. Mudanças

| Mudança | Onde |
|---|---|
| Legenda de 8 status aplicada a cada afirmação | Guia, todas as partes |
| Perfis de autenticação e respostas do receptor | Guia A.4 |
| Pré-condição de banco no head antes de qualquer teste no sandbox; na revisão 1, banco temporário isolado em vez de migrar `disparador_sandbox` | Guia D.3; `PLANO_SANDBOX_CONTROLADO.md` |
| Limitação de BSUID no envio de campanha | Guia D.4; checklist T10 |
| Assinatura: o que é oficial e o que não é | Guia D.6 |
| `.env` de produção só com variáveis existentes e propostas rotuladas | Guia E.3 |
| Fatos oficiais de coexistência (20 msg/s, 6 meses, 24 h, 13/14 dias, perdas) | Guia E.4 |
| Tabela de códigos de erro (Meta) × comportamento do Pulso | Guia E.5 |
| Preço de utility dentro da janela (revisado na seção 13.1) | Guia E.6; checklist T15 |
| Homologação em 10 etapas com critérios de aprovação e reprovação | Guia F |
| Solução de problemas com 18 sintomas | Guia G |
| Checklist de go-live em 9 seções | `CHECKLIST_GO_LIVE_360DIALOG.md` |

## 7. Evidências de código e testes

| Afirmação | Arquivo / função | Teste |
|---|---|---|
| Hosts fixos; produção ≠ sandbox; Basic forte; HMAC obrigatório para parceiro; regras do direto | `app/core/config.py` → `_validate_d360_webhook`, `webhook_auth_profile` | `tests/unit/test_config.py` |
| Basic, HMAC e mock token | `app/webhooks/auth.py` → `_verify_basic`, `_verify_signature`, `_verify_mock_token`, `authenticate` | `tests/unit/test_webhook_auth.py` |
| Vínculo de canal e quarentena | `app/webhooks/channel.py` (`PHONE_NUMBER_FIELDS`, `EXPECTED_OBJECT`) | `tests/unit/test_webhook_direct.py` |
| Commit antes do 200; 401/413/503 | `app/webhooks/whatsapp.py` | `tests/integration/test_webhook_receiver.py` |
| MM `STRICT`, fallback restrito, `RATE_DEFERRED` sem vaga, semântica 403/429 do sandbox | `app/providers/d360.py` → `send_template`, `_use_marketing_messages`, `_apply_sandbox_semantics` | `tests/unit/providers/test_d360.py` |
| Tabela de erros | `app/providers/errors.py` → `ERROR_TABLE` | `tests/unit/providers/test_errors.py` |
| Ritmo global e cerca | `app/workers/sender.py` → `_gate`; `app/providers/permits.py` | `tests/integration/test_throughput.py`, `tests/unit/test_rate_limit.py` |
| `unknown` nunca reenvia; reservas voltam à fila | `app/workers/sender.py` | `tests/integration/test_worker.py` |
| Processador: status monotônico, opt-out, 131026/131049/131050, BSUID | `app/webhooks/processor.py`, `parser.py` | `tests/integration/test_event_processor.py`, `tests/unit/test_webhook_parser.py` |
| Cadastro do webhook só no sandbox, com `--confirm` | `scripts/register_webhook.py` | `tests/unit/test_register_webhook.py` |
| `send_test.py` com `--to`/`--recipient` e vaga no Postgres | `scripts/send_test.py` | `tests/unit/test_send_test_script.py` |
| Funil e estado global | `app/services/funnel.py`, `system_status.py` | `tests/integration/test_funnel.py`, `test_system_status.py` |

Execução neste ciclo: `make test`, num banco temporário criado e apagado pelo próprio alvo. O resultado está na última verificação, no fim deste relatório.

## 8. Fontes oficiais (consultadas em 06/11/2026)

| # | URL | Conclusão |
|---|---|---|
| O1 | <https://docs.360dialog.com/docs/waba-messaging/sandbox> | Host e paths confirmados; máximo de 25 mensagens, recusadas inclusive; HTTP 429 depois; 3 templates (inventário "a confirmar" pela própria 360dialog); status `sent`/`delivered`/`read` enviados; **BSUID para `recipient`** quando o número não é compartilhado; não menciona assinatura |
| O2 | <https://docs.360dialog.com/docs/waba-messaging/webhook> | Nível do número (recomendado) > WABA; Basic via `headers`; 200 em até 5 s; reenvio por até 7 dias; HTTPS sem `_` e sem porta; não menciona assinatura |
| O3 | <https://docs.360dialog.com/docs/messaging-api/api-reference/webhooks> | `POST /v1/configs/webhook` (`url`, `headers`); `POST /waba_webhook` (`override_all`); não menciona HMAC |
| O4 | <https://docs.360dialog.com/partner/onboarding/webhook-events-and-setup/signature-validation> | `x-360dialog-signature`, HMAC-SHA256 do corpo com o platform secret do Partner Hub; exemplo em hex; não diz se clientes diretos recebem |
| O5 | <https://docs.360dialog.com/docs/resources/marketing-messages/onboarding-and-sending-messages.md> | `POST /marketing_messages`; `product_policy` = `STRICT` ou `cloud_api_fallback`; termos aceitos pelo admin do portfólio. Padrão de `product_policy` NÃO VERIFICADO (a página não diz); o Pulso sempre manda `STRICT` |
| O6 | <https://docs.360dialog.com/docs/get-started/pricing.md> | Planos € 49/99/249 ou US$ 59/119/299; assinatura só em EUR/USD; mensagens em EUR/USD/INR; +7% para marketing por `/messages` |
| O7 | <https://docs.360dialog.com/docs/hub/api-key.md> | Uma chave nova revoga todas as anteriores; aparece uma vez; com Partner Access ativo, quem gera é o parceiro |
| O8 | <https://docs.360dialog.com/docs/resources/phone-numbers/coexistence.md> | Abrir o app a cada 13 dias; `smb_message_echoes`; companions não suportados não geram webhook; não informa msg/s |
| O9 | <https://docs.360dialog.com/docs/hub/embedded-signup/coexistence-onboarding.md> | QR no app atualizado; sincronização opcional; **cliente direto baixa o histórico no Hub, cliente de parceiro não** |
| O10 | <https://docs.360dialog.com/docs/resources/wabas/messaging-limits.md> | 250 → 2.000 → automático; por portfólio; não se pede aumento manualmente |
| O11 | <https://docs.360dialog.com/docs/resources/phone-numbers/usernames-and-bsuid.md> | Formato `CC.` + até 128 caracteres; `recipient` para enviar; `to` prevalece; envio por BSUID desde o início de julho de 2026; 131062/131047/133010 |
| O12 | <https://developers.facebook.com/docs/whatsapp/throughput> | 80 mps por padrão; 1.000 automático; **coexistência fixa em 20 mps**; 130429 |
| O13 | <https://developers.facebook.com/docs/whatsapp/cloud-api/support/error-codes> | Orientações de 130429, 131026, 131049 (≥ 24 h), 131050 (não repetir), 131056, 131047, 132xxx, 131042, 368. A 131062 não está na página da Meta (vem da 360dialog, O11) |
| O14 | <https://developers.facebook.com/docs/whatsapp/pricing> | Por mensagem entregue; tabela de 01/10/2026; utility na janela passou a `regular` em 01/10/2026; 1.000 serviços grátis/mês; BRL na Meta desde 01/07/2026; moeda imutável |
| O15 | <https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-business-app-users> | 20 mps; 6 meses de histórico; prazo de 24 h; `history`/`smb_message_echoes`/`smb_app_state_sync`; ~14 dias sem uso desconecta; grupos não sincronizam |

**Divergências registradas:**

- **Prazo de uso do app:** a 360dialog diz 13 dias; a Meta, ~14 dias. O guia adota 13, o mais conservador.
- **131062:** está na doc da 360dialog, mas não na lista da Meta.
- **Página de coexistência da Meta:** o endereço antigo (`/docs/whatsapp/embedded-signup/onboarding-business-app-users`) responde 404; vale o novo (O15).
- **NÃO VERIFICADO:**
  - se o cadastro de webhook conta na cota do sandbox;
  - BRL nas mensagens via 360dialog;
  - assinatura para cliente direto;
  - o padrão de `product_policy`.

## 9. Dependências da 360dialog

1. **D10:** como os webhooks de um cliente **direto** são autenticados. Existe assinatura? Os `headers` cadastrados são sempre repassados?
2. **D8:** formato do arquivo de histórico baixado no Hub (coexistência, cliente direto).
3. **D9:** moeda da fatura de mensagens (BRL?) e como reconciliar com o `pricing` dos webhooks.
4. Confirmar se `POST /v1/configs/webhook` consome a cota do sandbox.
5. Códigos de erro do `/marketing_messages` que justificam fallback (para preencher `D360_MM_FALLBACK_ERROR_CODES`).
6. O inventário real de templates do sandbox (a própria página diz "a confirmar").
7. As perguntas de `360dialog-capacidades.md`, consolidadas com as novas em `PERGUNTAS_SUPORTE_360DIALOG.md` (13 perguntas, não enviadas).

Nenhum chamado foi aberto. Abrir exige a sua autorização.

## 10. Decisões abertas

| ID | Decisão | Dono |
|---|---|---|
| E1.1 / A1 | Cliente direto ou via parceiro | Cluster |
| E1.2 / C1 | Coexistência ou número novo | Cluster |
| E1.3 / B7 | Titular do número; Cluster como remetente | Cluster |
| E1.4 | Plano da 360dialog | Cluster |
| D19 | Retenção de webhooks crus e mensagens; destino do evento real id 13 | Controlador |
| D1 | Comprovação de opt-in da base | Controlador |
| I1 | VPS (`05_DEPLOY_DOCKER_VPS.md`) | Cluster |
| T11 | Aprovar a implementação da trava `WA_REAL_SEND_ENABLED` | Victor |
| D22.3 | (pendente do plano) | Victor |
| — | Autorizar o sandbox controlado em banco temporário isolado (`PLANO_SANDBOX_CONTROLADO.md` §8); a migração do `disparador_sandbox` deixa de ser necessária | Victor |

## 11. Riscos residuais

| Risco | Probabilidade | Impacto | Mitigação existente / proposta |
|---|---|---|---|
| Envio real acidental (provedor `d360` + campanha iniciada) | Baixa | Alto | T11 implementada (06/11/2026, aguardando revisão): sem `WA_REAL_SEND_ENABLED=true`, nada sai com provedor real |
| Perfil de webhook errado em produção | Média | Alto | Boot fail-closed + D10 + etapa 5 |
| Perder o prazo de 24 h do histórico na coexistência | Média | Médio | Runbook 06; importador M8 inexistente |
| Desconexão da coexistência por inatividade do app | Média | Alto | Responsável nomeado (C5); alerta proposto |
| `MESSAGING_LIMIT_24H` acima da faixa real | Média | Médio | Configuração manual conferida antes de cada campanha |
| Custo estimado divergente da fatura de utility | Baixa | Baixo | O código já cobra todo utility (conservador); T15 confirma com a fatura; o custo real fica null até a D9 |
| Dados pessoais no banco do sandbox sem retenção definida | Alta (já existem) | Médio | D19; não exportar |
| Documentação interna desatualizada (`CLAUDE.md`, matriz) induzindo erro | Média | Baixo | T16 |
| Contato só com BSUID (sem telefone) inalcançável por campanha | Baixa hoje, crescendo no 2º semestre de 2026 | Médio | T10 |

## 12. Próximos passos, em ordem

1. Você revisa estes documentos e decide sobre o commit.
2. Decide se autoriza o **sandbox controlado** pelo `PLANO_SANDBOX_CONTROLADO.md`: banco temporário isolado, sem migrar `disparador_sandbox`, com no máximo 6 requisições.
3. Cluster e controlador decidem A1, C1, E1.3, E1.4, D1 e D19.
4. Autorizar o chamado à 360dialog com as perguntas da seção 9.
5. Decidir o canal de atendimento (seção 13.2) e aprovar as pequenas correções propostas: T10 (BSUID), T11 (trava de envio), T14 (368), T15 (confirmação de utility), T16 (documentação interna).
6. M4 (API de dados e camada de leitura), Inbox (B12/F05), M7 (produção, backup, TLS e retenção) e M8 (importador de histórico, se houver coexistência).
7. Homologação de produção, etapas 1 a 10 do guia.

### Vereditos

| Alvo | Veredito | Justificativa | Evidência |
|---|---|---|---|
| **Sandbox controlado** | **GO condicionado** | Código pronto e testado para o perfil `d360_sandbox`; webhook já cadastrado e recepção comprovada. Revisado em 13.4: num **banco temporário isolado**, sem migrar `disparador_sandbox`, mediante as autorizações de `PLANO_SANDBOX_CONTROLADO.md` §8 e com no máximo 6 requisições | `test_webhook_auth.py`, `test_d360.py`, `test_register_webhook.py`; S1.3/S1.4; `alembic` do banco |
| **Onboarding de produção** | **NO-GO** | Tipo de conta, número, coexistência e plano não definidos; D10 sem resposta; sem infraestrutura para receber webhooks em HTTPS estável; o prazo de 24 h do histórico exige o ambiente pronto antes do QR | Checklist A1 a A4, C1, I1 a I6; O9, O15 |
| **Primeiro envio real** | **NO-GO** | Tudo acima, mais: nenhum envio real testado (H7), opt-in e retenção sem decisão (D1, D4), sem trava de envio real (T11), sem canal de atendimento definido (Inbox B12/F05 ou app Business; seção 13.2), sem backup (I5) | Checklist, seções 1, 2, 5 e 8 |

## 13. Revisão 1 da auditoria (06/11/2026, a pedido do Victor)

### 13.1 T15: preço de utility dentro da janela

**O que o relatório dizia:** "desde 01/10/2026, utility dentro da janela passou a ser cobrado", com base só na página da Meta (O14). O guia marcava o cálculo do Pulso como NÃO VERIFICADO e sugeria rever `PRICE_UTILITY_USD` e `FREE_SERVICE_MESSAGES_PER_MONTH`.

**Reverificação, em 06/11/2026.** Desta vez li o texto original das páginas da 360dialog, baixado em `.md`, e não um resumo:

| Fonte | Texto original | Leitura |
|---|---|---|
| 360dialog, "Free vs Billed Messaging" (<https://docs.360dialog.com/docs/get-started/pricing/free-vs-billed-messaging.md>) | Tabela, linha Utility, coluna Billed: "Outside the Free Entry Point Window, including inside the Customer Service Window". Também: "An open Customer Service Window allows businesses to send non-template messages but does not automatically make all messages free." | Utility é cobrado dentro da janela. **A página não traz data**, nem "última atualização" |
| 360dialog, "Pricing" (<https://docs.360dialog.com/docs/get-started/pricing.md>) | "Every category is billed unless delivered within a Free Entry Point Window." | Não trata da janela de atendimento nem traz data. Linka para tabelas da Meta "effective October 1, 2026" |
| Meta, "Pricing" (<https://developers.facebook.com/docs/whatsapp/pricing>) | Utility em resposta ao usuário, dentro da janela, ficou grátis a partir de 01/07/2025. `pricing.type` passou de `free_customer_service` para `regular` em 01/10/2026, quando a Meta retomou a cobrança de mensagens antes grátis, inclusive as de serviço acima da faixa gratuita | Cobrado desde 01/10/2026 |

**Divergência registrada:**

1. **Não há contradição sobre a regra atual**: as duas fontes dizem que utility dentro da janela é cobrado hoje.
2. A divergência está na **data e na rastreabilidade**:
   - a Meta data a mudança em 01/10/2026;
   - a 360dialog afirma a regra sem data, e a página principal de preços nem menciona a janela;
   - não há evidência de **quando a fatura da 360dialog** passou a aplicar a regra, nem em qual moeda (D9).
3. O relatório original atribuía a data só à Meta, mas a resumia como fato geral, inclusive na lista de "fatos novos" do resumo executivo. **Isso foi corrigido.**
4. Na primeira passada, as consultas foram resumos automáticos de páginas, e não texto original. Nesta revisão, as frases sobre preço foram conferidas no original.

**Impacto no código:**
- `app/services/pricing.py` → `price_for` cobra `PRICE_UTILITY_USD` em **todo** utility entregue, dentro ou fora da janela.
- O código **não** modela a Free Entry Point Window. Com isso, superestima, o que é conservador.
- Serviço: grátis até `FREE_SERVICE_MESSAGES_PER_MONTH` (1.000) no mês e cobrado depois, o que bate com as duas fontes.
- **Conclusão: a estimativa atual não subestima o custo de utility.** O que estava errado era a recomendação do guia de "rever" as variáveis, e ela foi corrigida.

**Evidência que resolve a T15**, nesta ordem:

1. O objeto `pricing` de um webhook de status **real**, de um utility entregue dentro de uma janela aberta: `billable=true`, `type=regular`, `category=utility`. Sai da homologação de produção, etapa 7. **O sandbox não serve**, porque não há cobrança real.
2. A linha correspondente na fatura da 360dialog, com moeda e valor.
3. A resposta escrita à pergunta Q9 (`PERGUNTAS_SUPORTE_360DIALOG.md`).

Status da T15: **IMPLEMENTADO E TESTADO** quanto à regra atual. A data de aplicação na fatura é **NÃO VERIFICADO**. Não bloqueia.

**Achado adicional (sem fonte nova):** a 360dialog diz que, sem forma de pagamento, mensagens de serviço acima da faixa gratuita **não são entregues**:

> "Once the free tier is exhausted, additional Service messages will not be delivered until a valid payment…"

Isso entra no checklist como condição de F1 (forma de pagamento) antes de qualquer atendimento por texto livre.

### 13.2 Inbox e M4: o que é requisito em cada estágio

**Correção prévia:** a auditoria chamou o M4 de "Inbox". No `PLANO_TRANSFORMACAO.md`, o M4 é a **API de dados e camada de leitura** (`read_models.py`, `routes/data.py`, `api_tokens.py`). A **Inbox** é a B12 (backend) e parte da F05 (frontend) em `docs/PROMPTS_CLAUDE_CODE_v1.2.md`. A D18 recomenda construir M2 + M4 e só reavaliar o Inbox da 360dialog depois do go-live.

A auditoria também trocou outros marcos:
- a retenção (`workers/retention.py`) é do **M7**, e não do M5;
- o importador de histórico é o **M8**, e não o M6;
- o M5 é o Excel e o M6 é o painel.

Todas as ocorrências foram corrigidas no guia, no checklist e neste relatório.

**Outra correção desta revisão:** o guia e o checklist diziam que não havia expurgo dos bytes crus. **Há:** o `EventProcessor.purge_raw_bodies` (`app/webhooks/processor.py`) roda a cada ciclo do processador e apaga bytes vencidos de eventos encerrados, preservando os de quarentena. O teste está em `tests/integration/test_event_processor.py`. O que falta é a retenção de conversas, mensagens e contatos (M7, D19). Corrigido no guia (Parte H e E.3), no checklist (D5) e no `CLAUDE.md`.

**O que já existe, sem Inbox (M2):**
- Respostas, echoes do app e histórico do webhook são gravados em `conversations`/`messages` (`app/services/inbound.py` → `apply_inbound`, `apply_echo`, `apply_history`).
- Opt-out por botão ou palavra suprime na hora.
- Desfechos por botão alimentam o funil.

**O que não existe:**
- nenhuma tela ou rota de leitura de conversas;
- nenhuma resposta por texto livre: `send_text` só existe em `app/providers/`, sem uso fora dela;
- **nenhuma rota para registrar desfecho ou venda manual**, então `manual_sales` fica sempre 0.

| Estágio | É requisito? | Justificativa | Status |
|---|---|---|---|
| **(a) Teste controlado** (sandbox; homologação, etapas 1 a 8, só com números internos) | **Não** | Quem responde é o próprio testador. A verificação é por `webhook_events`, `/admin/webhook-events`, funil e supressões, e tudo isso existe | Atendido pelo M2 e pelo M3 |
| **(b) Atendimento pelo app WhatsApp Business** (só com **coexistência**) | **Não é preciso Inbox no Pulso para responder**: o cliente responde e o atendente vê e responde no próprio app. O echo volta ao Pulso (`apply_echo`) | Exige: decisão C1 = coexistência; o app aberto a cada 13 dias ou menos (C5); companions suportados (Windows e WearOS não geram echo); **resposta à Q7** (custo das mensagens do app). Limitações aceitas por escrito: sem registro manual de venda ou desfecho no Pulso, e sem visão de conversas no Pulso | DEPENDENTE DE DECISÃO DO CONTROLADOR/CLIENTE + DEPENDENTE DA 360DIALOG (Q5, Q7) |
| **(c) Operação comercial completa** | **Sim** | Vendas são manuais e fora do funil técnico (D15b), mas não há como registrá-las. Sem coexistência, **não existe app**: resposta de cliente sem Inbox fica sem atendimento. O painel (M6) depende do M4 | DOCUMENTADO, MAS NÃO IMPLEMENTADO: Inbox B12/F05 + M4 (+ M6) |

**Bloqueios mantidos**, sem nenhum retirado:

1. **T13 continua bloqueando a operação comercial** em qualquer cenário.
2. **Para o piloto** (etapas 9 e 10):
   - **com coexistência:** o bloqueio só cai se a Cluster aceitar por escrito o atendimento pelo app, com as limitações acima, e se Q5 e Q7 tiverem resposta;
   - **sem coexistência:** a Inbox é **obrigatória** antes do piloto.
3. **Para o sandbox e as etapas 1 a 8**, a Inbox não é requisito. O sandbox nunca esteve bloqueado por ela, então nada mudou ali.

### 13.3 T10, T11, T14 e T15: prioridade, dependências e aceite (NÃO implementar nesta tarefa)

| Item | Prioridade | Depende de | Critérios de aceitação |
|---|---|---|---|
| **T11** — trava global de envio real (`WA_REAL_SEND_ENABLED`, PROPOSTA) | **P0**: antes de qualquer envio de produção. Para o sandbox é recomendável, não obrigatório, porque o sandbox já limita o destino ao número do START | Nenhuma | Variável nova em `Settings` e no `.env.example`, com comentário em português, padrão `false`. Com `false`, worker, fallback MM→`/messages` e `scripts/send_test.py` **não fazem POST** com provedor real: a linha fica na fila sem gastar tentativa e há um alerta em `/system/status`. O mock não é afetado. `/system/status` mostra o valor. Testes: os três caminhos bloqueados, com respx confirmando zero chamadas; com `true`, o comportamento atual se mantém; `make test` e `make lint` verdes |
| **T10** — campanha por BSUID | **P2**: antes do 2º semestre de 2026 em produção, ou se o sandbox emitir chave só com BSUID | Q11 do suporte (não bloqueia); regra de precedência da 360dialog (`to` prevalece) | O sender usa `recipient=contacts.wa_user_id` **só** quando não há telefone válido. Nunca envia `to` e `recipient` divergentes. A idempotência por `(campaign_id, contact_id)` se mantém. 131062 → `RECIPIENT_FATAL` (já mapeado). Testes de payload e do worker com respx |
| **T14** — erro 368 (conta restrita) | **P1**: antes da homologação de produção | Nenhuma | `368` em `ERROR_TABLE` como `ACCOUNT_FATAL`, com texto em português. A campanha pausa e gera alerta. Teste em `tests/unit/providers/test_errors.py` e no worker |
| **T15** — preço de utility | **P3**: só confirmação, sem código | Etapa 7 da homologação de produção; Q8/Q9 | Um webhook real com `pricing.type=regular` para utility na janela, mais a fatura. Se divergir de `price_for`, abrir uma correção específica |

Ordem proposta: **T11 → T14 → T10**. A T15 é só verificação.

**T11 — implementada em 06/11/2026 (aguardando revisão).** Como ficou:
- `WA_REAL_SEND_ENABLED` em `Settings`, padrão `false`. Ausente ou vazio = `false`; só `true`/`false` (sem distinção de maiúsculas); qualquer outro valor (`1`, `yes`, `on`, `sim`) recusa o boot, sem eco do valor.
- Vale para **todo** provedor que faz HTTP (`meta` e `d360`, **inclusive o sandbox** e o número de teste da Meta). Motivo: `is_sandbox` da Meta vem de `META_IS_TEST_NUMBER` (padrão `true`), então uma Meta de produção mal configurada escaparia de uma trava "só produção". Só o mock fica de fora.
- Camadas, todas lendo a config na hora: (1) `Sender.run_once` não reivindica nada com a trava fechada (sem `sending`, sem tentativa, sem giro da fila) e devolve o resto do lote se ela fechar no meio; (2) a porta (`_gate`, refeita depois de cada espera de vaga) devolve a linha antes da vaga do número e do `locked_at`; (3) `post_message` confere antes e depois da cerca de ritmo, imediatamente antes do `client.post`. Isso cobre worker, retentativas, fallback `/marketing_messages`→`/messages` e `scripts/send_test.py` (que recusa antes de criar o provedor, exit 2).
- Linha barrada: novo `ErrorKind.SEND_DISABLED`, tratado como "POST não começou" (igual ao `RATE_DEFERRED`): volta à fila sem gastar tentativa, sem supressão, sem `unknown`, sem falha e sem pausar a campanha.
- `/system/status` ganhou `real_send`: `api_config` (só a config da API) separado de `workers` (efetiva, do heartbeat: ativos permitidos, bloqueados, desconhecidos e se concordam), `held_ready` e um aviso em português.
- Fora do escopo: `set_webhook` (configuração, não envio) e `list_templates`.

### 13.4 Banco temporário isolado para o sandbox

Avaliação completa em `PLANO_SANDBOX_CONTROLADO.md` §2. Conclusão: **é viável e é a alternativa recomendada.**

- Os templates do sandbox não exigem chamada.
- O webhook mora na chave, não no banco.
- A migração a partir do zero é provada a cada `make test`.

O caminho `f2c9b6d1e5a3 → head` pode ser provado num clone **só de esquema**, sem dados pessoais.

Custo da alternativa:
- não há guarda automática; o procedimento é manual, com conferência do banco efetivo;
- `register_webhook.py` exige o banco `disparador_sandbox`. Se o túnel mudou de domínio, rodá-lo exige uma leitura do protegido.

Com isso, o veredito do sandbox muda de "GO condicionado à migração de `disparador_sandbox`" para **"GO condicionado às autorizações de `PLANO_SANDBOX_CONTROLADO.md` §8, sem migrar banco protegido"**.

## Última verificação

| Item | Data | Resultado |
|---|---|---|
| Código e migrations | 06/11/2026 | Leitura direta; head `b4e8f1c2d9a7` |
| `make test` | 06/11/2026 | **1612 passed** em 341 s, banco temporário (criado e apagado pelo alvo) |
| `make lint` | 06/11/2026 | ruff sem erros, 164 arquivos formatados, mypy sem problemas em 154 arquivos. `make fe-test` não foi executado neste ciclo |
| Documentação oficial (O1 a O15) | 06/11/2026 | Consultada; divergências na seção 8 |
| Suporte da 360dialog | — | Nada perguntado; nenhuma resposta usada |
