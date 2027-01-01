"""Small synthetic test fixtures exercise both declared origins, never game evidence."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]/"nextgen-contextual-tech/scripts"
sys.path.insert(0, str(SCRIPTS))
from evaluate_sequence import evaluate_sequence, validate_sequence


@unittest.skipUnless(importlib.util.find_spec("PIL"), "Pillow unavailable for sequence checks")
class SequenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.contract = {
            "version":1,"scope":{"scene":"test","method":"replay","target":"fixture","settings":{}},
            "source":"fixture","before_revision":"r1","after_revision":"r2",
            "before":"before.json","after":"after.json","frame_count":4,"step_ms":20,"tolerance_ms":1,
            "gates":{"channel_tolerance":3,"max_new_motion_pct":1,"max_new_flash_pct":1,
                     "max_lost_motion_pct":1,"freeze_intervals":2}}
        for role in ("before","after"):
            data = {"version":1,"scope":self.contract["scope"],"source":"fixture",
                    "revision":self.contract[role+"_revision"],"origin":"runtime",
                    "frames":[{"index":i,"time_ms":i*20,"state":{"camera":i},"file":role+str(i)+".png"}
                              for i in range(4)]}
            (self.root/self.contract[role]).write_text(json.dumps(data))
            self.images(role,[0,0,0,0])

    def images(self, role, values):
        from PIL import Image
        for i,v in enumerate(values):
            Image.new("RGB",(16,16),(v,10,20)).save(self.root/(role+str(i)+".png"))

    def change(self, role, action):
        file = self.root/self.contract[role]
        data = json.loads(file.read_text())
        action(data)
        file.write_text(json.dumps(data))

    def result(self):
        return evaluate_sequence(self.contract, self.root)

    def test_equal_animation_and_small_noise(self):
        self.images("before",[10,90,10,90])
        self.images("after",[12,88,10,89])
        result = self.result()
        self.assertEqual(result["status"],"pass")
        self.assertEqual(result["matched_frames"],4)
        self.assertFalse(result["runtime_verified"])
        self.assertFalse(result["manual_review_complete"])
        self.assertFalse(result["provenance_verified"])

    def test_persistent_step_and_flash_are_distinct(self):
        self.images("after",[0,0,40,40])
        self.assertEqual(self.result()["flags"],[{"kind":"jump_candidate","from":1,"to":2}])
        self.images("after",[0,0,40,0])
        result = self.result()
        self.assertEqual(result["status"],"fail")
        self.assertIn({"kind":"flicker_candidate","from":1,"to":3},result["flags"])
        self.assertEqual(result["intervals"][2]["new_flash_pct"],100)

    def test_local_flash_without_excess_framed_as_jump(self):
        from PIL import Image
        self.contract["gates"]["max_new_motion_pct"] = 20
        image = Image.new("RGB",(16,16),(0,10,20))
        image.paste((50,10,20),(0,0,4,4))
        image.save(self.root/"after1.png")
        result = self.result()
        self.assertEqual(result["flags"],[{"kind":"flicker_candidate","from":0,"to":2}])
        self.assertEqual(result["intervals"][1]["new_flash_pct"],6.25)

    def test_persistent_missing_motion(self):
        self.images("before",[0,40,80,120])
        self.assertEqual(self.result()["flags"],[{"kind":"freeze_candidate","from":0,"to":3}])
        self.images("after",[0,40,40,120])
        self.assertEqual(self.result()["status"],"pass")

    def test_incomplete_sequence_prevents_pass(self):
        self.change("before",lambda d:d["frames"].pop())
        self.assertEqual(self.result()["status"],"insufficient")

    def test_missing_frame_file_when_other_flags_exist(self):
        self.images("after",[0,40,40,40])
        (self.root/"after3.png").unlink()
        self.assertEqual(self.result()["status"],"insufficient")

    def test_wrong_state_index_and_time(self):
        for patch in ({"state":{"camera":"different"}},{"index":0},{"time_ms":18},{"time_ms":0}):
            with self.subTest(patch=patch):
                self.change("after",lambda d:d["frames"][1].update(index=1,time_ms=20,state={"camera":1}))
                self.change("after",lambda d:d["frames"][1].update(patch))
                self.assertEqual(self.result()["status"],"insufficient")

    def test_relative_timing_disagreement(self):
        self.change("before",lambda d:d["frames"][1].update(time_ms=19))
        self.change("after",lambda d:d["frames"][1].update(time_ms=21))
        self.assertEqual(self.result()["status"],"insufficient")

    def test_invalid_source_origin_revision(self):
        for patch in ({"origin":"synthetic"},{"origin":"unknown"},{"origin":"static"},
                      {"source":"wrong"},{"revision":"r1"}):
            with self.subTest(patch=patch):
                self.change("after",lambda d:d.update(origin="runtime",source="fixture",revision="r2"))
                self.change("after",lambda d:d.update(patch))
                self.assertEqual(self.result()["status"],"insufficient")

    def test_mismatch_and_reused_file(self):
        from PIL import Image
        Image.new("RGB",(16,17)).save(self.root/"after2.png")
        self.assertEqual(self.result()["status"],"insufficient")
        self.change("after",lambda d:d["frames"][2].update(file="before0.png"))
        self.assertEqual(self.result()["status"],"insufficient")

    def test_ambiguous_intervals_and_gates(self):
        for patch in ({"step_ms":0},{"tolerance_ms":10},{"frame_count":2},
                      {"gates":dict(self.contract["gates"],freeze_intervals=4)}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate_sequence(dict(self.contract,**patch))

    def test_cli_insufficient_for_synthetic(self):
        self.change("after",lambda d:d.update(origin="synthetic"))
        path = self.root/"sequence.json"
        path.write_text(json.dumps(self.contract))
        proc = subprocess.run([sys.executable,str(SCRIPTS/"evaluate_sequence.py"),str(path)],
                              text=True,capture_output=True)
        self.assertEqual(proc.returncode,2)
        self.assertEqual(json.loads(proc.stdout)["status"],"insufficient")


if __name__ == "__main__":
    unittest.main()
