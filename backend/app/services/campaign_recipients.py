"""Destinatários de campanha: do CSV (Apêndice 13.3) a linhas validadas em campaign_recipients.

Só entra na fila o que é válido: cada linha vira 'draft' (válida) ou 'skipped' com validation_errors
[{code, message, level}]. Os códigos são estáveis (frontend e export dependem deles).
"""

import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models import Campaign, CampaignRecipient, Contact, Suppression, Template
from app.models.enums import HeaderType, OptInStatus, ParameterFormat, RecipientStatus, TemplateCategory
from app.providers.payload import sanitize_param
from app.schemas.campaigns import (
    DEFAULT_LANGUAGE,
    ColumnTemplate,
    FixedTemplate,
    NamedParams,
    PositionalParams,
    RecipientMappingIn,
)
from app.services.campaign_state import ensure_draft
from app.services.contacts import ImportMapping, import_contacts, preload_by_variants
from app.services.csv_import import CsvRow, CsvTable, parse_opt_in
from app.services.messaging_limit import maybe_sent_since
from app.services.phone import InvalidPhone, br_variants, normalize_phone
from app.services.templates import Params, template_fingerprint, template_issues, validate_params

_CHUNK = 1000
SAMPLE_INVALID_LIMIT = 50

INVALID_PHONE = "INVALID_PHONE"
NO_OPT_IN = "NO_OPT_IN"
SUPPRESSED = "SUPPRESSED"
DUPLICATE_IN_CAMPAIGN = "DUPLICATE_IN_CAMPAIGN"
TEMPLATE_NOT_FOUND = "TEMPLATE_NOT_FOUND"
TEMPLATE_NOT_APPROVED = "TEMPLATE_NOT_APPROVED"
PARAM_COUNT_MISMATCH = "PARAM_COUNT_MISMATCH"
PARAM_EMPTY = "PARAM_EMPTY"
HEADER_MEDIA_MISSING = "HEADER_MEDIA_MISSING"
FREQUENCY_CAP = "FREQUENCY_CAP"
TEMPLATE_CATEGORY_UNSUPPORTED = "TEMPLATE_CATEGORY_UNSUPPORTED"
PARAM_SANITIZED = "PARAM_SANITIZED"  # aviso: não bloqueia

# Categorias com preço configurado e envio suportado. AUTHENTICATION fica de fora: o .env não tem preço
# próprio e o botão de código (OTP) não é suportado pelo payload builder.
CAMPAIGN_CATEGORIES = frozenset({TemplateCategory.MARKETING, TemplateCategory.UTILITY})


def unsupported_category_message(template: Template) -> str:
    return (
        f"Templates da categoria {template.category.value} não são suportados em campanhas "
        "(sem preço configurado no .env)."
    )


_MEDIA_LABELS = {HeaderType.IMAGE: "imagem", HeaderType.VIDEO: "vídeo", HeaderType.DOCUMENT: "documento"}


def issue(code: str, message: str, *, warning: bool = False) -> dict[str, str]:
    return {"code": code, "message": message, "level": "warning" if warning else "error"}


def is_blocking(errors: Iterable[dict[str, Any]]) -> bool:
    return any(e.get("level", "error") == "error" for e in errors)


@dataclass
class UploadResult:
    total: int = 0
    valid: int = 0
    skipped: int = 0
    removed: int = 0  # linhas de uploads anteriores apagadas por replace
    recipients_version: int = 0
    by_reason: Counter[str] = field(default_factory=Counter)
    sample_invalid: list[dict[str, Any]] = field(default_factory=list)

    def add(self, row: int, phone: str, errors: list[dict[str, str]]) -> None:
        self.total += 1
        self.by_reason.update(e["code"] for e in errors)
        if is_blocking(errors):
            self.skipped += 1
            if len(self.sample_invalid) < SAMPLE_INVALID_LIMIT:
                self.sample_invalid.append({"row": row, "phone": phone, "errors": errors})
        else:
            self.valid += 1


