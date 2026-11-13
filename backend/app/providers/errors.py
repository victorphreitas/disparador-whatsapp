"""Código de erro da Cloud API → tipo de reação (Apêndice 13.1 do PROMPTS_CLAUDE_CODE.md).

Fonte: códigos públicos da Cloud API, conferidos em 29/10/2026. Quando aparecer nos logs um código
UNKNOWN, confira na documentação oficial da Meta e acrescente aqui.
"""

import json
import re
from dataclasses import dataclass
from typing import Any

import httpx

from app.providers.types import ErrorKind, ProviderError


@dataclass(frozen=True)
class ErrorRule:
    kind: ErrorKind
    meaning: str  # pt-BR
    backoff_factor: float = 1.0  # multiplica o backoff base (131056 pede intervalo maior)


K = ErrorKind

ERROR_TABLE: dict[int, ErrorRule] = {
    # ---- RETRYABLE ----
    130429: ErrorRule(K.RETRYABLE, "Limite de throughput atingido"),
    131056: ErrorRule(K.RETRYABLE, "Muitas mensagens para o mesmo destinatário em pouco tempo", 4.0),
    131000: ErrorRule(K.RETRYABLE, "Erro temporário do serviço"),
    131016: ErrorRule(K.RETRYABLE, "Erro temporário do serviço"),
    80007: ErrorRule(K.RETRYABLE, "Limite de chamadas da conta/app"),
    4: ErrorRule(K.RETRYABLE, "Limite de chamadas da conta/app"),
    131057: ErrorRule(K.RETRYABLE, "Conta em manutenção"),
    # ---- DEFER_24H ----
    131049: ErrorRule(
        K.DEFER_24H, "A Meta não entregou para preservar o engajamento (limite de marketing por usuário)"
    ),
    # ---- SUPPRESS_CONTACT ----
    # ---- BLOCK_DELIVERY (técnico, não é retirada de consentimento) ----
    131026: ErrorRule(
        K.BLOCK_DELIVERY, "Mensagem não entregável (sem WhatsApp, app antigo ou termos não aceitos)"
    ),
    131050: ErrorRule(K.SUPPRESS_CONTACT, "Usuário parou de receber marketing desta empresa"),
    # ---- RECIPIENT_FATAL ----
    131030: ErrorRule(K.RECIPIENT_FATAL, "Destinatário fora da lista permitida (número de teste)"),
    131047: ErrorRule(K.RECIPIENT_FATAL, "Mais de 24h desde a última resposta (texto livre fora da janela)"),
    131021: ErrorRule(K.RECIPIENT_FATAL, "Remetente e destinatário são o mesmo número"),
    130472: ErrorRule(K.RECIPIENT_FATAL, "Contato em experimento da Meta"),
    # Fora do Apêndice 13.1: documentado com os BSUIDs (developers.facebook.com, business-scoped-user-ids).
    131062: ErrorRule(K.RECIPIENT_FATAL, "Envio por BSUID (recipient) não suportado para esta mensagem"),
    # ---- TEMPLATE_FATAL ----
    132000: ErrorRule(K.TEMPLATE_FATAL, "Quantidade de parâmetros diferente do template"),
    132001: ErrorRule(K.TEMPLATE_FATAL, "Template inexistente no idioma ou não aprovado"),
    132005: ErrorRule(K.TEMPLATE_FATAL, "Texto final do template longo demais"),
    132007: ErrorRule(K.TEMPLATE_FATAL, "Template viola política de formatação"),
    132012: ErrorRule(K.TEMPLATE_FATAL, "Formato de parâmetro incompatível"),
    132015: ErrorRule(K.TEMPLATE_FATAL, "Template pausado por baixa qualidade"),
    132016: ErrorRule(K.TEMPLATE_FATAL, "Template desativado por baixa qualidade"),
    131008: ErrorRule(K.TEMPLATE_FATAL, "Parâmetro obrigatório ausente"),
    131009: ErrorRule(K.TEMPLATE_FATAL, "Valor de parâmetro inválido"),
    100: ErrorRule(K.TEMPLATE_FATAL, "Parâmetro inválido"),
    # ---- ACCOUNT_FATAL ----
    190: ErrorRule(K.ACCOUNT_FATAL, "Token de acesso expirado ou inválido"),
    131005: ErrorRule(K.ACCOUNT_FATAL, "Acesso negado (permissão)"),
    131031: ErrorRule(K.ACCOUNT_FATAL, "Conta bloqueada"),
    131042: ErrorRule(K.ACCOUNT_FATAL, "Problema de pagamento (saldo ou forma de pagamento)"),
    131048: ErrorRule(K.ACCOUNT_FATAL, "Limite antispam (muitas mensagens bloqueadas/denunciadas)"),
    133010: ErrorRule(K.ACCOUNT_FATAL, "Número não registrado na Cloud API"),
}


