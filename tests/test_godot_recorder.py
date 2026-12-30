"""Actual Godot headless smoke test; intentionally synthetic evidence."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"nextgen-contextual-tech/scripts"))
from capture_runtime import from_csv


class GodotRecorderTests(unittest.TestCase):
    def test_native_engine_smoke(self):
        godot = shutil.which("godot4") or shutil.which("godot")
        if not godot:
            self.skipTest("Godot executable not installed; native test not run")
        version = subprocess.run([godot,"--version"],capture_output=True,text=True,check=True,timeout=10)
        if not version.stdout.startswith("4."):
            self.skipTest("Godot 4.x required")
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            shutil.copyfile(ROOT/"tests/godot/project.godot",root/"project.godot")
            shutil.copyfile(ROOT/"tests/godot/smoke.gd",root/"smoke.gd")
            shutil.copyfile(ROOT/"nextgen-contextual-tech/assets/runtime/godot/frame_interval_recorder.gd",
                            root/"frame_interval_recorder.gd")
            proc=subprocess.run([godot,"--headless","--path",str(root),"--script","smoke.gd"],
                                capture_output=True,text=True,timeout=30)
            self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
            csv=proc.stdout.split("CAPTURE_CSV_BEGIN\n",1)[1].split("CAPTURE_CSV_END",1)[0]
            path=root/"capture.csv"; path.write_text(csv)
            config=dict(scene="headless-smoke",hardware="test-runner",resolution=[1,1],
                        settings={},build_mode="test",camera_path="none",seed=0,
                        clock="godot-ticks-usec",measurement_scope="process-callback-interval")
            data=from_csv(path,config,capture_id="smoke",source="godot-smoke",
                          revision="test",origin="synthetic")
            self.assertEqual(len(data["frames"]),5)
            self.assertTrue(all(f["frame_ms"]>0 for f in data["frames"]))
            self.assertEqual(data["origin"],"synthetic")


if __name__ == "__main__":
    unittest.main()
