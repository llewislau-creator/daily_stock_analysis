"""ATI research quality assessment; never certifies unverified source evidence."""
from datetime import datetime, date, timezone
from math import isfinite
import re

def assess_daily_history(rows, adjustment=None, synthesized=None, *, now=None, price_only=False):
    now = now or datetime.now(timezone.utc)
    checks = {}
    dates = []
    invalid = 0
    for row in rows:
        try:
            d = row["date"]
            if not isinstance(d, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
                raise ValueError("date")
            dates.append(date.fromisoformat(d))
            values = [row[k] for k in (("open", "high", "low", "close") if price_only else ("open", "high", "low", "close", "volume"))]
            if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and isfinite(v) for v in values):
                raise ValueError("numeric")
            o,h,l,c = values[:4]
            if min(o,h,l,c) <= 0 or (not price_only and values[4] < 0) or h < max(o,l,c) or l > min(o,c):
                raise ValueError("OHLCV")
        except (ValueError, TypeError, KeyError, OverflowError):
            invalid += 1
    checks["ohlcv"] = "pass" if rows and not invalid and synthesized is False else "fail" if invalid or not rows or synthesized is True else "unknown"
    checks["duplicates"] = "pass" if rows and len(dates)==len(rows) and len(set(dates))==len(dates) else "fail"
    checks["ordering"] = "pass" if dates and dates==sorted(dates) else "fail"
    checks["adjustment_basis"] = "pass" if adjustment in ("forward","backward","unadjusted") else "unknown"
    checks["price_consistency"] = "unknown"
    missing = []
    unexpected = []
    expected_latest = None
    checks.update(exchange_calendar="unknown", freshness="unknown", missing_sessions="unknown")
    try:
        import exchange_calendars as xc
        import pandas as pd
        cal = xc.get_calendar("XNYS")
        stamp = pd.Timestamp(now)
        if stamp.tzinfo is None:
            raise ValueError("timezone required")
        stamp = stamp.tz_convert("UTC")
        today = stamp.tz_convert("America/New_York").date()
        recent = cal.sessions_in_range(pd.Timestamp(today)-pd.Timedelta(days=14), pd.Timestamp(today))
        completed = [s for s in recent if cal.session_close(s)<=stamp]
        expected_latest = completed[-1].date()
        if dates:
            checks["freshness"] = "pass" if max(dates)==expected_latest else "fail"
            sessions = cal.sessions_in_range(pd.Timestamp(min(dates)), pd.Timestamp(max(max(dates),expected_latest)))
            expected = {s.date() for s in sessions if cal.session_close(s)<=stamp}
            missing = sorted(expected-set(dates))
            unexpected = sorted(set(dates)-expected)
            checks["exchange_calendar"] = "fail" if unexpected else "pass"
            checks["missing_sessions"] = "fail" if missing else "pass"
    except Exception:
        checks.update(exchange_calendar="unknown", freshness="unknown", missing_sessions="unknown")
    status = "fail" if "fail" in checks.values() else "unverified" if "unknown" in checks.values() else "pass"
    return {"version":"1", "status":status, "signal_eligible":status=="pass", "checks":checks,
            "rows":len(rows), "invalid_rows":invalid, "latest_date":max(dates).isoformat() if dates else None,
            "expected_latest_date":expected_latest.isoformat() if expected_latest else None,
            "missing_sessions":[d.isoformat() for d in missing], "unexpected_sessions":[d.isoformat() for d in unexpected],
            "price_adjustment":adjustment, "ohlc_synthesized":synthesized,
            "calendar":"XNYS", "checked_at":now.isoformat(),
            "limitations":["Coverage starts at first returned bar; requested lookback is not certified.", "Independent same-session price comparison is not configured."]}
