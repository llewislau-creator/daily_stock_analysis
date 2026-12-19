import unittest
from decimal import Decimal as D
from unittest.mock import patch
from src.services.ati_historical_clock import historical_events
from src.services.ati_research_replay import ResearchReplay
from src.services.ati_order_manager import OrderStatus

class ReplayTests(unittest.TestCase):
    def setUp(self):
        b=dict(start="2024-07-03",warmup="2024-01-01",end="2024-07-08",end_exclusive="2024-07-09")
        self.e=list(historical_events(b)); self.r=ResearchReplay(b)
    def first(self,orders):
        for e in self.e[:3]: self.r.step(e)
        self.r.step(self.e[3],orders=orders)
    def test_round_trip(self):
        self.first([("AAPL","BUY",100)])
        s=self.r.step(self.e[4],rows={"AAPL":{"date":"2024-07-05","Open":100}})
        self.assertEqual(s["cash"],D(89989))
        self.assertIs(s["orders"][0].status,OrderStatus.FILLED)
        self.r.step(self.e[5])
        self.r.step(self.e[6],rows={"AAPL":{"date":"2024-07-05","Close":120}})
        self.r.step(self.e[7],orders=[("AAPL","SELL",100)])
        self.r.step(self.e[8],rows={"AAPL":{"date":"2024-07-08","Open":100}})
        for e in self.e[9:]: s=self.r.step(e)
        self.assertEqual(s["cash"],D(99978))
        self.assertEqual(s["positions"],())
        self.assertEqual(s["curve"][-1].nav,D(99978))
        self.assertEqual(len(s["entries"]),2)
        self.assertTrue(all(o.status is OrderStatus.FILLED for o in s["orders"]))
        self.assertFalse(any(s[k] for k in ("signal_eligible","execution_eligible","point_in_time_verified","execution_price_verified")))
    def test_rejections(self):
        self.first([("AAPL","BUY",100000),("MSFT","SELL",1),("NVDA","BUY",1)])
        s=self.r.step(self.e[4],rows={k:{"date":"2024-07-05","Open":100} for k in ("AAPL","MSFT")})
        self.assertEqual(s["cash"],D(100000))
        self.assertEqual(s["entries"],())
        self.assertEqual([o.reason for o in s["orders"]],["Insufficient cash","Insufficient shares","MISSING_OPEN_ROW"])
    def test_atomic_failure(self):
        self.first([("AAPL","BUY",100)])
        before=self.r.snapshot()
        with patch("src.services.ati_order_manager.OrderManager.resolve",side_effect=RuntimeError("fault")):
            with self.assertRaises(RuntimeError):
                self.r.step(self.e[4],rows={"AAPL":{"date":"2024-07-05","Open":100}})
        after=self.r.snapshot()
        self.assertTrue(after["failed"])
        self.assertEqual(dict(after,failed=False),before)
        with self.assertRaises(RuntimeError): self.r.step(self.e[4])
    def test_action_gate(self):
        before=self.r.snapshot()
        with self.assertRaises(ValueError): self.r.step(self.e[0],corporate_actions=[{"type":"SPLIT"}])
        self.assertEqual(dict(self.r.snapshot(),failed=False),before)
    def test_missing_close(self):
        self.first([("AAPL","BUY",100)])
        self.r.step(self.e[4],rows={"AAPL":{"date":"2024-07-05","Open":100}})
        self.r.step(self.e[5])
        before=self.r.snapshot()
        with self.assertRaises(ValueError): self.r.step(self.e[6])
        self.assertEqual(dict(self.r.snapshot(),failed=False),before)
