# 02 — Diagnóstico técnico: o que o Pulso já tem e o que falta para o MVP

> Versão sanitizada e versionável do diagnóstico feito a partir da reunião de 05/11/2026. Este arquivo é a fonte versionada
> dos identificadores **B1–B7**, **MVP-01 a MVP-11** e **D1–D7** citados nos outros documentos.
>
> O diagnóstico original (com falas literais, nomes de participantes e marcações de tempo da gravação) e as transcrições
> da reunião (`01_TRANSCRICAO_REUNIAO.md`, `01b_TRANSCRICAO_BRUTA.md`) são material de origem **local e confidencial**:
> ficam fora do repositório e não devem ser versionados. Aqui ficam só requisitos, decisões e rastreabilidade.
>
> O que segue descreve o que **apareceu na tela e foi combinado na reunião**. Cada item precisa ser confirmado no código
> antes de planejar (seção "Fase 1" do `00_PROMPT_MESTRE.md`). O estado de implementação está em
> `docs/auditoria/AUDITORIA_PULSO.md` (seção 9) e os marcos em `docs/auditoria/PLANO_TRANSFORMACAO.md`.

Papéis citados: **desenvolvedor** (responsável pelo Pulso), **parceiro comercial** do projeto e **responsável de negócio da cliente** (decisão D2).

---

## 1. Estado observado na data da reunião

### 1.1 Repositório e ambiente

- Pasta do projeto com `backend/`, `frontend/`, `alembic/`, `docker-compose.yml`, `Makefile`, `README.md`, `CLAUDE.md`,
  `.claude/`, `requirements*.txt` e o PRD em PDF.
- Ambiente E2E em `backend/.e2e/` com logs e pids de `api`, `vite` e `worker`. Frontend em Vite na porta 5174; API na 8002.
- Variáveis do `.env` de E2E (só os nomes): `WA_PROVIDER=mock`, `APP_ENV`, `FRONTEND_ORIGIN`, `MOCK_EMIT_WEBHOOKS`,
  `MOCK_WEBHOOK_TARGET`, `D360_API_KEY`, `META_ACCESS_TOKEN`, `ADMIN_EMAIL`, `ADMIN_NAME`, `ADMIN_PASSWORD`.

### 1.2 Interface (tema claro, sidebar verde-escura, marca "Pulso")

