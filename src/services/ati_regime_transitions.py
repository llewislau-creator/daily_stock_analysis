"""Research-only regime timeline statistics on consecutive XNYS decisions."""
from collections import Counter
from src.services.ati_point_in_time import calendar, timestamp
from src.services.ati_market_regime import WEIGHTS

LABELS=("STRONG_BULL","BULL","NEUTRAL","BEAR","HIGH_RISK","UNVERIFIED")

def analyze_transitions(bounds, timeline):
    cal=calendar(bounds)
    sessions=cal.sessions_in_range(bounds["start"],bounds["end"])
    if len(timeline)!=len(sessions) or not len(sessions):
        raise ValueError("Incomplete timeline")
    counts=Counter()
    matrix={a:{b:0 for b in LABELS} for a in LABELS}
    runs=[]
    cycles=[]
    overrides=0
    manifest=None
    for session,row in zip(sessions,timeline):
        d=session.date().isoformat()
        if timestamp(row["as_of"])!=cal.session_close(session) or row.get("decision_session") is not True:
            raise ValueError("Invalid decision timestamp")
        if any(row.get(k) is not False for k in ("signal_eligible","execution_eligible","point_in_time_verified","execution_price_verified")):
            raise ValueError("Research lock mismatch")
        if row.get("regime")!="UNVERIFIED" or row.get("weights")!=WEIGHTS:
            raise ValueError("Regime model mismatch")
        mid=row.get("manifest_id")
        if not isinstance(mid,str) or not mid or (manifest is not None and mid!=manifest):
            raise ValueError("Manifest mismatch")
        manifest=mid
        label=row.get("research_regime")
        if label is None: label="UNVERIFIED"
        elif label not in LABELS[:-1]: raise ValueError("Invalid research regime")
        override=row.get("risk_override",False)
        if type(override) is not bool or (override and label!="HIGH_RISK"):
            raise ValueError("Invalid risk override")
        overrides+=int(override)
        counts[label]+=1
        if runs:
            prev=runs[-1]["label"]
            if prev!="UNVERIFIED" and label!="UNVERIFIED":
                matrix[prev][label]+=1
        if runs and runs[-1]["label"]==label:
            runs[-1]["end"]=d
            runs[-1]["sessions"]+=1
        else:
            runs.append(dict(label=label,start=d,end=d,sessions=1))
        cycle="BULL" if label in ("BULL","STRONG_BULL") else "BEAR" if label in ("BEAR","HIGH_RISK") else label
        if cycles and cycles[-1]["label"]==cycle:
            cycles[-1]["end"]=d
            cycles[-1]["sessions"]+=1
        else:
            cycles.append(dict(label=cycle,start=d,end=d,sessions=1))
    n=len(sessions)
    distribution={}
    for label in LABELS:
        lengths=[r["sessions"] for r in runs if r["label"]==label]
        distribution[label]=dict(sessions=counts[label],fraction=counts[label]/n,
            runs=len(lengths),average_duration=sum(lengths)/len(lengths) if lengths else None,
            longest_duration=max(lengths,default=0))
    return dict(version="1",manifest_id=manifest,sessions=n,distribution=distribution,
        transition_matrix=matrix,observed_pairs=sum(sum(r.values()) for r in matrix.values()),
        excluded_pairs=n-1-sum(sum(r.values()) for r in matrix.values()),
        runs=runs,cycles=cycles,risk_override_sessions=overrides,
        risk_override_fraction=overrides/n,unverified_sessions=counts["UNVERIFIED"],
        signal_eligible=False,execution_eligible=False,point_in_time_verified=False,execution_price_verified=False)
