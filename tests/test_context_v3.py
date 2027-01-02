"""Root-local decisions, bounded discovery and conservative before/after audits."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "nextgen-contextual-tech/scripts"
sys.path.insert(0, str(SCRIPTS))
from compare_audits import compare
from context_routes import infer
from detect_project import detect
from discover_projects import discover
from project_config import load_config, resolve_context, validate_config
from recommend import execution_plan, recommend
from report import brief, report


def small_registry():
    def row(key, deps, domain="rendering"):
        return {"id": key, "domain": domain, "prerequisites": deps, "alternatives": []}
    return {"entries": [row("scene", ["io"], "world"), row("render", ["scene"]),
                        row("fast", []), row("slow", [])],
            "profiles": {"world": ["render"], "web": ["fast", "slow"]}}


def declaration(status="available"):
    return {"status": status, "source": "docs/target-matrix.md", "reason": "Explicit target declaration"}


class ConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root, self.registry = Path(tmp.name), small_registry()

    def test_strict_version_and_unknown_fields(self):
        for value, message in (({"schema_version": True}, "schema_version"),
                               ({"schema_version": 2}, "schema_version"),
                               ({"schema_version": 1, "commands": ["anything"]}, "unknown fields")):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, message):
                validate_config(value, self.registry)

    def test_invalid_profile_domain_capability_and_empty_reason(self):
        cases = [{"profiles": ["typo"]}, {"domains": ["typo"]}, {"capabilities": {"typo": declaration()}},
                 {"capabilities": {"io": declaration() | {"reason": " "}}}]
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_config({"schema_version": 1, **value}, self.registry)

    def test_duplicate_keys_oversized_and_symlink_are_rejected(self):
        config = self.root / ".nextgen.json"
        for contents, error in (("{\"schema_version\":1,\"schema_version\":1}", "duplicate"),
                                (" " * (128 * 1024 + 1), "exceeds")):
            config.write_text(contents)
            with self.assertRaisesRegex(ValueError, error):
                load_config(self.root, self.registry)
        config.unlink()
        target = self.root / "target.json"
        target.write_text('{"schema_version":1}')
        config.symlink_to(target)
        with self.assertRaisesRegex(ValueError, "regular file"):
            load_config(self.root, self.registry)
        self.assertEqual(load_config(self.root, self.registry, enabled=False)[1]["status"], "disabled")

    def test_root_scope_does_not_inherit_parent_config(self):
        (self.root / ".nextgen.json").write_text(json.dumps({"schema_version": 1, "profiles": ["world"]}))
        child = self.root / "child"
        child.mkdir()
        self.assertEqual(load_config(child, self.registry)[1]["status"], "absent")
        self.assertEqual(load_config(self.root, self.registry)[0]["profiles"], ["world"])

    def test_precedence_and_per_capability_overrides(self):
        config = {"schema_version": 1, "profiles": ["world"], "domains": ["world"],
                  "capabilities": {"io": declaration(), "scene": declaration("unknown")}}
        result = resolve_context(self.registry, ["web"], config, profiles=["web"], domains=[], blocked=["io"])
        self.assertEqual(result["profiles"], ["web"])
        self.assertEqual(result["selection"], "explicit")
        self.assertEqual(result["domains"], [])
        self.assertEqual(result["blocked"], ["io"])
        self.assertEqual(result["unknown_capabilities"], ["scene"])
        self.assertFalse(result["declared_capabilities"])
        self.assertEqual(result["capability_evidence"]["io"]["origin"], "explicit")
        self.assertEqual(resolve_context(self.registry, ["web"], config)["selection"], "config")
        self.assertEqual(resolve_context(self.registry, ["web"], {}, profiles=())["selection"], "auto")
        self.assertEqual(resolve_context(self.registry, ["web"], config, auto=False)["profiles"], [])

    def test_conflicting_explicit_declarations_and_exclusions(self):
        with self.assertRaisesRegex(ValueError, "available and blocked"):
            resolve_context(self.registry, [], {}, capabilities=["io"], blocked=["io"])
        with self.assertRaisesRegex(ValueError, "available and excluded"):
            validate_config({"schema_version": 1, "capabilities": {"scene": declaration()},
                             "exclusions": {"scene": {"source": "decision", "reason": "not applicable"}}}, self.registry)

    def test_priority_requires_finite_estimates_and_provenance(self):
        valid = {"benefit": 3, "confidence": .8, "effort": 2, "risk": 1, "reason": "Bounded experiment", "source": "profiling-plan"}
        for field, value in (("confidence", 1.1), ("effort", 0), ("benefit", float("nan")), ("risk", True), ("source", "")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_config({"schema_version": 1, "priorities": {"fast": valid | {field: value}}}, self.registry)


class DiscoveryAndManifestTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, name, text="{}"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_discovery_excludes_dependencies_and_external_symlinks(self):
        self.write("package.json")
        self.write("apps/game/project.godot", "")
        self.write("apps/unity/ProjectSettings/ProjectVersion.txt", "m_EditorVersion: 2022.3.8f1")
        self.write("node_modules/package/package.json")
        self.write("vendor/dependency/Cargo.toml", "")
        with tempfile.TemporaryDirectory() as external:
            (Path(external) / "package.json").write_text("{}")
            (self.root / "external").symlink_to(external, target_is_directory=True)
            result = discover(self.root)
        self.assertEqual({row["relative_root"] for row in result["projects"]}, {".", "apps/game", "apps/unity"})
        self.assertEqual(result["coverage"]["skipped"]["symlink"], 1)
        self.assertFalse(result["coverage"]["incomplete"])

    def test_discovery_limits_are_explicit(self):
        for index in range(5):
            self.write(f"apps/{index}/package.json")
        result = discover(self.root, max_projects=2)
        self.assertEqual(len(result["projects"]), 2)
        self.assertIn("project_budget", result["coverage"]["limits"])
        self.assertTrue(discover(self.root, max_depth=0)["coverage"]["incomplete"])
        self.assertLessEqual(discover(self.root, max_entries=2)["coverage"]["inspected_entries"], 2)
        self.assertLessEqual(discover(self.root, max_directories=1)["coverage"]["visited_directories"], 1)

    def test_godot_and_unity_versions_and_pipelines_remain_declarations(self):
        self.write("project.godot", '[application]\nconfig/features=PackedStringArray("4.3", "GL Compatibility")\n[rendering]\nrenderer/rendering_method="gl_compatibility"\n')
        self.write("ProjectSettings/ProjectVersion.txt", "m_EditorVersion: 2022.3.8f1\n")
        self.write("Packages/manifest.json", json.dumps({"dependencies": {"com.unity.render-pipelines.universal": "14.0.8"}}))
        result = detect(self.root)
        engines = {row["candidate"]: row for row in result["evidence"]}
        self.assertEqual(engines["Godot"]["declared_version"], "4.3")
        self.assertEqual(engines["Unity"]["declared_version"], "2022.3.8f1")
        self.assertEqual(result["pipeline_evidence"][0]["value"], "gl_compatibility")
        self.assertEqual(result["pipeline_evidence"][1]["candidate"], "URP")
        self.assertFalse(result["runtime_verified"])

    def test_unreal_engine_association_and_manifest_error_are_visible(self):
        self.write("game.uproject", '{"EngineAssociation":"5.4"}')
        self.write("Config/DefaultEngine.ini", "[/Script/WindowsTargetPlatform.WindowsTargetSettings]\nDefaultGraphicsRHI=DefaultGraphicsRHI_DX12\n")
        self.write("Packages/manifest.json", "[]")
        result = detect(self.root)
        self.assertEqual(result["evidence"][0]["declared_version"], "5.4")
        self.assertEqual(result["pipeline_evidence"][0]["setting"], "DefaultGraphicsRHI")
        self.assertEqual(result["manifest_errors"][0]["file"], "Packages/manifest.json")


class DecisionsTests(unittest.TestCase):
    def setUp(self):
        self.registry = small_registry()

    def test_exclusion_reason_survives_and_blocks_dependents(self):
        reasons = {"scene": {"source": "decision.md", "reason": "Budget excludes this change"}}
        rows = recommend(self.registry, [], [], [], ["world"], exclusions=reasons)
        by_id = {row["technology"]: row for row in rows}
        self.assertEqual(by_id["scene"]["status"], "excluded")
        self.assertEqual(by_id["scene"]["exclusion"], reasons["scene"])
        self.assertEqual(by_id["render"]["status"], "blocked")
        self.assertEqual(by_id["render"]["excluded_prerequisites"], ["scene"])
        self.assertEqual(execution_plan(self.registry, rows)["steps"], [])

    def test_prerequisites_precede_higher_ranked_dependents(self):
        estimate = {"benefit": 5, "confidence": 1, "effort": 1, "risk": 0, "source": "plan", "reason": "User estimate"}
        rows = recommend(self.registry, [], ["io"], [], ["world"], priorities={"render": estimate})
        plan = execution_plan(self.registry, list(reversed(rows)))
        self.assertEqual([row["technology"] for row in plan["steps"]], ["scene", "render"])
        self.assertEqual(plan["candidate_order"], ["scene"])
        self.assertEqual(plan["steps"][1]["prerequisites_to_verify"], ["scene"])

    def test_cycle_is_rejected(self):
        self.registry["entries"][0]["prerequisites"] = ["render"]
        with self.assertRaisesRegex(ValueError, "cycle"):
            recommend(self.registry, [], [], [], ["world"])

    def test_priority_is_explicit_and_never_a_measured_gain(self):
        estimate = {"benefit": 4, "confidence": .5, "effort": 2, "risk": 1, "source": "plan", "reason": "User estimate"}
        rows = recommend(self.registry, [], [], [], ["web"], priorities={"slow": estimate})
        self.assertEqual(rows[0]["technology"], "slow")
        self.assertEqual(rows[0]["priority_assessment"]["score"], .5)
        self.assertIsNone(rows[0]["priority_assessment"]["measured_gain"])
        self.assertIsNone(rows[1]["priority_assessment"])

    def test_report_config_and_static_symbols_never_infer_hardware(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.js").write_text("new WebGPURenderer();")
            (root / ".nextgen.json").write_text(json.dumps({"schema_version": 1, "profiles": ["web"],
                "capabilities": {"webgpu-api": declaration("unknown")},
                "exclusions": {"webgpu-backend": {"source": "decision.md", "reason": "Target browser contract"}}}))
            result = report(root)
            row = next(row for row in result["recommendations"] if row["technology"] == "webgpu-backend")
            self.assertEqual(result["context"]["selection"], "config")
            self.assertEqual(row["audit_status"], "static_lead")
            self.assertEqual(row["status"], "excluded")
            self.assertFalse(result["context"]["declared_capabilities"])
            self.assertEqual(brief(result)["exclusions"][0]["reason"], "Target browser contract")
            self.assertNotIn("webgpu-backend", [row["technology"] for row in brief(result)["recommendations"]])
            with self.assertRaisesRegex(ValueError, "unknown domain"):
                report(root, domains=["typo"])
            self.assertEqual(report(root, use_config=False)["configuration"]["status"], "disabled")


class AuditDiffTests(unittest.TestCase):
    def snapshot(self, status="static_lead"):
        return {"audit_scope": {"project_id": "game", "scanner_sha256": "a" * 64}, "coverage": {"incomplete": False},
                "candidates": [{"technology": "workers", "status": status, "evidence": ["main.js:1"] if status == "static_lead" else [],
                                "match_lines": 1 if status == "static_lead" else 0}]}

    def test_comparable_loss_is_only_no_longer_detected(self):
        result = compare(self.snapshot(), self.snapshot("not_detected"))
        self.assertTrue(result["comparable"])
        self.assertEqual(result["changes"][0]["change"], "lead_no_longer_detected")
        self.assertFalse(result["runtime_verified"])

    def test_missing_scope_missing_row_or_incomplete_scans_stay_unknown(self):
        variants = [self.snapshot("not_detected") for _ in range(4)]
        variants[0].pop("audit_scope")
        variants[1]["candidates"] = []
        variants[2]["coverage"]["incomplete"] = True
        variants[3]["audit_scope"]["project_id"] = "different-project"
        for after in variants:
            with self.subTest(after=after):
                self.assertEqual(compare(self.snapshot(), after)["changes"][0]["change"], "unknown")

    def test_compact_reports_and_invalid_snapshots_fail_cleanly(self):
        with self.assertRaisesRegex(ValueError, "complete report"):
            compare({}, self.snapshot())
        bad = self.snapshot()
        bad["candidates"][0]["status"] = "removed"
        with self.assertRaises(ValueError):
            compare(bad, self.snapshot())

    def test_schema_matches_generated_diff(self):
        try:
            from jsonschema import Draft202012Validator
        except ImportError:
            self.skipTest("optional JSON Schema validator unavailable")
        schema = json.loads((ROOT / "nextgen-contextual-tech/assets/audit-diff.schema.json").read_text())
        Draft202012Validator.check_schema(schema)
        for before, after in ((self.snapshot(), self.snapshot("not_detected")),
                              (self.snapshot("unknown"), self.snapshot())):
            Draft202012Validator(schema).validate(compare(before, after))

    def test_real_reports_and_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "main.js").write_text("new Worker();")
            before = report(root)
            (root / "main.js").write_text("const plain = 1;")
            after = report(root)
            worker = next(row for row in compare(before, after)["changes"] if row["technology"] == "workers")
            self.assertEqual(worker["change"], "lead_no_longer_detected")
            for name, value in (("before.json", before), ("after.json", after)):
                (root / name).write_text(json.dumps(value))
            completed = subprocess.run([sys.executable, "-B", str(SCRIPTS / "compare_audits.py"), str(root / "before.json"), str(root / "after.json")], capture_output=True, text=True)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(json.loads(completed.stdout)["schema_version"], 1)
            failed = subprocess.run([sys.executable, "-B", str(SCRIPTS / "report.py"), str(root), "--domain", "unknown-domain"], capture_output=True, text=True)
            self.assertEqual(failed.returncode, 2)
            self.assertIn("unknown domain", failed.stderr)
            self.assertNotIn("Traceback", failed.stderr)


class CanvasScopeTests(unittest.TestCase):
    README = """# Lantern Duel