@dataclass
class _Context:
    campaign: Campaign
    mapping: RecipientMappingIn
    settings: Settings
    by_variant: dict[str, Contact]
    templates_by_id: dict[int, Template]
    templates_by_key: dict[tuple[str, str], Template]
    suppressed: set[str]
    refused_consent: set[str]
    recent_marketing: set[int]


def _cell(row: CsvRow, column: str | None) -> str:
    return (row.values.get(column) or "").strip() if column else ""


# ---------------- pré-carregamentos em lote ----------------


async def _suppressed_variants(session: AsyncSession, digits: set[str]) -> set[str]:
    variants = sorted({v for d in digits for v in br_variants(d)})
    found: set[str] = set()
    for start in range(0, len(variants), _CHUNK):
        rows = await session.scalars(
            select(Suppression.phone_e164).where(Suppression.phone_e164.in_(variants[start : start + _CHUNK]))
        )
        for phone in rows:
            found |= br_variants(phone)
    return found


def frequency_cap_message(days: int) -> str:
    return f"O contato recebeu, ou pode ter recebido, marketing há menos de {days} dia(s)."


async def recently_marketed(
    session: AsyncSession, campaign_id: int, contacts: Iterable[Contact], cutoff: datetime
) -> set[int]:
    """Contatos com marketing enviado, ou possivelmente enviado ('unknown'), depois de `cutoff` em OUTRA
    campanha (ou marcado no contato)."""
    contacts = list(contacts)
    recent = {
        c.id for c in contacts if c.last_marketing_sent_at is not None and c.last_marketing_sent_at >= cutoff
    }
    ids = sorted({c.id for c in contacts})
    for start in range(0, len(ids), _CHUNK):
        rows = await session.scalars(
            select(CampaignRecipient.contact_id)
            .join(Template, Template.id == CampaignRecipient.template_id)
            .where(
                CampaignRecipient.contact_id.in_(ids[start : start + _CHUNK]),
                CampaignRecipient.campaign_id != campaign_id,
                maybe_sent_since(cutoff),
                Template.category == TemplateCategory.MARKETING,
            )
            .distinct()
        )
        recent |= {contact_id for contact_id in rows if contact_id is not None}
    return recent


# ---------------- validação de uma linha ----------------


def _resolve_template(row: CsvRow, ctx: _Context) -> tuple[Template | None, dict[str, str] | None]:
    spec = ctx.mapping.template
    if isinstance(spec, FixedTemplate):
        template = ctx.templates_by_id.get(spec.template_id)
        if template is None:
            return None, issue(TEMPLATE_NOT_FOUND, f"Template #{spec.template_id} não encontrado.")
        return template, None
    assert isinstance(spec, ColumnTemplate)
    name = _cell(row, spec.column)
    if not name:
        if spec.template_id is not None and spec.template_id in ctx.templates_by_id:
            return ctx.templates_by_id[spec.template_id], None
        return None, issue(TEMPLATE_NOT_FOUND, "Linha sem template e nenhum template padrão escolhido.")
    language = _cell(row, spec.language_column) or DEFAULT_LANGUAGE
    template = ctx.templates_by_key.get((name, language))
    if template is None:
        return None, issue(TEMPLATE_NOT_FOUND, f"Template '{name}' ({language}) não encontrado.")
    return template, None


def _raw_params(row: CsvRow, mapping: RecipientMappingIn, template: Template) -> tuple[Params, list[str]]:
    """Valores brutos (antes de sanitizar) e os rótulos de cada um, para as mensagens."""
    spec = mapping.params
    if template.parameter_format is ParameterFormat.NAMED:
        values: dict[str, str] = {}
        if isinstance(spec, NamedParams):
            values = {name: _cell(row, column) for name, column in spec.map.items()}
        values.update({k: v.strip() for k, v in mapping.fixed_params.items() if not k.isdigit()})
        return values, list(values)
    items: list[str] = []
    if isinstance(spec, PositionalParams):
        items = [_cell(row, column) for column in spec.columns]
    for key, value in mapping.fixed_params.items():
        if key.isdigit() and int(key) >= 1:
            index = int(key) - 1
            items += [""] * (index + 1 - len(items))
            items[index] = value.strip()
    # Colunas var1..varN servem a templates com quantidades diferentes (modo "column"): as sobras VAZIAS
    # depois da última variável do template são ignoradas; sobra preenchida é PARAM_COUNT_MISMATCH.
    while len(items) > template.body_param_count and not items[-1]:
        items.pop()
    return items, [str(i) for i in range(1, len(items) + 1)]


