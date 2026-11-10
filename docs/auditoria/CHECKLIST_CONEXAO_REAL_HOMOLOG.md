# Checklist: conexão do número real da Cluster na homologação local

| Campo | Valor |
|---|---|
| Data | 08/11/2026 (revisão 5: commit de referência `43bd918` registrado; P0 tecnicamente concluído; G8 segue NO-GO; diagnóstico do armazenamento cifrado e dos backups em revisão) |
| Estado | **Preparado. NÃO executar sem a autorização expressa do Victor para o onboarding.** Nada do T0 foi feito |
| Número | Cluster, final **6706**. Nunca escreva o número inteiro em log, print, chamado ou neste documento |
| Ambiente | `docs/HOMOLOGACAO_LOCAL.md` (pilha local, ngrok, cofre, backup, envio único, cadastro do webhook §5.1) |
| Base | `PLANO_M8_HISTORICO.md` §10–§11, `M7_0_DEFINICOES.md` §4–§5, `P0_TELEFONE_FIXTURE.md`, `docs/pulso-contexto/06_RUNBOOK_JANELA_24H.md`, `RUNBOOK_PARADA_EMERGENCIA_ENVIOS.md` |

**Papéis.**
- **V = Victor:** responsável técnico. Decide, opera a máquina e o Hub, e registra.
- **A = Arede:** engenheiro de dados. Contato com a pessoa que usa o WhatsApp Business da Cluster, segunda chave do
  cofre e plantão.
- **R = responsável pelo aparelho:** a pessoa que confirma no WhatsApp Business do celular.
- **C = Claude:** só prepara e valida com dados sintéticos. Não chama a 360dialog nem a Meta, não envia, não commita.

**Regras da janela:**
- Evidências sem dado pessoal: sem número inteiro, sem nome de contato, sem texto de conversa.
- Horários em UTC e em America/Sao_Paulo.
- Toda decisão de risco é registrada por escrito, com nome.
- Qualquer sinal de envio não autorizado → `RUNBOOK_PARADA_EMERGENCIA_ENVIOS.md`.

## Decisões já tomadas

| Data | Decisão | Quem |
|---|---|---|
| 07/11/2026 | Homologar na máquina do Victor, com o número real, antes do deploy na VPS | V |
| 07/11/2026 | **Cadastro do webhook MANUAL pelo Hub da 360dialog**, no nível do número, com `Authorization: Basic`. `register_webhook.py` não muda (continua recusando produção) | V |
| 07/11/2026 | O telefone das fixtures **é o número real da Cluster** (comparação por hash). Substituição proposta em `P0_TELEFONE_FIXTURE.md`, ainda não executada | C (constatação); V decide |
| 07/11/2026 | T11 (`WA_REAL_SEND_ENABLED`) fixa em `false` no compose. Só o envio único (§6) a abre, num contêiner descartável | V |
| 08/11/2026 | **Commit único de referência local**, sem push e sem reescrever o histórico, sobre `4d5f874be218a03e7709662738ee4a8bf0392ef5`. Transcrições da reunião, diagnóstico original, guia antigo em PDF e a evidência com hostname ficam fora do repositório (regras exatas no `.gitignore`); o diagnóstico versionado é `docs/pulso-contexto/02_DIAGNOSTICO_TECNICO.md` | V |

## A. O que o Claude prepara ou valida com dados sintéticos

