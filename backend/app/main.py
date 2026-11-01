"""Ponto de entrada da API: uvicorn app.main:app."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.router import api_router
from app.api.routes import health
from app.core.config import Settings, get_settings
from app.core.db import dispose_engine, get_sessionmaker
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging, get_logger
from app.providers.base import new_http_client
from app.providers.factory import get_provider
from app.services.templates import seed_mock_templates
from app.webhooks import whatsapp

logger = get_logger(__name__)


async def _seed_templates(app: FastAPI) -> None:
    """WA_PROVIDER=mock sem templates → sincroniza os 3 demo. Falha aqui não impede a API de subir."""
    try:
        async with get_sessionmaker()() as session:
            result = await seed_mock_templates(session, app.state.provider)
        if result is not None:
            logger.info("mock_templates_seeded", created=result.created)
    except Exception as exc:
        logger.warning("mock_templates_seed_failed", error=str(exc))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    logger.info(
        "api_startup",
        env=settings.app_env,
        provider=settings.wa_provider,
        sandbox=settings.is_sandbox,
    )
    app.state.http_client = new_http_client()
    app.state.provider = get_provider(settings, app.state.http_client)
    await _seed_templates(app)
    yield
    await app.state.http_client.aclose()
    await dispose_engine()
    logger.info("api_shutdown")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)

    app = FastAPI(
        title="Disparador WhatsApp — Pulso/Cluster",
        version=__version__,
        lifespan=lifespan,
        docs_url=None if settings.app_env == "production" else "/docs",
        redoc_url=None,
    )
    app.state.settings = settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_origin],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_error_handlers(app)

    app.include_router(health.router)
    app.include_router(whatsapp.router)
    app.include_router(api_router)
    return app


app = create_app()
