"""Job-local research cash and long-position ledger. No live execution."""
from dataclasses import dataclass
from decimal import Decimal as D, Context, localcontext, ROUND_HALF_UP
from src.services.ati_transaction_costs import CostQuote, quote_cost
from src.services.ati_simulated_execution import ExecutionCandidate
from src.services.ati_point_in_time import timestamp

@dataclass(frozen=True, slots=True)
class Position:
    symbol: str
    quantity: int
    cost_basis: D

@dataclass(frozen=True, slots=True)
class LedgerEntry:
    order_id: str
    symbol: str
    side: str
    quantity: int
    at: str
    cash_flow: D
    cash_after: D
    realized_pnl: D
    signal_eligible: bool = False
    execution_eligible: bool = False

class CashPositionLedger:
    def __init__(self, initial_cash=D("100000.00")):
        if type(initial_cash) is not D or not initial_cash.is_finite() or not D(0)<=initial_cash<=D("1000000000000"):
            raise ValueError("Invalid initial cash")
        with localcontext(Context(prec=80,rounding=ROUND_HALF_UP)):
            if initial_cash != initial_cash.quantize(D(".01")):
                raise ValueError("Cash must be in cents")
            self._cash=initial_cash.quantize(D(".01"))
        self._positions={}
        self._entries=()
        self._ids=frozenset()
        self._last=None
        self._realized=D("0.00")

    @property
    def cash(self): return self._cash
    @property
    def realized_pnl(self): return self._realized
    def positions(self): return tuple(self._positions[k] for k in sorted(self._positions))
    def entries(self): return self._entries

    def settle(self, q):
        if type(q) is not CostQuote:
            raise ValueError("Invalid quote")
        c=ExecutionCandidate(q.order_id,q.symbol,q.side,q.quantity,q.session,q.at,"PRICE_AVAILABLE",q.reference_price,None)
        if q != quote_cost(c) or any(v is not False for v in (q.signal_eligible,q.execution_eligible,q.point_in_time_verified,q.execution_price_verified)):
            raise ValueError("Quote integrity")
        if type(q.order_id) is not str or not q.order_id or type(q.symbol) is not str or not q.symbol:
            raise ValueError("Invalid identity")
        at=timestamp(q.at)
        if q.order_id in self._ids or (self._last is not None and at<self._last):
            raise ValueError("Duplicate or out-of-order settlement")
        with localcontext(Context(prec=80,rounding=ROUND_HALF_UP)):
            cash=self._cash+q.cash_flow
            if cash<0: raise ValueError("Insufficient cash")
            positions=dict(self._positions)
            old=positions.get(q.symbol,Position(q.symbol,0,D("0.00")))
            realized=D("0.00")
            if q.side=="BUY":
                positions[q.symbol]=Position(q.symbol,old.quantity+q.quantity,old.cost_basis-q.cash_flow)
            else:
                if q.quantity>old.quantity: raise ValueError("Insufficient shares")
                remaining=old.quantity-q.quantity
                allocated=old.cost_basis if not remaining else (old.cost_basis*q.quantity/old.quantity).quantize(D(".01"))
                realized=q.cash_flow-allocated
                if remaining: positions[q.symbol]=Position(q.symbol,remaining,old.cost_basis-allocated)
                else: del positions[q.symbol]
            entry=LedgerEntry(q.order_id,q.symbol,q.side,q.quantity,q.at,q.cash_flow,cash,realized)
            entries=self._entries+(entry,)
            ids=self._ids|{q.order_id}
            total=self._realized+realized
            self._cash,self._positions,self._entries,self._ids,self._last,self._realized=cash,positions,entries,ids,at,total
            return entry
