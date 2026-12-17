"""Market overview metrics, not a trading signal."""
from math import fsum
from src.services.ati_data_quality import assess_daily_history

BENCHMARKS = {"SPY":"SPY", "QQQ":"QQQ", "IWM":"IWM", "VIX":"^VIX"}

def summarize_market(symbol, result, *, now=None):
    rows = result.get("data", [])
    quality = assess_daily_history(rows, result.get("price_adjustment"),
                                   result.get("ohlc_synthesized"), now=now)
    checks = quality["checks"]
    required = ("ohlcv", "duplicates", "ordering", "exchange_calendar",
                "freshness", "missing_sessions", "adjustment_basis")
    usable = all(checks[k] == "pass" for k in required)
    out = dict(symbol=symbol, ticker=BENCHMARKS[symbol], rows=len(rows),
               latest_date=quality["latest_date"], quality=quality,
               close=None, change_percent=None, ma20=None, ma50=None, ma200=None,
               status="research_only" if usable else "unavailable",
               signal_eligible=False)
    if not usable:
        return out
    closes = [r["close"] for r in rows]
    out["close"] = closes[-1]
    if len(closes) >= 2:
        out["change_percent"] = (closes[-1]/closes[-2]-1)*100
    for n in (20,50,200):
        if len(closes) >= n:
            out["ma"+str(n)] = fsum(closes[-n:])/n
    return out

def get_market_snapshot(symbol):
    from src.services.stock_service import StockService
    result = StockService().get_history_data(BENCHMARKS[symbol], period="daily", days=365)
    return summarize_market(symbol, result)
