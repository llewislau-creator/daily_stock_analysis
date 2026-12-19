import unittest
from src.services.ati_historical_regime import _metrics,BENCHMARKS
from src.services.ati_market_regime import classify_market
from datetime import date,timedelta

class HistoricalRegimeTests(unittest.TestCase):
    def rows(self,symbol,price):
        return [dict(date=(date(2023,1,1)+timedelta(days=i)).isoformat(),Open=price,High=price,Low=price,Close=price,**{"Adj Close":price},Volume=None if symbol=="VIX" else 100,Dividends=0,**{"Stock Splits":0}) for i in range(200)]
    def test_metrics_and_override(self):
        snapshots={}
        for s in BENCHMARKS:
            rows=self.rows(s,35 if s=="VIX" else 100)
            snapshots[s]=_metrics(s,rows,[r["date"] for r in rows])
            self.assertEqual(snapshots[s]["ma200"],rows[-1]["Close"])
            self.assertEqual(snapshots[s]["return20"],0)
        r=classify_market(snapshots)
        self.assertEqual(r["research_regime"],"HIGH_RISK")
        self.assertEqual(r["regime"],"UNVERIFIED")
        self.assertTrue(r["risk_override"])
        self.assertFalse(r["signal_eligible"])
    def test_missing_and_invalid(self):
        rows=self.rows("SPY",100)
        expected=[r["date"] for r in rows]
        for bad in (rows[:-1],rows[1:],rows[:-1]+[dict(rows[-1],Close=0)]):
            self.assertEqual(_metrics("SPY",bad,expected)["status"],"unavailable")
        self.assertIsNone(classify_market({})["research_regime"])
    def test_adjusted_equity_basis(self):
        rows=self.rows("SPY",100)
        for r in rows:r["Adj Close"]=50
        m=_metrics("SPY",rows,[r["date"] for r in rows])
        self.assertEqual(m["close"],50)
        self.assertEqual(m["price_basis"],"provider_adj_close")
