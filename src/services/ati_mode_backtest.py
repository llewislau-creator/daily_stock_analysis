"""Independent research candidate lifecycles; no fills or executable orders."""
from copy import deepcopy
from collections import Counter
from hashlib import sha256
import json
from src.services.ati_signal_replay import SignalReplay,MODES,LOCKS
from src.services.ati_point_in_time import timestamp
from src.services.ati_strategy_engine import STRATEGIES

class ModeBacktest:
    def __init__(self,context,*,decision_context=None):
        self._replay=SignalReplay(context,decision_context=decision_context)
        self._manifest=context.manifest_id
        self._items={}
        self._active={}
        self._counts={m:Counter() for m in MODES}
        self._stamp=None
        self._failed=False

    def advance(self,symbol,as_of):
        if self._failed: raise RuntimeError("Replay failed")
        stamp=timestamp(as_of)
        if self._stamp is not None and stamp<self._stamp: raise ValueError("Reverse cursor")
        try:
            r=self._replay.advance(symbol,stamp)
            if r["manifest_id"]!=self._manifest or r["symbol"]!=symbol or timestamp(r["as_of"])!=stamp or any(r.get(k) is not False for k in LOCKS):
                raise ValueError("Invalid replay context")
            records=r["records"]
            if len(records)!=16 or {(x["strategy"],x["mode"]) for x in records}!={(s,m) for s in STRATEGIES for m in MODES}:
                raise ValueError("Invalid catalog")
            created=[]; updates={}; active=dict(self._active); counts={m:c.copy() for m,c in self._counts.items()}
            for x in records:
                if x["symbol"]!=symbol or any(x.get(k) is not False for k in LOCKS) or type(x["new_candidate"]) is not bool or type(x["candidate_active"]) is not bool:
                    raise ValueError("Invalid record")
                m=x["mode"]; key=(symbol,x["strategy"],m); c=counts[m]
                c["evaluations"]+=1
                c["state:"+x["state"]]+=1
                if x["state"]=="UNAVAILABLE": c["unavailable:"+str(x.get("reason") or "UNKNOWN")]+=1
                if not x["new_candidate"]: continue
                if not x["candidate_active"] or x["state"]!="TRIGGERED" or x["alignment"]!="ALIGNED" or x["setup_status"]!="RESEARCH_SCENARIO" or not isinstance(x["levels"],dict) or r["research_regime"] not in ("STRONG_BULL","BULL","NEUTRAL"):
                    raise ValueError("Invalid candidate")
                c["new_candidates"]+=1
                if key in active:
                    c["duplicate_blocked"]+=1
                    continue
                identity=[self._manifest,symbol,x["strategy"],m,stamp.isoformat()]
                cid=sha256(json.dumps(identity,separators=(",",":")).encode()).hexdigest()
                if cid in self._items or cid in updates: raise ValueError("Duplicate identity")
                item=dict(candidate_id=cid,symbol=symbol,strategy=x["strategy"],mode=m,decision_at=stamp.isoformat(),updated_at=stamp.isoformat(),status="PENDING",research_regime=r["research_regime"],levels=deepcopy(x["levels"]),reason=None,**{k:False for k in LOCKS})
                updates[cid]=item; active[key]=cid; created.append(item); c["accepted"]+=1
            self._items.update(updates); self._active=active; self._counts=counts; self._stamp=stamp
            return deepcopy(created)
        except Exception:
            self._failed=True
            raise

    def transition(self,candidate_id,status,as_of,*,reason):
        """Record hypothetical lifecycle only; caller must later integrate execution evidence."""
        if self._failed: raise RuntimeError("Replay failed")
        stamp=timestamp(as_of)
        old=self._items[candidate_id]
        allowed={"PENDING":("OPEN","CANCELLED","REJECTED","EXPIRED"),"OPEN":("CLOSED","QUARANTINED")}
        if status not in allowed.get(old["status"],()) or stamp<timestamp(old["updated_at"]) or (self._stamp is not None and stamp<self._stamp):
            raise ValueError("Invalid lifecycle transition")
        if status=="OPEN" and stamp<=timestamp(old["decision_at"]): raise ValueError("Same-close entry")
        if not isinstance(reason,str) or not reason.strip(): raise ValueError("Reason required")
        item=dict(old,status=status,updated_at=stamp.isoformat(),reason=reason)
        self._items[candidate_id]=item; self._stamp=stamp
        self._counts[old["mode"]]["transition:"+status]+=1
        if status!="OPEN": self._active.pop((old["symbol"],old["strategy"],old["mode"]))
        return deepcopy(item)

    def snapshot(self):
        return deepcopy(dict(manifest_id=self._manifest,candidates=list(self._items.values()),statistics={m:dict(c) for m,c in self._counts.items()},failed=self._failed,**{k:False for k in LOCKS}))
