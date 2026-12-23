"""Offline regression: real exchange calendar, simulated provider payloads.

Run with python -m unittest discover -s tests -p test_phase63_daily_sessions.py.
No external provider, scanner, database or API credentials are used.
"""
import ast
import logging
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from typing import Optional, Tuple, Callable

import pandas as pd

from src.services.ati_daily_sessions import CompletedSessionValidator, DailySessionQualityError
from src.services.ati_market_overview import summarize_market
from src.services.ati_timeframes import aggregate_history

NOW = "2026-12-23T07:17:00Z"


def frame(*dates):
    return pd.DataFrame({"date": pd.to_datetime(list(dates)), "open": 100.,
                         "high": 102., "low": 99., "close": 101., "volume": 1000.})


def rows(f):
    return f.assign(date=f.date.dt.strftime("%Y-%m-%d")).to_dict("records")


class Sessions(unittest.TestCase):
    def validate(self, *dates, symbol="AAPL", now=NOW):
        return CompletedSessionValidator(symbol, now=now).completed_frame(frame(*dates))

    def test_completed_latest(self):
        self.assertEqual(len(self.validate("2026-12-21", "2026-12-22")), 2)

    def test_stale(self):
        with self.assertRaisesRegex(DailySessionQualityError, "expected=2026-12-22 actual=2026-12-21"):
            self.validate("2026-12-21")

    def test_internal_gap(self):
        with self.assertRaisesRegex(DailySessionQualityError, "missing=2026-12-21"):
            self.validate("2026-12-18", "2026-12-22")

    def test_weekend(self):
        self.assertEqual(len(self.validate("2026-12-18", "2026-12-21", now="2026-12-21T22:00:00Z")), 2)

    def test_holiday(self):
        self.assertEqual(len(self.validate("2026-12-24", now="2026-12-26T14:00:00Z")), 1)

    def test_early_close(self):
        self.assertEqual(len(self.validate("2026-12-23", "2026-12-24", now="2026-12-24T18:01:00Z")), 2)

    def test_intraday_partial_excluded(self):
        got = self.validate("2026-12-21", "2026-12-22", now="2026-12-22T17:00:00Z")
        self.assertEqual(got.date.dt.strftime("%Y-%m-%d").tolist(), ["2026-12-21"])

    def test_intraday_partial_not_substitute(self):
        with self.assertRaises(DailySessionQualityError):
            self.validate("2026-12-18", "2026-12-22", now="2026-12-22T17:00:00Z")

    def test_future(self):
        with self.assertRaisesRegex(DailySessionQualityError, "unexpected=2026-12-24"):
            self.validate("2026-12-21", "2026-12-22", "2026-12-24")

    def test_duplicate(self):
        with self.assertRaisesRegex(DailySessionQualityError, "duplicate_or_unordered"):
            self.validate("2026-12-22", "2026-12-22")

    def test_unordered(self):
        with self.assertRaisesRegex(DailySessionQualityError, "duplicate_or_unordered"):
            self.validate("2026-12-22", "2026-12-21")

    def test_calendar_unavailable(self):
        with patch("exchange_calendars.get_calendar", side_effect=RuntimeError("test")):
            with self.assertRaisesRegex(DailySessionQualityError, "calendar_or_dates_unverified"):
                self.validate("2026-12-22")

    def test_invalid_date(self):
        with self.assertRaises(DailySessionQualityError):
            CompletedSessionValidator("AAPL", now=NOW)(pd.DataFrame({"date": [None]}))

    def test_vix_grid(self):
        self.assertEqual(len(self.validate("2026-12-24", "2026-12-25", "2026-12-28",
                                          now="2026-12-28T22:00:00Z", symbol="^VIX")), 3)

    def test_benchmark_quality_remains_research_only(self):
        result = summarize_market("SPY", {"data": rows(frame("2026-12-21", "2026-12-22")),
                                          "price_adjustment": "forward", "ohlc_synthesized": False,
                                          "data_source": "YfinanceFetcher"}, now=pd.Timestamp(NOW).to_pydatetime())
        self.assertEqual(result["status"], "research_only")
        self.assertFalse(result["signal_eligible"])
        self.assertEqual(result["data_source"], "YfinanceFetcher")

    def test_benchmark_empty_unavailable(self):
        result = summarize_market("SPY", {}, now=pd.Timestamp(NOW).to_pydatetime())
        self.assertEqual(result["status"], "unavailable")
        self.assertFalse(result["signal_eligible"])

    def test_timeframes_do_not_unlock_signals(self):
        result = aggregate_history(rows(frame("2026-12-21", "2026-12-22")), "daily",
                                   "forward", False, now=pd.Timestamp(NOW).to_pydatetime())
        self.assertEqual(result["data_quality"]["checks"]["freshness"], "pass")
        self.assertEqual(result["data_quality"]["checks"]["price_consistency"], "unknown")
        self.assertFalse(result["signal_eligible"])


class FetchError(Exception):
    pass


