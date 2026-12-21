import unittest
from copy import deepcopy
from test_incremental_regime import fixture
from src.services.ati_historical_factors import HistoricalFactors
from src.services.ati_historical_strategy import HistoricalStrategy
from src.services.ati_scanner_factors import compute_factors
from src.services.ati_historical_factors import prepare_history
from src.services.ati_point_in_time import completed_sessions

class HistoricalFactorTests(unittest.TestCase):
    def setUp(self):
        self.c,self.cal=fixture()
        self.c._snapshots["AAPL"]=deepcopy(self.c._snapshots["SPY"])
        self.t=self.cal.session_close("2024-01-03")
        self.engine=HistoricalFactors(self.c)
    def test_reference_factors(self):
        r=self.engine.evaluate("AAPL",self.t)
        self.assertEqual(r["status"],"research_only")
        regime=self.engine._regime.evaluate(self.t)
        p=prepare_history(self.c,"AAPL",self.t,completed_sessions(self.cal,self.c._bounds,self.t),regime)
        f=compute_factors("AAPL",p["history"],now=self.t)
        self.assertEqual(r["factors"],f["factors"])
        self.assertEqual(r["relative_strength"]["rs20_spy"],0)
        self.assertEqual(r["rows"],252)
        self.assertFalse(r["signal_eligible"] or r["execution_eligible"])
    def test_future_exclusion(self):
        a=self.engine.evaluate("AAPL",self.t)
        for row in self.c._snapshots["AAPL"]["rows"]:
            if row["date"]>"2024-01-03": row["Close"]=0
        self.assertEqual(a,self.engine.evaluate("AAPL",self.t))
    def test_missing_and_gap(self):
        self.assertEqual(self.engine.evaluate("MSFT",self.t)["reason"],"MISSING_SNAPSHOT")
        self.c._snapshots["AAPL"]["rows"]=[r for r in self.c._snapshots["AAPL"]["rows"] if r["date"]!="2024-01-02"]
        self.engine=HistoricalFactors(self.c)
        self.assertEqual(self.engine.evaluate("AAPL",self.t)["reason"],"HISTORY_GAP")
    def test_open_rejected(self):
        self.assertEqual(self.engine.evaluate("AAPL",self.cal.session_open("2024-01-03"))["reason"],"NOT_DECISION_CLOSE")
    def test_output_isolation(self):
        r=self.engine.evaluate("AAPL",self.t)
        expected=deepcopy(r)
        r["factors"].clear()
        self.assertEqual(self.engine.evaluate("AAPL",self.t),expected)

    def test_shared_preparation_and_invalidation(self):
        from unittest.mock import patch
        from src.services.ati_historical_factors import SharedDecisionContext
        shared=SharedDecisionContext(self.c)
        factors=HistoricalFactors(self.c,decision_context=shared)
        strategy=HistoricalStrategy(self.c,decision_context=shared)
        with patch("src.services.ati_historical_factors.prepare_history",wraps=prepare_history) as prepare:
            expected=factors.evaluate("AAPL",self.t)
            self.assertEqual(expected["status"],"research_only")
            strategy.evaluate("AAPL",self.t)
            self.assertEqual(prepare.call_count,1)
            regime,sessions=shared.decision(self.t)
            p=shared.prepare("AAPL",self.t,sessions,regime)
            p["history"]["data"].clear()
            self.assertEqual(factors.evaluate("AAPL",self.t),expected)
            next_t=self.cal.session_close("2024-01-04")
            factors.evaluate("AAPL",next_t)
            self.assertEqual(prepare.call_count,2)
            with self.assertRaises(ValueError):
                shared.prepare("AAPL",self.t,sessions,regime)