| # | Item | Estado em 07/11/2026 |
|---|---|---|
| A1 | Pilha isolada (projeto `pulso-homolog`, portas 28080/28443/28090, redes próprias, bind do banco no volume cifrado) | **Feito.** `test_homolog_packaging.py` |
| A2 | Receptor validado pela entrada do ngrok com eventos sintéticos (`make homolog-check`) | **Feito.** 38/38 |
| A3 | Envio único preparado e testado com a T11 fechada (`test_single_send.py`) | **Feito.** 11 testes |
| A4 | Cofre, backup e `restore-check` (Postgres descartável, sem rede, em tmpfs) | **Feito** com dados sintéticos |
| A5 | Runbook do cadastro manual pelo Hub, com o cabeçalho Basic gerado sem aparecer na tela (`HOMOLOGACAO_LOCAL.md` §5.1) | **Feito** (só documentação; passos a reconferir na doc oficial na véspera) |
| A6 | P0: substituir o número real nas fixtures e docs, regenerar PDFs, criar o teste de guarda | **Feito** (07/11, autorizado pelo Victor). Bloco sintético `98765-410x`; PRD com "número oficial da Cluster"; guarda `test_fixture_phones.py` reprova o `HEAD` antigo (17 arquivos) e aprova a árvore atual. `P0_TELEFONE_FIXTURE.md` §5 |
| A7 | Revalidar tudo (`make test`, `make lint`, `make homolog-check`) depois da A6 e no commit homologado | **Feito no conteúdo exato do commit de referência** (08/11, export do índice com blobs idênticos, Python 3.12.16 do `uv`): `make lint` limpo; `make test` 2007 passaram (0 pulados; uma rodada anterior teve 1 falha intermitente em `test_e2e_stack.py::test_vite_gets_only_the_api_url`, corrida do teste com o Vite falso em segundo plano, que passou isolado 5/5 e na rodada completa seguinte; corrigida depois do commit, só no teste: ele espera a linha do processo em segundo plano, e o `e2e_stack.sh` não mudou); `make homolog-check` 38/38, p95 8,9 ms, sem chamada externa, Docker igual antes e depois; frontend 873 testes, typecheck e lint ok; `git diff --cached --check` ok. Commit de referência local: `43bd91874fdb0757a7ee4888bc021af3a9941220` (pai `4d5f874`, 285 arquivos, sem push). Repetir na pilha do commit homologado (B2, G9) |
| A8 | Auditoria local, só leitura (resultado abaixo) | **Feito** |

**Auditoria local (07/11/2026, só comandos de leitura):**

| Item | Achado | Bloqueia? |
|---|---|---|
| Volume cifrado | `/` é ext4 em `nvme0n1p2`, sem dm-crypt; `/mnt/pulso-homolog` não existe | **Sim** |
| Espaço | 19 GB livres (96 %), abaixo dos 20 GB do `preflight`. Cache de build do Docker: 43,7 GB recuperáveis, compartilhado com outros projetos | **Sim** |
| Atualizações automáticas | `unattended-upgrades` habilitado (`Unattended-Upgrade "1"`); nenhum pacote do Docker em `hold`. Foi a causa do incidente das 14:00 | **Sim** |
| Swap | `/swap.img`, 8 GB, ativo (uso mínimo). RAM: 31 GB | Sim, durante a janela (`swapoff`) |
| ngrok | `~/.config/ngrok/ngrok.yml` existe, sem domínio configurado | **Sim** |
| Chaves GPG | 1 chave pública no chaveiro; a de Arede não está | **Sim** (cofre exige as duas) |
| Destino fora da máquina | `PULSO_OFFSITE_DIR` não escolhido | **Sim** |
| Energia | Na tomada; suspensão na tomada desligada; `HandleLidSwitch` no padrão (fechar a tampa suspende) | Não, se a tampa ficar aberta |
| Logs | Driver `json-file` em `/var/lib/docker` (fora do volume cifrado), rotação de 20 MB no compose; app sem telefone/texto; Postgres sem parâmetros | Não (risco aceito e documentado) |
| Monitoramento | `homolog.sh watch` (notificação na área de trabalho + `watch.log`). Não há alerta fora da máquina | Não para a homologação; registrar o risco |
| Reboot controlado | Sem destravamento automático do LUKS (de propósito); RTO manual (`HOMOLOGACAO_LOCAL.md` §2.5 e §8). Antes do desbloqueio o Postgres não sobe (testado com o volume ausente) | Não; ensaiar uma vez antes do T0 (B9, A13) |
| Outros projetos | Rodando: `disparador-db` e `deal-catcher-postgres`. A homologação não usa nem altera nenhum dos dois | Não |

## B. Ações manuais do Victor

Cada linha marcada com ⚠ mexe no sistema operacional ou no Docker global: **só o Victor executa**, com `sudo`.

