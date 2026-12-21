"""Close-only, sequential research signal replay; never submits orders."""
from copy import deepcopy
from src.services.ati_historical_strategy import HistoricalStrategy
from src.services.ati_strategy_engine import STRATEGIES
from src.services.ati_point_in_time import timestamp,calendar

MODES=("short_term","swing")
STATES=("NO_SETUP","FORMING","READY","TRIGGERED")
LOCKS=("signal_eligible","execution_eligible","point_in_time_verified","execution_price_verified")

class SignalReplay:
    def __init__(self,context,*,decision_context=None):
        self._engine=HistoricalStrategy(context,decision_context=decision_context)
        self._manifest=context.manifest_id
        b=context._bounds
        cal=calendar(b)
        self._closes=tuple(cal.session_close(s) for s in cal.sessions_in_range(b["start"],b["end"]))
        self._index={t:i for i,t in enumerate(self._closes)}
        self._last={}
        self._states={}
        self._stamp=None

    def advance(self,symbol,as_of):
        stamp=timestamp(as_of)
        if stamp not in self._index or (self._stamp is not None and stamp<self._stamp):
            raise ValueError("Invalid decision cursor")
        i=self._index[stamp]
        last=self._last.get(symbol)
        if last is not None and i<=last:
            raise ValueError("Duplicate or reverse symbol decision")
        r=self._engine.evaluate(symbol,stamp)
        if r["manifest_id"]!=self._manifest or timestamp(r["as_of"])!=stamp or r["symbol"]!=symbol or any(r.get(k) is not False for k in LOCKS):
            raise ValueError("Invalid research context")
        regime=r["regime"]["research_regime"]
        available=r["status"]=="research_only"
        reason=None
        if available:
            a=r["analysis"]
            strategies=a["analysis"]["strategies"]
            setups=a["setups"]
            if tuple(x["strategy"] for x in strategies)!=STRATEGIES or len(setups)!=16 or {(x["strategy"],x["mode"]) for x in setups}!={(s,m) for s in STRATEGIES for m in MODES}:
                raise ValueError("Invalid strategy catalog")
            by={(x["strategy"],x["mode"]):x for x in setups}
        else:
            reason=r.get("reason") or (r.get("analysis") or {}).get("analysis",{}).get("reason") or "UNAVAILABLE"
            strategies=[dict(strategy=s,status="UNAVAILABLE") for s in STRATEGIES]
        records=[]; staged={}
        for s in strategies:
            for mode in MODES:
                key=(symbol,s["strategy"],mode)
                previous=self._states.get(key) if last==i-1 else None
                state=s["status"]
                alignment=s[mode] if available else "UNAVAILABLE"
                setup=by[(s["strategy"],mode)] if available else {}
                if available and (state not in STATES or alignment not in ("ALIGNED","MIXED","RESTRICTED","NO_SETUP","UNAVAILABLE") or s.get("signal_eligible") is not False or setup.get("signal_eligible") is not False):
                    raise ValueError("Invalid strategy state")
                candidate=available and regime in ("STRONG_BULL","BULL","NEUTRAL") and state=="TRIGGERED" and alignment=="ALIGNED" and setup.get("status")=="RESEARCH_SCENARIO" and isinstance(setup.get("levels"),dict)
                current=(state,alignment,bool(candidate))
                # Only a contiguous observed false-to-true edge is a new candidate.
                edge=bool(candidate and previous is not None and previous[0]!="UNAVAILABLE" and not previous[2])
                records.append(dict(symbol=symbol,strategy=s["strategy"],mode=mode,state=state,
                    previous_state=previous[0] if previous else None,alignment=alignment,
                    candidate_active=bool(candidate),new_candidate=edge,setup_status=setup.get("status","UNAVAILABLE"),
                    levels=deepcopy(setup.get("levels")) if candidate else None,reason=reason,
                    **{k:False for k in LOCKS}))
                staged[key]=current
        self._states.update(staged); self._last[symbol]=i; self._stamp=stamp
        return dict(symbol=symbol,as_of=stamp.isoformat(),manifest_id=self._manifest,
            research_regime=regime,status=r["status"],reason=reason,records=records,**{k:False for k in LOCKS})
