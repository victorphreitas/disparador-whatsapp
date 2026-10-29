"""Enums do domínio. No banco viram VARCHAR(32) + CHECK (native_enum=False), nunca CREATE TYPE."""

from enum import StrEnum


class UserRole(StrEnum):
    ADMIN = "admin"
    ANALYST = "analyst"
    OPERATOR = "operator"


class OptInStatus(StrEnum):
    UNKNOWN = "unknown"
    OPTED_IN = "opted_in"
    OPTED_OUT = "opted_out"


class SuppressionReason(StrEnum):
    OPT_OUT = "opt_out"
    UNDELIVERABLE = "undeliverable"
    MARKETING_OPT_OUT = "marketing_opt_out"
    MANUAL = "manual"


class SuppressionSource(StrEnum):
    BUTTON = "button"
    KEYWORD = "keyword"
    WEBHOOK_ERROR = "webhook_error"
    MANUAL = "manual"
    IMPORT = "import"


class Provider(StrEnum):
    MOCK = "mock"
    META = "meta"
    D360 = "d360"


class TemplateCategory(StrEnum):
    MARKETING = "MARKETING"
    UTILITY = "UTILITY"
    AUTHENTICATION = "AUTHENTICATION"


class TemplateStatus(StrEnum):
    APPROVED = "APPROVED"
    PENDING = "PENDING"
    REJECTED = "REJECTED"
    PAUSED = "PAUSED"
    DISABLED = "DISABLED"
    IN_APPEAL = "IN_APPEAL"
    UNKNOWN = "UNKNOWN"


class ParameterFormat(StrEnum):
    POSITIONAL = "POSITIONAL"
    NAMED = "NAMED"


class HeaderType(StrEnum):
    NONE = "NONE"
    TEXT = "TEXT"
    IMAGE = "IMAGE"
    VIDEO = "VIDEO"
    DOCUMENT = "DOCUMENT"


class CampaignStatus(StrEnum):
    DRAFT = "draft"
    SCHEDULED = "scheduled"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class RecipientStatus(StrEnum):
    DRAFT = "draft"
    SKIPPED = "skipped"
    QUEUED = "queued"
    SENDING = "sending"
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"
    DEFERRED = "deferred"
    SUPPRESSED = "suppressed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


# Estados que o worker pega na fila (índice parcial em campaign_recipients).
QUEUE_STATUSES: tuple[RecipientStatus, ...] = (RecipientStatus.QUEUED, RecipientStatus.DEFERRED)


class SendEndpoint(StrEnum):
    MESSAGES = "messages"
    MARKETING_MESSAGES = "marketing_messages"
    MOCK = "mock"


class OutcomeType(StrEnum):
    INTEREST = "interest"
    REJECTION = "rejection"
    SALE = "sale"
    OPT_OUT = "opt_out"
    PHOTOS = "photos"
    OTHER = "other"


class OutcomeSource(StrEnum):
    BUTTON = "button"
    KEYWORD = "keyword"
    MANUAL = "manual"
    LLM = "llm"
    COUPON = "coupon"


class MessageDirection(StrEnum):
    IN = "in"
    OUT = "out"


class MessageOrigin(StrEnum):
    API = "api"
    APP_ECHO = "app_echo"
    HISTORY = "history"
    MOCK = "mock"


class MessageType(StrEnum):
    TEXT = "text"
    TEMPLATE = "template"
    BUTTON = "button"
    INTERACTIVE = "interactive"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    DOCUMENT = "document"
    STICKER = "sticker"
    LOCATION = "location"
    CONTACTS = "contacts"
    REACTION = "reaction"
    ORDER = "order"
    SYSTEM = "system"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"


class MessageStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"
    DELETED = "deleted"