def _check_params(row: CsvRow, ctx: _Context, template: Template, errors: list[dict[str, str]]) -> Params:
    raw, labels = _raw_params(row, ctx.mapping, template)
    named = template.parameter_format is ParameterFormat.NAMED
    if named and isinstance(ctx.mapping.params, PositionalParams):
        errors.append(
            issue(PARAM_COUNT_MISMATCH, "Este template usa variáveis nomeadas: use params.mode = named.")
        )
    elif not named and isinstance(ctx.mapping.params, NamedParams):
        errors.append(
            issue(
                PARAM_COUNT_MISMATCH, "Este template usa variáveis posicionais: use params.mode = positional."
            )
        )
    elif named:
        assert isinstance(raw, dict)
        expected = list(template.body_param_names)
        missing = [n for n in expected if n not in raw]
        extra = [n for n in raw if n not in expected]
        if missing or extra:
            parts = [
                f"faltam {', '.join(missing)}" if missing else "",
                f"sobram {', '.join(extra)}" if extra else "",
            ]
            errors.append(
                issue(
                    PARAM_COUNT_MISMATCH,
                    f"Variáveis não batem com o template: {'; '.join(p for p in parts if p)}.",
                )
            )
    elif len(raw) != template.body_param_count:
        errors.append(
            issue(
                PARAM_COUNT_MISMATCH,
                f"O template espera {template.body_param_count} parâmetro(s), "
                f"mas o mapeamento tem {len(raw)}.",
            )
        )

    values = list(raw.values()) if isinstance(raw, dict) else list(raw)
    cleaned: list[str] = []
    sanitized_labels: list[str] = []
    for label, value in zip(labels, values, strict=True):
        clean, changed = sanitize_param(value)
        if not clean:
            errors.append(issue(PARAM_EMPTY, f"O parâmetro {{{{{label}}}}} está vazio."))
        elif changed:
            sanitized_labels.append(f"{{{{{label}}}}}")
        cleaned.append(clean)
    if sanitized_labels:
        errors.append(
            issue(
                PARAM_SANITIZED,
                "Quebras de linha, tabulações ou espaços repetidos removidos de "
                f"{', '.join(sanitized_labels)}.",
                warning=True,
            )
        )
    if isinstance(raw, dict):
        return dict(zip(labels, cleaned, strict=True))
    return cleaned


def _check_header(row: CsvRow, ctx: _Context, template: Template, errors: list[dict[str, str]]) -> str | None:
    """Valor do header: URL da mídia ou valor da variável do header de texto."""
    value = _cell(row, ctx.mapping.header_media_col) or (ctx.mapping.header_media_fixed or "").strip()
    if template.header_type in _MEDIA_LABELS:
        media = _MEDIA_LABELS[template.header_type]
        if not value:
            errors.append(
                issue(HEADER_MEDIA_MISSING, f"O template tem header de {media} e a linha não tem URL.")
            )
            return None
        if not value.startswith("https://") or len(value) <= len("https://"):
            errors.append(
                issue(HEADER_MEDIA_MISSING, f"A URL do header de {media} precisa ser https:// e completa.")
            )
            return None
        return value
    if template.header_type is HeaderType.TEXT and template.header_param_count:
        clean, changed = sanitize_param(value)
        if not clean:
            errors.append(
                issue(HEADER_MEDIA_MISSING, "O header deste template tem uma variável e precisa de um valor.")
            )
            return None
        if changed:
            errors.append(issue(PARAM_SANITIZED, "Valor do header ajustado (espaços/quebras).", warning=True))
        return clean
    return None  # template sem variável no header: valor ignorado (o mapping pode servir a vários templates)


