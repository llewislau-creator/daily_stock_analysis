import unittest
from decimal import Decimal as D
from src.services.ati_cash_ledger import Position
from src.services.ati_action_accounting import quote_action

class CorporateActionTests(unittest.TestCase):
    def setUp(self):
        self.p=Position("AAPL",100,D("10011.00"))
    def quote(self,action,value,**kw):
        return quote_action(self.p,action,D(value),**dict(price_basis="confirmed_unadjusted",entitlement_confirmed=True,**{})|kw)
    def test_dividend(self):
        q=self.quote("DIVIDEND","0.25")
        self.assertEqual(q.cash_delta,D("25.00"))
        self.assertEqual(q.position,self.p)
    def test_splits(self):
        for action,value,shares in (("SPLIT","2",200),("SPLIT","1.5",150),("REVERSE_SPLIT","0.1",10)):
            with self.subTest(action=action,value=value):
                q=self.quote(action,value)
                self.assertEqual(q.position.quantity,shares)
                self.assertEqual(q.position.cost_basis,self.p.cost_basis)
                self.assertEqual(q.cash_delta,D(0))
                self.assertFalse(q.signal_eligible or q.execution_eligible or q.point_in_time_verified)
    def test_unverified(self):
        for basis in ("provider_raw_ohlc","adjusted","unknown",None):
            with self.subTest(basis=basis):
                with self.assertRaises(ValueError): self.quote("SPLIT","2",price_basis=basis)
        with self.assertRaises(ValueError): self.quote("DIVIDEND","0.25",entitlement_confirmed=False)
    def test_invalid(self):
        for action,value in (("SPLIT","0.5"),("REVERSE_SPLIT","2"),("REVERSE_SPLIT","0.015"),("SPLIT","1"),("DIVIDEND","NaN"),("DIVIDEND","0"),("OTHER","2")):
            with self.subTest(action=action,value=value):
                with self.assertRaises(ValueError): self.quote(action,value)
        self.assertEqual(self.p,Position("AAPL",100,D("10011.00")))