def classify(
    code: int | None, http_status: int | None = None, table: dict[int, ErrorRule] | None = None
) -> ErrorKind:
    rules = ERROR_TABLE if table is None else table
    if code is not None and code in rules:
        return rules[code].kind
    if http_status is not None and (http_status >= 500 or http_status == 429):
        return ErrorKind.RETRYABLE
    if http_status in (401, 403):
        # Credencial/permissão: tentar de novo ou falhar contato por contato não resolve. Pausar + alerta.
        return ErrorKind.ACCOUNT_FATAL
    return ErrorKind.UNKNOWN


def _as_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_str(value: Any) -> str | None:
    return None if value is None else str(value)


def error_from_item(
    item: dict[str, Any], http_status: int | None = None, table: dict[int, ErrorRule] | None = None
) -> ProviderError:
    """Um item de erro no formato Cloud API: {code, title?, message?, error_data: {details}}.

    Serve para a resposta HTTP ({"error": {...}}) e para os webhooks de status ("errors": [{...}]).
    """
    code = _as_int(item.get("code"))
    error_data = item.get("error_data")
    details = error_data.get("details") if isinstance(error_data, dict) else item.get("details")
    return ProviderError(
        code=code,
        title=_as_str(item.get("title") or item.get("error_user_title") or item.get("type")),
        message=_as_str(item.get("message") or item.get("error_user_msg")),
        details=_as_str(details),
        http_status=http_status,
        kind=classify(code, http_status, table),
    )


_LONG_DIGITS = re.compile(r"\d{8,}")
BODY_SUMMARY_MAX = 300


def _body_summary(body: Any) -> str | None:
    """Corpo JSON fora do formato da Meta (ex.: 429 de um gateway): resumo curto para o diagnóstico.

    Sequências de 8+ dígitos (telefone, ids) viram <n>: o resumo vai para last_error_detail e para o log.
    """
    if not isinstance(body, dict | list) or not body:
        return None
    text = json.dumps(body, ensure_ascii=False, separators=(",", ":"), default=str)
    return _LONG_DIGITS.sub("<n>", text)[:BODY_SUMMARY_MAX]


def parse_error(
    http_status: int | None, body: Any, table: dict[int, ErrorRule] | None = None
) -> ProviderError:
    """Lê {"error": {...}} (Graph/Cloud API) e também {"errors": [{...}]} (sandbox v1 da 360dialog)."""
    if isinstance(body, dict):
        if isinstance(body.get("error"), dict):
            return error_from_item(body["error"], http_status, table)
        errors = body.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            return error_from_item(errors[0], http_status, table)
    message = body if isinstance(body, str) and body else _body_summary(body)
    return ProviderError(
        code=None,
        title=f"HTTP {http_status}" if http_status else None,
        message=message[:500] if message else None,
        http_status=http_status,
        kind=classify(None, http_status, table),
    )


# Falhas em que a requisição comprovadamente NÃO saiu da máquina (conexão não estabelecida).
_NOT_SENT_EXCEPTIONS: tuple[type[httpx.HTTPError], ...] = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
    httpx.UnsupportedProtocol,
    httpx.ProxyError,
)


def send_error_from_exception(exc: httpx.HTTPError) -> ProviderError:
    """Exceção num POST de ENVIO.

    - Conexão não estabelecida (Connect*, PoolTimeout, protocolo, proxy) → RETRYABLE: nada foi
      enviado, reenviar é seguro.
    - Qualquer outra (ReadTimeout, WriteTimeout, queda no meio...) → OUTCOME_UNKNOWN: a Meta pode ter
      aceitado a mensagem. Reenviar arriscaria duplicar (CLAUDE.md, regra 4).
    """
    if isinstance(exc, _NOT_SENT_EXCEPTIONS):
        return error_from_exception(exc)
    title = (
        "Tempo esgotado após o envio"
        if isinstance(exc, httpx.TimeoutException)
        else "Conexão perdida após o envio"
    )
    return ProviderError(
        code=None,
        title=title,
        message=f"{type(exc).__name__}: {exc}"[:500],
        details="Não é possível saber se a mensagem foi aceita; não reenviar automaticamente.",
        http_status=None,
        kind=ErrorKind.OUTCOME_UNKNOWN,
    )


def error_from_exception(exc: httpx.HTTPError) -> ProviderError:
    """Chamadas que NÃO são envio (GET de templates, health): timeout, conexão, DNS... → RETRYABLE."""
    title = "Tempo esgotado" if isinstance(exc, httpx.TimeoutException) else "Falha de conexão"
    return ProviderError(
        code=None,
        title=title,
        message=f"{type(exc).__name__}: {exc}"[:500],
        http_status=None,
        kind=ErrorKind.RETRYABLE,
    )


def backoff_factor(code: int | None) -> float:
    rule = ERROR_TABLE.get(code) if code is not None else None
    return rule.backoff_factor if rule else 1.0
