import unittest
from copy import deepcopy
from unittest.mock import patch
from test_incremental_regime import fixture
from src.services.ati_historical_entry_exit import HistoricalEntryExit
from src.services.ati_signal_replay import LOCKS
from src.services.ati_historical_clock import EventKind

class HistoricalEntryExitTests(unittest.TestCase):
    def setUp(self):
        c,cal=fixture()
        c._snapshots["AAPL"]=deepcopy(c._snapshots["SPY"])
        self.row=next(r for r in c._snapshots["AAPL"]["rows"] if r["date"]=="2024-01-03")
        self.e=HistoricalEntryExit(c)
        self.q=dict(symbol="AAPL",scheduled_at=cal.session_open("2024-01-03").isoformat(),levels=dict(entry_low="100",entry_high="150",stop_loss="90",target1="160",target2="180"),status="research_only",**{k:False for k in LOCKS})
    def prepare(self):
        for event in self.e._events[:4]: self.e.step(event)
        self.e._pending["test"]=deepcopy(self.q)
    def test_open_only(self):
        self.prepare()
        self.row["High"]=float("nan")
        with patch.object(self.e._mode,"transition") as transition:
            r=self.e.step(self.e._events[4])
            self.assertEqual(r[0]["status"],"OPEN")
            transition.assert_called_once()
        self.assertIn("test",self.e.snapshot()["open"])
        self.assertTrue(all(r[0][k] is False for k in LOCKS))
    def test_outside_zone(self):
        self.prepare()
        self.row["Open"]=151
        with patch.object(self.e._mode,"transition"):
            r=self.e.step(self.e._events[4])
        self.assertEqual(r[0]["reason"],"OUTSIDE_ENTRY_ZONE")
        self.assertFalse(self.e.snapshot()["pending"])
        self.assertFalse(self.e.snapshot()["open"])
    def test_invalid_open(self):
        self.prepare()
        self.row["Open"]=0
        with patch.object(self.e._mode,"transition"):
            self.assertEqual(self.e.step(self.e._events[4])[0]["reason"],"INVALID_OPEN")
    def test_cursor(self):
        with self.assertRaises(ValueError): self.e.step(self.e._events[1])
        self.e.step(self.e._events[0])
        with self.assertRaises(ValueError): self.e.step(self.e._events[0])
    def test_collision_observation(self):
        self.prepare()
        self.row.update(High=181,Low=89)
        with patch.object(self.e._mode,"transition"):
            self.e.step(self.e._events[4])
        with patch.object(self.e._gate,"boundary_review",return_value=dict(status="no_observed_issue")):
            r=self.e.step(self.e._events[5])
        self.assertEqual(r[0]["hits"],["stop_loss","target1","target2"])
        self.assertEqual(r[0]["status"],"EXIT_OBSERVED")
        self.assertIn("test",self.e.snapshot()["open"])
    def test_missed_open(self):
        self.prepare()
        self.e._pending["test"]["scheduled_at"]=self.e._events[0].at
        with patch.object(self.e._mode,"transition"):
            self.assertEqual(self.e.step(self.e._events[4])[0]["status"],"EXPIRED")
