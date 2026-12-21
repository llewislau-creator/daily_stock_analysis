import unittest
from unittest.mock import patch
from src.services.ati_strategy_regression import require,historical_strategy_regression,BASELINE,BOUNDS

class StrategyRegressionTests(unittest.TestCase):
    def test_require(self):
        require(True,"ok")
        with self.assertRaisesRegex(AssertionError,"coverage"):
            require(False,"coverage")
    def test_manifest_mismatch(self):
        with patch("src.services.ati_strategy_regression.build_manifest",return_value={"manifest_id":"wrong"}):
            with self.assertRaisesRegex(AssertionError,"Manifest mismatch"):
                historical_strategy_regression()
    def test_baseline(self):
        self.assertEqual(len(BASELINE),64)
        self.assertEqual(BOUNDS["start"],"2021-12-17")
        self.assertEqual(BOUNDS["end"],"2026-12-17")