def _refuses_consent(value: str) -> bool:
    """ "não" ou valor não reconhecido. Vazio não é recusa: é falta de informação."""
    try:
        return parse_opt_in(value) is False
    except ValueError:
        return True


def _refused_consent(
    table: CsvTable, mapping: RecipientMappingIn, phones: dict[int, str | InvalidPhone]
) -> set[str]:
    """Telefones com recusa em alguma linha: entre linhas repetidas, vale a mais restritiva."""
    return {
        digits
        for row in table.rows
        if isinstance(digits := phones[row.number], str) and _refuses_consent(_cell(row, mapping.opt_in_col))
    }


def _consent_error(row: CsvRow, contact: Contact | None, digits: str, ctx: _Context) -> dict[str, str] | None:
    """Precedência: opt-out; depois recusa no arquivo, mesmo com opt-in anterior; depois o cadastro."""
    if contact is not None and contact.opt_in_status is OptInStatus.OPTED_OUT:
        return issue(NO_OPT_IN, "O contato pediu para não receber mensagens (opt-out).")
    if digits in ctx.refused_consent:
        value = _cell(row, ctx.mapping.opt_in_col)
        try:
            if parse_opt_in(value) is False:
                return issue(NO_OPT_IN, "O arquivo informa que este contato não autorizou o envio.")
        except ValueError:
            return issue(NO_OPT_IN, f"opt-in inválido: {value!r}.")
        return issue(NO_OPT_IN, "Outra linha do arquivo recusa o opt-in deste contato.")
    if contact is None or contact.opt_in_status is not OptInStatus.OPTED_IN:
        return issue(NO_OPT_IN, "Sem opt-in registrado para este contato.")
    return None


def _validate_row(
    row: CsvRow, contact: Contact | None, digits: str | None, ctx: _Context, errors: list[dict[str, str]]
) -> tuple[Template | None, Params, str | None]:
    consent_error = _consent_error(row, contact, digits, ctx) if digits is not None else None
    if consent_error is not None:
        errors.append(consent_error)
    if digits is not None and digits in ctx.suppressed:
        errors.append(issue(SUPPRESSED, "O número está na lista de supressão."))

    template, template_error = _resolve_template(row, ctx)
    if template_error is not None:
        errors.append(template_error)
        return None, [], None
    assert template is not None
    problems = template_issues(template)
    if problems:
        errors.append(issue(TEMPLATE_NOT_APPROVED, " ".join(problems)))
    if template.category not in CAMPAIGN_CATEGORIES:
        errors.append(issue(TEMPLATE_CATEGORY_UNSUPPORTED, unsupported_category_message(template)))

    n_before = len(errors)
    params = _check_params(row, ctx, template, errors)
    header = _check_header(row, ctx, template, errors)
    # Rede de segurança: o que passou aqui também passa na validação do B05 (contrato com o payload).
    if not is_blocking(errors[n_before:]):
        leftover = validate_params(template, params, header)
        if leftover:
            errors.append(issue(PARAM_COUNT_MISMATCH, " ".join(leftover)))

    if (
        template.category is TemplateCategory.MARKETING
        and contact is not None
        and contact.id in ctx.recent_marketing
    ):
        errors.append(issue(FREQUENCY_CAP, frequency_cap_message(ctx.settings.marketing_frequency_cap_days)))
    return template, params, header


# ---------------- importação ----------------


