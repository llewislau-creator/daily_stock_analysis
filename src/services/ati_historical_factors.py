"""Shared historical factor preparation with the Phase 8.4 price convention."""
from copy import deepcopy
from src.services.ati_corporate_actions import _audit_aligned
from src.services.ati_scanner_factors import compute_factors, relative_strength
from src.services.ati_historical_regime import HistoricalRegime
from src.services.ati_point_in_time import timestamp, completed_sessions
from src.services.ati_stock_universe import select_symbols

def prepare_history(context,symbol,stamp,sessions,regime,*,index=None):
    snap=context._snapshots.get(symbol)
    if snap is None: return dict(status="unavailable",reason="MISSING_SNAPSHOT")
    expected=[s.date().isoformat() for s in sessions]
    allowed=set(expected) if index is None or symbol not in index else None
    rows=[r for r in snap["rows"] if r["date"] in allowed] if index is None or symbol not in index else [index[symbol][d] for d in expected[-252:] if d in index[symbol]]
    dates=[r["date"] for r in rows]
    if dates!=sorted(set(dates)) or len(rows)<200 or dates[-200:]!=expected[-200:]:
        return dict(status="unavailable",reason="HISTORY_GAP")
    # Use the latest contiguous suffix, capped at 252 sessions for stable warmup.
    n=1
    while n<min(len(rows),len(expected),252) and dates[-n-1]==expected[-n-1]:
        n+=1
    rows=rows[-n:]
    audit=_audit_aligned(symbol,dict(rows=rows,status="research_only",as_of=stamp.isoformat()))
    if audit["issues"] or audit["warnings"]:
        return dict(status="unavailable",reason="CORPORATE_ACTION_REVIEW")
    data=[]
    for r in rows:
        factor=r["Adj Close"]/r["Close"]
        data.append(dict(date=r["date"],open=r["Open"]*factor,high=r["High"]*factor,
            low=r["Low"]*factor,close=r["Adj Close"],volume=r["Volume"]))
    history=dict(data=data,price_adjustment="forward",ohlc_synthesized=False)
    benchmarks=deepcopy(regime["benchmarks"])
    for s in ("SPY","QQQ"):
        benchmarks[s]["quality"]["price_adjustment"]="forward"
    return dict(status="research_only",history=history,benchmarks=benchmarks)

def build_row_index(context):
    # Malformed ordering/duplicates retain the original prefix validation path.
    result={}
    for symbol,snap in context._snapshots.items():
        rows=snap['rows']; dates=[r['date'] for r in rows]
        if dates==sorted(set(dates)):
            result[symbol]={r['date']:r for r in rows}
    return result

class SharedDecisionContext:
    """Job-local decision cache; callers receive isolated mutable results."""
    def __init__(self,context):
        self.context=context
        self.regime=HistoricalRegime(context)
        self.index=build_row_index(context)
        self._stamp=None
        self._sessions=()
        self._history={}
    def decision(self,as_of):
        stamp=timestamp(as_of)
        regime=self.regime.evaluate(stamp)
        if stamp!=self._stamp:
            self._sessions=tuple(completed_sessions(self.regime._cal,self.context._bounds,stamp))
            self._history={}
            self._stamp=stamp
        return regime,self._sessions
    def prepare(self,symbol,stamp,sessions,regime):
        if stamp!=self._stamp or tuple(sessions)!=self._sessions:
            raise ValueError("Decision context mismatch")
        if symbol not in self._history:
            self._history[symbol]=prepare_history(self.context,symbol,stamp,sessions,regime,index=self.index)
        return deepcopy(self._history[symbol])

class HistoricalFactors:
    def __init__(self,context,*,decision_context=None):
        self._decision=decision_context or SharedDecisionContext(context)
        if self._decision.context is not context: raise ValueError('Snapshot context mismatch')
        self._regime=self._decision.regime
        self._context=context
        self._index=self._decision.index
        self._prepared=None

    def evaluate(self,symbol,as_of):
        select_symbols([symbol])
        stamp=timestamp(as_of)
        regime,sessions=self._decision.decision(stamp)
        out=dict(symbol=symbol,as_of=stamp.isoformat(),manifest_id=self._context.manifest_id,
            status="unavailable",factors=None,relative_strength=None,signal_eligible=False,
            execution_eligible=False,point_in_time_verified=False,execution_price_verified=False)
        cal=self._regime._cal
        if not sessions or not regime["decision_session"] or stamp!=cal.session_close(sessions[-1]):
            return dict(out,reason="NOT_DECISION_CLOSE")
        if regime["research_regime"] is None:
            return dict(out,reason="REGIME_UNAVAILABLE")
        p=self._decision.prepare(symbol,stamp,sessions,regime)
        self._prepared=(symbol,stamp,deepcopy(p))
        if p["status"]!="research_only":
            return dict(out,reason=p["reason"])
        f=compute_factors(symbol,p["history"],now=stamp)
        if f["status"]!="research_only":
            return dict(out,reason=f.get("reason","FACTOR_UNAVAILABLE"))
        rs=relative_strength(f,p["benchmarks"])
        if rs is None:
            return dict(out,reason="RELATIVE_STRENGTH_UNAVAILABLE")
        return dict(out,status="research_only",factors=f["factors"],relative_strength=rs,
            quality=f["quality"],rows=f["rows"],latest_date=f["latest_date"],
            return20_start=f["return20_start"],price_basis="provider_adj_close_scaled_ohlc")
