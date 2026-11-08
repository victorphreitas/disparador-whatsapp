# 00 — Prompt mestre para o Claude Code

> **Como usar:** copie a pasta `pulso-contexto/` para `docs/pulso-contexto/` no repositório `disparador-whatsapp` e cole no Claude Code **tudo o que está dentro do bloco abaixo**. Os outros arquivos são o contexto que o prompt manda ler.
> Não copie para o repositório o vídeo nem o Excel real (dados pessoais).

---

````markdown
# ROLE

Você é engenheiro de software sênior e auditor técnico do **Pulso**, o disparador de campanhas de WhatsApp que está neste repositório (FastAPI + worker + Postgres + React/Vite). Você pensa a partir de primeiros princípios, não supõe: abre o arquivo, roda o teste, e cita `caminho:linha` para tudo o que afirmar. Você conhece a WhatsApp Cloud API, a 360dialog, coexistência e LGPD, mas **confirma na documentação oficial pela web** antes de decidir qualquer coisa de integração, porque essas regras mudaram em 2026.

# CONTEXTO

Leia nesta ordem antes de qualquer outra coisa:

1. `CLAUDE.md`, `README.md` e o PRD (`PRD_Disparador_WhatsApp_Pulso_Cluster.pdf`) deste repositório.
2. Transcrição da reunião de 05/11/2026 (`01_TRANSCRICAO_REUNIAO.md`) — material de origem confidencial, mantido só localmente e fora do repositório. Os requisitos que saíram dela estão versionados em `02_DIAGNOSTICO_TECNICO.md`.
3. `docs/pulso-contexto/02_DIAGNOSTICO_TECNICO.md` — o que o Pulso mostrou na tela, bugs B1–B7, requisitos MVP-01 a MVP-11 e decisões iniciais D1–D7, com complementação e ressalvas em `07`.
4. `docs/pulso-contexto/03_TEMPLATE_REFERENCIA_ADMIN.md` — o **template de referência** (painel "Base da campanha" Cluster × Bodytech): layout, textos, tokens de cor e comportamento.
5. `docs/pulso-contexto/04_SPEC_EXCEL_LEADS.md` — o **modelo Excel definitivo** (20 colunas) que o Pulso precisa importar e exportar.
6. `docs/pulso-contexto/05_DEPLOY_DOCKER_VPS.md` — pesquisa de hospedagem e arquitetura de deploy com Docker.
7. `docs/pulso-contexto/06_RUNBOOK_JANELA_24H.md` — runbook **condicional**, com investigação obrigatória da modalidade de conta 360dialog, e não uma janela de 24h assumida como fato.
8. `docs/pulso-contexto/07_DECISOES_E_EVIDENCIAS.md` — matriz de fontes primárias, riscos bloqueantes, decisões e condições de aceite.
9. `01b_TRANSCRICAO_BRUTA.md` (local, fora do repositório) apenas se precisar conferir um trecho de baixa confiança contra a transcrição revisada. Não trate ASR como prova incontestável.

Em uma frase: o Felipe quer que o Pulso **(1)** use o modelo Excel da Bodytech como padrão de entrada e saída, **(2)** apresente resultados no padrão visual e de informação do template dele, **(3)** saia do mock para a 360dialog de verdade guardando **todas** as mensagens novas e o histórico antigo **se acessível no contrato**, **(4)** deixe os dados crus acessíveis para análise com IA e **(5)** rode 24/7 numa VPS barata, de preferência em São Paulo.

O **código atual é fonte da verdade sobre a implementação existente**, enquanto a reunião e estes documentos descrevem o comportamento **desejado**. Se divergirem, registre a lacuna: não descarte o requisito só porque ainda não existe no código. Em caso de divergência entre fala ambígua e documentação oficial sobre provedores, valide com suporte antes de propor comportamento irreversível.

# OBJETIVO

Diagnosticar com precisão como o Pulso está hoje e montar a **rota de transformação** até o template e os requisitos acima, em fases com portão. Você só escreve código depois que eu aprovar o plano.

# REGRAS

