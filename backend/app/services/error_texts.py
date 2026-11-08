"""Textos em português dos erros de envio: significado e o que fazer (Apêndice 13.1).

O significado vem de ERROR_TABLE (app/providers/errors.py), a única tabela de códigos.
"""

from dataclasses import dataclass

from app.providers.errors import ERROR_TABLE
from app.providers.types import ErrorKind


@dataclass(frozen=True)
class ErrorText:
    title: str
    kind: ErrorKind
    action: str


_ACTION_BY_KIND: dict[ErrorKind, str] = {
    ErrorKind.RETRYABLE: "O sistema tenta de novo. Se persistir, reduza o ritmo da campanha.",
    ErrorKind.DEFER_24H: "A Meta limitou este contato: o envio é reagendado uma vez, após 24 horas.",
    ErrorKind.SUPPRESS_CONTACT: "O contato foi suprimido. Não insista: remova-o das próximas listas.",
    ErrorKind.RATE_DEFERRED: (
        "Nada foi enviado: a vez deste envio passou antes da chamada ao WhatsApp. Ele volta à fila e sai na "
        "próxima vaga, sem contar como tentativa."
    ),
    ErrorKind.SEND_DISABLED: (
        "Nada foi enviado: o envio real está desligado (WA_REAL_SEND_ENABLED=false). A mensagem continua na "
        "fila, sem contar como tentativa, e sai quando o envio for autorizado."
    ),
    ErrorKind.BLOCK_DELIVERY: (
        "O número não recebeu (sem WhatsApp, termos não aceitos ou app desatualizado). Novos envios ficam "
        "bloqueados por um período; o consentimento do contato não muda."
    ),
    ErrorKind.RECIPIENT_FATAL: "Confira o número deste contato antes de incluí-lo em outra campanha.",
    ErrorKind.TEMPLATE_FATAL: "Revise o template e as variáveis, sincronize e envie o CSV de novo.",
    ErrorKind.ACCOUNT_FATAL: "Resolva o problema da conta no WhatsApp Manager e retome a campanha.",
    ErrorKind.UNKNOWN: "Código não mapeado: confira na documentação da Meta antes de reenviar.",
    ErrorKind.OUTCOME_UNKNOWN: "Não reenvie: o resultado será confirmado pelo webhook.",
}

_ACTION_BY_CODE: dict[int, str] = {
    131030: "Adicione o número à lista de teste da conta ou use um número de produção.",
    131047: "Use um template aprovado: fora da janela de 24 horas não sai texto livre.",
    131042: "Regularize o pagamento no WhatsApp Manager e retome a campanha.",
    190: "Gere um novo token de acesso, atualize a configuração e retome a campanha.",
}


def error_text(code: int | None, fallback_title: str | None = None) -> ErrorText:
    """Sem código ou com código fora da tabela, usa o título recebido só como último recurso."""
    rule = ERROR_TABLE.get(code) if code is not None else None
    if rule is not None:
        action = _ACTION_BY_CODE.get(code or 0, _ACTION_BY_KIND[rule.kind])
        return ErrorText(title=rule.meaning, kind=rule.kind, action=action)
    title = fallback_title or (f"Erro {code} não mapeado" if code is not None else "Falha sem código da API")
    return ErrorText(title=title, kind=ErrorKind.UNKNOWN, action=_ACTION_BY_KIND[ErrorKind.UNKNOWN])
