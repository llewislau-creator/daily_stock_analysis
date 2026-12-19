"""Research-only daily close valuation; no price provenance certification."""
from dataclasses import dataclass
from decimal import Decimal as D, Context, localcontext, ROUND_HALF_UP
from collections.abc import Mapping
from src.services.ati_cash_ledger import CashPositionLedger
from src.services.ati_historical_clock import historical_events, HistoricalEvent, EventKind
from src.services.ati_point_in_time import timestamp

@dataclass(frozen=True, slots=True)
class Valuation:
    session: str
    at: str
    cash: D
    market_value: D
    cost_basis: D
    nav: D
    realized_pnl: D
    unrealized_pnl: D
    portfolio_return: D
    high_water_mark: D
    drawdown: D
    max_drawdown: D
    signal_eligible: bool = False
    execution_eligible: bool = False
    point_in_time_verified: bool = False
    execution_price_verified: bool = False

class PortfolioValuation:
    def __init__(self, bounds, ledger):
        if type(ledger) is not CashPositionLedger or ledger.entries() or ledger.positions() or ledger.cash<=0:
            raise ValueError("Fresh positive-capital ledger required")
        self._ledger=ledger
        self._initial=ledger.cash
        self._events=tuple(e for e in historical_events(bounds) if e.kind is EventKind.PORTFOLIO_VALUATION)
        self._curve=[]
    def curve(self):
        return tuple(self._curve)
    def record(self,event,rows):
        i=len(self._curve)
        if type(event) is not HistoricalEvent or i>=len(self._events) or event!=self._events[i]:
            raise ValueError("Unexpected valuation event")
        if not isinstance(rows,Mapping):
            raise ValueError("Invalid close rows")
        l=self._ledger
        if any(timestamp(e.at)>timestamp(event.at) for e in l.entries()):
            raise ValueError("Future ledger entry")
        with localcontext(Context(prec=80,rounding=ROUND_HALF_UP)):
            market=D(0); basis=D(0)
            for p in l.positions():
                row=rows.get(p.symbol)
                if not isinstance(row,Mapping) or row.get("date")!=event.session:
                    raise ValueError("Missing or mismatched close: "+p.symbol)
                v=row.get("Close")
                if type(v) not in (int,float,D):
                    raise ValueError("Invalid close")
                v=D(str(v))
                if not v.is_finite() or not D(".00000001")<=v<=D("1000000000") or len(v.as_tuple().digits)>40:
                    raise ValueError("Invalid close")
                market+=v*p.quantity
                basis+=p.cost_basis
            market=market.quantize(D(".01"))
            nav=l.cash+market
            unrealized=market-basis
            if nav-self._initial!=l.realized_pnl+unrealized:
                raise ValueError("Ledger reconciliation failed")
            peak=max(nav,self._curve[-1].high_water_mark if i else self._initial)
            dd=(peak-nav)/peak
            maximum=max(dd,self._curve[-1].max_drawdown if i else D(0))
            result=Valuation(event.session,event.at,l.cash,market,basis,nav,l.realized_pnl,unrealized,(nav-self._initial)/self._initial,peak,dd,maximum)
            self._curve.append(result)
            return result
