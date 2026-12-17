"""Research-only aggregation of validated US daily bars."""
from datetime import date, datetime, timedelta, timezone
from calendar import monthrange
from math import fsum
from src.services.ati_data_quality import assess_daily_history

def aggregate_history(rows, period, adjustment=None, synthesized=None, *, now=None):
    """Return observed bars with explicit calendar completeness; never enable signals."""
    import exchange_calendars as xc
    import pandas as pd
    if period not in ("daily", "weekly", "monthly"):
        raise ValueError("unsupported period")
    now = now or datetime.now(timezone.utc)
    quality = assess_daily_history(rows, adjustment, synthesized, now=now)
    checks = quality["checks"]
    if any(checks[k] != "pass" for k in ("ohlcv", "duplicates", "ordering", "exchange_calendar")):
        raise ValueError("daily input failed structural or calendar validation")
    stamp = pd.Timestamp(now).tz_convert("UTC")
    cal = xc.get_calendar("XNYS")
    groups = {}
    for row in rows:
        d = date.fromisoformat(row["date"])
        if period == "weekly":
            start = d - timedelta(days=d.weekday())
            end = start + timedelta(days=4)
        elif period == "monthly":
            start = d.replace(day=1)
            end = d.replace(day=monthrange(d.year,d.month)[1])
        else:
            start = end = d
        groups.setdefault((start,end), []).append(row)
    bars = []
    for (start,end), group in groups.items():
        sessions = cal.sessions_in_range(pd.Timestamp(start),pd.Timestamp(end))
        expected = {s.date().isoformat() for s in sessions}
        completed = {s.date().isoformat() for s in sessions if cal.session_close(s)<=stamp}
        observed = {r["date"] for r in group}
        missing = sorted(completed-observed)
        bars.append(dict(date=group[-1]["date"], period_start=start.isoformat(),
            period_end=end.isoformat(), last_trade_date=group[-1]["date"],
            open=group[0]["open"], high=max(r["high"] for r in group),
            low=min(r["low"] for r in group), close=group[-1]["close"],
            volume=fsum(r["volume"] for r in group),
            observed_sessions=len(observed), expected_sessions=len(expected),
            missing_sessions=missing, is_complete=bool(expected) and observed==expected and completed==expected))
    return dict(period=period, data=bars, price_adjustment=adjustment,
                data_quality=quality, signal_eligible=False, calendar="XNYS")