A 2D browser fighting game implemented with the Canvas 2D API.
Local two-player combat with fixed-step deterministic simulation, sprite sheets, hitboxes and frame data.
No online mode is planned.

## Artistic fidelity
Retain hand-drawn pixel art exactly at a 320x180 logical resolution.
Use nearest-neighbour scaling and retain every animation frame, hit flash, arena layer and original colour.

## Target devices
Target old low-end Android phones and laptops running a browser.
Devices have 2 GB RAM; thermal behavior, GPU model and supported APIs remain unmeasured.
Keep Canvas 2D as the renderer for this release. Do not require WebGL, WebGPU, hardware ray tracing or extra hardware support.
Target 60 fps, but no runtime measurement has yet been collected.
"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def canvas(self, root=None, readme=None):
        root = root or self.root
        root.mkdir(parents=True, exist_ok=True)
        (root / "README.md").write_text(self.README if readme is None else readme)
        (root / "game.js").write_text("const context = canvas.getContext('2d');\ncontext.imageSmoothingEnabled = false;\nrequestAnimationFrame(frame);\n")
        return root

    def test_browser_fighting_contract_filters_incompatible_auto_queue(self):
        result = report(self.canvas(), use_config=False)
        self.assertIn("fighting-2d", result["context"]["profiles"])
        hint = next(row for row in result["inference"]["hints"] if row["profile"] == "fighting-2d")
        self.assertEqual(hint["strength"], "direct")
        self.assertIn("README.md:3", hint["evidence"])
        excluded = {row["technology"]: row for row in result["exclusions"]}
        incompatible = {"webgpu-backend", "mesh-compression", "instanced-rendering", "dynamic-resolution", "radiance-cascades"}
        self.assertTrue(incompatible <= set(excluded))
        queue = {row["technology"] for row in brief(result, 100)["recommendations"]}
        self.assertFalse(incompatible & queue)
        self.assertTrue({"pixel-perfect-rendering", "deterministic-replay", "frame-pacing-instrumentation"} <= queue)
        self.assertTrue(all(excluded[key]["origin"] == "inferred_constraint" for key in incompatible))
        self.assertIn("README.md:14", excluded["webgpu-backend"]["source"])
        self.assertIn("README.md:8", excluded["dynamic-resolution"]["source"])
        self.assertFalse(result["context"]["declared_capabilities"])
        self.assertFalse(result["context"]["blocked"])
        self.assertFalse(result["runtime_verified"])

    def test_negated_renderer_mentions_are_not_positive_evidence(self):
        for text in ("No WebGL or WebGPU is planned.", "Do not require WebGL, WebGPU or extra hardware support.",
                     "WebGL support is not planned. WebGPU is disabled."):
            with self.subTest(text=text):
                (self.root / "README.md").write_text(text)
                result = infer(self.root)
                self.assertNotIn("web", result["profiles"])
                self.assertNotIn("web", {row["profile"] for row in result["hints"]})
                self.assertIn("web", {row["profile"] for row in result["negative_hints"]})
                self.assertFalse(result["automatic_exclusions"])

    def test_mixed_2d_3d_leads_prevent_root_wide_exclusions(self):
        additions = {
            "source": ("viewer.js", "const renderer = new THREE.WebGLRenderer();"),
            "multiline-source": ("viewer.js", "const gl = canvas.getContext(\n  'webgl2'\n);"),
            "asset": ("scene.glb", "static asset lead only"),
            "manifest": ("package.json", json.dumps({"dependencies": {"three": "declared-version"}})),
            "engine": ("project.godot", '[application]\nconfig/features=PackedStringArray("4.3", "GL Compatibility")\n'),
            "design": ("DESIGN.md", "The same project includes a 3D viewer rendered with WebGL."),
        }
        for name, (path, contents) in additions.items():
            with self.subTest(kind=name):
                root = self.canvas(self.root / name)
                (root / path).write_text(contents)
                result = report(root, use_config=False)
                constraint = result["inference"]["constraints"][0]
                self.assertEqual(constraint["status"], "review_required")
                self.assertTrue(constraint["conflicting_evidence"])
                self.assertFalse(result["exclusions"])
                row = next(row for row in result["recommendations"] if row["technology"] == "webgpu-backend")
                self.assertEqual(row["status"], "investigate")
                self.assertFalse(result["context"]["declared_capabilities"])

    def test_incomplete_context_does_not_assume_a_pure_canvas_project(self):
        result = report(self.canvas(), use_config=False, max_files=1)
        self.assertTrue(result["inference"]["scope"]["limited"])
        self.assertEqual(result["inference"]["constraints"][0]["status"], "review_required")
        self.assertFalse(result["exclusions"])

    def test_profile_selection_keeps_design_constraints_and_local_replay(self):
        root = self.canvas()
        result = report(root, profiles=["fighting-2d"], use_config=False)
        rows = {row["technology"]: row for row in result["recommendations"]}
        for key in ("rollback", "selective-bloom", "sprite-normal-lighting", "polygon-shadow-2d", "skeletal-deformation-2d"):
            self.assertEqual(rows[key]["status"], "excluded", key)
            self.assertEqual(rows[key]["exclusion_origin"], "inferred_constraint")
        self.assertNotEqual(rows["deterministic-replay"]["status"], "excluded")
        self.assertIn("README.md:5", rows["rollback"]["exclusion"]["source"])
        self.assertIn("README.md:9", rows["skeletal-deformation-2d"]["exclusion"]["source"])
        (root / ".nextgen.json").write_text(json.dumps({"schema_version": 1, "profiles": ["fighting-2d"]}))
        self.assertEqual(report(root)["context"]["automatic_exclusion_policy"]["status"], "applied")

    def test_explicit_maps_technology_declarations_and_all_override_inference(self):
        root = self.canvas()
        self.assertFalse(report(root, use_config=False, exclusions={})["exclusions"])
        self.assertFalse(report(root, use_config=False, auto=False)["exclusions"])
        result = report(root, use_config=False, capabilities=["webgpu-backend"])
        exclusions = {row["technology"] for row in result["exclusions"]}
        self.assertNotIn("webgpu-backend", exclusions)
        self.assertIn("mesh-compression", exclusions)
        self.assertIn("webgpu-backend", [row["technology"] for row in result["context"]["automatic_exclusion_policy"]["overridden"]])
        # Declaring hardware/API availability alone does not waive the renderer design.
        self.assertIn("webgpu-backend", {row["technology"] for row in report(root, use_config=False, capabilities=["webgpu-api"])["exclusions"]})
        (root / ".nextgen.json").write_text(json.dumps({"schema_version": 1, "profiles": ["web"], "exclusions": {}}))
        self.assertFalse(report(root)["exclusions"])
        self.assertTrue(report(root, use_config=False)["exclusions"])

    def test_preservation_constraints_require_explicit_design_evidence(self):
        text = "A 2D browser fighting game with pixel art.\nKeep Canvas 2D. Do not require WebGL or WebGPU.\n"
        result = report(self.canvas(readme=text), use_config=False)
        exclusions = {row["technology"] for row in result["exclusions"]}
        self.assertIn("webgpu-backend", exclusions)
        self.assertFalse({"dynamic-resolution", "radiance-cascades", "skeletal-deformation-2d", "rollback"} & exclusions)
        (self.root / "README.md").write_text(self.README + "No 3D meshes are part of this release.\n")
        self.assertEqual(report(self.root, use_config=False)["inference"]["constraints"][0]["status"], "applicable")

    def test_changed_renderer_design_clears_automatic_canvas_exclusions(self):
        text = self.README.replace("Keep Canvas 2D as the renderer for this release. Do not require WebGL, WebGPU, hardware ray tracing or extra hardware support.",
                                   "This release may investigate a new renderer, including WebGL and WebGPU alternatives.")
        result = report(self.canvas(readme=text), use_config=False)
        self.assertFalse(result["exclusions"])
        row = next(row for row in result["recommendations"] if row["technology"] == "webgpu-backend")
        self.assertEqual(row["status"], "investigate")
        self.assertFalse(result["context"]["declared_capabilities"])


if __name__ == "__main__":
    unittest.main()
