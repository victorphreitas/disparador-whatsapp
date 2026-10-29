import pytest
from structlog.testing import capture_logs

from app.models.enums import ParameterFormat, TemplateCategory, TemplateStatus
from app.providers.base import (
    normalize_category,
    normalize_parameter_format,
    normalize_status,
    template_from_api,
    templates_from_api,
)
from app.providers.types import InvalidProviderTemplate


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("MARKETING", TemplateCategory.MARKETING),
        ("utility", TemplateCategory.UTILITY),
        ("AUTHENTICATION", TemplateCategory.AUTHENTICATION),
        ("TRANSACTIONAL", TemplateCategory.UTILITY),  # legado documentado
        ("OTP", TemplateCategory.AUTHENTICATION),  # legado documentado
    ],
)
def test_known_categories(raw: str, expected: TemplateCategory) -> None:
    assert normalize_category(raw) is expected


@pytest.mark.parametrize("raw", [None, "", "PROMOTIONAL", "SERVICE", 123])
def test_unknown_category_is_rejected_not_turned_into_marketing(raw: object) -> None:
    with pytest.raises(InvalidProviderTemplate, match="categoria"):
        normalize_category(raw)


def test_parameter_format() -> None:
    assert normalize_parameter_format(None) is ParameterFormat.POSITIONAL
    assert normalize_parameter_format("named") is ParameterFormat.NAMED
    with pytest.raises(InvalidProviderTemplate, match="parameter_format"):
        normalize_parameter_format("MIXED")


def test_unknown_status_is_never_approved() -> None:
    assert normalize_status("in appeal") is TemplateStatus.IN_APPEAL
    assert normalize_status("LIMBO") is TemplateStatus.UNKNOWN


def test_template_from_api_raises_on_invalid() -> None:
    with pytest.raises(InvalidProviderTemplate):
        template_from_api({"name": "x", "language": "pt_BR", "category": "???", "status": "APPROVED"})


def test_templates_from_api_skips_invalid_with_warning() -> None:
    items = [
        {"name": "bom", "language": "pt_BR", "category": "MARKETING", "status": "APPROVED"},
        {"name": "ruim", "language": "pt_BR", "category": "???", "status": "APPROVED"},
        "lixo",
    ]
    with capture_logs() as logs:
        templates = templates_from_api(items, "meta")
    assert [t.name for t in templates] == ["bom"]
    skipped = [log for log in logs if log["event"] == "provider_template_skipped"]
    assert len(skipped) == 1
    assert (
        skipped[0]["name"] == "ruim" and skipped[0]["category"] == "???" and skipped[0]["provider"] == "meta"
    )
