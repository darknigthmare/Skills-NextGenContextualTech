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

    def test_expanded_catalogue_contract(self):
        import json
        from urllib.parse import urlparse
        from audit_technologies import EXTENDED_ALIASES
        from recommend import recommend
        p = Path(__file__).resolve().parents[1] / "nextgen-contextual-tech/assets/technology-registry.json"
        registry = json.loads(p.read_text(encoding="utf-8"))
        entries = {item["id"]: item for item in registry["entries"]}
        self.assertGreaterEqual(registry["version"], 3)
        self.assertGreater(len(entries), 200)
        self.assertGreaterEqual(len(EXTENDED_ALIASES), 120)
        profiled = {key for profile in registry["profiles"].values() for key in profile}
        for key in entries:
            with self.subTest(key=key):
                row = entries[key]
                self.assertIn(key, profiled)
                self.assertTrue(row["prerequisites"])
                self.assertTrue(row["alternatives"])
                self.assertTrue(row["use_when"].strip())
                self.assertTrue(row["validation"].strip())
                url = urlparse(row["source"])
                self.assertEqual(url.scheme, "https")
                self.assertTrue(url.netloc)
        blocked = {r["technology"]: r for r in recommend(registry, [], [], ["probe-placement"], ["open-world"])}
        self.assertEqual(blocked["probe-classification"]["status"], "blocked")
        self.assertIn("ddgi", blocked["probe-classification"]["internal_dependency_order"])
        self.assertIn("probe-placement", blocked["probe-classification"]["blocked_prerequisites"])
        self.assertNotIn("probe-classification", {r["technology"] for r in recommend(registry, [], [], [], ["fighting-2d"])})

    def test_profile_domains_cover_requested_scenarios(self):
        import json
        p = Path(__file__).resolve().parents[1] / "nextgen-contextual-tech/assets/technology-registry.json"
        profiles = json.loads(p.read_text(encoding="utf-8"))["profiles"]
        for profile, key in (("web", "wasm-simd"), ("open-world", "volumetric-clouds"),
                             ("fps-tps", "restir-direct"), ("fighting-2d", "skeletal-deformation-2d"),
                             ("racing", "gerstner-waves"), ("multiplayer", "network-jitter-buffer"),
                             ("city-builder-rts", "influence-maps"), ("vr-xr", "xr-hand-tracking")):
            self.assertIn(key, profiles[profile])
