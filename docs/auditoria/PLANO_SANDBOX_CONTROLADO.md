# Pulso — Plano de execução do sandbox controlado (NÃO EXECUTADO)

| Campo | Valor |
|---|---|
| Data | 06/11/2026 |
| Estado | **Proposta.** Nada aqui foi executado. Cada fase exige a autorização listada na seção 8 |
| Base | Código do working tree (head das migrations `b4e8f1c2d9a7`); `make test` com 1612 testes verdes e `make lint` verde em 06/11/2026 |
| Referências | `GUIA_360DIALOG_SANDBOX_PRODUCAO_ATUALIZADO.md` (Parte D), `CHECKLIST_GO_LIVE_360DIALOG.md`, `RELATORIO_REVISAO_GUIA_360DIALOG.md` |

## 1. Objetivo e limites

O teste quer provar quatro coisas, ponta a ponta, contra a 360dialog real:

1. Um template sai pelo provedor `d360` com o perfil `d360_sandbox`.
2. Os webhooks de status e de mensagem entram autenticados.
3. O processador projeta os eventos.
4. O funil e o `/system/status` refletem o que aconteceu.

O teste **não prova** nada sobre produção. Ficam de fora:
- Marketing Messages API, fallback e sobretaxa;
- HMAC e vínculo de canal;
- coexistência;
- preço real;
- limite de 24 h;
- ritmo de 19 msg/s.

Ver o guia, D.5.

**Teto de requisições:** no máximo **6 requisições à 360dialog** neste teste. O uso previsto é de **2 a 4**.

- Já foi usada 1 requisição de 25 (cadastro do webhook, 02/11/2026).
- Se esse cadastro contou na cota é NÃO VERIFICADO.
- Por isso o plano parte do pior caso: restam 24.

## 2. Alternativa recomendada: banco temporário isolado, sem migrar `disparador_sandbox`

### 2.1 É possível? Sim

O código só precisa de um banco no head. Não precisa de nenhum dado do `disparador_sandbox`. Cinco fatos confirmam isso:

1. **O cadastro do webhook mora na chave, não no banco.** Ele fica na conta do sandbox da 360dialog (`POST /v1/configs/webhook`, `app/providers/d360.py` → `set_webhook`). Qualquer API que o túnel alcance recebe os eventos.
2. **Os templates do sandbox não exigem chamada.** Vêm da lista fixa (`app/providers/d360_sandbox_templates.py`). `list_templates` e `health_check` não consomem cota no sandbox (`d360.py:153-154`, `168-170`).
3. **Os únicos POSTs à 360dialog são três:**
   - `send_template`, usado pelo worker e por `send_test.py`;
   - `send_text`, que não tem uso fora de `app/providers/`;
   - `set_webhook`, usado por `register_webhook.py`.

   O teste controla cada um.
4. **A migração a partir do zero já é provada a cada `make test`.** `tests/conftest.py` roda `alembic upgrade head` num banco novo, e `tests/integration/test_event_migration.py` faz idas e voltas da migration do M2.
5. **`send_test.py` exige banco no head.** Ele toma a vaga do número em `send_rate_slots`, que o `disparador_sandbox` (em `f2c9b6d1e5a3`) não tem. Num banco temporário no head, funciona.

### 2.2 Trade-offs

| Critério | A. Banco temporário isolado (recomendado) | B. Migrar `disparador_sandbox` |
|---|---|---|
| Risco para bancos protegidos | **Nenhum.** O `disparador_sandbox` nem é aberto, a não ser na leitura opcional de 2.3 | Migração de banco protegido, com backup obrigatório. O downgrade existe, mas descarta o que for gravado nas tabelas novas |
| Dados pessoais | Os eventos do teste trazem o telefone e o nome de perfil do testador. Ficam num banco só desse teste, apagado no fim (com autorização) | O evento real id 13 continua junto dos novos; a retenção (D19) segue indefinida |
| Caminho de migração `f2c9b6d1e5a3 → head` | **Não é provado** por este teste. Mitigação: fase 2b, com clone **só do esquema** (sem dados) | Provado, mas no próprio banco protegido |
| Leitura do funil | Limpa: só o teste | Mistura com o histórico anterior |
| Esforço de preparação | Recriar admin, contato e campanha (minutos) | Backup, migração e conferência |
| Eventos atrasados | Se o banco for apagado antes de status tardios, eles se perdem (aceitável no sandbox) | Ficam no banco |
| Ferramentas | **Não há guarda pronta.** `scripts/e2e_db.py` força `WA_PROVIDER=mock` e zera as chaves, e `scripts/register_webhook.py` exige o banco `disparador_sandbox` (`DATABASE = "disparador_sandbox"`). Sem código novo, o procedimento é manual, com conferência do banco efetivo antes de cada comando (fase 1.4) | `register_webhook.py` funciona como está |
| Reversão | Parar os processos e apagar o banco temporário | Restaurar o backup |

