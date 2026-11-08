# 360dialog — capacidades cruzadas com o MVP do Pulso (MVP-10)

**Pesquisa em 05/11/2026**, só na documentação pública. Nenhuma chamada à API, nenhum ticket aberto.
- **Fontes Client:** páginas `.md` oficiais de `https://docs.360dialog.com/docs/...`, índice em `https://docs.360dialog.com/docs/llms.txt`.
- **Fontes Partner:** `https://docs.360dialog.com/partner/...`.
- **Fontes Meta:** `developers.facebook.com`.
- **Regra:** o que está só na doc **Partner** não vale automaticamente para o Pulso, que tudo indica ser **cliente direto**, plano Regular de US$ 59. Isso ainda precisa ser confirmado (pergunta 1 da §6).

## 1. Planos e cobrança

| Fato | Fonte |
|---|---|
| Assinatura: Regular 49 EUR / 59 USD; Premium 99 EUR / 119 USD; Higher Throughput 249 EUR / 299 USD por mês. Assinatura só em EUR/USD | https://docs.360dialog.com/docs/get-started/pricing.md |
| Mensagens pelos rate cards da Meta; a 360dialog cobra em **EUR, USD e INR** | idem |
| Moeda da WABA (WAAC) pode ser trocada no Hub ("Messaging Currency"): **EUR, USD, INR, BRL upon request**. A troca cria uma WAAC nova e migra números e templates | https://docs.360dialog.com/docs/hub/waac-currency-change.md |
| Pix e boleto para clientes brasileiros | https://docs.360dialog.com/docs/hub/billing/brazil-pix-and-boleto-payments.md |
| Marketing por Cloud API (`/messages`): **+7%**; pelo Marketing Messages API: sem sobretaxa | https://docs.360dialog.com/docs/resources/marketing-messages.md |
| Meta: BRL disponível desde 01/07/2026 para Sold-To Brasil; contas não BRL elegíveis migram até 30/06/2027; cobrança só por mensagem **entregue**; utility em janela aberta passou a ser cobrado em 01/10/2026 | https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing |

## 2. Envio e templates

| Capacidade | Situação na 360dialog | No Pulso |
|---|---|---|
| `POST /messages` (waba-v2) | Documentado (servidor `https://waba-v2.360dialog.io`) | `D360_MESSAGES_PATH=/messages` em produção (`backend/.env.example:46`) |
| `POST /marketing_messages` com `product_policy` `STRICT` ou `cloud_api_fallback` | Documentado; exige aceitar os termos do MM API no Hub, por portfólio | Implementado com `STRICT` (`backend/app/providers/d360.py:79-99`, `payload.py:10-12`) |
| Listar templates `GET /v1/configs/templates` | Documentado | Usado (`d360.py:129-135`) |
| **Criar e editar templates** `POST /v1/configs/templates`, `/message_templates` | Documentado, e há também a UI do Hub | **Não implementado**: não precisa para o MVP (usar o Hub) |
| Analytics de template (enviados, entregues, lidos, cliques) | `/marketing/template_analytics` e a página Template Analytics | Não implementado; útil para conferir o funil, não para substituí-lo (não conhece a campanha do Pulso) |
| Max price por mensagem de marketing | Open Beta desde 01/10/2026 | Não implementado |
| Limite de mensagens: começa em 250 usuários únicos/24 h por portfólio | https://docs.360dialog.com/docs/resources/wabas/messaging-limits.md | `MESSAGING_LIMIT_24H=250` (`backend/app/core/config.py:155`) |

## 3. Webhooks: matriz evento × modalidade