| # | Ação | Risco | Evidência |
|---|---|---|---|
| B1 | Decidir o P0: autorizar a substituição (A6) e escolher a opção de histórico (`P0_TELEFONE_FIXTURE.md` §4) e o destino do PRD | Reescrever o histórico muda todos os hashes e exige force-push | Decisão escrita |
| B2 | Commitar o estado atual e a A6 (o `build` recusa árvore suja) | — | **Feito:** commit de referência `43bd91874fdb0757a7ee4888bc021af3a9941220` (08/11). O commit homologado será o que trouxer a validação do armazenamento cifrado; o `build` recusa árvore suja |
| B3 | ✅ Liberar espaço seletivamente: `docker builder prune --filter until=2160h` (só cache sem uso há ≥ 90 dias: 2160 h; em 08/11 são 47,4 GB, todos de 6 a 8 meses) + `pip cache purge` (11,7 GB). Plano e previsão: `B3_ARMAZENAMENTO_CIFRADO.md` §3 (A1–A3) | Builds antigos de outros projetos recompilam do zero uma vez; nada de imagens, contêineres, volumes, Hugging Face ou Steam | `infra/homolog/space_report.sh` ≥ 60 GiB livres em `/`: ✅ **66,8 GiB em 08/11** depois da A1 e da A2 (eram 18,3); contêineres, imagens e volumes intactos (B3 §3) |
| B4 | ⚠ Instalar o `cryptsetup`, rodar o ensaio descartável `sudo infra/homolog/luks_rehearsal.sh --run`, e criar e montar o volume LUKS2 de 32 GiB (`HOMOLOGACAO_LOCAL.md` §2.2; A4–A6) | Esquecer a frase = perder o banco local (por isso o pacote de configuração, os dumps e a cópia fora) | Saída do ensaio: ✅ 30 OK/0 falha (08/11). Volume: ✅ **criado em 10/11** (A6), `encryption-check` OK, `nodev,nosuid,noexec`, volume 31,3 GiB e `/` 35,1 GiB livres (B3 §7.2). `init` corrigido e testado (B3 §7.4). ✅ **A7 em 10/11** (B3 §7.6): estrutura e config 0600 no volume; `preflight` diz "todos os caminhos de dados estão no volume cifrado". Falta: `luksDump` anexado |
| B5 | ⚠ Congelar o Docker e desligar as atualizações automáticas (§3.1) | Sem patches durante a janela; desfazer depois | `apt-mark showhold` |
| B6 | ⚠ `sudo swapoff -a` **antes do primeiro dado real** e durante toda a homologação; apport parado na janela (A10, A11) | Sem swap, um pico de memória mata processos (30 GiB de RAM, uso ~9 GB). O `swapoff` não apaga o que já foi para o swap | `swapon --show` vazio; `preflight` sem FALHA de swap. ✅ **Desligado em 10/11** pelo Victor, antes da A7 (B3 §7.6); o `/etc/fstab` o religa no boot. Apport ainda ativo |
| B7 | Chave GPG do Arede gerada na máquina do Arede; fingerprints completos conferidos por telefone; disco externo próprio com LUKS e outra frase como `PULSO_OFFSITE_DIR` (A9); cópia do cabeçalho LUKS (A8); ensaio `backup` → decifrar com a chave do Arede → `restore --dry-run` → `restore` (mock) → `config-restore` → `vault-store`/`vault-verify`/`vault-restore` | Formatar o disco externo apaga o que houver nele. Destino em nuvem no exterior = transferência internacional (D19 P8) | Saída dos comandos (`B3_ARMAZENAMENTO_CIFRADO.md` §10). Ferramentas prontas em 10/11 (B3 §7.7): `offsite_create.sh` (A9) e `homolog.sh luks-header-backup` (A8); passos do Arede no runbook §3.3 |
| B8 | Reservar o domínio fixo no painel do ngrok; preencher `PULSO_NGROK_URL` e `WEBHOOK_PUBLIC_URL`. O authtoken fica só no `ngrok.yml` | Abrir o túnel expõe o receptor (só `POST /webhooks/whatsapp` passa) | `POST` sem credencial pela URL pública → 401; `GET /` → 404 |
| B9 | Subir a pilha no commit homologado (`init` → `build` → `preflight` → `migrate` → `up` → `admin` → `ca`), `backup` + `restore-check`, e **um reboot ensaiado** com volta pelo §8 | O reboot derruba o receptor (sem dado real ainda, sem perda) | Tempo de volta anotado |
| B10 | `homolog.sh watch` estável por 30 min com o túnel aberto | — | `watch.log` sem alerta |
| B11 | Na véspera, reconferir na documentação oficial as telas do Hub (chave da API, webhook do número) | Tela diferente do runbook = parar | Registro |
| B12 | Decidir `EVENT_PROCESSOR_ENABLED` para o dia (`false` = só guardar, sem perda) | — | Registro |
| B13 | Com a Cluster: **D19 mínima** P1–P8 assinada pelo controlador | Sem ela, nenhum dado real | Documento assinado |

