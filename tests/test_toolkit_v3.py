"""Integration and rejection checks for release tooling (features 31–42,47–50)."""
import copy
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT/"nextgen-contextual-tech"
sys.path.insert(0, str(SKILL/"scripts"))
import acceptance
import coordinate_skills
import doctor
import evidence_bundle
import export_report
import nextgen
import package_skill
import registry_health
import release_check
import rollout_report
import run_workflow
import toolkit_io
import validate_improvements
import validate_skill


class ToolkitTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_strict_json_and_paths(self):
        for raw in ('{"x": 1, "x": 2}', '{"x": NaN}', '{"x": 1e309}'):
            with self.assertRaises(ValueError):
                toolkit_io.parse_json(raw)
        for name in ("../out", "/etc/passwd", "C:/secret", "a\\b", "a//b"):
            with self.assertRaises(ValueError):
                toolkit_io.relative_path(self.root, name)
        (self.root/"outside").symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            toolkit_io.relative_path(self.root, "outside/file")
        toolkit_io.write_new(self.root/"once", "first")
        with self.assertRaises(FileExistsError):
            toolkit_io.write_new(self.root/"once", "second")
        self.assertEqual((self.root/"once").read_text(), "first")

    def test_dispatch_is_fixed_and_preserves_arguments(self):
        args = nextgen.command_argv("report", ["a project", "; touch UNAUTHORIZED"])
        self.assertEqual(args[-2:], ["a project", "; touch UNAUTHORIZED"])
        self.assertEqual(Path(args[2]).name, "report.py")
        for name in ("../../bad", "sh", "report.py"):
            with self.assertRaises(ValueError):
                nextgen.command_argv(name)

    def test_doctor_does_not_infer_runtime(self):
        dest = self.root/".agents/skills/nextgen-contextual-tech/SKILL.md"
        dest.parent.mkdir(parents=True); dest.write_text("entry")
        with patch.object(doctor.shutil, "which", return_value="/tool"):
            result = doctor.doctor(self.root)
        self.assertTrue(result["clients"]["codex"]["entry_present"])
        self.assertFalse(result["clients"]["codex"]["activation_verified"])
        self.assertEqual(result["gpu_capabilities"], "unknown")
        self.assertTrue(all(not t["execution_tested"] for t in result["tools"].values()))

    def test_redaction_does_not_mutate_source(self):
        source = {"project": "/home/alice/game", "path": "/home/alice/game/src/main.js", "api_key": "SECRET", "nested": [{"snippet": "RAW", "file": "src/main.js"}]}
        result = export_report.redact(source, [source["project"]])
        rendered = json.dumps(result)
        self.assertNotIn("alice", rendered); self.assertNotIn("SECRET", rendered); self.assertNotIn("RAW", rendered)
        self.assertEqual(source["api_key"], "SECRET")
        self.assertEqual(result["nested"][0]["file"], "src/main.js")

    def test_html_and_markdown_are_inert(self):
        source = {"project": "<script>alert(1)</script>", "note": "```\n<img src=x onerror=alert(1)>"}
        html = export_report.render(source, "html")
        self.assertNotIn("<script>", html); self.assertNotIn("<img ", html)
        self.assertIn("default-src 'none'", html)
        md = export_report.render(source, "markdown")
        self.assertIn("````json", md); self.assertNotIn("<img ", md)

    def test_redaction_uses_nested_roots_and_common_auth_fields(self):
        data = {"project": ".", "audit_scope": {"root": "/srv/private-client/game", "project_id": "/srv/private-client/game"},
                "configuration": {"scope": "/srv/private-client/game"}, "apiKey": "FAKE_SECRET",
                "headers": {"Authorization": "Bearer FAKE_TOKEN"}, "client-secret": "FAKE_CLIENT"}
        raw = export_report.render(data, "json")
        for value in ("private-client", "FAKE_SECRET", "FAKE_TOKEN", "FAKE_CLIENT"):
            self.assertNotIn(value, raw)

    def test_sarif_contains_only_safe_static_locations(self):
        data = {"candidates": [{"id": "lod", "status": "partial", "evidence": ["src/a b.js:9", "../private:2", {"file": "/etc/passwd", "line": 1}]}]}
        sarif = json.loads(export_report.render(data, "sarif"))
        result = sarif["runs"][0]["results"][0]
        self.assertEqual(len(result["locations"]), 1)
        self.assertEqual(result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"], "src/a%20b.js")
        self.assertEqual(result["level"], "note")
        self.assertFalse(result["properties"]["runtimeVerified"])

    def test_sarif_rejects_compact_or_unrelated_reports(self):
        for data in ({"recommendations": [{"technology": "lod", "status": "blocked"}]},
                     {"status": "fail", "checks": {"manual": "fail"}},
                     {"candidates": [{"id": "lod", "status": "partial", "evidence": None}]}):
            with self.assertRaises(ValueError):
                export_report.render(data, "sarif")

    def acceptance_fixture(self):
        checks = {}
        for name in acceptance.REQUIRED:
            data = {"version": 1, "category": name, "revision": "rev-b", "status": "pass", "evidence": ["fixture"]}
            if name == "manual":
                data.update(reviewed=True, reviewer="Reviewer")
            if name == "coverage":
                data.update(required_cases=["low-device", "dense-scene"], completed_cases=["dense-scene", "low-device"])
            raw = toolkit_io.dumps(data).encode()
            (self.root/(name + ".json")).write_bytes(raw)
            checks[name] = {"file": name + ".json", "sha256": toolkit_io.sha256(raw)}
        return {"version": 1, "revision": "rev-b", "checks": checks}

    def test_acceptance_requires_five_independent_categories(self):
        manifest = self.acceptance_fixture()
        result = acceptance.evaluate(manifest, self.root)
        self.assertEqual(result["status"], "pass")
        self.assertFalse(result["runtime_verified"])
        (self.root/"manual.json").unlink()
        self.assertEqual(acceptance.evaluate(manifest, self.root)["status"], "insufficient")
        manifest["checks"].pop("manual")
        with self.assertRaises(ValueError):
            acceptance.evaluate(manifest, self.root)

    def test_acceptance_rejects_tamper_and_missing_coverage(self):
        m = self.acceptance_fixture()
        path = self.root/"coverage.json"
        data = json.loads(path.read_text()); data["completed_cases"] = ["low-device"]
        raw = toolkit_io.dumps(data).encode(); path.write_bytes(raw)
        self.assertEqual(acceptance.evaluate(m, self.root)["checks"]["coverage"]["reason"], "Evidence digest mismatch")
        m["checks"]["coverage"]["sha256"] = toolkit_io.sha256(raw)
        self.assertEqual(acceptance.evaluate(m, self.root)["status"], "insufficient")

    def test_acceptance_rejects_null_evidence_and_boolean_versions(self):
        m = self.acceptance_fixture()
        for name in acceptance.REQUIRED:
            path = self.root/(name + ".json")
            data = json.loads(path.read_text()); data["evidence"] = [None]
            raw = toolkit_io.dumps(data).encode(); path.write_bytes(raw)
            m["checks"][name]["sha256"] = toolkit_io.sha256(raw)
        self.assertEqual(acceptance.evaluate(m, self.root)["status"], "insufficient")
        m["version"] = True
        with self.assertRaises(ValueError):
            acceptance.evaluate(m, self.root)

    def test_evidence_tamper_private_files_and_no_execution(self):
        (self.root/"capture.json").write_text('{"frame_ms":[20,18]}')
        commands = [{"argv": ["sh", "-c", "touch SHOULD_NOT_EXIST"], "exit_code": 0}]
        manifest = evidence_bundle.build(self.root, ["capture.json"], "declared-revision", commands)
        self.assertEqual(evidence_bundle.verify(self.root, manifest)["status"], "pass")
        self.assertFalse((self.root/"SHOULD_NOT_EXIST").exists())
        (self.root/"capture.json").write_text('{"frame_ms":[1,1]}')
        self.assertEqual(evidence_bundle.verify(self.root, manifest)["status"], "fail")
        with self.assertRaises(ValueError):
            evidence_bundle.build(self.root, [".env"], "revision")

    def test_workflow_ignores_project_scripts_and_preserves_output(self):
        project = self.root/"project"; project.mkdir()
        (project/"package.json").write_text(json.dumps({"scripts": {"postinstall": "touch SHOULD_NOT_EXIST"}, "dependencies": {"three": "0.170.0"}}))
        out = self.root/"audit"
        result = run_workflow.run(project, out, ["context", "report"], "fixture", 30)
        self.assertEqual(result["status"], "completed")
        self.assertFalse((project/"SHOULD_NOT_EXIST").exists())
        manifest = toolkit_io.read_json(out/"evidence.json")
        self.assertEqual(evidence_bundle.verify(out, manifest)["status"], "pass")
        with self.assertRaises(ValueError):
            run_workflow.run(project, out, ["context"], "fixture", 30)
        with self.assertRaises(ValueError):
            run_workflow.run(project, project/"saved-audit", ["report"], "fixture", 30)

    def test_package_rejects_incomplete_manifest_version_and_revision(self):
        raw = package_skill.build(SKILL, "working-tree")
        for field in ("format", "revision"):
            output = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(raw)) as original, zipfile.ZipFile(output, "w") as changed:
                for entry in original.infolist():
                    content = original.read(entry.filename)
                    if entry.filename == package_skill.MANIFEST:
                        m = json.loads(content)
                        if field == "format":
                            m[field] = True
                        else:
                            m.pop(field)
                        content = json.dumps(m).encode()
                    changed.writestr(entry, content)
            with self.assertRaises(ValueError):
                package_skill.verify(output.getvalue())

    def test_registry_freshness_is_metadata_not_support(self):
        data = {"entries": [{"id": "a", "domain": "rendering", "maturity": "stable", "source": "https://example.org/spec", "prerequisites": [], "alternatives": [], "source_checked_on": "2026-01-01"}]}
        result = registry_health.inspect(data, "2027-01-02", 180)
        self.assertEqual(result["entries"][0]["status"], "stale")
        data["entries"][0]["source_checked_on"] = "2028-01-01"
        self.assertEqual(registry_health.inspect(data, "2027-01-02")["entries"][0]["status"], "invalid_future_date")
        data["entries"][0].pop("source_checked_on")
        row = registry_health.inspect(data, "2027-01-02")["entries"][0]
        self.assertEqual(row["status"], "unverified"); self.assertFalse(row["support_verified"])

    def test_coordination_has_order_and_missing_state(self):
        path = self.root/".claude/skills/fidelity-followers/SKILL.md"
        path.parent.mkdir(parents=True); path.write_text("---\nname: fidelity-followers\ndescription: Review references\n---\n")
        result = coordinate_skills.plan(self.root, ["story", "sprites"])
        rows = result["plan"]; roles = [r["role"] for r in rows]
        self.assertLess(roles.index("fidelity"), roles.index("level-design"))
        self.assertLess(roles.index("level-design"), roles.index("story"))
        self.assertEqual(rows[roles.index("fidelity")]["status"], "available_for_review")
        self.assertEqual(rows[roles.index("story")]["status"], "manual_review_or_missing_skill")
        self.assertFalse(result["executed"])

    def test_coordination_surfaces_conflicting_client_copies(self):
        for folder in (".agents", ".claude"):
            path = self.root/folder/"skills/fidelity-followers/SKILL.md"
            path.parent.mkdir(parents=True)
            path.write_text("---\nname: fidelity-followers\ndescription: " + folder + "\n---\n")
        row = coordinate_skills.plan(self.root, ["fidelity"])["plan"][0]
        self.assertTrue(row["review_conflict"])
        self.assertEqual(row["status"], "review_conflict")
        self.assertEqual(len(row["variants"]), 2)

    def test_package_is_reproducible_without_cache_files(self):
        first = package_skill.build(SKILL, "working-tree")
        second = package_skill.build(SKILL, "working-tree")
        self.assertEqual(first, second)
        result = package_skill.verify(first)
        self.assertEqual(result["status"], "pass")
        self.assertFalse(result["extracted"])
        with zipfile.ZipFile(io.BytesIO(first)) as z:
            self.assertFalse(any("__pycache__" in name for name in z.namelist()))
            self.assertEqual(z.infolist()[0].date_time, (1980, 1, 1, 0, 0, 0))

    def test_package_rejects_traversal_and_tamper(self):
        raw = package_skill.build(SKILL, "working-tree")
        for bad_name, content in (("../escape", b"bad"), ("nextgen-contextual-tech/SKILL.md", b"altered")):
            output = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(raw)) as original, zipfile.ZipFile(output, "w") as changed:
                for entry in original.infolist():
                    changed.writestr(entry, content if entry.filename == bad_name else original.read(entry.filename))
                if bad_name not in original.namelist():
                    changed.writestr(bad_name, content)
            with self.assertRaises(ValueError):
                package_skill.verify(output.getvalue())

    def test_skill_validator_rejects_escaping_link_and_duplicate_key(self):
        root = self.root/"example"; root.mkdir()
        (self.root/"outside.md").write_text("private")
        (root/"SKILL.md").write_text("---\nname: example\nname: example\ndescription: Test\n---\n[escape](../outside.md)\n")
        errors = validate_skill.validate(root)
        self.assertTrue(any("Duplicate" in e for e in errors))
        self.assertTrue(any("escaping" in e for e in errors))

    def test_traceability_rejects_missing_case_and_duplicate_id(self):
        row = {"id": 1, "status": "implemented", "title": "Test", "sources": ["nextgen-contextual-tech/scripts/doctor.py"], "tests": ["tests/test_toolkit_v3.py#nonexistent_test"]}
        errors = validate_improvements.validate(ROOT, {"version": 1, "improvements": [row, row]})
        self.assertTrue(any("IDs 1..50" in e for e in errors))
        self.assertTrue(any("Missing Python symbol" in e for e in errors))

    def test_release_does_not_claim_unrun_tests(self):
        result = release_check.check(ROOT, tests=False)
        self.assertEqual(result["status"], "incomplete")
        self.assertFalse(result["native_clients_verified"])
        self.assertEqual([r["status"] for r in result["checks"] if r["check"].endswith("-tests")], ["not_run", "not_run"])

    def test_rollout_snapshot_never_authorizes_merge(self):
        row = {"url": "https://github.com/owner/repo/pull/1", "state": "open", "merged": False}
        detail = dict(row, head_sha="1"*40, draft=False,
                      check_runs={"retrieved": 1, "total_reported": 1, "non_success": [], "success_names": ["test"], "conclusion_counts": {"success": 1}},
                      statuses={"total_reported": 0, "items": []})
        data = {"schema_version": 1, "observed_at_utc": "2027-01-02T00:00:00Z", "inventory": [row], "open_pull_requests": [detail],
                "search_evidence": {"total_counts": [1], "page_item_counts": [1], "incomplete_results": [False]}}
        result = rollout_report.summarize(data)
        self.assertEqual(result["open"][0]["status"], "no_observed_failure")
        self.assertFalse(result["merge_authorized"])
        data["search_evidence"]["incomplete_results"] = [True]
        self.assertEqual(rollout_report.summarize(data)["status"], "incomplete")
        data["inventory"].append(row)
        with self.assertRaises(ValueError):
            rollout_report.summarize(data)


if __name__ == "__main__":
    unittest.main()
