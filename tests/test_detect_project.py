import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("detect_project", Path(__file__).resolve().parents[1] / "nextgen-contextual-tech/scripts/detect_project.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class DetectionTests(unittest.TestCase):
    def test_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(module.detect(d)["evidence"], [])
    def test_multiple_candidates(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "project.godot").touch()
            (p / "package.json").write_text(json.dumps({"dependencies":{"three":"^0.180.0"}}))
            result = module.detect(p)
            self.assertEqual({e["candidate"] for e in result["evidence"]}, {"Godot", "three"})
            self.assertFalse(result["runtime_verified"])
    def test_invalid_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "package.json").write_text("{")
            self.assertIn("error", module.detect(d)["evidence"][0])

    def test_non_object_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/"package.json").write_text("[]")
            self.assertIn("error", module.detect(d)["evidence"][0])

    def test_oversized_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/"package.json").write_text(" "*1000001)
            self.assertIn("error", module.detect(d)["evidence"][0])

if __name__ == "__main__":
    unittest.main()
