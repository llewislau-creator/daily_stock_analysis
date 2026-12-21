import unittest
from copy import deepcopy
from hashlib import sha256
import json
from test_incremental_regime import fixture
from src.services.ati_price_conversion import PriceConversionGate,convert_levels
from src.services.ati_signal_replay import LOCKS

class PriceConversionTests(unittest.TestCase):
    def setUp(self):
        self.c,self.cal=fixture()
        self.c._snapshots["AAPL"]=deepcopy(self.c._snapshots["SPY"])
        self.t=self.cal.session_close("2024-01-03")
        self.levels=dict(entry_low=50,entry_high=51,stop_loss=48,target1=57,target2=60,price_adjustment="forward")
        identity=[self.c.manifest_id,"AAPL","bull_trend","short_term",self.t.isoformat()]
        self.candidate=dict(candidate_id=sha256(json.dumps(identity,separators=(",",":")).encode()).hexdigest(),symbol="AAPL",strategy="bull_trend",mode="short_term",status="PENDING",decision_at=self.t.isoformat(),levels=self.levels,**{k:False for k in LOCKS})
        self.g=PriceConversionGate(self.c)
    def test_exact_conversion(self):
        r=convert_levels(self.levels,100,50)
        self.assertEqual(r["levels"],dict(entry_low="100.00",entry_high="102.00",stop_loss="96.00",target1="114.00",target2="120.00"))
        self.assertEqual(r["rr1"],"2")
    def test_rounding(self):
        r=convert_levels(self.levels,100,60)
        self.assertEqual(r["levels"]["entry_low"],"83.34")
        self.assertEqual(r["levels"]["target1"],"95.00")
    def test_invalid(self):
        for v in (0,-1,float("nan"),True,float("inf")):
            with self.assertRaises(ValueError): convert_levels(self.levels,100,v)
        with self.assertRaises(ValueError): convert_levels(dict(self.levels,stop_loss=51),100,50)
        with self.assertRaises(ValueError): convert_levels(dict(self.levels,price_adjustment="raw"),100,50)
    def test_context_and_future_exclusion(self):
        q=self.g.convert(self.candidate)
        self.assertEqual(q["status"],"research_only")
        self.assertTrue(all(q[k] is False for k in LOCKS))
        self.assertFalse(q["split_multiplier_applied"])
        for r in self.c._snapshots["AAPL"]["rows"]:
            if r["date"]=="2024-01-04": r["Stock Splits"]=2
        self.assertEqual(q,self.g.convert(self.candidate))
        self.assertEqual(self.g.boundary_review(q,self.cal.session_open("2024-01-04"))["status"],"unavailable")
        self.assertEqual(self.g.boundary_review(q,self.cal.session_close("2024-01-04"))["status"],"unavailable")
    def test_decision_action_and_tamper(self):
        self.assertEqual(self.g.convert(dict(self.candidate,candidate_id="bad"))["status"],"unavailable")
        for r in self.c._snapshots["AAPL"]["rows"]:
            if r["date"]=="2024-01-03": r["Dividends"]=1
        self.assertEqual(self.g.convert(self.candidate)["status"],"unavailable")
    def test_clean_boundary(self):
        q=self.g.convert(self.candidate)
        self.assertEqual(self.g.boundary_review(q,self.cal.session_close("2024-01-04"))["status"],"no_observed_issue")