| Evento | Cliente direto | Parceiro | Destino documentado | Fonte |
|---|---|---|---|---|
| `messages`, `statuses` (`sent/delivered/read/failed/played`), `errors` | Sim | Sim | Webhook do número (recomendado) ou da WABA | https://docs.360dialog.com/docs/messaging/webhook.md |
| `smb_message_echoes` | Sim | Sim | **Webhook do número** | https://docs.360dialog.com/docs/resources/phone-numbers/coexistence.md |
| `smb_app_state_sync` (contatos) | Não explícito | Sim | Webhook do parceiro logo após o onboarding **e** webhook do número depois de configurado | https://docs.360dialog.com/docs/messaging/webhook/webhook-reference.md |
| `history` | **Não chega por webhook**: "direct clients don't use a partner-configured webhook URL, so they can sync the history and then download it from the 360Dialog Hub" | Uma vez, no webhook do parceiro, minutos depois do onboarding | Hub (download) | webhook-reference.md; https://docs.360dialog.com/docs/hub/embedded-signup/coexistence-onboarding.md |
| Erro `2593109` | Requer suporte | Dentro de `history`: "History sync is turned off by the business from the WhatsApp Business App" | — | webhook-reference.md |

**Entrega e retentativa:**
- Responder `HTTP 200` em **até 5 s**; qualquer outra resposta conta como falha.
- A Meta retenta por **até 7 dias** com backoff.
- A referência fala em "typically 24 hours, though this may vary". As duas páginas divergem: tratar 24 h como pior caso.
- Fonte: `messaging/webhook.md`, `webhook-reference.md`.

