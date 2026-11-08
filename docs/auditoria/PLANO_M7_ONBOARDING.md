# Plano M7: infraestrutura mínima para conectar o número real (proposta)

| Campo | Valor |
|---|---|
| Data | 07/11/2026 |
| Origem | M8.7, item 5: auditoria **somente de leitura** do repositório e da documentação |
| Estado | **Proposta para aprovação do Victor.** Nada implementado, nada contratado, nenhuma chamada externa |
| Relacionados | `CHECKLIST_GO_LIVE_360DIALOG.md` (I1–I7, S1–S6, HS1–HS7, H1–H13), `PLANO_M8_HISTORICO.md` §10 e §20, `docs/pulso-contexto/05_DEPLOY_DOCKER_VPS.md`, `docs/pulso-contexto/06_RUNBOOK_JANELA_24H.md`, `RUNBOOK_PARADA_EMERGENCIA_ENVIOS.md` |

## 1. Etapas e regra de bloqueio

| Etapa | O que libera | Observação |
|---|---|---|
| **A** | Conexão do número em coexistência (onboarding no Hub, T0) | A janela de 24 h começa no T0 e não se repete sem offboard. Tudo o que precisa existir **no T0** bloqueia A |
| **B** | Captura e preservação do arquivo original do histórico (até T0 + 6 h) | Exige guardar os bytes **sem** depender do leitor do Hub |
| **C** | Processamento definitivo do histórico no Pulso | Depende do leitor do Hub (HS2), que só pode ser feito com a amostra real (que depende do onboarding) |
| **D** | Primeiro envio comercial | Abrir a trava T11 só no worker autorizado |

Regra pedida: o leitor do arquivo real do Hub **não** é exigido antes da conexão. Exige-se, sim, a capacidade
**validada** de preservar o arquivo original com segurança (etapa B pronta e ensaiada antes de A).

## 2. O que já existe (prova no repositório)

| Área | Já existe | Onde |
|---|---|---|
| Receptor de webhook | Autentica, grava evento + bytes no mesmo commit, 200 só depois; 503 se não gravar | `app/webhooks/whatsapp.py`, `tests/integration/test_webhook_receiver.py` |
| Autenticação | Perfis `d360_production` (Basic + HMAC) e `d360_production_direct` (Basic + vínculo de canal, só com `D360_DIRECT_WEBHOOK_CONFIRMED`) | `app/webhooks/auth.py`, `app/webhooks/channel.py` |
| Canal conferido | Histórico, echoes (M8.6) e agenda do app (M8.6) conferidos contra o canal configurado | `history_canonical.configured_channel`, `inbound._echo_problem`, `app_contacts` |
| Trava T11 | `WA_REAL_SEND_ENABLED=false` por padrão; valor inválido recusa o boot; `/system/status` mostra por worker | `app/core/config.py`, `app/providers/base.py`, `tests/unit/test_real_send_lock.py` |
| Bytes do histórico | `history_import_raw` com SHA-256 conferido por CHECK; `--expect-sha256`; verificação sem banco | `scripts/import_history.py`, `app/services/history_imports.py` |
| Retomada e integridade | Lotes com checkpoint; queda real (SIGKILL) retomada sem perda nem duplicata; reconciliação por conversa | `PLANO_M8_HISTORICO.md` §20 |
| Estado global | Heartbeat por worker, contadores e alertas no Postgres; `GET /system/status` | `app/services/system_status.py` |
| Expurgo de bytes de webhook | `WEBHOOK_RAW_RETENTION_DAYS` (com o processador ligado) | `app/webhooks/processor.py` (`purge_raw_bodies`) |
| Desenvolvimento | `docker-compose.yml` **só com Postgres local**; ngrok para testes | raiz do repositório |

## 3. O que falta, por requisito

