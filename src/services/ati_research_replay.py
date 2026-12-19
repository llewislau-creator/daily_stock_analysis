"""Single-consumer research replay coordinator. No live execution."""
from copy import deepcopy
from src.services.ati_historical_clock import EventKind
from src.services.ati_order_manager import OrderManager, OrderStatus
from src.services.ati_cash_ledger import CashPositionLedger
from src.services.ati_portfolio_valuation import PortfolioValuation
from src.services.ati_simulated_execution import opening_candidates
from src.services.ati_transaction_costs import quote_cost

class ResearchReplay:
    def __init__(self,bounds):
        self._manager=OrderManager(bounds)
        self._ledger=CashPositionLedger()
        self._valuation=PortfolioValuation(bounds,self._ledger)
        self._failed=False

    def snapshot(self):
        return deepcopy(dict(orders=self._manager.orders(),cash=self._ledger.cash,
            positions=self._ledger.positions(),entries=self._ledger.entries(),
            curve=self._valuation.curve(),failed=self._failed,
            signal_eligible=False,execution_eligible=False,point_in_time_verified=False,
            execution_price_verified=False))

    def step(self,event,*,rows=None,orders=(),corporate_actions=()):
        if self._failed:
            raise RuntimeError("Replay failed; restart required")
        # Work on isolated state; publish only after the entire event succeeds.
        try:
            m,l,v=deepcopy((self._manager,self._ledger,self._valuation))
            m.advance(event)
            if corporate_actions:
                raise ValueError("Corporate action settlement not verified")
            if orders and event.kind is not EventKind.STRATEGY_DECISION:
                raise ValueError("Orders outside decision event")
            if event.kind is EventKind.SESSION_OPEN:
                for c in opening_candidates(m,{} if rows is None else rows):
                    if c.status!="PRICE_AVAILABLE":
                        m.resolve(c.order_id,OrderStatus.REJECTED,c.reason)
                        continue
                    try:
                        q=quote_cost(c)
                    except ValueError:
                        m.resolve(c.order_id,OrderStatus.REJECTED,"INVALID_COST_QUOTE")
                        continue
                    try:
                        l.settle(q)
                    except ValueError as exc:
                        if str(exc) not in ("Insufficient cash","Insufficient shares"):
                            raise
                        m.resolve(c.order_id,OrderStatus.REJECTED,str(exc))
                        continue
                    m.resolve(c.order_id,OrderStatus.FILLED)
            elif event.kind is EventKind.PORTFOLIO_VALUATION:
                v.record(event,{} if rows is None else rows)
            elif event.kind is EventKind.STRATEGY_DECISION:
                for symbol,side,quantity in orders:
                    m.submit(symbol,side,quantity)
            self._manager,self._ledger,self._valuation=m,l,v
        except Exception:
            self._failed=True
            raise
        return self.snapshot()
