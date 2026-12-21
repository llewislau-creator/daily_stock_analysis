"""Five-year signal regression; incomplete settlement integration cannot pass acceptance."""
import hashlib
import json
import time
import resource
from collections import Counter
from src.services.ati_snapshot_reader import build_manifest,VerifiedSnapshotContext
from src.services.ati_historical_clock import historical_events,EventKind
from src.services.ati_signal_replay import LOCKS
from src.services.ati_incremental_factors import IncrementalFactors
from src.services.ati_historical_entry_exit import HistoricalEntryExit

BOUNDS=dict(start="2021-12-17",warmup="2020-12-17",end="2026-12-17",end_exclusive="2026-12-18")
BASELINE="1cbff908b2df0c1dd84064f2e780e89aba76c4ac1422baae1c4f3bcd3adf7abc"

def require(ok,message):
    if not ok: raise AssertionError(message)

def historical_strategy_regression():
    manifest=build_manifest(BOUNDS)
    require(manifest["manifest_id"]==BASELINE,"Manifest mismatch")
    context=VerifiedSnapshotContext(manifest)
    symbols=sorted(set(context._snapshots)-{"SPY","QQQ","IWM","VIX"})
    events=tuple(historical_events(BOUNDS))
    require(len(symbols)==46 and len(events)==5020,"Historical coverage")
    def replay(shadow):
        start=time.perf_counter()
        engine=HistoricalEntryExit(context,resolve_exits=True)
        factors=IncrementalFactors(context) if shadow else None
        digest=hashlib.sha256(); counts=Counter()
        for e in events:
            decision=e.kind==EventKind.STRATEGY_DECISION
            if decision and factors is not None:
                for s in symbols:
                    r=factors.advance(s,e.at)
                    require(all(r.get(k) is False for k in LOCKS),"Factor locks")
                    counts["shadow:"+r["status"]]+=1
            observations=engine.step(e,symbols=symbols if decision else ())
            for r in observations:
                require(all(r.get(k) is False for k in LOCKS),"Observation locks")
                counts[r["status"]]+=1
            digest.update(json.dumps(observations,sort_keys=True,default=str,allow_nan=False).encode()+b"\n")
        snap=engine.snapshot()
        require(not snap["failed"] and snap["events_processed"]==5020,"Event coverage")
        require(all(snap.get(k) is False for k in LOCKS),"Replay locks")
        stats=snap["lifecycle"]["statistics"]
        require(sum(x["evaluations"] for x in stats.values())==923680,"Strategy coverage")
        digest.update(json.dumps(snap,sort_keys=True,default=str,allow_nan=False).encode())
        return dict(sha256=digest.hexdigest(),counts=dict(counts),statistics=stats,elapsed_seconds=time.perf_counter()-start)
    a=replay(True); b=replay(False)
    require(a["sha256"]==b["sha256"],"Replay determinism")
    require(build_manifest(BOUNDS)==manifest,"Manifest changed")
    return dict(status="INCOMPLETE",manifest_id=BASELINE,replays=[a,b],peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        blockers=["Full holding-period corporate action audit and quarantine","Event-bound cash settlement and trade attribution integration"],**{k:False for k in LOCKS})
