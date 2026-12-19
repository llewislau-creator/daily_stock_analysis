"""Research-only deterministic XNYS event clock; no orders or live execution."""
from dataclasses import dataclass
from datetime import timedelta
from enum import Enum
from src.services.ati_point_in_time import calendar
from src.services.ati_snapshot_reader import day

class EventKind(str, Enum):
    SESSION_OPEN = "SESSION_OPEN"
    SESSION_CLOSE = "SESSION_CLOSE"
    PORTFOLIO_VALUATION = "PORTFOLIO_VALUATION"
    STRATEGY_DECISION = "STRATEGY_DECISION"

@dataclass(frozen=True, slots=True)
class HistoricalEvent:
    sequence: int
    session: str
    at: str
    kind: EventKind
    next_execution_at: str | None = None
    signal_eligible: bool = False
    execution_eligible: bool = False
    point_in_time_verified: bool = False

def historical_events(bounds):
    """Yield immutable events in timestamp/sequence order, excluding warmup."""
    start, warmup, end = (day(bounds[k]) for k in ("start", "warmup", "end"))
    if not warmup <= start <= end:
        raise ValueError("Invalid historical bounds")
    if day(bounds["end_exclusive"]) - end != timedelta(days=1):
        raise ValueError("Invalid exclusive end")
    cal = calendar(bounds)
    sessions = tuple(cal.sessions_in_range(start.isoformat(), end.isoformat()))
    sequence = 0
    for i, session in enumerate(sessions):
        opened = cal.session_open(session).isoformat()
        closed = cal.session_close(session).isoformat()
        next_open = cal.session_open(sessions[i+1]).isoformat() if i+1 < len(sessions) else None
        for kind, at in ((EventKind.SESSION_OPEN, opened),
                         (EventKind.SESSION_CLOSE, closed),
                         (EventKind.PORTFOLIO_VALUATION, closed),
                         (EventKind.STRATEGY_DECISION, closed)):
            sequence += 1
            yield HistoricalEvent(sequence, session.date().isoformat(), at, kind,
                                  next_open if kind is EventKind.STRATEGY_DECISION else None)
