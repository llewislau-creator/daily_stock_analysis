import unittest
from copy import deepcopy
from test_incremental_regime import fixture
from src.services.ati_incremental_factors import IncrementalFactors,RollingIndicators
from src.services.ati_historical_factors import HistoricalFactors

class IncrementalFactorTests(unittest.TestCase):
    def setUp(self):
        self.c,self.cal=fixture()
        self.c._snapshots["AAPL"]=deepcopy(self.c._snapshots["SPY"])
        self.c._snapshots["MSFT"]=deepcopy(self.c._snapshots["QQQ"])
        for i,r in enumerate(self.c._snapshots["MSFT"]["rows"]):
            p=r["Close"]+((i%7)-3)*.4
            r.update(Open=p,High=p+1,Low=p-1,Close=p,**{"Adj Close":p},Volume=100+i%17)
    def test_sequential_parity(self):
        ref=HistoricalFactors(self.c); inc=IncrementalFactors(self.c)
        for s in self.cal.sessions_in_range("2024-01-02","2024-02-02"):
            for symbol in ("AAPL","MSFT"):
                t=self.cal.session_close(s)
                self.assertEqual(inc.advance(symbol,t),ref.evaluate(symbol,t))
    def test_gap_reset(self):
        self.c._snapshots["AAPL"]["rows"]=[r for r in self.c._snapshots["AAPL"]["rows"] if r["date"]!="2024-01-10"]
        inc=IncrementalFactors(self.c)
        inc.advance("AAPL",self.cal.session_close("2024-01-09"))
        self.assertIn("AAPL",inc._states)
        self.assertEqual(inc.advance("AAPL",self.cal.session_close("2024-01-10"))["status"],"unavailable")
        self.assertNotIn("AAPL",inc._states)
    def test_cursor(self):
        inc=IncrementalFactors(self.c); t=self.cal.session_close("2024-01-03")
        a=inc.advance("AAPL",t)
        self.assertEqual(a,inc.advance("AAPL",t))
        with self.assertRaises(ValueError): inc.advance("AAPL",self.cal.session_close("2024-01-02"))
    def test_flat_and_invalid(self):
        s=RollingIndicators()
        for i in range(252): s.append(dict(close=100,high=100,low=100,volume=100))
        f=s.factors()
        self.assertEqual(f["rsi14"],50)
        self.assertEqual(f["atr14"],0)
        self.assertEqual(f["macd_bar"],0)
        with self.assertRaises(ValueError): s.append(dict(close=float("nan"),high=100,low=100,volume=100))
        self.assertEqual(f,s.factors())
        s.reset(); self.assertIsNone(s.factors())
