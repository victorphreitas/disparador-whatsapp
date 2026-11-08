# Preflight do sandbox — 06/11/2026

| Campo | Valor |
|---|---|
| Estado | Ambiente temporário **no ar**. **Nenhuma** chamada à 360dialog foi feita. O webhook não foi recadastrado e nenhum envio foi feito |
| Autorizações usadas | C1, C3, C4, C6, C7 (mensagem do Victor de 06/11/2026). C2 dispensado |
| Requisições à 360dialog nesta etapa | **0**. Diário: continua com 1 (cadastro de 02/11/2026) |
| Scripts de apoio (fora do repo) | Scratchpad da sessão, pasta `sbx/`: `sbx_exec.py` (guarda), `webhook_probe.py`, `tunnel.py` |

## Ambiente

| Componente | Estado |
|---|---|
| Banco temporário | `disparador_sbx_20261106_tmp`, com o marcador `disparador-sandbox-descartavel`, em `b4e8f1c2d9a7` (head). Admin de teste `sbx-admin@example.test`; a senha está só num arquivo 600 no scratchpad |
| API | `127.0.0.1:8003`; `/health` com `provider=d360`, `sandbox=true` e `db=ok` |
| Worker | 1 ativo; `rate_config_consistent=true`; sem erros no log |
| Túnel | ngrok `https://<domínio reservado do ngrok, fora do repositório>` → `127.0.0.1:8003`. Domínio reservado: subiu sem erro |
| Bancos protegidos | Só leitura. `disparador` em `c72b3f1e9a40`; `disparador_sandbox`, `disparador_e2e_tmp` e `disparador_test` em `f2c9b6d1e5a3`. Iguais ao início |

## Verificações obrigatórias

| # | Exigência | Evidência | Resultado |
|---|---|---|---|
| 1 | Só o destinatário autorizado pode receber | (a) Fila vazia: 0 campanhas, 0 contatos, 0 recipients, então o worker não tem o que enviar. (b) Na API não existe rota de envio; os únicos chamadores de `send_template`/`send_text` são o worker (fila de campanha) e o `scripts/send_test.py`. (c) A guarda recusa `send_test` sem `SBX_ALLOWED_TO`, com destino diferente, com dois destinos ou com `--text`; os 4 casos negativos foram testados com `echo` inofensivo. (d) O sandbox da 360dialog só entrega ao número do START | OK |
| 2 | O provider aponta só para o sandbox | A guarda confere, antes de cada processo: `wa_provider=d360`, `is_sandbox=True`, `d360_base_url=https://waba-sandbox.360dialog.io`, perfil `d360_sandbox` e direct `false`. O `/health` da API e o `worker_started` confirmam `d360`/sandbox | OK |
| 3 | Sem fallback nem retentativas automáticas | `MAX_SEND_ATTEMPTS=1` no worker e na API (sobrescrita do processo, conferida pela guarda). Marketing Messages desligado no sandbox (`_use_marketing_messages` exige `not is_sandbox`), então o fallback `/messages` não ocorre; além disso, `D360_MM_FALLBACK_ERROR_CODES` está vazio. O `httpx.AsyncClient` não tem retentativa de transporte. O `send_test.py` faz um único POST, sem laço. O template `disclaimer` é UTILITY. A listagem de templates no sandbox é a lista fixa (0 requisições) | OK |
| 4 | Identidade do banco antes da API e do worker | Guarda: `current_database()=disparador_sbx_20261106_tmp` e marcador presente, antes do `exec` de cada processo (registrado no log do worker) | OK |
| 5 | Webhook HTTPS + Basic sem expor credenciais | Payload sintético (status de `wamid.SBX.PREFLIGHT*`, sem dados reais). Local: sem Authorization 401, senha errada 401, Basic correto 200. Público (`https://<domínio reservado do ngrok, fora do repositório>/webhooks/whatsapp`): 401, 401, 200. No banco: 2 eventos, ambos com `auth_profile=d360_sandbox`, bytes crus gravados e SHA-256 conferindo | OK |

Outros resultados:
- `/system/status`: `scope=global`; `queue` toda zerada (`unknown=0`); `quarantined=0`; sem alertas; `coexistence=true`; `per_second=2.0` (valor do `.env.sandbox`, abaixo do teto).
- Templates sincronizados da lista fixa: `disclaimer`, `first_welcome_messsage` e `interactive_template_sandbox`, todos `en`, UTILITY e APPROVED.
- **Ruído esperado:** os 2 status sintéticos ficam `unmatched` e viram `orphan` depois de `EVENT_REMATCH_HOURS`. Na fase 5, descontar os dois.

## C9 — recadastro do webhook

- **URL de destino:** `https://<domínio reservado do ngrok, fora do repositório>/webhooks/whatsapp` (do `WEBHOOK_PUBLIC_URL` do `.env.sandbox`).
- **Necessidade provável: nenhuma.** O domínio é reservado e foi o mesmo que o túnel obteve agora.
- **O que não está provado:** a URL que está cadastrada hoje na 360dialog. Consultá-la seria uma chamada externa.
- **Prova gratuita:** a mensagem "oi" do testador (passo 4.1, 0 requisições). Se ela chegar com 200 e `auth_profile=d360_sandbox`, o cadastro está correto e a C9 fica dispensada. O mesmo evento mostra se o remetente vem com telefone ou com BSUID (D2).

