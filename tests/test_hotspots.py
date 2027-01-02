import sys
import tempfile
import time
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nextgen-contextual-tech/scripts"))
from hotspots import find
from report import brief, report

FOREST = """import * as THREE from 'three';
renderer.setPixelRatio(devicePixelRatio); renderer.shadowMap.enabled = true;
for (let i = 0; i < 8000; i++) {
  const m = new THREE.Mesh(new THREE.ConeGeometry(1, 4, 24), new THREE.MeshStandardMaterial());
  scene.add(m);
}
for (let i = 0; i < 24; i++) { const l = new THREE.PointLight(); l.castShadow = true; }
function loop() {
  requestAnimationFrame(loop);
  for (const t of trees) { const d = new THREE.Vector3(); }
  camera.position.x += .1;
}
loop();
"""
CLEAN = """import * as THREE from 'three';
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
const shared = new THREE.ConeGeometry(1, 4, 24), tmp = new THREE.Vector3();
const trees = new THREE.InstancedMesh(shared, mat, 8000);
for (let i = 0; i < 8000; i++) trees.setMatrixAt(i, matrix);
// for (;;) { new THREE.Mesh() }
const note = "for (;;) { new THREE.Mesh() }";
function loop(now) {
  const dt = clock.getDelta();
  tmp.copy(a);
  camera.position.x += speed * dt;
  requestAnimationFrame(loop);
}
"""


class HotspotTests(unittest.TestCase):
    def scan(self, **files):
        with tempfile.TemporaryDirectory() as d:
            for name, body in files.items():
                (Path(d) / name.replace("__", ".")).write_text(body, encoding="utf-8")
            return {h["id"]: h for h in find(d)["hotspots"]}

    def test_common_web_costs_are_located(self):
        found = self.scan(main__js=FOREST)
        self.assertEqual(found["pixel-ratio-uncapped"]["evidence"], ["main.js:2"])
        self.assertEqual(found["object-per-draw"]["evidence"], ["main.js:4"])
        self.assertEqual(found["resource-per-object"]["evidence"], ["main.js:4"])
        self.assertEqual(found["shadow-light-loop"]["evidence"], ["main.js:7"])
        self.assertEqual(found["allocation-per-frame"]["evidence"], ["main.js:10"])
        self.assertEqual(found["frame-dependent-motion"]["evidence"], ["main.js:11"])
        for row in found.values():
            self.assertEqual(row["status"], "static_lead")
            self.assertTrue(row["first_fix"] and row["check"])

    def test_clean_code_comments_and_strings_stay_silent(self):
        self.assertEqual(self.scan(main__js=CLEAN), {})

    def test_shadow_cost_requires_shadows_enabled_in_the_renderer(self):
        off = FOREST.replace("renderer.shadowMap.enabled = true;", "")
        found = self.scan(**{"main.js": off})
        self.assertNotIn("shadow-light-loop", found)
        self.assertEqual(found["light-loop"]["evidence"], ["main.js:7"])
        commented = off.replace("loop();\n", "// renderer.shadowMap.enabled = true\n")
        self.assertNotIn("shadow-light-loop", self.scan(**{"main.js": commented}))
        # The renderer is often configured in another file, or through JSX.
        for other in ({"view.js": "renderer.shadowMap.enabled = true;"}, {"app.jsx": "<Canvas shadows camera={c}>"}):
            self.assertIn("shadow-light-loop", self.scan(**{"main.js": off}, **other))

    def test_short_literal_loop_is_not_a_crowd(self):
        self.assertEqual(self.scan(main__js="for(let i=0;i<4;i++){scene.add(new THREE.Mesh(g,m))}"), {})

    def test_arrow_and_inline_frame_callbacks(self):
        for code in ("const tick = () => { const v = new THREE.Vector3(); requestAnimationFrame(tick); };",
                     "renderer.setAnimationLoop(() => { const v = new THREE.Vector3(); });",
                     "useFrame((state, dt) => { const v = new THREE.Vector3(); });"):
            self.assertIn("allocation-per-frame", self.scan(main__js=code), code)

    def test_unity_and_godot_frame_methods(self):
        unity = "void Start(){ GetComponent<A>(); }\nvoid Update() {\n GetComponent<Rigidbody>();\n}"
        self.assertEqual(self.scan(a__cs=unity)["lookup-per-frame"]["evidence"], ["a.cs:3"])
        godot = "func _ready():\n\tload('res://a.tscn')\nfunc _process(delta):\n\tvar x = load('res://a.tscn')\n"
        self.assertEqual(self.scan(a__gd=godot)["lookup-per-frame"]["evidence"], ["a.gd:4"])

    def test_report_puts_costs_before_candidates(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "main.js").write_text(FOREST, encoding="utf-8")
            result = brief(report(d), 3)
        keys = list(result)
        self.assertLess(keys.index("hotspots"), keys.index("recommendations"))
        self.assertEqual(len(result["hotspots"]), 7)

    def test_large_unbalanced_file_stays_fast(self):
        code = "for(const x of y){ new THREE.Mesh(" * 20000
        start = time.perf_counter()
        self.scan(big__js=code)
        self.assertLess(time.perf_counter() - start, 5)

    def test_incomplete_scan_is_declared(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a.js").write_text("x", encoding="utf-8")
            (Path(d) / "b.js").write_text("x", encoding="utf-8")
            self.assertTrue(find(d, max_files=1)["incomplete"])
            self.assertFalse(find(d)["incomplete"])
        with self.assertRaises(ValueError):
            find(Path(d) / "missing")


if __name__ == "__main__":
    unittest.main()
