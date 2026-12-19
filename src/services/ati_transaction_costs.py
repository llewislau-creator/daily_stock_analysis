"""Research-only transaction cost quotes; no order or ledger mutation."""
from dataclasses import dataclass
from decimal import Decimal, localcontext, ROUND_HALF_UP, Context
from src.services.ati_simulated_execution import ExecutionCandidate

COMMISSION = Decimal("1.00")
SLIPPAGE = Decimal("0.001")
CENT = Decimal("0.01")

@dataclass(frozen=True, slots=True)
class CostQuote:
    order_id: str
    symbol: str
    side: str
    quantity: int
    session: str
    at: str
    reference_price: Decimal
    simulated_price: Decimal
    reference_notional: Decimal
    gross_amount: Decimal
    commission: Decimal
    slippage_cost: Decimal
    rounding_adjustment: Decimal
    total_cost: Decimal
    cash_flow: Decimal
    price_basis: str
    signal_eligible: bool = False
    execution_eligible: bool = False
    point_in_time_verified: bool = False
    execution_price_verified: bool = False

def quote_cost(candidate):
    """Quote one hypothetical full fill, rejecting unavailable prices."""
    if type(candidate) is not ExecutionCandidate:
        raise ValueError("Invalid execution candidate")
    if candidate.status != "PRICE_AVAILABLE" or candidate.reason is not None:
        raise ValueError("Opening price unavailable")
    if any(v is not False for v in (candidate.signal_eligible,
            candidate.execution_eligible, candidate.point_in_time_verified,
            candidate.execution_price_verified)):
        raise ValueError("Research safety locks required")
    if candidate.price_basis != "provider_raw_ohlc":
        raise ValueError("Unsupported price basis")
    if type(candidate.side) is not str or candidate.side not in ("BUY", "SELL"):
        raise ValueError("Invalid side")
    if type(candidate.quantity) is not int or not 1 <= candidate.quantity <= 2**53-1:
        raise ValueError("Invalid quantity")
    p = candidate.reference_price
    if (type(p) is not Decimal or not p.is_finite() or
            not Decimal("0.00000001") <= p <= Decimal("1000000000") or
            len(p.as_tuple().digits) > 40):
        raise ValueError("Invalid reference price")
    with localcontext(Context(prec=80, rounding=ROUND_HALF_UP)):
        buy = candidate.side == "BUY"
        simulated = p * (1 + SLIPPAGE if buy else 1 - SLIPPAGE)
        reference = p * candidate.quantity
        exact = simulated * candidate.quantity
        gross = exact.quantize(CENT)
        if gross <= 0:
            raise ValueError("Notional below settlement precision")
        slippage = abs(exact - reference)
        rounding = gross - exact if buy else exact - gross
        cash = -(gross + COMMISSION) if buy else gross - COMMISSION
        total = slippage + rounding + COMMISSION
        return CostQuote(candidate.order_id, candidate.symbol, candidate.side,
            candidate.quantity, candidate.session, candidate.at, p, simulated,
            reference, gross, COMMISSION, slippage, rounding, total, cash,
            candidate.price_basis)
