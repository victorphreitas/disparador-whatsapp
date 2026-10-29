"""Erros padronizados da API: sempre {"error": {"code", "message", "details"}}."""

from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_logger

logger = get_logger(__name__)

# Mensagens ao usuário em português (CLAUDE.md, regra 8).
STATUS_MESSAGES: dict[int, str] = {
    400: "Requisição inválida.",
    401: "Não autenticado.",
    403: "Acesso negado.",
    404: "Recurso não encontrado.",
    405: "Método não permitido.",
    409: "Conflito com o estado atual do recurso.",
    413: "Conteúdo grande demais.",
    422: "Dados inválidos.",
    429: "Muitas requisições. Tente novamente em instantes.",
    500: "Erro interno. Tente novamente mais tarde.",
    503: "Serviço indisponível.",
}


class AppError(Exception):
    """Erro de negócio com código estável e mensagem para o usuário."""

    def __init__(self, code: str, message: str, status_code: int = 400, details: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


def error_response(status_code: int, code: str, message: str, details: Any = None) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "details": jsonable_encoder(details)}}
    return JSONResponse(status_code=status_code, content=body)


def _http_status(status_code: int) -> HTTPStatus | None:
    try:
        return HTTPStatus(status_code)
    except ValueError:
        return None


async def _app_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    return error_response(exc.status_code, exc.code, exc.message, exc.details)


async def _http_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    status = _http_status(exc.status_code)
    code = status.name.lower() if status else "http_error"
    message = STATUS_MESSAGES.get(exc.status_code, "Erro na requisição.")
    details = None
    if isinstance(exc.detail, str):
        # Usa o detail como mensagem só se for texto próprio (não a frase padrão em inglês) e não for 5xx.
        if exc.status_code < 500 and (status is None or exc.detail != status.phrase):
            message = exc.detail
    else:
        details = exc.detail
    response = error_response(exc.status_code, code, message, details)
    if exc.headers:
        response.headers.update(exc.headers)
    return response


async def _validation_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    details = [
        {"loc": list(err.get("loc", ())), "message": err.get("msg"), "type": err.get("type")}
        for err in exc.errors()
    ]
    return error_response(422, "validation_error", STATUS_MESSAGES[422], details)


async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled_error", path=request.url.path, method=request.method)
    return error_response(500, "internal_error", STATUS_MESSAGES[500])


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(Exception, _unhandled_error_handler)
