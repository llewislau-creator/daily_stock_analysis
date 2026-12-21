"""Historical strategy adapter; adjusted research levels are not execution prices."""
from src.services.ati_historical_factors import SharedDecisionContext
from src.services.ati_historical_regime import HistoricalRegime
from src.services.ati_point_in_time import timestamp, completed_sessions
from src.services.ati_trade_setup import evaluate_trade_setups
from src.services.ati_stock_universe import select_symbols

class HistoricalStrategy:
    def __init__(self,context,*,decision_context=None):
        self._decision=decision_context or SharedDecisionContext(context)
        if self._decision.context is not context: raise ValueError('Snapshot context mismatch')
        self._regime=self._decision.regime
        self._context=context
        self._index=self._decision.index

    def evaluate(self,symbol,as_of):
        select_symbols([symbol])
        stamp=timestamp(as_of)
        regime,sessions=self._decision.decision(stamp)
        out=dict(symbol=symbol,as_of=stamp.isoformat(),manifest_id=self._context.manifest_id,
            status="unavailable",regime=regime,analysis=None,signal_eligible=False,
            execution_eligible=False,point_in_time_verified=False,execution_price_verified=False)
        cal=self._regime._cal
        b=self._context._bounds
        if not sessions or not regime["decision_session"] or stamp!=cal.session_close(sessions[-1]):
            return dict(out,reason="NOT_DECISION_CLOSE")
        if regime["research_regime"] is None:
            return dict(out,reason="REGIME_UNAVAILABLE")
        prepared=self._decision.prepare(symbol,stamp,sessions,regime)
        if prepared["status"]!="research_only":
            return dict(out,reason=prepared["reason"])
        history=prepared["history"]
        benchmarks=prepared["benchmarks"]
        analysis=evaluate_trade_setups(symbol,history,benchmarks,regime,now=stamp)
        return dict(out,status=analysis["status"],analysis=analysis,
            price_basis="provider_adj_close_scaled_ohlc",execution_levels_available=False,
            limitations=["Adjusted research levels cannot be passed directly to the raw-price execution ledger.",
                         "252-session maximum contiguous indicator history; vendor revisions not certified."])
