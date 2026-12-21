import unittest
from src.services.ati_holding_audit import audit_session
from src.services.ati_historical_clock import historical_events,EventKind
from src.services.ati_signal_replay import LOCKS

class HoldingAuditTests(unittest.TestCase):
    def setUp(self):
        b=dict(start="2024-01-02",warmup="2023-01-02",end="2024-01-05",end_exclusive="2024-01-06")
        self.e=[e for e in historical_events(b) if e.kind==EventKind.SESSION_CLOSE][1]
        self.prev="2024-01-02"
        self.rows={d:{"date":d,"Open":100,"High":105,"Low":95,"Close":100,"Adj Close":100,"Volume":1000,"Dividends":0,"Stock Splits":0} for d in (self.prev,self.e.session)}
    def audit(self):
        return audit_session("AAPL",self.prev,self.e,self.rows)
    def test_clean(self):
        r=self.audit()
        self.assertEqual(r["status"],"no_observed_issue")
        self.assertTrue(all(r[k] is False for k in LOCKS))
    def test_actions(self):
        for field,value,reason in (("Dividends",1,"DIVIDEND"),("Stock Splits",2,"SPLIT"),("Stock Splits",.5,"REVERSE_SPLIT")):
            with self.subTest(reason=reason):
                self.setUp()
                self.rows[self.e.session][field]=value
                self.assertIn(reason,self.audit()["reasons"])
                self.assertEqual(self.audit()["status"],"quarantined")
    def test_missing(self):
        for d in (self.prev,self.e.session):
            self.setUp()
            del self.rows[d]
            self.assertIn("MISSING_HOLDING_SESSION",self.audit()["reasons"])
    def test_factor(self):
        self.rows[self.e.session]["Adj Close"]=98
        self.assertIn("UNEXPLAINED_FACTOR_CHANGE",self.audit()["reasons"])
    def test_invalid(self):
        self.rows[self.e.session]["Low"]=110
        self.assertIn("INVALID_PRICE",self.audit()["reasons"])
    def test_future_ignored(self):
        self.rows["2024-01-04"]={"Stock Splits":2}
        self.assertEqual(self.audit()["status"],"no_observed_issue")
