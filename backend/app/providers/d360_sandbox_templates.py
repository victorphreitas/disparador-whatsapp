"""Templates fixos do sandbox da 360dialog (não há API de templates no sandbox).

Fontes (consultadas em 29/10/2026):
- https://docs.360dialog.com/docs/get-started/sandbox
- https://docs.360dialog.com/docs/waba-messaging/sandbox

O que a documentação garante:
- Só existem 3 templates, todos com language code "en"; não é possível criar nem editar outros.
- disclaimer: texto fixo, sem parâmetros (components: []).
- first_welcome_messsage (sim, com "sss" no nome oficial): 1 parâmetro {"type": "text"} no body.
- interactive_template_sandbox: 2 botões sub_type "quick_reply" (index 0 e 1) com parâmetro "payload".
- Envio: POST /v1/messages, sucesso HTTP 201 com {"messages": [{"id"}], "meta": {...}} e SEM "contacts".
- O destino pode ser "to" (telefone) ou "recipient" (BSUID).
- Erros: 401 chave inválida, 403 destinatário diferente do seu número, 429 cota esgotada.
- Cota (consulta de 01/11/2026): 25 requisições à API de mensagens, incluindo as recusadas, sem renovação
  documentada.

Suposições (NÃO documentadas):
- O texto exato dos templates não é publicado; os body_text abaixo são descritivos.
- A categoria não é publicada; usamos UTILITY. Não afeta o endpoint: o sandbox nunca usa /marketing_messages.
- O exemplo da doc usa "index" numérico (0); enviamos "0" (string), como na especificação da Meta.
"""

from app.models.enums import ParameterFormat, TemplateCategory, TemplateStatus
from app.providers.types import ProviderTemplate

SANDBOX_LANGUAGE = "en"

D360_SANDBOX_TEMPLATES: list[ProviderTemplate] = [
    ProviderTemplate(
        name="disclaimer",
        language=SANDBOX_LANGUAGE,
        category=TemplateCategory.UTILITY,
        status=TemplateStatus.APPROVED,
        parameter_format=ParameterFormat.POSITIONAL,
        components=[{"type": "BODY", "text": "(texto fixo do sandbox 360dialog)"}],
    ),
    ProviderTemplate(
        name="first_welcome_messsage",
        language=SANDBOX_LANGUAGE,
        category=TemplateCategory.UTILITY,
        status=TemplateStatus.APPROVED,
        parameter_format=ParameterFormat.POSITIONAL,
        components=[
            {
                "type": "BODY",
                "text": "(boas-vindas do sandbox 360dialog para {{1}})",
                "example": {"body_text": [["Ana"]]},
            }
        ],
    ),
    ProviderTemplate(
        name="interactive_template_sandbox",
        language=SANDBOX_LANGUAGE,
        category=TemplateCategory.UTILITY,
        status=TemplateStatus.APPROVED,
        parameter_format=ParameterFormat.POSITIONAL,
        components=[
            {"type": "BODY", "text": "(texto interativo do sandbox 360dialog)"},
            {
                "type": "BUTTONS",
                "buttons": [
                    {"type": "QUICK_REPLY", "text": "Botão 1"},
                    {"type": "QUICK_REPLY", "text": "Botão 2"},
                ],
            },
        ],
    ),
]