**Recomendação: A.**
- Não toca em banco protegido e não espalha dados pessoais.
- O que A não prova (o caminho de upgrade) é coberto pela fase 2b sem dados reais.
- O ponto fraco de A é a falta de uma guarda automática. Para eliminá-lo, proponho, **sem implementar**, um `scripts/sandbox_db.py` no molde do `e2e_db.py`: marcador próprio, conferência do banco efetivo e `WA_PROVIDER=d360` permitido só com o host do sandbox. Isso se for desejável repetir o teste.

### 2.3 Consequência para o webhook

Hoje não há túnel nem API rodando. Conferi em 06/11/2026 com `ps` e `ss`, só leitura. A URL cadastrada em 02/11/2026 só vale se o domínio do ngrok for fixo. Isso é NÃO VERIFICADO: não li a configuração do ngrok nem o `.env.sandbox`.

- **Domínio fixo:** basta apontar o túnel para a porta da API temporária. Custo: 0 requisições.
- **Domínio novo:** é preciso cadastrar de novo, com 1 requisição (contada como se consumisse cota). Como o script exige o banco `disparador_sandbox`, há duas opções:
  - (i) rodar `register_webhook.py` apontando para o `disparador_sandbox`. Ele **só lê** `current_database()` e a contagem de `webhook_events` (`inspect_database`);
  - (ii) autorizar uma mudança pequena no script para aceitar o banco temporário.

  Recomendo (i): é só leitura e não exige código.

## 3. Fases

Convenções:
- `$SBX_DB` é o nome do banco temporário. Proposta: `disparador_sbx_YYYYMMDD_tmp`. Precisa terminar em `_tmp` e não pode estar entre `disparador`, `disparador_test`, `disparador_sandbox` e `disparador_e2e_tmp`.
- `$SBX_URL` é a URL dele no Postgres local (porta 5433).
- **Nenhum comando imprime segredos**; a conferência mostra só o nome do banco, o host e o perfil.
- `.env.sandbox` é carregado com `.venv/bin/dotenv -f .env.sandbox run -- env DATABASE_URL="$SBX_URL" ...`. O `env` aplica a URL **depois** do dotenv, então ela prevalece. A conferência 1.4 prova isso antes de cada fase.
- A API temporária roda na **8003**, para não colidir com a 8001 (API do sandbox antiga) nem com a 8002/5174 (E2E).
- **Nunca use os alvos `make api`, `make worker`, `make send-test` ou `make register-webhook` neste teste.** Eles carregam `backend/.env` (`Settings.env_file`), não o `.env.sandbox`. Todo processo do teste roda como `.venv/bin/dotenv -f .env.sandbox run -- env DATABASE_URL="$SBX_URL" … .venv/bin/python -m <módulo>`, a partir de `backend/`. (Correção de 06/11/2026.)
- **T11 (06/11/2026):** com a trava global de envio real, o worker e o `send_test` do sandbox não enviam nada sem `WA_REAL_SEND_ENABLED=true`. Para um envio autorizado, passe a variável **só** no processo que envia, junto com a URL: `… env DATABASE_URL="$SBX_URL" WA_REAL_SEND_ENABLED=true …`. Não grave a variável no `.env.sandbox` nem no `.env`. A API e o receptor de webhook não precisam dela.

### Fase 1 — Preparação e validação local (0 requisições)

