import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"nextgen-contextual-tech/scripts"))
from evaluate_quality import evaluate_quality, validate_contract

SCOPE = {"scene":"fixture-town", "target":"fixture-device", "settings":{"quality":"high"},
         "method":"fixture: compare authored counts and matched captured views"}
STATE = {"camera":"checkpoint-a", "seed":42, "frame":120}


class QualityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.contract = {
            "version":1,"scope":SCOPE,"source":"fixture","expected_origin":"runtime",
            "before_revision":"base","after_revision":"candidate","before":"before.json","after":"after.json",
            "metrics":{"traversal":{"unit":"m","min_after":100,"max_decrease_pct":0},
                       "props":{"unit":"count","max_decrease_pct":0}},
            "preserve_sets":["missions","enemy_archetypes"],"views":{},
            "manual_checks":["inspect gameplay and fidelity"]}
        for role, revision in (("before","base"),("after","candidate")):
            snapshot = {"version":1,"revision":revision,"scope":SCOPE,"source":"fixture","origin":"runtime",
                        "metrics":{"traversal":{"unit":"m","value":100},"props":{"unit":"count","value":20}},
                        "sets":{"missions":["m1","m2"],"enemy_archetypes":["a","b"]},"views":{}}
            (self.root/(role+".json")).write_text(json.dumps(snapshot))

    def alter(self, role, transform):
        path = self.root/(role+".json")
        data = json.loads(path.read_text())
        transform(data)
        path.write_text(json.dumps(data))

    def evaluate(self):
        return evaluate_quality(self.contract,self.root)

    def test_numeric_pass_not_certification(self):
        result = self.evaluate()
        self.assertEqual(result["status"],"pass")
        self.assertFalse(result["manual_review_complete"])
        self.assertFalse(result["runtime_verified"])
        self.assertFalse(result["provenance_verified"])

    def test_shrinking_level_and_replacing_archetype_fail(self):
        self.alter("after", lambda d: d["metrics"]["traversal"].update(value=90))
        self.alter("after", lambda d: d["sets"].update(enemy_archetypes=["a","c"]))
        result = self.evaluate()
        self.assertEqual(result["status"],"fail")
        self.assertEqual(result["metrics"]["traversal"]["status"],"fail")
        self.assertEqual(result["sets"]["enemy_archetypes"]["removed_examples"],["b"])

    def test_missing_or_unknown_metric_and_units(self):
        self.alter("after",lambda d:d["metrics"]["props"].update(value=None))
        self.assertEqual(self.evaluate()["status"],"insufficient")
        self.alter("after",lambda d:d["metrics"]["props"].update(value=20,unit="meters"))
        self.assertEqual(self.evaluate()["status"],"insufficient")

    def test_zero_relative_baseline_insufficient(self):
        self.alter("before",lambda d:d["metrics"]["props"].update(value=0))
        self.assertEqual(self.evaluate()["status"],"insufficient")

    def test_empty_baseline_set_insufficient(self):
        self.alter("before",lambda d:d["sets"].update(missions=[]))
        self.assertEqual(self.evaluate()["status"],"insufficient")

    def test_bad_origin_scope_source_revision(self):
        for patch in ({"origin":"synthetic"},{"origin":"unknown"},{"revision":"wrong"},
                      {"source":"wrong"},{"scope":dict(SCOPE,scene="other")}):
            with self.subTest(patch=patch):
                self.alter("after",lambda d:d.update(origin="runtime",revision="candidate",source="fixture",scope=SCOPE))
                self.alter("after",lambda d:d.update(patch))
                result=self.evaluate()
                self.assertEqual(result["status"],"insufficient")
                self.assertTrue(result["coverage_issues"])

    def test_missing_snapshot_and_symlink(self):
        after=self.root/"after.json"
        after.unlink()
        self.assertEqual(self.evaluate()["status"],"insufficient")
        after.symlink_to(self.root/"before.json")
        self.assertEqual(self.evaluate()["status"],"insufficient")
        after.unlink()
        after.hardlink_to(self.root/"before.json")
        self.assertEqual(self.evaluate()["status"],"insufficient")

    def test_invalid_contract(self):
        for mutate in (
            lambda c:c.update(after_revision="base"),
            lambda c:c.update(metrics={},preserve_sets=[]),
            lambda c:c.update(manual_checks=[]),
            lambda c:c["metrics"]["props"].update(max_decrease_pct=110),
            lambda c:c["metrics"]["props"].update(max_after=float("nan")),
            lambda c:c["metrics"]["props"].update(min_after=50,max_after=40),
            lambda c:c.update(preserve_sets=["missions","missions"])):
            with self.subTest(mutate=mutate):
                contract=copy.deepcopy(self.contract)
                mutate(contract)
                with self.assertRaises(ValueError):
                    validate_contract(contract)

    def test_path_escape_rejected(self):
        self.contract["after"]="../after.json"
        self.assertEqual(self.evaluate()["status"],"insufficient")

    def test_static_inventory_can_compare_but_not_certify_runtime(self):
        self.contract["expected_origin"]="static"
        for role in ("before","after"):
            self.alter(role,lambda d:d.update(origin="static"))
        self.assertEqual(self.evaluate()["status"],"pass")
        self.assertFalse(self.evaluate()["runtime_verified"])

    def test_cli_writes_report_and_fails_removed_content(self):
        self.alter("after",lambda d:d["sets"].update(missions=[]))
        p=self.root/"contract.json";p.write_text(json.dumps(self.contract))
        result=subprocess.run([sys.executable,str(ROOT/"nextgen-contextual-tech/scripts/evaluate_quality.py"),str(p)],
                              capture_output=True,text=True)
        self.assertEqual(result.returncode,1,result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"],"fail")


@unittest.skipUnless(importlib.util.find_spec("PIL"),"Pillow unavailable; PNG comparison not run")
class VisualTests(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name)
        self.contract={"version":1,"scope":SCOPE,"source":"fixture","expected_origin":"runtime",
                       "before_revision":"base","after_revision":"candidate","before":"before.json","after":"after.json",
                       "metrics":{},"preserve_sets":[],"views":{"checkpoint":{
                           "state":STATE,"channel_tolerance":5,"max_changed_pct":2,
                           "max_tile_changed_pct":10,"max_mean_delta":3}},
                       "manual_checks":["visually inspect matched captures"]}
        for role,revision in (("before","base"),("after","candidate")):
            data={"version":1,"revision":revision,"scope":SCOPE,"source":"fixture","origin":"runtime",
                  "metrics":{},"sets":{},"views":{"checkpoint":{"state":STATE,"file":role+".png"}}}
            (self.root/(role+".json")).write_text(json.dumps(data))
            Image.new("RGB",(64,64),(10,20,30)).save(self.root/(role+".png"))

    def result(self):
        return evaluate_quality(self.contract,self.root)

    def test_identical_and_small_noise(self):
        from PIL import Image
        self.assertEqual(self.result()["status"],"pass")
        Image.new("RGB",(64,64),(11,21,31)).save(self.root/"after.png")
        result=self.result()
        self.assertEqual(result["status"],"pass")
        self.assertEqual(result["views"]["checkpoint"]["mean_channel_delta"],1)

    def test_local_loss_detected_even_if_global_gate_passes(self):
        from PIL import Image
        path=self.root/"after.png"
        with Image.open(path) as image:
            image.paste((255,255,255),(0,0,8,8))
            image.save(path)
        view=self.result()["views"]["checkpoint"]
        self.assertEqual(view["status"],"fail")
        self.assertEqual(view["checks"]["max_changed_pct"],"pass")
        self.assertEqual(view["checks"]["max_tile_changed_pct"],"fail")
        self.assertEqual(view["worst_tile"]["bounds_px"],[0,0,8,8])
        self.assertEqual(view["worst_tile"]["changed_pct"],100)

    def test_wrong_resolution_transparency_non_rgb(self):
        from PIL import Image
        for mode,size,color in (("RGB",(32,32),(10,20,30)),("RGBA",(64,64),(10,20,30,0)),("L",(64,64),10),("I;16",(64,64),10)):
            with self.subTest(mode=mode,size=size):
                Image.new(mode,size,color).save(self.root/"after.png")
                self.assertEqual(self.result()["status"],"insufficient")

    def test_bad_view_state_and_reused_file(self):
        p=self.root/"after.json";d=json.loads(p.read_text())
        d["views"]["checkpoint"]["state"]={"camera":"wrong"}
        p.write_text(json.dumps(d))
        self.assertEqual(self.result()["status"],"insufficient")
        d["views"]["checkpoint"].update(state=STATE,file="before.png")
        p.write_text(json.dumps(d))
        self.assertEqual(self.result()["status"],"insufficient")

    def test_static_cannot_submit_visual_runtime_gate(self):
        self.contract["expected_origin"]="static"
        with self.assertRaises(ValueError):
            validate_contract(self.contract)

    def test_truncated_png(self):
        (self.root/"after.png").write_bytes(b"not an image")
        self.assertEqual(self.result()["status"],"insufficient")

    def test_different_color_encoding_rejected(self):
        from PIL import Image, PngImagePlugin
        info=PngImagePlugin.PngInfo()
        info.add(b"gAMA",(100000).to_bytes(4,"big"))
        Image.new("RGB",(64,64),(10,20,30)).save(self.root/"after.png",pnginfo=info)
        self.assertEqual(self.result()["status"],"insufficient")


if __name__ == "__main__":
    unittest.main()
