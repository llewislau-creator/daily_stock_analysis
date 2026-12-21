import unittest
from unittest.mock import patch
from decimal import Decimal
from hashlib import sha256
import json
from test_incremental_regime import fixture
from src.services.ati_atomic_settlement import AtomicSettlement
from src.services.ati_historical_clock import historical_events
from src.services.ati_strategy_trade_ledger import StrategyTradeLedger
from src.services.ati_signal_replay import LOCKS
from src.services.ati_strategy_engine import STRATEGIES
from src.services.ati_historical_entry_exit import HistoricalEntryExit

class AtomicTradeE2ETests(unittest.TestCase):
    def setup_trade(self,*,collision=False,profit=False,gap=False,dividend=False,multiple=False):
        c,_=fixture()
        rows=c._snapshots["SPY"]["rows"]
        by={r["date"]:r for r in rows}
        p=by["2024-01-03"]["Open"]
        if collision:
            by["2024-01-03"].update(Low=p-5,High=p+10)
        if profit:
            by["2024-01-03"]["High"]=p+10
        if gap:
            by["2024-01-04"].update(Open=p-7,Low=p-8,High=p-6,Close=p-7,**{"Adj Close":p-7})
        if dividend: by["2024-01-03"]["Dividends"]=1
        e=AtomicSettlement(c,quantity=10)
        events=tuple(historical_events(c._bounds))
        for event in events[:4]: e.step(event)
        for strategy in STRATEGIES[:2 if multiple else 1]:
            stamp=events[3].at
            identity=[c.manifest_id,"SPY",strategy,"short_term",stamp]
            cid=sha256(json.dumps(identity,separators=(",",":")).encode()).hexdigest()
            item=dict(candidate_id=cid,symbol="SPY",strategy=strategy,mode="short_term",decision_at=stamp,updated_at=stamp,status="PENDING",research_regime="BULL",levels=dict(entry_low=p-1,entry_high=p+1,stop_loss=p-4,target1=p+8,target2=p+12,price_adjustment="forward"),reason=None,**{k:False for k in LOCKS})
            mode=e._engine._mode
            mode._items[cid]=item
            mode._active[("SPY",strategy,"short_term")]=cid
            q=e._engine._gate.convert(item)
            self.assertEqual(q["status"],"research_only")
            e._engine._pending[cid]=q
        return e,events
    def test_stop_first(self):
        e,events=self.setup_trade(collision=True)
        for event in events[4:6]: e.step(event)
        t=e.snapshot()["ledger"]["trades"][0]
        self.assertEqual(t["status"],"CLOSED")
        self.assertEqual(t["exit_reason"],"STOP_FIRST_COLLISION")
        self.assertEqual(t["net_pnl"],t["gross_pnl"]-t["total_cost"])
    def test_gap_confirmation(self):
        e,events=self.setup_trade(gap=True)
        for event in events[4:9]: e.step(event)
        self.assertEqual(e.snapshot()["ledger"]["trades"][0]["status"],"OPEN")
        e.step(events[9])
        t=e.snapshot()["ledger"]["trades"][0]
        self.assertEqual(t["exit_reason"],"GAP_STOP")
        self.assertEqual(t["exit"].at,events[8].at)
        self.assertEqual(t["confirmed_at"],events[9].at)
    def test_quarantine(self):
        e,events=self.setup_trade(dividend=True)
        for event in events[4:6]: e.step(event)
        t=e.snapshot()["ledger"]["trades"][0]
        self.assertEqual(t["status"],"QUARANTINED")
        self.assertNotIn("net_pnl",t)
        self.assertIsNone(t["exit"])
    def test_multi_trade_rollback(self):
        e,events=self.setup_trade(multiple=True)
        before=e.snapshot()
        original=StrategyTradeLedger.enter
        def enter(ledger,*args,**kwargs):
            if ledger._trades: raise ValueError("Second trade fault")
            return original(ledger,*args,**kwargs)
        with patch.object(StrategyTradeLedger,"enter",enter):
            with self.assertRaisesRegex(ValueError,"Second trade fault"): e.step(events[4])
        self.assertEqual(e.snapshot()["ledger"],before["ledger"])
        self.assertEqual(e.snapshot()["replay"],before["replay"])
    def test_entry_tampering(self):
        e,events=self.setup_trade()
        original=HistoricalEntryExit.step
        def step(engine,*args,**kwargs):
            out=original(engine,*args,**kwargs)
            for o in out:
                if o["status"]=="OPEN": o["reference_price"]="1"
            return out
        with patch.object(HistoricalEntryExit,"step",step):
            with self.assertRaisesRegex(ValueError,"Entry evidence mismatch"): e.step(events[4])
        self.assertEqual(e.snapshot()["ledger"]["trades"],[])
    def test_profit_target(self):
        e,events=self.setup_trade(profit=True)
        for event in events[4:6]: e.step(event)
        t=e.snapshot()["ledger"]["trades"][0]
        self.assertEqual(t["status"],"CLOSED")
        self.assertEqual(t["exit_reason"],"PROFIT_TARGET")
        self.assertEqual(t["exit"].reference_price,Decimal(t["levels"]["target1"]))
        self.assertEqual(t["net_pnl"],t["gross_pnl"]-t["total_cost"])
        self.assertGreater(t["net_pnl"],0)
    def test_exit_evidence_tampering(self):
        e,events=self.setup_trade(profit=True)
        e.step(events[4])
        before=e.snapshot()
        original=HistoricalEntryExit.step
        def step(engine,*args,**kwargs):
            out=original(engine,*args,**kwargs)
            for o in out:
                if o["status"]=="CLOSED":
                    engine._exits[o["candidate_id"]]["reference_price"]="1"
            return out
        with patch.object(HistoricalEntryExit,"step",step):
            with self.assertRaisesRegex(ValueError,"Exit evidence mismatch"): e.step(events[5])
        self.assertEqual(e.snapshot()["ledger"],before["ledger"])
        self.assertEqual(e.snapshot()["replay"],before["replay"])
    def test_incremental_parity(self):
        from src.services.ati_replay_serialization import canonical_replay
        for scenario in (dict(profit=True),dict(collision=True),dict(dividend=True),dict(gap=True)):
            a,events=self.setup_trade(**scenario)
            b,_=self.setup_trade(**scenario)
            b._incremental=True
            for event in events[4:10]:
                self.assertEqual(a.step(event),b.step(event))
                self.assertEqual(canonical_replay(a.snapshot()),canonical_replay(b.snapshot()))
            self.assertEqual(a.reconcile_all(),b.reconcile_all())
    def test_incremental_multi_trade_rollback(self):
        e,events=self.setup_trade(multiple=True)
        e._incremental=True
        before=e.snapshot()
        original=StrategyTradeLedger.enter
        def enter(ledger,*args,**kwargs):
            if ledger._trades: raise ValueError("Second trade fault")
            return original(ledger,*args,**kwargs)
        with patch.object(StrategyTradeLedger,"enter",enter):
            with self.assertRaisesRegex(ValueError,"Second trade fault"): e.step(events[4])
        self.assertEqual(e.snapshot()["ledger"],before["ledger"])
        self.assertEqual(e.snapshot()["replay"],before["replay"])
    def test_incremental_write_set(self):
        e,events=self.setup_trade(profit=True)
        e._incremental=True
        e.step(events[4])
        self.assertEqual(len(e._last_write_set),1)
        e.step(events[5])
        self.assertEqual(len(e._last_write_set),1)
        e.step(events[6])
        self.assertEqual(e._last_write_set,())
        self.assertEqual(e.reconcile_all(),1)

    def test_independent_write_set_audit(self):
        e,events=self.setup_trade(profit=True,multiple=True)
        e._incremental=True
        e._audit_write_set=True
        for event in events[4:10]: e.step(event)
        self.assertEqual(e.reconcile_all(),2)

    def test_untracked_account_insertion_rejected(self):
        e,events=self.setup_trade()
        e._incremental=True
        e._audit_write_set=True
        before=e.snapshot()
        original=StrategyTradeLedger.enter
        def enter(ledger,*args,**kwargs):
            t=original(ledger,*args,**kwargs)
            ledger._accounts["untracked"]=ledger._accounts[t["trade_id"]]
            return t
        with patch.object(StrategyTradeLedger,"enter",enter):
            with self.assertRaisesRegex(ValueError,"Write set mismatch"):
                e.step(events[4])
        self.assertEqual(e.snapshot()["ledger"],before["ledger"])
        self.assertEqual(e.snapshot()["replay"],before["replay"])
        self.assertTrue(e.snapshot()["failed"])