## Passo 4.1 — webhook de entrada real (0 requisições)

Autorizado pelo Victor em 06/11/2026: só o teste de entrada, sem envio e sem recadastro.

| Verificação | Evidência | Resultado |
|---|---|---|
| Linha de base | Sintéticos: ids 1 e 2. Ao registrar a linha de base (22:55:24 UTC), o maior id já era **3**: o evento real chegou às 22:53:56 UTC, antes do registro | Evento novo = id 3 |
| Origem e HTTPS | Inspetor local do ngrok: `POST /webhooks/whatsapp` às 19:53:56 (BRT), de um IP externo de nuvem (não da máquina local), com `Authorization` presente, resposta **200** em ~14 ms | OK |
| Perfil | `auth_profile=d360_sandbox` | OK |
| Persistência | Bytes originais gravados; SHA-256 confere com o evento; expiração no futuro; `attempts=0`; sem erro; sem quarentena | OK |
| Processamento | Processado 0,86 s depois do recebimento: `wa_events.kind=inbound`, `result=applied`; 1 contato, 1 conversa e 1 mensagem (`direction=in`, `type=text`), sem campanha (correlação `none`), sem revisão; 0 supressões | OK |
| Conteúdo | Corpo do texto igual a "oi" (comparação booleana, sem exibir); remetente com telefone (só dígitos) **e** BSUID (`user_id`) no payload; contato gravado com `wa_id` e `wa_user_id` | OK |
| Estado geral | `/system/status`: `pending=0`, `quarantined=0`, `queue.unknown=0`, sem alertas, 1 worker ativo. Os 2 `unmatched` são os sintéticos | OK |

Conclusões:
- **O cadastro do webhook na 360dialog aponta para a URL atual, com o Basic correto. A C9 é desnecessária.**
- **D2:** o remetente tem telefone; o envio futuro pode usar `--to` e a campanha (4.3) segue viável.
- Requisições à 360dialog: continuam **0** nesta etapa.

## Passo 4.2 — primeiro envio (`send_test`, template `disclaimer`/`en`)

Autorizado pelo Victor em 06/11/2026: exatamente 1 POST. O Victor confirmou o recebimento no WhatsApp.

| Verificação | Evidência | Resultado |
|---|---|---|
| Tentativa capturada no arquivo | `send_output.txt` (criado 20:05:48 BRT): guarda **recusou** ("destino não é o remetente do 'oi'"), `exit=2`, **sem POST**. Uma linha `exit=127` foi anexada às 20:10:31 (comando não encontrado; sem POST) | 0 POST |
| Envio bem-sucedido | **Proveniência parcialmente desconhecida** até o Victor esclarecer o comando usado. Não está no arquivo: saiu de uma execução às ~20:08:27 BRT, que tomou a vaga do número no **banco temporário** às 23:08:26.95 UTC. **Código HTTP não capturado**: nenhum valor é atribuído | Tecnicamente validado (aceite do Victor, 06/11/2026); proveniência em aberto |
| `wamid` | 1 `wamid` distinto em todos os status; formato `wamid.HBgN…`, 62 caracteres | Válido |
| Destinatário | `recipient_id` dos status = `wa_id` do remetente do "oi" (comparação booleana) | Correto |
| Status recebidos | `sent` (23:08:36), `delivered` (23:08:36, recebido **2 vezes** com corpo idêntico), `read` (23:08:40); 4 POSTs da 360dialog pelo túnel, todos 200 | OK |
| Autenticação e persistência | Ids 4, 5 e 7 com `auth_profile=d360_sandbox`, bytes crus e SHA-256 conferindo, `attempts=0`, sem erro e sem quarentena. A cópia repetida do `delivered` foi deduplicada (`is_new=False`, consumiu o id 6 da sequência sem gravar) | OK |
| Processamento | Processados em 0,7–1,3 s; os 3 com `result=unmatched`, porque o `send_test` não grava mensagem (esperado; ver abaixo). Viram `orphan` após `EVENT_REMATCH_HOURS` | Esperado |
| Preço no webhook | `pricing`: `type=regular`, `category=utility`, `billable=true`, `PMP`, enviado dentro da janela de atendimento aberta pelo "oi". **Indício** para a T15 (utility cobrado dentro da CSW), mas do sandbox, não da fatura | Registrado |
| Saúde | `/system/status`: 1 worker ativo, `pending=0`, `quarantined=0`, `queue` zerada, `unknown=0`, sem alertas, sem 130429; API, worker e túnel no ar; banco com marcador, no head | OK |

`scripts.send_test` **não persiste** mensagem, contato nem vínculo com campanha: só toma a vaga em `send_rate_slots`. A ausência no funil e os `unmatched` não são falha deste teste.

Requisições à 360dialog: **ao menos 1** neste passo (o envio com `wamid`). Uma tentativa sem sucesso fora da guarda não deixaria rastro local, então a contagem não é exata. Cota: **estimativa**, não quantidade exata. Ao menos 2 de 25 usadas no pior caso (cadastro de 02/11 + este envio); **restam no máximo 23**.

