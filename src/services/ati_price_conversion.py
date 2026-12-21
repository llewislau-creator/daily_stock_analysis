"""Research price conversion, not certification of unadjusted execution prices."""
from decimal import Decimal,localcontext,Context,ROUND_CEILING,ROUND_FLOOR
from src.services.ati_snapshot_reader import VerifiedSnapshotContext
from src.services.ati_point_in_time import timestamp,calendar
from src.services.ati_corporate_actions import _audit_aligned
from src.services.ati_signal_replay import LOCKS,MODES
from src.services.ati_strategy_engine import STRATEGIES
from hashlib import sha256
import json

KEYS=("entry_low","entry_high","stop_loss","target1","target2")
CENT=Decimal(".01")

def positive(x):
    if type(x) not in (int,float,Decimal): raise ValueError("Invalid number")
    d=Decimal(str(x))
    if not d.is_finite() or not Decimal("1e-8")<=d<=Decimal("1e9") or len(d.as_tuple().digits)>40:
        raise ValueError("Invalid price")
    return d

def convert_levels(levels,close,adjusted):
    if levels.get("price_adjustment")!="forward": raise ValueError("Invalid price basis")
    with localcontext(Context(prec=80)):
        f=positive(adjusted)/positive(close)
        p={k:positive(levels[k]) for k in KEYS}
        def ordered(v):
            return 0<v["stop_loss"]<v["entry_low"]<=v["entry_high"]<v["target1"]<v["target2"]
        if not ordered(p): raise ValueError("Invalid level ordering")
        raw={k:v/f for k,v in p.items()}
        rounded={k:v.quantize(CENT,rounding=ROUND_CEILING if k.startswith("entry") else ROUND_FLOOR) for k,v in raw.items()}
        if not ordered(rounded): raise ValueError("Rounded level ordering")
        risk=rounded["entry_high"]-rounded["stop_loss"]
        return dict(factor=str(f),levels={k:str(v) for k,v in rounded.items()},
            risk_per_share=str(risk),rr1=str((rounded["target1"]-rounded["entry_high"])/risk),
            rr2=str((rounded["target2"]-rounded["entry_high"])/risk))

class PriceConversionGate:
    def __init__(self,context):
        if type(context) is not VerifiedSnapshotContext: raise TypeError("Verified context required")
        self._c=context
        self._cal=calendar(context._bounds)
    def convert(self,candidate):
        out=dict(status="unavailable",candidate_id=None,price_basis="provider_ohlc",**{k:False for k in LOCKS})
        try:
            out["candidate_id"]=candidate["candidate_id"]
            stamp=timestamp(candidate["decision_at"])
            d=stamp.tz_convert("America/New_York").date().isoformat()
            b=self._c._bounds
            symbol=candidate["symbol"]
            identity=[self._c.manifest_id,symbol,candidate["strategy"],candidate["mode"],stamp.isoformat()]
            cid=sha256(json.dumps(identity,separators=(",",":")).encode()).hexdigest()
            if cid!=candidate["candidate_id"] or candidate["strategy"] not in STRATEGIES or candidate["mode"] not in MODES or candidate["status"]!="PENDING" or any(candidate.get(k) is not False for k in LOCKS):
                raise ValueError("Invalid candidate")
            if not b["start"]<=d<=b["end"] or not self._cal.is_session(d) or stamp!=self._cal.session_close(d):
                raise ValueError("Invalid decision close")
            nxt=self._cal.next_session(d)
            if nxt.date().isoformat()>b["end"]: raise ValueError("No next session")
            prev=self._cal.previous_session(d).date().isoformat()
            rows=[r for r in self._c._snapshots[symbol]["rows"] if r["date"] in (prev,d)]
            if [r["date"] for r in rows]!=[prev,d]: raise ValueError("Missing or duplicate factor row")
            audit=_audit_aligned(symbol,dict(rows=rows,status="research_only",as_of=stamp.isoformat()))
            if audit["issues"] or audit["warnings"] or any(e["date"]==d for e in audit["events"]):
                raise ValueError("Corporate action review")
            result=convert_levels(candidate["levels"],rows[-1]["Close"],rows[-1]["Adj Close"])
            return dict(out,status="research_only",decision_at=stamp.isoformat(),symbol=symbol,
                manifest_id=self._c.manifest_id,scheduled_at=self._cal.session_open(nxt).isoformat(),
                factor_date=d,split_multiplier_applied=False,boundary_verified=False,
                **result)
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as e:
            return dict(out,reason=str(e))

    def boundary_review(self,quote,as_of):
        """Post-close diagnostic only. Never use next-session actions to select an opening fill."""
        try:
            t=timestamp(as_of)
            scheduled=timestamp(quote["scheduled_at"])
            d=scheduled.tz_convert("America/New_York").date().isoformat()
            if quote["status"]!="research_only" or quote["manifest_id"]!=self._c.manifest_id or any(quote.get(k) is not False for k in LOCKS) or scheduled!=self._cal.session_open(d) or t!=self._cal.session_close(d):
                raise ValueError("Boundary not observable")
            rows=[r for r in self._c._snapshots[quote["symbol"]]["rows"] if r["date"] in (quote["factor_date"],d)]
            if [r["date"] for r in rows]!=[quote["factor_date"],d]: raise ValueError("Missing boundary row")
            audit=_audit_aligned(quote["symbol"],dict(rows=rows,status="research_only",as_of=t.isoformat()))
            if audit["issues"] or audit["warnings"] or any(e["date"]==d for e in audit["events"]): raise ValueError("Corporate action boundary")
            return dict(status="no_observed_issue",**{k:False for k in LOCKS})
        except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError) as e:
            return dict(status="unavailable",reason=str(e),**{k:False for k in LOCKS})