## C. Confirmações que Arede deve obter

| # | Confirmação | Com quem | Evidência |
|---|---|---|---|
| C1 | **Titularidade do Meta Business Portfolio:** pertence à Cluster (razão social), não a uma pessoa ou agência; admins com 2FA; número final 6706 sem outra WABA ou API ligada | R / Cluster | Nome e ID do portfólio, papéis dos admins, print sem dado pessoal |
| C2 | **Aparelho:** WhatsApp Business atualizado no número final 6706; backup do app feito; dispositivos vinculados anotados (podem cair no onboarding) | R | Registro sem nomes de contatos |
| C3 | Disponibilidade de R no horário do T0, com o celular carregado e na Wi-Fi | R | Horário marcado |
| C4 | Plantão de 24 h (turnos) e canal de contato entre V, A e R | V, R | Escala escrita |
| C5 | Chave GPG de A gerada e fingerprint conferido com V; A decifra o arquivo do ensaio na máquina **dele** | V | Confirmação de A |
| C6 | Quem na Cluster assina a D19 e se aceita o número da loja no PRD e no histórico do git (P0) | Cluster | Resposta escrita |

## D. Respostas pendentes da 360dialog

Chamado 215476743122080. Todas **por escrito**.

| # | Pergunta | Por que bloqueia |
|---|---|---|
| D1 | Modalidade **Direct Client** confirmada para a conta, sem parceiro gerenciando (sem "Managed by partner") | Define o perfil de autenticação e quem gera a chave |
| D2 | **D10:** o cliente direto recebe o Basic do cadastro em todos os tipos de evento (`messages`, `statuses`, `smb_message_echoes`, `history`, `smb_app_state_sync`)? Existe HMAC para cliente direto? Para que serve o segredo HMAC visto no Hub? | `D360_DIRECT_WEBHOOK_CONFIRMED=true` só com isto; sem ela o boot recusa |
| D3 | Cadastro **manual no Hub** no nível do número aceita cabeçalho `Authorization` customizado? Algum teste de entrega na hora do cadastro? | Confirma o caminho escolhido (§5.1) |
| D4 | **Q15–Q19:** sincronização do histórico e dos contatos para cliente direto: configuração prévia pelo suporte? Webhook ou download no Hub? Formato, período, prazo, mídia, e se dá para pedir de novo | Sem isto, a janela de 24 h pode ser perdida sem volta |
| D5 | Plano, cobrança e acesso ao Hub com MFA | Pré-requisito do canal |

## E. Condições obrigatórias para autorizar o onboarding (GO/NO-GO)

Todos os itens precisam estar **GO**. Qualquer NO-GO adia o T0.

**Próximo marco (08/11/2026):** preparar o armazenamento criptografado e os backups da homologação local: volume LUKS em
`/mnt/pulso-homolog`, espaço livre suficiente, Docker congelado, cofre com as duas chaves e destino fora da máquina
(B3–B7, G6, G7), sem dados reais e sem chamada externa. **Estado:** código, runbook e ensaios preparados e validados com
dados sintéticos; A1, A2, A4, A5 (08/11) e A6 (volume real, 10/11) executadas; A7 e A10
(10/11, `B3_ARMAZENAMENTO_CIFRADO.md` §7.6) executadas; A8, A9 e A11–A14 aguardam autorização (§9). Pilha mock persistente executada em 10/11 só com `PULSO_HOMOLOG_MOCK_LOCAL=1` (§7.8; resultado em §7.9: campanha sintética 5/5, persistência provada após `down`/`up`, T11 fechada, outros projetos intactos). Isso não muda G6 nem G7, que seguem NO-GO. Em 10/11 a coexistência foi concluída e a pilha passou a **receber tráfego real em receive-only** (HOMOLOGACAO_LOCAL §4.2; B3 §7.10): primeira mensagem real ev#906, histórico recebido e não processado, T11 e processador desligados. Inbox mínima e `single_send --text` (resposta dentro da janela de 24 h, uso único) publicados na homologação, sem envio.

