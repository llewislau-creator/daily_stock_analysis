"""Holding audit uses completed bars only; never certifies execution prices."""
from src.services.ati_corporate_actions import _audit_aligned
from src.services.ati_historical_clock import EventKind
from src.services.ati_signal_replay import LOCKS

def audit_session(symbol,previous_session,event,rows):
    if event.kind!=EventKind.SESSION_CLOSE: raise ValueError("Close required")
    d=event.session
    reasons=[]
    pair=[rows.get(previous_session),rows.get(d)]
    if any(r is None for r in pair):
        reasons.append("MISSING_HOLDING_SESSION")
    elif [r.get("date") for r in pair]!=[previous_session,d]:
        reasons.append("HOLDING_DATE_MISMATCH")
    else:
        a=_audit_aligned(symbol,dict(rows=pair,status="research_only",as_of=event.at))
        reasons.extend(x["reason"] for x in a["issues"]+a["warnings"])
        reasons.extend(x["type"] for x in a["events"] if x["date"]==d)
    return dict(session=d,at=event.at,status="quarantined" if reasons else "no_observed_issue",
                reasons=sorted(set(reasons)),**{k:False for k in LOCKS})