**Autenticação:**
- A doc **Client** descreve só o header customizado no cadastro, `{"url", "headers": {"Authorization": "Basic …"}}`.
- Exige HTTPS válido, domínio sem underscore e sem porta explícita (`messaging/webhook.md`).
- A doc **Partner** descreve `x-360dialog-signature` = HMAC-SHA256 do corpo com o **platform secret do parceiro** (https://docs.360dialog.com/partner/onboarding/webhook-events-and-setup/signature-validation).
- A doc Client e a referência da API de webhooks (`/v1/configs/webhook`, `/waba_webhook`, `/multi_webhook`) **não mencionam assinatura**.
- O registro S1.4 (sandbox, 02/11/2026) mostra evento real **sem** `x-360dialog-signature`.
- **O código exige essa assinatura em produção** (`backend/app/core/config.py:277-278`, `backend/app/webhooks/auth.py:73-76`). Requer suporte.

**Multi-webhook:** `POST/PUT/PATCH /multi_webhook` permite vários destinos com headers próprios. Isso pode servir para mandar uma cópia a outro consumidor, por exemplo um pipeline de dados para IA, sem passar pelo Pulso.

## 4. Coexistência e histórico

| Fato | Fonte | Classificação |
|---|---|---|
| Cliente direto inicia pelo Hub → Add channel → "Yes, Business App" → QR code; "Enable history and contact sync (optional)" | coexistence-onboarding.md | Oficial 360dialog |
| Cliente direto **baixa o histórico pelo Hub** ("Coexistence Webhook Download"); não disponível para quem usa parceiro | coexistence-onboarding.md | Oficial 360dialog |
| Precisa contatar o suporte antes de escolher o chat sync (cliente sem parceiro) | Resultado de busca sobre a doc de coexistência; o texto atual da página não repete isso de forma explícita | **Requer suporte** |
| Depois do onboarding: "Set the phone number's webhook" | coexistence-onboarding.md | Oficial: configurar o webhook **imediatamente** para não perder os echoes |
| **24 h para sincronizar o histórico, senão é preciso offboarding**; sync de contatos e de histórico só uma vez por onboarding; até **180 dias / 6 meses**; mídia só dos últimos **14 dias**; **20 mps fixos** | https://developers.facebook.com/docs/whatsapp/embedded-signup/custom-flows/onboarding-business-app-users/ | **Oficial Meta** (Tech Provider). Aplicação ao download pelo Hub requer suporte |
| Todos os dispositivos vinculados são desconectados; dá para revincular só os suportados; **Windows e WearOS não são suportados**, e mensagens deles não geram webhook | coexistence.md (360dialog) e Meta | Oficial |
| O app precisa ser aberto ao menos uma vez a cada **13 dias** | coexistence.md | Oficial |
| Sem OBA (selo azul) e sem Calling API na coexistência | coexistence.md | Oficial |
| **Local Storage** (dados em repouso na região) **não suportado para números COEX** | https://docs.360dialog.com/docs/hub/local-storage.md | Oficial |
| Formato do arquivo de histórico do Hub | Não documentado | **Requer suporte** |

## 5. O que já vem pronto, cruzado com o MVP

| MVP | Pronto na 360dialog? | Recomendação |
|---|---|---|
| MVP-02 Templates | **Sim**: Hub UI e API de criação, mais sync | Criar no Hub; o Pulso só sincroniza (já faz) |
| MVP-04 Conexão | Onboarding no Hub (Embedded Signup + coexistência) | Não construir onboarding no Pulso |
| MVP-05 Guardar mensagens | **Parcial**: o **Inbox** (Premium) guarda chats, contatos e histórico (até 1,5 milhão de mensagens por número, as mais antigas são apagadas). A compatibilidade com echoes e histórico da coexistência não é documentada | O Pulso continua guardando o bruto (requisito: banco próprio, sem limite) |
| MVP-06 Histórico | **Download pelo Hub** (cliente direto) | Construir só o importador idempotente, depois de conhecer o formato |
| MVP-07 Funil | Template Analytics (por template, não por campanha); Hub Insights (uso e custo) | Construir o funil por campanha no Pulso; usar o analytics para conferir |
| MVP-08 Dados para IA | **Inbox API** (`GET /api/v1/chats/`, `GET /api/v1/messages/?wa_id=` com `waba_payload` cru) e **Inbox MCP** para agentes | Avaliar: pode atender o "Claudinho" do Felipe no curto prazo, mas a fonte de verdade e o funil ficam no Pulso; a rota read-only do Pulso continua no plano |
| Fase 2: fila por vendedor | Inbox: atribuição de chat a pessoa, tags, "pipeline com tags", recepção compartilhada | Não construir antes de avaliar o Inbox (custo: Premium, +US$ 60/mês) |
| MVP-09 Custo | Hub Insights por número (estimativa) | Usar como conferência do custo real |

## 6. Pergunta pronta para o Victor encaminhar ao suporte (não enviada)

> Olá, equipe 360dialog. Somos cliente direto (sem integration partner) e vamos conectar em **coexistência** o número de uma
> loja que usa o WhatsApp Business App há mais de 7 dias. Antes do onboarding, precisamos confirmar:
> 1. Nossa conta é tratada como *direct client* no plano Regular? Existe algum parceiro associado?
> 2. Os webhooks do número (configurados por `POST /v1/configs/webhook` em waba-v2) incluem o header `x-360dialog-signature`?
>    Se sim, onde obtemos o segredo como cliente direto? Se não, qual mecanismo de autenticação além do Basic no header vocês recomendam?
> 3. Sincronização de histórico para cliente direto: é preciso solicitar configuração ao suporte **antes** do onboarding? Qual o prazo
>    (as 24 h da Meta valem?), o período coberto (180 dias?), a mídia incluída e o **formato do arquivo** baixado no Hub? É possível baixar
>    mais de uma vez?
> 4. `smb_app_state_sync` e `smb_message_echoes` chegam ao webhook do número para cliente direto? O que acontece com eventos ocorridos entre
>    o fim do onboarding e a configuração do webhook?
> 5. Qual a moeda atual da nossa WAAC e o procedimento para BRL?
> 6. O Inbox (plano Premium) recebe echoes e o histórico da coexistência? É possível exportar todo o conteúdo dele?
> 7. Em coexistência, o limite de 20 mensagens por segundo vale por número? A 360dialog aplica algum limite próprio abaixo disso
>    (por número ou por conta), e qual erro devolve quando ele é atingido?
