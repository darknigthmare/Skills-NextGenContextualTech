import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nextgen-contextual-tech/scripts"))
from evaluate_matrix import evaluate_matrix, validate_matrix

CONFIG = dict(scene="traversal", hardware="fixture", resolution=[1280,720],
              settings={"quality":"low"}, build_mode="test", camera_path="route",
              seed=42, clock="fixture-clock", measurement_scope="frame-interval")


class MatrixTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.matrix = {"version":1,"before_revision":"base","after_revision":"candidate","cases":[]}
        for scene in ("traversal", "crowd"):
            c = dict(copy.deepcopy(CONFIG), scene=scene)
            case = {"id":scene,"config":c,"source":"fixture",
                    "budgets":{"min_runs":3,"min_frames":120,"gates":[
                        {"metric":"frame_ms.p95","max_after":20},
                        {"metric":"frame_ms.p99","max_after":24}]},
                    "checks":["inspect gameplay"],"before":[],"after":[]}
            for role, revision in (("before","base"),("after","candidate")):
                for i in range(3):
                    name = f"{scene}-{role}-{i}.json"
                    case[role].append(name)
                    data = dict(version=1,capture_id=name,source="fixture",revision=revision,
                                origin="runtime",config=c,warmup_frames=0,invalidated_intervals=0,
                                frames=[{"frame_ms":16}]*120)
                    (self.root/name).write_text(json.dumps(data))
            self.matrix["cases"].append(case)

    def alter(self, name, **updates):
        path = self.root/name
        data = json.loads(path.read_text())
        data.update(updates)
        path.write_text(json.dumps(data))

    def test_all_cases_numerical_pass_only(self):
        report = evaluate_matrix(self.matrix, self.root)
        self.assertEqual(report["status"],"pass")
        self.assertEqual(report["coverage"],{"pass":2,"fail":0,"insufficient":0})
        self.assertFalse(report["runtime_verified"])
        self.assertFalse(report["manual_review_complete"])

    def test_missing_case_cannot_pass(self):
        self.matrix["cases"][1]["after"]=[]
        report = evaluate_matrix(self.matrix, self.root)
        self.assertEqual(report["status"],"insufficient")
        self.assertEqual(report["coverage"]["insufficient"],1)

    def test_bad_case_not_averaged_away(self):
        self.alter("crowd-after-1.json",frames=[{"frame_ms":40}]*120)
        result = evaluate_matrix(self.matrix,self.root)
        self.assertEqual(result["status"],"fail")
        self.assertEqual(result["coverage"]["fail"],1)

    def test_synthetic_unknown_interrupted_insufficient(self):
        for updates in ({"origin":"synthetic"},{"origin":"unknown"},{"invalidated_intervals":1}):
            with self.subTest(updates=updates):
                self.alter("crowd-after-1.json",origin="runtime",invalidated_intervals=0)
                self.alter("crowd-after-1.json",**updates)
                self.assertEqual(evaluate_matrix(self.matrix,self.root)["status"],"insufficient")

    def test_expected_config_source_revision(self):
        for updates in ({"config":dict(CONFIG, scene="wrong")},{"source":"other"},{"revision":"wrong"}):
            with self.subTest(updates=updates):
                self.alter("traversal-after-0.json",config=CONFIG,source="fixture",revision="candidate")
                self.alter("traversal-after-0.json",**updates)
                self.assertEqual(evaluate_matrix(self.matrix,self.root)["status"],"insufficient")

    def test_capture_path_duplicate_and_escape(self):
        for name in ("../escape.json","/tmp/escape.json",r"C:\capture.json","x/../../a.json","traversal-before-0.json"):
            with self.subTest(name=name):
                matrix=copy.deepcopy(self.matrix)
                matrix["cases"][1]["before"][0]=name
                with self.assertRaises(ValueError):
                    validate_matrix(matrix)

    def test_duplicate_capture_id_and_missing_paths(self):
        self.alter("crowd-after-0.json",capture_id="traversal-before-0.json")
        self.assertEqual(evaluate_matrix(self.matrix,self.root)["status"],"insufficient")
        (self.root/"crowd-after-0.json").unlink()
        self.assertEqual(evaluate_matrix(self.matrix,self.root)["status"],"insufficient")

    def test_symlink_and_hardlink_rejected(self):
        p=self.root/"crowd-after-0.json"
        p.unlink()
        p.symlink_to(self.root/"traversal-after-0.json")
        self.assertEqual(evaluate_matrix(self.matrix,self.root)["status"],"insufficient")
        p.unlink()
        p.hardlink_to(self.root/"traversal-after-0.json")
        self.assertEqual(evaluate_matrix(self.matrix,self.root)["status"],"insufficient")

    def test_budget_and_case_requirements(self):
        for mutate in (
            lambda m: m["cases"][0]["budgets"].update(min_runs=1),
            lambda m: m["cases"][0]["budgets"].update(min_frames=1),
            lambda m: m["cases"][0]["budgets"]["gates"].pop(),
            lambda m: m["cases"][0].update(checks=[]),
            lambda m: m["cases"][1].update(config=m["cases"][0]["config"]),
            lambda m: m.update(after_revision="base"),
        ):
            with self.subTest(mutate=mutate):
                matrix=copy.deepcopy(self.matrix); mutate(matrix)
                with self.assertRaises(ValueError):
                    validate_matrix(matrix)

    def test_cli_insufficient_exit(self):
        self.matrix["cases"][0]["after"]=[]
        path=self.root/"matrix.json"
        path.write_text(json.dumps(self.matrix))
        script=Path(__file__).resolve().parents[1]/"nextgen-contextual-tech/scripts/evaluate_matrix.py"
        proc=subprocess.run([sys.executable,str(script),str(path)],capture_output=True,text=True)
        self.assertEqual(proc.returncode,2,proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["status"],"insufficient")


if __name__ == "__main__":
    unittest.main()
