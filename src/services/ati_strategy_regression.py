"""Five-year signal regression; incomplete settlement integration cannot pass acceptance."""
import hashlib
import json
import time
import resource
from collections import Counter
from datetime import date,timedelta
from src.services.ati_snapshot_reader import build_manifest,VerifiedSnapshotContext
from src.services.ati_historical_clock import historical_events,EventKind
from src.services.ati_signal_replay import LOCKS
from src.services.ati_incremental_factors import IncrementalFactors
from src.services.ati_atomic_settlement import AtomicSettlement
from src.services.ati_replay_serialization import canonical_replay
from src.services.ati_incremental_regime import IncrementalRegime
from src.services.ati_strategy_attribution import attribute
from decimal import Decimal,localcontext,Context

BOUNDS=dict(start="2021-12-17",warmup="2020-12-17",end="2026-12-17",end_exclusive="2026-12-18")
BASELINE="1cbff908b2df0c1dd84064f2e780e89aba76c4ac1422baae1c4f3bcd3adf7abc"

def require(ok,message):
    if not ok: raise AssertionError(message)

def historical_strategy_regression(*,single_mode=None,session_limit=None):
    require(session_limit is None or (type(session_limit) is int and session_limit in (5,20,60)), 'Invalid pilot size')
    require(session_limit is None or type(single_mode) is bool, 'Pilot requires single mode')
    process_start=time.perf_counter()
    cpu_start=time.process_time()
    manifest=build_manifest(BOUNDS)
    require(manifest["manifest_id"]==BASELINE,"Manifest mismatch")
    context=VerifiedSnapshotContext(manifest)
    symbols=sorted(set(context._snapshots)-{"SPY","QQQ","IWM","VIX"})
    events=tuple(historical_events(BOUNDS))
    require(len(symbols)==46 and len(events)==5020,"Historical coverage")
    if session_limit is not None:
        events=events[:session_limit*4]
    replay_bounds=dict(BOUNDS,end=events[-1].session,end_exclusive=(date.fromisoformat(events[-1].session)+timedelta(days=1)).isoformat())
    regime=IncrementalRegime(context)
    timeline=[regime.advance(e.at) for e in events if e.kind==EventKind.SESSION_CLOSE]
    def replay(shadow,incremental):
        start=time.perf_counter()
        engine=AtomicSettlement(context,quantity=10,incremental=incremental)
        factors=IncrementalFactors(context) if shadow else None
        digest=hashlib.sha256(); counts=Counter(); timings=Counter()
        for e in events:
            decision=e.kind==EventKind.STRATEGY_DECISION
            if decision and factors is not None:
                shadow_start=time.perf_counter()
                for s in symbols:
                    r=factors.advance(s,e.at)
                    require(all(r.get(k) is False for k in LOCKS),"Factor locks")
                    counts["shadow:"+r["status"]]+=1
                timings["shadow_factors"]+=time.perf_counter()-shadow_start
            event_start=time.perf_counter()
            observations=engine.step(e,symbols=symbols if decision else ())
            timings[e.kind.value]+=time.perf_counter()-event_start
            for r in observations:
                require(all(r.get(k) is False for k in LOCKS),"Observation locks")
                counts[r["status"]]+=1
            digest.update(canonical_replay(observations)+b"\n")
        reconciled=engine.reconcile_all()
        snap=engine.snapshot()
        require(reconciled==len(snap['ledger']['trades']),'Final reconciliation coverage')
        require(not snap["failed"] and snap["replay"]["events_processed"]==len(events),"Event coverage")
        require(all(snap.get(k) is False for k in LOCKS),"Replay locks")
        stats=snap["replay"]["lifecycle"]["statistics"]
        require(sum(x["evaluations"] for x in stats.values())==len(events)//4*46*16,"Strategy coverage")
        report=attribute(replay_bounds,timeline,snap["ledger"])
        candidates=snap["replay"]["lifecycle"]["candidates"]
        ids={c["candidate_id"]:c["status"] for c in candidates}
        require(len(ids)==len(candidates),"Duplicate candidate")
        trades=snap["ledger"]["trades"]
        require(len({t["candidate_id"] for t in trades})==len(trades),"Duplicate trade candidate")
        require({t["candidate_id"]:t["status"] for t in trades}=={k:v for k,v in ids.items() if v in ("OPEN","CLOSED","QUARANTINED")},"Lifecycle conservation")
        require(len(trades)==sum(report[k] for k in ("open_trades","closed_trades","quarantined_trades")),"Trade conservation")
        with localcontext(Context(prec=80)):
            for k in ("trades","gross_pnl","net_pnl","commission","slippage","rounding","total_cost"):
                require(sum(g[k] for g in report["groups"])==report["overall"][k],"Group reconciliation "+k)
                require(sum(g[k] for g in report["by_mode"].values())==report["overall"][k],"Mode reconciliation "+k)
        require(sum(sum(row.values()) for row in report["exit_regime_matrix"].values())==report["closed_trades"],"Regime conservation")
        digest.update(canonical_replay(dict(snapshot=snap,attribution=report)))
        return dict(manifest_id=BASELINE,sessions=len(events)//4,events=len(events),evaluations=len(events)//4*46*16,cpu_seconds=time.process_time()-cpu_start,process_elapsed_seconds=time.perf_counter()-process_start,incremental=incremental,shadow=shadow,reconciled_trades=reconciled,event_seconds=dict(timings),peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,attribution=report,quantity=10,trade_counts=dict(Counter(t["status"] for t in snap["ledger"]["trades"])),sha256=digest.hexdigest(),counts=dict(counts),statistics=stats,elapsed_seconds=time.perf_counter()-start)
    if single_mode is not None:
        require(type(single_mode) is bool,'Invalid benchmark mode')
        result=replay(False,single_mode)
        require(build_manifest(BOUNDS)==manifest,'Manifest changed')
        return result
    a=replay(False,True); b=replay(False,False)
    require(a["sha256"]==b["sha256"],"Replay determinism")
    require(a["reconciled_trades"]==b["reconciled_trades"],"Reconciliation parity")
    require(build_manifest(BOUNDS)==manifest,"Manifest changed")
    return dict(status="INCOMPLETE",manifest_id=BASELINE,replays=[a,b],peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        blockers=["Full historical execution and performance verification","Outstanding integration regression tests"],**{k:False for k in LOCKS})

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--mode",required=True,choices=("reference","optimized"))
    parser.add_argument("--sessions",type=int,choices=(5,20,60))
    args=parser.parse_args()
    print(canonical_replay(historical_strategy_regression(single_mode=args.mode=="optimized",session_limit=args.sessions)).decode())