| Passo | Ação | Aprovado se | Reprovado se |
|---|---|---|---|
| 1.1 | `git status` e registro do hash; `make test` e `make lint` | 1612+ testes verdes; lint verde | Qualquer falha: para |
| 1.2 | `make fe-test` (ainda não rodado neste ciclo) | Verde | Falha: para |
| 1.3 | Conferir que nada está rodando nas portas 8001, 8002, 8003, 5174 e 4040 | Portas livres | Processo desconhecido: investigar, sem matar |
| 1.4 | **Conferência do alvo**, sem imprimir segredos: um `python -c` com `Settings()` sob o mesmo `dotenv … env DATABASE_URL=…` imprime `make_url(...).database`, `is_sandbox`, `wa_provider`, `webhook_auth_profile` e `d360_base_url` | `$SBX_DB`, `True`, `d360`, `d360_sandbox`, `https://waba-sandbox.360dialog.io` | Qualquer outro valor: para |
| 1.5 | Conferir no `.env.sandbox`, sem imprimir valores, só se as chaves existem: `D360_API_KEY` preenchida; `WEBHOOK_BASIC_PASS` com 32+ caracteres; `WEBHOOK_PUBLIC_URL` em HTTPS, sem porta e sem `_`; `EVENT_PROCESSOR_ENABLED`; `MAX_SEND_ATTEMPTS` | O boot valida o formato (`_validate_d360_webhook`) | Boot recusado: corrigir o `.env.sandbox` (exige autorização, porque é config real) |

### Fase 2 — Validação das migrations em banco descartável (0 requisições)

| Passo | Ação | Aprovado se | Reprovado se |
|---|---|---|---|
| 2a.1 | `CREATE DATABASE $SBX_DB` + `COMMENT ON DATABASE $SBX_DB IS 'disparador-sandbox-descartavel'` | Banco criado com marcador | Nome já existe: para, sem apagar |
| 2a.2 | `alembic upgrade head` em `$SBX_DB` (com a conferência 1.4 antes) | `alembic current` = `b4e8f1c2d9a7` | Erro de migração |
| 2a.3 | `make admin` no `$SBX_DB`, com `ADMIN_*` de teste passados no comando, sem gravar em arquivo | Admin criado | — |
| 2b.1 (opcional) | Clone **só do esquema**: `pg_dump --schema-only disparador_sandbox` → `disparador_sbxschema_tmp`, mais a linha de `alembic_version`. É só leitura do protegido | Restaura sem erro, em `f2c9b6d1e5a3` | — |
| 2b.2 | `alembic upgrade head` no clone, depois `downgrade f2c9b6d1e5a3` e `upgrade head` | Ida e volta sem erro | Erro: é defeito de migração, que vai para o relatório |
| 2b.3 | `DROP DATABASE disparador_sbxschema_tmp` | Apagado (sem dados pessoais) | — |

O passo 2b responde, sem dados reais, se um dia será seguro migrar o `disparador_sandbox`.

### Fase 3 — Verificação de configurações e perfis (0 requisições)

| Passo | Ação | Aprovado se | Reprovado se |
|---|---|---|---|
| 3.1 | Subir a API temporária na 8003 contra `$SBX_DB` (conferência 1.4 antes) | Boot ok; `GET /health` ok | Boot recusado |
| 3.2 | `GET /system/status` (com login do admin de teste) | `scope=global`; `rate.api_config.number_key` coerente; `coexistence=true`; `per_second` ≤ 20 | Valores inesperados |
| 3.3 | Templates na UI/API | Os 3 do sandbox, idioma `en`, sem chamada externa | Lista diferente |
| 3.4 | Webhook local negativo: `POST /webhooks/whatsapp` em `127.0.0.1:8003` **sem** Authorization | **401** | 200 (defeito grave: para) |
| 3.5 | Webhook local positivo, com Basic correto e payload sintético (fixture dos testes, sem dado real) | 200; linha em `webhook_events` com `auth_profile=d360_sandbox` e bytes crus | Outro código |
| 3.6 | Subir o túnel para a 8003. Se o domínio for o cadastrado, **0 requisições**. Se mudou, ir para 4.0 | `https://<túnel>/webhooks/whatsapp` sem Basic → 401 | Túnel não alcança |

### Fase 4 — Teste controlado na 360dialog (máximo de 6 requisições)

Regras desta fase:
- `MAX_SEND_ATTEMPTS=1` no comando do worker, para impedir retentativas automáticas que gastem cota.
- O worker fica ligado só durante 4.3.
- Cada requisição é registrada no diário (seção 6).