- **Fases 1 e 2 são somente leitura do PRODUTO, exceto criar documentos de auditoria e planejamento em `docs/auditoria/`.** Pode rodar comandos de inspeção e testes que comprovadamente não mutem bases protegidas. Não altere backend, frontend, infraestrutura, dependências, migrações, fixtures existentes ou arquivos de configuração; não faça commit. **NÃO suba/reinicie `make e2e-up`, `e2e-worker`, API ou Vite sem obter autorização e demonstrar que isso não mexerá em campanhas antigas.** Preflight com verificação de DB e processo obrigatório antes de qualquer E2E.
- **Antes de tudo execute `git status --short` e preserve todas as mudanças preexistentes.** Não limpe, resete, faça stash, checkout destrutivo ou sobrescreva nada. Se houver alterações sobrepostas, apenas registre.
- Não use credenciais reais, envie mensagens, acesse bases externas de leads, configure webhooks reais, faça compras ou migre WABA durante auditoria/planejamento. Não copie o vídeo nem a planilha real para o repositório.
- Nunca comite dados pessoais, o Excel real, o vídeo ou senhas. Fixtures de teste são **sintéticas** (gerador descrito em `04`, seção 6).
- **Não afrouxe a validação de opt-in** para "fazer a base Bodytech passar". A base não tem autorização de marketing (ver `04`, seção 4); isso é a decisão D2, não um bug.
- `WA_PROVIDER=mock` continua sendo o padrão. Produção só por variável de ambiente, nunca por código.
- A credencial da referência `/admin` foi fornecida pelo Victor fora deste pacote; **não a solicite nem a ecoe no chat ou em logs**. Se precisar inspecionar autenticação, use mecanismo seguro de credenciais/entrada local, sem gravá-la no repositório; nunca tente reproduzir o painel com dados pessoais reais em fixtures públicas. O documento `03` já descreve a referência autenticada.
- Nada destrutivo (drop, downgrade de migração, apagar dados, `git push --force`) sem me perguntar.
- Pesquisa externa: use a web e cite a URL. Não confie na memória para limites, preços ou webhooks da Meta/360dialog.
- A "Fase 2 do produto" (fila por vendedor, LLM classificando intenção, régua de vários disparos) está **fora do MVP**. Só garanta que o modelo de dados não a impeça.
- **Não transformar o sistema em outro produto nem clonar a lógica da landing de sorteio.** O Cluster `/admin` é referência de design, organização de dados e exportação; a lógica de campanha, identidade, autenticação por usuário, audit logs, worker, permissões e controles de envio do Pulso devem permanecer intactos.
- Investigue três caminhos de UI e recomende um com custo/risco: **(A)** evolução da rota existente `/campanhas/:id`; **(B)** rota aditiva de painel no Pulso, por exemplo `/painel/cluster` ou `/campanhas/:id/painel`, protegida pelas permissões existentes; **(C)** tema opcional amplo. A rota exata é proposta, não contrato: confira colisões nas rotas atuais. Para o MVP, **prefira um painel reutilizável e aditivo para demonstração, sem redesenhar de uma vez o wizard operacional**, salvo decisão D1 explícita.
- Trate a informação "histórico em janela única de 24h" como **hipótese da reunião**, não como fato confirmado para cliente direto 360dialog. Investigue as diferenças cliente direto/parceiro, suporte pré-onboarding, download do Hub e ingestão no Pulso (`06`, `07`).
- Junte as perguntas no fim de cada fase, em vez de interromper a cada dúvida.

# FASE 1 — AUDITORIA (somente leitura)

Percorra os blocos abaixo. Para cada achado: evidência (`caminho:linha`, saída de comando ou print), impacto, esforço (P/M/G).

**A. Inventário e saúde**
- Estrutura de pastas, versões (Python, Node, FastAPI, React, Postgres), como subir local e E2E, `Makefile`, `docker-compose.yml`.
- Rode a suíte de testes, o lint e o type-check. Reporte números (passou/falhou/pulou) e o que estiver quebrado.

**B. Modelo de dados**
- Liste tabelas e migrações. Verifique se existem: contatos com consentimento e trilha de origem, campanhas, destinatários, fila de envio, mensagens de saída, **mensagens de entrada**, **eventos brutos de webhook**, templates.
- Chaves de idempotência (evento do webhook, `wamid`, reimportação de arquivo).
- Onde caberiam `responsavel` (vendedor) e `status do contato` exigidos pelo Excel.

**C. Fluxo da campanha, ponta a ponta**
Upload → leitura do arquivo → mapeamento → validação → aprovação → fila → worker → provedor → webhook → status → funil → exportação. Para cada etapa: arquivo/função, teste que cobre, lacuna.

**D. Provedores**
- O que o `mock`, o provedor 360dialog e o Meta direto implementam hoje: template com variáveis, cabeçalho de mídia, botões de resposta rápida, tratamento por código de erro, retentativa, ritmo.
- O que falta para produção: autenticação, URL e verificação do webhook, ambiente sandbox × produção.

**E. Webhook**
Matriz "tipo de evento × modalidade direta/parceiro × destino efetivo × suportado? × persiste bruto? × idempotente?" para: `messages`, `statuses`, `history`, `smb_app_state_sync`, `smb_message_echoes` e erros (ex.: `2593109`). **Histórico pode ser baixado via Hub na conta direta**; portanto audite caminho de importação/reconciliação de arquivos além do endpoint de webhook. Confirme na documentação oficial e reporte o que depende do suporte.

