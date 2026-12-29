import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"nextgen-contextual-tech/scripts"))
from report import report

class ReportTests(unittest.TestCase):
    def test_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/"main.js").write_text("new Worker();")
            result = report(d)
            worker = next(c for c in result["candidates"] if c["technology"]=="workers")
            self.assertEqual(worker["evidence"],["main.js:1"])
            self.assertEqual(worker["status"],"static_lead")
            self.assertFalse(result["runtime_verified"])
