# Matriz de evidências — afirmações de integração (Fase 1, 05/11/2026)

**Classificação:**
- **REPO**: comprovado no repositório, por código, teste ou registro.
- **360**: oficial 360dialog.
- **META**: oficial Meta.
- **REUNIÃO**: fala na reunião de 05/11.
- **HIPÓTESE**: inferência sem fonte primária.
- **SUPORTE**: requer resposta do suporte da 360dialog.

Uma afirmação pode ter mais de uma marca. Quando fontes divergem, vale a mais específica para o contrato, e a divergência fica registrada.

**Revisão de 06/11/2026** (auditoria do guia 360dialog): os itens 1, 2, 3, 6, 7, 10, 22, 30, 34, 39 e 41 foram atualizados contra o código atual (M1 a M3). Os demais não foram reverificados nesta revisão. Detalhes em `RELATORIO_REVISAO_GUIA_360DIALOG.md`.

| # | Afirmação | Classe | Evidência |
|---|---|---|---|
| 1 | O webhook do Pulso autentica, grava o JSON em `webhook_events` **e os bytes originais em `webhook_raw_bodies`** na mesma transação, com commit, e só então responde 200 (falha → 503) | REPO | `backend/app/webhooks/whatsapp.py:100-148` (`_persist`), `161` (rota); migration `a7d3c9e2f184`. *Revisado em 06/11/2026* |
| 2 | ~~Nenhum código processa `webhook_events`~~ **Desatualizado (M2):** o processador projeta status, respostas, botões, echoes e histórico; vem desligado por padrão (`EVENT_PROCESSOR_ENABLED=false`) | REPO | `backend/app/webhooks/processor.py` (`EventProcessor`), `backend/app/services/inbound.py`, `backend/app/workers/run.py:54-67`; `tests/integration/test_event_processor.py`. *Revisado em 06/11/2026* |
| 3 | ~~O funil da campanha não existe na UI~~ **Desatualizado (M3):** aba Funil com `GET /campaigns/{id}/funnel` | REPO | `frontend/src/pages/campaigns/FunnelTab.tsx`; `backend/app/services/funnel.py`; `tests/integration/test_funnel.py`. *Revisado em 06/11/2026* |
| 4 | Mensagens de saída da API são gravadas em `messages` | REPO | `backend/app/workers/sender.py:574` |
| 5 | O modelo já prevê origem `app_echo` e `history` | REPO | `backend/app/models/enums.py:124-128` |
| 6 | No **recebimento**, a deduplicação de webhook é só por bytes idênticos; no **processamento** (M2), por chave do evento e por `wamid` | REPO | `backend/app/webhooks/whatsapp.py` (`on_conflict` em `body_sha256`); `backend/app/webhooks/processor.py:262` (`event_key`); `backend/app/services/inbound.py:179, 394` (`Message.wamid`). *Revisado em 06/11/2026* |
| 7 | Em produção (`waba-v2`) o Pulso exige `x-360dialog-signature` **só no perfil de parceiro** (`D360_CLIENT_TYPE=partner`). Com `direct`, exige Basic + vínculo de canal, e o boot só sobe com `D360_DIRECT_WEBHOOK_CONFIRMED=true` (D10) | REPO | `backend/app/core/config.py:315` (`_validate_d360_webhook`), `406` (`webhook_auth_profile`); `backend/app/webhooks/auth.py:72`; `backend/app/webhooks/channel.py`. *Revisado em 06/11/2026* |
| 8 | A 360dialog assina webhooks com `x-360dialog-signature` (HMAC-SHA256, platform secret) | 360 (**Partner**) | https://docs.360dialog.com/partner/onboarding/webhook-events-and-setup/signature-validation |
| 9 | Cliente direto recebe essa assinatura | **SUPORTE** / HIPÓTESE contrária | A doc Client só descreve Basic no header (https://docs.360dialog.com/docs/messaging/webhook.md); o registro S1.4 de 02/11/2026 no sandbox mostra evento real **sem** a assinatura (memória de projeto `p2-r2-final-plan`) |
| 10 | O webhook da 360dialog aceita header `Authorization: Basic` configurado no cadastro | 360 + REPO | `messaging/webhook.md`; `backend/app/providers/d360.py:160-166` (`set_webhook`); S1.3 (HTTP 200). *Referência de linha revisada em 06/11/2026* |
| 11 | Responder 200 em até 5 s; a Meta retenta por até 7 dias | 360 | `messaging/webhook.md` (a referência diz "typically 24 hours": divergência) |
| 12 | `messages`, `statuses`, `errors` chegam ao webhook do número | 360 | `messaging/webhook.md` |
| 13 | `smb_message_echoes` chega ao webhook do número | 360 | https://docs.360dialog.com/docs/resources/phone-numbers/coexistence.md |
| 14 | `smb_app_state_sync` chega para cliente direto | SUPORTE | A referência cita o webhook do parceiro e o do número "once set"; não fala explicitamente de cliente direto |
| 15 | `history` vai uma vez ao webhook do **parceiro** | 360 | https://docs.360dialog.com/docs/messaging/webhook/webhook-reference.md |
| 16 | Cliente direto sincroniza e **baixa o histórico pelo Hub** | 360 | webhook-reference.md; https://docs.360dialog.com/docs/hub/embedded-signup/coexistence-onboarding.md |
| 17 | Cliente direto precisa acionar o suporte antes de habilitar o chat sync | SUPORTE (indício 360) | Trecho citado em `06`/`07` e no resumo de busca; a versão atual da página de onboarding não traz a frase explícita |
| 18 | Janela de 24 h para sincronizar o histórico depois do onboarding | REUNIÃO + **META** + SUPORTE | Reunião 00:28:13–00:29:42; Meta: "you have 24 hours to synchronize their messaging history, otherwise they must be offboarded" (https://developers.facebook.com/docs/whatsapp/embedded-signup/custom-flows/onboarding-business-app-users/); aplicação ao download do Hub requer suporte |
| 19 | O histórico cobre até 6 meses | REUNIÃO + META | Meta: "180 days" / "most recent 6 months" (mesma página) |
| 20 | Sync de histórico e de contatos só uma vez por onboarding | META | Mesma página |
| 21 | Mídia do histórico só dos últimos 14 dias | META | Mesma página |
| 22 | Throughput fixo de 20 mps em coexistência | META + REPO | Mesma página e https://developers.facebook.com/docs/whatsapp/throughput. O schema ainda aceita até 80 msg/s por campanha (`backend/app/schemas/campaigns.py:19`), mas com `WA_COEXISTENCE=true` (padrão) a API recusa acima de 20 (422, `backend/app/services/campaigns.py:86-91`) e o boot recusa `WA_NUMBER_RATE_LIMIT` acima de 20. O ritmo global por número é 19/s (`send_rate_slots`, M1b). *Revisado em 06/11/2026* |
| 23 | "Derruba todas as conexões, exceto a do celular" | REUNIÃO + 360 + META | Reunião 00:27:24; "all companion apps will be unlinked", com revinculação dos suportados; Windows e WearOS não suportados (coexistence.md) |
| 24 | O app precisa ser aberto a cada 13 dias | 360 | coexistence.md |
| 25 | Formato do arquivo de histórico do Hub | SUPORTE | Não documentado |
| 26 | Erro `2593109` = histórico desligado pela empresa no app | 360 | webhook-reference.md |
| 27 | A Meta passou a cobrar em real | REUNIÃO + META | Reunião 00:19:09; Meta: BRL desde 01/07/2026 para Sold-To Brasil (https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing) |
| 28 | A 360dialog fatura mensagens em BRL para esta conta | SUPORTE | A 360dialog lista EUR/USD/INR e "BRL upon request" (https://docs.360dialog.com/docs/hub/waac-currency-change.md, https://docs.360dialog.com/docs/get-started/pricing.md) |
| 29 | O Pulso calcula custo em USD com câmbio fixo | REPO | `backend/app/core/config.py:167-173`; `backend/app/services/pricing.py:84-85` |
| 30 | O custo real nunca é preenchido hoje | REPO | O processador (M2) já recebe o `pricing`, mas o funil devolve `actual: null` / `pending_d9` até a D9 (moeda), e a UI mostra "Indisponível" (`backend/app/services/funnel.py`; `frontend/src/pages/campaigns/FunnelTab.tsx`). *Revisado em 06/11/2026* |
| 31 | Marketing pelo `/messages` tem +7%; pelo MM API, sem sobretaxa | 360 + REPO | https://docs.360dialog.com/docs/resources/marketing-messages.md; `config.py:171`, `d360.py:83-99` |
| 32 | `product_policy=STRICT` é valor válido no MM API | 360 + REPO | https://docs.360dialog.com/docs/resources/marketing-messages/onboarding-and-sending-messages.md; `backend/app/providers/payload.py:10-12` |
| 33 | Templates podem ser criados por API e pelo Hub | 360 | https://docs.360dialog.com/docs/messaging-api/api-reference/templates.md; https://docs.360dialog.com/docs/hub/template-management-ui.md |
| 34 | O Pulso sincroniza templates por `GET /v1/configs/templates` (no sandbox, lista fixa, sem chamada) | REPO + 360 | `backend/app/providers/d360.py:152-158`; `backend/app/providers/d360_sandbox_templates.py`; endpoint presente na referência waba-v2. *Revisado em 06/11/2026* |
| 35 | A 360dialog tem Inbox com histórico, atribuição, tags, API e MCP, no Premium | 360 | https://docs.360dialog.com/docs/inbox/overview.md; https://docs.360dialog.com/docs/inbox/inbox-api.md |
| 36 | O Inbox guarda echoes e histórico da coexistência | SUPORTE | Não documentado |
| 37 | A conta do Pulso é cliente direto no plano de US$ 59 | HIPÓTESE (`06`) + SUPORTE | Conferir no Hub |
| 38 | O Pulso tem webhook "conectado ao sandbox" | REPO + REUNIÃO | S1.3/S1.4 (POST de webhook HTTP 200; evento real gravado); reunião 00:22:29 |
| 39 | BSUID: eventos podem vir sem `wa_id`/`from` depois da GA | 360 + REPO | https://docs.360dialog.com/docs/resources/phone-numbers/usernames-and-bsuid.md. **Revisado em 06/11/2026:** `contacts.wa_user_id` existe, com índice único parcial (`backend/app/models/contact.py:21-32`); o parser lê `user_id`, `from_user_id` e `recipient_user_id` (`backend/app/webhooks/parser.py:222, 251-259`). O envio de campanha ainda usa só `to` (T10) |
| 40 | Local Storage não suportado para números COEX | 360 | https://docs.360dialog.com/docs/hub/local-storage.md |
| 41 | Limite inicial de 250 usuários únicos/24 h por portfólio | 360 + REPO | https://docs.360dialog.com/docs/resources/wabas/messaging-limits.md; `backend/app/core/config.py:200`. *Referência de linha revisada em 06/11/2026* |
| 42 | Meta direta: o Pulso não atende a verificação GET do webhook (`hub.challenge`) | REPO | Só existe `POST /webhooks/whatsapp`; perfil `DISABLED` para `meta` (`config.py:292-305`) |
| 43 | Magalu SE1 2/4/40 = R$ 102,99 por 730 h, impostos incluídos | Oficial Magalu | https://docs.magalu.cloud/docs/finops/bss/price/price-list (vigência 02/10/2026) |
| 44 | Linode SP 4 GB (`g6-standard-2`) = US$ 33,60/mês; backup SP US$ 7,00/mês | Oficial Akamai (API pública) | `https://api.linode.com/v4/linode/types`, `region_prices` de `br-gru` (conferido na Fase 2; a página de preços não exibiu valores na leitura automática) |
| 45 | Vultr SP `vc2-2c-4gb` = US$ 30/mês (o preço global é US$ 20) | Oficial Vultr (API pública) | `https://api.vultr.com/v2/plans`, `location_cost.sao` (conferido na Fase 2); preço do backup não conferido |
