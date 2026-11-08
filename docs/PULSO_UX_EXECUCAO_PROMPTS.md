# Pulso/Cluster — UX/UI com segurança de negócio

Data: 02/11/2026. Acompanhamento do E2E mock: o usuário já testou criação de campanhas e encontrou fricções no assistente e na tela de detalhe. **Este plano interrompe temporariamente os próximos testes funcionais para aprimorar a jornada; depois retoma a bateria E2E mock e o roadmap R2/R3.**

## Como ativar a skill no Claude Code

Colocar o arquivo entregue `SKILL.md` exatamente em:

`.claude/skills/pulso-ux-ui/SKILL.md`

Essa é uma **skill de projeto para Claude Code**, não uma instalação pessoal no ChatGPT. A descoberta em `.claude/skills/<nome>/SKILL.md` é documentada pela Anthropic. No prompt, pedir que o Claude Code leia e utilize `/pulso-ux-ui`. Se o plugin oficial `frontend-design` já existir no ambiente, usá-lo apenas como complemento de estética e composição; a skill Pulso define as regras de negócio e de qualidade.

## Quadro de observações de Victor (base para investigação, não diagnóstico fechado)

1. **Template pouco descobrível:** existe na etapa 2, mas o usuário não identificou a seleção ao criar a campanha.
2. **Etapa 2 excessivamente longa:** mapeamento, tipos de template, variáveis, cabeçalho, botões, opt-in, validação e relatórios aparecem num fluxo vertical extenso.
3. **Tempo confuso:** no primeiro passo há janela de envio, no último “Enviar agora/Agendar”, e o usuário não sabe se uma campanha em andamento vai disparar diariamente.
4. **Status confuso:** exemplo com seis aceitas, uma falha e uma adiada; campanha exibe “Em andamento” mesmo com zero na fila. Precisamos ler o estado e os agendamentos reais.
5. **Editabilidade obscura:** o usuário espera editar período, ritmo e teto depois de iniciar. Decisão D34 e contratos atuais podem bloquear isso; não oferecer ações sem suporte real.
6. **Preview e botões:** o usuário quer que escolhas e mudanças apareçam imediatamente na representação da mensagem. Separar conteúdo aprovado do template de classificação interna dos botões.
7. **Campanhas de teste afetam contatos seguintes:** print com 10 linhas/1 válida e várias exclusões por marketing recente e supressões. Explicar sem que pareça falha de importação.
8. **Rótulos confusos:** MOCK e SANDBOX simultâneos; “Enviada” versus entregue; validação 1/10 e confirmação de configuração precisam de copy clara.

---

## Prompt UX-00 — auditoria e proposta (executar primeiro; somente leitura)

```text
PULSO UX-00 — CONSULTORIA DE JORNADA, SEM IMPLEMENTAÇÃO

Atue com a skill /pulso-ux-ui do projeto. Caso exista a skill oficial
frontend-design, use-a como complemento estético, preservando a paleta atual.

Leia CLAUDE.md, docs/contexto.md, PRD, decisões D30/D34 no plano v1.2,
as rotas do frontend, contratos do backend, tipos da campanha, testes e a
implementação de preview e mapeamento de botões.

Contexto: o E2E mock está ativo em 5174/8002, com worker mock e banco
disparador_e2e_tmp. Usuário testou campanhas, viu status em andamento
mesmo com envios aceitos e ficou confuso sobre template, janela diária,
agendamento e edição após start.

TAREFAS
1. Reconstruir a jornada atual com as três etapas e localizar a escolha
   'Um para todos / Coluna do CSV'.
2. Verificar a semântica do status 'Em andamento' e quando a campanha
   pode ficar aberta por retries, adiamentos e janela. Informar fontes.
3. Explicar exatamente quais campos podem ser editados em draft,
   scheduled, running, paused, completed e cancelled, conforme contratos
   verdadeiros. Não inventar reenvio diário ou recorrência.
4. Auditar como template, idioma, variáveis, mídia, modo CSV e mapeamento
   de desfecho de botões afetam o preview. Distinguir labels fixos do
   template aprovado de outcomes internos da campanha.
5. Identificar riscos de clareza, hierarquia, estados vazios, mensagens
   de erro, feedback, acessibilidade e perda de estado entre etapas.
6. Propor antes/depois das telas: novo assistente, revisão e detalhe.
   Preservar três etapas principais e paleta atual.
7. Priorizar por severidade, valor ao usuário e risco de regressão.
8. Incluir matriz de testes concretos (Vitest/RTL + navegador) para
   cada campo e mudança proposta, incluindo casos inválidos.
9. Separar melhorias puramente frontend de mudanças que requerem nova
   regra/backend/decisão do Product Owner.
10. Propor implementação faseada UX-01 (assistente), UX-02 (detalhe),
    UX-03 (teste E2E), com arquivos estimados e rollback.

RESPEITAR
- Não alterar código, dados, migrations, env, portas, bancos ou processos.
- Não acessar 360dialog nem disparar mensagens reais.
- Não executar make test completo, e2e-down, commit ou push.
- Não limpar o banco descartável; preservar campanhas já criadas.

Entregue um relatório de consultoria e aguarde minha aprovação antes
de iniciar UX-01.
```

## Prompt UX-01 — melhorar o assistente, só após aprovar UX-00

