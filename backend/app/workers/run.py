"""Worker: python -m app.workers.run (make worker).

Laços (asyncio.TaskGroup): agendador (5 s), envio (WORKER_POLL_SECONDS), eventos (placeholder do B10) e
heartbeat (15 s). SIGINT/SIGTERM: termina o envio em curso, devolve à fila o que foi reivindicado e não
enviado, e sai.

MVP: rode UM único processo worker. O token bucket e o contador de erros de template são em memória (não
distribuídos); dois processos não duplicam envios, mas somam o ritmo.
"""

import asyncio
import contextlib
import os
import signal
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import __version__
from app.core.config import Settings, get_settings
from app.core.db import create_engine, create_sessionmaker
from app.core.logging import configure_logging, get_logger
from app.providers.base import WhatsAppProvider, new_http_client
from app.providers.factory import get_provider
from app.workers.scheduler import Scheduler
from app.workers.sender import Sender
from app.workers.status import HEARTBEAT, set_status

logger = get_logger(__name__)

SCHEDULER_SECONDS = 5.0
HEARTBEAT_SECONDS = 15.0
EVENT_LOOP_SECONDS = 30.0


class Worker:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        provider: WhatsAppProvider,
        settings: Settings,
        *,
        stop: asyncio.Event | None = None,
    ) -> None:
        self.stop = stop or asyncio.Event()
        self._sessionmaker = sessionmaker
        self._settings = settings
        self.scheduler = Scheduler(sessionmaker, settings)
        self.sender = Sender(sessionmaker, provider, settings, stop=self.stop)

    async def run(self) -> None:
        logger.info(
            "worker_started", pid=os.getpid(), version=__version__, provider=self._settings.wa_provider
        )
        async with asyncio.TaskGroup() as group:
            group.create_task(self._loop("scheduler", self.scheduler.run_once, SCHEDULER_SECONDS))
            group.create_task(self._loop("sender", self._send, self._settings.worker_poll_seconds))
            group.create_task(self._loop("events", self._events, EVENT_LOOP_SECONDS))
            group.create_task(self._loop("heartbeat", self.heartbeat, HEARTBEAT_SECONDS))
        logger.info("worker_stopped")

    async def _loop(self, name: str, step: Callable[[], Awaitable[object]], interval: float) -> None:
        while not self.stop.is_set():
            try:
                await step()
            except Exception:  # um ciclo com erro não derruba o worker; o próximo tenta de novo
                logger.exception("worker_loop_error", loop=name)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.stop.wait(), timeout=interval)

    async def _send(self) -> None:
        # Enquanto houver fila pronta, emenda lotes sem esperar o intervalo de polling.
        while not self.stop.is_set() and await self.sender.run_once():
            pass

    async def _events(self) -> None:
        logger.debug("event_loop_placeholder", note="processamento de webhooks entra no B10")

    async def heartbeat(self) -> None:
        async with self._sessionmaker() as session, session.begin():
            await set_status(
                session,
                HEARTBEAT,
                {"at": datetime.now(UTC).isoformat(), "pid": os.getpid(), "version": __version__},
            )


async def main() -> None:
    settings = get_settings()
    configure_logging(settings)
    engine = create_engine(settings.database_url.get_secret_value())
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    try:
        async with new_http_client() as client:
            worker = Worker(create_sessionmaker(engine), get_provider(settings, client), settings, stop=stop)
            await worker.run()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
