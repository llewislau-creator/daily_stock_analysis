import unittest
from unittest.mock import patch
from test_signal_replay import SignalReplayTests
from src.services.ati_mode_backtest import ModeBacktest
from src.services.ati_signal_replay import LOCKS

class ModeBacktestTests(unittest.TestCase):
    def setUp(self):
        self.fixture=SignalReplayTests()
        self.fixture.setUp()
        self.e=ModeBacktest(self.fixture.c)
        self.days=self.fixture.days
    def step(self,i,state="TRIGGERED"):
        t=self.days[i]
        with patch.object(self.e._replay._engine,"evaluate",return_value=self.fixture.result(t,state=state)):
            return self.e.advance("AAPL",t)
    def candidates(self):
        self.step(0,"READY")
        return self.step(1)
    def test_mode_isolation(self):
        rows=self.candidates()
        self.assertEqual(len(rows),16)
        self.assertEqual(len({r["candidate_id"] for r in rows}),16)
        a,b=rows[:2]
        self.assertNotEqual(a["mode"],b["mode"])
        self.e.transition(a["candidate_id"],"CANCELLED",self.days[1],reason="test")
        self.assertEqual(self.e.snapshot()["candidates"][1]["status"],"PENDING")
    def test_duplicate_and_release(self):
        rows=self.candidates()
        self.e.transition(rows[0]["candidate_id"],"CANCELLED",self.days[1],reason="test")
        self.step(2,"READY")
        self.assertEqual(len(self.step(3)),1)
        self.assertEqual(sum(c.get("duplicate_blocked",0) for c in self.e.snapshot()["statistics"].values()),15)
    def test_lifecycle(self):
        a=self.candidates()[0]["candidate_id"]
        with self.assertRaises(ValueError): self.e.transition(a,"OPEN",self.days[1],reason="test")
        self.e.transition(a,"OPEN",self.days[2],reason="hypothetical")
        self.e.transition(a,"CLOSED",self.days[3],reason="hypothetical")
        with self.assertRaises(ValueError): self.e.transition(a,"OPEN",self.days[4],reason="test")
    def test_identity_and_isolation(self):
        a=self.candidates()
        self.e=ModeBacktest(self.fixture.c)
        b=self.candidates()
        self.assertEqual(a,b)
        b[0]["levels"].clear()
        self.assertEqual(self.e.snapshot()["candidates"],a)
        self.assertTrue(all(r[k] is False for r in a for k in LOCKS))
    def test_statistics(self):
        self.candidates()
        for c in self.e.snapshot()["statistics"].values():
            self.assertEqual(c["evaluations"],16)
            self.assertEqual(c["accepted"],8)
            self.assertEqual(c["new_candidates"],8)
    def test_failure_poison(self):
        self.candidates()
        before=self.e.snapshot()
        with self.assertRaises(ValueError): self.step(1)
        after=self.e.snapshot()
        self.assertTrue(after.pop("failed"))
        before.pop("failed")
        self.assertEqual(before,after)
        with self.assertRaises(RuntimeError): self.step(2)
