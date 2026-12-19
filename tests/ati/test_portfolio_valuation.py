import unittest
from decimal import Decimal as D
from src.services.ati_cash_ledger import CashPositionLedger
from src.services.ati_historical_clock import historical_events,EventKind
from src.services.ati_portfolio_valuation import PortfolioValuation
from src.services.ati_simulated_execution import ExecutionCandidate
from src.services.ati_transaction_costs import quote_cost

class ValuationTests(unittest.TestCase):
    def setUp(self):
        b=dict(start="2024-07-03",warmup="2024-01-01",end="2024-07-08",end_exclusive="2024-07-09")
        self.events=list(historical_events(b))
        self.v=[e for e in self.events if e.kind==EventKind.PORTFOLIO_VALUATION]
        self.l=CashPositionLedger()
        self.p=PortfolioValuation(b,self.l)
    def trade(self,i,side,session,at):
        self.l.settle(quote_cost(ExecutionCandidate(str(i),"AAPL",side,100,session,at,"PRICE_AVAILABLE",D(100),None)))
    def test_curve(self):
        a=self.p.record(self.v[0],{})
        self.assertEqual(a.nav,D(100000))
        self.trade(1,"BUY","2024-07-05",self.events[4].at)
        b=self.p.record(self.v[1],{"AAPL":{"date":"2024-07-05","Close":120}})
        self.assertEqual(b.nav,D(101989))
        self.assertEqual(b.unrealized_pnl,D(1989))
        self.assertEqual(b.high_water_mark,b.nav)
        self.trade(2,"SELL","2024-07-08",self.events[8].at)
        c=self.p.record(self.v[2],{})
        self.assertEqual(c.nav,D(99978))
        self.assertEqual(c.realized_pnl,D(-22))
        self.assertEqual(c.unrealized_pnl,D(0))
        self.assertEqual(c.high_water_mark,b.nav)
        self.assertEqual(c.drawdown,c.max_drawdown)
        self.assertGreater(c.drawdown,0)
        self.assertEqual(len(self.p.curve()),3)
        self.assertFalse(any((c.signal_eligible,c.execution_eligible,c.point_in_time_verified,c.execution_price_verified)))
    def test_missing_and_invalid(self):
        self.p.record(self.v[0],{})
        self.trade(1,"BUY","2024-07-05",self.events[4].at)
        before=self.p.curve()
        for row in (None,{},{"date":"2024-07-08","Close":100},{"date":"2024-07-05","Close":True},{"date":"2024-07-05","Close":float("nan")},{"date":"2024-07-05","Close":0}):
            with self.subTest(row=row):
                with self.assertRaises(ValueError): self.p.record(self.v[1],{"AAPL":row})
                self.assertEqual(self.p.curve(),before)
        self.assertEqual(self.p.record(self.v[1],{"AAPL":{"date":"2024-07-05","Close":100}}).nav,D(99989))
    def test_event_order(self):
        for event in (self.events[0],self.v[1]):
            with self.assertRaises(ValueError): self.p.record(event,{})
        self.p.record(self.v[0],{})
        with self.assertRaises(ValueError): self.p.record(self.v[0],{})
    def test_future_trade(self):
        self.trade(1,"BUY","2024-07-05",self.events[4].at)
        with self.assertRaises(ValueError): self.p.record(self.v[0],{})
        self.assertEqual(self.p.curve(),())
