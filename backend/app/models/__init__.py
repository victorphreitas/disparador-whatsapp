"""Importa todos os modelos para registrá-los no Base.metadata (usado pelo autogenerate do Alembic)."""

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignRecipient
from app.models.contact import Contact
from app.models.conversation import Conversation, Message
from app.models.outcome import Outcome
from app.models.suppression import Suppression
from app.models.system_status import SystemStatus
from app.models.template import Template
from app.models.user import User
from app.models.webhook_event import WebhookEvent

__all__ = [
    "AuditLog",
    "Campaign",
    "CampaignRecipient",
    "Contact",
    "Conversation",
    "Message",
    "Outcome",
    "Suppression",
    "SystemStatus",
    "Template",
    "User",
    "WebhookEvent",
]