Nota de privacidade: o `wamid` é base64 e contém o telefone do destinatário. Durante a auditoria um `wamid` completo apareceu numa saída de ferramenta da sessão (não em documento). Daqui em diante, todo `wamid` é mascarado.

## Passo 4.3 — preparação da campanha de 1 contato (NÃO executada)

### Trava de homologação no banco temporário

Gatilhos PL/pgSQL **só** em `disparador_sbx_20261106_tmp` (o script aborta em qualquer outro banco ou sem o marcador). Não são migration, não mudam o código e somem com o banco (C8). Script: `sbx_guard_triggers.sql` no scratchpad.

- `sbx_guard_config.allowed_contact_id` = o único contato com mensagem de entrada (o remetente do "oi").
- `max_authorizations` começa em **0** (desarmada). O envio só é possível depois de armar com 1, explicitamente.
- `campaign_recipients`, antes de cada INSERT ou UPDATE:
  1. outro contato não pode ir para `queued`, `sending` ou `deferred`;
  2. `attempts > 1` é recusado. Isso cobre o reagendamento de 131049, que o `MAX_SEND_ATTEMPTS=1` **não** cobre (`sender.py`, ramo `DEFER_24H`);
  3. cada autorização de POST (`locked_at` preenchido) é contada em `sbx_guard_authorizations`, e acima do limite é recusada. Como o `locked_at` é gravado com commit **antes** do HTTP (regra 4), a recusa impede o POST.
- `contacts`: o telefone do contato autorizado não pode mudar.

Autoteste numa transação desfeita (`ROLLBACK`), depois conferida sem resíduo:

| Caso | Esperado | Obtido |
|---|---|---|
| T1 outro contato → `queued` | recusado | recusado |
| T2 `attempts=2` | recusado | recusado |
| T3 desarmada: autorização de POST | recusado | recusado |
| T4a armada (1): 1ª autorização | aceito | aceito |
| T4b armada (1): 2ª autorização | recusado | recusado |
| T5 trocar o telefone do autorizado | recusado | recusado |

### Campanha preparada

- Campanha 1, `draft`, `d360`, janela 00:00–23:59 (os dias seguem `SEND_WINDOW_DAYS`: **domingo não envia**).
- CSV com 1 linha, montado a partir do banco, sem passar pelo chat: o telefone do contato do "oi". Com `opt_in=sim`, o contato ficou `opted_in` (origem `campaign:1:recipients.csv`). A primeira carga, sem a coluna, foi recusada com `NO_OPT_IN`, como manda a regra.
- 1 recipient: contato autorizado, `draft`, `attempts=0`, sem `locked_at`, sem `wamid`, template `disclaimer`/`en` (UTILITY, `/messages`).
- Fila: 0 linhas de outro contato e 0 em `queued`, `sending`, `deferred` ou `unknown`. 0 supressões. 0 mensagens de saída.
- Estimativa: 1 entrega, US$ 0,0068 no máximo. Funil na linha de base: `eligible=1`, tudo mais 0.
- Linha de base: maior id em `webhook_events` = **7**.

### Como a saída será registrada

Aceite com `wamid`: `_mark_sent` grava, na mesma transação:
- o recipient `sent` com `wamid`, `sent_at` e `endpoint_used`;
- uma linha em `messages` (`direction=out`, `origin=api`, `type=template`, `campaign_recipient_id` = o recipient, mesmo `wamid`, `status=pending`).

Os status chegam pelos webhooks e casam pelo `wamid`. Só avançam (regra 6).

### Validação depois do envio

Script `postcampaign_check.sql` (com `-v baseline=7`), com `wamid` sempre mascarado:
- trava: autorizações = 1;
- recipient: `attempts=1`, `sent`, `delivered` e `read` com data, sem erro;
- 1 mensagem de saída ligada ao recipient, com o mesmo `wamid`;
- eventos de status com `result=applied` (agora casam);
- novos eventos: autenticados `d360_sandbox`, bytes conferindo, sem quarentena, sem erro, todos processados.

Funil esperado: `eligible=1`, `accepted=1`, `delivered=1` (confirmado), `read_min=1`, `not_accepted` todo 0.

### Delivered duplicado

1. **Natural:** se a 360dialog repetir o `delivered`, `delivered_keys` continua 1, e `delivered=1` e `delivered_at` não mudam.
2. **Provocado, só local (0 requisições):** `dedupe_replay.py` reenvia ao webhook **local**, com Basic:
   - (a) os bytes idênticos do `delivered`: espera 200 e `is_new=False`;
   - (b) o mesmo JSON com outra formatação, ou seja, outros bytes: espera 200, um evento novo e o `wa_event` deduplicado pela `event_key`.

   Depois, o funil e `delivered_keys` precisam continuar em 1.

## Passo 4.3 — campanha de 1 contato (EXECUTADA em 06/11/2026)

Autorizada pelo Victor: uma única campanha, só para o próprio WhatsApp.

**Opt-in sintético.** O opt-in do contato (`opted_in`, origem `campaign:1:recipients.csv`) foi criado manualmente, pelo CSV da homologação, **só para este teste**. É dado sintético do banco temporário, não é consentimento de produção, e some com o banco (C8).

