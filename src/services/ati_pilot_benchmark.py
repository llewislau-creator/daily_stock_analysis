"""Linux research-only pilot supervisor; no database writes or plan changes."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from src.services.ati_benchmark_compare import compare

LIMIT=800_000_000
TIMEOUT=120
CG=Path("/sys/fs/cgroup")

def memory():
    return int((CG/"memory.current").read_text().strip())

def run(mode,sessions):
    if not sys.platform.startswith("linux") or not hasattr(os,"sched_getaffinity"):
        raise RuntimeError("Linux resource controls required")
    if int((CG/"memory.max").read_text().strip())<LIMIT or memory()>=500_000_000:
        raise RuntimeError("Insufficient container headroom")
    cpu=min(os.sched_getaffinity(0))
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        env=dict(os.environ,OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1",MKL_NUM_THREADS="1",NUMEXPR_NUM_THREADS="1")
        start=time.monotonic()
        p=subprocess.Popen([sys.executable,"-m","src.services.ati_strategy_regression","--mode",mode,"--sessions",str(sessions)],stdout=out,stderr=err,env=env,preexec_fn=lambda:os.sched_setaffinity(0,{cpu}))
        peak=memory()
        try:
            while True:
                peak=max(peak,memory())
                if peak>=LIMIT: raise RuntimeError("Container memory stop threshold")
                if time.monotonic()-start>=TIMEOUT: raise RuntimeError("Pilot timeout")
                if p.poll() is not None: break
                time.sleep(.1)
            if p.returncode:
                err.seek(0)
                raise RuntimeError("Pilot failed: "+err.read(4096).decode(errors="replace"))
            out.seek(0)
            r=json.load(out)
            if r["peak_rss_kib"]*1024>450_000_000: raise RuntimeError("Pilot RSS budget exceeded")
            if r["sessions"]!=sessions or r["events"]!=sessions*4 or r["evaluations"]!=sessions*46*16: raise ValueError("Pilot coverage mismatch")
            r["container_sampled_peak_bytes"]=peak
            return r
        finally:
            if p.poll() is None:
                p.kill()
            p.wait()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--sessions",type=int,choices=(5,20,60),required=True)
    args=parser.parse_args()
    a=run("reference",args.sessions)
    b=run("optimized",args.sessions)
    for k in ("manifest_id","sessions","events","evaluations"):
        if a[k]!=b[k]: raise ValueError("Pilot mismatch: "+k)
    result=compare(a,b)
    print(json.dumps(result,sort_keys=True,allow_nan=False))

if __name__=="__main__":
    main()
