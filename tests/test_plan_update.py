import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"nextgen-contextual-tech/scripts"))
from plan_update import plan

class UpdateTests(unittest.TestCase):
    def test_three_way(self):
        old={"replace":"a","delete":"a","local":"a","conflict":"a"}
        installed={"replace":"a","delete":"a","local":"b","conflict":"b","custom":"x"}
        new={"replace":"c","local":"a","conflict":"c","new":"z"}
        result=plan(old,installed,new)
        self.assertEqual({r["path"]:r["status"] for r in result["files"]},{"replace":"replace","delete":"delete","local":"preserve_local","conflict":"conflict","custom":"preserve_local","new":"add"})
        self.assertEqual(result["conflicts"],1)
        self.assertFalse(result["writes_performed"])
