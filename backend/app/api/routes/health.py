"""GET /health — estado da API, do provedor e do banco."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import AppEnv, Settings, WaProvider
from app.core.db import get_session
from app.core.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(tags=["health"])


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    env: AppEnv
    provider: WaProvider
    sandbox: bool
    db: Literal["ok", "erro"]


@router.get("/health", response_model=HealthOut)
async def health(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> HealthOut:
    settings: Settings = request.app.state.settings
    db_status: Literal["ok", "erro"] = "ok"
    try:
        await session.execute(text("SELECT 1"))
    except Exception as exc:
        logger.warning("health_db_error", error=str(exc))
        db_status = "erro"
    if db_status != "ok":
        response.status_code = 503
    return HealthOut(
        status="ok" if db_status == "ok" else "degraded",
        env=settings.app_env,
        provider=settings.wa_provider,
        sandbox=settings.is_sandbox,
        db=db_status,
    )
