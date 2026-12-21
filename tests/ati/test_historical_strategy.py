import unittest
from unittest.mock import patch
from test_incremental_regime import fixture
from src.services.ati_historical_strategy import HistoricalStrategy
from src.services.ati_strategy_engine import STRATEGIES

class HistoricalStrategyTests(unittest.TestCase):
    def setUp(self):
        self.c,self.cal=fixture()
        self.c._snapshots["AAPL"]=self.c._snapshots["SPY"]
        self.t=self.cal.session_close("2024-01-03")
    def test_adapter(self):
        with patch("src.services.ati_historical_strategy.evaluate_trade_setups",return_value={"status":"research_only"}) as engine:
            r=HistoricalStrategy(self.c).evaluate("AAPL",self.t)
            args,kw=engine.call_args
            self.assertEqual(args[0],"AAPL")
            self.assertEqual(len(args[1]["data"]),252)
            self.assertEqual(args[1]["data"][-1]["date"],"2024-01-03")
            self.assertEqual(args[2]["SPY"]["quality"]["price_adjustment"],"forward")
            self.assertEqual(kw["now"],self.t)
            self.assertFalse(r["execution_levels_available"])
    def test_open_rejected(self):
        r=HistoricalStrategy(self.c).evaluate("AAPL",self.cal.session_open("2024-01-03"))
        self.assertEqual(r["reason"],"NOT_DECISION_CLOSE")
    def test_missing_stock(self):
        r=HistoricalStrategy(self.c).evaluate("MSFT",self.t)
        self.assertEqual(r["reason"],"MISSING_SNAPSHOT")
    def test_real_engine(self):
        r=HistoricalStrategy(self.c).evaluate("AAPL",self.t)
        self.assertEqual(r["status"],"research_only")
        self.assertEqual(tuple(s["strategy"] for s in r["analysis"]["analysis"]["strategies"]),STRATEGIES)
        self.assertEqual(len(r["analysis"]["setups"]),16)
        self.assertFalse(r["signal_eligible"])
