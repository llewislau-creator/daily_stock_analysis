"""Market overview metrics, not a trading signal."""
from math import fsum, isfinite
from datetime import datetime, date, timezone
from src.services.ati_data_quality import assess_daily_history

BENCHMARKS = {"SPY":"SPY", "QQQ":"QQQ", "IWM":"IWM", "VIX":"^VIX"}

def assess_vix(rows, adjustment, synthesized, *, now=None):
    """Validate VIX prices on the equity-session comparison grid only."""
    import exchange_calendars as xc
    import pandas as pd
    now = now or datetime.now(timezone.utc)
    cal = xc.get_calendar("XNYS")
    stamp = pd.Timestamp(now).tz_convert('UTC')
    today = stamp.tz_convert('America/New_York').date()
    aligned, excluded, incomplete = [], [], []
    invalid = 0
    dates = []
    for row in rows:
        try:
            d = date.fromisoformat(row["date"])
            if d.isoformat() != row["date"]:
                raise ValueError("date")
            dates.append(d)
            o,h,l,c = [row[k] for k in ("open","high","low","close")]
            if not all(isinstance(v,(int,float)) and not isinstance(v,bool) and isfinite(v) and v>0 for v in (o,h,l,c)) or h<max(o,l,c) or l>min(o,c):
                raise ValueError("OHLC")
            if d > today:
                raise ValueError('future date')
            if cal.is_session(pd.Timestamp(d)):
                if d == today and cal.session_close(pd.Timestamp(d)) > stamp:
                    incomplete.append(row['date'])
                else:
                    aligned.append(row)
            elif d.weekday()<5 and d < pd.Timestamp(now).tz_convert("America/New_York").date():
                excluded.append(row["date"])
            else:
                raise ValueError("unexpected date")
        except (ValueError,TypeError,KeyError,OverflowError):
            invalid += 1
    # The shared checker accepts an explicit price-only profile; no volume is imputed.
    quality = assess_daily_history(aligned, adjustment, synthesized, now=now, price_only=True)
    quality["checks"]["ohlcv"] = "fail" if invalid or synthesized is not False else quality["checks"]["ohlcv"]
    if len(set(dates)) != len(dates):
        quality["checks"]["duplicates"] = "fail"
    if dates != sorted(dates):
        quality["checks"]["ordering"] = "fail"
    quality["invalid_rows"] = invalid + quality["invalid_rows"]
    quality["raw_rows"] = len(rows)
    quality["excluded_non_equity_sessions"] = excluded
    quality["excluded_incomplete_sessions"] = incomplete
    quality["limitations"].append("Current unfinished XNYS session excluded from VIX comparison metrics.")
    quality["volume_applicable"] = False
    quality["calendar"] = "XNYS comparison grid (not Cboe publication calendar)"
    quality["limitations"].append("VIX metrics exclude non-XNYS sessions; Cboe publication calendar is not independently verified. Volume is not applicable.")
    quality["status"] = "fail" if "fail" in quality["checks"].values() else "unverified"
    quality["signal_eligible"] = False
    return aligned, quality

def summarize_market(symbol, result, *, now=None):
    rows = result.get("data", [])
    if symbol == "VIX":
        rows, quality = assess_vix(rows, result.get("price_adjustment"), result.get("ohlc_synthesized"), now=now)
    else:
        quality = assess_daily_history(rows, result.get("price_adjustment"), result.get("ohlc_synthesized"), now=now)
    checks = quality["checks"]
    required = ("ohlcv", "duplicates", "ordering", "exchange_calendar",
                "freshness", "missing_sessions", "adjustment_basis")
    usable = all(checks[k] == "pass" for k in required)
    out = dict(symbol=symbol, ticker=BENCHMARKS[symbol], rows=len(rows),
               data_source=result.get("data_source"),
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
    if len(closes) >= 21:
        out["return20"] = (closes[-1]/closes[-21]-1)*100
        out["return20_start"] = rows[-21]["date"]
    return out

def get_market_snapshot(symbol):
    from src.services.stock_service import StockService
    if symbol != "VIX":
        result = StockService().get_history_data(BENCHMARKS[symbol], period="daily", days=365, require_completed_sessions=True)
        return summarize_market(symbol, result)
    from src.services import ati_vix_provider
    try:
        result = StockService().get_history_data(BENCHMARKS[symbol], period="daily", days=365, require_completed_sessions=True)
        primary = summarize_market(symbol, result)
        reason = "quality_failed"
    except Exception:
        primary = summarize_market(symbol, {})
        reason = "request_or_validation_failed"
    if primary["status"] == "research_only" and primary["rows"] >= 200:
        return primary
    if not ati_vix_provider.enabled():
        return primary
    try:
        expected = assess_daily_history([])["expected_latest_date"]
        fallback = ati_vix_provider.fallback_snapshot(summarize_market, expected)
        if fallback["status"] == "research_only" and fallback["rows"] >= 200 and fallback["latest_date"] == expected:
            fallback["fallback_reason"] = reason
            return fallback
        primary["fallback_status"] = "quality_failed"
    except Exception:
        primary["fallback_status"] = "request_or_validation_failed"
    primary["status"] = "unavailable"
    primary["signal_eligible"] = False
    return primary
