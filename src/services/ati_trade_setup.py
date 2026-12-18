"""Hypothetical long-side scenarios, never orders or executable signals."""
from datetime import datetime, timezone
from math import isfinite, isclose
from src.services.ati_strategy_engine import evaluate_strategies
from src.services.ati_scanner_factors import compute_factors

VERSION="1.1"

def evaluate_trade_setups(symbol, history, benchmarks, regime, *, now=None):
    now=now or datetime.now(timezone.utc)
    analysis=evaluate_strategies(symbol,history,benchmarks,regime,now=now)
    out=dict(version=VERSION,symbol=symbol,status=analysis["status"],signal_eligible=False,
             analysis=analysis,setups=[],limitations=[
             "Hypothetical adjusted-price scenarios, not executable quotes.",
             "Uncalibrated ATR/structure rules and 2R/3R targets; no fill, fee, slippage or profitability model."])
    if analysis["status"]!="research_only":
        return out
    f=compute_factors(symbol,history,now=now)["factors"]
    p,atr=f["close"],f["atr14"]
    rows=history["data"]
    low10=min(float(r["low"]) for r in rows[-10:])
    for s in analysis["strategies"]:
        for mode in ("short_term","swing"):
            item=dict(strategy=s["strategy"],mode=mode,status="UNAVAILABLE",levels=None,signal_eligible=False)
            out["setups"].append(item)
            if s[mode]!="ALIGNED":
                item["status"]=s[mode]
                continue
            if s["status"] not in ("READY","TRIGGERED") or not isfinite(atr) or atr<=0:
                continue
            name=s["strategy"]; metrics=s["metrics"]
            pivot=metrics.get("pivot",metrics.get("high20",metrics.get("prior_upper")))
            if name in ("vcp_breakout","volume_breakout","turtle_donchian","bollinger_squeeze"):
                if pivot is None or not isfinite(pivot) or pivot<=0:
                    continue
                entry=max(p,pivot)
                if entry>pivot*1.05 and not isclose(entry,pivot*1.05,rel_tol=1e-14,abs_tol=0.0):
                    item["status"]="EXTENDED"
                    continue
            else:
                entry=p
            upper=entry+.25*atr
            stop=entry-2*atr if name=="turtle_donchian" else min(low10-.1*atr,entry-1.5*atr)
            risk=upper-stop
            if not all(isfinite(x) for x in (entry,upper,stop,risk)) or not 0<stop<entry<=upper or risk<=0:
                continue
            if risk/upper>.10 and not isclose(risk/upper,.10,rel_tol=0.0,abs_tol=1e-14):
                item["status"]="RISK_TOO_WIDE"
                continue
            target1=upper+2*risk
            target2=upper+3*risk
            if not all(isfinite(x) for x in (target1,target2)):
                continue
            item.update(status="RESEARCH_SCENARIO",levels=dict(entry_low=entry,entry_high=upper,
                        stop_loss=stop,target1=target1,target2=target2,risk_per_share=risk,
                        risk_pct=100*risk/upper,rr1=2.0,rr2=3.0,
                        invalidation="Price at or below stop, or market/timeframe alignment lost",
                        price_adjustment=history.get("price_adjustment")))
    out["latest_date"]=analysis["latest_date"]
    return out