| # | Requisito | Falta exatamente | Bloqueia |
|---|---|---|---|
| 1 | **HTTPS e endpoint público estável** | VPS contratada (I1); domínio próprio + DNS (I3); `docker-compose.prod.yml` com Caddy (TLS automático), API, worker, frontend estático, Postgres sem porta pública (I2); medição de resposta 200 em < 5 s pelo domínio público; procedimento escrito para cadastrar o webhook **do número de produção** (o `make register-webhook` atual é só do sandbox). ngrok **não** serve para o T0 | **A** |
| 2 | **Recebimento autenticado** | Resposta escrita da D10 (A4, chamado 215476743122080) para escolher o perfil; segredo Basic forte (≥ 32) gerado na VPS; decidir `D360_DIRECT_WEBHOOK_CONFIRMED`; teste de um webhook sintético autenticado **pelo domínio público** antes do T0 (sem número real). Sem perfil decidido, os echoes do T0 seriam recusados e perdidos | **A** |
| 3 | **Banco de produção isolado** | Instância Postgres 16 na VPS, rede privada do Compose, usuário da aplicação sem superusuário, migração única até o head `a3e8c5f1b7d2` com backup antes (I4), `APP_ENV=production` (o importador e os scripts de teste recusam esse ambiente, como deve ser) | **A** |
| 4 | **Criptografia, backups e recuperação** | Disco cifrado em repouso (do provedor ou LUKS); `pg_dump` diário cifrado (ex.: `age`) enviado para fora da VPS; restauração testada em banco separado com tempo medido (I5, H2); RPO/RTO escritos; backup **imediato** previsto antes do `apply` (PLANO_M8 §10) | **A** |
| 5 | **Armazenamento seguro do JSON original do Hub** | Cofre de arquivos na VPS: diretório cifrado, só a conta de operação lê, manifesto com SHA-256, tamanho e horário do download, cópia cifrada fora da VPS. **Validação ensaiada com arquivo sintético** (guardar → backup → restaurar → SHA confere). Decidir **como** o arquivo chega ao servidor sem passar por notebook pessoal (o download do Hub é feito num navegador logado: definir a máquina de operação e a transferência com SHA). Hoje o Pulso só guarda bytes de arquivo **canônico**; o original do Hub precisa do cofre, independente do leitor | **B** (o cofre ensaiado bloqueia **A**) |
| 6 | **Monitoramento e alerta** | Monitor externo do HTTPS (`/health`) com alerta para pessoa; alertas de worker silencioso, webhook parado, quarentena crescendo, disco, falha de backup (I7). Na janela: plantão humano nomeado olhando `/system/status` | mínimo (monitor externo + plantão) **A**; alertas completos **D** |
| 7 | **Retenção e proteção de dados (D19/HS4)** | Decisão escrita do controlador: prazo dos bytes do histórico (`history_import_raw.expires_at` hoje é nulo), das mensagens, dos nomes da agenda do app (M8.6), dos relatórios; quem acessa; base legal. Expurgo automático de conversas/mensagens/contatos (D5, `workers/retention.py`, M7/D19) | decisão e acesso **A**; expurgo automático **D** |
| 8 | **Procedimento de captura do histórico (HS7)** | Runbook da janela aprovado (PLANO_M8 §10 + `06_RUNBOOK_JANELA_24H.md`) com responsáveis, horários, comandos e evidências; ensaio geral na VPS com arquivo sintético; Q15–Q19 respondidas ou o risco aceito por escrito | **A** e **B** |
| 9 | **Trava T11 fechada** | No `.env` de produção: `WA_REAL_SEND_ENABLED=false` em todos os processos; conferir `/system/status` → nenhum worker autorizado antes do T0 e durante a janela; `EVENT_PROCESSOR_ENABLED` decidido para o dia | **A** (fechada e conferida); abrir só em **D** |
| 10 | **Operação e recuperação na janela** | Supervisão com reinício automático (I6); procedimento para: API fora do ar (a 360dialog reenvia?), banco cheio, worker parado, quarentena, importação falhada (retomar com `--resume`, já ensaiado); pessoa de plantão nas 24 h; dimensionamento de disco com folga (ensaio: §20 do PLANO_M8) | **A** |

Itens que **não** bloqueiam A: leitor do Hub (HS2, bloqueia C), encerramento da importação por webhook (HS6, M9,
bloqueia C), caminho de importação em produção (o `scripts/import_history.py` recusa `APP_ENV=production` por
desenho; o caminho do M9 bloqueia C), HS1 (bloqueia D), templates aprovados (A6, D), custo real (D9), envio por
BSUID (T10).