### Pré-checagem (23:53:06 UTC, sexta-feira 20:53 BRT)

| Item | Resultado |
|---|---|
| Banco e marcador | `disparador_sbx_20261106_tmp` / `disparador-sandbox-descartavel` |
| Campanha | id 1, `draft`, `d360`, `recipients_version=1`, `config_version=0` |
| Destinatário | exatamente 1: o contato autorizado (remetente do "oi"), `draft`, `attempts=0` |
| Template | `disclaimer` / `en` / UTILITY / APPROVED |
| Janela | sexta-feira está em `SEND_WINDOW_DAYS`; 20:53 dentro de 00:00–23:59 |
| Fila e trava | 0 outros contatos; 0 autorizações; trava desarmada (0) |

### Execução

| Hora (UTC) | Ação | Resultado |
|---|---|---|
| 23:53:15.340 | Armar a trava (`max_authorizations=1`), com a condição "1 recipient e 0 autorizações" | `UPDATE 1` |
| 23:53:15.364 | `POST /campaigns/1/start` | HTTP 200, `running` |
| 23:53:18.999 | Worker: `POST https://waba-sandbox.360dialog.io/v1/messages` | **HTTP 200**; `wamid` recebido; latência 1974 ms |
| 23:53:22.287 | Campanha → `completed` | — |
| 23:53:23.490 | Desarmar a trava (`max_authorizations=0`) | 1 autorização consumida; nenhuma outra possível |

**POSTs à 360dialog nesta campanha: exatamente 1.** O log do worker tem uma única linha `HTTP Request: POST` em todo o processo, e o log da API, nenhuma. O recipient terminou com `attempts=1` e `deferred_count=0`, sem erro, `endpoint_used=messages`. Total no sandbox: **ao menos 3 de 25** no pior caso (a cota exata segue não verificada).

### Webhooks (ids > 7)

| id | Recebido (UTC) | Status | Auth | Processamento |
|---|---|---|---|---|
| 8 | 23:53:21.23 | `sent` | `d360_sandbox`, 200 | `ignored_regression`: o recipient já estava `sent` pelo aceite, e o status não regride nem duplica (regra 6) |
| 9 | 23:53:21.41 | `delivered` | `d360_sandbox`, 200 | `applied` |
| 10 | 23:53:55.83 | `read` | `d360_sandbox`, 200 | `applied` |

Todos com bytes crus e SHA-256 conferindo, sem erro, sem quarentena e processados. A 360dialog **não** repetiu o `delivered` desta vez.

### Mensagem de saída

1 linha em `messages`: `direction=out`, `origin=api`, `type=template`, `campaign_recipient_id=1`, mesmo `wamid` do recipient, `status=read`. O recipient tem `sent_at`, `delivered_at` e `read_at` preenchidos, `pricing_category=utility` e `billable=true`.

### Funil (`GET /campaigns/1/funnel`)

| Métrica | Valor |
|---|---|
| `simulated` | false |
| elegíveis | 1 |
| aceitas | 1 (taxa 1,0) |
| entregues (confirmadas) | 1 (taxa 1,0) |
| leitura mínima | 1 (taxa 1,0) |
| respostas / opt-out | 0 / 0 |
| não aceitas (failed / unknown / waiting / cancelled) | 0 / 0 / 0 / 0 |
| não entregues (failed / rescheduled / pending) | 0 / 0 / 0 |
| excluídas (skipped / suppressed) | 0 / 0 |
| entrega inferida / revisão | 0 / 0 |
| custo estimado | US$ 0,0068; `billable_reported=1` |
| custo real | `null` (`pending_d9`), sem o estimado mostrado como real |

### Deduplicação do `delivered` (reprodução local, 0 requisições)

| Caso | HTTP | Receptor | Processador | Efeito |
|---|---|---|---|---|
| (a) bytes idênticos | 200 | `is_new=False` (consumiu o id 11 sem gravar) | — | nenhum |
| (b) mesmo JSON com outra formatação | 200 | evento novo id 12 (`d360_sandbox`) | `duplicates=1`, nenhum `wa_event` novo | nenhum |

Antes e depois da reprodução: `delivered_keys=1`; `delivered_at` igual (23:53:20 UTC); funil com aceitas 1, entregues 1 e leitura 1.

### Estado final

- Worker: 1 ativo, sem erros. `/system/status`: `pending=0`, `quarantined=0`, fila zerada, `unknown=0`, sem alertas, sem 130429.
- Supressões: 0. Recipients: 1.
- Trava: desarmada, com 1 autorização registrada.
- Bancos protegidos inalterados.
- O SAIR e a resposta citada **não** foram executados.

**Confirmação visual (Victor, 06/11/2026):** a segunda mensagem `disclaimer/en` chegou ao WhatsApp às 20:53 BRT, correspondente à campanha 1. A captura mostra também a mensagem das 20:08 (`send_test`). **Homologação da campanha de 1 contato: APROVADA.**

## Segurança: chave do sandbox exposta (06/11/2026)

O Victor identificou que uma captura de tela do WhatsApp mostra a chave de API do sandbox inteira. **A chave é tratada como exposta.** O valor não aparece em nenhum documento, log ou resposta desta homologação.

