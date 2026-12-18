"""Read-only XNYS comparison-grid audit; not exchange or vendor certification."""
from collections import Counter
from src.services.ati_snapshot_reader import read_manifest, day
from src.services.ati_point_in_time import calendar, timestamp

def align_rows(symbol, rows, bounds, as_of):
    stamp = timestamp(as_of)
    local = stamp.tz_convert("America/New_York").date()
    if not day(bounds["warmup"]) <= local <= day(bounds["end"]):
        raise ValueError("Cutoff outside snapshot window")
    cal = calendar(bounds)
    expected = [s.date().isoformat() for s in cal.sessions_in_range(bounds["warmup"], bounds["end"]) if cal.session_close(s) <= stamp]
    expected_set = set(expected)
    # Only inspect dates visible at the cutoff; non-grid dates on the current
    # local day are not assumed completed.
    visible = [dict(r) for r in rows if day(bounds["warmup"]) <= day(r["date"]) <= local and (r["date"] in expected_set or (day(r["date"]) < local and not cal.is_session(r["date"])))]
    dates = [r["date"] for r in visible]
    observed = set(dates)
    aligned = observed & expected_set
    extra = sorted(observed - expected_set)
    duplicates = sorted(d for d, count in Counter(dates).items() if count > 1)
    ordered = dates == sorted(dates)
    missing = sorted(expected_set - aligned)
    first = min(aligned) if aligned else None
    last = max(aligned) if aligned else None
    pre = [d for d in missing if first is None or d < first]
    internal = [d for d in missing if first is not None and first < d < last]
    trailing = [d for d in missing if last is not None and d > last]
    span = [d for d in expected if first is not None and first <= d <= last]
    # VIX extra weekdays are recorded as comparison-grid differences, not
    # certified Cboe holidays. Weekend extras remain anomalies.
    tolerated = [d for d in extra if symbol == "VIX" and day(d).weekday() < 5]
    unexpected = sorted(set(extra) - set(tolerated))
    status = ("invalid" if duplicates or not ordered or unexpected else
              "no_coverage" if not aligned else
              "coverage_gap" if missing else "research_only")
    usable = [r for r in visible if r["date"] in expected_set] if status != "invalid" else []
    return {"version":"1","symbol":symbol,"as_of":stamp.isoformat(),
            "status":status,"expected_sessions":len(expected),
            "observed_sessions":len(aligned),"visible_rows":len(visible),
            "first_observed":first,"last_observed":last,
            "missing_sessions":missing,"pre_coverage_sessions":pre,
            "internal_gap_sessions":internal,"trailing_gap_sessions":trailing,
            "extra_sessions":extra,"comparison_grid_exclusions":tolerated,
            "unexpected_sessions":unexpected,"duplicate_sessions":duplicates,
            "ordered":ordered,"coverage_ratio":len(aligned)/len(expected) if expected else None,
            "observed_span_coverage_ratio":len(aligned)/len(span) if span else None,
            "rows":usable,"imputed_rows":0,"signal_eligible":False,
            "point_in_time_verified":False,"calendar":"XNYS",
            "exchange_calendar_verified":False}

def audit_manifest(manifest, as_of, *, path=None):
    snapshots = read_manifest(manifest, **({} if path is None else {"path":path}))
    stamp = timestamp(as_of)
    reports = {s:align_rows(s,v["rows"],manifest["bounds"],stamp) for s,v in snapshots.items()}
    return {"version":"1","as_of":stamp.isoformat(),"reports":reports,
            "signal_eligible":False,"point_in_time_verified":False}
