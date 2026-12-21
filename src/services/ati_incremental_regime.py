"""Forward-only bounded-window historical regime replay."""
from collections import deque
from copy import deepcopy
from src.services.ati_historical_regime import BENCHMARKS, HistoricalRegime, _metrics
from src.services.ati_market_regime import classify_market
from src.services.ati_point_in_time import timestamp, _daily_schedule
from src.services.ati_snapshot_reader import day

class IncrementalRegime:
    def __init__(self,context):
        self._reference=HistoricalRegime(context)
        self._context=context
        self._bounds=context._bounds
        self._schedule=_daily_schedule(self._reference._cal,self._bounds["warmup"],self._bounds["end"])
        self._cursor=0
        self._stamp=None
        self._failed=False
        self._expected=deque(maxlen=200)
        self._index={}
        self._windows={}
        self._counts={}
        self._fallback=False
        for symbol in BENCHMARKS:
            snap=context._snapshots.get(symbol)
            if snap is None: continue
            rows=snap["rows"]
            dates=[r["date"] for r in rows]
            if dates!=sorted(set(dates)):
                self._fallback=True
            self._index[symbol]={r["date"]:r for r in rows}
            self._windows[symbol]=deque(maxlen=200)
            self._counts[symbol]=0

    def advance(self,as_of):
        if self._failed: raise RuntimeError("Replay failed")
        stamp=timestamp(as_of)
        local=stamp.tz_convert("America/New_York").date()
        if not day(self._bounds["start"])<=local<=day(self._bounds["end"]):
            raise ValueError("Outside decision window")
        if self._stamp is not None and stamp<self._stamp:
            raise ValueError("Reverse replay")
        try:
            if self._fallback:
                result=self._reference.evaluate(stamp)
            else:
                while self._cursor<len(self._schedule) and self._schedule[self._cursor][1]<=stamp:
                    session=self._schedule[self._cursor][0].date().isoformat()
                    self._expected.append(session)
                    for symbol,index in self._index.items():
                        if session in index:
                            self._windows[symbol].append(index[session])
                            self._counts[symbol]+=1
                    self._cursor+=1
                expected=list(self._expected)
                snapshots={}
                for symbol,window in self._windows.items():
                    m=_metrics(symbol,list(window),expected)
                    m["rows"]=self._counts[symbol]
                    snapshots[symbol]=m
                result=classify_market(snapshots)
                result.update(as_of=stamp.isoformat(),manifest_id=self._context.manifest_id,
                    benchmarks=snapshots,decision_session=bool(expected and expected[-1]==local.isoformat()),
                    point_in_time_verified=False,execution_eligible=False,execution_price_verified=False)
            self._stamp=stamp
            return deepcopy(result)
        except Exception:
            self._failed=True
            raise
