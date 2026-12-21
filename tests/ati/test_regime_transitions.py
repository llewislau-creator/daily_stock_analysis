import unittest
from copy import deepcopy
from src.services.ati_regime_transitions import analyze_transitions
from src.services.ati_point_in_time import calendar
from src.services.ati_market_regime import WEIGHTS

class RegimeTransitionTests(unittest.TestCase):
    def setUp(self):
        self.b=dict(warmup="2023-01-03",start="2024-01-02",end="2024-01-10",end_exclusive="2024-01-11")
        cal=calendar(self.b)
        labels=["BULL","STRONG_BULL",None,"BEAR","HIGH_RISK","HIGH_RISK","NEUTRAL"]
        self.rows=[dict(as_of=cal.session_close(s).isoformat(),decision_session=True,regime="UNVERIFIED",
            research_regime=l,weights=WEIGHTS.copy(),manifest_id="synthetic",risk_override=i==4,
            signal_eligible=False,execution_eligible=False,point_in_time_verified=False,execution_price_verified=False)
            for i,(s,l) in enumerate(zip(cal.sessions_in_range(self.b["start"],self.b["end"]),labels))]
    def test_distribution(self):
        r=analyze_transitions(self.b,self.rows)
        self.assertEqual(r["sessions"],7)
        self.assertEqual(r["unverified_sessions"],1)
        self.assertEqual(r["risk_override_sessions"],1)
        self.assertEqual(r["distribution"]["HIGH_RISK"]["average_duration"],2)
        self.assertAlmostEqual(sum(v["fraction"] for v in r["distribution"].values()),1)
        self.assertEqual([x["sessions"] for x in r["cycles"]],[2,1,3,1])
    def test_transitions(self):
        r=analyze_transitions(self.b,self.rows)
        m=r["transition_matrix"]
        self.assertEqual(m["BULL"]["STRONG_BULL"],1)
        self.assertEqual(m["STRONG_BULL"]["BEAR"],0)
        self.assertEqual(m["HIGH_RISK"]["HIGH_RISK"],1)
        self.assertEqual(r["observed_pairs"],4)
        self.assertEqual(r["excluded_pairs"],2)
    def test_invalid_timeline(self):
        with self.assertRaises(ValueError): analyze_transitions(self.b,self.rows[:-1])
        for key,value in (("as_of",self.rows[1]["as_of"]),("manifest_id","other"),("signal_eligible",True),("research_regime","OTHER"),("risk_override",True)):
            rows=deepcopy(self.rows); rows[0][key]=value
            with self.subTest(key=key):
                with self.assertRaises(ValueError): analyze_transitions(self.b,rows)
    def test_all_unverified(self):
        rows=deepcopy(self.rows)
        for row in rows: row.update(research_regime=None,risk_override=False)
        r=analyze_transitions(self.b,rows)
        self.assertEqual(r["unverified_sessions"],7)
        self.assertEqual(r["observed_pairs"],0)
        self.assertEqual(r["excluded_pairs"],6)
        self.assertEqual(r["runs"][0]["sessions"],7)
