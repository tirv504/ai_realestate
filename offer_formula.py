"""The one offer formula every tool uses: 70% of ARV, minus repairs, minus our fee."""

MAO_FACTOR = 0.70
ASSIGN_FEE = 10_000


def calculate_mao(arv: float, repairs: float) -> float:
    """Highest price to offer the seller. Zero or less means there is no workable deal."""
    return arv * MAO_FACTOR - repairs - ASSIGN_FEE
