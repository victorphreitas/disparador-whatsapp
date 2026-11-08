# 06 — Runbook de coexistência, histórico e mensagens cruas

**Status: RASCUNHO, não executar onboarding real ainda.** Na reunião `[00:28:13]–[00:30:57]` Victor e Felipe discutiram uma suposta janela inicial de **24 horas** e recuperação de até seis meses. **Essa regra não foi comprovada especificamente para o contrato direto da 360dialog**; tratá-la como hipótese operacional e usar T0+24h como prazo **interno conservador de observação**, não como garantia oficial de expiração. O objetivo que está confirmado pelo Felipe é guardar todo o tráfego novo e, **se o provedor permitir**, recuperar o histórico antigo.

## Fato externo crítico: cliente direto ≠ parceiro 360dialog

- A [documentação oficial Client / Webhook Reference](https://docs.360dialog.com/docs/messaging/webhook/webhook-reference) especifica que o `history` inicial vai **uma vez ao webhook configurado pelo parceiro**; **clientes diretos** sem esse webhook podem sincronizar e **baixar histórico pelo 360dialog Hub**.
- A [documentação Client / Coexistence](https://docs.360dialog.com/docs/resources/phone-numbers/coexistence) alerta que **a sincronização de histórico para cliente direto pode exigir configuração extra pelo suporte *antes do onboarding***.
- A [documentação Partner / Coexistence Webhooks](https://docs.360dialog.com/partner/onboarding/whatsapp-coexistence/coexistence-webhooks) descreve `history`, `smb_app_state_sync` e `smb_message_echoes` e seus destinos distintos. Ela **não deve ser aplicada automaticamente** à conta do Pulso, que parece um plano direto de US$59; verificar o tipo contratual de fato no Hub/suporte.
- A [documentação Client / Webhooks](https://docs.360dialog.com/docs/messaging/webhook) cobre `messages`, `statuses`, `errors` em tempo real.

**Bloqueio antes da ativação:** obter confirmação por escrito do suporte 360dialog para este número e contrato:

1. A conta é `direct client` ou `partner`? Existe alguma integração/parceiro gerenciando o onboarding?
2. **Como** o histórico antigo chega ao **nosso banco** neste plano: webhook `history`, download do Hub, arquivo, endpoint, período e formato? Existe procedimento suportado de importação do Hub para Pulso? Mídia tem limites próprios?
3. Existe mesmo janela rígida de 24 horas a partir de que T0, e qual o processo de reexecução? Confirmar também o período retroativo real ("até 6 meses" é hipótese da reunião).
4. `smb_app_state_sync` e `smb_message_echoes`: em que URL e quando chegam para **cliente direto**? Como validar eventos de mensagem do app e de outros dispositivos sem duplicidade?
5. O que acontece com sessões de WhatsApp Web/Desktop e com dispositivos vinculados durante onboarding? Como recuperá-los com segurança?
6. Que logs/eventos de recusa (por exemplo `2593109`) sinalizam histórico negado e como resolver?

Se o suporte não responder, **não presumir que históricos serão entregues automaticamente**; decidir com Victor/Felipe se a campanha pode seguir com captura somente futura. Registrar a aprovação do risco.

## Gate 0 — pré-requisitos para conectar

- [ ] Victor aprovou *explicitamente* conectar número real; loja confirmou janela operacional e responsável pelo aparelho. **Não conectar apenas para testar.**
- [ ] Testes com payloads **sintéticos** cobrindo `messages`, `statuses`, `errors`, `smb_message_echoes`, `smb_app_state_sync` e `history` se contratado. Nada depende de uma URL de parceiro sem confirmação.
- [ ] Webhook público HTTPS verificado, autenticação/assinatura conforme 360dialog, idempotência, persistência atômica rápida do evento bruto antes do ACK, processamento assíncrono, rastreio de falhas e reprocessamento seguro.
- [ ] Canal **oficial de histórico do cliente direto** (por exemplo download do Hub) validado e importador seguro preparado se necessário; planos de dedupe e reconciliação com mensagens novas.
- [ ] Postgres com capacidade e backup externo, restore ensaiado, métricas de webhook e alarmes. Definir retenção e controle de acesso a PII.
- [ ] Fluxo WhatsApp Business App ativo no celular da loja; aviso sobre dispositivos vinculados; pessoa com celular e acesso ao Hub presentes.
- [ ] Anotados protocolo do suporte, documentação vigente, IDs autorizados e responsáveis, sem salvar segredos em Markdown ou logs.

## Gate 1 — onboarding (T0) e evidências

1. Seguir **somente o fluxo de coexistência** da 360dialog validado para este tipo de conta; não migrar número para um fluxo que desative o app da loja.
2. Solicitar compartilhamento de histórico apenas no processo oficialmente disponível e consentido pela loja. Registrar se foi aceito, rejeitado ou não oferecido.
3. Registrar **horário exato T0**, timezone `America/Sao_Paulo`, versão do runbook, responsável da loja, contrato, tipo de cliente, método oficial de recuperação (Hub / webhook / não disponível).
4. Verificar imediatamente eventos **novos** de cliente (`messages`), app (`smb_message_echoes`), status (`statuses`) e erros, cada qual com confirmação de inserção crua e idempotência.
5. Se a recuperação for pelo **Hub**, baixar por interface autorizada, guardar arquivo bruto com controle de acesso, checksum, contagem e data, e importar **uma vez por ID**. Não assumir que o webhook de mensagens novas inclua o histórico.

## Gate 2 — monitoramento conservador (primeiras 24 horas como checklist interno)

| Marco interno | Evidência desejada | Falha / ação |
|---|---|---|
| T0 + 15 min | capturando mensagens novas e echoes | consultar logs, configurações e suporte; **não repetir onboarding** |
| T0 + 1 h | método de histórico iniciado ou extração pelo Hub confirmada, se disponível | abrir chamado e registrar impedimento; não inventar um prazo |
| T0 + 6 h | volume de mensagens e contatos, duplicados, falhas de parse e mídias pendentes | reprocessar só após idempotência e sem disparos reais |
| T0 + 20 h | relatório parcial de histórico e tráfego novo | escalar para suporte; decisão registrada de seguir sem histórico se necessário |
| T0 + 24 h | relatório de situação conforme prazo **interno**, não prazo contratual | concluir checkpoint; continuar ingestão se provedor suportar |

Métricas mínimas: raw events por tipo, última mensagem recebida e último echo da loja, lag da fila, eventos em quarentena, taxa de erro, quantidade de conversas, início/fim do período coberto, ausências e duplicidade. Alertas de paralisia do webhook, banco indisponível e queda de storage.

## Gate 3 — encerramento e aceite

- [ ] Mensagem de teste enviada **pelo app da loja** persistiu como `smb_message_echoes` (conforme documentação e contrato aplicáveis).
- [ ] Resposta do contato persistiu como `messages`; status entregue/lido, quando disponibilizado, como `statuses`.
- [ ] Histórico: importado e conciliado **ou** impossibilidade suportada por evidência do provedor e aceite do negócio. Não confundir histórico ausente com defeito de webhook.
- [ ] Auditabilidade: número de eventos, IDs externos, erros, registros idempotentes, cobertura temporal e export/consulta read-only.
- [ ] O fluxo de opt-in da base da Bodytech foi respeitado; nenhum disparo comercial automático com base em consentimento só para o sorteio.
- [ ] Felipe e Victor aprovam a passagem para tráfego real separadamente da ativação da infraestrutura.

> **Nunca reexecutar onboarding ou desconectar número só para tentar corrigir histórico** sem suporte da 360dialog e consentimento da loja; o impacto nos dispositivos e na continuidade da operação pode ser material.
