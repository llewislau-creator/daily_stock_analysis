"""Research-only opening-price candidates, without ledger or order mutation."""
from dataclasses import dataclass
from decimal import Decimal
from collections.abc import Mapping
from src.services.ati_order_manager import OrderManager, OrderStatus
from src.services.ati_historical_clock import EventKind

@dataclass(frozen=True, slots=True)
class ExecutionCandidate:
    order_id: str
    symbol: str
    side: str
    quantity: int
    session: str
    at: str
    status: str
    reference_price: Decimal | None
    reason: str | None
    price_basis: str = "provider_raw_ohlc"
    signal_eligible: bool = False
    execution_eligible: bool = False
    point_in_time_verified: bool = False
    execution_price_verified: bool = False

def opening_candidates(manager, rows_by_symbol):
    """Inspect only date and Open of the supplied current-session rows.

    Caller must supply rows from a verified historical snapshot. This function
    does not establish provenance, risk approval, liquidity or actual fills.
    Candidates are proposals; a later ledger integration must commit outcomes.
    """
    if type(manager) is not OrderManager:
        raise ValueError("Invalid order manager")
    event = manager._current
    if event is None or event.kind is not EventKind.SESSION_OPEN:
        raise ValueError("Not a session open")
    if not isinstance(rows_by_symbol, Mapping):
        raise ValueError("Invalid opening rows")
    result = []
    for order in manager.due():
        row = rows_by_symbol.get(order.symbol)
        price = None
        reason = None
        if row is None:
            reason = "MISSING_OPEN_ROW"
        elif not isinstance(row, Mapping):
            reason = "INVALID_OPEN_ROW"
        elif row.get("date") != event.session:
            reason = "OPEN_DATE_MISMATCH"
        else:
            value = row.get("Open")
            if type(value) not in (int, float, Decimal):
                reason = "INVALID_OPEN_PRICE"
            else:
                price = Decimal(str(value))
                if not price.is_finite() or price <= 0:
                    price = None
                    reason = "INVALID_OPEN_PRICE"
        result.append(ExecutionCandidate(
            order.order_id, order.symbol, order.side, order.quantity,
            event.session, event.at, "REJECTED" if reason else "PRICE_AVAILABLE",
            price, reason))
    return tuple(result)
