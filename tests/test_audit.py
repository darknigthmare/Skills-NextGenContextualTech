import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nextgen-contextual-tech/scripts"))
from audit_technologies import audit
from scan_projects import scan

class AuditTests(unittest.TestCase):
    def test_static_only(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "main.ts").write_text("const mesh = new InstancedMesh();")
            (root / "node_modules").mkdir()
            (root / "node_modules/ignored.js").write_text("new Worker();")
            result = audit(root)
            found = {f["technology"]: f for f in result["findings"]}
            self.assertEqual(found["lod"]["status"], "static_lead")
            self.assertEqual(found["workers"]["status"], "not_detected")
            self.assertFalse(result["runtime_verified"])
    def test_multiple_roots(self):
        with tempfile.TemporaryDirectory() as d:
            result = scan([d, Path(d)/"missing"])
            self.assertEqual(len(result["projects"]), 2)
            self.assertIn("error", result["projects"][1])
