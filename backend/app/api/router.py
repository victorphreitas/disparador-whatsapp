"""Router principal da API. Os routers de cada domínio entram aqui."""

from fastapi import APIRouter

from app.api.routes import (
    auth,
    campaigns,
    contacts,
    conversations,
    history_imports,
    suppression_candidates,
    system,
    templates,
    users,
    webhook_events,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(templates.router)
api_router.include_router(contacts.router)
api_router.include_router(conversations.router)
api_router.include_router(campaigns.router)
api_router.include_router(webhook_events.router)
api_router.include_router(history_imports.router)
api_router.include_router(suppression_candidates.router)
api_router.include_router(system.router)
