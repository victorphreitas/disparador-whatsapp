"""Templates: listagem, detalhe, sincronização com o provedor (analyst+) e preview."""

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import AnalystUser, CurrentUser, SessionDep
from app.core.errors import AppError
from app.models import Template
from app.models.enums import Provider, TemplateCategory, TemplateStatus
from app.providers.factory import ProviderDep
from app.providers.types import ProviderRequestError
from app.schemas.templates import (
    PreviewIn,
    PreviewOut,
    PreviewResponse,
    TemplateDetailOut,
    TemplateOut,
    TemplateSyncOut,
)
from app.services.audit import log_action
from app.services.templates import render_preview, sync_templates, template_issues, validate_params

router = APIRouter(prefix="/templates", tags=["templates"])


async def _get_or_404(session: SessionDep, template_id: int) -> Template:
    template = await session.get(Template, template_id)
    if template is None:
        raise AppError("template_not_found", "Template não encontrado.", status_code=404)
    return template


@router.get("", response_model=list[TemplateOut])
async def list_templates(
    _user: CurrentUser,
    session: SessionDep,
    status: TemplateStatus | None = None,
    category: TemplateCategory | None = None,
    provider: Provider | None = None,
) -> list[TemplateOut]:
    query = select(Template).order_by(Template.provider, Template.name, Template.language)
    if status is not None:
        query = query.where(Template.status == status)
    if category is not None:
        query = query.where(Template.category == category)
    if provider is not None:
        query = query.where(Template.provider == provider)
    return [TemplateOut.model_validate(t) for t in await session.scalars(query)]


@router.get("/{template_id}", response_model=TemplateDetailOut)
async def get_template(template_id: int, _user: CurrentUser, session: SessionDep) -> TemplateDetailOut:
    template = await _get_or_404(session, template_id)
    base = TemplateOut.model_validate(template).model_dump()
    return TemplateDetailOut(
        **base,
        components=template.components,
        provider_template_id=template.provider_template_id,
        issues=template_issues(template),
    )


@router.post("/sync", response_model=TemplateSyncOut)
async def sync(user: AnalystUser, session: SessionDep, provider: ProviderDep) -> TemplateSyncOut:
    """Tudo ou nada: upserts, marcação UNKNOWN e auditoria entram na mesma transação."""
    try:
        result = await sync_templates(session, provider)
        await log_action(
            session,
            user,
            "templates.sync",
            "template",
            None,
            {
                "provider": result.provider,
                "created": result.created,
                "updated": result.updated,
                "missing": result.missing,
            },
        )
        await session.commit()
    except ProviderRequestError as exc:
        await session.rollback()
        raise AppError(
            "provider_error",
            "Não foi possível consultar os templates no provedor. Tente de novo em instantes.",
            status_code=502,
            details=exc.error.model_dump(mode="json", exclude={"message"}),
        ) from exc
    except Exception:
        await session.rollback()
        raise
    return TemplateSyncOut(
        provider=result.provider, created=result.created, updated=result.updated, missing=result.missing
    )


@router.post("/{template_id}/preview", response_model=PreviewResponse)
async def preview(
    template_id: int, body: PreviewIn, _user: CurrentUser, session: SessionDep
) -> PreviewResponse:
    template = await _get_or_404(session, template_id)
    errors = validate_params(template, body.params, body.header_value)
    issues = template_issues(template)
    return PreviewResponse(
        preview=PreviewOut.model_validate(render_preview(template, body.params, body.header_value)),
        errors=errors,
        issues=issues,
        valid=not errors and not issues,
    )
