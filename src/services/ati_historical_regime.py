"""Historical research regime on pinned snapshots, not vendor PIT certification."""
from math import fsum
from copy import deepcopy
from src.services.ati_snapshot_reader import VerifiedSnapshotContext, day
from src.services.ati_point_in_time import calendar, timestamp, completed_sessions
from src.services.ati_corporate_actions import _audit_aligned
from src.services.ati_market_regime import classify_market, REQUIRED

BENCHMARKS=("SPY","QQQ","IWM","VIX")

def _metrics(symbol, rows, expected):
    out=dict(symbol=symbol,status="unavailable",rows=len(rows),signal_eligible=False)
    if len(expected)<200 or len(rows)<200:
        return out
    window=rows[-200:]
    if [r["date"] for r in window]!=list(expected[-200:]):
        return out
    audit=_audit_aligned(symbol,dict(rows=window,status="research_only",as_of=expected[-1]))
    if audit["issues"] or any(w["reason"]!="PRICE_DISCONTINUITY" or symbol!="VIX" for w in audit["warnings"]):
        return out
    # Match live adjusted equity close convention, without certifying vendor revisions.
    prices=[r["Close" if symbol=="VIX" else "Adj Close"] for r in window]
    out.update(status="research_only",latest_date=expected[-1],close=prices[-1],
        ma20=fsum(prices[-20:])/20,ma50=fsum(prices[-50:])/50,ma200=fsum(prices)/200,
        return20=(prices[-1]/prices[-21]-1)*100,return20_start=expected[-21],
        quality=dict(status="unverified",checks={**{k:"pass" for k in REQUIRED},"price_consistency":"unknown"}),
        price_basis="provider_index_close" if symbol=="VIX" else "provider_adj_close")
    return out

class HistoricalRegime:
    def __init__(self,context):
        if type(context) is not VerifiedSnapshotContext:
            raise ValueError("Verified snapshot context required")
        self._context=context
        self._cal=calendar(context._bounds)
        self._cached_stamp=None
        self._cached_result=None
    def evaluate(self,as_of):
        stamp=timestamp(as_of)
        if stamp==self._cached_stamp:
            return deepcopy(self._cached_result)
        b=self._context._bounds
        local=stamp.tz_convert("America/New_York").date()
        if not day(b["start"])<=local<=day(b["end"]):
            raise ValueError("Outside decision window")
        expected=tuple(s.date().isoformat() for s in completed_sessions(self._cal,b,stamp))
        allowed=set(expected)
        snapshots={}
        for symbol in BENCHMARKS:
            snap=self._context._snapshots.get(symbol)
            if snap is None: continue
            rows=[r for r in snap["rows"] if r["date"] in allowed]
            dates=[r["date"] for r in rows]
            if dates!=sorted(set(dates)): continue
            snapshots[symbol]=_metrics(symbol,rows,expected)
        result=classify_market(snapshots)
        result.update(as_of=stamp.isoformat(),manifest_id=self._context.manifest_id,
            benchmarks=snapshots,decision_session=bool(expected and expected[-1]==local.isoformat()),
            point_in_time_verified=False,execution_eligible=False,execution_price_verified=False)
        self._cached_result=deepcopy(result)
        self._cached_stamp=stamp
        return result
