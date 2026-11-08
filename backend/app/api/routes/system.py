"""GET /system/status (M3): workers, webhook, fila, eventos, limite de 24h, ritmo, contadores e alertas."""

from fastapi import APIRouter

from app.api.deps import OperatorUser, SessionDep, SettingsDep
from app.schemas.system import SystemStatusOut
from app.services.system_status import collect_status

router = APIRouter(prefix="/system", tags=["system"])


@router.get("/status", response_model=SystemStatusOut)
async def system_status(_user: OperatorUser, session: SessionDep, settings: SettingsDep) -> SystemStatusOut:
    """Estado global, lido do banco: vale com qualquer número de workers e processos."""
    return await collect_status(session, settings)
