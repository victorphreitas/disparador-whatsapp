# Runbook — parada de emergência dos envios (T11)

Versão 06/11/2026. Vale para qualquer ambiente com provedor real (`meta` ou `d360`, inclusive sandbox).
Nada aqui foi executado em ambiente existente; os comportamentos citados estão cobertos pelos testes indicados.

## 0. O que é preciso saber antes

- `WA_REAL_SEND_ENABLED` é lida **uma vez por processo**, no boot (`get_settings()` em cache). Mudar o `.env` **não** afeta
  um worker já rodando. Por isso ela é a trava de "estado seguro", e não o botão de emergência.
- O botão de emergência que vale para **todos os workers ao mesmo tempo, sem reiniciar nada**, é o estado da campanha no
  Postgres: o worker só reivindica linhas de campanhas `running` (`Sender.claim`) e a porta confere de novo, com `FOR SHARE`,
  que a campanha continua `running` imediatamente antes de autorizar cada POST (`Sender._gate`).
- Cada worker envia **uma linha por vez**. No pior caso, depois da pausa sai no máximo **1 POST por worker** (o que já
  passou da porta). Se houver fallback MM→`/messages` em curso, é o 2º POST dessa mesma linha.
- `scripts/send_test.py` é um processo à parte: não olha campanha nenhuma. Ver o passo 4.

## 1. Parar agora (segundos) — pausar todas as campanhas ativas e agendadas

Ordem de preferência:

**1a. Pela UI ou API (auditado, motivo gravado).** Para cada campanha `running` **e** `scheduled`
(`scheduled` vira `running` sozinha no horário, pelo agendador):

```bash
# Token de analista ou admin em $TOKEN; API em $API.
for st in running scheduled; do
  curl -fsS -H "Authorization: Bearer $TOKEN" "$API/campaigns?status=$st&page_size=100" \
  | jq -r '.items[].id' \
  | while read -r id; do
      curl -fsS -X POST -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
        -d '{"reason":"Parada de emergência"}' "$API/campaigns/$id/pause" > /dev/null && echo "pausada $id"
    done
done
```

(Se houver mais de 100 em um status, repita até a lista voltar vazia.)

**1b. Se a API estiver fora do ar: direto no banco (último recurso).** Não grava `audit_logs`; registre manualmente
quem, quando e por quê no incidente.

```sql
BEGIN;
UPDATE campaigns
   SET status = 'paused', pause_reason = 'Parada de emergência (SQL direto)', updated_at = now()
 WHERE status IN ('running', 'scheduled')
RETURNING id;
COMMIT;
```

Efeito: nenhum worker reivindica nem autoriza novas linhas. Linhas já reservadas voltam à fila sem gastar tentativa
(`_release_many`). Nada vira `unknown` por causa da pausa.

## 2. Confirmar que parou (1 a 2 minutos)

```sql
-- Nenhuma campanha ativa ou agendada
SELECT status, count(*) FROM campaigns GROUP BY status;
-- POSTs autorizados ainda em voo: deve zerar em segundos (cada um vira sent, failed, queued ou, se o resultado
-- for incerto, unknown — e unknown NUNCA é reenviado)
SELECT count(*) FROM campaign_recipients WHERE status = 'sending' AND locked_at IS NOT NULL;
-- Nada novo saindo
SELECT max(sent_at) FROM campaign_recipients;
```

E `GET /system/status`: `queue.authorized = 0`.

## 3. Pôr no estado seguro (minutos) — trava fechada em todos os workers

1. Em **cada** host/serviço de worker: `WA_REAL_SEND_ENABLED=false` (ou remover a variável: ausente = false) no ambiente
   do serviço.
2. Reiniciar cada worker com SIGTERM (systemd `stop`/`restart`, `docker compose stop`/`up`). O worker trata SIGINT/SIGTERM
   com parada limpa: devolve o lote reservado à fila e marca `stopped_at` no heartbeat.
3. Conferir em `GET /system/status` → `real_send.workers`: `allowed = 0`, `blocked = active`, `unknown = 0`,
   `consistent = true`. `unknown > 0` = worker de versão anterior à T11 ou sem heartbeat novo: trate como **não travado**
   e pare esse processo.
4. `real_send.api_config` é só a config da API: **não** prova nada sobre os workers.

Depois disto, mesmo uma campanha retomada por engano não envia: o worker não reivindica nada.

## 4. Processos avulsos

- Conferir que não há `scripts.send_test` rodando em nenhum host: `pgrep -af 'scripts.send_test'`. Ele recusa no início
  se a trava do **ambiente dele** estiver fechada; um processo já em curso termina o seu único POST.
- Nenhuma rota da API envia mensagem. O receptor de webhook e o processador de eventos **não** precisam parar (recebem
  status, respostas e opt-outs; pará-los perderia evidência).

## 5. Parada total (se houver suspeita de worker desconhecido ou fora de controle)

- Parar todos os processos de worker (`systemctl stop`, `docker compose stop worker`, `kill -TERM`). Linha `sending` com
  `locked_at` de um worker morto vira `unknown` depois de `STALE_SENDING_MINUTES` e **não** é reenviada; reserva sem
  `locked_at` volta à fila.
- Medida externa (revogar/rotacionar a chave 360dialog no Hub) **exige autorização** e efeitos ainda não confirmados
  (Q14 pendente; a rotação de produção pode exigir recadastrar o webhook). Não presumir.

## 6. Retomada

Só com causa entendida e autorização: (1) `WA_REAL_SEND_ENABLED=true` apenas nos workers que devem enviar; reiniciar;
(2) conferir `real_send.workers`; (3) retomar as campanhas uma a uma pela UI/API (`/resume`), nunca por SQL.

## Evidência nos testes

- Pausa vista pela porta antes do POST: `tests/integration/test_worker.py` (pausa/cancelamento durante o envio).
- Trava fechada: `tests/integration/test_real_send_lock.py` (nada reivindicado, linhas intactas, reabertura envia uma vez).
- Status por worker: `test_status_shows_api_config_and_effective_worker_lock`.