| Passo | Ação | Requisições | Aprovado se | Reprovado se |
|---|---|---|---|---|
| 4.0 (condicional) | Cadastrar o webhook de novo: `dotenv -f .env.sandbox run -- python -m scripts.register_webhook --check` (0 requisições) e, se aprovado, `--confirm` (opção (i) de 2.3, **sem** sobrescrever `DATABASE_URL`) | 1 | HTTP 200 | 400 `url must be HTTPS`, 401 ou 429: para |
| 4.1 | **Inbound, de graça:** o testador manda "oi" do próprio WhatsApp para o número do sandbox | 0 | Evento gravado com 200 e `auth_profile=d360_sandbox`; nenhum 401 no log | Nada chega em 5 min (ver G "Webhook não recebido") |
| 4.2 | `send_test` unitário: `--to <telefone do START>` **ou** `--recipient <BSUID>` (decisão 8.2), `--template disclaimer --lang en` | 1 | `wamid` devolvido; vaga em `send_rate_slots`; `sent` e `delivered` chegam | 401 (chave), 403 (destinatário diferente), 429 (cota) → para sem repetir; sem `wamid` → `unknown`, não repetir |
| 4.3 | **Só se 4.2 usou `--to`** (a campanha não envia por BSUID, T10): campanha de 1 contato (o testador), template `disclaimer`, `EVENT_PROCESSOR_ENABLED=true` e `MAX_SEND_ATTEMPTS=1` | 1 | Campanha concluída; recipient com `wamid`; status avança até `delivered`/`read` | FAILED, `unknown` ou campanha pausada → para |
| 4.4 | O testador responde **citando** a mensagem da campanha ("ok", com "Responder" no WhatsApp, que gera `context.id`) e depois manda `SAIR` | 0 | Resposta citada → correlação forte com o envio (D15). Texto sem citação cai como "possivelmente relacionada", que também é aceitável e precisa ser registrado. `SAIR` → supressão global imediata | Resposta citada sem casar; supressão ausente |
| 4.5 (reserva) | Uma única repetição de 4.2 **ou** 4.3, só se a falha foi de configuração corrigível (ex.: idioma) e com nova autorização | 1 | Como em 4.2/4.3 | — |
| — | **Reserva não usada** | 1 | — | — |

Somatório:
- **Previsto:** 2 requisições (4.2 + 4.3), ou 3 se 4.0 for necessário.
- **Teto:** 6 (4.0 + 4.2 + 4.3 + 4.5 + 2 de reserva). As reservas **não** são usadas sem nova autorização.

### Fase 5 — Verificação de webhooks, eventos, métricas e resultados (0 requisições)

| Passo | Verificação | Aprovado se |
|---|---|---|
| 5.1 | `webhook_events`: todos com `auth_profile=d360_sandbox`, bytes crus presentes e SHA-256 conferindo | 100% |
| 5.2 | `GET /admin/webhook-events` (padrão `state=quarantined`) | Vazio |
| 5.3 | Status do envio unitário (4.2): sem campanha correspondente | Processado sem erro, sem afetar nenhum recipient |
| 5.4 | Funil da campanha (4.3): `GET /campaigns/{id}/funnel` | elegíveis 1; aceitas 1; entregues (confirmadas) 1; respondeu 1; opt-out 1; `simulated=false`; custo real `null` |
| 5.5 | `/system/status` | Worker `stopped` depois de parado; `queue.unknown=0`; nenhum alerta 130429 ou template |
| 5.6 | Supressão | Contato suprimido globalmente, com evidência e auditoria |
| 5.7 | Diário de requisições | Contagem igual à prevista; nenhuma requisição não planejada |

### Fase 6 — Interrupção e recuperação

**Pare imediatamente** se acontecer qualquer um destes:
- 401/403/429 da 360dialog;
- um webhook aceito sem autenticação;
- um evento em quarentena;
- a contagem de requisições acima do previsto;
- a conferência 1.4 divergente;
- qualquer sinal de envio a um destinatário não autorizado.

