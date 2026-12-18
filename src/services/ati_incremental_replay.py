"""Job-local forward-only research replay; never authorizes trading."""
from collections import deque
from copy import deepcopy
import pandas as pd
from src.services.ati_snapshot_reader import VerifiedSnapshotContext, day
from src.services.ati_point_in_time import calendar, timestamp, _daily_schedule, _aggregate, _period_sessions
from src.services.ati_corporate_actions import _audit_aligned
from src.services.ati_dynamic_eligibility import _report, _assess_symbol, apply_benchmark_gate

class _Periods:
    def __init__(self):
        self.pending = {"weekly": [], "monthly": []}
        self.bars = {"weekly": [], "monthly": []}

    def append(self, row, cal, stamp):
        for name, freq in (("weekly", "W-FRI"), ("monthly", "M")):
            p = pd.Timestamp(row["date"]).to_period(freq)
            items = self.pending[name]
            if items and pd.Timestamp(items[0]["date"]).to_period(freq) != p:
                items.clear()
            items.append(row)
            expected, close = _period_sessions(cal, p)
            if expected and row["date"] == expected[-1]:
                self.bars[name].extend(_aggregate(items, cal, stamp, name))
                items.clear()

class _Symbol:
    def __init__(self, symbol, rows, schedule):
        self.symbol = symbol
        dates = [r["date"] for r in rows]
        # Anomalous ordering, duplicates or non-grid dates use the exact
        # reference path, including its cutoff-local anomaly visibility.
        self.fallback = dates != sorted(set(dates)) or any(d not in schedule for d in dates)
        self.index = {r["date"]: r for r in rows}
        self.source = rows
        self.rows = []
        self.window = deque(maxlen=200)
        self.periods = _Periods()
        self.events = []
        self.warnings = []
        self.issues = []

    def append(self, date, cal, stamp):
        if self.fallback or date not in self.index:
            return
        row = self.index[date]
        pair = self.rows[-1:] + [row]
        audit = _audit_aligned(self.symbol, {"rows":pair,"status":"research_only","as_of":stamp.isoformat()})
        for name in ("events","warnings","issues"):
            getattr(self,name).extend(x for x in audit[name] if x["date"] == date)
        self.rows.append(row)
        self.window.append(row)
        self.periods.append(row, cal, stamp)

    def report(self, bounds, stamp, context):
        if self.fallback:
            return _assess_symbol(self.symbol,self.source,bounds,stamp,context)
        _, expected, _ = context
        status = "no_coverage" if not self.rows else "coverage_gap" if len(self.rows)!=len(expected) else "research_only"
        audit_status = "invalid" if self.issues else "no_coverage" if not self.rows else "review_required" if self.warnings else "research_only"
        alignment = {"status":status,"last_observed":self.rows[-1]["date"] if self.rows else None}
        valid = audit_status not in ("invalid","no_coverage")
        audit = {"status":audit_status,"rows":self.rows if valid else [],"warnings":self.warnings}
        return _report(self.symbol,bounds,stamp,context,alignment,audit,
                       self.periods.bars["weekly"] if valid else [],
                       self.periods.bars["monthly"] if valid else [])

class IncrementalHistoricalReplay:
    """Single-consumer cursor; create a new instance to rewind.
    Only trusted replay infrastructure may hold the full snapshot context.
    """
    def __init__(self, context):
        if not isinstance(context, VerifiedSnapshotContext):
            raise TypeError("VerifiedSnapshotContext required")
        self._context = context
        self._bounds = context._bounds
        self._cal = calendar(self._bounds)
        self._schedule = tuple((s.date().isoformat(),close) for s,close in _daily_schedule(self._cal,self._bounds["warmup"],self._bounds["end"]))
        grid = {d for d,_ in self._schedule}
        self._symbols = {s:_Symbol(s,v["rows"],grid) for s,v in context._snapshots.items()}
        self._expected = []
        self._reference = _Periods()
        self._cursor = 0
        self._stamp = None
        self._failed = False

    def advance(self, as_of):
        stamp = timestamp(as_of)
        local = stamp.tz_convert("America/New_York").date()
        if self._failed:
            raise RuntimeError("Replay failed; create a new cursor")
        if not day(self._bounds["warmup"]) <= local <= day(self._bounds["end"]):
            raise ValueError("Cutoff outside snapshot window")
        if self._stamp is not None and stamp < self._stamp:
            raise ValueError("Reverse replay requires a new cursor")
        try:
            while self._cursor < len(self._schedule) and self._schedule[self._cursor][1] <= stamp:
                d, close = self._schedule[self._cursor]
                self._expected.append(d)
                self._reference.append({"date":d,"Open":1,"High":1,"Low":1,"Close":1,"Volume":0},self._cal,close)
                for state in self._symbols.values():
                    state.append(d,self._cal,close)
                self._cursor += 1
            shared = self._cal,self._expected,self._reference.bars
            reports = {s:state.report(self._bounds,stamp,shared) for s,state in self._symbols.items()}
            benchmarks = apply_benchmark_gate(reports)
            self._stamp = stamp
            return deepcopy({"version":"1.0","as_of":stamp.isoformat(),"manifest_id":self._context.manifest_id,
                "reports":reports,"benchmarks":benchmarks,"signal_eligible":False,
                "execution_eligible":False,"point_in_time_verified":False})
        except Exception:
            self._failed = True
            raise
