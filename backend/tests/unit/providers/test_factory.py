import httpx

from app.providers.base import WhatsAppProvider
from app.providers.d360 import D360Provider
from app.providers.factory import get_provider
from app.providers.meta_cloud import MetaCloudProvider
from app.providers.mock import MockProvider
from tests.helpers import D360_SANDBOX, META_SETTINGS, build_settings


async def test_factory_picks_implementation() -> None:
    async with httpx.AsyncClient() as client:
        cases = [({}, MockProvider), (META_SETTINGS, MetaCloudProvider), (D360_SANDBOX, D360Provider)]
        for overrides, cls in cases:
            provider = get_provider(build_settings(**overrides), client)
            assert isinstance(provider, cls)
            assert isinstance(provider, WhatsAppProvider)
