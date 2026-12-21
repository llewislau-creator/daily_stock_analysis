"""Reference atomic research replay; explicit fixed quantity, no shared capital."""
from copy import deepcopy,copy
from decimal import Decimal
from src.services.ati_historical_entry_exit import HistoricalEntryExit
from src.services.ati_strategy_trade_ledger import StrategyTradeLedger
from src.services.ati_exit_execution import resolve_exit
from src.services.ati_historical_clock import EventKind
from src.services.ati_signal_replay import LOCKS
from src.services.ati_incremental_factors import IncrementalFactors
from src.services.ati_historical_factors import SharedDecisionContext

class AtomicSettlement:
    def __init__(self,context,*,quantity,incremental=False,audit_write_set=False,decision_context=None,shadow_factors=False):
        if type(quantity) is not int or not 1<=quantity<=2**53-1: raise ValueError("Invalid quantity")
        if shadow_factors and decision_context is None:
            decision_context=SharedDecisionContext(context)
        self._engine=HistoricalEntryExit(context,resolve_exits=True,decision_context=decision_context)
        self._shadow=IncrementalFactors(context,decision_context=decision_context) if shadow_factors else None
        self._ledger=StrategyTradeLedger(context._bounds,context.manifest_id)
        self._quantity=quantity
        self._failed=False
        self._incremental=incremental
        self._audit_write_set=audit_write_set
        self._last_write_set=()

    def step(self,event,*,symbols=()):
        if self._failed: raise RuntimeError("Settlement failed")
        try:
            # Immutable context and row index are shared, mutable state is staged.
            original=self._engine
            if self._audit_write_set:
                before=self._ledger.snapshot()
                before_accounts={k:(a.cash,a.realized_pnl,a.positions(),a.entries()) for k,a in self._ledger._accounts.items()}
            memo={id(original._rows):original._rows,id(original._calendar):original._calendar,id(original._gate):original._gate}
            # Snapshot context is immutable and contains mapping proxies.
            context=original._gate._c
            memo[id(context)]=context
            memo[id(original._events)]=original._events
            decision=original._mode._replay._engine._decision
            # Index contains immutable snapshot rows (mapping proxies).
            memo[id(decision.index)]=decision.index
            memo[id(decision.regime._cal)]=decision.regime._cal
            if self._audit_write_set:
                # Audit mode isolates even unexpected in-place mutations.
                memo.pop(id(original._mode._items),None)
            if self._incremental and not self._audit_write_set:
                # ModeBacktest replaces candidate records, never mutates their nested levels.
                items=original._mode._items
                memo[id(items)]=dict(items)
            engine=deepcopy(original,memo)
            shadow=None
            if self._shadow is not None:
                staged_decision=engine._mode._replay._engine._decision
                if event.kind==EventKind.STRATEGY_DECISION:
                    shadow=deepcopy(self._shadow,memo)
                else:
                    # No factor update on non-decision events: stage bindings only.
                    shadow=copy(self._shadow)
                    shadow._reference=copy(self._shadow._reference)
                    shadow._reference._decision=staged_decision
                    shadow._reference._regime=staged_decision.regime
                    shadow._reference._index=staged_decision.index
                if shadow._reference._decision is not staged_decision:
                    raise ValueError("Shared decision context identity")
            # Ledger methods replace records and copy an account before settlement.
            # Existing records/accounts are read-only during this transaction.
            ledger=copy(self._ledger)
            ledger._trades=dict(self._ledger._trades)
            ledger._accounts=dict(self._ledger._accounts)
            if self._audit_write_set:
                ledger._trades=deepcopy(ledger._trades)
                ledger._accounts=deepcopy(ledger._accounts)
            pending=deepcopy(engine._pending)
            opened=deepcopy(engine._open)
            candidates={cid:deepcopy(engine._mode._items[cid]) for cid in pending}
            observations=engine.step(event,symbols=symbols)
            if shadow is not None and event.kind==EventKind.STRATEGY_DECISION:
                for symbol in sorted(set(symbols)):
                    factor=shadow.advance(symbol,event.at)
                    if any(factor.get(k) is not False for k in LOCKS):
                        raise ValueError("Shadow factor locks")
            from hashlib import sha256
            def trade_id(cid): return sha256(("trade-v1:"+cid).encode()).hexdigest()
            touched=set()
            for o in observations:
                cid=o["candidate_id"]
                if any(o.get(k) is not False for k in LOCKS): raise ValueError("Research locks")
                if o["status"]=="OPEN":
                    q=pending[cid]; c=candidates[cid]
                    if engine._gate.convert(c)!=q: raise ValueError("Conversion mismatch")
                    row=engine._rows[c["symbol"]][event.session]
                    if row["date"]!=event.session or Decimal(str(row["Open"]))!=Decimal(o["reference_price"]): raise ValueError("Entry evidence mismatch")
                    t=ledger.enter(c,q,o,quantity=self._quantity)
                    touched.add(t["trade_id"])
                elif o["status"]=="CLOSED":
                    q=opened[cid]; result=engine._exits[cid]
                    source=next(e for e in engine._events if e.at==result["at"] and e.kind in (EventKind.SESSION_OPEN,EventKind.SESSION_CLOSE))
                    row=engine._rows[q["symbol"]][source.session]
                    if resolve_exit(source,row,q["levels"],entry_session=q["scheduled_at"][:10])!=result: raise ValueError("Exit evidence mismatch")
                    if not engine._holding_reviews.get(cid) or engine._holding_reviews[cid][-1]["status"]!="no_observed_issue": raise ValueError("Missing holding audit")
                    ledger.close(trade_id(cid),result,confirmed_at=event.at)
                    touched.add(trade_id(cid))
            for cid in sorted(engine._tainted.intersection(engine._open)):
                engine._mode.transition(cid,"QUARANTINED",event.at,reason="DATA_QUARANTINE")
                ledger.quarantine(trade_id(cid),event.at,"DATA_QUARANTINE")
                touched.add(trade_id(cid))
                del engine._open[cid]
                engine._provisional.pop(cid,None)
            if self._audit_write_set:
                if self._ledger.snapshot()!=before or before_accounts!={k:(a.cash,a.realized_pnl,a.positions(),a.entries()) for k,a in self._ledger._accounts.items()}: raise ValueError('Original ledger mutated')
                old={t['trade_id']:t for t in before['trades']}
                new={t['trade_id']:t for t in ledger.snapshot()['trades']}
                after_accounts={k:(a.cash,a.realized_pnl,a.positions(),a.entries()) for k,a in ledger._accounts.items()}
                changed={k for k in old.keys()|new.keys()|before_accounts.keys()|after_accounts.keys() if old.get(k)!=new.get(k) or before_accounts.get(k)!=after_accounts.get(k)}
                if changed!=touched: raise ValueError('Write set mismatch')
            self._reconcile(engine,ledger,sorted(touched) if self._incremental else ledger._trades)
            self._last_write_set=tuple(sorted(touched))
            self._engine,self._ledger=engine,ledger
            self._shadow=shadow
            return observations
        except Exception:
            self._failed=True
            raise

    @staticmethod
    def _reconcile(engine,ledger,ids):
        for tid in ids:
            t=ledger._trades[tid]
            if engine._mode._items[t["candidate_id"]]["status"]!=t["status"]: raise ValueError("Lifecycle mismatch")
            account=ledger._accounts[t["trade_id"]]
            if t["status"]=="CLOSED":
                if account.positions() or account.realized_pnl!=t["net_pnl"] or account.cash!=Decimal("100000.00")+t["net_pnl"]: raise ValueError("Financial mismatch")
            elif len(account.positions())!=1 or account.positions()[0].quantity!=t["entry"].quantity or account.cash!=Decimal("100000.00")+t["entry"].cash_flow: raise ValueError("Holding reconciliation")

    def reconcile_all(self):
        if self._failed: raise RuntimeError('Settlement failed')
        if set(self._ledger._trades)!=set(self._ledger._accounts): raise ValueError('Account conservation')
        self._reconcile(self._engine,self._ledger,self._ledger._trades)
        return len(self._ledger._trades)

    def snapshot(self):
        return dict(replay=self._engine.snapshot(),ledger=self._ledger.snapshot(),quantity=self._quantity,failed=self._failed,**{k:False for k in LOCKS})
