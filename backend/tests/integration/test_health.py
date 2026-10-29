from collections.abc import AsyncIterator

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import create_engine, create_sessionmaker, get_session
from app.main import create_app


async def test_health_ok(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "env": "test",
        "provider": "mock",
        "sandbox": True,
        "db": "ok",
    }


async def test_health_reports_db_error(test_settings: Settings) -> None:
    app: FastAPI = create_app(test_settings)
    broken = create_engine("postgresql+asyncpg://nobody:wrong@127.0.0.1:1/nope")
    sessionmaker = create_sessionmaker(broken)

    async def _broken_session() -> AsyncIterator[AsyncSession]:
        async with sessionmaker() as session:
            yield session

    app.dependency_overrides[get_session] = _broken_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health")
    await broken.dispose()
    assert response.status_code == 503
    assert response.json()["db"] == "erro"
    assert response.json()["status"] == "degraded"


async def test_errors_use_standard_shape(client: AsyncClient) -> None:
    response = await client.get("/nao-existe")
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "Recurso não encontrado.", "details": None}
    }


async def test_cors_allows_only_frontend_origin(client: AsyncClient, test_settings: Settings) -> None:
    allowed = await client.options(
        "/health",
        headers={"Origin": test_settings.frontend_origin, "Access-Control-Request-Method": "GET"},
    )
    assert allowed.headers.get("access-control-allow-origin") == test_settings.frontend_origin
    denied = await client.options(
        "/health",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in denied.headers
