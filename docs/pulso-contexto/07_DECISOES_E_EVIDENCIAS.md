# 07 — Matriz de evidências, riscos e decisões para a auditoria do Pulso

**Data-base:** 05/11/2026. **Este documento não comprova o estado do repositório local**; os trechos do vídeo e as anotações anteriores devem ser confrontados com código, `git status`, testes e documentação oficial. A palavra “template” significa **referência de design e apresentação de dados**, nunca autorização para clonar a lógica inteira ou os dados pessoais do site Cluster.

## A. Rastreabilidade das evidências

| Afirmação relevante | Proveniência | Confiança / ação na auditoria |
|---|---|---|
| O Pulso já possui wizard CSV → validação → fila/worker/mock → progresso/resultado | telas do vídeo e prints 05/11, `02`, seções 1 e 2 | Alta como **interface observada**; auditar contratos e testes atuais |
| B1 retomar perde CSV, B4 exibe US$, B5 teto inesperado, B7 somente CSV | gravação, `02` | Evidência visual; causa raiz ainda **não** demonstrada no código |
| Felipe quer o design Cluster × Bodytech no relatório do Pulso | reunião `01`, ~00:18:37; `03` | Alta para intenção; **alcance do redesign** requer D1 |
| Excel definitivo tem 20 colunas, base de 113 cadastros, 100% sem opt-in de marketing | anotações sobre Excel de referência em `04`; número observado no admin | Alta para **amostra de 05/11**; base pode ter mudado; não distribuir dados reais |
| Contrato da 360dialog inclui coexistência em app atual e recepção de mensagens | intenção e histórico do projeto; documentação Client | Requer confirmar **tipo e estado do contrato** de Victor, sem exibir chaves |
| Eventos novos `messages`, `statuses`, `errors` | docs oficiais 360dialog Client | Confirmado como categoria de webhook; auditar payloads atuais |
| `history` chega uma vez ao webhook do **parceiro** | docs oficiais 360dialog Client + Partner | Confirmado **para parceiros**, **não presumir** no contrato direto |
| Cliente **direto** pode sincronizar/baixar histórico pelo 360dialog Hub | docs oficiais 360dialog Client | Confirmado como opção documentada; suporte pode exigir configuração prévia |
| Janela fixa de 24h e 6 meses retroativos | participantes da reunião, ~00:29:42 | **Hipótese**, **não validada oficialmente para esta conta**; não codificar como limite |
| Magalu SE1 2vCPU/4GB/40GB = R$102,99/730h | tabela oficial Magalu (vigente 02/10/26) | Confirmado como **referência**, preço real e complementos só no checkout |
| Linode SP 2vCPU/4GB/80GB = US$33,60/mês | tabela oficial Akamai São Paulo | Confirmado como preço publicado, não como custo final |
| Vultr Cloud Compute em São Paulo pode ter preço regional | docs oficiais Vultr | Confirmado em princípio, mas **cotação SP não confirmada** |
| Hetzner não oferece datacenter Cloud no Brasil | página oficial Hetzner Cloud locations | Confirmado para a listagem consultada; não atende requisito SP |

### Links primários que o Claude deve reabrir

- 360dialog Client / Webhooks: https://docs.360dialog.com/docs/messaging/webhook
- 360dialog Client / Webhook Reference: https://docs.360dialog.com/docs/messaging/webhook/webhook-reference
- 360dialog Client / Coexistence: https://docs.360dialog.com/docs/resources/phone-numbers/coexistence
- 360dialog Partner / Coexistence: https://docs.360dialog.com/partner/onboarding/whatsapp-coexistence/coexistence-webhooks
- Meta Business Messaging Pricing: https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing.md
- Magalu Cloud tabela oficial SE1: https://docs.magalu.cloud/docs/finops/bss/price/price-list
- Akamai São Paulo: https://www.akamai.com/cloud/pricing/sao-paulo
- Vultr Cloud Compute: https://docs.vultr.com/product-overviews/cloud-compute
- Vultr preços por região: https://docs.vultr.com/support/platform/billing/is-pricing-the-same-in-all-data-center-locations
- Hetzner Cloud regiões: https://docs.hetzner.com/cloud/general/locations/