def isolated_manager_method(events):
    """Compile the actual manager method, with external DSA dependencies replaced.

    This exercises the real US route loop without importing every live provider.
    Full application integration is a separate acceptance gate.
    """
    src = Path(__file__).resolve().parents[1] / "data_provider/base.py"
    tree = ast.parse(src.read_text())
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "DataFetcherManager")
    method = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "get_daily_data")
    # Replace the one function-local import with offline, fixture-based classifiers.
    method.body = [node for node in method.body if not (isinstance(node, ast.ImportFrom) and node.module == "us_index_mapping")]
    ns = dict(pd=pd, Optional=Optional, Tuple=Tuple, Callable=Callable, AnalysisTarget=object,
              ParseStatus=SimpleNamespace(UNSUPPORTED="unsupported", INDEX="index"),
              parse_analysis_target=lambda code: SimpleNamespace(asset_type="stock"),
              normalize_stock_code=lambda code: code, is_us_index_code=lambda code: code.startswith("^"),
              is_us_stock_code=lambda code: not code.startswith("^"),
              _market_tag=lambda code: "us", logger=logging.getLogger("phase63.route"),
              time=time, DataFetchError=FetchError,
              summarize_exception=lambda exc: (type(exc).__name__, str(exc)),
              record_provider_run_started=lambda **kwargs: None,
              record_provider_run=lambda **kwargs: events.append(kwargs))
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(src), "exec"), ns)
    return ns["get_daily_data"]


class Manager:
    def __init__(self, sources):
        self.fetchers = [SimpleNamespace(name=name, frame=f) for name, f in sources]
        self.calls, self.successes, self.failures, self.events = [], [], [], []
        self.get_daily_data = isolated_manager_method(self.events).__get__(self)

    def _warn_bare_index_conflict(self, target): pass
    def _get_fetchers_snapshot(self): return self.fetchers
    def _filter_daily_fetchers_for_market(self, fetchers, market): return fetchers
    def _filter_fetchers_by_capability(self, fetchers, capability): return fetchers
    def _longbridge_preferred(self, capability): return False
    def _futu_realtime_enabled(self): return False
    def _order_us_sources_by_priority(self, sources, pin_first): return sources
    def _is_daily_source_available(self, fetcher, market): return True
    def _call_fetcher_method(self, fetcher, method, **kwargs):
        self.calls.append(fetcher.name)
        return fetcher.frame
    def _record_daily_source_success(self, fetcher, market): self.successes.append(fetcher.name)
    def _record_daily_source_failure(self, fetcher, market, error): self.failures.append(fetcher.name)


class Routing(unittest.TestCase):
    def setUp(self):
        self.stale = frame("2026-12-21")
        self.fresh = frame("2026-12-21", "2026-12-22")
        self.validator = CompletedSessionValidator("AAPL", now=NOW)

    def test_stale_primary_fresh_fallback(self):
        manager = Manager([("FinnhubFetcher", self.stale), ("YfinanceFetcher", self.fresh)])
        with self.assertLogs("phase63.route", level="WARNING") as logs:
            got, source = manager.get_daily_data("AAPL", daily_validator=self.validator)
        self.assertEqual(source, "YfinanceFetcher")
        self.assertEqual(len(got), 2)
        self.assertEqual(manager.calls, ["FinnhubFetcher", "YfinanceFetcher"])
        self.assertEqual(manager.failures, [])
        self.assertEqual(manager.successes, manager.calls)
        self.assertIn("expected=2026-12-22", logs.output[0])
        self.assertEqual(manager.events[0]["fallback_to"], "AlphaVantageFetcher")

    def test_all_stale_fail_closed(self):
        manager = Manager([("FinnhubFetcher", self.stale), ("YfinanceFetcher", self.stale)])
        with self.assertRaisesRegex(FetchError, "rejected"):
            manager.get_daily_data("AAPL", daily_validator=self.validator)
        self.assertEqual(len(manager.calls), 2)
        self.assertEqual(manager.failures, [])

    def test_legacy_without_validator_unchanged(self):
        manager = Manager([("FinnhubFetcher", self.stale), ("YfinanceFetcher", self.fresh)])
        got, source = manager.get_daily_data("AAPL")
        self.assertEqual((len(got), source), (1, "FinnhubFetcher"))
        self.assertEqual(len(manager.calls), 1)

    def test_fresh_primary_no_extra_call(self):
        manager = Manager([("FinnhubFetcher", self.fresh), ("YfinanceFetcher", self.stale)])
        got, source = manager.get_daily_data("AAPL", daily_validator=self.validator)
        self.assertEqual(source, "FinnhubFetcher")
        self.assertEqual(len(manager.calls), 1)

    def test_gap_primary_fresh_fallback(self):
        manager = Manager([("FinnhubFetcher", frame("2026-12-18", "2026-12-22")),
                           ("YfinanceFetcher", self.fresh)])
        with self.assertLogs("phase63.route", level="WARNING") as logs:
            _, source = manager.get_daily_data("AAPL", daily_validator=self.validator)
        self.assertEqual(source, "YfinanceFetcher")
        self.assertIn("missing=2026-12-21", logs.output[0])

    def test_all_empty_fails_closed(self):
        manager = Manager([("FinnhubFetcher", frame()), ("YfinanceFetcher", frame())])
        with self.assertRaises(FetchError):
            manager.get_daily_data("AAPL", daily_validator=self.validator)

    def test_index_fallback(self):
        manager = Manager([("YfinanceFetcher", self.stale), ("FinnhubFetcher", self.fresh)])
        got, source = manager.get_daily_data("^VIX", daily_validator=CompletedSessionValidator("^VIX", now=NOW))
        self.assertEqual(source, "FinnhubFetcher")
        self.assertEqual(manager.calls, ["YfinanceFetcher", "FinnhubFetcher"])


if __name__ == "__main__":
    unittest.main()
