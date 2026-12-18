"""Research eligibility only; never authorizes execution."""
from src.services.ati_snapshot_reader import read_manifest
from src.services.ati_point_in_time import calendar, timestamp, completed_sessions, _aggregate
from src.services.ati_calendar_alignment import align_rows
from src.services.ati_corporate_actions import _audit_aligned

BENCHMARKS = ("SPY", "QQQ", "IWM", "VIX")

def _historical_context(bounds, stamp):
    cal = calendar(bounds)
    expected = [s.date().isoformat() for s in completed_sessions(cal, bounds, stamp)]
    grid = [{"date":d,"Open":1,"High":1,"Low":1,"Close":1,"Volume":0} for d in expected]
    references = {name: _aggregate(grid, cal, stamp, name) for name in ("weekly", "monthly")}
    return cal, expected, references

def assess_symbol(symbol, rows, bounds, as_of):
    stamp = timestamp(as_of)
    return _assess_symbol(symbol, rows, bounds, stamp, _historical_context(bounds, stamp))

def _assess_symbol(symbol, rows, bounds, stamp, context):
    cal, expected, references = context
    alignment = align_rows(symbol, rows, bounds, stamp)
    audit = _audit_aligned(symbol, alignment)
    usable = audit["rows"]
    weekly = _aggregate(usable, cal, stamp, "weekly")
    monthly = _aggregate(usable, cal, stamp, "monthly")
    return _report(symbol, bounds, stamp, context, alignment, audit, weekly, monthly)

def _report(symbol, bounds, stamp, context, alignment, audit, weekly, monthly):
    cal, expected, references = context
    usable = audit["rows"]
    latest = expected[-1] if expected else None
    local = stamp.tz_convert("America/New_York").date().isoformat()
    decision = latest == local and local >= bounds["start"]
    common = []
    if not decision:
        common.append("NOT_DECISION_SESSION")
    if alignment["status"] == "invalid" or audit["status"] == "invalid":
        common.append("INVALID_DATA")
    if len(usable) < 200 or len(expected) < 200:
        common.append("INSUFFICIENT_DAILY")
    if not latest or alignment["last_observed"] != latest:
        common.append("STALE_HISTORY")
    if len(expected) >= 200 and [r["date"] for r in usable[-200:]] != expected[-200:]:
        common.append("DAILY_WINDOW_GAP")
    modes = {}
    for mode in ("short", "swing"):
        reasons = list(common)
        periods = [("weekly", weekly, 10)]
        if mode == "swing":
            periods.append(("monthly", monthly, 6))
        start = expected[-200] if len(expected) >= 200 else bounds["warmup"]
        for name, bars, count in periods:
            if len(bars) < count:
                reasons.append("INSUFFICIENT_" + name.upper())
            # Daily contiguous coverage covers these recent periods; also require
            # that the most recent complete calendar periods actually exist.
            reference = references[name]
            if len(reference) < count or len(bars) < count or bars[-count:] and [x["date"] for x in bars[-count:]] != [x["date"] for x in reference[-count:]]:
                reasons.append(name.upper() + "_WINDOW_GAP")
        # Index volatility jumps are diagnostic, not equity price errors.
        active = [w for w in audit["warnings"] if w["date"] >= start]
        blocking = [w for w in active if symbol != "VIX" or w["reason"] != "PRICE_DISCONTINUITY"]
        if blocking:
            reasons.append("REVIEW_REQUIRED")
        modes[mode] = {"research_eligible":not reasons,"reasons":reasons,
                       "active_warnings":active,"signal_eligible":False,"execution_eligible":False}
    return {"symbol":symbol,"latest_session":latest,"decision_session":decision,
            "daily_count":len(usable),"weekly_count":len(weekly),"monthly_count":len(monthly),
            "calendar_status":alignment["status"],"corporate_action_status":audit["status"],
            "warnings":audit["warnings"],"modes":modes,"imputed_rows":0,
            "signal_eligible":False,"execution_eligible":False,"point_in_time_verified":False}

def evaluate_manifest(manifest, as_of, *, path=None):
    snapshots = read_manifest(manifest, **({} if path is None else {"path":path}))
    return _evaluate_snapshots(snapshots, manifest["bounds"], manifest["manifest_id"], as_of)

def _evaluate_snapshots(snapshots, bounds, manifest_id, as_of):
    stamp = timestamp(as_of)
    context = _historical_context(bounds, stamp)
    reports = {s:_assess_symbol(s,v["rows"],bounds,stamp,context) for s,v in snapshots.items()}
    benchmarks = apply_benchmark_gate(reports)
    return {"version":"1.0","as_of":stamp.isoformat(),"manifest_id":manifest_id,
            "reports":reports,"benchmarks":benchmarks,"signal_eligible":False,
            "execution_eligible":False,"point_in_time_verified":False}

def apply_benchmark_gate(reports):
    """Apply the shared gate to fresh symbol reports, including fault-injection tests."""
    benchmarks = {}
    for mode in ("short","swing"):
        missing = [s for s in BENCHMARKS if s not in reports or not reports[s]["modes"][mode]["research_eligible"]]
        benchmarks[mode] = {"research_eligible":not missing,"unavailable":missing}
        for s,r in reports.items():
            if s not in BENCHMARKS and missing:
                if "BENCHMARK_UNAVAILABLE" not in r["modes"][mode]["reasons"]:
                    r["modes"][mode]["reasons"].append("BENCHMARK_UNAVAILABLE")
                r["modes"][mode]["research_eligible"] = False
    return benchmarks
