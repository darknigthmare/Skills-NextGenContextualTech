import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"nextgen-contextual-tech/scripts"))
from capture_runtime import from_csv, validate_capture, load_json
from evaluate_runtime import evaluate

CONFIG=dict(scene="arena",hardware="fixture",resolution=[1280,720],settings={"quality":"test"},
            build_mode="release",camera_path="route",seed=42,clock="test-clock",measurement_scope="frame-interval")


def capture(key, revision, frames, **kwargs):
    return dict(version=1,capture_id=key,source="fixture-clock",revision=revision,
                origin="runtime",config=json.loads(json.dumps(CONFIG)),warmup_frames=0,
                invalidated_intervals=0,frames=frames) | kwargs


def group(prefix, frames):
    return [capture(prefix+str(i),prefix,frames) for i in range(3)]


def budgets(*gates):
    return {"min_runs":3,"min_frames":3,"gates":list(gates)}


class CaptureTests(unittest.TestCase):
    def test_csv_import_warmup_and_missing_metric(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"frames.csv"
            p.write_text("frame_ms,gpu_ms,draw_calls\n40,30,10\n16,,8\n17,8,7\n")
            data=from_csv(p,CONFIG,capture_id="A",source="fixture",revision="r",origin="synthetic",warmup_frames=1)
            self.assertEqual(len(data["frames"]),2)
            self.assertEqual(data["frames"][0]["frame_ms"],16)
            self.assertIsNone(data["frames"][0]["gpu_ms"])
            self.assertEqual(data["frames"][1]["draw_calls"],7)
            self.assertEqual(data["origin"],"synthetic")

    def test_explicit_profiler_mapping_and_units(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"frames.csv"
            p.write_text("Frame (us),GPU (us),Other\n16000,8000,ignored\n")
            data=from_csv(p,CONFIG,capture_id="A",source="fixture",revision="r",origin="synthetic",
                          column_map={"Frame (us)":"frame_ms","GPU (us)":"gpu_ms"},
                          scales={"frame_ms":.001,"gpu_ms":.001})
            self.assertEqual(data["frames"],[{"frame_ms":16,"gpu_ms":8}])
            self.assertEqual(data["normalization"]["scales"]["gpu_ms"],.001)
            with self.assertRaises(ValueError):
                from_csv(p,CONFIG,capture_id="B",source="fixture",revision="r",origin="synthetic",
                         column_map={"Frame (us)":"frame_ms","GPU (us)":"frame_ms"})

    def test_browser_recorder_output_validates(self):
        import shutil, subprocess
        if not shutil.which("node"):
            self.skipTest("Node unavailable")
        path=Path(__file__).resolve().parents[1]/"nextgen-contextual-tech/assets/runtime/frame-recorder.mjs"
        code=f"""
import {{ FrameRecorder }} from {json.dumps(path.as_uri())};
const recorder=new FrameRecorder({{captureId:"browser-fixture", source:"fixture", revision:"r",
     config:{json.dumps(CONFIG)}, origin:"synthetic", warmupFrames:0}});
recorder.sample(0);
recorder.sample(16,{{gpu_ms:null}});
console.log(JSON.stringify(recorder.finish()));
"""
        result=subprocess.run(["node","--input-type=module","-e",code],check=True,capture_output=True,text=True)
        self.assertEqual(validate_capture(json.loads(result.stdout))["frames"],[{"frame_ms":16,"gpu_ms":None}])

    def test_bad_csv(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"frames.csv"
            for content in ("gpu_ms\n5\n","frame_ms\nNaN\n","frame_ms,draw_calls\n16,1.5\n",
                            "frame_ms\n16,17\n","frame_ms,frame_ms\n16,17\n"):
                p.write_text(content)
                with self.subTest(content=content), self.assertRaises(ValueError):
                    from_csv(p,CONFIG,capture_id="A",source="fixture",revision="r",origin="synthetic")

    def test_invalid_values(self):
        for value in (0,-1,None,True,float("nan"),float("inf"),10**500):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_capture(capture("id","r",[{"frame_ms":value}]))

    def test_config_resolution_and_clock_required(self):
        bad=dict(CONFIG,resolution=[0,720])
        with self.assertRaises(ValueError):
            validate_capture(capture("id","r",[{"frame_ms":16}],config=bad))
        bad=dict(CONFIG); del bad["clock"]
        with self.assertRaises(ValueError):
            validate_capture(capture("id","r",[{"frame_ms":16}],config=bad))

    def test_json_nonfinite_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x.json"; p.write_text('{"value":NaN}')
            with self.assertRaises(ValueError):
                load_json(p)


class GateTests(unittest.TestCase):
    def setUp(self):
        self.before=group("before",[{"frame_ms":20,"gpu_ms":10,"memory_mib":1024}]*3)
        self.after=group("after",[{"frame_ms":15,"gpu_ms":8,"memory_mib":900}]*3)
        self.budgets=budgets({"metric":"frame_ms.p95","max_after":16.67,"max_regression_pct":0},
                             {"metric":"memory_mib.max","max_after":1000})

    def test_pass_repeated_trials(self):
        result=evaluate(self.before,self.after,self.budgets)
        self.assertEqual(result["status"],"pass")
        self.assertEqual(result["gates"][0]["regression_percent"],-25)
        self.assertFalse(result["runtime_verified"])
        self.assertFalse(result["provenance_verified"])

    def test_worst_run_absolute_budget(self):
        self.after[2]["frames"]=[{"frame_ms":25,"gpu_ms":7,"memory_mib":900}]*3
        result=evaluate(self.before,self.after,self.budgets)
        self.assertEqual(result["status"],"fail")
        self.assertEqual(result["gates"][0]["median_after"],15)
        self.assertEqual(result["gates"][0]["worst_after"],25)

    def test_missing_metric_is_not_zero(self):
        self.after[0]["frames"]=[{"frame_ms":15,"gpu_ms":8}]*3
        result=evaluate(self.before,self.after,self.budgets)
        self.assertEqual(result["status"],"insufficient")
        self.assertEqual(result["gates"][1]["missing_metric_samples"][0]["present"],0)

    def test_synthetic_cannot_pass(self):
        self.after[0]["origin"]="synthetic"
        self.assertEqual(evaluate(self.before,self.after,self.budgets)["status"],"insufficient")

    def test_invalidated_capture_cannot_pass(self):
        self.after[0]["invalidated_intervals"]=1
        self.assertEqual(evaluate(self.before,self.after,self.budgets)["status"],"insufficient")

    def test_insufficient_runs_and_samples(self):
        self.assertEqual(evaluate(self.before[:1],self.after[:1],self.budgets)["status"],"insufficient")
        self.after[0]["frames"]=self.after[0]["frames"][:1]
        self.assertEqual(evaluate(self.before,self.after,self.budgets)["status"],"insufficient")

    def test_mismatched_configuration(self):
        self.after[0]["config"]["settings"]["quality"]="low"
        with self.assertRaises(ValueError):
            evaluate(self.before,self.after,self.budgets)

    def test_mismatched_source_revision_and_warmup(self):
        for key,value in (("source","new-clock"),("revision","other"),("warmup_frames",1)):
            original=self.after[0][key]
            self.after[0][key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):
                evaluate(self.before,self.after,self.budgets)
            self.after[0][key]=original

    def test_duplicate_capture_id(self):
        self.after[0]["capture_id"]=self.before[0]["capture_id"]
        with self.assertRaises(ValueError):
            evaluate(self.before,self.after,self.budgets)

    def test_zero_baseline_relative_is_insufficient(self):
        before=group("b",[{"frame_ms":10,"draw_calls":0}]*3)
        after=group("a",[{"frame_ms":10,"draw_calls":0}]*3)
        result=evaluate(before,after,budgets({"metric":"draw_calls.max","max_regression_pct":5}))
        self.assertEqual(result["status"],"insufficient")

    def test_regression_budget_failure(self):
        after=group("after",[{"frame_ms":21}]*3)
        result=evaluate(self.before,after,budgets({"metric":"frame_ms.p95","max_regression_pct":2}))
        self.assertEqual(result["status"],"fail")
