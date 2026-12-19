"""Offline ATI regression suite. Run: python -m unittest discover -s tests/ati -v"""
import unittest
from dataclasses import replace
from decimal import Decimal as D, localcontext, ROUND_HALF_UP, ROUND_DOWN, ROUND_UP, ROUND_HALF_EVEN
from src.services.ati_simulated_execution import ExecutionCandidate
from src.services.ati_transaction_costs import quote_cost
from src.services.ati_historical_clock import historical_events
from src.services.ati_order_manager import OrderManager, OrderStatus
from src.services.ati_simulated_execution import opening_candidates

def candidate(p=D("100"), n=100, side="BUY"):
    return ExecutionCandidate("ORD-00000001", "AAPL", side, n, "2024-07-05",
        "2024-07-05T13:30:00+00:00", "PRICE_AVAILABLE", p, None)

class TransactionCosts(unittest.TestCase):
    def test_round_trips(self):
        for p in map(D, ("0.50","1","10","100","250.125","1000")):
            for n in (1,10,100):
                with self.subTest(p=p,n=n):
                    b,s = (quote_cost(candidate(p,n,k)) for k in ("BUY","SELL"))
                    self.assertEqual(b.commission+s.commission,D(2))
                    self.assertEqual(b.total_cost+s.total_cost,-b.cash_flow-s.cash_flow)
                    self.assertEqual(b.slippage_cost+s.slippage_cost,p*n*D(".002"))
                    self.assertGreater(b.simulated_price,p)
                    self.assertLess(s.simulated_price,p)

    def test_precision(self):
        cases = [("5",1),("15",1),("0.01",1),("0.00000001",1000000),
            ("0.123456789123456789",100),("250.125",1),("100.005",3),
            ("999999999.999999999",100),("1000000000",2**53-1),
            ("0.01",2**53-1),("123.4567890123456789012345678901234567890",17),("1.005",1)]
        with localcontext() as ctx:
            ctx.prec=100
            for value,n in cases:
                for side in ("BUY","SELL"):
                    with self.subTest(value=value,n=n,side=side):
                        p=D(value); c=candidate(p,n,side); q=quote_cost(c)
                        buy=side=="BUY"
                        exact=p*n*(D("1.001") if buy else D(".999"))
                        gross=exact.quantize(D(".01"),rounding=ROUND_HALF_UP)
                        cash=-gross-D(1) if buy else gross-D(1)
                        self.assertEqual(q.simulated_price,exact/n)
                        self.assertEqual(q.gross_amount,gross)
                        self.assertEqual(q.cash_flow,cash)
                        self.assertEqual(q.total_cost,-cash-p*n if buy else p*n-cash)
                        self.assertLessEqual(abs(q.rounding_adjustment),D(".005"))
                        for prec,mode in ((6,ROUND_DOWN),(12,ROUND_UP),(28,ROUND_HALF_EVEN),(50,ROUND_HALF_UP)):
                            with localcontext() as ext:
                                ext.prec=prec; ext.rounding=mode
                                self.assertEqual(quote_cost(c),q)
                                self.assertEqual((ext.prec,ext.rounding),(prec,mode))

    def test_invalid(self):
        c=candidate()
        cases=[None,{},replace(c,status="REJECTED"),replace(c,reason="missing"),
            replace(c,side="SHORT"),replace(c,quantity=True),replace(c,quantity=0),
            replace(c,quantity=2**53),replace(c,price_basis="adjusted")]
        cases += [replace(c,reference_price=p) for p in
            (None,100,100.0,D("NaN"),D("sNaN"),D("Infinity"),D(0),D(-1),
             D("0.000000001"),D("1000000001"),D("0.00000001"))]
        cases += [replace(c,**{k:True}) for k in
            ("signal_eligible","execution_eligible","point_in_time_verified","execution_price_verified")]
        for i,bad in enumerate(cases):
            with self.subTest(case=i):
                with self.assertRaises(ValueError):
                    quote_cost(bad)

    def test_opening_integration(self):
        b=dict(start="2024-07-03",warmup="2024-01-01",end="2024-07-05",end_exclusive="2024-07-06")
        e=list(historical_events(b)); m=OrderManager(b)
        for event in e[:4]: m.advance(event)
        m.submit("AAPL","BUY",100); m.submit("MSFT","SELL",50)
        original=m.orders(); m.advance(e[4])
        rows={"AAPL":{"date":"2024-07-05","Open":100,"Close":999}}
        a,z=opening_candidates(m,rows)
        q=quote_cost(a)
        self.assertEqual(q.cash_flow,D("-10011"))
        self.assertEqual(q.order_id,a.order_id)
        self.assertFalse(any((q.signal_eligible,q.execution_eligible,q.point_in_time_verified,q.execution_price_verified)))
        with self.assertRaises(ValueError): quote_cost(z)
        self.assertEqual(m.orders(),original)
        self.assertTrue(all(o.status is OrderStatus.PENDING for o in m.orders()))

if __name__=="__main__":
    unittest.main()
