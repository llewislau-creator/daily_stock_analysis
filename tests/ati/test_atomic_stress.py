"""Synthetic high-cardinality atomic replay and shared-context stress tests."""
import json
import unittest
from copy import deepcopy
from hashlib import sha256
from unittest.mock import patch
from test_incremental_regime import fixture
from src.services.ati_atomic_settlement import AtomicSettlement
from src.services.ati_cash_ledger import CashPositionLedger
from src.services.ati_historical_clock import historical_events
from src.services.ati_historical_factors import SharedDecisionContext
from src.services.ati_incremental_factors import IncrementalFactors
from src.services.ati_replay_serialization import canonical_replay
from src.services.ati_signal_replay import LOCKS, MODES
from src.services.ati_strategy_engine import STRATEGIES
from src.services.ati_strategy_trade_ledger import StrategyTradeLedger


class AtomicStressTests(unittest.TestCase):
    def stage(self,e,events,*,symbols=("SPY","QQQ"),date_index=3):
        at=events[date_index].at
        day=events[date_index+1].session
        total=0
        for symbol in symbols:
            p=next(r["Open"] for r in e._engine._gate._c._snapshots[symbol]["rows"] if r["date"]==day)
            for strategy in STRATEGIES:
                for mode in MODES:
                    identity=[e._engine._gate._c.manifest_id,symbol,strategy,mode,at]
                    cid=sha256(json.dumps(identity,separators=(",",":")).encode()).hexdigest()
                    item=dict(candidate_id=cid,symbol=symbol,strategy=strategy,mode=mode,
                        decision_at=at,updated_at=at,status="PENDING",research_regime="BULL",
                        levels=dict(entry_low=p-1,entry_high=p+1,stop_loss=p-4,
                                    target1=p+8,target2=p+12,price_adjustment="forward"),
                        reason=None,**{k:False for k in LOCKS})
                    manager=e._engine._mode
                    if cid in manager._items: continue
                    manager._items[cid]=item
                    manager._active[(symbol,strategy,mode)]=cid
                    quote=e._engine._gate.convert(item)
                    self.assertEqual(quote["status"],"research_only")
                    e._engine._pending[cid]=quote
                    total+=1
        return total

    def replay(self,incremental,audit):
        c,_=fixture()
        e=AtomicSettlement(c,quantity=10,incremental=incremental,audit_write_set=audit)
        events=tuple(historical_events(c._bounds))
        for event in events[:4]: e.step(event)
        self.assertEqual(self.stage(e,events),32)
        for event in events[4:7]: e.step(event)
        self.assertEqual(e.reconcile_all(),32)
        self.assertEqual(len(e.snapshot()["ledger"]["trades"]),32)
        return e.snapshot()

    def test_many_trades_reference_optimized_and_audit(self):
        for run in range(3):
            with self.subTest(run=run):
                a=self.replay(False,False)
                b=self.replay(True,False)
                self.assertEqual(canonical_replay(a),canonical_replay(b))
        audited=self.replay(True,True)
        self.assertEqual(len(audited["ledger"]["trades"]),32)

    def test_late_fault_rolls_back_all_trades(self):
        c,_=fixture()
        e=AtomicSettlement(c,quantity=10,incremental=True,audit_write_set=True)
        events=tuple(historical_events(c._bounds))
        for event in events[:4]: e.step(event)
        self.stage(e,events)
        old=e.snapshot()
        original=StrategyTradeLedger.enter
        def fail_last(ledger,*args,**kwargs):
            if len(ledger._trades)==31: raise ValueError("Stress fault")
            return original(ledger,*args,**kwargs)
        with patch.object(StrategyTradeLedger,"enter",fail_last):
            with self.assertRaisesRegex(ValueError,"Stress fault"):
                e.step(events[4])
        self.assertEqual(e.snapshot()["ledger"],old["ledger"])
        self.assertEqual(e.snapshot()["replay"],old["replay"])
        self.assertTrue(e.snapshot()["failed"])

    def test_untracked_mutation_of_old_trade_isolated(self):
        c,_=fixture()
        e=AtomicSettlement(c,quantity=10,incremental=True,audit_write_set=True)
        events=tuple(historical_events(c._bounds))
        for event in events[:4]: e.step(event)
        self.stage(e,events,symbols=("SPY",))
        for event in events[4:8]: e.step(event)
        self.assertEqual(e.reconcile_all(),16)
        self.stage(e,events,symbols=("QQQ",),date_index=7)
        before=e.snapshot()
        original=StrategyTradeLedger.enter
        def mutate(ledger,*args,**kwargs):
            old_id=next(iter(ledger._trades))
            ledger._trades[old_id]["levels"]["entry_low"]="0.01"
            return original(ledger,*args,**kwargs)
        with patch.object(StrategyTradeLedger,"enter",mutate):
            with self.assertRaisesRegex(ValueError,"Write set mismatch"):
                e.step(events[8])
        self.assertEqual(e.snapshot()["ledger"],before["ledger"])
        self.assertEqual(e.snapshot()["replay"],before["replay"])

    def test_atomic_shadow_context_identity_and_rollback(self):
        c,_=fixture()
        c._snapshots["AAPL"]=deepcopy(c._snapshots["SPY"])
        shared=SharedDecisionContext(c)
        e=AtomicSettlement(c,quantity=10,incremental=True,decision_context=shared,shadow_factors=True)
        events=tuple(historical_events(c._bounds))
        for event in events[:8]:
            e.step(event,symbols=("AAPL",) if event.kind.value=="STRATEGY_DECISION" else ())
            self.assertIs(e._shadow._reference._decision,e._engine._mode._replay._engine._decision)
        before=e.snapshot()
        original=IncrementalFactors.advance
        def fault(shadow,*args,**kwargs):
            raise ValueError("Shadow parity fault")
        with patch.object(IncrementalFactors,"advance",fault):
            for event in events[8:11]:
                e.step(event)
            with self.assertRaisesRegex(ValueError,"Shadow parity fault"):
                e.step(events[11],symbols=("AAPL",))
        self.assertEqual(e.snapshot()["ledger"],before["ledger"])
        self.assertTrue(e.snapshot()["failed"])
