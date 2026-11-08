# Perguntas ao suporte da 360dialog — versão final (NÃO ENVIADA)

| Campo | Valor |
|---|---|
| Data | 06/11/2026 |
| Estado | Rascunho final. Q1–Q14: ver o registro de respostas no fim (chamado 215476743122080). **Q15–Q19 (06/11/2026) e Q20 (07/11/2026, M8.7): não enviadas**; o envio cabe ao Victor, quando autorizar |
| Origem | As 7 perguntas de `360dialog-capacidades.md` §6, revistas, mais 6 novas da auditoria (`RELATORIO_REVISAO_GUIA_360DIALOG.md`, seções 9 e 13) |
| Regra | A mensagem não leva chave, telefone, nome de cliente, IDs da conta nem URL do webhook. Se o suporte pedir identificação da conta, o Victor informa pelo canal oficial |

## Como usar

Antes de enviar:

1. Confirme a premissa da pergunta Q1 (cliente direto, sem parceiro). Se a conta for via parceiro, Q2 e Q3 mudam de destino: vão para o parceiro.
2. Envie pelo canal oficial de suporte do Hub.
3. Registre na tabela do fim a data, o número do chamado e a resposta, por escrito.

**Respostas por chat ou telefone não contam como evidência.**

---

## Texto para enviar (português)

> Olá, equipe 360dialog.
>
> Estamos preparando a integração de um sistema próprio de campanhas à Cloud API pela 360dialog (`waba-v2.360dialog.io`). A intenção é conectar em **coexistência** um número que já usa o WhatsApp Business App. Antes de contratar e fazer o onboarding, precisamos de confirmações por escrito:
>
> **Conta e autenticação**
>
> 1. Para quem contrata diretamente com a 360dialog, sem integration partner: a conta é tratada como *direct client*? Há alguma diferença de recursos entre os planos Regular e Premium para webhooks e coexistência?
> 2. Os webhooks do número, configurados por `POST /v1/configs/webhook` em `waba-v2`, trazem o cabeçalho `x-360dialog-signature` para *direct clients*? Se sim, onde obtemos o segredo? Se não, os `headers` cadastrados (ex.: `Authorization: Basic ...`) são repassados em **todos** os eventos (statuses, messages, `smb_message_echoes`, `history`, `smb_app_state_sync`)?
> 3. Sobre a política de reenvio do webhook: a página de webhooks fala em até 7 dias com backoff. Vale para todos os tipos de evento? O webhook é desativado depois de um número de falhas?
>
> **Coexistência e histórico**
>
> 4. Para *direct client*: é preciso pedir alguma configuração ao suporte **antes** do onboarding para sincronizar o histórico? Quanto ao download no Hub:
>    - o prazo de 24 h da Meta vale?
>    - qual o período coberto (180 dias?) e qual mídia vem junto?
>    - qual o **formato do arquivo**? Vocês têm um exemplo com dados fictícios?
>    - é possível baixar mais de uma vez?
> 5. `smb_message_echoes` e `smb_app_state_sync` chegam ao webhook do número para *direct client*? O que acontece com eventos ocorridos entre o fim do onboarding e o cadastro do webhook?
> 6. Em coexistência, o teto de 20 mensagens por segundo vale por número? A 360dialog aplica algum limite próprio abaixo disso, e qual erro devolve?
> 7. Mensagens enviadas pelo **app WhatsApp Business** num número em coexistência são cobradas pela Meta ou pela 360dialog? Aparecem com `pricing` em algum webhook?
>
> **Preço e faturamento**
>
> 8. Em que moeda a nossa conta seria cobrada pelas mensagens (a página de preços cita EUR, USD e INR)? Existe caminho para BRL?
> 9. A página "Free vs Billed Messaging" diz que utility é cobrado "including inside the Customer Service Window". Desde que data isso vale na fatura da 360dialog? É 01/10/2026, a data da Meta? E as mensagens de serviço acima das 1.000 gratuitas por número por mês?
>
> **Marketing Messages API**
>
> 10. Em `POST /marketing_messages`:
>     - qual é o valor padrão de `product_policy` quando ele não é enviado?
>     - com `STRICT`, quais códigos de erro indicam "não elegível / onboarding pendente"?
>     - em quais erros vocês recomendam reenviar por `/messages`?
>
> **Sandbox**
>
> 11. O `POST /v1/configs/webhook` conta na cota de 25 requisições do sandbox? Existe um jeito de consultar o saldo restante?
> 12. O inventário de templates do sandbox (`disclaimer`, `first_welcome_messsage`, `interactive_template_sandbox`, idioma `en`) está confirmado? A página diz que ainda depende de confirmação.
>
> **Inbox (avaliação futura)**
>
> 13. O Inbox do plano Premium recebe os echoes e o histórico da coexistência? Dá para exportar todo o conteúdo? Ele pode funcionar em paralelo a um webhook próprio (ex.: `/multi_webhook`) sem que deixemos de receber statuses e mensagens?
>
> **Sandbox — chave (acréscimo de 06/11/2026)**
>
> 14. Uma chave de API do sandbox foi exposta. Como revogá-la? Mandar `START` de novo emite uma chave nova e revoga a anterior? O webhook cadastrado com a chave antiga continua valendo para a nova? A cota de 25 mensagens é zerada?
>
> **Histórico da coexistência — cliente direto (acréscimo de 06/11/2026)**
>
> 15. A documentação recente descreve dois pedidos de sincronização, cada um uma única vez e em até 24 h após a conexão: `history` (conversas) e `smb_app_state_sync` (contatos). Para *direct client*, o Hub faz esses dois pedidos a partir do consentimento no app, ou precisamos chamar algum endpoint via `waba-v2` (equivalente ao `smb_app_data` da Meta)? Qual, e com que prazo?
> 16. O arquivo de histórico baixado no Hub: qual o formato e a estrutura (os mesmos objetos `history` com `phase`, `chunk_order` e `progress`)? Há um exemplo fictício? Por quanto tempo fica disponível? Pode ser baixado de novo? Os ids das mensagens são os mesmos `wamid` dos webhooks?
> 17. Mídia do histórico: o arquivo traz ids de mídia (para os últimos 14 dias)? Como e até quando baixá-la?
> 18. `smb_app_state_sync` para *direct client*: chega ao webhook do número ou só pelo Hub?
> 19. Eventos entre o fim do onboarding e o cadastro do webhook do número são reenviados depois do cadastro?
>
> **Echoes de edição e revogação (acréscimo de 07/11/2026)**
>
> 20. Em `smb_message_echoes`, uma mensagem editada ou apagada no app WhatsApp Business chega como echo? Com qual estrutura (campo `type`, id próprio ou o id da mensagem original, referência à original)? Há um exemplo fictício de cada um? O sandbox convencional consegue gerar esses eventos, ou só um número em coexistência?
>
> Obrigado.

