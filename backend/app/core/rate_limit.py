"""Rate limit em memória (janela deslizante). Suficiente para um único processo da API."""

import time
from collections import deque
from collections.abc import Callable


class SlidingWindowRateLimiter:
    def __init__(
        self, max_attempts: int, window_seconds: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}

    def hit(self, key: str) -> float | None:
        """Registra uma tentativa. Devolve None se permitida, ou os segundos até liberar."""
        now = self._clock()
        hits = self._hits.setdefault(key, deque())
        while hits and now - hits[0] >= self.window_seconds:
            hits.popleft()
        if len(hits) >= self.max_attempts:
            return self.window_seconds - (now - hits[0])
        hits.append(now)
        self._prune(now)
        return None

    def _prune(self, now: float) -> None:
        if len(self._hits) < 1024:
            return
        stale = [key for key, hits in self._hits.items() if not hits or now - hits[-1] >= self.window_seconds]
        for key in stale:
            del self._hits[key]
