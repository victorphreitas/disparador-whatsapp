import httpx
import pytest

from app.providers.errors import (
    ERROR_TABLE,
    backoff_factor,
    classify,
    error_from_exception,
    parse_error,
    send_error_from_exception,
)
from app.providers.types import ErrorKind


@pytest.mark.parametrize(
    ("code", "kind"),
    [
        (130429, ErrorKind.RETRYABLE),
        (131056, ErrorKind.RETRYABLE),
        (131000, ErrorKind.RETRYABLE),
        (131016, ErrorKind.RETRYABLE),
        (80007, ErrorKind.RETRYABLE),
        (4, ErrorKind.RETRYABLE),
        (131057, ErrorKind.RETRYABLE),
        (131049, ErrorKind.DEFER_24H),
        (131026, ErrorKind.SUPPRESS_CONTACT),
        (131050, ErrorKind.SUPPRESS_CONTACT),
        (131030, ErrorKind.RECIPIENT_FATAL),
        (131047, ErrorKind.RECIPIENT_FATAL),
        (131021, ErrorKind.RECIPIENT_FATAL),
        (130472, ErrorKind.RECIPIENT_FATAL),
        (131062, ErrorKind.RECIPIENT_FATAL),  # BSUID não suportado (fora do Apêndice)
        (132000, ErrorKind.TEMPLATE_FATAL),
        (132001, ErrorKind.TEMPLATE_FATAL),
        (132005, ErrorKind.TEMPLATE_FATAL),
        (132007, ErrorKind.TEMPLATE_FATAL),
        (132012, ErrorKind.TEMPLATE_FATAL),
        (132015, ErrorKind.TEMPLATE_FATAL),
        (132016, ErrorKind.TEMPLATE_FATAL),
        (131008, ErrorKind.TEMPLATE_FATAL),
        (131009, ErrorKind.TEMPLATE_FATAL),
        (100, ErrorKind.TEMPLATE_FATAL),
        (190, ErrorKind.ACCOUNT_FATAL),
        (131005, ErrorKind.ACCOUNT_FATAL),
        (131031, ErrorKind.ACCOUNT_FATAL),
        (131042, ErrorKind.ACCOUNT_FATAL),
        (131048, ErrorKind.ACCOUNT_FATAL),
        (133010, ErrorKind.ACCOUNT_FATAL),
    ],
)
def test_appendix_13_1_table(code: int, kind: ErrorKind) -> None:
    assert classify(code, 400) is kind


def test_table_has_appendix_codes_plus_bsuid() -> None:
    assert len(ERROR_TABLE) == 31  # 30 do Apêndice 13.1 + 131062 (BSUID)


def test_unmapped_and_http_fallbacks() -> None:
    assert classify(999999, 400) is ErrorKind.UNKNOWN
    assert classify(None, 400) is ErrorKind.UNKNOWN
    assert classify(None, 503) is ErrorKind.RETRYABLE
    assert classify(999999, 500) is ErrorKind.RETRYABLE
    assert classify(None, 429) is ErrorKind.RETRYABLE
    assert classify(None, 401) is ErrorKind.ACCOUNT_FATAL
    assert classify(None, 403) is ErrorKind.ACCOUNT_FATAL
    assert classify(999999, 403) is ErrorKind.ACCOUNT_FATAL
    # código mapeado vence o status HTTP
    assert classify(190, 500) is ErrorKind.ACCOUNT_FATAL


def test_table_is_configurable() -> None:
    from app.providers.errors import ErrorRule

    custom = {**ERROR_TABLE, 999999: ErrorRule(ErrorKind.RETRYABLE, "novo")}
    assert classify(999999, 400, custom) is ErrorKind.RETRYABLE


def test_parse_meta_error_body() -> None:
    body = {
        "error": {
            "message": "(#131026) Message undeliverable",
            "type": "OAuthException",
            "code": 131026,
            "error_data": {"messaging_product": "whatsapp", "details": "Message Undeliverable."},
            "fbtrace_id": "abc",
        }
    }
    error = parse_error(400, body)
    assert error.code == 131026
    assert error.kind is ErrorKind.SUPPRESS_CONTACT
    assert error.title == "OAuthException"
    assert error.message == "(#131026) Message undeliverable"
    assert error.details == "Message Undeliverable."
    assert error.http_status == 400


def test_parse_d360_v1_errors_list_and_garbage() -> None:
    error = parse_error(
        400, {"errors": [{"code": 1008, "title": "Required parameter is missing", "details": "x"}]}
    )
    assert (error.code, error.title, error.details, error.kind) == (
        1008,
        "Required parameter is missing",
        "x",
        ErrorKind.UNKNOWN,
    )
    assert parse_error(502, "<html>Bad gateway</html>").kind is ErrorKind.RETRYABLE
    assert parse_error(400, None).kind is ErrorKind.UNKNOWN


def test_network_errors_outside_sends_are_retryable() -> None:
    # GET de templates/health é idempotente: qualquer falha de rede pode ser repetida.
    assert error_from_exception(httpx.ReadTimeout("t")).kind is ErrorKind.RETRYABLE
    assert error_from_exception(httpx.ConnectError("c")).title == "Falha de conexão"


@pytest.mark.parametrize(
    "exc",
    [
        httpx.ConnectError("c"),
        httpx.ConnectTimeout("t"),
        httpx.PoolTimeout("p"),
        httpx.UnsupportedProtocol("u"),
        httpx.ProxyError("x"),
    ],
)
def test_send_errors_before_request_left_are_retryable(exc: httpx.HTTPError) -> None:
    assert send_error_from_exception(exc).kind is ErrorKind.RETRYABLE


@pytest.mark.parametrize(
    "exc",
    [
        httpx.ReadTimeout("t"),
        httpx.WriteTimeout("t"),
        httpx.ReadError("r"),
        httpx.WriteError("w"),
        httpx.RemoteProtocolError("p"),
    ],
)
def test_send_errors_after_request_left_are_outcome_unknown(exc: httpx.HTTPError) -> None:
    error = send_error_from_exception(exc)
    assert error.kind is ErrorKind.OUTCOME_UNKNOWN
    assert error.details is not None and "não reenviar" in error.details


def test_backoff_factor() -> None:
    assert backoff_factor(131056) > 1
    assert backoff_factor(130429) == 1
    assert backoff_factor(None) == 1
