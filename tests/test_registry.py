import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"nextgen-contextual-tech/scripts"))
from validate_registry import validate

def entry(key, deps):
    return dict(id=key,domain="test",maturity="unknown",source="test",prerequisites=deps,alternatives=[])

class RegistryTests(unittest.TestCase):
    def test_external_prerequisite(self):
        self.assertEqual(validate({"entries":[entry("a",["external"])]}),[])
    def test_cycle(self):
        self.assertTrue(validate({"entries":[entry("a",["b"]),entry("b",["a"])]}))
    def test_duplicate(self):
        self.assertTrue(validate({"entries":[entry("a",[]),entry("a",[])]}))

    def test_valid_profile(self):
        self.assertEqual(validate({"entries": [entry("a", [])], "profiles": {"test": ["a"]}}), [])

    def test_unknown_profile_technology(self):
        self.assertTrue(validate({"entries": [entry("a", [])], "profiles": {"test": ["missing"]}}))

    def test_bad_optional_fields(self):
        bad = entry("a", [])
        bad["validation"] = None
        self.assertTrue(validate({"entries": [bad]}))

    def test_duplicate_dependency(self):
        self.assertTrue(validate({"entries": [entry("a", ["external", "external"])]}))

    def test_bundled_registry(self):
        import json
        p = Path(__file__).resolve().parents[1] / "nextgen-contextual-tech/assets/technology-registry.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(validate(data), [])
        self.assertGreaterEqual(len(data["entries"]), 85)
        self.assertGreaterEqual(len(data["profiles"]), 14)
