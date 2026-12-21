import unittest
from decimal import Decimal as D
from hashlib import sha256
import json
from src.services.ati_strategy_trade_ledger import StrategyTradeLedger
from src.services.ati_signal_replay import LOCKS
from src.services.ati_historical_clock import historical_events

class StrategyTradeLedgerTests(unittest.TestCase):
    def setUp(self):
        b=dict(start="2024-01-02",warmup="2023-01-02",end="2024-01-05",end_exclusive="2024-01-06")
        self.e=StrategyTradeLedger(b,"manifest")
        events=list(historical_events(b))
        self.c=dict(symbol="AAPL",strategy="bull_trend",mode="swing",decision_at=events[3].at,status="PENDING",research_regime="BULL",**{k:False for k in LOCKS})
        self.c["candidate_id"]=sha256(json.dumps(["manifest","AAPL","bull_trend","swing",events[3].at],separators=(",",":")).encode()).hexdigest()
        self.q=dict(candidate_id=self.c["candidate_id"],manifest_id="manifest",symbol="AAPL",decision_at=events[3].at,scheduled_at=events[4].at,status="research_only",levels=dict(stop_loss="95",entry_low="99",entry_high="105",target1="110",target2="120"),**{k:False for k in LOCKS})
        self.o=dict(candidate_id=self.c["candidate_id"],at=events[4].at,status="OPEN",reason="HYPOTHETICAL_OPEN",reference_price="100",**{k:False for k in LOCKS})
        self.x=dict(at=events[5].at,session=events[5].session,status="EXIT_QUOTED",reason="PROFIT_TARGET",reference_price="110",**{k:False for k in LOCKS})
    def enter(self): return self.e.enter(self.c,self.q,self.o,quantity=100)
    def test_reconciliation(self):
        t=self.e.close(self.enter()["trade_id"],self.x)
        self.assertEqual(t["gross_pnl"],D("1000"))
        self.assertEqual(t["net_pnl"],D("977"))
        self.assertEqual(t["commission"],D("2"))
        self.assertEqual(t["slippage"],D("21"))
        self.assertEqual(t["initial_risk"],D("510"))
        self.assertEqual(t["holding_sessions"],1)
        self.assertTrue(all(t[k] is False for k in LOCKS))
    def test_duplicate(self):
        t=self.enter()
        before=self.e.snapshot()
        with self.assertRaises(ValueError): self.enter()
        self.assertEqual(before,self.e.snapshot())
        self.e.close(t["trade_id"],self.x)
        before=self.e.snapshot()
        with self.assertRaises(ValueError): self.e.close(t["trade_id"],self.x)
        self.assertEqual(before,self.e.snapshot())
    def test_invalid_quantity(self):
        for n in (0,-1,True,1.5,100000):
            with self.assertRaises(ValueError): self.e.enter(self.c,self.q,self.o,quantity=n)
        self.assertFalse(self.e.snapshot()["trades"])
    def test_invalid_exit_atomic(self):
        t=self.enter()
        before=self.e.snapshot()
        with self.assertRaises(ValueError): self.e.close(t["trade_id"],dict(self.x,reference_price="0"))
        self.assertEqual(before,self.e.snapshot())
    def test_identity_and_copy(self):
        t=self.enter()
        t["levels"].clear()
        self.assertTrue(self.e.snapshot()["trades"][0]["levels"])
        self.assertEqual(t["trade_id"],sha256(("trade-v1:"+self.c["candidate_id"]).encode()).hexdigest())
    def test_invalid_entry(self):
        for o in (dict(self.o,reference_price="106"),dict(self.o,at=self.c["decision_at"]),dict(self.o,execution_eligible=True)):
            with self.assertRaises(ValueError): self.e.enter(self.c,self.q,o,quantity=100)
        self.assertFalse(self.e.snapshot()["trades"])
