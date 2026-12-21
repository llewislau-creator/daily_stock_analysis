"""Experimental bounded-window indicators. Not used for strategy decisions."""
from collections import deque
from math import fsum,isfinite
from copy import deepcopy
import pandas as pd
from src.utils.rsi import wilder_rsi

class RollingIndicators:
    def __init__(self):
        self._rows=deque(maxlen=252)
    def reset(self):
        self._rows.clear()
    def append(self,row):
        r={k:float(row[k]) for k in ("close","high","low","volume")}
        if not all(isfinite(x) for x in r.values()) or not 0<r["low"]<=r["close"]<=r["high"] or r["volume"]<0:
            raise ValueError("Invalid indicator row")
        self._rows.append(r)
    def factors(self):
        if len(self._rows)<200: return None
        c,h,l,v=([r[k] for r in self._rows] for k in ("close","high","low","volume"))
        base=fsum(v[-21:-1])/20
        if base<=0: return None
        # Re-seed recursive indicators on each bounded window, exactly as reference.
        e12=e26=c[0]; dea=0.0
        for p in c[1:]:
            e12=(1-2/13)*e12+2/13*p
            e26=(1-2/27)*e26+2/27*p
            dif=e12-e26
            dea=.8*dea+.2*dif
        tr=[max(h[i]-l[i],abs(h[i]-c[i-1]),abs(l[i]-c[i-1])) for i in range(1,len(c))]
        atr=fsum(tr[:14])/14
        for x in tr[14:]: atr=(atr*13+x)/14
        dif=e12-e26
        f=dict(close=c[-1],ma20=fsum(c[-20:])/20,ma50=fsum(c[-50:])/50,ma200=fsum(c[-200:])/200,
            rsi14=float(wilder_rsi(pd.Series(c),14,fill_warmup=False).iloc[-1]),
            macd_dif=dif,macd_dea=dea,macd_bar=2*(dif-dea),roc20=(c[-1]/c[-21]-1)*100,
            rvol20=v[-1]/base,adv20_estimate=fsum(a*b for a,b in zip(c[-20:],v[-20:]))/20,
            atr14=atr,atr_pct=atr/c[-1]*100)
        return f if all(isfinite(x) for x in f.values()) else None

class IncrementalFactors:
    """Sequential close cursor; reference quality gate remains authoritative."""
    def __init__(self,context,*,decision_context=None):
        from src.services.ati_historical_factors import HistoricalFactors
        self._reference=HistoricalFactors(context,decision_context=decision_context)
        self._states={}
        self._last={}
        self._stamp=None
    def advance(self,symbol,as_of):
        from src.services.ati_point_in_time import timestamp,completed_sessions
        from src.services.ati_historical_factors import prepare_history
        from src.services.ati_scanner_factors import relative_strength
        from math import isclose
        stamp=timestamp(as_of)
        if self._stamp is not None and stamp<self._stamp: raise ValueError("Reverse cursor")
        ref=self._reference.evaluate(symbol,stamp)
        self._stamp=stamp
        if ref["status"]!="research_only":
            self._states.pop(symbol,None); self._last.pop(symbol,None)
            return ref
        engine=self._reference
        if engine._prepared is None or engine._prepared[:2]!=(symbol,stamp):
            raise AssertionError("Prepared history identity")
        p=engine._prepared[2]
        rows=p["history"]["data"]
        state=self._states.setdefault(symbol,RollingIndicators())
        previous=self._last.get(symbol)
        if previous==rows[:-1] or (len(rows)==252 and previous is not None and previous[1:]==rows[:-1]):
            state.append(rows[-1])
        elif previous!=rows:
            state.reset()
            for row in rows: state.append(row)
        self._last[symbol]=deepcopy(rows)
        f=state.factors()
        if f is None or f.keys()!=ref["factors"].keys() or any(not isclose(v,ref["factors"][k],rel_tol=1e-10,abs_tol=1e-9) for k,v in f.items()):
            raise AssertionError("Indicator parity: "+symbol+" "+stamp.isoformat())
        # Preserve exact reference values until strategy threshold parity is certified.
        return ref
