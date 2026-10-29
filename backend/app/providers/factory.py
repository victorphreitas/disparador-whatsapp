"""Escolhe a implementação pelo WA_PROVIDER (D1) e expõe a dependência do FastAPI."""

from typing import Annotated

import httpx
from fastapi import Depends, Request

from app.core.config import Settings
from app.providers.base import WhatsAppProvider, new_http_client
from app.providers.d360 import D360Provider
from app.providers.meta_cloud import MetaCloudProvider
from app.providers.mock import MockProvider


def get_provider(settings: Settings, client: httpx.AsyncClient) -> WhatsAppProvider:
    match settings.wa_provider:
        case "mock":
            return MockProvider(settings, client)
        case "meta":
            return MetaCloudProvider(settings, client)
        case "d360":
            return D360Provider(settings, client)


def get_http_client(request: Request) -> httpx.AsyncClient:
    """Um AsyncClient por app (criado no lifespan; criado sob demanda se o lifespan não rodou)."""
    client: httpx.AsyncClient | None = getattr(request.app.state, "http_client", None)
    if client is None:
        client = new_http_client()
        request.app.state.http_client = client
    return client


def get_whatsapp_provider(request: Request) -> WhatsAppProvider:
    """Um provedor por app: o MockProvider guarda estado (tentativas, webhooks pendentes)."""
    provider: WhatsAppProvider | None = getattr(request.app.state, "provider", None)
    if provider is None:
        provider = get_provider(request.app.state.settings, get_http_client(request))
        request.app.state.provider = provider
    return provider


ProviderDep = Annotated[WhatsAppProvider, Depends(get_whatsapp_provider)]
