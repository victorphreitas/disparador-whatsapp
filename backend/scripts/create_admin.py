"""Cria ou atualiza o admin a partir de ADMIN_EMAIL / ADMIN_PASSWORD / ADMIN_NAME. Idempotente.

Uso: make admin   (ou, dentro de backend/: python -m scripts.create_admin)
"""

import asyncio
import sys

from app.core.config import Settings, get_settings
from app.core.db import create_engine, create_sessionmaker
from app.core.logging import configure_logging, get_logger
from app.services.users import AdminResult, upsert_admin

logger = get_logger("scripts.create_admin")

PLACEHOLDER_PASSWORD = "troque-esta-senha"
MIN_PASSWORD_LENGTH = 8


def validate_admin_settings(settings: Settings) -> list[str]:
    errors: list[str] = []
    password = settings.admin_password.get_secret_value()
    if "@" not in settings.admin_email:
        errors.append("ADMIN_EMAIL não configurado.")
    if not settings.admin_name.strip():
        errors.append("ADMIN_NAME não configurado.")
    if len(password) < MIN_PASSWORD_LENGTH:
        errors.append(f"ADMIN_PASSWORD precisa ter pelo menos {MIN_PASSWORD_LENGTH} caracteres.")
    if settings.app_env == "production" and password == PLACEHOLDER_PASSWORD:
        errors.append("Em produção, troque o ADMIN_PASSWORD padrão.")
    return errors


async def run(settings: Settings) -> AdminResult:
    engine = create_engine(settings.database_url.get_secret_value())
    try:
        async with create_sessionmaker(engine)() as session:
            user, result = await upsert_admin(
                session,
                email=settings.admin_email,
                password=settings.admin_password.get_secret_value(),
                name=settings.admin_name,
            )
            await session.commit()
            logger.info("admin_bootstrap", result=result, user_id=user.id, email=user.email)
            return result
    finally:
        await engine.dispose()


def main() -> int:
    settings = get_settings()
    configure_logging(settings)
    errors = validate_admin_settings(settings)
    if errors:
        for error in errors:
            print(f"Erro: {error}", file=sys.stderr)
        return 1
    result = asyncio.run(run(settings))
    messages = {
        "created": "Admin criado.",
        "updated": "Admin atualizado.",
        "unchanged": "Admin já estava em dia.",
    }
    print(f"{messages[result]} ({settings.admin_email})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
