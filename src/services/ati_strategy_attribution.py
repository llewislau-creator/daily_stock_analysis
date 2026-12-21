"""Descriptive independent-trade statistics, not portfolio returns."""
from collections import Counter
from decimal import Decimal as D, Context, localcontext
from src.services.ati_regime_transitions import LABELS,analyze_transitions
from src.services.ati_historical_clock import historical_events,EventKind
from src.services.ati_signal_replay import LOCKS,MODES
from src.services.ati_strategy_engine import STRATEGIES

def summarize(rows,minimum):
    n=len(rows)
    wins=sum(r["net_pnl"]>0 for r in rows)
    losses=sum(r["net_pnl"]<0 for r in rows)
    net=sum((r["net_pnl"] for r in rows),D(0))
    profit=sum((max(D(0),r["net_pnl"]) for r in rows),D(0))
    loss=sum((max(D(0),-r["net_pnl"]) for r in rows),D(0))
    return dict(trades=n,wins=wins,losses=losses,breakeven=n-wins-losses,
        sample_status="EMPTY" if not n else "INSUFFICIENT" if n<minimum else "DESCRIPTIVE",
        win_rate=D(wins)/n if n else None,
        gross_pnl=sum((r["gross_pnl"] for r in rows),D(0)),net_pnl=net,
        net_winning_profit=profit,net_losing_loss=loss,profit_factor=profit/loss if loss else None,
        expectancy=net/n if n else None,average_r=sum((r["r_multiple"] for r in rows),D(0))/n if n else None,
        average_holding_sessions=D(sum(r["holding_sessions"] for r in rows))/n if n else None,
        min_holding_sessions=min((r["holding_sessions"] for r in rows),default=None),
        max_holding_sessions=max((r["holding_sessions"] for r in rows),default=None),
        exit_reasons=dict(Counter(r["exit_reason"] for r in rows)))

def attribute(bounds,timeline,snapshot,*,minimum_sample=30):
    if type(minimum_sample) is not int or minimum_sample<1: raise ValueError("Invalid sample threshold")
    meta=analyze_transitions(bounds,timeline)
    if snapshot["manifest_id"]!=meta["manifest_id"] or snapshot["accounting_scope"]!="independent_trade_accounts" or any(snapshot.get(k) is not False for k in LOCKS): raise ValueError("Invalid ledger context")
    events=tuple(historical_events(bounds))
    closes={e.at:r["research_regime"] or "UNVERIFIED" for e,r in zip((e for e in events if e.kind==EventKind.SESSION_CLOSE),timeline)}
    visible={}; previous="UNVERIFIED"; decision={}
    for e in events:
        if e.kind==EventKind.SESSION_OPEN: visible[e.at]=previous; decision[e.at]=previous
        elif e.kind==EventKind.SESSION_CLOSE: previous=closes[e.at]; visible[e.at]=previous
    groups={(s,m,l):[] for s in STRATEGIES for m in MODES for l in LABELS[:-1]}
    matrix={l:{x:0 for x in LABELS} for l in LABELS[:-1]}
    seen=set(); open_count=0; closed=[]; records=[]
    with localcontext(Context(prec=80)):
        for t in snapshot["trades"]:
            tid=t["trade_id"]; key=(t["strategy"],t["mode"],t["entry_regime"])
            if tid in seen or t["manifest_id"]!=meta["manifest_id"] or any(t.get(k) is not False for k in LOCKS) or key not in groups or key[2] not in ("STRONG_BULL","BULL","NEUTRAL"): raise ValueError("Invalid trade attribution")
            seen.add(tid)
            if decision[t["entry"].at]!=key[2]: raise ValueError("Entry regime mismatch")
            if t["status"]=="OPEN": open_count+=1; continue
            if t["status"]!="CLOSED": raise ValueError("Invalid trade status")
            for k in ("gross_pnl","net_pnl","total_cost","r_multiple","initial_risk"):
                if type(t[k]) is not D or not t[k].is_finite(): raise ValueError("Invalid metric")
            if t["initial_risk"]<=0 or t["gross_pnl"]-t["total_cost"]!=t["net_pnl"] or t["net_pnl"]/t["initial_risk"]!=t["r_multiple"] or type(t["holding_sessions"]) is not int or t["holding_sessions"]<1 or t["exit"].at<=t["entry"].at: raise ValueError("Invalid reconciliation")
            label=visible[t["exit"].at]
            matrix[key[2]][label]+=1
            groups[key].append(t); closed.append(t)
            records.append(dict(trade_id=tid,entry_regime=key[2],exit_regime=label,exit_regime_basis="last_observable_close_at_exit_event"))
        return dict(manifest_id=meta["manifest_id"],minimum_sample=minimum_sample,accounting_scope="independent_trade_accounts",open_trades=open_count,closed_trades=len(closed),overall=summarize(closed,minimum_sample),groups=[dict(strategy=s,mode=m,entry_regime=l,**summarize(rows,minimum_sample)) for (s,m,l),rows in groups.items()],exit_regime_matrix=matrix,attribution=records,**{k:False for k in LOCKS})
