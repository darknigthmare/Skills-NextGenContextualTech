import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"nextgen-contextual-tech/scripts"))
from recommend import recommend

class RecommendationTests(unittest.TestCase):
    def setUp(self):
        self.registry = {"entries":[{"id":"gpu","domain":"rendering","prerequisites":["compute"],"alternatives":["cpu"]}]}
    def test_unknown(self):
        self.assertEqual(recommend(self.registry,set(),set(),set())[0]["status"],"investigate")
    def test_candidate(self):
        result = recommend(self.registry,set(),{"compute"},set())[0]
        self.assertEqual(result["status"],"candidate")
        self.assertFalse(result["runtime_verified"])
    def test_blocked(self):
        self.assertEqual(recommend(self.registry,set(),set(),{"compute"})[0]["status"],"blocked")
    def test_domain_filter(self):
        self.assertEqual(recommend(self.registry,{"audio"},set(),set()),[])


class ContextTests(unittest.TestCase):
    def setUp(self):
        def row(key, deps, domain="rendering"):
            return dict(id=key, domain=domain, prerequisites=deps, alternatives=[])
        self.registry = {
            "entries": [row("scene", ["io"], "world"), row("predict", ["scene", "route"], "world"),
                        row("planet", ["predict", "precision"], "world"), row("sprites", ["atlas"], "2d")],
            "profiles": {"open-world": ["planet"], "2d": ["sprites"]},
        }

    def get(self, caps=(), blocked=(), profiles=(), domains=()):
        return {r["technology"]: r for r in recommend(self.registry, domains, caps, blocked, profiles)}

    def test_transitive_unknown(self):
        result = self.get(["predict", "scene", "route", "precision"])
        self.assertEqual(result["planet"]["unknown_prerequisites"], ["io"])
        self.assertEqual(result["planet"]["internal_dependency_order"], ["scene", "predict"])
        self.assertEqual(result["planet"]["status"], "investigate")

    def test_transitive_block(self):
        result = self.get(["predict", "scene", "route", "precision"], ["io"])
        self.assertEqual(result["planet"]["status"], "blocked")
        self.assertEqual(result["planet"]["blocked_prerequisites"], ["io"])

    def test_explicit_block(self):
        result = self.get(["atlas"], ["sprites"])
        self.assertTrue(result["sprites"]["explicitly_blocked"])
        self.assertEqual(result["sprites"]["status"], "blocked")

    def test_profile_includes_dependencies_and_filters_other_domains(self):
        result = self.get(profiles=["open-world"])
        self.assertEqual(set(result), {"planet", "predict", "scene"})
        self.assertEqual(result["scene"]["profiles"], ["open-world"])

    def test_combined_profiles(self):
        self.assertEqual(set(self.get(profiles=["open-world", "2d"])), {"planet", "predict", "scene", "sprites"})

    def test_domains_refine_profile(self):
        self.assertEqual(set(self.get(profiles=["open-world", "2d"], domains=["2d"])), {"sprites"})

    def test_conflicting_declarations(self):
        with self.assertRaises(ValueError):
            self.get(["io"], ["io"])

    def test_full_dependencies_candidate_not_verified(self):
        result = self.get(["predict", "scene", "route", "precision", "io"])
        self.assertEqual(result["planet"]["status"], "candidate")
        self.assertFalse(result["planet"]["runtime_verified"])

    def test_unknown_profile(self):
        with self.assertRaises(ValueError):
            self.get(profiles=["unknown"])

    def test_real_profiles_and_block_propagation(self):
        import json
        root = Path(__file__).resolve().parents[1] / "nextgen-contextual-tech"
        data = json.loads((root / "assets/technology-registry.json").read_text())
        for profile in data["profiles"]:
            rows = recommend(data, [], [], [], [profile])
            self.assertTrue(rows, profile)
            self.assertTrue(all(not row["runtime_verified"] for row in rows))
        rows = recommend(data, [], [], ["asset-lifetime"], ["open-world", "web"])
        by_id = {row["technology"]: row for row in rows}
        self.assertEqual(by_id["predictive-streaming"]["status"], "blocked")
        self.assertIn("asset-lifetime", by_id["predictive-streaming"]["blocked_prerequisites"])