| Situação | Ação |
|---|---|
| Parar o envio | `SIGTERM` no worker do teste. Reservas sem `locked_at` voltam à fila sem gastar tentativa; linhas autorizadas viram `unknown` e **nunca** são reenviadas |
| Campanha em curso | Pausar ou cancelar pela UI/API; nunca reenviar `unknown` à mão |
| Cota esgotada (429) | Encerrar o teste; não há renovação documentada; registrar no diário |
| Eventos não chegam | Manter a API no ar por até 24 h para status tardios; não repetir o envio |
| Encerramento normal | Parar worker, API e túnel. Exportar o diário (sem dados pessoais). **Apagar `$SBX_DB`** (contém telefone e nome do testador), com autorização |
| Recuperação | Nada a restaurar: nenhum banco protegido foi alterado. Os fatos da fase 2b (clone só de esquema) já terão sido apagados |

## 4. Diário de requisições (modelo)

| # | Data e hora (UTC) | Passo | Endpoint | HTTP | `wamid` (8 primeiros caracteres) | Autorizado por |
|---|---|---|---|---|---|---|
| 1 | 2026-11-02 | S1.3 | `POST /v1/configs/webhook` | 200 | — | Victor |

## 5. Critério global de sucesso

O sandbox está **homologado** quando todos os itens abaixo valem:

- 4.1, 4.2 e 5.1 a 5.3 passaram;
- se 4.3 foi feito, 5.4 a 5.6 também passaram;
- nenhuma requisição saiu fora do diário;
- nenhum banco protegido foi alterado (`alembic current` de cada um igual ao de antes).

## 6. Riscos deste plano

| Risco | Mitigação |
|---|---|
| Comando apontando para o banco errado | Conferência 1.4 antes de cada fase; nome com `_tmp`; marcador no banco |
| Retentativas consumindo cota | `MAX_SEND_ATTEMPTS=1`; worker ligado só em 4.3 |
| 131049 reagendado consumindo cota 24 h depois | Parar o worker ao fim de 4.3 e cancelar a campanha |
| Chave com BSUID impedindo 4.3 | 4.3 vira opcional; o teste de campanha fica para depois da T10 |
| Webhook cadastrado para uma URL antiga | 2.3 e 4.0 |
| Dados pessoais do testador | Banco apagado no fim; diário sem telefone |

## 7. O que NÃO entra

- Migrar `disparador_sandbox`.
- Ler ou exibir o evento id 13.
- Imprimir o `.env.sandbox`.
- Qualquer chamada a `waba-v2`.
- Templates próprios, marketing, HMAC e coexistência.

## 8. Decisões e autorizações necessárias antes do primeiro envio de sandbox

| # | Item | Decisão ou autorização necessária | Proposta |
|---|---|---|---|
| 8.1 | **Ambiente** | Autorizar a alternativa A: criar `$SBX_DB`, rodar `alembic upgrade head` nele, subir a API na 8003, o worker do teste e o túnel | A, com nome `disparador_sbx_YYYYMMDD_tmp` |
| 8.2 | **Destinatário** | Confirmar **qual** número fez o START (é o único aceito pelo sandbox). Também se a chave veio com **BSUID**: nesse caso 4.2 usa `--recipient` e 4.3 fica fora | Telefone do próprio Victor, por ser o que fez o START. **Não** é o número fictício 5521987654101 |
| 8.3 | **Credenciais** | Autorizar o uso da `D360_API_KEY` do sandbox, já presente no `.env.sandbox`, sem gerar nova chave nem imprimir o valor | Usar a existente |
| 8.4 | **Config real** | Autorizar `EVENT_PROCESSOR_ENABLED=true` e `MAX_SEND_ATTEMPTS=1` **só na linha de comando** dos processos do teste, sem editar o `.env.sandbox` | Só na linha de comando |
| 8.5 | **Webhook** | Dizer se o domínio do túnel é fixo. Se não for, autorizar 4.0 (1 requisição) pela opção (i), com leitura do `disparador_sandbox` | — |
| 8.6 | **Quantidade** | Autorizar 2 requisições previstas (4.2, 4.3) + 1 condicional (4.0). As reservas (até 6 no total) só com nova autorização | 3 |
| 8.7 | **Template** | `disclaimer` (sem parâmetros, `en`) | `disclaimer` |
| 8.8 | **Critério de sucesso** | Aceitar a seção 5 | — |
| 8.9 | **Limpeza** | Autorizar apagar `$SBX_DB` e o clone de esquema ao final | Apagar |
| 8.10 | **Opcional 2b** | Autorizar a leitura só de esquema do `disparador_sandbox` | Sim |
