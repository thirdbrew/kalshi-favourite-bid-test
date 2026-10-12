"""R5: net P&L of one filled paper bid, held to settlement."""
from ledger.fees import fee_per_fill


def payoff(side: str, yes_value: float) -> float:
    """Settlement value, per contract, of the side held."""
    return yes_value if side == "yes" else round(1 - yes_value, 4)


def fill_pnl(side: str, price: float, qty: float, yes_value: float, maker_coef: float) -> float:
    """Dollars: qty * (payoff - price) minus the maker fee on the fill (rounded up to $0.0001)."""
    return qty * (payoff(side, yes_value) - price) - fee_per_fill(maker_coef, price, qty)