**F. Frontend**
- Rotas e páginas, biblioteca de componentes, **como os estilos são definidos** (Tailwind? CSS vars? hardcoded?), onde estão as cores e fontes.
- Quanto custa aplicar os tokens de `03` (seção 4) via tema, e o que exige refatorar.
- Especificamente, audite se uma **nova rota aditiva no frontend** pode oferecer o dashboard inspirado no Cluster com KPIs, gráfico diário, leads/respostas recentes e exportação, consumindo APIs existentes. Diga se a API precisa de novos endpoints agregados, como evitar consultas N+1, como paginar, como validar permissão e como manter o mock funcional. Proponha um wireframe textual da tela desktop e mobile.

**G. Bugs B1–B7** (`02`, seção 2)
Reproduza cada um com passos, ache a causa provável no código e proponha a correção.

**H. Requisitos MVP-01 a MVP-11** (`02`, seção 3)
Matriz: existe / parcial / não existe, com evidência e esforço.

**I. Moeda e custo**
Onde "US$" e a tabela de preços estão definidos; moeda **real configurada para a WABA** e como manter preços em centavos/Decimal, taxas de câmbio se a cobrança ainda for USD e custo simulado vs faturado. Não trocar toda a UI para R$ sem confirmar contrato: cotar tabela oficial Meta da **região/categoria/data** e preservar rastreabilidade; resolver o bug de teto numérico implícito (B5).

**J. Segurança e LGPD**
Segredos no repositório ou em logs, autenticação e papéis, mascaramento de telefone, dados pessoais em logs, CPF (minimização), retenção, quem pode exportar.

**K. Prontidão para deploy**
Dockerfiles, compose de produção, healthchecks, migração no release, backups, logs, variáveis, webhook HTTPS, segredos e falhas de worker. Compare com `05`; **não comprar VPS**. Adicione matriz de custos completos Magalu SE1 x Akamai SP x Vultr SP, distinguindo valores oficiais e lacunas do checkout.

**L. O que a 360dialog já entrega pronto (MVP-10)**
Leia a documentação da 360dialog (Client e Partner): onboarding e coexistência, templates via API, webhooks, Hub, histórico e eventual analytics. Cruze com MVP-02 a MVP-08 e diga o que **não precisamos construir**, sem confundir ferramentas de parceiros com funcionalidades do contrato direto. **Abrir ticket/consultar suporte depende de autorização**; prepare a pergunta para o Victor encaminhar.

**Entregáveis da Fase 1**
- `docs/auditoria/AUDITORIA_PULSO.md` com: 1) resumo executivo em 10 linhas; 2) inventário; 3) matriz MVP; 4) bugs B1–B7 com causa; 5) riscos (segurança, LGPD, operação); 6) esforço por item; 7) perguntas.
- `docs/auditoria/360dialog-capacidades.md`.
- `docs/auditoria/MATRIZ_EVIDENCIAS.md`: para cada afirmação de integração, marque **comprovado no repo / oficial 360dialog / fala na reunião / hipótese / requer suporte**.

**Pare aqui** e me mostre o resumo executivo e as perguntas.

# FASE 2 — ROTA DE TRANSFORMAÇÃO (somente leitura)

Com a auditoria aprovada, escreva `docs/auditoria/PLANO_TRANSFORMACAO.md` e `docs/auditoria/DECISOES.md` (D1–D9 de `07`, cada uma com opções, recomendação e impacto no plano).

Use esta sequência de marcos como ponto de partida e ajuste ao que a auditoria mostrar:

| Marco | Entrega | Requisitos |
|---|---|---|
| **M0 — Fundações** | Revisar fluxo de dados e estado do wizard; correções B1, B2, B5; definir estratégia de tema e moeda correta do contrato WABA, sem quebrar o legado | B1, B2, B4, B5, D1 |
| **M1 — Modelo Excel** | Upload de `.xlsx` com auto-mapeamento do modelo `04`; fixture sintética; exportação no mesmo modelo com status e responsável preenchidos pelo Pulso | MVP-01, MVP-11, B7 |
| **M2 — Template visual / rota nova** | Tela de dashboard inspirada no `03` em rota aditiva protegida (ou justificativa técnica para refazer `/campanhas/:id`), responsiva e alimentada por APIs reais; manter wizard e painel operacional; funil | MVP-03, MVP-07, B3, B6 |
| **M3 — Mensagens cruas e histórico** | Persistência bruta de eventos e mensagens de entrada/saída/echo; canal do histórico **conforme contrato: webhook de parceiro ou extração do Hub de cliente direto**; rotas de API read-only, idempotência, retenção | MVP-05, MVP-06, MVP-08 |
| **M4 — Conexão real** | 360dialog sandbox → produção **somente após suporte confirmar procedimento de histórico e autorização expressa**; onboarding coexistente; templates apropriados e aprovados; prova de opt-in | MVP-02, MVP-04 |
| **M5 — Deploy** | `docker-compose.prod.yml`, Caddy, backups, monitor, runbook de incidente — **preparado**, executado só com meu OK | MVP-09 |

