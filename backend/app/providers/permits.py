"""Permissão de POST (M1b.1): o último ponto antes de cada chamada HTTP de envio ao provedor.

Todo POST de envio passa por `permit_post()`: o `post_message` (Meta e 360dialog, inclusive o fallback
/marketing_messages → /messages da 360dialog) e o MockProvider (no ponto equivalente ao HTTP). Quem envia
(o sender e scripts/send_test.py) coloca uma `SendPermit` no contexto (ContextVar) antes de chamar o provedor.

- A 1ª chamada usa a autorização dada pela porta do sender (`granted_at`): só vale se não passou mais que
  `max_lag_seconds` desde o início da autorização (a "cerca"). Atrasou → não envia; o provedor devolve
  RATE_DEFERRED, que prova que o POST NÃO começou, e a linha volta à fila sem gastar tentativa.
- As seguintes (fallback) e qualquer chamada sem autorização prévia pedem uma vaga nova, já (`acquire`):
  espera fora de transação e repete até conseguir uma vaga que passe pela cerca.
- Sem permissão no contexto não há controle: só acontece em teste que chama o provedor diretamente.
Nunca levanta exceção: falha ao obter a vaga vira "não enviar".
"""

import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field

from app.core.logging import get_logger
from app.models.enums import SendEndpoint
from app.providers.types import ErrorKind, ProviderError, SendOutcome, SendResult

logger = get_logger(__name__)

CURRENT_PERMIT: ContextVar["SendPermit | None"] = ContextVar("send_permit", default=None)


@dataclass
class SendPermit:
    max_lag_seconds: float
    # Pede uma vaga nova e espera por ela; True quando a vaga passou pela cerca, False se não deu (parado).
    acquire: Callable[[], Awaitable[bool]]
    granted_at: float | None = None  # time.monotonic() do INÍCIO da autorização dada pela porta
    posts: int = 0
    lag_aborts: int = 0
    on_post: Callable[[], None] | None = field(default=None, repr=False)  # instrumentação de testes

    async def use(self) -> bool:
        if self.granted_at is not None:
            granted, self.granted_at = self.granted_at, None
            lag = time.monotonic() - granted
            if lag > self.max_lag_seconds:
                # Sem nova vaga aqui: a porta já gravou locked_at; quem decide é o sender (devolve à fila).
                self.lag_aborts += 1
                logger.warning("send_permit_late", lag_ms=round(lag * 1000, 1))
                return False
            return self._granted()
        try:
            ok = await self.acquire()
        except Exception as exc:  # banco fora do ar etc.: nunca enviar sem vaga
            logger.warning("send_permit_failed", error_type=type(exc).__name__)
            return False
        return self._granted() if ok else False

    def _granted(self) -> bool:
        self.posts += 1
        if self.on_post is not None:
            self.on_post()
        return True


async def permit_post() -> bool:
    permit = CURRENT_PERMIT.get()
    return True if permit is None else await permit.use()


REAL_SEND_DISABLED_TITLE = "Envio real desabilitado (WA_REAL_SEND_ENABLED=false): nada foi enviado"


def send_disabled(endpoint: SendEndpoint) -> SendResult:
    """Prova de que o POST não começou: a trava global de envio real (T11) está desligada."""
    return SendResult(
        outcome=SendOutcome.REJECTED,
        endpoint_used=endpoint,
        error=ProviderError(code=None, title=REAL_SEND_DISABLED_TITLE, kind=ErrorKind.SEND_DISABLED),
    )


def not_sent(endpoint: SendEndpoint) -> SendResult:
    """Prova de que o POST não começou: nenhuma requisição saiu."""
    return SendResult(
        outcome=SendOutcome.REJECTED,
        endpoint_used=endpoint,
        error=ProviderError(
            code=None,
            title="Envio não iniciado: vaga de ritmo do número expirou antes do POST",
            kind=ErrorKind.RATE_DEFERRED,
        ),
    )
