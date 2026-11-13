"""Campanhas: CRUD em rascunho, destinatários (CSV), preview, estimativa e transições de estado."""

import json
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, File, Form, Header, Query, Response, UploadFile, status
from pydantic import AfterValidator, ValidationError
from sqlalchemy import ColumnElement, func, or_, select

from app.api.deps import AdminUser, AnalystUser, CurrentUser, SessionDep, SettingsDep
from app.core.errors import AppError
from app.models import AuditLog, Campaign, CampaignRecipient, Contact, Template, User
from app.models.enums import CampaignStatus, RecipientStatus
from app.schemas.campaigns import (
    CampaignCreate,
    CampaignOut,
    CampaignPage,
    CampaignPatch,
    CampaignPreviewOut,
    DeadlineIn,
    EstimateOut,
    FailureGroupOut,
    FixedTemplate,
    PauseIn,
    RateChangeIn,
    RecipientContact,
    RecipientMappingIn,
    RecipientOut,
    RecipientPage,
    StartIn,
    UploadOut,
)
from app.schemas.funnel import FunnelOut
from app.services import campaigns as campaign_service
from app.services.audit import log_action
from app.services.campaign_recipients import (
    CAMPAIGN_CATEGORIES,
    import_recipients,
    unsupported_category_message,
)
from app.services.campaign_state import transition
from app.services.campaigns import CreationOutcome
from app.services.csv_export import render_csv
from app.services.csv_import import MAX_BYTES, CsvError, read_csv
from app.services.error_texts import error_text
from app.services.funnel import compute_funnel
from app.services.phone import mask_phone
from app.services.templates import render_preview

router = APIRouter(prefix="/campaigns", tags=["campaigns"])

PageQuery = Annotated[int, Query(ge=1)]
PageSizeQuery = Annotated[int, Query(ge=1, le=100)]


def _not_nil_uuid(key: UUID) -> UUID:
    # Todos os clientes sem gerador colidiriam na mesma chave: zero não identifica uma intenção.
    if key.int == 0:
        raise ValueError("a chave de idempotência não pode ser o UUID nulo")
    return key


IdempotencyKey = Annotated[
    UUID,
    AfterValidator(_not_nil_uuid),
    Header(
        alias="Idempotency-Key",
        description="UUID gerado pelo cliente antes do primeiro envio; repetir a criação repete a chave",
    ),
]

_RECIPIENT_STATUS_PT: dict[RecipientStatus, str] = {
    RecipientStatus.DRAFT: "válido",
    RecipientStatus.SKIPPED: "ignorado",
    RecipientStatus.QUEUED: "na fila",
    RecipientStatus.SENDING: "enviando",
    RecipientStatus.SENT: "enviada",
    RecipientStatus.DELIVERED: "entregue",
    RecipientStatus.READ: "lida",
    RecipientStatus.FAILED: "falhou",
    RecipientStatus.DEFERRED: "adiada",
    RecipientStatus.SUPPRESSED: "suprimido",
    RecipientStatus.CANCELLED: "cancelada",
    RecipientStatus.UNKNOWN: "resultado desconhecido",
    RecipientStatus.EXPIRED: "prazo encerrado",
}


async def _get_campaign(session: SessionDep, campaign_id: int) -> Campaign:
    campaign = await session.get(Campaign, campaign_id)
    if campaign is None:
        raise AppError("campaign_not_found", "Campanha não encontrada.", status_code=404)
    return campaign


async def _approval(session: SessionDep, campaign: Campaign) -> dict[str, Any]:
    """Quem aprovou e quando: o start é a primeira transição a partir de draft (audit_logs)."""
    if campaign.approved_by is None:
        return {}
    approver = await session.get(User, campaign.approved_by)
    approved_at = await session.scalar(
        select(AuditLog.created_at)
        .where(
            AuditLog.entity == "campaign",
            AuditLog.entity_id == str(campaign.id),
            AuditLog.action == "campaign.transition",
            AuditLog.data["from"].astext == CampaignStatus.DRAFT.value,
        )
        .order_by(AuditLog.id)
        .limit(1)
    )
    return {"approved_by_name": approver.name if approver else None, "approved_at": approved_at}


