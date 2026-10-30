"""Token bucket de capacidade 1: no máximo `rate` envios por segundo, sem rajada.

Em memória, por processo (não distribuído): por isso o MVP roda um único worker.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable


class TokenBucket:
    def __init__(
        self,
        rate: float,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if rate <= 0:
            raise ValueError("rate precisa ser positivo")
        self.rate = rate
        self._clock = clock
        self._sleep = sleep
        self._next_at: float | None = None

    async def acquire(self) -> None:
        """Espera a vez do próximo envio. O 1º sai na hora; os seguintes, a cada 1/rate segundos."""
        now = self._clock()
        if self._next_at is None or now >= self._next_at:
            self._next_at = now + 1 / self.rate
            return
        wait = self._next_at - now
        self._next_at += 1 / self.rate
        await self._sleep(wait)
