import unittest
from dataclasses import replace
from decimal import Decimal as D
from src.services.ati_cash_ledger import CashPositionLedger
from src.services.ati_simulated_execution import ExecutionCandidate
from src.services.ati_transaction_costs import quote_cost

def q(i,side,n=100,p="100",symbol="AAPL",at="2024-07-05T13:30:00+00:00"):
    return quote_cost(ExecutionCandidate(str(i),symbol,side,n,at[:10],at,"PRICE_AVAILABLE",D(p),None))

class LedgerTests(unittest.TestCase):
    def test_round_trip(self):
        l=CashPositionLedger()
        l.settle(q(1,"BUY"))
        self.assertEqual(l.cash,D("89989"))
        self.assertEqual(l.positions()[0].cost_basis,D("10011"))
        l.settle(q(2,"SELL"))
        self.assertEqual(l.cash,D("99978"))
        self.assertEqual(l.realized_pnl,D("-22"))
        self.assertEqual(l.positions(),())
        self.assertEqual(len(l.entries()),2)

    def test_weighted_partial(self):
        l=CashPositionLedger()
        l.settle(q(1,"BUY",10,"100"))
        l.settle(q(2,"BUY",10,"200"))
        basis=l.positions()[0].cost_basis
        self.assertEqual(basis,D("3005"))
        e=l.settle(q(3,"SELL",7,"150"))
        self.assertEqual(l.positions()[0].quantity,13)
        self.assertEqual(l.positions()[0].cost_basis,D("1953.25"))
        self.assertEqual(e.realized_pnl,D("-3.80"))
        l.settle(q(4,"SELL",13,"150"))
        self.assertEqual(l.positions(),())
        self.assertEqual(l.cash-D("100000"),l.realized_pnl)

    def test_rejections_atomic(self):
        l=CashPositionLedger()
        l.settle(q(1,"BUY"))
        before=(l.cash,l.positions(),l.entries(),l.realized_pnl)
        for bad in (q(1,"BUY"),q(2,"BUY",100000),q(3,"SELL",101),
                    q(4,"SELL",1,symbol="MSFT"),q(5,"BUY",at="2024-07-03T13:30:00+00:00"),
                    replace(q(6,"BUY"),cash_flow=D("-1")),None):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError): l.settle(bad)
                self.assertEqual((l.cash,l.positions(),l.entries(),l.realized_pnl),before)
        l.settle(q(7,"SELL"))
        self.assertEqual(l.cash,D("99978"))

    def test_initial_cash(self):
        for bad in (100000,True,D("-1"),D("NaN"),D("Infinity"),D("1.001")):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError): CashPositionLedger(bad)
        self.assertEqual(CashPositionLedger(D(0)).cash,D("0.00"))

    def test_isolation(self):
        a,b=CashPositionLedger(),CashPositionLedger()
        e=a.settle(q(1,"BUY"))
        self.assertFalse(e.signal_eligible or e.execution_eligible)
        self.assertEqual(b.cash,D("100000"))
        self.assertEqual(b.positions(),())
        self.assertEqual(b.entries(),())