## B. Decisões que o Claude deve levar ao Victor, com recomendação provisória

| ID | Decisão e alternativas | Recomendação pré-auditoria |
|---|---|---|
| **D1** | Nova rota de dashboard Cluster; redesenhar somente `/campanhas/:id`; tema Cluster para **todo** o Pulso | **Rota aditiva protegida** com componentes de dashboard reutilizáveis. Menor risco para o fluxo E2E existente. Confirmar após auditoria de rotas/design system. |
| **D2** | Promover base Bodytech sem opt-in de marketing; contato estrito sobre sorteio; atualizar landing para coletar autorização futura; comunicação manual individual | **Não enviar marketing** para base antiga sem fundamento e prova de consentimento. Separar aviso de sorteio de oferta comercial e revisar com responsável jurídico/negócio. |
| **D3** | Coexistência no WhatsApp Business atual vs número exclusivo API | Coexistência, **sujeita à confirmação** de estado e modalidade da 360dialog. Nunca desconectar sem autorização da loja. |
| **D4** | Magalu SE1 x Akamai SP x Vultr SP x Hetzner externa | Cotar **Magalu SE1 primeiro**, Akamai SP segundo, Vultr SP no checkout; exigir custo total e disponibilidade. |
| **D5** | API read-only paginada para Felipe vs acesso direto PostgreSQL | API read-only autenticada, com campos filtrados, trilha de auditoria e escopo por parceiro; banco direto é opção posterior restrita. |
| **D6** | Importar e armazenar CPF, CEP, sexo e idade vs descartar | Princípio de minimização: sem armazenar CPF até justificar finalidade. Documentar impacto na reexportação fiel. |
| **D7** | `.xlsx` com 20 colunas idênticas, versus colunas extras | Manter **20 cabeçalhos e ordem como contrato de compatibilidade**; propor colunas adicionais somente se cliente aprovar. |
| **D8** | Histórico: recebimento via webhook, extração do Hub, ou iniciar sem histórico | Confirmar **contrato cliente direto/parceiro com 360dialog**; não fazer onboarding sem procedimento e aceite explícito do possível histórico indisponível. |
| **D9** | UI em R$ sempre vs moeda real WABA com apresentação local | Usar **moeda real do contrato** como fonte financeira; UX pode mostrar estimativa convertida com taxa/data explícita. Evitar troca silenciosa de USD para BRL. |

## C. Escopo do dashboard de referência — o que exatamente construir

**Não é uma segunda landing page de sorteio.** A nova rota, caso aprovada, deve usar a autenticação JWT/RBAC do Pulso e permitir visualizar **uma campanha** (ou tenant/cliente, conforme arquitetura existente), preservando seu ID e estado. Modelo proposto:

1. Cabeçalho com origem da campanha, branding configurável, título claro, atualização real e selo `mock`/produção, sem confundir um com outro.
2. Card de KPI principal com etiqueta inequívoca (elegíveis/aceitas/entregues/responderam). Se for mock, **não apresentar “entregues”** quando o provedor apenas aceitou.
3. Funil com **denominadores explícitos**: elegíveis, aceitas pela API, entregues confirmadas, lidas, responderam, interesse/rejeição/opt-out; estados mutuamente exclusivos onde fizer sentido e dados indisponíveis como “sem confirmação”, não zero fictício.
4. Evolução diária em horário `America/Sao_Paulo`, incluindo dias com zero, com tooltip ou tabela acessível, e opção de métrica (aceitas/entregues/respostas) apenas se a API oferecer dados válidos.
5. Lista paginada de últimos contatos/respostas; número mascarado, ação de abrir conversa/WhatsApp condicionada a permissão e política de contato, filtros por status, buscas e exportação auditável.
6. Exportação em `.xlsx` com 20 cabeçalhos (quando aplicável), mapping de consentimento, status/responsável reais e **proteção contra formula injection** em qualquer valor importado.
7. Responsividade: celular, notebook e desktop; contraste e teclado; estados de loading/sem dados/erro/negado, sem crash ao encontrar campanha vazia, 100k destinatários ou série longa.

