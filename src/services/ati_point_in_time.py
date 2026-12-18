"""Research-only session cutoff; not a certification of vendor point-in-time data."""
from datetime import timedelta
from functools import lru_cache
import math
import pandas as pd
import exchange_calendars as xc
from src.services.ati_snapshot_reader import read_manifest, day

def timestamp(value):
    t=pd.Timestamp(value)
    if pd.isna(t) or t.tzinfo is None:
        raise ValueError("Timezone-aware timestamp required")
    return t.tz_convert("UTC")

def calendar(bounds):
    return xc.get_calendar("XNYS",start=day(bounds["warmup"])-timedelta(days=40),
                           end=day(bounds["end"])+timedelta(days=40))

@lru_cache(maxsize=32)
def _daily_schedule(cal, start, end):
    return tuple((s, cal.session_close(s)) for s in cal.sessions_in_range(start, end))

def completed_sessions(cal, bounds, stamp):
    # Cache calendar boundaries only; apply the cutoff on every invocation.
    return tuple(s for s, close in _daily_schedule(cal, bounds["warmup"], bounds["end"]) if close <= stamp)

@lru_cache(maxsize=8192)
def _period_sessions(cal, period):
    sessions = cal.sessions_in_range(period.start_time.normalize(), period.end_time.normalize())
    return tuple(s.date().isoformat() for s in sessions), cal.session_close(sessions[-1]) if len(sessions) else None

def _aggregate(rows,cal,stamp,period):
    groups={}
    for row in rows:
        d=pd.Timestamp(row["date"])
        p=d.to_period("W-FRI" if period=="weekly" else "M")
        groups.setdefault(p,[]).append(row)
    result=[]
    for p,items in sorted(groups.items()):
        expected, last_close = _period_sessions(cal, p)
        if not expected or last_close>stamp:
            continue
        if tuple(r["date"] for r in items)!=expected:
            continue
        # Aggregate provider OHLC only; adjustment consistency is a later gate.
        if any(type(r[k]) not in (int,float) or not math.isfinite(r[k]) or r[k]<=0 for r in items for k in ("Open","High","Low","Close")):
            continue
        volumes=[r["Volume"] for r in items]
        result.append(dict(date=items[-1]["date"],period_start=p.start_time.date().isoformat(),
            period_end=p.end_time.date().isoformat(),Open=items[0]["Open"],
            High=max(r["High"] for r in items),Low=min(r["Low"] for r in items),
            Close=items[-1]["Close"],Volume=sum(volumes) if all(type(v) in (int,float) and math.isfinite(v) and v>=0 for v in volumes) else None,
            complete=True))
    return result

def cutoff(manifest,as_of,*,path=None):
    stamp=timestamp(as_of)
    snapshots=read_manifest(manifest,**({} if path is None else {"path":path}))
    return _cutoff_snapshots(snapshots, manifest["bounds"], stamp)

def _cutoff_snapshots(snapshots, bounds, as_of):
    stamp=timestamp(as_of)
    cal=calendar(bounds)
    local=stamp.tz_convert("America/New_York").date()
    if not day(bounds["warmup"])<=local<=day(bounds["end"]):
        raise ValueError("Cutoff outside snapshot window")
    completed=completed_sessions(cal,bounds,stamp)
    allowed={s.date().isoformat() for s in completed}
    latest=completed[-1] if completed else None
    decision_session=latest is not None and latest.date()==local and local>=day(bounds["start"])
    next_open=None
    next_date=None
    if decision_session:
        nxt=cal.next_session(latest)
        if nxt.date()<=day(bounds["end"]):
            next_date=nxt.date().isoformat()
            next_open=cal.session_open(nxt).isoformat()
    data={}
    for symbol,snap in snapshots.items():
        # No full-snapshot metadata, future coverage counts, or future rows in strategy view.
        rows=[dict(r) for r in snap["rows"] if r["date"] in allowed]
        dates=[r["date"] for r in rows]
        if dates!=sorted(set(dates)):
            raise ValueError("Duplicate or unordered visible history: "+symbol)
        data[symbol]=dict(daily=rows,weekly=_aggregate(rows,cal,stamp,"weekly"),
                          monthly=_aggregate(rows,cal,stamp,"monthly"),
                          warmup_rows=sum(r["date"]<bounds["start"] for r in rows),
                          signal_eligible=False)
    return dict(version="1",as_of=stamp.isoformat(),
                latest_completed_session=latest.date().isoformat() if latest is not None else None,
                decision_session=bool(decision_session),earliest_execution_session=next_date,
                earliest_execution_at=next_open,series=data,signal_eligible=False,
                point_in_time_verified=False)

def execution_allowed(view,fill_at):
    """Timing gate only; not an order or fill simulator."""
    t=timestamp(fill_at)
    earliest=view.get("earliest_execution_at")
    if view.get("decision_session") is not True or view.get("signal_eligible") is not False or earliest is None:
        return False
    start=timestamp(earliest)
    if t<start or t.tz_convert("America/New_York").date().isoformat()!=view.get("earliest_execution_session"):
        return False
    cal=xc.get_calendar("XNYS",start=start.date()-timedelta(days=7),end=start.date()+timedelta(days=7))
    return bool(t<=cal.session_close(view["earliest_execution_session"]))
