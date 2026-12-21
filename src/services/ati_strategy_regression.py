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
from src.services.ati_atomic_settlement import AtomicSettlement
from dataclasses import asdict,is_dataclass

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
        engine=AtomicSettlement(context,quantity=10)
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
            digest.update(json.dumps(observations,sort_keys=True,default=lambda x: asdict(x) if is_dataclass(x) else str(x),allow_nan=False).encode()+b"\n")
        snap=engine.snapshot()
        require(not snap["failed"] and snap["replay"]["events_processed"]==5020,"Event coverage")
        require(all(snap.get(k) is False for k in LOCKS),"Replay locks")
        stats=snap["replay"]["lifecycle"]["statistics"]
        require(sum(x["evaluations"] for x in stats.values())==923680,"Strategy coverage")
        digest.update(json.dumps(snap,sort_keys=True,default=str,allow_nan=False).encode())
        return dict(quantity=10,trade_counts=dict(Counter(t["status"] for t in snap["ledger"]["trades"])),sha256=digest.hexdigest(),counts=dict(counts),statistics=stats,elapsed_seconds=time.perf_counter()-start)
    a=replay(True); b=replay(False)
    require(a["sha256"]==b["sha256"],"Replay determinism")
    require(build_manifest(BOUNDS)==manifest,"Manifest changed")
    return dict(status="INCOMPLETE",manifest_id=BASELINE,replays=[a,b],peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        blockers=["Trade attribution integration","Full historical execution and performance verification"],**{k:False for k in LOCKS})