| # | Critério | Como conferir | Estado em 07/11/2026 |
|---|---|---|---|
| G1 | D19 mínima (P1–P8) assinada pelo controlador | B13 | **NO-GO** |
| G2 | Portfólio Meta da Cluster confirmado (titular, admins, 2FA) | C1 | **NO-GO** |
| G3 | Direct Client confirmado por escrito | D1 | **NO-GO** (só relato inicial do suporte) |
| G4 | D10 respondida por escrito; perfil do webhook decidido | D2 | **NO-GO** |
| G5 | Procedimento do histórico confirmado (Q15–Q19) | D4 | **NO-GO** (perguntas não enviadas) |
| G6 | Volume LUKS montado; `preflight` sem FALHA (Docker congelado, espaço, energia, swap) | B3–B6 | **NO-GO**. Feito: espaço (66,8 GiB antes; 35,1 GiB em `/` depois), `cryptsetup-bin`, ensaio 30/0 e volume LUKS2 real de 32 GiB montado `nodev,nosuid,noexec` com `encryption-check` OK (10/11, B3 §7.2). A7 feita e swap desligado (10/11, B3 §7.6). Falta: `luksDump` anexado, `preflight` sem FALHA (em 10/11: sem hold do Docker, `PULSO_IMAGE_TAG` vazio, destinatários e cópia de fora ausentes), swap fora do boot ou conferido a cada boot, reboot ensaiado (`B3_ARMAZENAMENTO_CIFRADO.md` §10, G6) |
| G7 | Cofre ensaiado com a chave de A e o destino fora da máquina | B7, C5 | **NO-GO**. Backup com pacote de configuração para 2 chaves, restauração real e `config-restore` implementados e validados com chaves e dados sintéticos (`make homolog-check` §10–§10b). Preparados em 10/11 (B3 §7.7), sem execução: `offsite_create.sh` (A9, com guardas), `homolog.sh luks-header-backup` (A8) e a conferência de que o destino de fora é independente; passos do Arede no runbook §3.3. Falta: chave do Arede, disco externo, A9, A8 e os ensaios no volume real (`B3_ARMAZENAMENTO_CIFRADO.md` §10, G7) |
| G8 | P0 resolvido: número real fora das fixtures (A6) e guarda ativa; decisão sobre o histórico registrada | B1, A6, A7 | **NO-GO**: P0 tecnicamente concluído (A6 e A7 feitas, commit de referência `43bd918` sem o número real); falta a decisão formal sobre o histórico do git (Cluster e Arede). Orientação provisória do Victor: manter os commits antigos no repositório privado e não fazer novos pushes até a manifestação |
| G9 | Pilha no commit homologado; backup, `restore-check` e reboot ensaiados | B2, B9 | **NO-GO**: commit de referência feito e árvore limpa; faltam a pilha nesse commit, backup, `restore-check` e reboot ensaiados |
| G10 | Túnel com domínio fixo; 401/404 pela URL pública; `watch` estável por 30 min | B8, B10 | **NO-GO** |
| G11 | Cadastro do webhook: caminho decidido e runbook conferido na doc oficial | §5.1, B11, D3 | **Parcial:** decidido (manual, Hub); falta B11 e D3 |
| G12 | T11 fechada e conferida | `preflight` + `/system/status` | **GO** |
| G13 | Receptor validado com eventos sintéticos pela entrada do ngrok | A2 | **GO** (38/38, refeito na A7 em 07/11) |
| G14 | Plantão de 24 h e horário com R marcados | C3, C4 | **NO-GO** |
| G15 | Aparelho pronto | C2 | **NO-GO** |

---

## Anexo 1. Roteiro do T0 (só com a autorização expressa do Victor no dia)

