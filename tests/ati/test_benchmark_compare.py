import unittest
from copy import deepcopy
from src.services.ati_benchmark_compare import compare

class BenchmarkCompareTests(unittest.TestCase):
    def pair(self):
        a=dict(incremental=False,shadow=False,elapsed_seconds=10,peak_rss_kib=100,
            sha256="a"*64,reconciled_trades=2,quantity=10,trade_counts={"CLOSED":2},
            statistics={},attribution={},counts={})
        b=deepcopy(a)
        b.update(incremental=True,elapsed_seconds=5,peak_rss_kib=75)
        return a,b

    def test_metrics_and_locks(self):
        r=compare(*self.pair())
        self.assertEqual(r["speedup"],2)
        self.assertEqual(r["peak_rss_reduction_fraction"],.25)
        for k in ("signal_eligible","execution_eligible","point_in_time_verified","execution_price_verified"):
            self.assertIs(r[k],False)

    def test_parity_faults(self):
        for key in ("sha256","reconciled_trades","quantity","trade_counts","statistics","attribution","counts"):
            with self.subTest(key=key):
                a,b=self.pair()
                b[key]=None
                with self.assertRaises(ValueError): compare(a,b)

    def test_invalid_metrics_and_modes(self):
        for key,value in (("elapsed_seconds",0),("peak_rss_kib",float("nan")),("incremental",False),("shadow",True)):
            with self.subTest(key=key):
                a,b=self.pair()
                b[key]=value
                with self.assertRaises(ValueError): compare(a,b)
