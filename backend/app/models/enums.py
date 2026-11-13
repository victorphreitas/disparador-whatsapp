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
    # Prazo final de envio da campanha (send_deadline) passou antes do POST: estado final, nunca reenviado.
    # Diferente de 'cancelled' (decisão do operador); o último erro da linha é preservado.
    EXPIRED = "expired"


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
    # M8.0: só o histórico usa. Direção sem prova (sem `from`, `from` que não é o contato nem o número do
    # negócio, sinais contraditórios). Nunca é tratada como saída nem como entrada: vai para revisão.
    UNKNOWN = "unknown"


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
    # M8.5: mídia do histórico sem arquivo (a Meta manda o marcador; o tipo original não vem).
    MEDIA_PLACEHOLDER = "media_placeholder"


class MessageStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"
    DELETED = "deleted"


# ---------------- processamento de eventos (M2) ----------------


class QuarantineReason(StrEnum):
    """Por que um webhook_events saiu da fila sem ser processado. Cada motivo tem recuperação própria."""

    CHANNEL_MISMATCH = "channel_mismatch"  # autenticado, mas de outro canal (perfil direct)
    INVALID_FORMAT = "invalid_format"  # não é um envelope reconhecível
    PROCESSING_FAILED = "processing_failed"  # esgotou as tentativas do processador


class WaEventKind(StrEnum):
    STATUS = "status"
    INBOUND = "inbound"
    ECHO = "echo"
    HISTORY = "history"
    PROVIDER_ERROR = "provider_error"
    TEMPLATE_STATUS = "template_status"
    STATE_SYNC = "state_sync"
    INVALID = "invalid"
    UNKNOWN = "unknown"


class WaEventResult(StrEnum):
    APPLIED = "applied"  # projeção aplicada
    RECORDED = "recorded"  # guardado, sem efeito de negócio (por desenho)
    IGNORED_REGRESSION = "ignored_regression"  # chegou depois de um estado mais avançado
    UNMATCHED = "unmatched"  # ainda sem mensagem conhecida: o re-casador tenta de novo
    ORPHAN = "orphan"  # sem casamento depois da janela de re-casamento
    CONFLICT = "conflict"  # evidências contraditórias: nada aplicado, precisa de análise
    NEEDS_REVIEW = "needs_review"  # aplicado em parte, com revisão pendente
    INVALID = "invalid"  # item malformado dentro de um envelope válido


class Correlation(StrEnum):
    """Confiança da atribuição de uma mensagem recebida a um envio de campanha (D15, revisão de 13/11/2026).

    STRONG e MANUAL são confirmações (prova no evento ou decisão de um usuário). INFERRED deduz pela janela
    curta, AMBIGUOUS pede revisão; nenhuma das duas vira confirmação sem um usuário.
    """

    STRONG = "strong"  # comprovada: citação do wamid, botão conferido ou reação ao wamid
    MANUAL = "manual"  # confirmada por um usuário a partir de inferida, ambígua ou fraca
    INFERRED = "inferred"  # sem citação, candidata única na janela curta, sem evidência contrária
    AMBIGUOUS = "ambiguous"  # sem citação, mais de uma candidata ou outra mensagem nossa no meio
    WEAK = "weak"  # sem citação, nada na janela curta e alguma candidata na janela longa
    CONFLICT = "conflict"  # evidências contraditórias no próprio evento
    REJECTED = "rejected"  # um usuário rejeitou a atribuição sugerida
    NONE = "none"


class AttributionSource(StrEnum):
    """De onde veio a atribuição (a confiança fica em Correlation)."""

    CONTEXT = "context"  # context.id = wamid do envio
    BUTTON = "button"  # botão conferido com o snapshot
    REACTION = "reaction"  # reaction.message_id = wamid do envio
    TIME_WINDOW = "time_window"  # dedução temporal (inferida, ambígua ou fraca)
    OPERATOR = "operator"  # decisão de um usuário (confirmação ou rejeição)


