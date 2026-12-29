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