---

## Mapa: pergunta → o que destrava no Pulso

| # | Destrava | Item do checklist / decisão |
|---|---|---|
| Q1 | Escolha do perfil (`partner` × `direct`) | A1, E1.1 |
| Q2 | Ligar ou não `D360_DIRECT_WEBHOOK_CONFIRMED` (D10) | A4, T5 |
| Q3 | Política de indisponibilidade da API | I6, Parte G "Webhook não recebido" |
| Q4 | Importador de histórico (M8) e janela do onboarding (M9) | C3, C4, HS2; decisão D8 |
| Q5 | Inbox completa e eventos perdidos no onboarding | C3, T13 |
| Q6 | Valor final do limitador (D21) | C2 |
| Q7 | Custo do atendimento pelo app (seção 13.2 do relatório) | T13, F4 |
| Q8 | Custo real (D9 / M3b) | F2, T12 |
| Q9 | Conferência da estimativa de utility e de serviço | T15 |
| Q10 | `D360_MM_FALLBACK_ERROR_CODES` e diagnóstico de MM | T2, A5 |
| Q11 | Orçamento de cota do sandbox | `PLANO_SANDBOX_CONTROLADO.md` §1 |
| Q12 | `app/providers/d360_sandbox_templates.py` | Guia D.1 |
| Q13 | D18 (Inbox build × buy) | T13 |
| Q14 | Rotação segura da chave exposta do sandbox | `PREFLIGHT_SANDBOX_20261106.md`, R1–R6 |
| Q15–Q19 | Procedimento do histórico e dos contatos para cliente direto, formato do arquivo, mídia, lacuna do onboarding | `PLANO_M8_HISTORICO.md` §1.2, §8, §10 (M8.3, leitor do Hub, M9) |
| Q20 | Formato de edição/revogação em `smb_message_echoes` (hoje: revisão, sem efeito) | `PLANO_M8_HISTORICO.md` §20.4 |

## Registro de respostas

Chamado **215476743122080**, aberto pelo Victor, encaminhado a especialista técnico (prazo informado: até 4 h). Registro em 06/11/2026, a partir do relato do Victor. **Tudo abaixo é PROVISÓRIO** até a resposta escrita do especialista e não muda código, config nem decisão.

| # | Data do envio | Chamado | Data da resposta | Resposta (resumo) | Estado | Evidência arquivada |
|---|---|---|---|---|---|---|
| Q1 | 06/11/2026 | 215476743122080 | 06/11/2026 (atendimento inicial) | A conta é de **cliente direto** | PROVISÓRIO | Pendente (anexar o texto do chamado) |
| Q2 | 06/11/2026 | 215476743122080 | 06/11/2026 (atendimento inicial) | Recomendou HTTPS + `Authorization: Basic` nos webhooks de mensagens. **Em aberto:** a finalidade do segredo HMAC que aparece no Hub da conta, e se os headers vêm em todos os tipos de evento | PROVISÓRIO; aguarda especialista | Pendente |
| Q4 / Q5 | 06/11/2026 | 215476743122080 | 06/11/2026 (atendimento inicial) | A resposta inicial sobre o evento `history` para cliente direto **diverge** da documentação oficial | DIVERGENTE; aguarda especialista | Pendente |
| Q3, Q6–Q13 | — | — | — | — | Sem resposta | — |

Efeitos (decisão do Victor, 06/11/2026):
- O perfil de autenticação do M1 não muda; `D360_DIRECT_WEBHOOK_CONFIRMED` continua `false`. A resposta inicial é compatível com o perfil `d360_production_direct` (Basic + vínculo de canal), mas a D10 só fecha com o especialista, inclusive sobre o HMAC.
- O **download do histórico pelo Hub** passa a ser o caminho principal do M8/M9. O evento `history` fica como caminho secundário, a confirmar. Nada de histórico é implementado nesta etapa.
- O sandbox não depende de nenhuma dessas respostas: usa o perfil `d360_sandbox` (Basic), o mesmo método recomendado.
