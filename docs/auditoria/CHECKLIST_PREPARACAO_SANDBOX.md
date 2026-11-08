# Pulso — Checklist final de preparação do primeiro teste real no sandbox

| Campo | Valor |
|---|---|
| Data | 06/11/2026 |
| Estado | Fase 1 do `PLANO_SANDBOX_CONTROLADO.md` **executada localmente**. Fases 2 a 6 **não executadas**: aguardam as autorizações da seção C |
| Commit base | `4d5f874` (com as alterações não commitadas do working tree) |
| Chamadas externas feitas nesta etapa | **0** |
| Bancos alterados nesta etapa | **Nenhum.** Os bancos protegidos só foram lidos (`alembic_version`) |

## A. Preparação local já concluída (Fase 1, 0 requisições)

| Passo | Verificação | Resultado |
|---|---|---|
| 1.1 | `make test` | Verde: 1612 testes em 319 s; o banco temporário do teste foi apagado ao final |
| 1.1 | `make lint` (ruff, format, mypy) | Verde: 164 arquivos formatados, mypy sem erros em 154 |
| 1.2 | `make fe-test` | Verde: 35 arquivos, 873 testes |
| 1.3 | Portas 8001, 8002, 8003, 5174 e 4040 | Todas livres; nenhum processo de API, worker ou túnel |
| 1.4 | Alvo efetivo com `dotenv -f .env.sandbox run -- env DATABASE_URL=<temporário> …` | banco `disparador_sbx_20261106_tmp` (a sobrescrita prevalece); `is_sandbox=True`; `wa_provider=d360`; `auth_profile=d360_sandbox`; host `https://waba-sandbox.360dialog.io`; `D360_DIRECT_WEBHOOK_CONFIRMED=false` |
| 1.4 | Sobrescrita da linha de comando | `MAX_SEND_ATTEMPTS=1` e `EVENT_PROCESSOR_ENABLED=true` passados no `env` prevalecem sobre o arquivo |
| 1.5 | `.env.sandbox`, sem imprimir valores | Chave do sandbox presente; senha Basic com 32+ caracteres; URL pública em HTTPS, sem porta e sem `_`, num domínio ngrok. No arquivo, `EVENT_PROCESSOR_ENABLED=false` e `MAX_SEND_ATTEMPTS=5`, por isso a sobrescrita da 8.4 é obrigatória |
| — | Linha de base dos bancos (só leitura) | `disparador` em `c72b3f1e9a40`; `disparador_sandbox` e `disparador_e2e_tmp` em `f2c9b6d1e5a3`. O nome `disparador_sbx_20261106_tmp` não existe |

Correção feita no plano: os alvos `make api/worker/send-test/register-webhook` carregam `backend/.env`, não o `.env.sandbox`. Todo comando do teste passa pelo `dotenv` (plano, seção 3, convenções; passo 4.0).

## B. O chamado na 360dialog não muda o sandbox

O chamado 215476743122080 continua em aberto, com o especialista técnico. As respostas iniciais estão registradas como **PROVISÓRIAS** em `PERGUNTAS_SUPORTE_360DIALOG.md`.

- O sandbox usa o perfil `d360_sandbox` (Basic), o mesmo método recomendado pelo atendimento inicial.
- O perfil do M1 não muda e `D360_DIRECT_WEBHOOK_CONFIRMED` continua `false`.
- O histórico não entra no teste. O caminho principal do M8/M9 passa a ser o download pelo Hub.

## C. Autorizações para o primeiro teste real (marcar cada uma)

| # | Autorização | Proposta | Autorizado? |
|---|---|---|---|
| C1 (8.1) | **Ambiente:** criar `disparador_sbx_YYYYMMDD_tmp` com o marcador `disparador-sandbox-descartavel`; `alembic upgrade head` nele; admin de teste; API na 8003, worker do teste e túnel | Sim | ☐ |
| C2 (8.10) | **Fase 2b (opcional):** `pg_dump --schema-only` do `disparador_sandbox` para um clone temporário, ida e volta da migration e `DROP` do clone. É só leitura do protegido e não copia dados | Sim | ☐ |
| C3 (8.3) | **Credencial:** usar a chave do sandbox já presente no `.env.sandbox`, sem gerar outra e sem imprimir o valor | Sim | ☐ |
| C4 (8.4) | **Config só na linha de comando:** `MAX_SEND_ATTEMPTS=1` e `EVENT_PROCESSOR_ENABLED=true` nos processos do teste; o `.env.sandbox` não é editado | Sim | ☐ |
| C5 (8.6) | **Quantidade:** 2 requisições previstas (4.2 e 4.3), mais 1 condicional (4.0). Teto de 6; as reservas só com nova autorização | 3 | ☐ |
| C6 (8.7) | **Template:** `disclaimer`, idioma `en`, sem parâmetros | `disclaimer` | ☐ |
| C7 (8.8) | **Critério de sucesso:** seção 5 do plano | Aceitar | ☐ |
| C8 (8.9) | **Limpeza:** apagar o banco temporário e o clone ao final (contêm o telefone e o nome de perfil do testador) | Apagar | ☐ |
| C9 (8.5) | **Recadastro do webhook (4.0), só se o domínio mudou:** `register_webhook --check` e depois `--confirm`, com a leitura de `current_database()` e da contagem de `webhook_events` do `disparador_sandbox` | Só se necessário | ☐ |

## D. Informações que só o Victor pode dar (antes da Fase 2)

| # | Pergunta | Por que importa |
|---|---|---|
| D1 (8.2) | Qual número fez o START no sandbox? (Não registrar aqui; basta confirmar que é o do testador.) | É o único destinatário aceito; qualquer outro devolve 403 e gasta cota |
| D2 (8.2) | A chave do sandbox veio com BSUID em vez de telefone? | Com BSUID, 4.2 usa `--recipient` e a campanha (4.3) fica fora, por causa da T10 |
| D3 (8.5) | O domínio ngrok cadastrado em 02/11/2026 é fixo (domínio reservado na conta ngrok)? | O `make ngrok` sobe `ngrok http 8000` sem domínio fixo. Se o domínio for aleatório, a 4.0 gasta 1 requisição |
| D4 | O testador fica disponível durante o teste para mandar "oi", responder citando e mandar `SAIR`? | 4.1 e 4.4 dependem dele; nenhum desses passos gasta cota |
| D5 | Data e janela do teste | Manter a API no ar até 24 h depois, para status atrasados |

## E. Bloqueios que continuam (não impedem o sandbox)

- Onboarding de produção e primeiro envio real: **NO-GO**. Dependem de A1/A4 escritos, T11, financeiro e da decisão sobre a Inbox.
- T10, T14 e T15 não foram implementados. A T11 foi implementada em 06/11/2026 (aguardando revisão): um novo teste no sandbox precisa de `WA_REAL_SEND_ENABLED=true` só no ambiente do processo do teste.
- Não existe guarda automática para o banco temporário. A mitigação é a conferência 1.4 antes de cada fase.

## F. Decisão

Com C1 a C8 marcadas e D1 a D4 respondidas, o teste pode começar pela Fase 2. Sem C1, nada mais é executado. C9 só é necessária se D3 for "não".
