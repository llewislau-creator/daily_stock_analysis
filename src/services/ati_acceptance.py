"""Read-only five-year ATI regression and JSON acceptance report."""
import argparse
from decimal import Decimal
import hashlib
import io
import json
import time
import unittest
from collections import Counter
from dataclasses import asdict
from datetime import date,timedelta
from decimal import Decimal as D, localcontext, ROUND_HALF_UP
from unittest.mock import patch

def historical():
    from src.services.ati_snapshot_reader import build_manifest,read_manifest
    from src.services.ati_point_in_time import calendar
    from src.services.ati_historical_clock import historical_events,EventKind
    from src.services.ati_order_manager import OrderManager,OrderStatus
    from src.services.ati_simulated_execution import opening_candidates
    from src.services.ati_transaction_costs import quote_cost
    b=dict(start="2021-12-17",warmup="2020-12-17",end="2026-12-17",end_exclusive="2026-12-18")
    mf=build_manifest(b); sn=read_manifest(mf)
    def require(ok,label):
        if not ok: raise AssertionError(label)
    require(mf["manifest_id"]=="1cbff908b2df0c1dd84064f2e780e89aba76c4ac1422baae1c4f3bcd3adf7abc","baseline manifest")
    sy=sorted(set(sn)-{"SPY","QQQ","IWM","VIX"})
    require(len(sn)==50 and len(sy)==46 and sum(len(s["rows"]) for s in sn.values())==70076,"coverage")
    ix={}
    for s in sy:
        ix[s]={r["date"]:r for r in sn[s]["rows"]}
        require(len(ix[s])==len(sn[s]["rows"]),"duplicate dates "+s)
    cal=calendar(b); events=list(historical_events(b))
    ds=[e.session for e in events if e.kind==EventKind.SESSION_OPEN]
    require(len(ds)==1255 and len(events)==5020,"clock")
    def replay():
        h=hashlib.sha256(); counts=Counter()
        with patch("src.services.ati_historical_clock.calendar",return_value=cal),localcontext() as ctx:
            ctx.prec=100
            for i,(s,d) in enumerate(zip(ds,ds[1:]),1):
                w=dict(b,start=s,end=d,end_exclusive=(date.fromisoformat(d)+timedelta(days=1)).isoformat())
                m=OrderManager(w); e=m._events
                require(len(e)==8 and e[4].at==events[i*4].at,"window")
                for x in e[:4]: m.advance(x)
                for k in sy: m.submit(k,"BUY",10)
                orders=m.orders(); m.advance(e[4])
                rows={k:{"date":d,"Open":ix[k][d]["Open"]} for k in sy if d in ix[k]}
                cs=opening_candidates(m,rows)
                require(len(cs)==46,"candidate count")
                for c,o in zip(cs,orders):
                    require((c.order_id,c.symbol,c.side,c.quantity,c.at)==(o.order_id,o.symbol,o.side,o.quantity,o.scheduled_at),"order identity")
                    require(c.session==d and not any((c.signal_eligible,c.execution_eligible,c.point_in_time_verified,c.execution_price_verified)),"candidate locks")
                    raw=rows.get(o.symbol)
                    if raw is None:
                        require(c.status=="REJECTED" and c.reason=="MISSING_OPEN_ROW" and c.reference_price is None,"missing row")
                        counts["missing"]+=1
                        continue
                    p=D(str(raw["Open"]))
                    require(c.status=="PRICE_AVAILABLE" and c.reference_price==p,"reference price")
                    for side in ("BUY","SELL"):
                        from dataclasses import replace
                        q=quote_cost(replace(c,side=side))
                        exact=p*10*(D("1.001") if side=="BUY" else D(".999"))
                        gross=exact.quantize(D(".01"),rounding=ROUND_HALF_UP)
                        cash=-gross-D(1) if side=="BUY" else gross-D(1)
                        require(q.gross_amount==gross and q.cash_flow==cash and q.commission==D(1),"cost arithmetic")
                        require(q.total_cost==(-cash-p*10 if side=="BUY" else p*10-cash),"cost identity")
                        require(not any((q.signal_eligible,q.execution_eligible,q.point_in_time_verified,q.execution_price_verified)),"quote locks")
                        h.update(json.dumps(asdict(q),default=str,sort_keys=True,separators=(",",":")).encode()+b"\n")
                        counts["quotes"]+=1
                    counts["available"]+=1
                require(m.orders()==orders and m.due()==orders,"order mutation")
                m.advance(e[5])
                require(all(o.status is OrderStatus.EXPIRED for o in m.orders()),"expiration")
                for x in e[6:]: m.advance(x)
        return dict(counts),h.hexdigest()
    a=replay(); z=replay()
    require(a==z,"determinism")
    require(a[0]=={"available":53651,"missing":4033,"quotes":107302},"baseline counts")
    require(build_manifest(b)==mf and read_manifest(mf)==sn,"snapshot integrity")
    return {"manifest_id":mf["manifest_id"],"per_replay":a[0],"replays":2,"quote_sha256":a[1]}

def _unsupported(x):
    raise TypeError(type(x).__name__)

def main():
    p=argparse.ArgumentParser(); p.add_argument("--historical",action="store_true"); p.add_argument("--strategy-historical",action="store_true"); args=p.parse_args()
    t=time.perf_counter(); stream=io.StringIO()
    result=unittest.TextTestRunner(stream=stream,verbosity=2).run(unittest.defaultTestLoader.discover("tests/ati"))
    report={"schema_version":1,"unit":{"tests":result.testsRun,"failures":len(result.failures),"errors":len(result.errors),"skipped":len(result.skipped),"passed":result.wasSuccessful() and result.testsRun>0 and not result.skipped},"historical":{"status":"NOT_RUN"},"signal_eligible":False,"execution_eligible":False,"point_in_time_verified":False,"execution_price_verified":False}
    if args.historical and report["unit"]["passed"]:
        try:
            from src.services.ati_regime_regression import historical_regression
            report["historical"]={"status":"PASS",**historical()}
            report["historical"]["regime"]={"status":"PASS",**historical_regression()}
        except Exception as exc: report["historical"]={"status":"FAIL","error":str(exc)}
    report["strategy_historical"]={"status":"NOT_RUN"}
    if args.strategy_historical and report["unit"]["passed"]:
        try:
            from src.services.ati_strategy_regression import historical_strategy_regression
            report["strategy_historical"]=historical_strategy_regression()
        except Exception as exc: report["strategy_historical"]={"status":"FAIL","error":str(exc)}
    report["passed"]=report["unit"]["passed"] and (not args.historical or report["historical"]["status"]=="PASS")
    report["passed"]=report["passed"] and (not args.strategy_historical or report["strategy_historical"]["status"]=="PASS")
    report["elapsed_seconds"]=round(time.perf_counter()-t,3)
    print(stream.getvalue()); print(json.dumps(report,sort_keys=True,allow_nan=False,default=lambda x: str(x) if isinstance(x,Decimal) else _unsupported(x)))
    return 0 if report["passed"] else 1

if __name__=="__main__":
    raise SystemExit(main())