async def _campaign_out(session: SessionDep, campaign: Campaign) -> CampaignOut:
    counts = await campaign_service.recipient_counts(session, [campaign.id])
    return CampaignOut.model_validate(campaign).model_copy(
        update={"counts": counts[campaign.id], **await _approval(session, campaign)}
    )


def _recipient_out(recipient: CampaignRecipient, contact: Contact | None) -> RecipientOut:
    update: dict[str, Any] = {"contact": RecipientContact.model_validate(contact) if contact else None}
    if recipient.last_error_code is not None or recipient.last_error_title:
        text = error_text(recipient.last_error_code, recipient.last_error_title)
        update |= {"error_title_pt": text.title, "error_action_pt": text.action}
    return RecipientOut.model_validate(recipient).model_copy(update=update)


def _csv_response(content: str, filename: str) -> Response:
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _jsonable(data: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(json.dumps(data, default=str))
    return result


# ---------------- campanha ----------------


@router.post(
    "",
    response_model=CampaignOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_200_OK: {"model": CampaignOut, "description": "Repetição: a campanha no estado atual"}
    },
)
async def create_campaign(
    body: CampaignCreate,
    idempotency_key: IdempotencyKey,
    user: AnalystUser,
    session: SessionDep,
    settings: SettingsDep,
    response: Response,
) -> CampaignOut:
    campaign, outcome = await campaign_service.create_idempotent(
        session, body, user=user, settings=settings, key=idempotency_key
    )
    # O conflito também é registrado: a recusa vem depois do commit para a auditoria sobreviver.
    await session.commit()
    if outcome is CreationOutcome.CONFLICT:
        raise AppError(
            "idempotency_key_conflict",
            "Esta criação já foi registrada com outros dados. Nenhuma campanha nova foi criada.",
            status_code=409,
            details={"campaign_id": campaign.id},
        )
    if outcome is CreationOutcome.REPLAYED:
        response.status_code = status.HTTP_200_OK
    await session.refresh(campaign)
    return await _campaign_out(session, campaign)


