"""Vínculo do envelope com o canal configurado (perfil d360_production_direct).

Sem HMAC, o Basic prova que quem chamou conhece a credencial do webhook; não prova sozinho de qual canal o
envelope veio. A credencial é de um único canal (D360_PHONE_NUMBER_ID / D360_WABA_ID), e o envelope precisa
declarar exatamente esse canal em todos os pontos onde o declara. Credencial válida + canal coerente: aceito.
Credencial válida + canal divergente ou não verificável: gravado em quarentena, nunca processado.

Dois tipos de problema, com quarentenas diferentes (channel_verdict):
- canal COMPROVADAMENTE divergente: entry.id de outra WABA ou metadata.phone_number_id de outro número
  → channel_mismatch. Basta um ponto divergente em qualquer lugar do envelope.
- formato que impede verificar o canal (sem entry, change malformado, metadata ausente…) → invalid_format.
  Pode ser reenfileirado depois de uma correção: o processador confere o canal de novo antes de
  qualquer efeito.

M8.2: o envelope de histórico da 360dialog para parceiros (`{id, event:"history", data:{id, metadata,
history[]}}`, F2) é conferido do mesmo jeito: `data.id` = WABA e `data.metadata.phone_number_id` = número. Só
o evento `history` com `data.history[]` tem esse caminho; qualquer outro `{event, data}` (inclusive o exemplo
ilustrativo do suporte) continua `unexpected_object`. A autenticação (cabeçalhos) não muda com o formato.

Funções puras, sem I/O. Devolvem só o motivo, nunca um valor recebido.
"""

from typing import Any

from app.models.enums import QuarantineReason
from app.services.history_canonical import is_partner_history

# Campos que a Meta entrega no webhook do número: precisam trazer metadata.phone_number_id.
PHONE_NUMBER_FIELDS = frozenset({"messages", "smb_message_echoes", "smb_app_state_sync", "history"})
EXPECTED_OBJECT = "whatsapp_business_account"


# Divergência comprovada: o envelope declara outro canal. O resto é formato (canal não verificável).
PROVEN_MISMATCH = frozenset({"waba_mismatch", "phone_number_mismatch"})


def channel_problem(payload: dict[str, Any], *, phone_number_id: str, waba_id: str) -> str | None:
    """None se todo o envelope pertence ao canal; senão, o motivo. Divergência comprovada vence formato."""
    problems = _problems(payload, phone_number_id=phone_number_id, waba_id=waba_id)
    mismatch = next((problem for problem in problems if problem in PROVEN_MISMATCH), None)
    return mismatch or (problems[0] if problems else None)


def channel_verdict(
    payload: dict[str, Any], *, phone_number_id: str, waba_id: str
) -> tuple[QuarantineReason, str] | None:
    """(motivo da quarentena, código) ou None se o envelope é do canal."""
    problem = channel_problem(payload, phone_number_id=phone_number_id, waba_id=waba_id)
    if problem is None:
        return None
    if problem in PROVEN_MISMATCH:
        return QuarantineReason.CHANNEL_MISMATCH, problem
    return QuarantineReason.INVALID_FORMAT, problem


def _problems(payload: dict[str, Any], *, phone_number_id: str, waba_id: str) -> list[str]:
    """Todos os problemas do envelope, na ordem (para não esconder uma divergência atrás de um formato)."""
    if is_partner_history(payload):
        return _partner_problems(payload["data"], phone_number_id=phone_number_id, waba_id=waba_id)
    if payload.get("object") != EXPECTED_OBJECT:
        return ["unexpected_object"]
    entries = payload.get("entry")
    if not isinstance(entries, list) or not entries:
        return ["no_entries"]
    problems: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            problems.append("malformed_entry")
            continue
        declared = entry.get("id")
        if not isinstance(declared, str) or not declared:
            problems.append("waba_id_missing")
        elif declared != waba_id:
            problems.append("waba_mismatch")
        changes = entry.get("changes")
        if not isinstance(changes, list) or not changes:
            problems.append("no_changes")
            continue
        for change in changes:
            problem = _change_problem(change, phone_number_id)
            if problem is not None:
                problems.append(problem)
    return problems


def _change_problem(change: Any, phone_number_id: str) -> str | None:
    if not isinstance(change, dict) or not isinstance(change.get("field"), str):
        return "malformed_change"
    value = change.get("value")
    if not isinstance(value, dict):
        return "malformed_change"
    metadata = value.get("metadata")
    if metadata is None:
        # Eventos da WABA (ex.: status de template) não têm metadata: o entry.id já vinculou o canal.
        return "metadata_missing" if change["field"] in PHONE_NUMBER_FIELDS else None
    if not isinstance(metadata, dict):
        return "malformed_metadata"
    declared = metadata.get("phone_number_id")
    if not isinstance(declared, str) or not declared:
        return "phone_number_id_missing"  # ausente ou de outro tipo: não prova outro canal
    if declared != phone_number_id:
        return "phone_number_mismatch"
    return None


def _partner_problems(data: dict[str, Any], *, phone_number_id: str, waba_id: str) -> list[str]:
    problems: list[str] = []
    declared = data.get("id")
    if not isinstance(declared, str) or not declared:
        problems.append("waba_id_missing")
    elif declared != waba_id:
        problems.append("waba_mismatch")
    problem = _change_problem({"field": "history", "value": data}, phone_number_id)
    if problem is not None:
        problems.append(problem)
    return problems
