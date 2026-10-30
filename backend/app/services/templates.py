"""Templates: análise dos componentes, sincronização com o provedor, preview e validação de parâmetros.

Um template é um contrato: número e formato de parâmetros fixos. Validar contra o contrato antes de
enfileirar evita os erros 132000/132012 em massa.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models import Template
from app.models.enums import HeaderType, ParameterFormat, Provider, TemplateStatus
from app.providers.payload import MAX_PARAM_LENGTH, sanitize_param
from app.providers.types import ProviderTemplate

logger = get_logger(__name__)

# {{1}}, {{ 2 }}, {{nome}}, {{nome_cliente}}
PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")

_MEDIA_HEADERS = {HeaderType.IMAGE, HeaderType.VIDEO, HeaderType.DOCUMENT}
# Lista positiva: só o que o payload builder do B04 representa. O resto não é enviável.
_SUPPORTED_COMPONENTS = {"HEADER", "BODY", "FOOTER", "BUTTONS"}
# QUICK_REPLY recebe payload; PHONE_NUMBER e URL fixa não recebem parâmetro nenhum.
_SUPPORTED_BUTTONS = {"QUICK_REPLY", "PHONE_NUMBER", "URL"}

Params = list[str] | dict[str, str]


class TemplateSource(Protocol):
    """O que a sincronização precisa de um provedor (qualquer WhatsAppProvider serve)."""

    name: str

    async def list_templates(self) -> list[ProviderTemplate]: ...


# ---------------- análise dos componentes ----------------


@dataclass
class ParsedTemplate:
    header_type: HeaderType = HeaderType.NONE
    header_text: str | None = None
    header_param_count: int = 0
    body_text: str | None = None
    body_param_count: int = 0
    body_param_names: list[str] = field(default_factory=list)
    footer_text: str | None = None
    buttons: list[dict[str, Any]] = field(default_factory=list)
    # Recursos que o sistema não consegue enviar (o template fica visível, mas não é enviável).
    unsupported: list[str] = field(default_factory=list)


def _placeholders(text: str | None) -> list[str]:
    """Nomes/números das variáveis, na ordem da primeira aparição, sem repetição."""
    seen: list[str] = []
    for match in PLACEHOLDER.finditer(text or ""):
        if match.group(1) not in seen:
            seen.append(match.group(1))
    return seen


def _positional_count(names: list[str]) -> int:
    """{{1}}..{{n}}: a contagem é o maior índice (a Meta exige a sequência completa)."""
    numbers = [int(name) for name in names if name.isdigit()]
    return max(numbers, default=0)


def parse_components(components: list[dict[str, Any]]) -> ParsedTemplate:
    """Lê os componentes no formato da Graph API (HEADER, BODY, FOOTER, BUTTONS). Suporta {{1}} e {{nome}}."""
    parsed = ParsedTemplate()
    for component in components:
        kind = str(component.get("type", "")).upper()
        if kind == "HEADER":
            fmt = str(component.get("format", "TEXT")).upper()
            if fmt == "TEXT":
                parsed.header_type = HeaderType.TEXT
                parsed.header_text = component.get("text")
                parsed.header_param_count = len(_placeholders(parsed.header_text))
            elif fmt in HeaderType.__members__ and HeaderType(fmt) in _MEDIA_HEADERS:
                parsed.header_type = HeaderType(fmt)
                parsed.header_param_count = 1
            else:
                parsed.unsupported.append(f"header do tipo {fmt}")
        elif kind == "BODY":
            parsed.body_text = component.get("text")
            names = _placeholders(parsed.body_text)
            if names and all(name.isdigit() for name in names):
                parsed.body_param_count = _positional_count(names)
            else:
                parsed.body_param_names = names
                parsed.body_param_count = len(names)
        elif kind == "FOOTER":
            parsed.footer_text = component.get("text")
        elif kind == "BUTTONS":
            for index, button in enumerate(component.get("buttons") or []):
                button_type = str(button.get("type", "")).upper()
                parsed.buttons.append({"index": index, "type": button_type, "text": button.get("text", "")})
                if button_type not in _SUPPORTED_BUTTONS:
                    parsed.unsupported.append(f"botão {index} do tipo {button_type or '?'}")
                elif button_type == "URL" and PLACEHOLDER.search(str(button.get("url", ""))):
                    parsed.unsupported.append(f"botão {index} com URL dinâmica")
        elif kind not in _SUPPORTED_COMPONENTS:
            parsed.unsupported.append(f"componente {kind or '?'}")

    header_vars = _placeholders(parsed.header_text)
    if len(header_vars) > 1:
        parsed.unsupported.append("header com mais de uma variável")
    return parsed


def format_mismatches(parsed: ParsedTemplate, parameter_format: ParameterFormat) -> list[str]:
    """Estilo das variáveis ({{1}} × {{nome}}) tem de bater com o parameter_format do template;
    senão o payload sairia no formato errado."""
    problems: list[str] = []
    for where, names in (
        ("header", _placeholders(parsed.header_text)),
        ("texto", _placeholders(parsed.body_text)),
    ):
        numeric = [n for n in names if n.isdigit()]
        named = [n for n in names if not n.isdigit()]
        if parameter_format is ParameterFormat.NAMED and numeric:
            problems.append(f"template NAMED com variáveis posicionais no {where}")
        if parameter_format is ParameterFormat.POSITIONAL and named:
            problems.append(f"template POSITIONAL com variáveis nomeadas no {where}")
    return problems


def header_parameter_name(template: Template) -> str | None:
    """Nome da variável do header de texto em templates NAMED (o payload precisa de parameter_name)."""
    if template.parameter_format is not ParameterFormat.NAMED or template.header_type is not HeaderType.TEXT:
        return None
    names = _placeholders(parse_components(template.components).header_text)
    return names[0] if names else None


# ---------------- sincronização ----------------


@dataclass
class SyncResult:
    provider: Provider
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # sumiram do provedor → UNKNOWN

    @property
    def total(self) -> int:
        return len(self.created) + len(self.updated)


def _label(name: str, language: str) -> str:
    return f"{name} ({language})"


def _apply(template: Template, source: ProviderTemplate, now: datetime) -> None:
    parsed = parse_components(source.components)
    template.category = source.category
    template.status = source.status
    template.parameter_format = source.parameter_format
    template.components = source.components
    template.body_text = parsed.body_text
    template.header_type = parsed.header_type
    template.header_param_count = parsed.header_param_count
    template.body_param_count = parsed.body_param_count
    template.body_param_names = parsed.body_param_names
    template.buttons = parsed.buttons
    template.provider_template_id = source.provider_template_id
    template.quality = source.quality
    template.rejected_reason = source.rejected_reason
    template.synced_at = now


async def sync_templates(session: AsyncSession, provider: TemplateSource) -> SyncResult:
    """Upsert por (provider, name, language). Templates que sumiram ficam UNKNOWN (nunca são apagados:
    campanhas antigas os referenciam). Não faz commit. Levanta ProviderRequestError se o provedor falhar.
    """
    provider_enum = Provider(provider.name)
    remote = await provider.list_templates()
    now = datetime.now(UTC)
    result = SyncResult(provider=provider_enum)

    rows = await session.scalars(select(Template).where(Template.provider == provider_enum))
    existing = {(t.name, t.language): t for t in rows}

    seen: set[tuple[str, str]] = set()
    for source in remote:
        key = (source.name, source.language)
        if key in seen:
            continue
        seen.add(key)
        template = existing.get(key)
        if template is None:
            template = Template(provider=provider_enum, name=source.name, language=source.language)
            session.add(template)
            result.created.append(_label(*key))
        else:
            result.updated.append(_label(*key))
        _apply(template, source, now)

    for key, template in existing.items():
        if key not in seen and template.status is not TemplateStatus.UNKNOWN:
            template.status = TemplateStatus.UNKNOWN
            result.missing.append(_label(*key))

    await session.flush()
    logger.info(
        "templates_synced",
        provider=provider_enum,
        created=len(result.created),
        updated=len(result.updated),
        missing=len(result.missing),
    )
    return result


async def seed_mock_templates(session: AsyncSession, provider: TemplateSource) -> SyncResult | None:
    """Na inicialização com WA_PROVIDER=mock: se não houver templates do mock, sincroniza os 3 demo."""
    if provider.name != Provider.MOCK:
        return None
    has_any = await session.scalar(select(Template.id).where(Template.provider == Provider.MOCK).limit(1))
    if has_any is not None:
        return None
    result = await sync_templates(session, provider)
    await session.commit()
    return result


# ---------------- preview ----------------


def _apply_params(text: str, values: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        value = values.get(match.group(1))
        return (sanitize_param(value)[0] if value is not None else "") or match.group(0)

    return PLACEHOLDER.sub(replace, text)


def _params_by_name(params: Params | None) -> dict[str, str]:
    if params is None:
        return {}
    if isinstance(params, dict):
        return {str(k): v for k, v in params.items()}
    return {str(i + 1): value for i, value in enumerate(params)}


def render_preview(template: Template, params: Params | None, header_value: str | None) -> dict[str, Any]:
    """Como a mensagem vai aparecer. Variáveis sem valor ficam visíveis como {{n}}."""
    parsed = parse_components(template.components)
    header: dict[str, Any] | None = None
    if template.header_type is HeaderType.TEXT:
        text = parsed.header_text or ""
        if template.header_param_count and header_value is not None:
            text = _apply_params(text, {_placeholders(text)[0]: header_value})
        header = {"type": "TEXT", "value": text}
    elif template.header_type in _MEDIA_HEADERS:
        header = {"type": template.header_type.value, "value": header_value}

    body = _apply_params(template.body_text or "", _params_by_name(params))
    return {
        "header": header,
        "body": body,
        "footer": parsed.footer_text,
        "buttons": [button.get("text", "") for button in template.buttons],
    }


# ---------------- validação ----------------


def _is_https_url(value: str) -> bool:
    parsed = urlparse(value)
    return parsed.scheme == "https" and bool(parsed.netloc)


def _check_value(label: str, value: str, errors: list[str]) -> None:
    if not sanitize_param(value)[0]:
        errors.append(f"O parâmetro {label} está vazio.")
    elif len(value) > MAX_PARAM_LENGTH:
        errors.append(f"O parâmetro {label} passa de {MAX_PARAM_LENGTH} caracteres.")


def validate_params(template: Template, params: Params | None, header_value: str | None) -> list[str]:
    """Erros em português; lista vazia = parâmetros compatíveis com o template."""
    errors: list[str] = []
    named = template.parameter_format is ParameterFormat.NAMED

    # ---- body ----
    if named:
        if isinstance(params, list) and params:
            errors.append("Este template usa parâmetros nomeados: envie um objeto {nome: valor}.")
        else:
            values = params if isinstance(params, dict) else {}
            expected = list(template.body_param_names)
            missing = [name for name in expected if name not in values]
            extra = [name for name in values if name not in expected]
            if missing:
                errors.append(f"Faltam parâmetros: {', '.join(missing)}.")
            if extra:
                errors.append(f"Parâmetros desconhecidos para este template: {', '.join(extra)}.")
            for name in expected:
                if name in values:
                    _check_value(f"{{{{{name}}}}}", values[name], errors)
    else:
        if isinstance(params, dict) and params:
            errors.append(
                "Este template usa parâmetros posicionais: envie uma lista na ordem {{1}}, {{2}}..."
            )
        else:
            values_list = params if isinstance(params, list) else []
            expected_count = template.body_param_count
            if len(values_list) != expected_count:
                errors.append(
                    f"O template espera {expected_count} parâmetro(s) no texto, "
                    f"mas recebeu {len(values_list)}."
                )
            for index, value in enumerate(values_list[:expected_count], start=1):
                _check_value(f"{{{{{index}}}}}", value, errors)

    # ---- header ----
    header_type = template.header_type
    has_value = header_value is not None and header_value.strip() != ""
    if header_type in _MEDIA_HEADERS:
        media = {"IMAGE": "imagem", "VIDEO": "vídeo", "DOCUMENT": "documento"}[header_type.value]
        if not has_value:
            errors.append(f"O header de {media} precisa de uma URL.")
        elif not _is_https_url(str(header_value).strip()):
            errors.append("A URL do header precisa ser https:// e completa.")
    elif header_type is HeaderType.TEXT and template.header_param_count:
        if not has_value:
            errors.append("O header deste template tem uma variável e precisa de um valor.")
        else:
            _check_value("do header", str(header_value), errors)
    elif has_value:
        errors.append("Este template não tem variável no header; remova o valor do header.")
    return errors


def template_fingerprint(template: Template) -> str:
    """SHA-256 do que define a mensagem renderizada pela Meta e o endpoint/preço do envio.

    JSON determinístico (chaves ordenadas, sem espaços, UTF-8). O status NÃO entra: é conferido à parte
    (um template pausado e reaprovado sem edição continua sendo o mesmo conteúdo).
    """
    data = {
        "provider": str(template.provider),
        "id": template.id,
        "provider_template_id": template.provider_template_id,
        "name": template.name,
        "language": template.language,
        "category": str(template.category),
        "parameter_format": str(template.parameter_format),
        "components": template.components,
    }
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def template_issues(template: Template) -> list[str]:
    """Problemas do template em si (não dos parâmetros) que impedem o envio."""
    issues: list[str] = []
    if template.status is not TemplateStatus.APPROVED:
        issues.append(f"Template não está aprovado (status {template.status.value}).")
    parsed = parse_components(template.components)
    for item in parsed.unsupported:
        issues.append(f"Recurso não suportado pelo disparador: {item}.")
    for item in format_mismatches(parsed, template.parameter_format):
        issues.append(f"Formato de parâmetros inconsistente: {item}.")
    return issues
