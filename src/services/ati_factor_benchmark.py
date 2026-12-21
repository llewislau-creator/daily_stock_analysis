"""Opt-in full historical shadow factor benchmark, without trading side effects."""
import time
import hashlib
import json
from collections import Counter
from src.services.ati_snapshot_reader import build_manifest,VerifiedSnapshotContext
from src.services.ati_historical_factors import HistoricalFactors
from src.services.ati_incremental_factors import IncrementalFactors
from src.services.ati_point_in_time import calendar

def benchmark():
    b=dict(start="2021-12-17",warmup="2020-12-17",end="2026-12-17",end_exclusive="2026-12-18")
    mf=build_manifest(b)
    if mf["manifest_id"]!="1cbff908b2df0c1dd84064f2e780e89aba76c4ac1422baae1c4f3bcd3adf7abc":
        raise AssertionError("Manifest baseline")
    c=VerifiedSnapshotContext(mf)
    sy=sorted(set(c._snapshots)-{"SPY","QQQ","IWM","VIX"})
    cal=calendar(b)
    stamps=[cal.session_close(s) for s in cal.sessions_in_range(b["start"],b["end"])]
    if len(sy)!=46 or len(stamps)!=1255: raise AssertionError("Coverage")
    def run(engine,method):
        h=hashlib.sha256(); counts=Counter(); reasons=Counter()
        t=time.perf_counter()
        for stamp in stamps:
            for symbol in sy:
                r=method(symbol,stamp)
                if any(r.get(k) is not False for k in ("signal_eligible","execution_eligible","point_in_time_verified","execution_price_verified")):
                    raise AssertionError("Research locks")
                counts[r["status"]]+=1
                if r["status"]!="research_only": reasons[r.get("reason","UNKNOWN")]+=1
                h.update(json.dumps(r,sort_keys=True,separators=(",",":"),allow_nan=False).encode()+b"\n")
        return dict(counts= dict(counts),reasons=dict(reasons),sha256=h.hexdigest(),seconds=round(time.perf_counter()-t,3))
    ref=HistoricalFactors(c); shadow=IncrementalFactors(c)
    a=run(ref,ref.evaluate); z=run(shadow,shadow.advance)
    if any(a[k]!=z[k] for k in ("counts","reasons","sha256")) or sum(a["counts"].values())!=57730 or not a["counts"].get("research_only"):
        raise AssertionError("Factor parity or coverage")
    if build_manifest(b)!=mf: raise AssertionError("Manifest changed")
    return dict(status="PASS",stock_days=57730,reference=a,shadow=z,manifest_id=c.manifest_id,
        signal_eligible=False,execution_eligible=False,point_in_time_verified=False,execution_price_verified=False)

if __name__=="__main__":
    print(json.dumps(benchmark(),sort_keys=True,allow_nan=False))