## 4. Plano faseado (cada fase com autorização própria)

| Fase | Entrega | Externo? | Critério de aceite |
|---|---|---|---|
| **M7.0 Decisões** (aprovado em 07/11/2026: `M7_0_DEFINICOES.md`, D24) | VPS e região (`05_DEPLOY_DOCKER_VPS.md`), domínio, D19 mínima para o que chega no T0, D10/perfil de webhook, RPO/RTO, máquina de operação do download, responsáveis da janela | Não (decisão) | Registradas em `DECISOES.md` |
| **M7.1 Empacotamento** (código, local; **implementado em 07/11/2026, aguardando revisão**: `docs/DEPLOY_PRODUCAO.md`) | Dockerfiles (API, worker, frontend), `docker-compose.prod.yml` (Caddy, API, worker, Postgres privado, backup), healthchecks, rotação de logs, migração como etapa única de release, `backend/.env.production.example` comentado | Não | Sobe local com `WA_PROVIDER=mock`, sem porta de banco exposta; `make test`/`lint` verdes |
| **M7.2 Backup, restauração e cofre** (código, local) | Backup cifrado + restauração automatizada em banco descartável; cofre de arquivos originais com manifesto SHA-256 | Não | Restauração comprovada com tempo medido; arquivo sintético guardado, restaurado e com SHA conferido |
| **M7.3 Monitoramento** (código, local) | Alertas por e-mail a partir do `system_status` (worker silencioso, webhook parado, quarentena, disco, backup) | Não (envio de e-mail testado com mock) | Cada alerta disparado em teste |
| **M7.4 Provisionamento** | VPS, DNS, TLS, deploy com T11 fechada e `WA_PROVIDER` de produção; backup off-site ativo | **Sim** (autorização expressa) | HTTPS válido; webhook sintético autenticado gravado; `/system/status` sem worker autorizado; restauração repetida na VPS |
| **M7.5 Ensaio geral** | `scripts/history_rehearsal.py` no hardware da VPS (dados sintéticos); simulação da janela (download sintético → cofre → backup → verificação → importação → reconciliação) | Não (só a VPS própria) | Tempo < 2 h; runbook HS7 aprovado; **Gate A** assinado |

Depois do Gate A: M9 (onboarding real), seguindo PLANO_M8 §10.

## 5. Bloqueios exatos para o onboarding (Gate A)

1. VPS contratada e domínio HTTPS válido apontando para ela (I1, I3).
2. Compose de produção com Caddy, API, worker supervisionados e Postgres sem porta pública (I2, I6).
3. Banco de produção criado, migrado até `a3e8c5f1b7d2`, com backup cifrado fora da VPS e restauração testada (I4, I5, H2).
4. Disco/volume cifrado em repouso.
5. Perfil de autenticação do webhook decidido pela D10 e testado com evento sintético pelo domínio público (A4, T4/T5, S2).
6. Cofre do arquivo original do Hub ensaiado (guardar, cifrar, copiar para fora, restaurar, conferir SHA) e máquina/rota do download decidida (HS7, B).
7. Runbook da janela aprovado, com responsáveis e plantão de 24 h nomeados (HS7, C5).
8. D19 mínima decidida para os dados que chegam no T0 (histórico, echoes, agenda do app) e acesso restrito (HS4, D4).
9. Monitor externo do HTTPS com alerta para uma pessoa (I7, mínimo).
10. T11 fechada e conferida em todos os processos (`WA_REAL_SEND_ENABLED=false`, `/system/status`) (S6).
11. Chave da API de produção gerada e guardada em cofre, só para cadastrar o webhook do número (A3).
12. Decisão da coexistência e ciência das perdas registradas pela Cluster (C1, C6).
13. Ensaio do M8.7 repetido no hardware da VPS (HS3 final).

Não bloqueiam o Gate A: HS2 (leitor do Hub, depende da amostra real), HS6 (M9), HS1 e o restante do Gate D.
