"""Regressions found by running the skill on a small Canvas 2D game."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT/"nextgen-contextual-tech"
sys.path.insert(0, str(SKILL/"scripts"))
from capture_runtime import validate_capture, validate_config
from context_routes import infer
from report import brief, report

README = ("# Lucioles\nJeu 2D pixel-art contemplatif. Cibles : navigateurs et téléphones d'entrée de gamme.\n"
          "Problème connu : ça rame dès 1500 lucioles.\n")
CODE = "// Le joueur attire des lucioles.\nexport function render(ctx,w){ctx.shadowBlur=12;ctx.fillRect(0,0,2,2)}\n"
PAGE = "<canvas id=c></canvas><script>requestAnimationFrame(loop)</script>"


class SmallGame(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.write("README.md", README)
        self.write("game.js", CODE)
        self.write("index.html", PAGE)

    def write(self, name, text):
        (self.root/name).write_text(text, encoding="utf-8")

    def profiles(self, text):
        self.write("README.md", text)
        return infer(self.root)["profiles"]

    def test_profiles_match_the_readme(self):
        result = infer(self.root)
        self.assertEqual(set(result["profiles"]), {"web", "mobile", "2d-world"})
        self.assertNotIn("multiplayer", {h["profile"] for h in result["hints"]})

    def test_multiplayer_still_needs_real_cues(self):
        self.assertNotIn("multiplayer", self.profiles("Le joueur gagne. The player wins."))
        self.assertIn("multiplayer", self.profiles("Authoritative simulation for 8 players"))
        self.assertIn("multiplayer", self.profiles("Serveur de jeu et matchmaking"))

    def test_phone_number_is_not_a_mobile_target(self):
        self.assertNotIn("mobile", self.profiles("Formulaire : nom, téléphone, adresse"))

    def test_fundamentals_come_first_and_meshes_leave(self):
        for focus in (None, "cpu"):
            with self.subTest(focus=focus):
                queue = [r["technology"] for r in brief(report(self.root), 8, focus)["recommendations"]]
                self.assertTrue({"fixed-timestep", "spatial-partitioning", "prerendered-effect-sprites"} <= set(queue), queue)
        data = report(self.root)
        names = {r["technology"] for r in data["recommendations"]}
        self.assertFalse(names & {"mesh-compression", "vertex-remapping", "backface-culling", "shadow-atlas", "material-sheen"})
        self.assertIn("mesh-compression", data["context"]["excluded_3d"])

    def test_3d_evidence_keeps_mesh_candidates(self):
        self.write("main.js", "import * as THREE from 'three'")
        names = {r["technology"] for r in report(self.root)["recommendations"]}
        self.assertIn("mesh-compression", names)
        self.assertEqual(report(self.root)["context"]["excluded_3d"], [])

    def test_explicit_3d_profile_keeps_mesh_candidates(self):
        names = {r["technology"] for r in report(self.root, profiles=["2d-world", "open-world"])["recommendations"]}
        self.assertIn("frustum-culling", names)

    def test_missing_configuration_lists_every_key(self):
        with self.assertRaisesRegex(ValueError, "hardware.*build_mode.*seed"):
            validate_config({"scene": "x"})


GAME = """<canvas id=c width=32 height=18></canvas><script>
const x=c.getContext('2d');let px=0,last=null,acc=0;
function loop(t){ STEP
 x.clearRect(0,0,32,18);x.fillRect(Math.round(px)%32,4,2,2);requestAnimationFrame(loop)}
