"""GET /campaigns/{id}/funnel (M3, CONTRATOS_E_DADOS.md §1.1): funil com denominadores explícitos.

Cada etapa diz sobre o que é a taxa (`of`); `rate` é null quando o denominador é 0. Entrega inferida,
respostas de correlação fraca, revisões e vendas manuais (D15b) ficam FORA das etapas e das taxas, em
blocos próprios.
"""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

Base = Literal["eligible", "accepted", "delivered", "replied"]


class Stage(BaseModel):
    count: int
    of: Base
    rate: float | None


class DeliveredStage(Stage):
    confirmed_only: Literal[True] = True


class InterestStage(Stage):
    over_replied: float | None


class FunnelStages(BaseModel):
    accepted: Stage
    delivered: DeliveredStage
    replied: Stage
    interest: InterestStage
    rejection: Stage
    opt_out: Stage
    photos: Stage
    other: Stage
    no_outcome: Stage
    no_reply: Stage


class ReadMin(Stage):
    indicative: Literal[True] = True


class DeliveryInferred(BaseModel):
    count: int
    replies: int
    note: str


class WeakReplies(BaseModel):
    count: int
    recipients: int
    note: str


class NeedsReview(BaseModel):
    count: int


class AmbiguousReplies(BaseModel):
    """Respostas sem citação com mais de uma candidata (ou outra mensagem nossa no meio): aguardam revisão."""

    messages: int
    contacts: int


class RepliesBreakdown(BaseModel):
    """Respostas por confiança da atribuição, por DESTINATÁRIO (cada contato conta uma vez por métrica).

    confirmed = stages.replied (citação, botão ou confirmação de um usuário), a única com desfecho comercial.
    inferred = entregues sem resposta confirmada e com resposta INFERIDA (janela curta, candidata única):
    indicativa, nunca somada às confirmadas. identified = confirmed + inferred (conjuntos disjuntos).
    reacted = reação comprovada ao wamid da campanha, separada de respostas e sem desfecho.
    """

    confirmed: Stage
    confirmed_direct: int  # citação ou botão
    confirmed_by_user: int  # confirmadas por um usuário a partir de inferida, ambígua ou fraca
    inferred: Stage
    identified: Stage
    ambiguous: AmbiguousReplies
    reacted: Stage
    inferred_window_hours: int
    note: str


class ManualSales(BaseModel):
    count: int
    value_brl: Decimal
    note: str


class NotAccepted(BaseModel):
    """Elegíveis sem wamid: nunca entram como enviadas."""

    failed: int
    unknown: int
    waiting: int  # draft, queued, sending ou deferred: ainda podem sair
    cancelled: int
    expired: int = Field(default=0, description="Prazo final da campanha venceu antes do envio")


class NotDelivered(BaseModel):
    """Aceitas sem entrega confirmada."""

    failed: int
    rescheduled: int  # 131049: volta à fila uma única vez
    expired: int = Field(default=0, description="131049 cujo reenvio cairia depois do prazo final")
    pending: int  # aceitas aguardando o webhook (inclui as só inferidas)


class Excluded(BaseModel):
    skipped: int
    suppressed: int


class FunnelCost(BaseModel):
    currency: Literal["USD"]
    estimated: Decimal
    estimated_label: str
    unpriced: int  # entregues de categoria sem preço na tabela (ficam fora do estimado)
    per_delivered: Decimal | None
    per_reply: Decimal | None
    per_interest: Decimal | None
    actual: None  # D9: moeda e fatura não confirmadas; nenhum valor é apresentado como custo real
    actual_status: Literal["pending_d9"]
    billable_reported: int  # aceitas que o webhook marcou como cobráveis (sem valor)


class FunnelOut(BaseModel):
    campaign_id: int
    provider: str
    simulated: bool
    as_of: datetime
    eligible: int
    stages: FunnelStages
    read_min: ReadMin
    delivery_inferred: DeliveryInferred
    weakly_related_replies: WeakReplies
    needs_review: NeedsReview
    replies: RepliesBreakdown
    manual_sales: ManualSales
    not_accepted: NotAccepted
    not_delivered: NotDelivered
    excluded: Excluded
    cost: FunnelCost