- **Topo:** selo `Simulação (mock)`, badge `SIMULAÇÃO` e seletor de workspace.
- **Menu:** Campanhas · Nova campanha · Templates · Contatos · Inbox *(desabilitado)* · Configurações *(desabilitado)*.
- **Campanhas** (`/campanhas`): filtro de status; colunas Nome, Status (`Rascunho`, `Em andamento` + "Aguardando próxima
  tentativa", `Concluída`), Criada em, Válidos, Enviados, Falhas, Progresso; paginação. Só campanhas de teste.
- **Nova campanha** (`/campanhas/nova`), assistente em 3 etapas:
  1. **Campanha e arquivo:** nome, descrição, ritmo (mensagens por segundo, nunca acima do limite global), teto de
     orçamento **em US$** (a campanha pausa se o custo estimado passar do teto), horário permitido (São Paulo), upload de
     **CSV** (vírgula, ponto e vírgula ou TAB; até 5 MB e 20.000 linhas), modelo de CSV para baixar, prévia de 5 linhas.
  2. **Mapeamento e validação** (Mensagem → Contatos → Variáveis → Cabeçalho → Botões → Validar):
     - template único ou por coluna do CSV; templates `pt_BR` cadastrados: `convite_evento_fotos`, `oferta_produto`,
       `reativacao_cliente`;
     - mapeamento de telefone, nome e opt-in, mais atributos opcionais (`local`, `data`, `foto_url`);
     - variáveis `{{1}}…{{n}}` por coluna ou valor fixo; cabeçalho de mídia por URL;
     - **botões com desfecho de funil** (ex.: "Quero minhas fotos" → Fotos · "Agora não" → Rejeição · "Parar promoções" →
       Opt-out);
     - prévia por destinatário com telefone mascarado e quadro "Como o opt-in foi entendido";
     - validação com aceite explícito, aviso de que validar atualiza o cadastro global, resultado oficial da API e
       relatório detalhado (motivo visto: "recebeu marketing recentemente").
  3. **Revisão e disparo:** custo, início e confirmação.
- **Detalhe da campanha** (`/campanhas/:id`): status, provedor, aprovação; progresso; cards de resultados, envios
  pendentes e contatos excluídos; configuração de envio (somente leitura após encerrar); orçamento (teto, custo estimado,
  custo real); abas Destinatários · Falhas · Funil; exportação CSV.
- Worker com retentativas; cenários de falha já exercitados em teste (erro, retentativa e proteção de contato).

### 1.3 Integração

- Provedor em uso: **mock**. O webhook já tinha sido testado com o mock e com o **sandbox da 360dialog** (relato na reunião).

## 2. Bugs e ajustes pedidos

| ID | O que | Origem | Observação |
|---|---|---|---|
| B1 | **Retomar campanha perde o arquivo**: ao sair e voltar, pede o CSV de novo | reunião | A tela avisa que o arquivo não fica salvo. Persistir o upload no servidor junto do rascunho |
| B2 | Retorno visual fraco ao arrastar e soltar o arquivo | reunião | Estado de "arquivo recebido" mais evidente |
| B3 | Hierarquia confusa na etapa de validação | reunião | Funciona, mas a ordem e o agrupamento confundem |
| B4 | Orçamento e custos em **US$** → exibir em **R$** | reunião | Moeda de UI ≠ moeda de faturamento (seção 4) |
| B5 | Orçamento preenchido com valor que o usuário não digitou | tela | Confirmar se é dado de teste ou bug de estado do formulário |
| B6 | Relatório da campanha fora do padrão visual de referência | reunião | Aplicar `03_TEMPLATE_REFERENCIA_ADMIN.md` |
| B7 | Upload só aceita **CSV** | tela | O modelo definitivo é **.xlsx** (`04_SPEC_EXCEL_LEADS.md`) |

## 3. O que falta para o MVP

Ordem de prioridade combinada na reunião. A coluna "Rastreabilidade" aponta onde o requisito é tratado nos documentos
versionados.

| ID | Requisito | Critério de pronto | Rastreabilidade |
|---|---|---|---|
| MVP-01 | **Importar o modelo Excel da Bodytech** (definitivo para as próximas campanhas), com auto-mapeamento | Subir o .xlsx do formato `04` sem mapear coluna à mão; zeros à esquerda preservados; reimportar o mesmo arquivo não duplica (chave `Protocolo`) | `04`; AUDITORIA §9; PLANO M5 |
| MVP-02 | **Converter as mensagens das campanhas em templates** (a mensagem do link `wa.me` vira template Meta) e sincronizar templates aprovados | Rascunho do template com variáveis mapeadas; lista de templates do Pulso igual à da conta | AUDITORIA §9; `360dialog-capacidades.md` |
| MVP-03 | **Aplicar o template visual de referência** | Ver D1 e `03` | `03`; AUDITORIA §9; PLANO M6 |
| MVP-04 | **Conexão real**: sair de mock e sandbox, 360dialog em produção, número da loja em coexistência | Mensagem real enviada e status `delivered`/`read` recebido pelo webhook de produção | AUDITORIA §9; `360dialog-capacidades.md`; PLANO M9; `CHECKLIST_CONEXAO_REAL_HOMOLOG.md` |
| MVP-05 | **Guardar todas as mensagens, cruas, em tempo real** (recebidas, enviadas pela API e enviadas pelo app da loja) | Toda mensagem do número aparece no banco com o payload bruto, inclusive as digitadas no celular da loja (`smb_message_echoes`) | AUDITORIA §9; `360dialog-capacidades.md`; PLANO M2 |
| MVP-06 | **Recuperar o histórico prévio, quando a modalidade de contrato permitir**, e preservar o bruto | Confirmar 360dialog **direto × parceiro**; webhook `history` **ou** download pelo Hub + importação idempotente; 24h só como checkpoint conservador até confirmação do suporte | `06`; AUDITORIA §9; PLANO M8 e M9 |
| MVP-07 | **Funil de apuração**: enviados → entregues → lidos → responderam → interesse / rejeição / opt-out / sem resposta | A aba "Funil" mostra essas etapas com números e % por campanha | AUDITORIA §9; PLANO M3 |
| MVP-08 | **Acesso aos dados crus para análise com IA**: rotas de API (conversas, conversas das últimas N horas) e/ou usuário de banco **somente leitura** | O parceiro consulta as conversas sem baixar CSV e sem poder alterar nada | D5; `CONTRATOS_E_DADOS.md`; AUDITORIA §9; PLANO M4 |
| MVP-09 | **Deploy em VPS** (São Paulo de preferência), banco resiliente e plano de recuperação | Ver `05_DEPLOY_DOCKER_VPS.md` | `05`; D4; AUDITORIA §9; PLANO M7 |
| MVP-10 | **Mapear o que a 360dialog já entrega pronto** antes de construir | Documento `docs/auditoria/360dialog-capacidades.md` cruzando a doc com MVP-02 a MVP-08 | `360dialog-capacidades.md` |
| MVP-11 | **Exportar no mesmo modelo Excel**, com "Status do contato" e "Responsável" preenchidos pelo Pulso | O Excel exportado abre igual ao de referência, com status reais | `04`; D7; AUDITORIA §9; PLANO M5 |

**Fase 2 (explicitamente futura):** fila de contatos por vendedor, com script, objeções e contra-argumentos; LLM
classificando a intenção das respostas; régua de vários disparos (D0, D+3, D+7) com teto de gasto; segmentação de
propensos. Não implementar agora, mas **não bloquear** no modelo de dados (ex.: `assigned_to` no contato ou na conversa).

## 4. Verificação externa e grau de certeza

**Coexistência e histórico (MVP-04, 05, 06)**

- **Confirmado na documentação oficial da 360dialog:** `messages`, `statuses` e `errors` são webhooks de mensagens novas e
  estado ([Client / Webhooks](https://docs.360dialog.com/docs/messaging/webhook)).
- **Confirmado, porém específico da modalidade:** a [referência oficial de webhooks](https://docs.360dialog.com/docs/messaging/webhook/webhook-reference)
  afirma que `history` vai **uma vez ao webhook configurado pelo parceiro**; **clientes diretos podem sincronizar e baixar
  o histórico pelo 360dialog Hub**. A [documentação de coexistência Client](https://docs.360dialog.com/docs/resources/phone-numbers/coexistence)
  adverte que cliente direto pode precisar de **configuração pelo suporte antes do onboarding**.
- **Confirmado para eventos de parceiro (não estender automaticamente a cliente direto):** `history`,
  `smb_app_state_sync` e `smb_message_echoes` têm **destinos distintos** em
  [Partner / Coexistence Webhooks](https://docs.360dialog.com/partner/onboarding/whatsapp-coexistence/coexistence-webhooks).
  O erro `2593109` aparece como compartilhamento negado ou desabilitado: conferir com o suporte no contrato da cliente.
- **Hipóteses da reunião, ainda não confirmadas na documentação oficial Client da 360dialog:** janela fixa de 24h;
  histórico retroativo de até seis meses; um único pedido por onboarding; mídia por 14 dias; limite de 20 msg/s. Não
  codificar prazos nem conduzir desconexão ou reonboarding por inferência de outro BSP. Confirmar com a 360dialog
  **antes de qualquer integração real** (`06` e `07`).
- **Não verificado:** o efeito da coexistência sobre as sessões de WhatsApp Web/Desktop da loja. Confirmar na
  documentação da 360dialog e da Meta.

**Cobrança em reais (B4)**

- Moeda de UI ≠ moeda de faturamento. A auditoria deve identificar a moeda de faturamento da WABA e conferir a tabela
  atual na [documentação oficial de preços da Meta](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing.md)
  e na 360dialog. Valores citados em materiais de terceiros não são tabela confiável e não devem ser fixados no software.

## 5. Decisões iniciais (ampliadas em `07`)

| ID | Decisão | Opções | Recomendação |
|---|---|---|---|
| D1 | Alcance do "template" | (a) atualizar relatório/painel existente · (b) **nova rota aditiva** `/campanhas/:id/painel` com visual Cluster · (c) tema novo no Pulso inteiro | (b) para o MVP: preserva o assistente e a lógica operacional, compartilha dados e permite evoluir o tema sem regressão |
| D2 | Base Bodytech sem opt-in de marketing | template de **utilidade** (resultado do sorteio) · coletar opt-in de marketing nas próximas landings · seguir com o link `wa.me` manual para esta base | Não afrouxar a validação; decisão do responsável de negócio da cliente |
| D3 | Número | coexistência no número atual da loja · número novo só da API | Coexistência (a loja continua usando o app) |
| D4 | Hospedagem | ver `05` | Magalu Cloud Sudeste SE1 como referência inicial; comparar com Akamai/Linode SP e cotar Vultr SP; nenhuma contratação sem aprovação |
| D5 | Acesso do parceiro aos dados | usuário Postgres somente leitura via túnel SSH · rotas de API somente leitura com token · ambos | Rotas de API primeiro (auditáveis); usuário de banco só leitura como opção |
| D6 | CPF | importar e guardar · não importar | Não importar enquanto não houver finalidade (minimização) |
| D7 | Formatação do Excel exportado | idêntico ao de referência · mesmas colunas + cabeçalho em negrito e linha congelada | Mesmas colunas, na mesma ordem; formatação extra só com aprovação do parceiro |

## 6. Segurança e privacidade

- A gravação da reunião mostra credenciais do ambiente E2E local e uma planilha com dados pessoais de inscrições.
  **Tratar o vídeo e as transcrições como confidenciais**: não versionar nem enviar a ferramenta pública. Credencial vista
  na gravação e usada fora do E2E local deve ser trocada.
- Credenciais do painel de referência não ficam em nenhum arquivo do repositório.
