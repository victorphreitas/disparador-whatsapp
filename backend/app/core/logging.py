"""Logging estruturado com structlog.

- development/test: console colorido; production: JSON (uma linha por evento).
- Logs da stdlib (uvicorn, sqlalchemy) passam pelo mesmo pipeline.
- Segredos são SEMPRE mascarados: por nome da chave e por padrão no texto.
"""

import logging
import re
import sys
from collections.abc import Mapping
from typing import Any

import structlog
from structlog.typing import EventDict, Processor, WrappedLogger

from app.core.config import Settings

MASK = "***"

SENSITIVE_KEY = re.compile(
    r"(pass(word|wd)?|secret|token|api[_-]?key|authorization|auth|cookie|credential|dsn|database_url)",
    re.IGNORECASE,
)

# Padrões sensíveis dentro de textos livres (mensagens, URLs, cabeçalhos).
SENSITIVE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # credenciais em URL: scheme://user:senha@host
    (re.compile(r"(?P<pre>[a-z][a-z0-9+.-]*://[^:/@\s]+:)[^@\s]+(?=@)", re.IGNORECASE), rf"\g<pre>{MASK}"),
    # Authorization: Bearer xxx / Basic xxx
    (re.compile(r"(?P<pre>\b(?:Bearer|Basic)\s+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE), rf"\g<pre>{MASK}"),
    # chave=valor / chave: valor em texto
    (
        re.compile(
            r"(?P<pre>\b(?:access_token|token|password|senha|secret|api[_-]?key|D360-API-KEY)\b\s*[=:]\s*)"
            r"[^\s&,;\"']+",
            re.IGNORECASE,
        ),
        rf"\g<pre>{MASK}",
    ),
)


def mask_text(text: str) -> str:
    for pattern, replacement in SENSITIVE_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _mask_value(key: str | None, value: Any) -> Any:
    if key is not None and SENSITIVE_KEY.search(key) and value not in (None, ""):
        return MASK
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, Mapping):
        return {k: _mask_value(str(k), v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return type(value)(_mask_value(None, v) for v in value)
    return value


def mask_secrets(_logger: WrappedLogger, _method: str, event_dict: EventDict) -> EventDict:
    """Processor do structlog que mascara segredos em todo o evento."""
    for key, value in list(event_dict.items()):
        if key == "event":
            event_dict[key] = mask_text(value) if isinstance(value, str) else value
        elif key == "exception" and isinstance(value, str):
            event_dict[key] = mask_text(value)
        else:
            event_dict[key] = _mask_value(key, value)
    return event_dict


def _drop_color_message(_logger: WrappedLogger, _method: str, event_dict: EventDict) -> EventDict:
    """O uvicorn duplica a mensagem com códigos ANSI em `color_message`; descartamos."""
    event_dict.pop("color_message", None)
    return event_dict


def configure_logging(settings: Settings) -> None:
    shared: list[Processor] = [
        _drop_color_message,
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.ExtraAdder(),
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]

    renderer: Processor
    if settings.app_env == "production":
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=sys.stderr.isatty())
    # A exceção vira texto ANTES de mascarar, para que tracebacks também sejam filtrados.
    final: list[Processor] = [structlog.processors.format_exc_info, mask_secrets, renderer]

    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, *final],
    )
    handler = logging.StreamHandler()
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.log_level)

    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    logger: structlog.stdlib.BoundLogger = structlog.stdlib.get_logger(name)
    return logger
