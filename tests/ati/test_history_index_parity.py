import unittest
from test_incremental_regime import fixture
from src.services.ati_historical_factors import prepare_history,build_row_index
from src.services.ati_historical_regime import HistoricalRegime
from src.services.ati_point_in_time import completed_sessions,timestamp
from src.services.ati_historical_clock import historical_events,EventKind

class HistoryIndexParityTests(unittest.TestCase):
    def test_all_fixture_sessions(self):
        c,cal=fixture()
        index=build_row_index(c)
        engine=HistoricalRegime(c)
        for e in historical_events(c._bounds):
            if e.kind!=EventKind.SESSION_CLOSE: continue
            stamp=timestamp(e.at)
            sessions=completed_sessions(cal,c._bounds,stamp)
            regime=engine.evaluate(stamp)
            for symbol in ("SPY","QQQ","IWM","AAPL"):
                with self.subTest(symbol=symbol,at=e.at):
                    self.assertEqual(prepare_history(c,symbol,stamp,sessions,regime),prepare_history(c,symbol,stamp,sessions,regime,index=index))
    def test_duplicate_fallback(self):
        c,_=fixture()
        rows=c._snapshots["SPY"]["rows"]
        rows.append(dict(rows[-1]))
        self.assertNotIn("SPY",build_row_index(c))
    def test_order_fallback(self):
        c,_=fixture()
        rows=c._snapshots["SPY"]["rows"]
        rows.reverse()
        self.assertNotIn("SPY",build_row_index(c))
