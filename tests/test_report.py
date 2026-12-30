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

    def test_context_does_not_infer_capabilities(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/"main.js").write_text("new WebGPURenderer();")
            result=report(d,profiles=["web"])
            webgpu=next(r for r in result["recommendations"] if r["technology"]=="webgpu-backend")
            self.assertEqual(webgpu["audit_status"],"static_lead")
            self.assertEqual(webgpu["status"],"investigate")
            self.assertFalse(webgpu["runtime_verified"])
            self.assertIn("webgpu-api",webgpu["unknown_prerequisites"])
            self.assertIn("webgpu-backend",{r["technology"] for r in result["candidates"]})

    def test_blocked_dependency_even_with_static_lead(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/"world.cpp").write_text("PredictiveStreaming tracker;")
            result=report(d,profiles=["open-world"],blocked=["asset-lifetime"])
            row=next(r for r in result["recommendations"] if r["technology"]=="predictive-streaming")
            self.assertEqual(row["audit_status"],"static_lead")
            self.assertEqual(row["status"],"blocked")

    def test_incomplete_report_is_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/"main.js").write_text("A"*100)
            result=report(d,max_total_bytes=1)
            self.assertTrue(result["coverage"]["incomplete"])
            self.assertTrue(all(c["status"]=="unknown" for c in result["candidates"]))
