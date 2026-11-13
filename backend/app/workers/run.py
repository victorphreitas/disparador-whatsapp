"""Worker: python -m app.workers.run (make worker).

Laços (asyncio.TaskGroup): agendador (5 s), envio (WORKER_POLL_SECONDS), eventos (EVENT_POLL_SECONDS, só com
EVENT_PROCESSOR_ENABLED=true; ver app/webhooks/processor.py) e heartbeat (15 s). SIGINT/SIGTERM: termina o
envio em curso, devolve à fila o que foi reivindicado e não enviado, e sai.

Vários workers e processos podem rodar juntos: a fila (SKIP LOCKED + porta) não duplica envios, o ritmo do
número é coordenado no Postgres (send_rate_slots) e os contadores de decisão também (workers/status.py). Cada
worker publica o próprio heartbeat (`worker:<id>`, relógio do banco) com a configuração de ritmo que ESTE
processo usa; o /system/status mostra todos e avisa quando divergem.
"""

import asyncio
import contextlib
import os
import signal
import socket
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import __version__
from app.core.config import Settings, get_settings
from app.core.db import create_engine, create_sessionmaker
from app.core.logging import configure_logging, get_logger
from app.providers.base import WhatsAppProvider, new_http_client
from app.providers.factory import get_provider
from app.webhooks.processor import EventProcessor
from app.workers.scheduler import Scheduler
from app.workers.sender import Sender
from app.workers.status import HEARTBEAT_SECONDS, mark_worker_stopped, write_heartbeat

logger = get_logger(__name__)

SCHEDULER_SECONDS = 5.0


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
        self.events = EventProcessor(sessionmaker, settings)
        self.worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"

    async def run(self) -> None:
        logger.info(
            "worker_started",
            pid=os.getpid(),
            version=__version__,
            provider=self._settings.wa_provider,
            real_send_allowed=self._settings.real_send_allowed,
        )
        async with asyncio.TaskGroup() as group:
            group.create_task(self._loop("scheduler", self.scheduler.run_once, SCHEDULER_SECONDS))
            group.create_task(self._loop("sender", self._send, self._settings.worker_poll_seconds))
            if self._settings.event_processor_enabled:
                group.create_task(self._loop("events", self._events, self._settings.event_poll_seconds))
            else:
                logger.info("event_processor_disabled")
            group.create_task(self._loop("heartbeat", self.heartbeat, HEARTBEAT_SECONDS))
        with contextlib.suppress(Exception):  # parada limpa: o status mostra "parado", não "sem sinal"
            async with self._sessionmaker() as session, session.begin():
                await mark_worker_stopped(session, self.worker_id)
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
        # Fila cheia: emenda lotes sem esperar o intervalo. Re-casamento e retenção rodam a cada ciclo.
        while not self.stop.is_set() and await self.events.tick() >= self._settings.event_batch_size:
            pass

    def heartbeat_info(self) -> dict[str, Any]:
        settings = self._settings
        return {
            "pid": os.getpid(),
            "host": socket.gethostname(),
            "version": __version__,
            "provider": settings.wa_provider,
            "event_processor": settings.event_processor_enabled,
            "event_processor_include_history": settings.event_processor_include_history,
            # T11: a configuração EFETIVA deste worker (a da API pode ser outra).
            "real_send": {
                "real_provider": settings.sends_real_messages,
                "enabled": settings.wa_real_send_enabled is True,
                "allowed": settings.real_send_allowed,
                # null = todas as campanhas; lista = só estas podem enviar (WA_SEND_CAMPAIGN_IDS).
                "campaign_ids": sorted(scope) if (scope := settings.send_campaign_scope) else None,
            },
            "rate": {
                "number_key": settings.sender_number_key,
                "per_second": settings.number_rate_per_second,
                "coexistence": settings.wa_coexistence,
                "max_start_lag_ms": settings.wa_rate_max_start_lag_ms,
            },
        }

    async def heartbeat(self) -> None:
        async with self._sessionmaker() as session, session.begin():
            await write_heartbeat(session, self.worker_id, self.heartbeat_info())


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
