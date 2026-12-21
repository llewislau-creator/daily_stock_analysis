"""Run historical benchmark modes in separate Linux processes."""
import json
import subprocess
import sys
import math

def compare(reference,optimized):
    for r,mode in ((reference,False),(optimized,True)):
        if r.get("incremental") is not mode or r.get("shadow") is not False:
            raise ValueError("Benchmark configuration mismatch")
        for key in ("elapsed_seconds","peak_rss_kib"):
            v=r[key]
            if type(v) not in (int,float) or not math.isfinite(v) or v<=0:
                raise ValueError("Invalid benchmark metric")
    for key in ("sha256","reconciled_trades","quantity","trade_counts","statistics","attribution","counts"):
        if reference[key]!=optimized[key]:
            raise ValueError("Benchmark parity mismatch: "+key)
    return dict(status="PARITY_PASS",sha256=reference["sha256"],
        speedup=reference["elapsed_seconds"]/optimized["elapsed_seconds"],
        peak_rss_reduction_fraction=1-optimized["peak_rss_kib"]/reference["peak_rss_kib"],
        reference=reference,optimized=optimized,signal_eligible=False,
        execution_eligible=False,point_in_time_verified=False,execution_price_verified=False)

def main():
    if not sys.platform.startswith("linux"):
        raise RuntimeError("Linux required for RSS units")
    results=[]
    for mode in ("reference","optimized"):
        p=subprocess.run([sys.executable,"-m","src.services.ati_strategy_regression","--mode",mode],
            check=True,capture_output=True,text=True,timeout=3600)
        results.append(json.loads(p.stdout))
    print(json.dumps(compare(*results),sort_keys=True,allow_nan=False))

if __name__=="__main__":
    main()
