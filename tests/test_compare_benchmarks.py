import importlib.util
import unittest
from pathlib import Path
spec = importlib.util.spec_from_file_location("bench", Path(__file__).resolve().parents[1] / "nextgen-contextual-tech/scripts/compare_benchmarks.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

class BenchmarkTests(unittest.TestCase):
    def test_summary(self):
        self.assertEqual(bench.summarize([10,20,30])["median_ms"],20)
        self.assertEqual(bench.summarize([10,20,30])["p95_ms"],30)
    def test_invalid(self):
        for values in ([], [0], [float("nan")], [True]):
            with self.assertRaises(ValueError):
                bench.summarize(values)
    def test_mismatch(self):
        with self.assertRaises(ValueError):
            bench.compare({"config":{}}, {"config":{}})
    def test_comparison(self):
        config = dict.fromkeys(("scene","hardware","resolution","settings","build_mode","camera_path","seed"),"test")
        self.assertEqual(bench.compare({"config":config,"frame_ms":[20]}, {"config":config,"frame_ms":[10]})["median_reduction_percent"],50)
