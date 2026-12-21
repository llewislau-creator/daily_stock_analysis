"""Historical strategy adapter; adjusted research levels are not execution prices."""
from copy import deepcopy
from src.services.ati_historical_regime import HistoricalRegime
from src.services.ati_point_in_time import timestamp, completed_sessions
from src.services.ati_corporate_actions import _audit_aligned
from src.services.ati_trade_setup import evaluate_trade_setups
from src.services.ati_stock_universe import select_symbols

class HistoricalStrategy:
    def __init__(self,context):
        self._regime=HistoricalRegime(context)
        self._context=context

    def evaluate(self,symbol,as_of):
        select_symbols([symbol])
        stamp=timestamp(as_of)
        regime=self._regime.evaluate(stamp)
        out=dict(symbol=symbol,as_of=stamp.isoformat(),manifest_id=self._context.manifest_id,
            status="unavailable",regime=regime,analysis=None,signal_eligible=False,
            execution_eligible=False,point_in_time_verified=False,execution_price_verified=False)
        cal=self._regime._cal
        b=self._context._bounds
        sessions=completed_sessions(cal,b,stamp)
        if not sessions or not regime["decision_session"] or stamp!=cal.session_close(sessions[-1]):
            return dict(out,reason="NOT_DECISION_CLOSE")
        if regime["research_regime"] is None:
            return dict(out,reason="REGIME_UNAVAILABLE")
        snap=self._context._snapshots.get(symbol)
        if snap is None: return dict(out,reason="MISSING_SNAPSHOT")
        expected=[s.date().isoformat() for s in sessions]
        allowed=set(expected)
        rows=[r for r in snap["rows"] if r["date"] in allowed]
        dates=[r["date"] for r in rows]
        if dates!=sorted(set(dates)) or len(rows)<200 or dates[-200:]!=expected[-200:]:
            return dict(out,reason="HISTORY_GAP")
        # Use the latest contiguous suffix, capped at 252 sessions for stable warmup.
        n=1
        while n<min(len(rows),len(expected),252) and dates[-n-1]==expected[-n-1]:
            n+=1
        rows=rows[-n:]
        audit=_audit_aligned(symbol,dict(rows=rows,status="research_only",as_of=stamp.isoformat()))
        if audit["issues"] or audit["warnings"]:
            return dict(out,reason="CORPORATE_ACTION_REVIEW")
        data=[]
        for r in rows:
            factor=r["Adj Close"]/r["Close"]
            data.append(dict(date=r["date"],open=r["Open"]*factor,high=r["High"]*factor,
                low=r["Low"]*factor,close=r["Adj Close"],volume=r["Volume"]))
        history=dict(data=data,price_adjustment="forward",ohlc_synthesized=False)
        benchmarks=deepcopy(regime["benchmarks"])
        for s in ("SPY","QQQ"):
            benchmarks[s]["quality"]["price_adjustment"]="forward"
        analysis=evaluate_trade_setups(symbol,history,benchmarks,regime,now=stamp)
        return dict(out,status=analysis["status"],analysis=analysis,
            price_basis="provider_adj_close_scaled_ohlc",execution_levels_available=False,
            limitations=["Adjusted research levels cannot be passed directly to the raw-price execution ledger.",
                         "252-session maximum contiguous indicator history; vendor revisions not certified."])
