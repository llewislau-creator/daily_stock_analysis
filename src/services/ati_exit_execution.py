"""Daily-bar long exit model. All prices are unverified research estimates."""
from decimal import Decimal
from src.services.ati_price_conversion import positive
from src.services.ati_historical_clock import EventKind,HistoricalEvent
from src.services.ati_simulated_execution import ExecutionCandidate
from src.services.ati_transaction_costs import quote_cost
from src.services.ati_signal_replay import LOCKS

def resolve_exit(event,row,levels,*,entry_session,target="target1"):
    if type(event) is not HistoricalEvent or event.kind not in (EventKind.SESSION_OPEN,EventKind.SESSION_CLOSE) or event.session<entry_session or any(getattr(event,k) is not False for k in LOCKS[:3]):
        raise ValueError("Invalid exit event")
    if target not in ("target1","target2"): raise ValueError("Invalid target")
    out=dict(status="HOLD",reason=None,reference_price=None,at=event.at,session=event.session,**{k:False for k in LOCKS})
    try:
        if row["date"]!=event.session: raise ValueError("Date mismatch")
        s,a,b=(positive(Decimal(levels[k])) for k in ("stop_loss","target1","target2"))
        if not s<a<b: raise ValueError("Invalid levels")
        t=a if target=="target1" else b
        o=positive(row["Open"])
        if event.kind==EventKind.SESSION_OPEN and event.session==entry_session: return out
        if event.kind==EventKind.SESSION_CLOSE:
            h,l,c=(positive(row[k]) for k in ("High","Low","Close"))
            if not l<=min(o,c)<=max(o,c)<=h: raise ValueError("Invalid bar")
        if event.session!=entry_session and o<=s: reason,p="GAP_STOP",o
        elif event.session!=entry_session and o>=t: reason,p="GAP_TARGET",t
        elif event.kind==EventKind.SESSION_OPEN: return out
        elif l<=s: reason,p=("STOP_FIRST_COLLISION" if h>=t else "STOP_LOSS"),s
        elif h>=t: reason,p="PROFIT_TARGET",t
        else: return out
        return dict(out,status="EXIT_QUOTED",reason=reason,reference_price=str(p))
    except (KeyError,ValueError,TypeError,ArithmeticError):
        return dict(out,status="REVIEW_REQUIRED",reason="INVALID_EXIT_CONTEXT")

def exit_cost(observation,*,order_id,symbol,quantity):
    if observation["status"]!="EXIT_QUOTED" or any(observation.get(k) is not False for k in LOCKS):
        raise ValueError("Exit unavailable")
    return quote_cost(ExecutionCandidate(order_id,symbol,"SELL",quantity,observation["session"],observation["at"],"PRICE_AVAILABLE",positive(Decimal(observation["reference_price"])),None))