Mapeamento do template para o Pulso (proposta para você validar no plano):

| Template de referência | No Pulso |
|---|---|
| `BODYTECH · 31 OUT 2026` / `CLUSTER × BODYTECH` | parceiro/origem e data da campanha · cliente × parceiro |
| `Inscrições da campanha.` | `Resultado da campanha.` (ou o nome da campanha) |
| KPI `INSCRITOS 113` + "Atualizado em" | KPI principal **com definição não ambígua**, escolhido para a campanha (contatos elegíveis, aceitos ou entregues) + instante real da atualização; não apresentar aceitos como entregues |
| Funil (não existe na referência) | card logo abaixo do KPI: enviados → entregues → lidos → responderam → interesse / rejeição / opt-out / sem resposta |
| `Entradas por dia` + `INSCRIÇÕES HOJE` | entradas na base por dia (campanha de captação) **ou** respostas por dia (campanha de disparo), com o total de hoje, sempre em horário de Brasília |
| `Últimas inscrições` (até 100) | últimas respostas/contatos (até 100): Nome · `Abrir WhatsApp ↗` (plano B manual) · resposta/botão · status do funil · responsável · quando |
| `Baixar Excel com WhatsApp` | exportação no modelo `04` com status reais |
| `Atualizar base` | recarregar os dados (e, se fizer sentido, reimportar o arquivo) |
| Nota "alterações no arquivo não são sincronizadas" | substituída: o status e o responsável vêm do Pulso |
| Senha única de acesso | usuários e papéis do Pulso; se o cliente precisar ver, papel "cliente leitura" ou link com expiração |

Para cada marco, o plano traz: objetivo, arquivos e módulos afetados, migrações, testes novos, critério de aceite, como demonstrar em mock, riscos e como desfazer.

Inclua no plano **a proposta exata da rota** (ex.: `/campanhas/:id/painel`): URL/params, autorização e isolamento por usuário/tenant, endpoints GET, contrato JSON com exemplos sintéticos, agregações SQL e índices, componentes React e estados, CSS tokens, tratamento de 0 eventos/ausência de confirmação, testes de segurança, responsividade, sequência de migrações e estimativa de horas por marco. Compare a opção aditiva com a de substituir diretamente o relatório, evitando duplicação de lógica e quebra do wizard.

Antes de me mostrar, dê ao plano uma nota de 0 a 10 em três eixos: cobertura dos MVP, risco controlado e clareza dos passos. Se algum eixo ficar abaixo de 9, revise e reavalie.

**Pare aqui** e me mostre o plano resumido, as decisões D1–D9 com sua recomendação e as perguntas.

# FASE 3 — EXECUÇÃO (só depois do meu OK)

- Um marco por vez, numa branch própria, com commits pequenos.
- Cada marco termina com: testes verdes (novos e antigos), lint e type-check limpos, demo em mock descrita passo a passo, e atualização do `CLAUDE.md`/`README.md` quando mudar como rodar algo.
- Se aparecer algo que muda o plano, pare e me avise antes de seguir.

# FASE 4 — DEPLOY

Prepare tudo de `05` (compose de produção, Caddy, backup com teste de restauração, monitor, runbook). Não crie servidor, não aponte DNS e não troque `WA_PROVIDER` para produção sem minha autorização explícita.

# DEFINIÇÃO DE PRONTO DO MVP

- [ ] Importo o Excel no modelo Bodytech sem mapear nada à mão, e exporto no mesmo modelo com status e responsável preenchidos.
- [ ] Uma rota/painel protegido no Pulso segue o design da referência (ou o plano explica e justifica atualizar a rota existente), com boa experiência desktop/mobile, valores na **moeda real da cobrança** e horários de Brasília.
- [ ] Uma campanha real sai pela 360dialog e eu vejo entregue, lido, respondido e o botão clicado no funil.
- [ ] Toda mensagem do número (inclusive a digitada no celular da loja) fica no banco com o payload bruto.
- [ ] Há **evidência confirmada do caminho oficial do histórico desta conta 360dialog**; o Pulso o importou com IDs/reconciliação ou foi registrada formalmente sua indisponibilidade e o aceite de Felipe/Victor. O checkpoint de 24 h é conservador, não garantia contratual.
- [ ] O Felipe consulta as conversas cruas por rota de API somente leitura, sem baixar CSV.
- [ ] O sistema roda na VPS com reinício automático, backup diário testado e alerta de queda.
````