**Separação indispensável:** `CampaignDetailPage` operacional existente continua útil para pausar, retomar, cancelar, consultar erros, orçamento, janelas e audit logs. A nova rota é uma visão executiva. Reutilizar hooks e contratos atuais onde possível, não duplicar regras de negócio no frontend.

## D. Casos obrigatórios de teste E2E **isolado e sintético**, somente depois do OK

1. `A_sucesso`: importar CSV A/Excel sintético, consentimento afirmativo real, cinco números de teste -> cinco tentativas aceitas pelo mock; diferenciar **aceita** de entregue/lida.
2. `B_falhas`: CSV B com número inválido, negativa de opt-in, template ausente, DDD faltando, número com final `0000` (supressão mock), final `1111` (adiamento/cap), final `2222` (retry), timeout/resultado desconhecido e contato previamente abordado (frequency cap). **B depende da execução anterior de A** se o fixture compartilha contato e espera bloqueio de Ana por cap; rodar A antes, em **banco descartável isolado**.
3. `C_consentimento`: 20 colunas no padrão Bodytech com `Autorização marketing=Não coletada`: sistema **não** deve enviar template comercial; validação deve explicar motivo. Testar fórmula maliciosa em célula de texto e preservação de zeros à esquerda.
4. `reimport`: mesmo `Protocolo` 2x não duplica lead; telefone repetido em protocolos diferentes não perde a inscrição, respeita contato global.
5. `idempotência-webhook`: mesmo `wamid` e evento repetidos, fora de ordem, status antes da mensagem, evento desconhecido; raw evento armazenado e projeções consistentes.
6. `echo-app`: payload `smb_message_echoes` válido, sem disparo na API, persistido como saída via app (fonte diferenciada).
7. `hub-history`: arquivo sintético reproduzindo forma **confirmada** de exportação do 360dialog Hub (não inventar contrato), importar 2x sem duplicar e relacionar com conversa já existente.
8. `recuperação`: API e worker reiniciados contra **DB de teste exclusivamente autorizado**, sem dupla entrega após timeout, sem misturar campanhas; backup e restore verificados.
9. `visual`: snapshot/Playwright da rota Cluster, sem dados pessoais, acessibilidade básica, navegação mobile, UTC → Brasília, datas sem evento, tabela muito grande e filtro de workspace/tenant.

**Observação E2E:** em 05/11/2026 o Victor já realizou o teste A e o B no mock; o B apresentou 6 válidos, 8 ignorados, 2 aceites, 2 falhas definitivas, 1 resultado desconhecido e 1 adiado com retry no dia seguinte. A campanha `UX03B - Teste A - Sucesso` antiga ainda possuía pendências. **Nenhum comando de reset/reboot/worker é seguro só porque o banco se chama `e2e`**: executar preflight, guardar baseline, confirmar alvo e obter autorização antes de mutar qualquer coisa.

## E. Critérios de bloqueio e segurança de dados

**Bloquear** alteração de WABA/número, envio real, importação de base real, compra de servidor e deploy até aceites separados. **Bloquear** modificação da regra de opt-in com o objetivo de passar leads do sorteio. **Bloquear** upload de vídeo, Excel e dumps com CPF/telefone para Git, logs de console ou ferramentas externas de IA. Use fixtures artificiais.

Entrega da auditoria deve trazer **comprovado / parcial / ausente / desconhecido**, apontar `arquivo:linha`, risco, esforço, dependências e próximo teste. Entrega do plano deve conter por marco o contrato de API, migração (com reversibilidade), front, testes, demo, rollback e decisão que o desbloqueia. **Parar para o Victor aprovar** antes de implementar.