async def import_recipients(
    session: AsyncSession,
    campaign: Campaign,
    table: CsvTable,
    mapping: RecipientMappingIn,
    *,
    settings: Settings,
    source: str,
    replace: bool = False,
) -> UploadResult:
    """Cria/atualiza os destinatários (draft/skipped) a partir do CSV já lido. Não faz commit.

    replace: o arquivo passa a ser a lista inteira da campanha. Sem ele, linhas de uploads anteriores que
    não estão neste arquivo continuam como estavam (e as draft seriam disparadas).
    """
    # Mesma trava do start: sem ela, um start concorrente teria as linhas da fila reescritas ou apagadas.
    await session.refresh(campaign, with_for_update=True)
    ensure_draft(campaign)
    now = datetime.now(UTC)
    phones: dict[int, str | InvalidPhone] = {}
    for row in table.rows:
        try:
            phones[row.number] = normalize_phone(row.values.get(mapping.phone_col)).digits
        except InvalidPhone as exc:
            phones[row.number] = exc
    valid_digits = {d for d in phones.values() if isinstance(d, str)}
    refused_consent = _refused_consent(table, mapping, phones)
    suppressed = await _suppressed_variants(session, valid_digits)

    # 1) Contatos pelo B06: normaliza e opt-out vence. Recusa e supressão bloqueiam a linha sem mexer no
    # consentimento: o CSV de campanha não revoga, não concede a quem está suprimido e não reativa ninguém.
    await import_contacts(
        session,
        table,
        ImportMapping(mapping.phone_col, mapping.name_col, mapping.opt_in_col, list(mapping.attribute_cols)),
        source=source,
        keep_consent_of=refused_consent | suppressed,
    )

    # 2) Pré-carregamentos em lote (poucas consultas, não uma por linha).
    by_variant = await preload_by_variants(session, valid_digits)
    templates = list(await session.scalars(select(Template).where(Template.provider == campaign.wa_provider)))
    cutoff = now - timedelta(days=settings.marketing_frequency_cap_days)
    ctx = _Context(
        campaign=campaign,
        mapping=mapping,
        settings=settings,
        by_variant=by_variant,
        templates_by_id={t.id: t for t in templates},
        templates_by_key={(t.name, t.language): t for t in templates},
        suppressed=suppressed,
        refused_consent=refused_consent,
        recent_marketing=(
            await recently_marketed(session, campaign.id, set(by_variant.values()), cutoff)
            if settings.marketing_frequency_cap_days > 0
            else set()
        ),
    )
    existing = list(
        await session.scalars(select(CampaignRecipient).where(CampaignRecipient.campaign_id == campaign.id))
    )
    previous_list = _effective_list(existing, campaign.template_fingerprints)
    by_contact = {r.contact_id: r for r in existing if r.contact_id is not None}
    by_raw = {r.raw_phone: r for r in existing if r.contact_id is None and r.raw_phone is not None}

    # 3) Linha a linha.
    result = UploadResult()
    seen_contacts: set[int] = set()
    seen_raw: set[str] = set()
    touched: dict[int, CampaignRecipient] = {}  # linhas (re)validadas neste upload
    for row in table.rows:
        raw_phone = _cell(row, mapping.phone_col)
        errors: list[dict[str, str]] = []
        normalized = phones[row.number]
        digits = normalized if isinstance(normalized, str) else None
        if isinstance(normalized, InvalidPhone):
            errors.append(issue(INVALID_PHONE, f"Telefone inválido: {normalized}."))
        contact = by_variant.get(digits) if digits else None

        key = raw_phone or f"(vazio, linha {row.number})"
        duplicate = contact.id in seen_contacts if contact is not None else key in seen_raw
        if duplicate:
            # Linha de relatório (sem contato: o UNIQUE campanha+contato pertence à 1ª linha), para aparecer
            # no export. Chave = telefone como veio; repetido literalmente, ganha o número da linha.
            if key in seen_raw:
                key = f"{key} (linha {row.number})"
            seen_raw.add(key)
            message = "Este contato já aparece numa linha anterior do arquivo; vale a primeira."
            errors = [issue(DUPLICATE_IN_CAMPAIGN, message)]
            template, header, contact = None, None, None
            params: Params = []
        else:
            if contact is not None:
                seen_contacts.add(contact.id)
            else:
                seen_raw.add(key)
            template, params, header = _validate_row(row, contact, digits, ctx, errors)

        status = RecipientStatus.SKIPPED if is_blocking(errors) else RecipientStatus.DRAFT
        recipient = by_contact.get(contact.id) if contact is not None else by_raw.get(key)
        if recipient is None:
            recipient = CampaignRecipient(campaign_id=campaign.id, contact_id=contact.id if contact else None)
            session.add(recipient)
            if contact is not None:
                by_contact[contact.id] = recipient
            else:
                by_raw[key] = recipient
        recipient.template_id = template.id if template is not None else None
        recipient.params = params
        recipient.header_media_url = header
        recipient.status = status
        recipient.validation_errors = errors
        recipient.row_number = row.number
        recipient.raw_phone = key if contact is None else raw_phone
        touched[id(recipient)] = recipient
        result.add(row.number, raw_phone, errors)

    if replace:
        stale = [r for r in existing if id(r) not in touched]
        for recipient in stale:
            await session.delete(recipient)
        result.removed = len(stale)
        existing = [r for r in existing if id(r) in touched]

    campaign.template_fingerprints = _merge_fingerprints(campaign, existing, touched, ctx.templates_by_id)
    final = {id(r): r for r in [*existing, *touched.values()]}.values()
    # Na mesma transação e sob a trava do início da função: lista e versão só mudam juntas.
    if _effective_list(final, campaign.template_fingerprints) != previous_list:
        campaign.recipients_version += 1
    result.recipients_version = campaign.recipients_version
    await session.flush()
    return result


