import unittest
from unittest.mock import patch
from test_incremental_regime import fixture
from src.services.ati_atomic_settlement import AtomicSettlement
from src.services.ati_historical_entry_exit import HistoricalEntryExit
from src.services.ati_historical_clock import historical_events
from src.services.ati_signal_replay import LOCKS

class AtomicSettlementTests(unittest.TestCase):
    def setUp(self):
        self.c,_=fixture()
        self.events=tuple(historical_events(self.c._bounds))
        self.e=AtomicSettlement(self.c,quantity=10)
    def test_empty_event_commit(self):
        for event in self.events[:4]:
            self.assertEqual(self.e.step(event),[])
        s=self.e.snapshot()
        self.assertEqual(s["replay"]["events_processed"],4)
        self.assertEqual(s["ledger"]["trades"],[])
        self.assertTrue(all(s[k] is False for k in LOCKS))
    def test_rollback_after_mutation(self):
        before=self.e.snapshot()
        def fail(engine,event,**kwargs):
            engine._cursor+=1
            raise ValueError("Injected failure")
        with patch.object(HistoricalEntryExit,"step",fail):
            with self.assertRaisesRegex(ValueError,"Injected failure"):
                self.e.step(self.events[0])
        after=self.e.snapshot()
        self.assertEqual(before["replay"],after["replay"])
        self.assertEqual(before["ledger"],after["ledger"])
        self.assertTrue(after["failed"])
        with self.assertRaises(RuntimeError): self.e.step(self.events[0])
    def test_duplicate_event(self):
        self.e.step(self.events[0])
        before=self.e.snapshot()
        with self.assertRaises(ValueError): self.e.step(self.events[0])
        self.assertEqual(self.e.snapshot()["replay"],before["replay"])
    def test_quantity(self):
        for q in (0,-1,True,1.5,2**53):
            with self.assertRaises(ValueError): AtomicSettlement(self.c,quantity=q)
    def test_snapshot_isolation(self):
        s=self.e.snapshot()
        s["ledger"]["trades"].append({"invalid":True})
        self.assertEqual(self.e.snapshot()["ledger"]["trades"],[])
