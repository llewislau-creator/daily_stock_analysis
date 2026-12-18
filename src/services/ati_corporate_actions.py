"""Audit provider prices without adjusting them or certifying historical execution."""
import math
from src.services.ati_calendar_alignment import align_rows
from src.services.ati_snapshot_reader import read_manifest

def finite(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except (OverflowError, TypeError):
        return False

def audit_rows(symbol, rows, bounds, as_of):
    return _audit_aligned(symbol, align_rows(symbol, rows, bounds, as_of))

def _audit_aligned(symbol, aligned):
    """Internal helper: consume alignment computed from the same rows and cutoff."""
    issues, events, factors, warnings = [], [], [], []
    previous = None
    for row in aligned["rows"]:
        d = row["date"]
        o,h,l,c,a = (row.get(k) for k in ("Open","High","Low","Close","Adj Close"))
        if not all(finite(v) and v > 0 for v in (o,h,l,c,a)) or not l <= min(o,c) <= max(o,c) <= h:
            issues.append({"date":d,"reason":"INVALID_PRICE"})
            previous = None
            continue
        factor = a/c
        if not finite(factor) or factor <= 0:
            issues.append({"date":d,"reason":"INVALID_FACTOR"})
            previous = None
            continue
        factors.append({"date":d,"factor":factor})
        dividend, split = row.get("Dividends"), row.get("Stock Splits")
        if symbol == "VIX":
            if any(v is not None and (not finite(v) or v != 0) for v in (dividend,split)):
                issues.append({"date":d,"reason":"UNEXPECTED_INDEX_ACTION"})
            volume = row.get("Volume")
            if volume is not None and (not finite(volume) or volume < 0 or volume > 2**53-1 or int(volume) != volume):
                issues.append({"date":d,"reason":"INVALID_VOLUME"})
        else:
            if not finite(dividend) or dividend < 0:
                issues.append({"date":d,"reason":"INVALID_DIVIDEND"})
            elif dividend > 0:
                events.append({"date":d,"type":"DIVIDEND","value":dividend})
            if not finite(split) or split < 0 or split == 1:
                issues.append({"date":d,"reason":"INVALID_SPLIT"})
            elif split > 0:
                events.append({"date":d,"type":"REVERSE_SPLIT" if split < 1 else "SPLIT","value":split})
            volume = row.get("Volume")
            if not finite(volume) or volume < 0 or volume > 2**53-1 or int(volume) != volume:
                issues.append({"date":d,"reason":"INVALID_VOLUME"})
        if previous is not None:
            pc,pf = previous
            change = c/pc-1
            if abs(change) >= .30:
                warnings.append({"date":d,"reason":"PRICE_DISCONTINUITY","change":change})
            if abs(factor/pf-1) >= .005 and not (finite(dividend) and dividend > 0) and not (finite(split) and split > 0):
                warnings.append({"date":d,"reason":"UNEXPLAINED_FACTOR_CHANGE"})
        previous = (c,factor)
    status = ("invalid" if issues or aligned["status"] == "invalid" else
              "no_coverage" if not aligned["rows"] else
              "review_required" if warnings else "research_only")
    return {"version":"1","symbol":symbol,"as_of":aligned["as_of"],
            "status":status,"calendar_status":aligned["status"],
            "observed_rows":len(aligned["rows"]),"events":events,"factors":factors,
            "issues":issues,"warnings":warnings,
            "rows":aligned["rows"] if status not in ("invalid","no_coverage") else [],
            "price_basis":"provider_raw_ohlc_and_adj_close",
            "adjustment_applied":False,"imputed_rows":0,
            "execution_price_verified":False,"execution_eligible":False,
            "point_in_time_verified":False,"signal_eligible":False,
            "limitations":["Provider prices and action amounts may contain retrospective adjustments.",
                           "Action dates are not announcement or publication timestamps.",
                           "Factor and price changes are diagnostic, not independent certification."]}

def audit_manifest(manifest, as_of, *, path=None):
    snapshots = read_manifest(manifest, **({} if path is None else {"path":path}))
    reports = {s:audit_rows(s,v["rows"],manifest["bounds"],as_of) for s,v in snapshots.items()}
    return {"version":"1","reports":reports,"signal_eligible":False,
            "execution_eligible":False,"point_in_time_verified":False}