```text
PULSO UX-01 — IMPLEMENTAR CLAREZA DO ASSISTENTE

Use /pulso-ux-ui e o desenho UX-00 aprovado. Antes de editar, verifique
git status e preserve todas as mudanças preexistentes.

Escopo desta etapa: somente layout, texto e interação do frontend para
criar campanha em até 3 etapas, mantendo paleta e contratos atuais.

Aceite mínimo:
1. Escolha do template óbvia, com modo único ou por linha CSV.
2. Prévia por destinatário ligada ao template/idioma/variáveis reais.
3. Mudanças na configuração refletem resumo/preview sem estado stale.
4. Outcomes dos botões alteram apenas classificação/resumo, não o texto
   fixo dos botões de templates aprovados.
5. Janela de envio e data de início diferenciadas e explicadas.
6. Mensagens claras para opt-in, duplicados, frequência, supressão e
   impeditivos de avançar.
7. Voltar entre etapas mantém dados, validações e prevenção de duplicata.
8. Revisão final informa mudanças possíveis e exige confirmação correta.
9. Navegação de teclado, labels, foco e avisos acessíveis.

Não alterar lógica de envio, backend, banco, worker, provider, autenticação
ou regras de editabilidade. Não adicionar botões sem ação verdadeira.

Execute testes unitários/frontend e lint pertinentes. Nenhum teste que
crie/apague banco sem nova autorização. Use inspeção visual em navegador
se houver ferramenta apropriada e relatório de diferenças.

Não faça commit/push. Aguarde revisão.
```

## Prompt UX-02 — acompanhamento e editabilidade, após UX-01

```text
PULSO UX-02 — TELA DE CAMPANHA: ESTADO EXPLICÁVEL

Use /pulso-ux-ui e o UX-00 aprovado. Inspecione novamente as máquinas de
estado e os contratos reais antes de editar.

Objetivos de frontend:
1. Exibir status compreensível com motivo de espera e próximo evento
   quando esses dados existirem no backend.
2. Diferenciar aceito pela API, entregue, lido, falha, adiado, unknown
   e cancelado, sem induzir a acreditar que 'sent' é 'delivered'.
3. Auditar denominadores de progresso, contagens e linguagem de etapas.
4. Exibir janela, ritmo e orçamento como resumo facilmente encontrado.
5. Mostrar edição apenas se o backend realmente autorizar naquele estado.
6. Se a edição pós-start não for permitida, tornar a limitação clara e
   oferecer apenas ações existentes de pausa/retomada/cancelamento.
7. Tornar impacto de pausar/cancelar visível com confirmações e feedback.
8. Resolver a ambiguidade de badges MOCK/SANDBOX sem mascarar o provider.

NÃO implementar por conta própria:
- recorrência diária;
- reprogramação de envio após start;
- edição de ritmo, janela ou orçamento de running/paused;
- clonagem de campanhas sem contrato;
- novas migrações ou endpoints.

Para qualquer funcionalidade desejada acima, apresentar um mini-PRD
separado com invariantes, estados, API, RBAC, audit trail, concorrência e
testes, solicitando autorização explícita antes de implementar.

Validar com testes de UI por estado, incluindo campanha com fila vazia
e retries de 24h. Não tocar banco real/sandbox, não make e2e-down,
não enviar mensagens reais, não commit/push. Aguarde revisão.
```

## Prompt UX-03 — regressão navegável, após UX-02

```text
PULSO UX-03 — PROVA DE PONTA A PONTA DO NOVO UX

Execute primeiro um plano de preflight e peça autorização separada para
qualquer mutação no banco descartável. Nunca use make test completo
sem permissão porque ele altera disparador_test.

Com aprovação, usar apenas API 8002, frontend 5174, provider mock e DB
disparador_e2e_tmp. Preservar dados anteriores e não executar e2e-down.

Testes obrigatórios:
- Primeiro uso: 5 destinatários fictícios inéditos, sem finais de erro.
- Template único e template por coluna, preview por destinatário.
- Troca de idioma/variáveis e de mapeamento de botão: feedback correto.
- Revisão com custo e horários, confirmar configuração e iniciar.
- Campanha aceita: resultado claro, sem prometer entrega ou leitura.
- Segundo cenário: erro, supressão, retry 24 h, unknown; estado informa
  por que continua aberta e a próxima tentativa quando possível.
- Pausa/retomada/cancelamento com efeitos no worker.
- Campanha draft versus running: edição permitida e bloqueada coerente
  com backend; 409 de config_version tratado sem perda silenciosa.
- Acessibilidade, teclado, responsividade e recuperação após erro.

Reportar evidência da UI, APIs, worker, banco e testes; diferenciar
resultados confirmados de observações. Zero rede externa, zero tráfego
360dialog, nenhuma alteração nos três bancos existentes.

Não apagar banco nem encerrar serviços automaticamente. Aguarde revisão.
```

## Depois do ciclo UX

1. Medir sucesso de tarefa com Victor e, idealmente, um analista real (Arede) e um gestor, sem dicas durante os primeiros 5 minutos. Ajustar pontos observados; “nota 9/10” é meta de experiência, não veredito automático.
2. Retomar o roadmap técnico onde parou: fechar E2E mock e cleanup autorizado, R2 M2/M3, R3 processamento, funil/inbox, sandbox controlado, produção.

### Fontes oficiais de consulta

- Skill oficial de referência visual: https://github.com/anthropics/skills/blob/main/skills/frontend-design/SKILL.md
- Estrutura oficial de skills do Claude Code: https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview
- WCAG 2.2: https://www.w3.org/TR/WCAG22/
- Padrão de revisão de respostas: https://design-system.service.gov.uk/patterns/check-answers/
