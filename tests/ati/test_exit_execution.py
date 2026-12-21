import unittest
from decimal import Decimal
from src.services.ati_exit_execution import resolve_exit,exit_cost
from src.services.ati_historical_clock import HistoricalEvent,EventKind
from src.services.ati_signal_replay import LOCKS

class ExitExecutionTests(unittest.TestCase):
    def setUp(self):
        self.levels=dict(stop_loss="95",target1="110",target2="120")
    def run_case(self,o,h,l,c,*,opening=False,same=False,target="target1"):
        e=HistoricalEvent(1,"2024-01-03","2024-01-03T14:30:00+00:00" if opening else "2024-01-03T21:00:00+00:00",EventKind.SESSION_OPEN if opening else EventKind.SESSION_CLOSE)
        return resolve_exit(e,dict(date=e.session,Open=o,High=h,Low=l,Close=c),self.levels,entry_session=e.session if same else "2024-01-02",target=target)
    def test_collision(self):
        r=self.run_case(100,125,90,105)
        self.assertEqual((r["reason"],r["reference_price"]),("STOP_FIRST_COLLISION","95"))
    def test_gap_stop(self):
        r=self.run_case(90,None,None,None,opening=True)
        self.assertEqual((r["reason"],r["reference_price"]),("GAP_STOP","90"))
    def test_gap_target(self):
        r=self.run_case(115,None,None,None,opening=True)
        self.assertEqual((r["reason"],r["reference_price"]),("GAP_TARGET","110"))
    def test_same_day(self):
        self.assertEqual(self.run_case(100,None,None,None,opening=True,same=True)["status"],"HOLD")
        self.assertEqual(self.run_case(100,111,96,105,same=True)["reason"],"PROFIT_TARGET")
    def test_target2_and_hold(self):
        self.assertEqual(self.run_case(100,115,96,105,target="target2")["status"],"HOLD")
        self.assertEqual(self.run_case(100,121,96,105,target="target2")["reference_price"],"120")
    def test_invalid_bar(self):
        self.assertEqual(self.run_case(100,90,80,100)["status"],"REVIEW_REQUIRED")
    def test_cost(self):
        r=self.run_case(90,None,None,None,opening=True)
        q=exit_cost(r,order_id="test",symbol="AAPL",quantity=100)
        self.assertEqual(q.cash_flow,Decimal("8990.00"))
        self.assertEqual(q.commission,Decimal("1.00"))
        self.assertTrue(all(getattr(q,k) is False for k in LOCKS))
