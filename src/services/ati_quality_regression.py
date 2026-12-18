"""Read-only regression CLI. No network, orders, or database writes."""
import argparse
import copy
import time
import pandas as pd
from src.services.ati_snapshot_reader import build_manifest, read_manifest
from src.services.ati_point_in_time import calendar, cutoff, execution_allowed
from src.services.ati_calendar_alignment import align_rows
from src.services.ati_corporate_actions import audit_rows
from src.services.ati_dynamic_eligibility import assess_symbol, evaluate_manifest, apply_benchmark_gate, BENCHMARKS

def run(bounds, suite):
    started = time.monotonic()
    symbols = ["AAPL", *BENCHMARKS]
    manifest = build_manifest(bounds, **({} if suite == "historical" else {"symbols":symbols}))
    snapshots = read_manifest(manifest)
    original = copy.deepcopy(snapshots)
    cal = calendar(bounds)
    stamp = cal.session_close(pd.Timestamp(bounds["end"]))
    checks = []
    def check(name, value):
        checks.append(bool(value))
        print(name, "PASS" if value else "FAIL", flush=True)
    def locked(r):
        return r.get("signal_eligible") is False and r.get("execution_eligible") is False and r.get("point_in_time_verified") is False
    if suite == "faults":
        rows = snapshots["AAPL"]["rows"]
        normal = assess_symbol("AAPL", rows, bounds, stamp)
        check("NORMAL", all(v["research_eligible"] for v in normal["modes"].values()))
        for i,value in enumerate([-1, None, True, float("nan"), float("inf"), 1.5, 2**53, 10**400]):
            sample = copy.deepcopy(rows)
            sample[-1]["Volume"] = value
            audit = audit_rows("AAPL",sample,bounds,stamp)
            r = assess_symbol("AAPL",sample,bounds,stamp)
            check("VOLUME_"+str(i), audit["status"]=="invalid" and any(x["reason"]=="INVALID_VOLUME" for x in audit["issues"]) and not audit["rows"] and all("INVALID_DATA" in v["reasons"] and not v["research_eligible"] for v in r["modes"].values()) and locked(r))
        for value in (0, 100):
            sample = copy.deepcopy(rows)
            sample[-1]["Volume"] = value
            check("VALID_VOLUME_"+str(value),audit_rows("AAPL",sample,bounds,stamp)["status"]!="invalid")
        base = evaluate_manifest(manifest,stamp)
        check("BASE_BENCHMARKS",all(v["research_eligible"] for v in base["benchmarks"].values()))
        for s in BENCHMARKS:
            sample = copy.deepcopy(snapshots[s]["rows"])
            sample[-1]["High"] = 0
            reports = copy.deepcopy(base["reports"])
            reports[s] = assess_symbol(s,sample,bounds,stamp)
            gate = apply_benchmark_gate(reports)
            check("INVALID_BENCHMARK_"+s,all(not v["research_eligible"] and s in v["unavailable"] for v in gate.values()) and all(not v["research_eligible"] and "BENCHMARK_UNAVAILABLE" in v["reasons"] for v in reports["AAPL"]["modes"].values()) and locked(reports[s]))
        sample = copy.deepcopy(snapshots["VIX"]["rows"])
        sample[-1]["Volume"] = None
        check("VIX_NO_VOLUME",audit_rows("VIX",sample,bounds,stamp)["status"]!="invalid")
        sample[-1]["Volume"] = -1
        check("VIX_BAD_VOLUME",audit_rows("VIX",sample,bounds,stamp)["status"]=="invalid")
        prev = cal.previous_session(pd.Timestamp(bounds["end"]))
        earlier = cal.session_close(prev)
        sample = copy.deepcopy(rows)
        sample[-1]["Volume"] = -1
        check("FUTURE_FAULT_ISOLATION",assess_symbol("AAPL",sample,bounds,earlier)==assess_symbol("AAPL",rows,bounds,earlier))
    else:
        dates = sorted(set([bounds["start"],bounds["end"]] + [s.date().isoformat() for s in cal.sessions_in_range(bounds["start"],bounds["end"]) if s.month==12 and cal.next_session(s).year!=s.year]))
        for d in dates:
            tick = time.monotonic()
            at = cal.session_close(pd.Timestamp(d))
            view = cutoff(manifest,at)
            result = evaluate_manifest(manifest,at)
            check(d+"_UNIVERSE",set(view["series"])==set(result["reports"])==set(snapshots))
            for s,snap in snapshots.items():
                alignment = align_rows(s,snap["rows"],bounds,at)
                audit = audit_rows(s,snap["rows"],bounds,at)
                r = result["reports"][s]
                series = view["series"][s]
                check(d+"_"+s, alignment["rows"]==series["daily"] and audit["status"]!="invalid" and audit["rows"]==series["daily"] and r["daily_count"]==len(series["daily"]) and r["weekly_count"]==len(series["weekly"]) and r["monthly_count"]==len(series["monthly"]) and r["latest_session"]==view["latest_completed_session"] and all(x["date"]<=d for x in audit["events"]+audit["factors"]+audit["warnings"]) and audit["adjustment_applied"] is False and alignment["imputed_rows"]==audit["imputed_rows"]==r["imputed_rows"]==0 and locked(audit) and locked(r) and all(v["research_eligible"]==(not v["reasons"]) and v["signal_eligible"] is False and v["execution_eligible"] is False for v in r["modes"].values()))
            check(d+"_GLOBAL_LOCK",locked(result) and view["signal_eligible"] is False and view["point_in_time_verified"] is False)
            check(d+"_T_PLUS_ONE",not execution_allowed(view,at) and (view["earliest_execution_at"] is None or execution_allowed(view,view["earliest_execution_at"])))
            print("CHECKPOINT_SECONDS",d,round(time.monotonic()-tick,3),flush=True)
    check("ORIGINAL_PRESERVED",snapshots==original and read_manifest(manifest)==original)
    print("TOTAL_PASS:",sum(checks),"/",len(checks),flush=True)
    print("ELAPSED_SECONDS:",round(time.monotonic()-started,3),flush=True)
    return all(checks)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite",choices=["faults","historical"],required=True)
    parser.add_argument("--start",required=True)
    parser.add_argument("--warmup",required=True)
    parser.add_argument("--end",required=True)
    args = parser.parse_args()
    bounds = {"start":args.start,"warmup":args.warmup,"end":args.end,"end_exclusive":(pd.Timestamp(args.end)+pd.Timedelta(days=1)).date().isoformat()}
    raise SystemExit(0 if run(bounds,args.suite) else 1)

if __name__ == "__main__":
    main()
