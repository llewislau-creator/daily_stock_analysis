"""Five-year historical regime acceptance, read-only and research-only."""
import time
from collections import Counter
from src.services.ati_snapshot_reader import VerifiedSnapshotContext,build_manifest,canonical,digest
from src.services.ati_historical_regime import HistoricalRegime
from src.services.ati_incremental_regime import IncrementalRegime
from src.services.ati_regime_transitions import analyze_transitions
from src.services.ati_historical_risk import historical_size
from src.services.ati_historical_strategy import HistoricalStrategy
from src.services.ati_strategy_engine import STRATEGIES

def historical_regression():
    b=dict(start="2021-12-17",warmup="2020-12-17",end="2026-12-17",end_exclusive="2026-12-18")
    mf=build_manifest(b)
    def require(ok,label):
        if not ok: raise AssertionError(label)
    require(mf["manifest_id"]=="1cbff908b2df0c1dd84064f2e780e89aba76c4ac1422baae1c4f3bcd3adf7abc","regime manifest")
    c=VerifiedSnapshotContext(mf)
    ref=HistoricalRegime(c)
    sessions=ref._cal.sessions_in_range(b["start"],b["end"])
    require(len(sessions)==1255,"regime sessions")
    stamps=[ref._cal.session_close(s) for s in sessions]
    locks=("signal_eligible","execution_eligible","point_in_time_verified","execution_price_verified")
    t=time.perf_counter()
    reference=[ref.evaluate(s) for s in stamps]
    reference_seconds=time.perf_counter()-t
    def replay():
        t=time.perf_counter()
        engine=IncrementalRegime(c)
        rows=[engine.advance(s) for s in stamps]
        return rows,time.perf_counter()-t
    rows,seconds=replay()
    again,seconds2=replay()
    require(rows==reference==again,"full regime parity")
    h=digest(canonical(rows))
    require(h==digest(canonical(again)),"regime determinism")
    require(h=="7d665dc00d5ea2cbbae477bef0a9bfd0abd9df764ba9defe5818aa0d4b20241d","accepted regime baseline")
    stats=analyze_transitions(b,rows)
    require(sum(v["sessions"] for v in stats["distribution"].values())==1255,"distribution")
    require(stats["observed_pairs"]+stats["excluded_pairs"]==1254,"transition conservation")
    account=dict(equity=100000,cash=100000,entry_low=100,entry_high=100,stop_loss=95,target1=110,existing_stock_value=0,existing_sector_value=0,existing_heat=0,position_count=0,existing_symbol=False,peak_equity=100000)
    counts=Counter()
    for stamp,r in zip(stamps,rows):
        require(all(r.get(k) is False for k in locks),"regime locks")
        label=r["research_regime"]
        if label is not None:
            require(r["latest_date"]==stamp.tz_convert("America/New_York").date().isoformat(),"regime date")
            if r["benchmarks"]["VIX"]["close"]>=35:
                require(label=="HIGH_RISK" and r["risk_override"],"VIX override")
        risk=historical_size(b,r,as_of=stamp,manifest_id=c.manifest_id,account=account)
        require(all(risk.get(k) is False for k in locks),"risk locks")
        allowed=label in ("BULL","STRONG_BULL","NEUTRAL")
        require(risk["shares"]==(100 if allowed else 0),"historical sizing")
        counts["allowed" if allowed else "blocked"]+=1
    strategy=HistoricalStrategy(c)
    sc=Counter()
    for i in (0,250,500,750,1000,1254):
        for symbol in ("AAPL","MSFT","NVDA","SPCX","ROKU"):
            r=strategy.evaluate(symbol,stamps[i])
            require(all(r.get(k) is False for k in locks),"strategy locks")
            require(r["regime"]==rows[i],"strategy regime parity")
            sc[r["status"]]+=1
            if r["status"]=="research_only":
                require(tuple(x["strategy"] for x in r["analysis"]["analysis"]["strategies"])==STRATEGIES,"strategy catalog")
                require(len(r["analysis"]["setups"])==16,"strategy modes")
                require(r["execution_levels_available"] is False,"adjusted execution lock")
    require(sc["research_only"]>0,"no usable strategy samples")
    require(build_manifest(b)==mf,"manifest unchanged")
    return dict(manifest_id=c.manifest_id,sessions=1255,parity_sessions=1255,replays=2,
        timeline_sha256=h,reference_seconds=round(reference_seconds,3),
        incremental_seconds=[round(seconds,3),round(seconds2,3)],
        distribution=stats["distribution"],transition_matrix=stats["transition_matrix"],
        observed_pairs=stats["observed_pairs"],excluded_pairs=stats["excluded_pairs"],
        risk_override_sessions=stats["risk_override_sessions"],risk_gate=dict(counts),
        strategy_samples=dict(sc),strategy_sample_count=30,
        **{k:False for k in locks})
