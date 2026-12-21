import unittest
from unittest.mock import patch
from decimal import Decimal
from test_incremental_regime import fixture
from src.services.ati_historical_regime import HistoricalRegime
from src.services.ati_historical_clock import historical_events,EventKind
from src.services.ati_replay_serialization import canonical_replay

class ReplayOptimizationTests(unittest.TestCase):
    def test_encoding(self):
        a={"b":{"z","a"},"a":Decimal("1.20")}
        b={"a":Decimal("1.20"),"b":{"a","z"}}
        self.assertEqual(canonical_replay(a),canonical_replay(b))
        self.assertEqual(canonical_replay(a),b'{"a":"1.20","b":["a","z"]}')
    def test_invalid_encoding(self):
        for x in (object(),float("nan"),Decimal("Infinity"),{1,2}):
            with self.subTest(value=type(x).__name__):
                with self.assertRaises((ValueError,TypeError)): canonical_replay(x)
    def test_cache_isolation_and_invalidation(self):
        c,_=fixture()
        e=[e for e in historical_events(c._bounds) if e.kind==EventKind.SESSION_CLOSE]
        h=HistoricalRegime(c)
        from src.services.ati_historical_regime import classify_market
        with patch("src.services.ati_historical_regime.classify_market",wraps=classify_market) as call:
            a=h.evaluate(e[0].at)
            b=h.evaluate(e[0].at)
            self.assertEqual(a,b)
            a["benchmarks"].clear()
            self.assertEqual(h.evaluate(e[0].at),b)
            self.assertEqual(call.call_count,1)
            h.evaluate(e[1].at)
            self.assertEqual(call.call_count,2)
        self.assertEqual(h.evaluate(e[0].at),HistoricalRegime(c).evaluate(e[0].at))