### O que a documentação oficial diz (lido em 06/11/2026)

| Fonte | Conteúdo relevante |
|---|---|
| Página *Sandbox* (`docs.360dialog.com/docs/get-started/sandbox.md`) | A chave é obtida mandando `START` ao número do sandbox; a resposta diz "Your new api-key is…". Cada chave tem um destinatário fixo. "You can change your webhook URL at any time." Limite de 25 mensagens: "Every request that reaches the messaging API counts". **Não descreve revogação, substituição nem expiração da chave do sandbox.** |
| Página *API Keys* (Hub) | "Generating a new API key will revoke all existing API keys". Vale para canais de **produção** no Hub, **não** para o sandbox |
| Assistente da documentação (resposta gerada por IA, não é fonte oficial) | Confirma que a documentação do sandbox não diz se um novo `START` revoga a chave antiga, preserva o webhook ou zera a cota |

**Conclusão: a forma de revogar a chave do sandbox NÃO ESTÁ DOCUMENTADA.** O procedimento do Hub não é aplicado ao sandbox.

### Risco da chave exposta

Quem tiver a chave pode:
- mandar até o restante da cota de mensagens, mas só para o destinatário fixo (o próprio Victor);
- **trocar a URL do webhook**. Com isso passaria a receber as mensagens que o Victor mandar ao número do sandbox, e o nosso webhook pararia de recebê-las.

A chave não dá acesso à produção, ao Hub nem ao Basic do webhook.

Sinal de abuso: um evento esperado (o "oi", por exemplo) deixar de chegar ao nosso túnel.

### Procedimento proposto (NÃO executado; cada passo com autorização)

| # | Passo | Chamadas externas | Observação |
|---|---|---|---|
| R0 | Apagar ou recortar a captura onde ela foi compartilhada; nada de reenviá-la | 0 | Imediato, pelo Victor |
| R1 | Perguntar ao suporte (chamado 215476743122080 ou novo): como revogar a chave do sandbox; se um novo `START` revoga a anterior; se o webhook é mantido; se a cota é zerada (Q14) | 0 | Resposta por escrito |
| R2 | Enquanto não houver resposta, só usar testes de entrada (0 requisições) e verificar que eles chegam ao nosso webhook | 0 | A chegada prova que o webhook não foi trocado |
| R3 | Para obter outra chave: o Victor manda `START` do mesmo WhatsApp. **Não capturar a tela** com a chave; copiar direto para o `.env.sandbox` com um editor, sem colar em chat | 0 (mensagem do Victor) | Se a nova chave vier só com BSUID, o envio por campanha fica bloqueado (T10) |
| R4 | Atualizar `D360_API_KEY` no `.env.sandbox`, pelo Victor ou com autorização explícita; parar e subir API e worker de novo (processos rodando guardam a chave antiga) | 0 | A guarda confere que a chave existe; a impressão digital (`number_key`, hash) deve mudar, e só o hash é exibido |
| R5 | Teste de entrada ("oi"): se chegar, o webhook continua valendo para a nova chave | 0 | Se não chegar: `register_webhook --check` (0) e `--confirm` (1), com autorização |
| R6 | Opcional: 1 chamada com a chave **antiga** para provar a revogação (espera 401) | 1, na cota da chave antiga | Exige guardar a chave antiga por minutos num arquivo 600, depois apagá-lo. Sem resposta do suporte, é a única prova |

Consequências no código: o `number_key` do limitador é derivado do hash da chave. Com uma chave nova, nasce uma nova linha em `send_rate_slots`, o que não tem impacto. O Basic do webhook **não** foi exposto e não precisa trocar.

## Passo 4.4 — resposta citada (preparado; aguarda o Victor)

- O Victor responde pelo WhatsApp **citando a mensagem das 20:53** (a da campanha). Citar a das 20:08 não correlaciona com a campanha, porque o `send_test` não gravou mensagem de saída.
- Linha de base: maior id em `webhook_events` = **12**; recipient `read`, sem resposta; 0 desfechos; 0 supressões; 1 mensagem de entrada e 1 de saída.
- Verificação: `reply_check.sql -v baseline=12`, cobrindo HTTPS/Basic/perfil, bytes, processamento, `context.id` presente no payload e gravado em `messages.context_wamid`, igualdade com o `wamid` da campanha (booleano), `correlation=strong`, `campaign_recipient_id=1` e `replied_at`.
- Esperado no código (`inbound.apply_inbound`): correlação **forte** pelo `context.id`; `replied_at` preenchido. Texto livre não gera desfecho, então o funil deve ficar com respostas 1 e sem desfecho 1. Aceitas, entregues e leitura continuam em 1.
- Idempotência: `replay_event.py <id>` reenvia ao webhook local os bytes idênticos e outra formatação (0 requisições).

## Passo 4.5 — opt-out (preparado; aguarda o Victor)

