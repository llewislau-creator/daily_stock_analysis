"""ATI research-only timeframe confirmation; incomplete periods never enter indicators."""
import math
from datetime import date, timedelta
from src.services.ati_timeframes import aggregate_history

VERSION = "1"
REQUIRED = ("ohlcv","duplicates","ordering","adjustment_basis","exchange_calendar","freshness","missing_sessions")

def evaluate_timeframes(history, *, now=None):
    out = dict(version=VERSION,status="unavailable",signal_eligible=False,
               short_term="UNAVAILABLE",swing="UNAVAILABLE",periods={})
    try:
        for period, windows in (("daily",(5,20)),("weekly",(5,10)),("monthly",(3,6))):
            result = aggregate_history(history["data"],period,history.get("price_adjustment"),
                                       history.get("ohlc_synthesized"),now=now)
            quality = result["data_quality"]
            if quality.get("status")=="fail" or any(quality["checks"].get(k)!="pass" for k in REQUIRED):
                return dict(out,reason="Daily quality gate")
            bars = result["data"]
            complete = [b for b in bars if b["is_complete"]]
            fast,slow = windows
            item = dict(status="UNAVAILABLE",complete_bars=len(complete),
                        excluded_bars=len(bars)-len(complete),fast_window=fast,slow_window=slow,
                        signal_eligible=False)
            out["periods"][period] = item
            if len(complete)<slow:
                continue
            tail=complete[-slow:]
            # Only boundary periods may be incomplete; reject interior gaps.
            indices=[i for i,b in enumerate(bars) if b["is_complete"]][-slow:]
            if indices[-1]-indices[0]!=slow-1:
                continue
            closes=[float(b["close"]) for b in tail]
            if not all(math.isfinite(x) and x>0 for x in closes):
                continue
            a=math.fsum(closes[-fast:])/fast
            b=math.fsum(closes)/slow
            p=closes[-1]
            state="BULLISH" if p>a>b else "BEARISH" if p<a<b else "MIXED"
            item.update(status=state,latest_date=tail[-1]["date"],close=p,fast_ma=a,slow_ma=b)
        d,w,m=(out["periods"][p]["status"] for p in ("daily","weekly","monthly"))
        def combine(*states):
            if "UNAVAILABLE" in states:
                return "UNAVAILABLE"
            if all(s=="BULLISH" for s in states):
                return "ALIGNED"
            if "BEARISH" in states:
                return "RESTRICTED"
            return "MIXED"
        out.update(status="research_only",short_term=combine(d,w),swing=combine(d,w,m),
                   latest_date=history["data"][-1]["date"],
                   limitations=["Uncalibrated moving-average confirmation; completed XNYS periods only.",
                                "Independent price consistency not certified; no execution authorization."])
        return out
    except (ValueError,TypeError,KeyError,IndexError,OverflowError):
        return dict(out,reason="Invalid timeframe input")
