"""Deterministic research factors; no orders or LLM calls."""
from math import isfinite
import pandas as pd
from src.utils.rsi import wilder_rsi
from src.services.ati_data_quality import assess_daily_history
from src.services.ati_stock_universe import select_symbols

REQUIRED = ("ohlcv","duplicates","ordering","adjustment_basis","exchange_calendar","freshness","missing_sessions")

def compute_factors(symbol, result, *, now=None):
    select_symbols([symbol])
    rows = result.get("data", [])
    quality = assess_daily_history(rows, result.get("price_adjustment"), result.get("ohlc_synthesized"), now=now)
    out = dict(symbol=symbol, status="unavailable", signal_eligible=False, quality=quality, rows=len(rows), factors=None)
    if quality["status"] == "fail" or any(quality["checks"].get(k)!="pass" for k in REQUIRED):
        return dict(out, reason="Quality gate")
    if len(rows)<200:
        return dict(out, reason="Insufficient history")
    df = pd.DataFrame(rows)
    c,h,l,v = (df[k].astype(float) for k in ("close","high","low","volume"))
    base = float(v.iloc[-21:-1].mean())
    if base<=0:
        return dict(out, reason="Invalid volume baseline")
    # Match DSA StockTrendAnalyzer MACD convention; do not generate its buy signal.
    dif = c.ewm(span=12,adjust=False).mean()-c.ewm(span=26,adjust=False).mean()
    dea = dif.ewm(span=9,adjust=False).mean()
    tr = pd.concat([h-l,(h-c.shift()).abs(),(l-c.shift()).abs()],axis=1).max(axis=1)
    atr = float(tr.iloc[1:15].mean())
    for value in tr.iloc[15:]:
        atr = (atr*13+float(value))/14
    f = dict(close=float(c.iloc[-1]), ma20=float(c.tail(20).mean()), ma50=float(c.tail(50).mean()),
             ma200=float(c.tail(200).mean()), rsi14=float(wilder_rsi(c,14,fill_warmup=False).iloc[-1]),
             macd_dif=float(dif.iloc[-1]), macd_dea=float(dea.iloc[-1]),
             macd_bar=float(2*(dif.iloc[-1]-dea.iloc[-1])), roc20=float((c.iloc[-1]/c.iloc[-21]-1)*100),
             rvol20=float(v.iloc[-1]/base), adv20_estimate=float((c*v).tail(20).mean()),
             atr14=atr, atr_pct=float(atr/c.iloc[-1]*100))
    if not all(isfinite(x) for x in f.values()):
        return dict(out, reason="Non-finite factors")
    return dict(out,status="research_only",factors=f,latest_date=rows[-1]["date"],
                return20_start=rows[-21]["date"],price_adjustment=result.get("price_adjustment"),
                limitations=["ADV20 is estimated using supplied adjusted prices and volume.","Independent prices not certified."])

def relative_strength(stock, benchmarks):
    if stock.get("status")!="research_only" or stock.get("signal_eligible") is not False:
        return None
    values = {}
    for symbol in ("SPY","QQQ"):
        b = benchmarks.get(symbol,{})
        q = b.get("quality",{})
        if (b.get("symbol")!=symbol or b.get("status")!="research_only" or b.get("signal_eligible") is not False
            or q.get("status")=="fail" or any(q.get("checks",{}).get(k)!="pass" for k in REQUIRED)
            or b.get("latest_date")!=stock.get("latest_date") or b.get("return20_start")!=stock.get("return20_start")
            or q.get("price_adjustment")!=stock.get("price_adjustment")):
            return None
        r = b.get("return20")
        if not isinstance(r,(int,float)) or isinstance(r,bool) or not isfinite(r):
            return None
        values["rs20_"+symbol.lower()] = stock["factors"]["roc20"]-r
    return values

def get_stock_factors(symbol):
    select_symbols([symbol])
    from src.services.stock_service import StockService
    return compute_factors(symbol,StockService().get_history_data(symbol,period="daily",days=365))
