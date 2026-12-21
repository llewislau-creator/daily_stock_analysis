import unittest
from copy import deepcopy
from src.services.ati_historical_risk import historical_size
from src.services.ati_market_regime import classify_market,REQUIRED

class HistoricalRiskTests(unittest.TestCase):
    def setUp(self):
        self.b=dict(warmup="2023-01-03",start="2024-01-02",end="2024-01-10",end_exclusive="2024-01-11")
        self.t="2024-01-03T21:00:00Z"
        self.account=dict(equity=100000,cash=100000,entry_low=100,entry_high=100,stop_loss=95,target1=110,existing_stock_value=0,existing_sector_value=0,existing_heat=0,position_count=0,existing_symbol=False,peak_equity=100000)
    def regime(self,vix=15):
        snapshots={}
        for s in ("SPY","QQQ","IWM","VIX"):
            snapshots[s]=dict(symbol=s,status="research_only",rows=200,close=vix if s=="VIX" else 110,ma20=100,ma50=100,ma200=100,latest_date="2024-01-03",return20=10,return20_start="2023-12-04",quality=dict(status="unverified",checks={k:"pass" for k in REQUIRED}))
        return dict(classify_market(snapshots),benchmarks=snapshots,as_of=self.t,manifest_id="synthetic",decision_session=True,execution_eligible=False,point_in_time_verified=False,execution_price_verified=False)
    def size(self,r,**kw):
        return historical_size(self.b,r,**(dict(as_of=self.t,manifest_id="synthetic",account=self.account)|kw))
    def test_allowed_research(self):
        r=self.size(self.regime())
        self.assertEqual(r["shares"],100)
        self.assertEqual(r["status"],"RESEARCH_ONLY")
        self.assertFalse(r["signal_eligible"] or r["execution_eligible"])
    def test_override_and_missing(self):
        self.assertEqual(self.size(self.regime(35))["reasons"],["MARKET_RESTRICTED"])
        r=self.regime();r["benchmarks"].pop("SPY")
        self.assertEqual(self.size(r)["shares"],0)
    def test_context_and_tampering(self):
        for k,v in (("manifest_id","other"),("score",0),("signal_eligible",True),("decision_session",False),("as_of","2024-01-02T21:00:00Z")):
            r=self.regime();r[k]=v
            with self.subTest(k=k): self.assertEqual(self.size(r)["shares"],0)
        self.assertEqual(self.size(self.regime(),as_of="2024-01-03T14:30:00Z")["shares"],0)
    def test_policy_reuse(self):
        for change,reason in ((dict(peak_equity=120000),"DRAWDOWN_HALT"),(dict(target1=109),"RR_TOO_LOW"),(dict(cash=0),"NO_CAPACITY")):
            r=self.size(self.regime(),account=self.account|change)
            with self.subTest(reason=reason):
                self.assertEqual(r["shares"],0)
                self.assertIn(reason,r["reasons"])
