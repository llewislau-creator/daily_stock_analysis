"""Reference atomic research replay; explicit fixed quantity, no shared capital."""
from copy import deepcopy,copy
from decimal import Decimal
from src.services.ati_historical_entry_exit import HistoricalEntryExit
from src.services.ati_strategy_trade_ledger import StrategyTradeLedger
from src.services.ati_exit_execution import resolve_exit
from src.services.ati_historical_clock import EventKind
from src.services.ati_signal_replay import LOCKS

class AtomicSettlement:
    def __init__(self,context,*,quantity):
        if type(quantity) is not int or not 1<=quantity<=2**53-1: raise ValueError("Invalid quantity")
        self._engine=HistoricalEntryExit(context,resolve_exits=True)
        self._ledger=StrategyTradeLedger(context._bounds,context.manifest_id)
        self._quantity=quantity
        self._failed=False

    def step(self,event,*,symbols=()):
        if self._failed: raise RuntimeError("Settlement failed")
        try:
            # Immutable context and row index are shared, mutable state is staged.
            original=self._engine
            memo={id(original._rows):original._rows,id(original._calendar):original._calendar,id(original._gate):original._gate}
            # Snapshot context is immutable and contains mapping proxies.
            context=original._gate._c
            memo[id(context)]=context
            memo[id(original._events)]=original._events
            engine=deepcopy(original,memo)
            # Ledger methods replace records and copy an account before settlement.
            # Existing records/accounts are read-only during this transaction.
            ledger=copy(self._ledger)
            ledger._trades=dict(self._ledger._trades)
            ledger._accounts=dict(self._ledger._accounts)
            pending=deepcopy(engine._pending)
            opened=deepcopy(engine._open)
            candidates={cid:deepcopy(engine._mode._items[cid]) for cid in pending}
            observations=engine.step(event,symbols=symbols)
            ids={t["candidate_id"]:t["trade_id"] for t in ledger._trades.values()}
            for o in observations:
                cid=o["candidate_id"]
                if any(o.get(k) is not False for k in LOCKS): raise ValueError("Research locks")
                if o["status"]=="OPEN":
                    q=pending[cid]; c=candidates[cid]
                    if engine._gate.convert(c)!=q: raise ValueError("Conversion mismatch")
                    row=engine._rows[c["symbol"]][event.session]
                    if row["date"]!=event.session or Decimal(str(row["Open"]))!=Decimal(o["reference_price"]): raise ValueError("Entry evidence mismatch")
                    t=ledger.enter(c,q,o,quantity=self._quantity)
                    ids[cid]=t["trade_id"]
                elif o["status"]=="CLOSED":
                    q=opened[cid]; result=engine._exits[cid]
                    source=next(e for e in engine._events if e.at==result["at"] and e.kind in (EventKind.SESSION_OPEN,EventKind.SESSION_CLOSE))
                    row=engine._rows[q["symbol"]][source.session]
                    if resolve_exit(source,row,q["levels"],entry_session=q["scheduled_at"][:10])!=result: raise ValueError("Exit evidence mismatch")
                    if not engine._holding_reviews.get(cid) or engine._holding_reviews[cid][-1]["status"]!="no_observed_issue": raise ValueError("Missing holding audit")
                    ledger.close(ids[cid],result,confirmed_at=event.at)
            for cid in sorted(engine._tainted.intersection(engine._open)):
                engine._mode.transition(cid,"QUARANTINED",event.at,reason="DATA_QUARANTINE")
                ledger.quarantine(ids[cid],event.at,"DATA_QUARANTINE")
                del engine._open[cid]
                engine._provisional.pop(cid,None)
            for t in ledger._trades.values():
                if engine._mode._items[t["candidate_id"]]["status"]!=t["status"]: raise ValueError("Lifecycle mismatch")
                account=ledger._accounts[t["trade_id"]]
                if t["status"]=="CLOSED":
                    if account.positions() or account.realized_pnl!=t["net_pnl"] or account.cash!=Decimal("100000.00")+t["net_pnl"]: raise ValueError("Financial mismatch")
                elif len(account.positions())!=1 or account.positions()[0].quantity!=t["entry"].quantity or account.cash!=Decimal("100000.00")+t["entry"].cash_flow: raise ValueError("Holding reconciliation")
            self._engine,self._ledger=engine,ledger
            return observations
        except Exception:
            self._failed=True
            raise

    def snapshot(self):
        return dict(replay=self._engine.snapshot(),ledger=self._ledger.snapshot(),quantity=self._quantity,failed=self._failed,**{k:False for k in LOCKS})
