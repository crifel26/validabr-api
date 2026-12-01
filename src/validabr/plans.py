"""Definicao centralizada dos planos comerciais da ValidaBR API."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PlanSpec:
    """Especificacao imutavel de um plano comercial."""

    code: str
    name: str
    daily_limit: int
    monthly_price_brl: int
    description: str


PLANS: dict[str, PlanSpec] = {
    "free": PlanSpec(
        code="free",
        name="Free",
        daily_limit=100,
        monthly_price_brl=0,
        description="100 requisicoes/dia para testes e integracoes iniciais.",
    ),
    "pro": PlanSpec(
        code="pro",
        name="Pro",
        daily_limit=5000,
        monthly_price_brl=39,
        description="5.000 requisicoes/dia, lotes de ate 500 documentos e Pix EMV.",
    ),
    "business": PlanSpec(
        code="business",
        name="Business",
        daily_limit=50000,
        monthly_price_brl=119,
        description="50.000 requisicoes/dia, alta concorrencia e suporte prioritario.",
    ),
}


def get_plan(code: str) -> PlanSpec:
    """Retorna a especificacao de um plano valido ou lanca ValueError."""
    normalized = code.strip().lower()
    if normalized not in PLANS:
        valid_options = ", ".join(PLANS.keys())
        raise ValueError(f"Plano invalido '{code}'. Opcoes validas: {valid_options}.")
    return PLANS[normalized]
