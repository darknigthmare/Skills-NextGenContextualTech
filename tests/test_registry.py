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