| # | Quem | Ação | Evidência |
|---|---|---|---|
| T1 | V | `homolog.sh status`, `watch` ligado, `backup` feito, `swapoff` feito | Saída |
| T2 | V + R | Iniciar o onboarding de **coexistência** no Hub (não migrar o número para fora do app). R escaneia o QR | — |
| T3 | R, guiada por V | **Ativar o compartilhamento do histórico e dos contatos** na tela de confirmação do app (ou pelo procedimento da D4). Anotar o que foi oferecido e aceito | Aceito, recusado ou não oferecido |
| T4 | V | **Registrar o T0**: instante em que o Hub mostra o canal conectado (UTC e São Paulo). As janelas de 6 h e 24 h contam daqui | T0 no registro |
| T5 | V | Hub: gerar a chave da API (direto no `app.env`); anotar `phone_number_id` e WABA ID (§5.1, passos 1–2) | — |
| T6 | V | `app.env`: `WA_PROVIDER=d360`, chave e ids; `D360_DIRECT_WEBHOOK_CONFIRMED=true` (só com a D2). `homolog.sh up`: o boot recusa se faltar algo | `/health` com `provider=d360` |
| T7 | V | Túnel aberto; **cadastro manual do webhook no Hub** (§5.1, passos 3–4) | Horário do cadastro |
| T8 | V + R | Prova do caminho real (§5.1, passo 5): V manda mensagem do celular pessoal para o número final 6706 → `messages`; R responde pelo app → `smb_message_echoes`. Os dois com `auth_profile=d360_production_direct`, fora da quarentena | `homolog.sh status`, só contagens |
| T9 | V | Quarentena `channel_mismatch`: conferir ids, corrigir, `up`, reenfileirar com justificativa | Registro |

## Anexo 2. Depois do T0 (histórico e 24 h)

| # | Prazo | Quem | Ação | Evidência |
|---|---|---|---|---|
| P1 | T0 + 15 min | V | Pedir as sincronizações pelo procedimento da D4, se o Hub não fizer sozinho. Cada pedido só **uma vez** | Resposta |
| P2 | T0 + 1 h | V | Ver no Hub se o histórico está disponível; ver no banco se chegou `history` ou `smb_app_state_sync` (e a quarentena) | Contagens |
| P3 | Assim que disponível (até T0 + 6 h) | V | **Download** em `$ROOT/vault/incoming` → `sha256sum` → `vault-store <arquivo> <sha>` → `vault-verify` → `backup` | Saída; SHA no registro |
| P4 | Logo depois | A | Na máquina dele: decifrar a cópia de fora e conferir o SHA | Confirmação |
| P5 | A cada hora, até T0 + 24 h | Plantão | `homolog.sh status`; registrar cada janela de indisponibilidade (UTC) | Registro horário |
| P6 | Até T0 + 20 h | V | Se faltar algo: contingência, ainda **dentro** da janela | Chamado |
| P7 | T0 + 24 h | V + A | Checkpoint: arquivo em 2 lugares, backup do dia, indisponibilidades listadas, quarentena revisada, T11 fechada | Ata |

A importação do histórico no Pulso e qualquer envio ficam fora deste checklist, com autorização própria. O envio
único para o celular do Victor segue o `HOMOLOGACAO_LOCAL.md` §6.

## Anexo 3. Contingência

| Situação | Ação |
|---|---|
| Hub sem arquivo até T0 + 6 h | Chamado **dentro da janela** citando a D4; conferir se o histórico veio por webhook (ou em quarentena, com bytes guardados) |
| Histórico recusado (equivalente ao 2593109) ou não oferecido | Irrecuperável sem offboard + novo onboarding. Decidir com a Cluster (autorização expressa) |
| Arquivo incompleto ou em formato inesperado | **Guardar mesmo assim** (`vault-store`); não improvisar leitor na janela |
| SHA diferente entre o download e o `vault-store` | Não guardar por cima; repetir o download só se o Hub permitir; registrar os dois SHAs |
| 401 no log depois do cadastro | Cabeçalho Basic errado: refazer §5.1 passos 3–4; registrar o intervalo |
| Webhooks não chegam | Túnel (`watch`), URL cadastrada com `/webhooks/whatsapp`, perfil no `/health` |
| Receptor fora do ar (reboot, Docker, ngrok) | Voltar (`HOMOLOGACAO_LOCAL.md` §8) e registrar. **Não presumir reenvio** |
| "Managed by partner" aparece no canal | Parar: modalidade errada (D1). Não gerar chave |
| Qualquer sinal de envio | `RUNBOOK_PARADA_EMERGENCIA_ENVIOS.md` |
| Nada recuperável do histórico | Aceite por escrito (V + Cluster): o Pulso começa no T0, só com webhook |
