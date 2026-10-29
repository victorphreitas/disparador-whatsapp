"""Login (OAuth2 password flow → JWT) e dados do usuário logado."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import CurrentUser, SessionDep, SettingsDep
from app.core.logging import get_logger
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import create_access_token, verify_password
from app.schemas.auth import TokenOut
from app.schemas.users import UserOut
from app.services.audit import log_action
from app.services.users import get_user_by_email

logger = get_logger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 60.0


def get_login_limiter(request: Request) -> SlidingWindowRateLimiter:
    limiter: SlidingWindowRateLimiter | None = getattr(request.app.state, "login_limiter", None)
    if limiter is None:
        limiter = SlidingWindowRateLimiter(LOGIN_MAX_ATTEMPTS, LOGIN_WINDOW_SECONDS)
        request.app.state.login_limiter = limiter
    return limiter


@router.post("/token", response_model=TokenOut, summary="Login (usuário = e-mail)")
async def login(
    request: Request,
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: SessionDep,
    settings: SettingsDep,
    limiter: Annotated[SlidingWindowRateLimiter, Depends(get_login_limiter)],
) -> TokenOut:
    client_ip = request.client.host if request.client else "unknown"
    retry_after = limiter.hit(client_ip)
    if retry_after is not None:
        logger.warning("login_rate_limited", ip=client_ip)
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Muitas tentativas de login. Aguarde um minuto e tente de novo.",
            headers={"Retry-After": str(max(1, int(retry_after) + 1))},
        )

    user = await get_user_by_email(session, form.username)
    if not verify_password(form.password, user.password_hash if user else None) or user is None:
        logger.info("login_failed", ip=client_ip)
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="E-mail ou senha inválidos.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Usuário desativado.")

    token = create_access_token(user.id, user.role, settings)
    await log_action(session, user, "auth.login", "user", user.id, {"ip": client_ip})
    await session.commit()
    return TokenOut(access_token=token, expires_in=settings.jwt_expires_minutes * 60)


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)