def _effective_list(recipients: Iterable[CampaignRecipient], fingerprints: dict[str, str]) -> list[str]:
    """O que seria enviado, sem depender da ordem: quem recebe, qual template e com quais valores.

    Linhas ignoradas ficam de fora porque não saem. O fingerprint entra porque o mesmo template, com outro
    conteúdo, é outra mensagem.
    """
    return sorted(
        json.dumps(
            [
                r.contact_id or r.raw_phone,
                r.template_id,
                fingerprints.get(str(r.template_id)),
                r.params,
                r.header_media_url,
            ],
            sort_keys=True,
        )
        for r in recipients
        if r.status is RecipientStatus.DRAFT
    )


def _merge_fingerprints(
    campaign: Campaign,
    existing: list[CampaignRecipient],
    touched: dict[int, CampaignRecipient],
    templates_by_id: dict[int, Template],
) -> dict[str, str]:
    """{template_id: fingerprint}: versão contra a qual TODAS as linhas draft do template foram validadas.

    Linha draft de um upload anterior que este arquivo não revalidou só continua válida se o template não
    mudou desde então. Se mudou, o upload inteiro é recusado (template_changed): misturar linhas validadas
    contra versões diferentes deixaria o fingerprint sem significado. Reenvie o arquivo com todas as linhas.
    """
    previous = campaign.template_fingerprints or {}
    untouched = {
        r.template_id
        for r in existing
        if id(r) not in touched and r.status is RecipientStatus.DRAFT and r.template_id is not None
    }
    revalidated = {
        r.template_id
        for r in touched.values()
        if r.status is RecipientStatus.DRAFT and r.template_id is not None
    }
    merged: dict[str, str] = {}
    changed: list[str] = []
    for template_id in sorted(untouched | revalidated):
        template = templates_by_id.get(template_id)
        current = template_fingerprint(template) if template is not None else None
        if template_id in untouched and (current is None or previous.get(str(template_id)) != current):
            changed.append(f"{template.name} ({template.language})" if template else f"#{template_id}")
        elif current is not None:
            merged[str(template_id)] = current
    if changed:
        raise AppError(
            "template_changed",
            "O template mudou desde o upload anterior: " + ", ".join(changed) + ". Envie o arquivo com todas "
            "as linhas desse template para revalidá-las contra a versão atual (nada foi gravado).",
            status_code=409,
            details={"templates": changed},
        )
    return merged
