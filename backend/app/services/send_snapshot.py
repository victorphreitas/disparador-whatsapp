"""Snapshot imutável de uma tentativa de envio (D13): o que foi enviado e o que cada botão significa.

Gravado pela porta do sender junto com a autorização do POST (campaign_recipients.send_snapshot) e copiado
para a mensagem aceita (messages.send_snapshot, imutável por trigger). A resposta de botão é interpretada pelo
snapshot da MENSAGEM respondida (context.id → wamid), nunca pelo mapeamento atual da campanha: uma nova
tentativa ou uma mudança de button_outcomes não muda o sentido de um clique numa mensagem antiga.
"""

from datetime import datetime
from typing import Any

from app.models import Campaign, CampaignRecipient, Template
from app.providers.types import SendTemplateRequest
from app.services.templates import template_fingerprint

SNAPSHOT_VERSION = 1


def build_send_snapshot(
    recipient: CampaignRecipient,
    campaign: Campaign,
    template: Template,
    request: SendTemplateRequest,
    authorized_at: datetime,
) -> dict[str, Any]:
    payloads = {button.index: button.payload for button in request.buttons}
    buttons = []
    for button in template.buttons:
        index = int(button["index"])
        if index not in payloads:
            continue
        buttons.append(
            {
                "index": index,
                "text": str(button.get("text") or ""),
                "payload": payloads[index],
                "outcome": campaign.button_outcomes.get(str(index)),
            }
        )
    return {
        "version": SNAPSHOT_VERSION,
        "recipient_id": recipient.id,
        "campaign_id": campaign.id,
        "attempt": recipient.attempts,
        "deferred_count": recipient.deferred_count,
        "authorized_at": authorized_at.isoformat(),
        "config_version": campaign.config_version,
        "template": {
            "id": template.id,
            "name": template.name,
            "language": template.language,
            "category": str(template.category),
            "fingerprint": template_fingerprint(template),
        },
        "buttons": buttons,
    }


def snapshot_button(snapshot: dict[str, Any] | None, index: int) -> dict[str, Any] | None:
    if not snapshot:
        return None
    for button in snapshot.get("buttons") or []:
        if isinstance(button, dict) and button.get("index") == index:
            return button
    return None
