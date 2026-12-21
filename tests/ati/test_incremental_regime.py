import unittest
from src.services.ati_snapshot_reader import VerifiedSnapshotContext
from src.services.ati_point_in_time import calendar
from src.services.ati_historical_regime import HistoricalRegime,BENCHMARKS
from src.services.ati_incremental_regime import IncrementalRegime

def fixture(gap=False,duplicate=False):
    b=dict(warmup="2023-01-03",start="2024-01-02",end="2024-02-02",end_exclusive="2024-02-03")
    cal=calendar(b)
    dates=[s.date().isoformat() for s in cal.sessions_in_range(b["warmup"],b["end"])]
    snapshots={}
    for s in BENCHMARKS:
        rows=[]
        for i,d in enumerate(dates):
            if gap and s=="QQQ" and d=="2024-01-10": continue
            p=20 if s=="VIX" else 100+i/10
            rows.append(dict(date=d,Open=p,High=p,Low=p,Close=p,**{"Adj Close":p},Volume=None if s=="VIX" else 100,Dividends=0,**{"Stock Splits":0}))
        if duplicate and s=="SPY": rows.append(dict(rows[-1]))
        snapshots[s]={"rows":rows}
    # Synthetic context only; no claim of actual manifest verification.
    c=object.__new__(VerifiedSnapshotContext)
    object.__setattr__(c,"_bounds",b)
    object.__setattr__(c,"_snapshots",snapshots)
    object.__setattr__(c,"_manifest_id","synthetic")
    return c,cal

class IncrementalRegimeTests(unittest.TestCase):
    def test_reference_parity(self):
        for gap,duplicate in ((False,False),(True,False),(False,True)):
            c,cal=fixture(gap,duplicate)
            ref=HistoricalRegime(c); inc=IncrementalRegime(c)
            for s in cal.sessions_in_range(c._bounds["start"],c._bounds["end"]):
                for t in (cal.session_open(s),cal.session_close(s)):
                    with self.subTest(gap=gap,duplicate=duplicate,t=str(t)):
                        self.assertEqual(inc.advance(t),ref.evaluate(t))
    def test_cursor_and_isolation(self):
        c,cal=fixture()
        inc=IncrementalRegime(c)
        t=cal.session_close("2024-01-03")
        a=inc.advance(t)
        a["benchmarks"].clear()
        self.assertEqual(inc.advance(t),HistoricalRegime(c).evaluate(t))
        with self.assertRaises(ValueError): inc.advance(cal.session_close("2024-01-02"))
        with self.assertRaises(ValueError): inc.advance("2024-02-05T21:00:00Z")
        self.assertEqual(inc.advance(t),HistoricalRegime(c).evaluate(t))
    def test_missing_session(self):
        c,cal=fixture(gap=True)
        inc=IncrementalRegime(c)
        a=inc.advance(cal.session_close("2024-01-09"))
        self.assertIsNotNone(a["research_regime"])
        b=inc.advance(cal.session_close("2024-01-10"))
        self.assertIsNone(b["research_regime"])
        self.assertEqual(b["regime"],"UNVERIFIED")
        self.assertFalse(b["signal_eligible"])
