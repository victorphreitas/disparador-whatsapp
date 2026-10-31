"""Preço estimado por mensagem ENTREGUE (USD), conforme a tabela do .env.

Esperado e máximo são cálculos pela tabela, não a fatura: o sistema não conhece a cobrança do provedor.
"""

from decimal import ROUND_HALF_UP, Decimal

from app.core.config import Settings
from app.models.enums import Provider, SendEndpoint, TemplateCategory

SERVICE = "SERVICE"  # conversa iniciada pelo cliente (texto livre na janela de 24h)
USD_QUANT = Decimal("0.000001")
BRL_QUANT = Decimal("0.01")


class UnsupportedPricingCategory(ValueError):
    def __init__(self, category: str) -> None:
        super().__init__(f"categoria sem preço configurado: {category}")
        self.category = category


def price_for(
    category: TemplateCategory | str,
    provider: Provider | str,
    endpoint_used: SendEndpoint | str | None,
    *,
    settings: Settings,
    service_used_this_month: int = 0,
) -> Decimal:
    """Preço de UMA mensagem entregue.

    - MARKETING: PRICE_MARKETING_USD (+ D360_MARKETING_SURCHARGE_PCT na 360dialog via /messages).
    - UTILITY: PRICE_UTILITY_USD. AUTHENTICATION e outras: UnsupportedPricingCategory (sem preço no .env).
    - SERVICE: grátis até FREE_SERVICE_MESSAGES_PER_MONTH no mês; depois PRICE_SERVICE_USD.
    - mock: calcula como a 360dialog sem sobretaxa (simulação de custo).
    """
    category = str(category).upper()
    provider = Provider(provider)
    if category == SERVICE:
        if service_used_this_month < settings.free_service_messages_per_month:
            return Decimal("0")
        return settings.price_service_usd
    if category == TemplateCategory.MARKETING:
        price = settings.price_marketing_usd
        if provider is Provider.D360 and endpoint_used == SendEndpoint.MESSAGES:
            price = price * (1 + settings.d360_marketing_surcharge_pct / 100)
        return price
    if category == TemplateCategory.UTILITY:
        return settings.price_utility_usd
    # AUTHENTICATION incluída: não há PRICE_AUTHENTICATION_USD no .env; não adivinhamos o preço.
    raise UnsupportedPricingCategory(category)


def expected_endpoint(category: TemplateCategory, provider: Provider, settings: Settings) -> SendEndpoint:
    """Endpoint que o envio vai usar — espelha a escolha dos provedores (app/providers)."""
    if provider is Provider.MOCK:
        return SendEndpoint.MOCK
    if category is not TemplateCategory.MARKETING:
        return SendEndpoint.MESSAGES
    if provider is Provider.D360:
        use_mm = settings.d360_use_marketing_messages_api and not settings.is_d360_sandbox
    else:
        use_mm = settings.meta_use_marketing_messages_api
    return SendEndpoint.MARKETING_MESSAGES if use_mm else SendEndpoint.MESSAGES


def worst_case_endpoint(category: TemplateCategory, provider: Provider, settings: Settings) -> SendEndpoint:
    """Endpoint mais caro que o envio pode usar: é o que entra no custo máximo.

    Com D360_MM_FALLBACK_ERROR_CODES preenchido, a 360dialog pode recair em /messages (+7%). A sobretaxa vem
    só de price_for, por endpoint: quem já sai por /messages continua pagando uma vez só.
    """
    endpoint = expected_endpoint(category, provider, settings)
    if (
        provider is Provider.D360
        and endpoint is SendEndpoint.MARKETING_MESSAGES
        and settings.d360_mm_fallback_to_messages
        and settings.d360_mm_fallback_error_codes
    ):
        return SendEndpoint.MESSAGES
    return endpoint


def to_brl(usd: Decimal, settings: Settings) -> Decimal:
    return (usd * settings.usd_brl_rate).quantize(BRL_QUANT)


def round_usd(value: Decimal) -> Decimal:
    return value.quantize(USD_QUANT)


def format_usd_ptbr(value: Decimal) -> str:
    """Para textos ao usuário: mesmo formato do `formatUSD` da tela (2 a 4 casas, vírgula decimal)."""
    integer, decimals = f"{value.quantize(Decimal('0.0001'), ROUND_HALF_UP):,f}".split(".")
    return f"US$ {integer.replace(',', '.')},{decimals.rstrip('0').ljust(2, '0')}"
