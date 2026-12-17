from datetime import datetime, timezone
import copy
import unittest
import exchange_calendars as xc
from src.services.ati_stock_universe import UNIVERSE, select_symbols
from src.services.ati_scanner_factors import compute_factors, relative_strength
from src.services.ati_market_overview import summarize_market

NOW = datetime(2026,12,16,23,tzinfo=timezone.utc)

def fixture():
    dates = xc.get_calendar("XNYS").sessions_in_range("2025-01-02","2026-12-16")[-220:]
    return dict(price_adjustment="forward",ohlc_synthesized=False,data=[
        dict(date=d.strftime("%Y-%m-%d"),open=100+i,high=101+i,low=99+i,close=100+i,volume=1000)
        for i,d in enumerate(dates)])

class ScannerTests(unittest.TestCase):
    def test_universe(self):
        self.assertEqual(len(set(UNIVERSE)),30)
        self.assertEqual(select_symbols(["AAPL"]),("AAPL",))
        for bad in ([],["BAD"],["AAPL","AAPL"],"AAPL"):
            with self.assertRaises(ValueError):
                select_symbols(bad)

    def test_factors(self):
        out=compute_factors("AAPL",fixture(),now=NOW)
        self.assertEqual(out["status"],"research_only")
        self.assertFalse(out["signal_eligible"])
        f=out["factors"]
        for k,v in dict(close=319,ma20=309.5,ma50=294.5,ma200=219.5,rsi14=100,
                        rvol20=1,adv20_estimate=309500,atr14=2,atr_pct=200/319,
                        roc20=(319/299-1)*100).items():
            self.assertAlmostEqual(f[k],v,places=7,msg=k)
        self.assertAlmostEqual(f["macd_bar"],2*(f["macd_dif"]-f["macd_dea"]))

    def test_quality(self):
        for kind in ("missing","duplicate","stale","short","invalid","unknown","zero_volume"):
            d=fixture()
            if kind=="missing": del d["data"][-5]
            elif kind=="duplicate": d["data"].append(d["data"][-1])
            elif kind=="stale": d["data"].pop()
            elif kind=="short": d["data"]=d["data"][-199:]
            elif kind=="invalid": d["data"][-1]["high"]=0
            elif kind=="unknown": d["price_adjustment"]=None
            else:
                for row in d["data"]: row["volume"]=0
            with self.subTest(kind=kind):
                out=compute_factors("AAPL",d,now=NOW)
                self.assertEqual(out["status"],"unavailable")
                self.assertIsNone(out["factors"])
                self.assertFalse(out["signal_eligible"])

    def test_relative_strength(self):
        d=fixture()
        stock=compute_factors("AAPL",d,now=NOW)
        b={s:summarize_market(s,d,now=NOW) for s in ("SPY","QQQ")}
        self.assertEqual(relative_strength(stock,b),{"rs20_spy":0,"rs20_qqq":0})
        for key,value in (("return20_start","2020-01-01"),("latest_date","2020-01-01"),("return20",float("nan"))):
            bad=copy.deepcopy(b)
            bad["SPY"][key]=value
            self.assertIsNone(relative_strength(stock,bad))
        b["SPY"]["quality"]["price_adjustment"]="unadjusted"
        self.assertIsNone(relative_strength(stock,b))

if __name__=="__main__":
    unittest.main()