@router.get("", response_model=CampaignPage)
async def list_campaigns(
    _user: CurrentUser,
    session: SessionDep,
    status_filter: Annotated[CampaignStatus | None, Query(alias="status")] = None,
    page: PageQuery = 1,
    page_size: PageSizeQuery = 50,
) -> CampaignPage:
    filters = [Campaign.status == status_filter] if status_filter is not None else []
    total = await session.scalar(select(func.count()).select_from(Campaign).where(*filters)) or 0
    campaigns = list(
        await session.scalars(
            select(Campaign)
            .where(*filters)
            .order_by(Campaign.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    counts = await campaign_service.recipient_counts(session, [c.id for c in campaigns])
    items = [CampaignOut.model_validate(c).model_copy(update={"counts": counts[c.id]}) for c in campaigns]
    return CampaignPage(items=items, total=total, page=page, page_size=page_size)


@router.get("/{campaign_id}", response_model=CampaignOut)
async def get_campaign(campaign_id: int, _user: CurrentUser, session: SessionDep) -> CampaignOut:
    return await _campaign_out(session, await _get_campaign(session, campaign_id))


@router.patch("/{campaign_id}", response_model=CampaignOut)
async def patch_campaign(
    campaign_id: int, body: CampaignPatch, user: AnalystUser, session: SessionDep, settings: SettingsDep
) -> CampaignOut:
    if "rate_per_second" in body.model_fields_set:
        campaign_service.check_rate_for_number(settings, body.rate_per_second)
    campaign = await _get_campaign(session, campaign_id)
    changes = await campaign_service.update_draft(
        session,
        campaign,
        body.model_dump(exclude_unset=True, exclude={"expected_config_version"}),
        expected_config_version=body.expected_config_version,
    )
    if changes:
        data = _jsonable({**changes, "config_version": campaign.config_version})
        await log_action(session, user, "campaign.update", "campaign", campaign.id, data)
    await session.commit()
    await session.refresh(campaign)
    return await _campaign_out(session, campaign)


# ---------------- destinatários ----------------


@router.post("/{campaign_id}/recipients", response_model=UploadOut)
async def upload_recipients(
    campaign_id: int,
    user: AnalystUser,
    session: SessionDep,
    settings: SettingsDep,
    file: Annotated[UploadFile, File(description="CSV do Apêndice 13.3 (, ; ou TAB; UTF-8 ou Latin-1)")],
    mapping: Annotated[str, Form(description="JSON do mapeamento de colunas (ver README)")],
    replace: Annotated[
        bool, Form(description="true = o arquivo substitui a lista; linhas ausentes dele são apagadas")
    ] = False,
) -> UploadOut:
    campaign = await _get_campaign(session, campaign_id)
    campaign_service.ensure_draft(campaign)
    try:
        mapping_in = RecipientMappingIn.model_validate(json.loads(mapping))
    except (json.JSONDecodeError, ValidationError) as exc:
        details = exc.errors(include_input=False) if isinstance(exc, ValidationError) else None
        raise AppError(
            "invalid_mapping",
            "O mapeamento de colunas não é válido.",
            status_code=422,
            details=_jsonable({"errors": details}) if details else None,
        ) from exc

    if isinstance(mapping_in.template, FixedTemplate):
        template = await session.get(Template, mapping_in.template.template_id)
        if template is None or template.provider != campaign.wa_provider:
            raise AppError(
                "template_not_found",
                "Template não encontrado para o provedor desta campanha.",
                status_code=422,
            )
        if template.category not in CAMPAIGN_CATEGORIES:
            raise AppError(
                "template_category_unsupported", unsupported_category_message(template), status_code=422
            )

    data = await file.read(MAX_BYTES + 1)
    try:
        table = read_csv(data)
    except CsvError as exc:
        raise AppError("invalid_csv", str(exc), status_code=422) from exc
    missing = [col for col in mapping_in.columns() if col not in table.headers]
    if missing:
        raise AppError(
            "unknown_columns",
            f"Coluna(s) não encontrada(s) no arquivo: {', '.join(missing)}.",
            status_code=422,
            details={"columns_in_file": table.headers},
        )

    try:
        result = await import_recipients(
            session,
            campaign,
            table,
            mapping_in,
            settings=settings,
            source=f"campaign:{campaign.id}:{(file.filename or 'csv')[:80]}",
            replace=replace,
        )
        await log_action(
            session,
            user,
            "campaign.recipients_upload",
            "campaign",
            campaign.id,
            {
                "file": file.filename,
                "total": result.total,
                "valid": result.valid,
                "skipped": result.skipped,
                "removed": result.removed,
                "recipients_version": result.recipients_version,
                "by_reason": dict(result.by_reason),
            },
        )
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return UploadOut.model_validate(
        {
            "total": result.total,
            "valid": result.valid,
            "skipped": result.skipped,
            "removed": result.removed,
            "recipients_version": result.recipients_version,
            "by_reason": dict(result.by_reason),
            "sample_invalid": result.sample_invalid,
        }
    )


def _recipient_filters(
    campaign_id: int, status_filter: RecipientStatus | None, q: str | None
) -> list[ColumnElement[bool]]:
    filters: list[ColumnElement[bool]] = [CampaignRecipient.campaign_id == campaign_id]
    if status_filter is not None:
        filters.append(CampaignRecipient.status == status_filter)
    if q and q.strip():
        term = q.strip()
        digits = "".join(ch for ch in term if ch.isdigit())
        conditions: list[ColumnElement[bool]] = [
            Contact.name.ilike(f"%{term}%"),
            CampaignRecipient.raw_phone.contains(term),  # telefone como veio (linhas sem contato)
        ]
        if digits:
            conditions.append(Contact.phone_e164.contains(digits))
        filters.append(or_(*conditions))
    return filters


@router.get("/{campaign_id}/recipients", response_model=RecipientPage)
async def list_recipients(
    campaign_id: int,
    _user: CurrentUser,
    session: SessionDep,
    status_filter: Annotated[RecipientStatus | None, Query(alias="status")] = None,
    q: str | None = None,
    page: PageQuery = 1,
    page_size: PageSizeQuery = 50,
) -> RecipientPage:
    await _get_campaign(session, campaign_id)
    filters = _recipient_filters(campaign_id, status_filter, q)
    base = select(CampaignRecipient, Contact).outerjoin(Contact, Contact.id == CampaignRecipient.contact_id)
    total = (
        await session.scalar(
            select(func.count())
            .select_from(CampaignRecipient)
            .outerjoin(Contact, Contact.id == CampaignRecipient.contact_id)
            .where(*filters)
        )
        or 0
    )
    rows = await session.execute(
        base.where(*filters).order_by(CampaignRecipient.id).offset((page - 1) * page_size).limit(page_size)
    )
    items = [_recipient_out(recipient, contact) for recipient, contact in rows.all()]
    return RecipientPage(items=items, total=total, page=page, page_size=page_size)


@router.get("/{campaign_id}/recipients/export.csv")
async def export_invalid(campaign_id: int, _user: CurrentUser, session: SessionDep) -> Response:
    """Linhas puladas com o motivo — CSV ; em UTF-8 com BOM (abre direto no Excel BR)."""
    await _get_campaign(session, campaign_id)
    rows = await session.execute(
        select(CampaignRecipient, Contact)
        .outerjoin(Contact, Contact.id == CampaignRecipient.contact_id)
        .where(
            CampaignRecipient.campaign_id == campaign_id,
            CampaignRecipient.status == RecipientStatus.SKIPPED,
        )
        .order_by(CampaignRecipient.row_number, CampaignRecipient.id)
    )
    lines: list[list[Any]] = []
    for recipient, person in rows.all():
        errors = [e for e in recipient.validation_errors if e.get("level", "error") == "error"]
        lines.append(
            [
                recipient.row_number or "",
                recipient.raw_phone or (person.phone_e164 if person else ""),
                (person.name if person else "") or "",
                ",".join(e["code"] for e in errors),
                " | ".join(e["message"] for e in errors),
            ]
        )
    return _csv_response(
        render_csv(["linha", "telefone", "nome", "codigos", "motivos"], lines),
        f"campanha_{campaign_id}_invalidos.csv",
    )


@router.get("/{campaign_id}/recipients/report.csv")
async def export_recipients(
    campaign_id: int,
    _user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    status_filter: Annotated[RecipientStatus | None, Query(alias="status")] = None,
    q: str | None = None,
) -> Response:
    """Todos os destinatários (ou o filtro da tela), com telefone mascarado e horários no fuso local."""
    await _get_campaign(session, campaign_id)
    rows = await session.execute(
        select(CampaignRecipient, Contact)
        .outerjoin(Contact, Contact.id == CampaignRecipient.contact_id)
        .where(*_recipient_filters(campaign_id, status_filter, q))
        .order_by(CampaignRecipient.id)
    )

    def local_time(value: datetime | None) -> str:
        return value.astimezone(settings.tz).strftime("%d/%m/%Y %H:%M:%S") if value else ""

    lines: list[list[Any]] = []
    for recipient, person in rows.all():
        failed = recipient.last_error_code is not None or recipient.last_error_title
        lines.append(
            [
                recipient.row_number or "",
                mask_phone(person.phone_e164 if person else recipient.raw_phone),
                (person.name if person else "") or "",
                _RECIPIENT_STATUS_PT[recipient.status],
                recipient.attempts,
                recipient.last_error_code or "",
                error_text(recipient.last_error_code, recipient.last_error_title).title if failed else "",
                local_time(recipient.sent_at),
                local_time(recipient.delivered_at),
                local_time(recipient.read_at),
                local_time(recipient.failed_at),
            ]
        )
    header = [
        "linha",
        "telefone",
        "nome",
        "status",
        "tentativas",
        "codigo_erro",
        "erro",
        "enviada_em",
        "entregue_em",
        "lida_em",
        "falhou_em",
    ]
    return _csv_response(render_csv(header, lines), f"campanha_{campaign_id}_destinatarios.csv")


@router.get("/{campaign_id}/failures", response_model=list[FailureGroupOut])
async def list_failures(campaign_id: int, _user: CurrentUser, session: SessionDep) -> list[FailureGroupOut]:
    """Falhas agrupadas por código, da mais frequente para a menos frequente."""
    await _get_campaign(session, campaign_id)
    rows = await session.execute(
        select(
            CampaignRecipient.last_error_code,
            func.min(CampaignRecipient.last_error_title),
            func.count(),
        )
        .where(
            CampaignRecipient.campaign_id == campaign_id,
            CampaignRecipient.status == RecipientStatus.FAILED,
        )
        .group_by(CampaignRecipient.last_error_code)
        .order_by(func.count().desc(), CampaignRecipient.last_error_code)
    )
    groups = []
    for code, title, count in rows.all():
        text = error_text(code, title)
        groups.append(
            FailureGroupOut(
                code=code,
                title_pt=text.title,
                kind=text.kind.value,
                count=count,
                recommended_action_pt=text.action,
            )
        )
    return groups


@router.get("/{campaign_id}/funnel", response_model=FunnelOut)
async def campaign_funnel(
    campaign_id: int, _user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> FunnelOut:
    """Funil real (M3): denominadores explícitos; inferidas, fracas e vendas manuais fora das taxas."""
    campaign = await _get_campaign(session, campaign_id)
    return await compute_funnel(session, campaign, settings, now=datetime.now(UTC))


@router.get("/{campaign_id}/preview", response_model=CampaignPreviewOut)
async def preview_recipient(
    campaign_id: int,
    _user: CurrentUser,
    session: SessionDep,
    recipient_id: int | None = None,
    index: Annotated[
        int | None, Query(ge=0, description="n-ésimo destinatário válido (0 = primeiro)")
    ] = None,
) -> CampaignPreviewOut:
    await _get_campaign(session, campaign_id)
    query = select(CampaignRecipient).where(CampaignRecipient.campaign_id == campaign_id)
    if recipient_id is not None:
        query = query.where(CampaignRecipient.id == recipient_id)
    else:
        query = (
            query.where(CampaignRecipient.status != RecipientStatus.SKIPPED)
            .order_by(CampaignRecipient.id)
            .offset(index or 0)
            .limit(1)
        )
    recipient = (await session.scalars(query)).first()
    if recipient is None:
        raise AppError("recipient_not_found", "Destinatário não encontrado.", status_code=404)
    if recipient.template_id is None or recipient.contact_id is None:
        raise AppError(
            "preview_unavailable",
            "Esta linha não tem contato ou template válido; veja os motivos em validation_errors.",
            status_code=422,
            details={"validation_errors": recipient.validation_errors},
        )
    template = await session.get(Template, recipient.template_id)
    contact = await session.get(Contact, recipient.contact_id)
    assert template is not None and contact is not None
    return CampaignPreviewOut.model_validate(
        {
            "recipient_id": recipient.id,
            "status": recipient.status,
            "template_id": template.id,
            "template_name": template.name,
            "language": template.language,
            "preview": render_preview(template, recipient.params, recipient.header_media_url),
            "contact": RecipientContact.model_validate(contact),
            "validation_errors": recipient.validation_errors,
        }
    )


@router.get("/{campaign_id}/estimate", response_model=EstimateOut)
async def estimate_campaign(
    campaign_id: int, _user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> EstimateOut:
    campaign = await _get_campaign(session, campaign_id)
    return EstimateOut.model_validate(await campaign_service.estimate(session, campaign, settings))


# ---------------- transições ----------------


@router.post("/{campaign_id}/start", response_model=CampaignOut)
async def start_campaign(
    campaign_id: int,
    user: AnalystUser,
    session: SessionDep,
    settings: SettingsDep,
    body: StartIn,
) -> CampaignOut:
    campaign = await _get_campaign(session, campaign_id)
    await campaign_service.start(
        session,
        campaign,
        user=user,
        settings=settings,
        expected_recipients_version=body.expected_recipients_version,
        expected_config_version=body.expected_config_version,
        scheduled_at=body.scheduled_at,
    )
    await session.commit()
    await session.refresh(campaign)
    return await _campaign_out(session, campaign)


@router.post("/{campaign_id}/pause", response_model=CampaignOut)
async def pause_campaign(
    campaign_id: int, user: AnalystUser, session: SessionDep, body: PauseIn | None = None
) -> CampaignOut:
    campaign = await _get_campaign(session, campaign_id)
    await transition(
        session, campaign, CampaignStatus.PAUSED, user=user, reason=body.reason if body else None
    )
    await session.commit()
    await session.refresh(campaign)
    return await _campaign_out(session, campaign)


@router.post("/{campaign_id}/resume", response_model=CampaignOut)
async def resume_campaign(campaign_id: int, user: AnalystUser, session: SessionDep) -> CampaignOut:
    campaign = await _get_campaign(session, campaign_id)
    if campaign.status is not CampaignStatus.PAUSED:
        raise AppError("campaign_not_paused", "Só é possível retomar uma campanha pausada.", status_code=409)
    await transition(session, campaign, CampaignStatus.RUNNING, user=user)
    await session.commit()
    await session.refresh(campaign)
    return await _campaign_out(session, campaign)


@router.post("/{campaign_id}/rate", response_model=CampaignOut)
async def change_campaign_rate(
    campaign_id: int, body: RateChangeIn, user: AdminUser, session: SessionDep, settings: SettingsDep
) -> CampaignOut:
    """Ajusta só o ritmo de uma campanha agendada, em andamento ou pausada, até o teto aprovado no início.

    Vale sem reiniciar o worker (ele relê o ritmo a cada linha). Público, template e orçamento não mudam.
    """
    campaign = await _get_campaign(session, campaign_id)
    await campaign_service.change_rate(
        session, campaign, user=user, settings=settings, rate=body.rate_per_second, reason=body.reason
    )
    await session.commit()
    await session.refresh(campaign)
    return await _campaign_out(session, campaign)


@router.post("/{campaign_id}/deadline", response_model=CampaignOut)
async def change_campaign_deadline(
    campaign_id: int, body: DeadlineIn, user: AdminUser, session: SessionDep
) -> CampaignOut:
    """Define ou antecipa o prazo final de envio. Depois dele nada sai e a fila vira 'expired'."""
    campaign = await _get_campaign(session, campaign_id)
    await campaign_service.change_deadline(
        session, campaign, user=user, deadline=body.send_deadline, reason=body.reason
    )
    await session.commit()
    await session.refresh(campaign)
    return await _campaign_out(session, campaign)


@router.post("/{campaign_id}/cancel", response_model=CampaignOut)
async def cancel_campaign(campaign_id: int, user: AnalystUser, session: SessionDep) -> CampaignOut:
    campaign = await _get_campaign(session, campaign_id)
    await campaign_service.cancel(session, campaign, user=user)
    await session.commit()
    await session.refresh(campaign)
    return await _campaign_out(session, campaign)