requestAnimationFrame(loop)</script>"""
PER_FRAME = "px+=.1;"
FIXED = "if(last===null)last=t;acc+=Math.min(t-last,250);last=t;while(acc>=1000/60-1){acc-=1000/60;px+=.1}"


def browser():
    node = shutil.which("node")
    if not node:
        return False
    test = "const{chromium}=require('playwright');chromium.launch().then(b=>b.close()).catch(()=>process.exit(1))"
    return subprocess.run([node, "-e", test], capture_output=True).returncode == 0


@unittest.skipUnless(browser(), "Node with Playwright and Chromium is required")
class WebBench(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name, step in (("old", PER_FRAME), ("new", FIXED)):
            (self.root/name).mkdir()
            (self.root/name/"index.html").write_text(GAME.replace("STEP", step))

    def run_tool(self, *args):
        return subprocess.run(["node", str(SKILL/"scripts/bench_web.mjs"), *map(str, args)],
                              capture_output=True, text=True, cwd=self.root)

    def test_cadence_detects_speed_tied_to_the_display(self):
        old = self.run_tool("cadence", "old", "--seconds", 3)
        self.assertEqual(old.returncode, 1, old.stdout+old.stderr)
        new = self.run_tool("cadence", "new", "--seconds", 3)
        self.assertEqual(new.returncode, 0, new.stdout+new.stderr)

    def test_compare_measures_drift_between_versions(self):
        self.assertEqual(self.run_tool("compare", "new", "new").returncode, 0)
        shutil.copytree(self.root/"new", self.root/"bad")
        page = self.root/"bad/index.html"
        page.write_text(page.read_text().replace("fillRect(", "fillRect(3+"))
        result = self.run_tool("compare", "new", "bad")
        self.assertEqual(result.returncode, 1)
        self.assertGreater(json.loads(result.stdout)["changed_pixels"], 0)

    def test_captures_feed_the_evaluator(self):
        for tag in ("old", "new"):
            result = self.run_tool("capture", tag, "--tag", tag, "--out", "out", "--frames", 20, "--warmup", 5, "--runs", 2)
            self.assertEqual(result.returncode, 0, result.stderr)
        files = {tag: sorted((self.root/"out").glob(tag+"-*.json")) for tag in ("old", "new")}
        for path in files["old"]+files["new"]:
            validate_capture(json.loads(path.read_text()))
        (self.root/"budgets.json").write_text(json.dumps(
            {"min_runs": 2, "min_frames": 20, "gates": [{"metric": "cpu_ms.p95", "max_after": 1000}]}))
        out = subprocess.run([sys.executable, "-B", str(SKILL/"scripts/evaluate_runtime.py"), "--before", *map(str, files["old"]),
                              "--after", *map(str, files["new"]), "--budgets", str(self.root/"budgets.json")],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stdout+out.stderr)

    def test_pointer_follows_the_canvas(self):
        page = ("<style>body{margin:MARGIN}</style><canvas id=c width=100 height=100></canvas><script>let p=0;"
                "const x=c.getContext('2d');c.onpointermove=e=>p=Math.round(e.offsetX);"
                "(function f(){x.clearRect(0,0,100,100);x.fillRect(p,0,2,2);requestAnimationFrame(f)})()</script>")
        for name, margin in (("m0", "0"), ("m40", "40px")):
            (self.root/name).mkdir()
            (self.root/name/"index.html").write_text(page.replace("MARGIN", margin))
        self.assertEqual(self.run_tool("compare", "m0", "m40", "--pointer", "50%,50%").returncode, 0)
        self.assertEqual(self.run_tool("compare", "m0", "m40", "--pointer", "60,60").returncode, 1)
        self.assertEqual(self.run_tool("compare", "m0", "m40", "--pointer", "50%,60").returncode, 2)

    def test_stray_mouse_event_is_ignored(self):
        page = ("<canvas id=c width=100 height=100></canvas><script>let p=50;const x=c.getContext('2d');"
                "addEventListener('pointermove',e=>p=e.clientX);STRAY"
                "(function f(){x.clearRect(0,0,100,100);x.fillRect(p,0,2,2);requestAnimationFrame(f)})()</script>")
        stray = "setTimeout(()=>c.dispatchEvent(new PointerEvent('pointermove',{clientX:0,bubbles:true})),20);"
        pages = {"calm": page.replace("STRAY", ""), "stray": page.replace("STRAY", stray),
                 "deaf": page.replace("STRAY", "").replace("p=e.clientX", "0")}
        for name, html in pages.items():
            (self.root/name).mkdir()
            (self.root/name/"index.html").write_text(html)
        # The deaf page ignores the mouse: it shows where the player must stay.
        for name in ("calm", "stray"):
            result = self.run_tool("compare", "deaf", name)
            self.assertEqual(result.returncode, 0, name+result.stdout+result.stderr)
        self.assertEqual(self.run_tool("compare", "deaf", "calm", "--pointer", "30,30").returncode, 1)

    def test_offset_compares_equal_step_counts(self):
        page = ("<canvas id=c width=100 height=9></canvas><script>let p=START;const x=c.getContext('2d');"
                "(function f(){p++;x.clearRect(0,0,100,9);x.fillRect(p,0,2,2);requestAnimationFrame(f)})()</script>")
        for name, start in (("ahead", "2"), ("behind", "0")):
            (self.root/name).mkdir()
            (self.root/name/"index.html").write_text(page.replace("START", start))
        run = lambda *o: self.run_tool("compare", "ahead", "behind", "--seconds", "0.5", *o).returncode
        self.assertEqual((run(), run("--offset", "2"), run("--offset", "1.5")), (1, 0, 2))

    def test_raster_option_is_recorded_and_needs_a_2d_canvas(self):
        options = ("--tag", "r", "--runs", "1", "--frames", "5", "--warmup", "1", "--raster", "yes")
        self.assertEqual(self.run_tool("capture", "new", "--out", "cap", *options).returncode, 0)
        data = json.loads((self.root/"cap/r-x1-raster-01.json").read_text())
        self.assertEqual(data["config"]["settings"]["forced_raster"], "yes")
        (self.root/"gl").mkdir()
        (self.root/"gl/index.html").write_text("<canvas id=c></canvas><script>c.getContext('bitmaprenderer');"
                                               "(function f(){requestAnimationFrame(f)})()</script>")
        self.assertEqual(self.run_tool("capture", "gl", "--out", "cap", *options).returncode, 2)

    def test_phone_checks_layout_and_touch(self):
        (self.root/"touch").mkdir()
        (self.root/"touch/index.html").write_text(
            "<meta name=viewport content='width=device-width'><style>body{margin:0}canvas{display:block;touch-action:none;"
            "max-width:100vw;max-height:100vh}</style><canvas id=c width=320 height=180></canvas><script>let p=0;"
            "const x=c.getContext('2d');c.onpointermove=e=>p=e.offsetX;"
            "(function f(){x.clearRect(0,0,320,180);x.fillRect(p,9,9,9);requestAnimationFrame(f)})()</script>")
        good = self.run_tool("phone", "touch", "--out", "screens")
        self.assertEqual(good.returncode, 0, good.stdout+good.stderr)
        self.assertTrue((self.root/"screens/portrait.png").is_file())
        bad = self.run_tool("phone", "new", "--out", "screens")
        self.assertEqual(bad.returncode, 1, bad.stdout+bad.stderr)

    def test_page_without_a_loop_is_reported(self):
        (self.root/"still").mkdir()
        (self.root/"still/index.html").write_text("<canvas></canvas>")
        self.assertEqual(self.run_tool("cadence", "still").returncode, 2)


if __name__ == "__main__":
    unittest.main()
