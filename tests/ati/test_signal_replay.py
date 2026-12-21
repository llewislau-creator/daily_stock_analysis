import unittest
from unittest.mock import patch
from copy import deepcopy
from test_incremental_regime import fixture
from src.services.ati_signal_replay import SignalReplay,MODES,LOCKS
from src.services.ati_strategy_engine import STRATEGIES

class SignalReplayTests(unittest.TestCase):
    def setUp(self):
        self.c,self.cal=fixture()
        self.e=SignalReplay(self.c)
        self.days=[self.cal.session_close(s) for s in self.cal.sessions_in_range("2024-01-02","2024-01-12")]
    def result(self,t,state="TRIGGERED",regime="BULL",available=True):
        return dict(symbol="AAPL",as_of=t.isoformat(),manifest_id="synthetic",status="research_only" if available else "unavailable",
            regime=dict(research_regime=regime),reason=None if available else "HISTORY_GAP",
            analysis=dict(analysis=dict(strategies=[dict(strategy=s,status=state,short_term="ALIGNED",swing="ALIGNED",signal_eligible=False) for s in STRATEGIES]),
                setups=[dict(strategy=s,mode=m,status="RESEARCH_SCENARIO",levels=dict(entry_low=100),signal_eligible=False) for s in STRATEGIES for m in MODES]),
            **{k:False for k in LOCKS})
    def step(self,i,**kw):
        t=self.days[i]
        with patch.object(self.e._engine,"evaluate",return_value=self.result(t,**kw)):
            return self.e.advance("AAPL",t)
    def test_edges(self):
        for i,state,active,edge in ((0,"READY",False,False),(1,"TRIGGERED",True,True),(2,"TRIGGERED",True,False),(3,"FORMING",False,False),(4,"TRIGGERED",True,True)):
            r=self.step(i,state=state)
            self.assertEqual(len(r["records"]),16)
            self.assertTrue(all(x["candidate_active"]==active and x["new_candidate"]==edge for x in r["records"]))
    def test_gap_and_unavailable(self):
        self.step(0,state="READY")
        r=self.step(2)
        self.assertFalse(any(x["new_candidate"] for x in r["records"]))
        r=self.step(3,available=False)
        self.assertTrue(all(x["reason"]=="HISTORY_GAP" and x["state"]=="UNAVAILABLE" for x in r["records"]))
        self.assertFalse(any(x["new_candidate"] for x in self.step(4)["records"]))
    def test_market_gate(self):
        self.step(0,state="READY")
        for i,regime in enumerate(("BEAR","HIGH_RISK",None),1):
            self.assertFalse(any(x["candidate_active"] for x in self.step(i,regime=regime)["records"]))
    def test_cursor_and_atomic_validation(self):
        self.step(0)
        with self.assertRaises(ValueError): self.step(0)
        t=self.days[1]; bad=self.result(t); bad["analysis"]["setups"].pop()
        with patch.object(self.e._engine,"evaluate",return_value=bad):
            with self.assertRaises(ValueError): self.e.advance("AAPL",t)
        self.step(1)
        with self.assertRaises(ValueError): self.e.advance("AAPL",self.cal.session_open("2024-01-04"))
    def test_isolation_and_locks(self):
        r=self.step(0)
        r["records"][0]["levels"].clear()
        r=self.step(1)
        self.assertEqual(r["records"][0]["levels"],dict(entry_low=100))
        self.assertTrue(all(x[k] is False for x in [r]+r["records"] for k in LOCKS))
    def test_real_engine(self):
        self.c._snapshots["AAPL"]=deepcopy(self.c._snapshots["SPY"])
        e=SignalReplay(self.c)
        r=e.advance("AAPL",self.days[0])
        self.assertEqual(r["status"],"research_only")
        self.assertEqual(len(r["records"]),16)
        self.assertFalse(any(x["new_candidate"] for x in r["records"]))