- Palavras efetivas (`Settings` com `.env.sandbox`): `SAIR`, `PARAR`, `STOP`, `CANCELAR`, `DESCADASTRAR`. A comparação é da mensagem **inteira**, depois de tirar acento e pontuação, juntar espaços e passar para maiúsculas (`reply_rules.normalize_keyword`). "Quero sair" não conta.
- Comando: mandar só **`SAIR`**, sem citar mensagem (texto livre; citar também funciona).
- Esperado (`contacts.opt_out`): contato `opted_out`, supressão `opt_out`/`keyword`, auditoria `contact.opt_out`, resultado `…_opt_out`. Idempotente: repetição não cria segunda supressão.
- Impedimento de novo envio, sem envio externo:
  1. a trava continua desarmada (0 autorizações livres);
  2. `find_suppression` e `opt_in_status` são os mesmos predicados que o portão do sender usa (`sender.py`: recusa `SUPPRESSED` antes do POST). Serão conferidos numa leitura sem escrita;
  3. testes de integração já existentes: `test_suppression_applies_before_the_next_send` e `test_duplicate_opt_out_is_one_suppression`, rodados no banco de teste isolado.

### Resultado do passo 4.4 — resposta citada (EXECUTADO em 07/11/2026, 00:06 UTC)

O Victor respondeu "ok" com "Responder" na mensagem da campanha das 20:53.

| Verificação | Evidência | Resultado |
|---|---|---|
| Webhook | Evento 13; `POST /webhooks/whatsapp` vindo de IP de nuvem externo, com `Authorization`; HTTP 200; `auth_profile=d360_sandbox` | OK |
| Persistência | Bytes crus gravados; SHA-256 confere; sem erro; sem quarentena | OK |
| Processamento | `wa_events`: `inbound` / `applied` / `strong` / recipient 1; worker com `applied=1` | OK |
| ID citado | `context.id` presente no payload e gravado em `messages.context_wamid` (`wamid.HB…`). **Igual ao `wamid` do recipient 1 e da mensagem de saída da campanha** (comparação booleana) | OK |
| Correlação | Mensagem de entrada com `correlation=strong`, `campaign_recipient_id=1` e sem revisão; corpo igual a "ok" (booleano). Não é palavra de opt-out | OK |
| Recipient | `replied_at` preenchido (depois de `read_at`); sem desfecho, porque texto livre não gera; sem entrega inferida (a entrega já estava confirmada) | OK |
| Funil | aceitas 1; entregues 1; leitura 1; **respostas 1 (taxa 1,0)**; sem desfecho 1; interesse, rejeição e opt-out 0; correlação fraca 0; revisão 0 | OK |
| Sem efeito indevido | Status do recipient continua `read`; 1 mensagem de saída; 0 supressões; contato `opted_in`; trava em 0/1 | OK |

Idempotência (replay local, 0 requisições):

| Caso | HTTP | Receptor | Processador |
|---|---|---|---|
| (a) bytes idênticos | 200 | `is_new=False` (consumiu o id 14 sem gravar) | — |
| (b) outra formatação | 200 | evento 15 (`d360_sandbox`) | `duplicates=1` |

Antes e depois: `wa_events` = 10; mensagens de entrada = 2; `replied_at` igual; desfechos = 0; `unread_count` = 2. O funil não mudou.

### Resultado do passo 4.5 — opt-out por mensagem recebida (EXECUTADO em 07/11/2026, 00:09 UTC)

O Victor mandou só `SAIR`, sem citar mensagem.

| # | Verificação | Evidência | Resultado |
|---|---|---|---|
| 1 | Webhook | Evento 16; IP de nuvem externo; `Authorization` presente; HTTP 200; `auth_profile=d360_sandbox`; bytes e SHA-256 conferindo; sem quarentena | OK |
| 2 | Processamento | `wa_events`: `inbound` / `applied` / `weak_opt_out`. Corpo igual a `SAIR` (booleano); sem `context` | OK |
| 3 | Supressão | **Exatamente 1**: `reason=opt_out`, `source=keyword`, telefone igual ao do contato autorizado (booleano), nota apontando o `wa_event` de origem. Contato `opted_out`, com `opted_out_at` | OK |
| 4 | Auditoria | 1 `contact.opt_out` para o contato autorizado; `source=keyword`, `reason=opt_out`; `suppression_id` = a supressão criada; sem usuário (automático) | OK |
| 5 | Inelegibilidade | Validação com o código do app numa transação **desfeita**: o portão do sender recusaria antes do POST (`find_suppression` encontra; contato não está `opted_in`); `import_recipients` com `opt_in=sim` deu `valid=0`, `skipped=1`, motivos `NO_OPT_IN` e `SUPPRESSED`, e o contato continuou `opted_out` (opt-out vence o CSV). Além disso, a trava continua desarmada (0/1) | OK |
| 6 | Idempotência | Replay local: bytes idênticos → `is_new=False`; outra formatação → evento 18 com `duplicates=1`. Antes e depois: 1 supressão, 1 auditoria, `opted_out_at` igual | OK |
| 7 | Consistência do funil | aceitas 1; entregues 1; leitura 1; respostas 1; sem desfecho 1; **opt-out 0**: o `SAIR` sem citação tem correlação fraca e fica fora do funil (D15), contado à parte em `weakly_related_replies=1`. A supressão é global e independe do funil (regra do CLAUDE.md). O recipient continua `read`, `attempts=1`, com `replied_at` da resposta citada | OK (conforme a regra) |
| 8 | Resposta posterior não remove a supressão | Na mesma transação desfeita, um "oi" sintético (id local novo) passou pelo `apply_inbound` real: o contato continuou `opted_out`, com 1 supressão. No código, nenhum caminho de entrada volta para `opted_in`, e o CSV respeita "opt-out vence" (`contacts.py`) | OK |
| — | Testes existentes | `test_suppression_applies_before_the_next_send`, `test_duplicate_opt_out_is_one_suppression`, `test_opt_out_keyword_exact`, `test_normalize_keyword`: 9 testes verdes no banco de teste isolado (apagado ao final) | OK |