class CandidateStatus(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    DISMISSED = "dismissed"


class CandidateRule(StrEnum):
    BUTTON = "button"
    KEYWORD = "keyword"


class CandidateAutoResolution(StrEnum):
    """Resolução AUTOMÁTICA de um candidato de opt-out (M8.1; aplicada no M8.2).

    Nulo = pendente ou decisão humana.

    Reaproveita os estados existentes: `direction_out` acompanha `dismissed` (a mensagem era do negócio);
    `already_suppressed` acompanha `confirmed` (o contato já tem supressão independente; nada é duplicado).
    """

    DIRECTION_OUT = "direction_out"
    ALREADY_SUPPRESSED = "already_suppressed"


class HistorySource(StrEnum):
    HUB_FILE = "hub_file"  # arquivo baixado no Hub da 360dialog (leitor pendente da amostra oficial)
    WEBHOOK = "webhook"  # eventos `history` recebidos por webhook
    SYNTHETIC_FILE = "synthetic_file"  # arquivo no formato canônico (testes e ensaio do M8.3/M8.7)


class HistoryImportStatus(StrEnum):
    """Processamento técnico da importação (completude técnica, §3.7 A do PLANO_M8_HISTORICO)."""

    RECEIVED = "received"  # bytes guardados, nada validado
    VALIDATED = "validated"  # chunks registrados e conferidos (canal, formato); nada aplicado
    APPLYING = "applying"  # aplicação em curso (ou interrompida: retomável pelos checkpoints)
    APPLIED = "applied"  # todos os chunks aplicados ou inválidos com motivo
    RECONCILED = "reconciled"  # relatório e conciliação concluídos (M8.4)
    FAILED = "failed"  # erro técnico; retomável
    ABORTED = "aborted"  # encerrada por decisão humana; terminal


class HistoryProviderStatus(StrEnum):
    """O que o PROVEDOR entregou (completude do histórico, §3.7 B). Independe do status técnico."""

    UNKNOWN = "unknown"  # nenhum progresso informado (ou importação ainda aberta)
    COMPLETE = "complete"  # progress = 100 visto e nenhum erro do provedor
    INCOMPLETE = "incomplete"  # algum progresso informado, mas sem 100 (ou 100 com erro do provedor)
    DECLINED = "declined"  # a empresa recusou o compartilhamento (2593109)
    UNAVAILABLE = "unavailable"  # M8.4: só erros do provedor (sem 2593109), sem mensagem nem progresso


class HistoryChunkStatus(StrEnum):
    PENDING = "pending"  # registrado; ainda não aplicado (ou aplicado em parte: ver item_offset)
    APPLIED = "applied"
    INVALID = "invalid"  # não aplicável, com error_code


class HistoryMessageStatus(StrEnum):
    """`history_context.status` da Meta: último status conhecido no app. Nunca vira `messages.status`."""

    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    PLAYED = "played"
    ERROR = "error"
    PENDING = "pending"


class MediaAvailability(StrEnum):
    """M8.5: o que se sabe do conteúdo de mídia de uma mensagem. Nunca há download no M8."""

    REFERENCED = "referenced"  # há identificador da mídia do provedor (e só o que veio junto)
    UNAVAILABLE = "unavailable"  # é mídia, mas não há identificador (marcador ou objeto sem id)
    UNKNOWN = "unknown"  # tipo de mensagem não reconhecido: não se presume que seja ou não mídia


class MediaReason(StrEnum):
    PLACEHOLDER = "placeholder"  # `type = media_placeholder`
    NO_MEDIA_ID = "no_media_id"  # tipo de mídia conhecido, objeto sem `id`
    UNRECOGNIZED_TYPE = "unrecognized_type"  # tipo fora dos conhecidos (inclusive `unsupported`)


class MediaSource(StrEnum):
    """Quem descreveu a mídia por último. Ao vivo prevalece sobre histórico."""

    HISTORY_FILE = "history_file"
    HISTORY_WEBHOOK = "history_webhook"
    LIVE_WEBHOOK = "live_webhook"
    APP_ECHO = "app_echo"


class AppContactState(StrEnum):
    """M8.6: estado do contato na agenda do app (`smb_app_state_sync`). Não é consentimento."""

    PRESENT = "present"  # último `add` aplicado
    REMOVED = "removed"  # último `remove` aplicado (nada é apagado no Pulso)
