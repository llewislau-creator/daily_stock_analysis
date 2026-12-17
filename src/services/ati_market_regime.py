"""Uncalibrated V1 research score; never authorizes trading."""
from math import isfinite

WEIGHTS = {"SPY":35,"QQQ":20,"IWM":15,"VIX":20,"relative_strength":10}
REQUIRED = ("ohlcv","duplicates","ordering","adjustment_basis","exchange_calendar","freshness","missing_sessions")

def classify_market(snapshots):
    out = dict(version="1", regime="UNVERIFIED", research_regime=None, score=None,
               factors={}, weights=WEIGHTS.copy(), signal_eligible=False,
               limitations=["Uncalibrated heuristic; no historical performance validation.",
                            "Independent prices and Cboe publication calendar not certified."])
    def number(x):
        return isinstance(x,(int,float)) and not isinstance(x,bool) and isfinite(x)
    try:
        for symbol in ("SPY","QQQ","IWM","VIX"):
            d=snapshots[symbol]
            if d["symbol"]!=symbol or d["status"]!="research_only" or d["rows"]<200:
                raise ValueError("Unavailable benchmark: "+symbol)
            q=d["quality"]
            if q["status"]=="fail" or any(q["checks"].get(k)!="pass" for k in REQUIRED):
                raise ValueError("Quality failure: "+symbol)
            if not all(number(d[k]) and d[k]>0 for k in ("close","ma20","ma50","ma200")):
                raise ValueError("Invalid metrics: "+symbol)
        equity=[snapshots[s] for s in ("SPY","QQQ","IWM")]
        dates={snapshots[s]["latest_date"] for s in ("SPY","QQQ","IWM","VIX")}
        if len(dates)!=1 or not next(iter(dates)):
            raise ValueError("Session mismatch")
        if len({d["return20_start"] for d in equity})!=1 or not equity[0]["return20_start"] or not all(number(d["return20"]) for d in equity):
            raise ValueError("Relative strength unavailable")
        factors={}
        for d in equity:
            factors[d["symbol"]]=sum(1 if d["close"]>d[k] else .5 if d["close"]==d[k] else 0 for k in ("ma20","ma50","ma200"))/3
        v=snapshots["VIX"]
        factors["VIX"]=((1 if v["close"]<20 else .5 if v["close"]<30 else 0)+(1 if v["close"]<v["ma50"] else .5 if v["close"]==v["ma50"] else 0))/2
        factors["relative_strength"]=sum(1 if d["return20"]>equity[0]["return20"] else .5 if d["return20"]==equity[0]["return20"] else 0 for d in equity[1:])/2
        score=sum(WEIGHTS[k]*v for k,v in factors.items())
        label="STRONG_BULL" if score>=80 else "BULL" if score>=60 else "NEUTRAL" if score>=40 else "BEAR" if score>=20 else "HIGH_RISK"
        if snapshots["VIX"]["close"]>=35:
            label="HIGH_RISK"
        out.update(score=round(score,4), research_regime=label, factors={k:round(v*WEIGHTS[k],4) for k,v in factors.items()}, latest_date=next(iter(dates)), risk_override=snapshots["VIX"]["close"]>=35)
    except (KeyError,TypeError,ValueError,AttributeError) as exc:
        out["reason"]="Missing, inconsistent or invalid benchmark inputs"
    return out
