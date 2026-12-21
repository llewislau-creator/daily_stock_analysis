"""Independent research trade accounts, not a shared portfolio or verified fills."""
from copy import deepcopy
from decimal import Decimal as D, Context, localcontext
from hashlib import sha256
import json
from src.services.ati_cash_ledger import CashPositionLedger
from src.services.ati_transaction_costs import quote_cost
from src.services.ati_simulated_execution import ExecutionCandidate
from src.services.ati_exit_execution import exit_cost
from src.services.ati_historical_clock import historical_events,EventKind
from src.services.ati_signal_replay import LOCKS,MODES
from src.services.ati_strategy_engine import STRATEGIES
from src.services.ati_price_conversion import positive

class StrategyTradeLedger:
    def __init__(self,bounds,manifest_id):
        self._manifest=manifest_id
        self._events={e.at:e for e in historical_events(bounds) if e.kind in (EventKind.SESSION_OPEN,EventKind.SESSION_CLOSE)}
        self._sessions={d:i for i,d in enumerate(sorted({e.session for e in self._events.values()}))}
        self._trades={}
        self._accounts={}
        self._last=None

    def _event(self,at):
        e=self._events[at]
        if self._last is not None and e.sequence<self._last: raise ValueError("Reverse settlement")
        return e

    def enter(self,candidate,conversion,observation,*,quantity):
        cid=candidate["candidate_id"]
        identity=[self._manifest,candidate["symbol"],candidate["strategy"],candidate["mode"],candidate["decision_at"]]
        if cid!=sha256(json.dumps(identity,separators=(",",":")).encode()).hexdigest(): raise ValueError("Invalid candidate identity")
        if candidate["strategy"] not in STRATEGIES or candidate["mode"] not in MODES or candidate["status"]!="PENDING": raise ValueError("Invalid candidate")
        if any(x.get(k) is not False for x in (candidate,conversion,observation) for k in LOCKS): raise ValueError("Research locks required")
        if conversion["manifest_id"]!=self._manifest or conversion["candidate_id"]!=cid or conversion["symbol"]!=candidate["symbol"] or conversion["decision_at"]!=candidate["decision_at"] or conversion["status"]!="research_only": raise ValueError("Invalid conversion")
        e=self._event(observation["at"])
        if e.kind!=EventKind.SESSION_OPEN or e.at!=conversion["scheduled_at"] or e.at<=candidate["decision_at"] or observation["candidate_id"]!=cid or observation["status"]!="OPEN" or observation["reason"]!="HYPOTHETICAL_OPEN": raise ValueError("Invalid entry")
        tid=sha256(("trade-v1:"+cid).encode()).hexdigest()
        if tid in self._trades: raise ValueError("Duplicate trade")
        p=positive(D(observation["reference_price"]))
        levels=conversion["levels"]
        s,l,h,t,u=(positive(D(levels[k])) for k in ("stop_loss","entry_low","entry_high","target1","target2"))
        if not s<l<=p<=h<t<u: raise ValueError("Invalid entry levels")
        q=quote_cost(ExecutionCandidate(tid+":BUY",candidate["symbol"],"BUY",quantity,e.session,e.at,"PRICE_AVAILABLE",p,None))
        account=CashPositionLedger()
        account.settle(q)
        with localcontext(Context(prec=80)):
            risk=(q.simulated_price-s)*quantity
        trade=dict(trade_id=tid,candidate_id=cid,manifest_id=self._manifest,symbol=candidate["symbol"],strategy=candidate["strategy"],mode=candidate["mode"],entry_regime=candidate["research_regime"],status="OPEN",entry=q,exit=None,initial_risk=risk,levels=deepcopy(levels),**{k:False for k in LOCKS})
        self._trades[tid]=trade; self._accounts[tid]=account; self._last=e.sequence
        return deepcopy(trade)

    def close(self,trade_id,observation,*,confirmed_at=None):
        old=self._trades[trade_id]
        if old["status"]!="OPEN": raise ValueError("Already closed")
        e=self._events[observation["at"]]
        confirmation=self._event(confirmed_at or e.at)
        if confirmation.session!=e.session or confirmation.sequence<e.sequence: raise ValueError("Invalid confirmation")
        buy=old["entry"]
        if e.session!=observation["session"] or e.at<=buy.at: raise ValueError("Invalid exit time")
        if observation["reason"] not in ("GAP_STOP","GAP_TARGET","STOP_LOSS","STOP_FIRST_COLLISION","PROFIT_TARGET"): raise ValueError("Invalid exit reason")
        if (observation["reason"].startswith("GAP_"))!=(e.kind==EventKind.SESSION_OPEN): raise ValueError("Invalid exit phase")
        sell=exit_cost(observation,order_id=trade_id+":SELL",symbol=old["symbol"],quantity=buy.quantity)
        account=deepcopy(self._accounts[trade_id])
        settled=account.settle(sell)
        with localcontext(Context(prec=80)):
            gross=sell.reference_notional-buy.reference_notional
            costs=buy.total_cost+sell.total_cost
            net=settled.realized_pnl
            if net!=gross-costs or account.positions(): raise ValueError("Settlement reconciliation")
            trade=dict(old,status="CLOSED",confirmed_at=confirmation.at,exit=sell,exit_reason=observation["reason"],gross_pnl=gross,net_pnl=net,commission=buy.commission+sell.commission,slippage=buy.slippage_cost+sell.slippage_cost,rounding=buy.rounding_adjustment+sell.rounding_adjustment,total_cost=costs,r_multiple=net/old["initial_risk"],holding_sessions=self._sessions[e.session]-self._sessions[buy.session]+1)
        self._trades[trade_id]=trade; self._accounts[trade_id]=account; self._last=confirmation.sequence
        return deepcopy(trade)

    def quarantine(self,trade_id,at,reason):
        e=self._event(at)
        old=self._trades[trade_id]
        if old["status"]!="OPEN" or not reason: raise ValueError("Invalid quarantine")
        self._trades[trade_id]=dict(old,status="QUARANTINED",quarantine_at=at,quarantine_reason=reason)
        self._last=e.sequence

    def snapshot(self):
        return deepcopy(dict(manifest_id=self._manifest,trades=list(self._trades.values()),accounting_scope="independent_trade_accounts",**{k:False for k in LOCKS}))
