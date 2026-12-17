"""Uncalibrated long-side research ranking; never authorizes trading."""
from math import isfinite
from src.services.ati_scanner_factors import relative_strength, REQUIRED
from src.services.ati_stock_universe import select_symbols

WEIGHTS = dict(trend=25, relative_strength=25, momentum=20, volume=15, market_regime=10, volatility=5)

def number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and isfinite(x)

def clamp(x):
    return max(0.0, min(1.0, x))

def rank_stock(stock, benchmarks, regime):
    out = dict(symbol=stock.get("symbol"), status="unavailable", score=None,
               components={}, signal_eligible=False, version="1")
    try:
        select_symbols([stock["symbol"]])
        if stock["status"] != "research_only" or stock["signal_eligible"] is not False:
            raise ValueError("Stock unavailable")
        q = stock["quality"]
        if q["status"] == "fail" or any(q["checks"].get(k) != "pass" for k in REQUIRED) or stock["rows"] < 200:
            raise ValueError("Stock quality gate")
        rs = relative_strength(stock, benchmarks)
        if rs is None or not all(number(x) for x in rs.values()):
            raise ValueError("Relative strength unavailable")
        if (regime["version"] != "1" or regime["regime"] != "UNVERIFIED" or regime["signal_eligible"] is not False
            or regime.get("latest_date") != stock["latest_date"] or not number(regime["score"])
            or not 0 <= regime["score"] <= 100 or regime["research_regime"] not in
            ("STRONG_BULL","BULL","NEUTRAL","BEAR","HIGH_RISK") or regime.get("missing_benchmarks")):
            raise ValueError("Market regime unavailable")
        f = stock["factors"]
        keys = ("close","ma20","ma50","ma200","rsi14","macd_bar","roc20","rvol20","adv20_estimate","atr_pct")
        if not all(number(f[k]) for k in keys) or min(f[k] for k in ("close","ma20","ma50","ma200")) <= 0:
            raise ValueError("Invalid factors")
        if not 0 <= f["rsi14"] <= 100 or min(f["rvol20"],f["adv20_estimate"],f["atr_pct"]) < 0:
            raise ValueError("Invalid factor ranges")
        trend = sum(1 if f["close"] > f[k] else .5 if f["close"] == f[k] else 0 for k in ("ma20","ma50","ma200")) / 3
        strength = sum(clamp(.5 + x/20) for x in rs.values()) / 2
        momentum = (clamp(f["roc20"]/20) + clamp((f["rsi14"]-40)/30) + (1 if f["macd_bar"]>0 else 0))/3
        volume = clamp((f["rvol20"]-.5)/1.5) if f["roc20"] > 0 else 0
        market = 0 if regime["research_regime"] == "HIGH_RISK" else regime["score"]/100
        volatility = clamp((8-f["atr_pct"])/6)
        raw = dict(trend=trend,relative_strength=strength,momentum=momentum,volume=volume,market_regime=market,volatility=volatility)
        components = {k:round(raw[k]*w,4) for k,w in WEIGHTS.items()}
        return dict(out,status="research_only",score=round(sum(components.values()),4),components=components,
                    relative_strength=rs,latest_date=stock["latest_date"],research_regime=regime["research_regime"],
                    limitations=["Uncalibrated long-side heuristic; not a buy signal.","Independent prices not certified."])
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError) as exc:
        return dict(out,reason=str(exc))

def rank_stocks(stocks, benchmarks, regime):
    select_symbols([s["symbol"] for s in stocks])
    results = [rank_stock(s,benchmarks,regime) for s in stocks]
    ranked = sorted((r for r in results if r["status"]=="research_only"),key=lambda r:(-r["score"],r["symbol"]))
    return dict(version="1",weights=WEIGHTS.copy(),signal_eligible=False,
                ranked=[dict(r,rank=i+1) for i,r in enumerate(ranked)],
                unavailable=[r for r in results if r["status"]!="research_only"])
