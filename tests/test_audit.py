import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nextgen-contextual-tech/scripts"))
from audit_technologies import audit
from scan_projects import scan

class AuditTests(unittest.TestCase):
    def test_static_only(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "main.ts").write_text("const mesh = new InstancedMesh();")
            (root / "node_modules").mkdir()
            (root / "node_modules/ignored.js").write_text("new Worker();")
            result = audit(root)
            found = {f["technology"]: f for f in result["findings"]}
            self.assertEqual(found["lod"]["status"], "static_lead")
            self.assertEqual(found["workers"]["status"], "not_detected")
            self.assertFalse(result["runtime_verified"])
    def test_multiple_roots(self):
        with tempfile.TemporaryDirectory() as d:
            result = scan([d, Path(d)/"missing"])
            self.assertEqual(len(result["projects"]), 2)
            self.assertIn("error", result["projects"][1])

    def test_registry_has_signal_rule_for_every_entry(self):
        import json
        from audit_technologies import PATTERNS
        registry = Path(__file__).resolve().parents[1] / "nextgen-contextual-tech/assets/technology-registry.json"
        ids = {e["id"] for e in json.loads(registry.read_text())["entries"]}
        self.assertTrue(ids.issubset(PATTERNS))

    def test_source_and_config_leads(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "level.cpp").write_text("WorldPartition level;\nHLODLayer* layer;")
            (root / "renderer.ts").write_text("new OffscreenCanvas(1,1);\nnew InstancedMesh();")
            (root / "project.godot").write_text("renderer/occlusion=OcclusionCulling")
            (root / "package.json").write_text('{"option":"HRTF"}')
            found = {f["technology"]: f for f in audit(root)["findings"]}
            for key in ("world-streaming", "hierarchical-lod", "offscreen-canvas",
                        "instanced-rendering", "occlusion-culling", "hrtf-audio"):
                self.assertEqual(found[key]["status"], "static_lead", key)
            self.assertEqual(found["hierarchical-lod"]["evidence"], [{"file":"level.cpp","line":2}])

    def test_evidence_cap_counts_all_matches(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "main.js").write_text("new Worker();\n"*5)
            row = next(x for x in audit(d, max_evidence=2)["findings"] if x["technology"]=="web-workers")
            self.assertEqual(row["match_lines"],5)
            self.assertEqual(len(row["evidence"]),2)
            self.assertTrue(row["evidence_truncated"])

    def test_file_budget_marks_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root / "a.js").write_text("new Worker();")
            (root / "b.js").write_text("HLODLayer")
            result=audit(root,max_files=1)
            self.assertTrue(result["coverage"]["incomplete"])
            self.assertEqual(result["coverage"]["limit"],"file_budget")
            found={x["technology"]:x for x in result["findings"]}
            self.assertEqual(found["hierarchical-lod"]["status"],"unknown")
            self.assertEqual(found["web-workers"]["status"],"static_lead")

    def test_byte_budget_no_unjustified_absence(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/"a.js").write_text("a"*50)
            result=audit(d,max_total_bytes=20)
            self.assertEqual(result["coverage"]["limit"],"byte_budget")
            self.assertEqual(result["coverage"]["bytes_read"],0)
            self.assertTrue(all(x["status"]=="unknown" for x in result["findings"]))

    def test_unreadable_or_oversized_counted(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"a.js").write_bytes(b"\xff")
            (root/"b.js").write_text("a"*100)
            result=audit(root,max_file_bytes=50)
            self.assertEqual(result["skipped_files"],2)
            self.assertTrue(result["coverage"]["incomplete"])

    def test_skill_and_generated_directory_excluded(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            skill=root/"nextgen-contextual-tech"; skill.mkdir()
            (skill/"SKILL.md").touch(); (skill/"rules.py").write_text("HLODLayer")
            generated=root/"dist"; generated.mkdir()
            (generated/"index.js").write_text("HLODLayer")
            result=audit(root)
            found={x["technology"]:x for x in result["findings"]}
            self.assertEqual(found["hierarchical-lod"]["status"],"not_detected")
            self.assertEqual(result["coverage"]["scanned_files"],0)

    def test_nonregular_files_skipped(self):
        import os
        with tempfile.TemporaryDirectory() as d:
            if not hasattr(os,"mkfifo"):
                self.skipTest("FIFO unavailable")
            os.mkfifo(Path(d)/"pipe.js")
            result=audit(d)
            self.assertEqual(result["coverage"]["skipped"]["non_regular"],1)
            self.assertTrue(result["coverage"]["incomplete"])

    def test_overlap_distinct_projects_only(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/"a",Path(d)/"b"
            a.mkdir(); b.mkdir()
            for root in (a,b):
                (root/"main.ts").write_text("new InstancedMesh()")
            result=scan([a,a,b])
            self.assertEqual(len(result["projects"]),2)
            common={row["technology"]:row for row in result["shared_static_leads"]}
            self.assertEqual(common["instanced-rendering"]["project_count"],2)
            self.assertNotIn("lod",common)

    def test_extended_aliases_and_identifier_boundaries(self):
        from audit_technologies import EXTENDED_ALIASES, PATTERNS, PREFILTER
        for key, aliases in EXTENDED_ALIASES.items():
            for value in [key, key.replace("-", "_"), key.replace("-", ""), *aliases.split()]:
                with self.subTest(technology=key, symbol=value):
                    self.assertTrue(PATTERNS[key].search(value))
                    self.assertTrue(PREFILTER.search(value))
                    self.assertFalse(PATTERNS[key].search("prefix_" + value + "_suffix"))

    def test_materials_and_gpu_sources(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root/"scene.gltf").write_text('{"extensionsUsed":["KHR_materials_clearcoat","KHR_materials_sheen"]}')
            (root/"pass.comp").write_text("ReSTIRDI() + RTXDI_DIReservoir();")
            (root/"worker.wat").write_text("(func (param v128))")
            (root/"field.cpp").write_text("MyInfluenceMapFactory();")
            result = audit(root)
            found = {row["technology"]:row for row in result["findings"]}
            for tech in ("material-clearcoat", "material-sheen", "restir-direct", "wasm-simd"):
                self.assertEqual(found[tech]["status"], "static_lead")
                self.assertEqual(found[tech]["match_lines"], 1)
            self.assertEqual(found["influence-maps"]["status"], "not_detected")
            self.assertFalse(result["runtime_verified"])
