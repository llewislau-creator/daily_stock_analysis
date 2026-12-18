"""ATI V1.2 daily research rules inspired by DSA YAML; not calibrated or trade eligible."""
import math
from datetime import datetime, timezone
from src.services.ati_strategy_timeframes import evaluate_timeframes
import pandas as pd
from src.services.ati_scanner_factors import compute_factors, relative_strength

STRATEGIES = ("bull_trend","vcp_breakout","momentum_quality","shrink_pullback",
              "volume_breakout","turtle_donchian","ma_golden_cross","bollinger_squeeze")
VERSION = "1.2"

def evaluate_strategies(symbol, history, benchmarks, regime, *, now=None):
    now = now or datetime.now(timezone.utc)
    stock = compute_factors(symbol, history, now=now)
    out = dict(version=VERSION,symbol=symbol,status="unavailable",signal_eligible=False,
               quality=stock["quality"],strategies=[],timeframes=None,limitations=[
               "Uncalibrated daily technical subset of DSA rules; news, fundamentals, ADX and chip distribution not evaluated.",
               "No execution authorization or independent price certification."])
    def unavailable(reason):
        return dict(out,reason=reason,strategies=[dict(strategy=s,status="UNAVAILABLE",score=None,short_term="UNAVAILABLE",swing="UNAVAILABLE",signal_eligible=False) for s in STRATEGIES])
    if stock["status"]!="research_only":
        return unavailable(stock.get("reason","Quality gate"))
    if not isinstance(regime, dict) or regime.get("version") != "1":
        return unavailable("Unsupported market regime version")
    score = regime.get("score")
    if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 100:
        return unavailable("Invalid market regime score")
    rs = relative_strength(stock,benchmarks)
    if rs is None or regime.get("signal_eligible") is not False or regime.get("regime")!="UNVERIFIED" or regime.get("latest_date")!=stock["latest_date"] or regime.get("research_regime") not in ("STRONG_BULL","BULL","NEUTRAL","BEAR","HIGH_RISK") or regime.get("score") is None:
        return unavailable("Market context unavailable")
    tf = evaluate_timeframes(history, now=now)
    out["timeframes"] = tf
    if tf.get("status") != "research_only" or tf.get("signal_eligible") is not False or tf.get("latest_date") != stock["latest_date"]:
        return unavailable("Timeframe context unavailable")
    def mode_filter(mode, state):
        confirmation = tf.get(mode)
        if confirmation not in ("ALIGNED","MIXED","RESTRICTED"):
            return "UNAVAILABLE"
        if regime["research_regime"] in ("BEAR","HIGH_RISK") or confirmation == "RESTRICTED":
            return "RESTRICTED"
        if state not in ("READY","TRIGGERED"):
            return "NO_SETUP"
        return confirmation
    df=pd.DataFrame(history["data"])
    c,h,l,v=(df[k].astype(float) for k in ("close","high","low","volume"))
    f=stock["factors"]; p=f["close"]
    ma={n:c.rolling(n).mean() for n in (5,10,20,50,60,200)}
    m=lambda n:float(ma[n].iloc[-1])
    prior=lambda n:float(h.iloc[-n-1:-1].max())
    r5=float(v.iloc[-6:-1].mean())
    if r5<=0:
        return unavailable("Invalid five-day volume baseline")
    rv=float(v.iloc[-1]/r5)
    short=m(5)>=m(10)>=m(20) and m(20)>ma[20].iloc[-6]
    long=p>m(20)>m(50)>m(200)
    high20=prior(20); high55=prior(55)
    old=float(h.iloc[-31:-11].max()-l.iloc[-31:-11].min())
    recent=float(h.iloc[-11:-1].max()-l.iloc[-11:-1].min())
    contraction=old>0 and recent/old<.70
    mid=ma[20]; sd=c.rolling(20).std(ddof=0); upper=mid+2*sd
    bw=4*sd/mid*100
    squeeze=bool(bw.iloc[-2]<=bw.iloc[-61:-1].quantile(.25) or bw.iloc[-2]<8)
    returns=c.pct_change().dropna()
    r60=returns.tail(60); vol=float(r60.std(ddof=1))
    sharpe=float(r60.mean()/vol*252**.5) if vol>0 else None
    hv=float(returns.tail(20).std(ddof=1)*252**.5*100)
    window=c.tail(61); dd=float((window/window.cummax()-1).min()*100)
    roc60=float((p/c.iloc[-61]-1)*100)
    vwap=float((c*v).tail(20).sum()/v.tail(20).sum()) if v.tail(20).sum()>0 else None
    obv=(c.diff().fillna(0).map(lambda x:1 if x>0 else -1 if x<0 else 0)*v).cumsum()
    rising=bool(obv.iloc[-1]>obv.iloc[-6])
    def cross_events(a,b):
        x=ma[a]-ma[b]; baseline=v.shift(1).rolling(5).mean()
        events=[]
        for i in range(len(c)-3,len(c)):
            if x.iloc[i]>0 and x.iloc[i-1]<=0:
                ratio=float(v.iloc[i]/baseline.iloc[i]) if baseline.iloc[i]>0 else None
                events.append(dict(pair=f"{a}/{b}",date=str(df["date"].iloc[i]),rvol5=ratio,confirmed=bool(ratio is not None and ratio>1.2 and x.iloc[-1]>0 and 0<=p/float(ma[b].iloc[-1])-1<.05)))
        return events
    events=[e for a,b in ((5,10),(10,20),(50,200)) for e in cross_events(a,b)]
    def add(name, checks, trigger, ready, metrics=None):
        checks={k:bool(val) for k,val in checks.items()}
        passed=sum(checks.values()); total=len(checks)
        state="TRIGGERED" if all(checks.values()) and trigger else "READY" if all(checks.values()) and ready else "FORMING" if passed>=total/2 else "NO_SETUP"
        out["strategies"].append(dict(strategy=name,status=state,score=round(100*passed/total,4),
            checks=checks,metrics=metrics or {},short_term=mode_filter("short_term",state),
            swing=mode_filter("swing",state),signal_eligible=False))
    add("bull_trend",dict(short_trend=short,long_trend=long,price_near_ma5=0<=p/m(5)-1<=.05,not_extended=p/m(20)-1<=.10),p>c.iloc[-2] and rv>=1,True)
    add("vcp_breakout",dict(stage2=p>m(20)>m(60) and m(20)>ma[20].iloc[-6] and roc60>0,
        near_high=p>=.88*prior(60),contraction=contraction,squeeze=squeeze),high20<p<=1.05*high20 and rv>=1.5 and rising,rv<=.85,dict(pivot=high20,contraction_ratio=recent/old if old>0 else None))
    add("momentum_quality",dict(momentum=f["roc20"]>0 and roc60>0,sharpe=sharpe is not None and sharpe>=1,
        not_overheated=not ((p/c.iloc[-6]-1)>.15 and (p/m(5)-1)>.05),drawdown=dd>=-15,volatility=hv<=45,relative_strength=min(rs.values())>0,
        flow=vwap is not None and 0<=p/vwap-1<=.05 and rising),True,False,dict(roc60=roc60,sharpe60_zero_rf=sharpe,hv20=hv,maxdd60=dd,close_weighted_vwap20=vwap))
    near=abs(p/m(5)-1)<=.01 or abs(p/m(10)-1)<=.02
    add("shrink_pullback",dict(short_trend=m(5)>m(10)>m(20) and short,long_trend=long,near_support=near,low_volume=rv<.7,hold_support=p>=m(20) and p/m(5)-1<.02),p>=m(5) and p>c.iloc[-2],True)
    close_position=(p-l.iloc[-1])/(h.iloc[-1]-l.iloc[-1]) if h.iloc[-1]>l.iloc[-1] else 0
    add("volume_breakout",dict(near_pivot=.97*high20<=p<=1.05*high20,volume=rv>2,strong_close=close_position>=.7),p>high20,True,dict(pivot=high20,rvol5=rv))
    add("turtle_donchian",dict(trend=m(20)>ma[20].iloc[-6],near_pivot=p>=.97*high20),p>high20,True,dict(high20=high20,high55=high55,system1_breakout=p>high20,system2_breakout=p>high55,prior_low10=float(l.iloc[-11:-1].min())))
    add("ma_golden_cross",dict(recent_cross=bool(events),confirmed_event=any(e["confirmed"] for e in events),
        macd=f["macd_bar"]>0),True,False,dict(events=events,ma200_cross_history_sufficient=len(c)>=203))
    add("bollinger_squeeze",dict(prior_squeeze=squeeze,upward=p>m(20),volume=rv>=1.5 or rising),
        p>upper.iloc[-2] and bw.iloc[-1]>bw.iloc[-2],True,dict(prior_upper=float(upper.iloc[-2]),prior_bandwidth=float(bw.iloc[-2]),bandwidth=float(bw.iloc[-1])))
    out.update(status="research_only",latest_date=stock["latest_date"],market_regime=regime["research_regime"],
               market_filter="restricted" if regime["research_regime"] in ("BEAR","HIGH_RISK") else "research_only",
               relative_strength=rs)
    return out