O estado do banco temporário ficou idêntico antes e depois da transação desfeita.

## Chamadas externas

| Destino | Comprovadas | Evidência | Estimativa / em aberto |
|---|---|---|---|
| 360dialog, envio (`/v1/messages`) | **2** | Campanha: 1 linha `HTTP Request: POST …/v1/messages` (200) no log do worker. `send_test` das 20:08: 1, provada pelo `wamid` e pelos 4 webhooks de status | Tentativas sem sucesso fora da guarda às ~20:08 não deixariam rastro local: **não excluídas** |
| 360dialog, configuração (`/v1/configs/webhook`) | 1, em 02/11 (sessão anterior) | Diário do plano | Se conta na cota: não verificado (a doc fala em "messaging API") |
| 360dialog pela API do Pulso | 0 | Log da API sem `HTTP Request` | — |
| Webhooks recebidos da 360dialog | 10, todos 200 | Inspetor do ngrok | — |
| Sondas locais pelo túnel | 3 (401, 401, 200) | Inspetor do ngrok | — |

Cota do sandbox: ao menos 2 envios de 25 comprovados, ou 3 contando o cadastro. **Restam no máximo 23**; o valor exato não foi verificado.

## Status final da homologação do sandbox

**HOMOLOGADO**, com estas ressalvas:
- **Proveniência parcialmente desconhecida** do envio das 20:08: falta o Victor esclarecer o comando e o HTTP.
- **Chave do sandbox exposta.** A rotação está pendente (R0–R6) e a Q14 vai ao suporte.

Provado ponta a ponta contra a 360dialog real:
- envio por template, unitário e por campanha;
- `sent`, `delivered` e `read`;
- deduplicação do receptor (bytes) e do processador (`event_key`);
- resposta citada com correlação forte;
- opt-out por palavra-chave, com supressão global e idempotência;
- funil e `/system/status` coerentes.

Nenhum banco protegido foi alterado.

## Pendências para o primeiro envio em produção

Continuam valendo: o sandbox não prova nada sobre produção.
1. Respostas escritas do especialista no chamado 215476743122080:
   - A1: cliente direto;
   - A4/D10: finalidade do HMAC do Hub e headers em todos os eventos;
   - histórico (Q4/Q5).

   Até lá, `D360_DIRECT_WEBHOOK_CONFIRMED=false`.
2. T11 (P0): trava de envio real em produção. A trava de banco desta homologação é exclusiva do banco temporário e **não** substitui a T11.
3. Migrar os bancos de produção pelo caminho validado (fase 2b não executada: o caminho `f2c9b6d1e5a3 → head` num banco existente não foi provado nesta homologação).
4. Financeiro e preço:
   - forma de pagamento (sem ela, mensagens de serviço acima das gratuitas não são entregues);
   - moeda (Q8);
   - confirmação da T15, já com um indício do sandbox: `utility`, `regular`, `billable` dentro da janela de atendimento.
5. Marketing Messages API e fallback (T2, Q10): não exercitados no sandbox.
6. Coexistência: onboarding (M9), histórico pelo Hub (M8), limite de 20 msg/s.
7. Decisão sobre a Inbox ou o atendimento pelo app (T13) e registro de vendas/desfechos manuais.
8. T14 (erro 368) e T10 (campanha por BSUID).
9. Opt-in real: o opt-in desta homologação é sintético; produção exige consentimento documentado.
10. Retenção de conversas e mensagens (M7, D19).

## Checklist de encerramento (NÃO executado; aguarda autorização)

| # | Passo | Observação |
|---|---|---|
| E1 | Exportar as evidências finais: contagens, funil, `/system/status`, diário, sem dados pessoais | Já registradas neste documento |
| E2 | Parar worker, API e túnel (SIGTERM) | O worker termina o ciclo; não há nada na fila |
| E3 | Conferir o nome e o marcador do banco temporário antes de apagar | `disparador_sbx_20261106_tmp` / `disparador-sandbox-descartavel` |
| E4 | `DROP DATABASE disparador_sbx_20261106_tmp` (C8) | Contém o telefone, o nome de perfil e as mensagens do testador; apaga também a trava e o opt-in sintético |
| E5 | Apagar do scratchpad os arquivos com dado pessoal ou segredo | `recipients.csv`, `send_output.txt`, `admin_pass`, `token`, logs da API e do worker (têm telefone mascarado parcial) |
| E6 | Conferir os bancos protegidos | `alembic_version` igual ao início |
| E7 | Rotação da chave do sandbox (R0–R6) | Decisão separada |

## Descadastro global × opt-out da campanha

São dois registros diferentes, e esta homologação exercitou os dois lados:

| | Descadastro global (supressão) | Opt-out da campanha (funil) |
|---|---|---|
| O que é | O contato sai de **todas** as campanhas futuras: `contacts.opt_in_status=opted_out` + linha em `suppressions` + auditoria `contact.opt_out` | Desfecho `opt_out` do recipient numa campanha específica, contado na etapa "opt-out" do funil |
| Quando acontece | Sempre que chega `SAIR`/`PARAR`/`STOP`/`CANCELAR`/`DESCADASTRAR` (mensagem inteira) ou o botão de descadastro, **independentemente da correlação** | Só com correlação **forte** (resposta citando a mensagem da campanha, ou botão dela) |
| Neste teste | **Aplicado:** 1 supressão `opt_out`/`keyword` | **Não aplicado:** `SAIR` sem citação tem correlação fraca, então o funil mostra opt-out 0 e `weakly_related_replies=1` |
| Regra | CLAUDE.md: "A supressão não depende da classificação comercial" | D15 / M3: correlação fraca fica fora das etapas e das taxas |

Consequência para leitura do funil: **opt-out 0 no funil não significa ausência de descadastro.** O número de descadastrados vem das supressões.

## Limitações desta homologação

- Sandbox só: nenhuma afirmação sobre produção (Marketing Messages, fallback, HMAC/vínculo de canal, coexistência, preço real, limite de 24 h, ritmo de 19–20 msg/s, templates próprios).
- Envio das 20:08 com **proveniência parcialmente desconhecida**; HTTP não capturado.
- Contagem de requisições: só as comprovadas são exatas; a cota restante é estimativa.
- Caminho de migração de um banco existente (`f2c9b6d1e5a3 → head`) **não** provado (fase 2b dispensada).
- Trava de destinatário e de autorização: gatilhos **só** no banco temporário, **não** são proteção de produção (T11 continua P0).
- Opt-in do contato: **sintético**, criado pelo CSV da homologação.
- Resposta com botão (quick reply) e `interactive_template_sandbox` não testados.
- `send_test` não grava mensagem: os 3 status dele (e os 2 sintéticos) ficaram `unmatched` e virariam `orphan`.
- Status `sent` da campanha chegou depois do aceite e foi `ignored_regression` (`older_than_current`): correto pela regra 6, mas o `sent_at` vem do aceite, não do webhook.
- Chave do sandbox exposta durante a homologação; rotação pendente (Q14).

## Evidências preservadas

Pasta `docs/auditoria/evidencias_sandbox_20261106/`, com telefone, `wamid`, credenciais e tokens mascarados ou ausentes (só números sintéticos `55219000000xx` nos scripts):
- `funil_campanha1_final.json`, `system_status_final.json`, `eventos_final.txt`, `contagens_final.txt`, `trava_autoteste.txt`;
- os scripts usados: guarda, travas, sondas, verificações, replays e validação com rollback. Nenhum contém segredo: tudo é lido do ambiente em tempo de execução.

## Encerramento (E2–E6, EXECUTADO em 07/11/2026, autorizado pelo Victor)

| # | Passo | Evidência | Resultado |
|---|---|---|---|
| E1 | Evidências | Este relatório, mais a pasta `evidencias_sandbox_20261106/` (17 arquivos mascarados), salvos antes de qualquer exclusão | OK |
| E2 | Processos | Identificados pelo PID e pela linha de comando. API `uvicorn … --port 8003` e worker `app.workers.run`, ambos com `DATABASE_URL` → `disparador_sbx_20261106_tmp`. Túnel `ngrok http --url … 127.0.0.1:8003`. Nenhum outro processo do projeto rodando. SIGTERM, nesta ordem: worker (`worker_stopped`), API, túnel | 3 encerrados; portas 8003 e 4040 livres |
| E3 | Antes de apagar | Nome `disparador_sbx_20261106_tmp`, marcador `disparador-sandbox-descartavel`, 0 conexões (`pg_stat_activity`) | OK |
| E4 | `DROP DATABASE disparador_sbx_20261106_tmp` | Executado por um comando que só apaga se o marcador e as 0 conexões conferirem | Apagado; nenhum outro banco tocado |
| E5 | Temporários com dado pessoal ou segredo | Removidos por nome, sem recursão: `recipients.csv` (telefone), `admin_pass` e `token` (segredos), `api.log` e `tunnel.log` (IP público e nome da conta), `worker.log` (telefone parcial). Os demais arquivos do scratchpad e os de `docs/` foram conferidos e não têm telefone, `wamid`, token nem IP | OK |
| E6 | Bancos protegidos | `disparador` em `c72b3f1e9a40`; `disparador_sandbox`, `disparador_e2e_tmp` e `disparador_test` em `f2c9b6d1e5a3`; marcador do `disparador_e2e_tmp` (`disparador-e2e-descartavel`) intacto. Iguais ao início | Nenhum alterado |

Não foram feitos: rotação da chave, novo `START`, chamada com a chave antiga, recadastro de webhook, envio, migration em banco existente, alteração de `.env`, deploy nem commit. `git status` igual ao do início, com `docs/auditoria/` não rastreado.

**Estado final: homologação funcional do sandbox APROVADA E ENCERRADA.** A Q14 (chave exposta) segue pendente de resposta oficial.
