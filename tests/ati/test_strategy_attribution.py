import unittest
from decimal import Decimal as D
from copy import deepcopy
import test_strategy_trade_ledger as fixture
from src.services.ati_strategy_attribution import attribute
from src.services.ati_market_regime import WEIGHTS
from src.services.ati_historical_clock import historical_events,EventKind
from src.services.ati_signal_replay import LOCKS

class AttributionTests(unittest.TestCase):
    def setUp(self):
        f=fixture.StrategyTradeLedgerTests()
        f.setUp()
        self.f=f
        self.bounds=dict(start="2024-01-02",warmup="2023-01-02",end="2024-01-05",end_exclusive="2024-01-06")
        self.timeline=[dict(as_of=e.at,decision_session=True,manifest_id="manifest",regime="UNVERIFIED",weights=WEIGHTS,research_regime=l,risk_override=False,**{k:False for k in LOCKS}) for e,l in zip((e for e in historical_events(self.bounds) if e.kind==EventKind.SESSION_CLOSE),("BULL","BEAR","HIGH_RISK","NEUTRAL"))]
    def report(self):
        return attribute(self.bounds,self.timeline,self.f.e.snapshot())
    def test_empty(self):
        r=self.report()
        self.assertEqual(len(r["groups"]),80)
        self.assertEqual(r["overall"]["sample_status"],"EMPTY")
        self.assertIsNone(r["overall"]["win_rate"])
    def test_closed(self):
        self.f.e.close(self.f.enter()["trade_id"],self.f.x)
        r=self.report()
        self.assertEqual(r["overall"]["net_pnl"],D("977"))
        self.assertEqual(r["overall"]["sample_status"],"INSUFFICIENT")
        self.assertEqual(r["overall"]["win_rate"],D(1))
        self.assertIsNone(r["overall"]["profit_factor"])
        self.assertEqual(r["exit_regime_matrix"]["BULL"]["BEAR"],1)
        self.assertEqual(sum(g["trades"] for g in r["groups"]),1)
    def test_open_excluded(self):
        self.f.enter()
        r=self.report()
        self.assertEqual((r["open_trades"],r["closed_trades"]),(1,0))
    def test_wrong_regime(self):
        self.f.enter()
        self.timeline[0]["research_regime"]="BEAR"
        with self.assertRaises(ValueError): self.report()
    def test_duplicate(self):
        self.f.enter()
        s=self.f.e.snapshot()
        s["trades"].append(deepcopy(s["trades"][0]))
        with self.assertRaises(ValueError): attribute(self.bounds,self.timeline,s)
    def test_opening_exit_uses_previous_close(self):
        t=self.f.enter()
        e=[e for e in historical_events(self.bounds) if e.kind==EventKind.SESSION_OPEN][2]
        self.f.e.close(t["trade_id"],dict(self.f.x,at=e.at,session=e.session,reason="GAP_STOP",reference_price="90"))
        r=self.report()
        self.assertEqual(r["exit_regime_matrix"]["BULL"]["BEAR"],1)
        self.assertEqual(r["exit_regime_matrix"]["BULL"]["HIGH_RISK"],0)
    def test_quarantine_exclusion(self):
        t=self.f.enter()
        at=self.timeline[1]["as_of"]
        self.f.e.quarantine(t["trade_id"],at,"DATA_QUARANTINE")
        r=self.report()
        self.assertEqual(r["quarantined_trades"],1)
        self.assertEqual(r["overall"]["trades"],0)
        self.assertEqual(r["quarantine_reasons"],{"DATA_QUARANTINE":1})
    def test_cost_tampering(self):
        self.f.e.close(self.f.enter()["trade_id"],self.f.x)
        s=self.f.e.snapshot()
        s["trades"][0]["commission"]+=D(1)
        with self.assertRaisesRegex(ValueError,"Cost mismatch"):
            attribute(self.bounds,self.timeline,s)
    def test_mode_and_cost_conservation(self):
        self.f.e.close(self.f.enter()["trade_id"],self.f.x)
        r=self.report()
        for k in ("trades","gross_pnl","net_pnl","commission","slippage","rounding","total_cost"):
            self.assertEqual(sum(g[k] for g in r["groups"]),r["overall"][k])
            self.assertEqual(sum(g[k] for g in r["by_mode"].values()),r["overall"][k])
