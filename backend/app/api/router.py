"""Router principal da API. Os routers de cada domínio entram aqui."""

from fastapi import APIRouter

from app.api.routes import auth, campaigns, contacts, templates, users

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(templates.router)
api_router.include_router(contacts.router)
api_router.include_router(campaigns.router)
