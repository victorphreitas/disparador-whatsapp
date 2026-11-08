"""Importa todos os modelos para registrá-los no Base.metadata (usado pelo autogenerate do Alembic)."""

from app.models.audit_log import AuditLog
from app.models.campaign import Campaign, CampaignRecipient
from app.models.contact import Contact
from app.models.contact_app import ContactAppEntry
from app.models.conversation import Conversation, Message
from app.models.history_import import HistoryImport, HistoryImportChunk, HistoryImportRaw
from app.models.message_media import MessageMedia
from app.models.outcome import Outcome
from app.models.send_rate import SendRateSlot
from app.models.suppression import Suppression
from app.models.system_status import SystemStatus
from app.models.template import Template
from app.models.user import User
from app.models.wa_event import SuppressionCandidate, WaEvent
from app.models.webhook_event import WebhookEvent, WebhookRawBody

__all__ = [
    "ContactAppEntry",
    "AuditLog",
    "Campaign",
    "CampaignRecipient",
    "Contact",
    "HistoryImport",
    "HistoryImportChunk",
    "MessageMedia",
    "HistoryImportRaw",
    "Conversation",
    "Message",
    "Outcome",
    "SendRateSlot",
    "Suppression",
    "SuppressionCandidate",
    "SystemStatus",
    "Template",
    "User",
    "WaEvent",
    "WebhookEvent",
    "WebhookRawBody",
]
