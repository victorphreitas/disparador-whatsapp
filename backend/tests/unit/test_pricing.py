from decimal import Decimal

import pytest

from app.models.enums import Provider, SendEndpoint, TemplateCategory
from app.services.messaging_limit import days_needed
from app.services.pricing import (
    SERVICE,
    UnsupportedPricingCategory,
    expected_endpoint,
    format_usd_ptbr,
    price_for,
    to_brl,
)
from tests.helpers import build_settings

SETTINGS = build_settings(
    price_marketing_usd="0.0625",
    price_utility_usd="0.0068",
    price_service_usd="0.0068",
    free_service_messages_per_month=1000,
    d360_marketing_surcharge_pct="7",
    usd_brl_rate="5.30",
)
MKT = TemplateCategory.MARKETING


def test_marketing_price_and_d360_surcharge_only_on_messages() -> None:
    assert price_for(MKT, Provider.META, SendEndpoint.MESSAGES, settings=SETTINGS) == Decimal("0.0625")
    assert price_for(MKT, Provider.META, SendEndpoint.MARKETING_MESSAGES, settings=SETTINGS) == Decimal(
        "0.0625"
    )
    assert price_for(MKT, Provider.D360, SendEndpoint.MARKETING_MESSAGES, settings=SETTINGS) == Decimal(
        "0.0625"
    )
    # 0,0625 × 1,07
    assert price_for(MKT, Provider.D360, SendEndpoint.MESSAGES, settings=SETTINGS) == Decimal("0.066875")
    # Mock: como a 360dialog, sem sobretaxa.
    assert price_for(MKT, Provider.MOCK, SendEndpoint.MOCK, settings=SETTINGS) == Decimal("0.0625")
    assert price_for(MKT, Provider.MOCK, SendEndpoint.MESSAGES, settings=SETTINGS) == Decimal("0.0625")


def test_utility_never_has_surcharge() -> None:
    assert price_for(
        TemplateCategory.UTILITY, Provider.D360, SendEndpoint.MESSAGES, settings=SETTINGS
    ) == Decimal("0.0068")


def test_authentication_has_no_configured_price() -> None:
    # Não há PRICE_AUTHENTICATION_USD: nada de assumir o preço de utility.
    with pytest.raises(UnsupportedPricingCategory, match="AUTHENTICATION"):
        price_for(TemplateCategory.AUTHENTICATION, Provider.META, SendEndpoint.MESSAGES, settings=SETTINGS)


def test_service_is_free_up_to_the_monthly_allowance() -> None:
    assert price_for(SERVICE, Provider.D360, None, settings=SETTINGS, service_used_this_month=999) == 0
    assert price_for(
        SERVICE, Provider.D360, None, settings=SETTINGS, service_used_this_month=1000
    ) == Decimal("0.0068")


def test_unknown_category_is_an_error() -> None:
    with pytest.raises(ValueError, match="categoria"):
        price_for("PROMO", Provider.META, SendEndpoint.MESSAGES, settings=SETTINGS)


def test_to_brl() -> None:
    assert to_brl(Decimal("0.148125"), SETTINGS) == Decimal("0.79")


def test_expected_endpoint_mirrors_providers() -> None:
    sandbox = build_settings(wa_provider="d360", d360_api_key="k")
    prod = build_settings(wa_provider="d360", d360_api_key="k", d360_base_url="https://waba-v2.360dialog.io")
    prod_no_mm = prod.model_copy(update={"d360_use_marketing_messages_api": False})
    meta_mm = build_settings(meta_use_marketing_messages_api=True)
    assert expected_endpoint(MKT, Provider.D360, sandbox) is SendEndpoint.MESSAGES
    assert expected_endpoint(MKT, Provider.D360, prod) is SendEndpoint.MARKETING_MESSAGES
    assert expected_endpoint(MKT, Provider.D360, prod_no_mm) is SendEndpoint.MESSAGES
    assert expected_endpoint(TemplateCategory.UTILITY, Provider.D360, prod) is SendEndpoint.MESSAGES
    assert expected_endpoint(MKT, Provider.META, meta_mm) is SendEndpoint.MARKETING_MESSAGES
    assert expected_endpoint(MKT, Provider.META, SETTINGS) is SendEndpoint.MESSAGES
    assert expected_endpoint(MKT, Provider.MOCK, SETTINGS) is SendEndpoint.MOCK


@pytest.mark.parametrize(
    ("valid", "available", "limit", "days"),
    [
        (0, 250, 250, 0),
        (100, 250, 250, 1),
        (250, 250, 250, 1),
        (251, 250, 250, 2),
        (600, 100, 250, 3),
        (10, 0, 250, 2),
    ],
)
def test_days_needed(valid: int, available: int, limit: int, days: int) -> None:
    assert days_needed(valid, available, limit) == days


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0.125000", "US$ 0,125"),
        ("0.01", "US$ 0,01"),
        ("50", "US$ 50,00"),
        ("1234.5", "US$ 1.234,50"),
        ("0.00005", "US$ 0,0001"),
    ],
)
def test_format_usd_ptbr_matches_the_screen(value: str, expected: str) -> None:
    assert format_usd_ptbr(Decimal(value)) == expected
