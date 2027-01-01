import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "nextgen-contextual-tech/scripts"
sys.path.insert(0,str(SCRIPTS))
from reuse_index import index


class ReuseIndexTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.a,self.b,self.c = [Path(tmp.name).resolve()/x for x in ("a","b","c")]
        for root in (self.a,self.b,self.c):
            root.mkdir()
        self.code = "// SPDX-License-Identifier: MIT\nconst point = geodeticToCartesian(input); // PRIVATE_MARKER\n"
        (self.a/"geo.js").write_text(self.code)

    def test_group_contents_while_preserving_sources_and_consumer(self):
        (self.b/"renamed.js").write_text(self.code)
        (self.c/"target.js").write_text(self.code)
        r=index([self.a,self.a,self.b],target=self.c)
        self.assertEqual((r["unique_files"],r["locations"]),(1,2))
        module=r["modules"][0]
        self.assertTrue(module["also_in_target"])
        self.assertEqual(module["upstream_candidate"],"darknigthmare/earth-centralisations")
        self.assertNotIn("PRIVATE_MARKER",json.dumps(r))
        self.assertFalse(r["reuse_approved"])
        self.assertFalse(r["tests_run"])
        for loc in module["locations"]:
            self.assertIsNone(loc["revision"])
            self.assertEqual(loc["license_hint"],"MIT")
            self.assertEqual(loc["decisions"]["geospatial-coordinate-transforms"]["status"],"already_present")

    def test_license_policy_and_capability_blocks(self):
        (self.b/"render.js").write_text("new GPUCulling();")
        r=index([self.a,self.b],allowed_licenses=["Apache-2.0"],blocked=["gpu-culling"])
        decisions={k:v for m in r["modules"] for l in m["locations"] for k,v in l["decisions"].items()}
        self.assertEqual(decisions["gpu-culling"]["status"],"blocked")
        self.assertIn("license hint outside supplied allowlist",decisions["geospatial-coordinate-transforms"]["blockers"])

    def test_tests_license_files_and_engine_mismatch_are_hints(self):
        (self.a/"tests").mkdir()
        (self.a/"tests/geo.spec.js").write_text("geodeticToCartesian(test)")
        (self.a/"LICENSE.md").write_text("review me")
        (self.a/"package.json").write_text('{"dependencies":{"three":"^1"}}')
        (self.c/"project.godot").write_text("config_version=5")
        r=index([self.a],target=self.c)
        p=r["projects"][str(self.a)]
        self.assertEqual(r["locations"],1)
        self.assertEqual(p["test_signals"]["geospatial-coordinate-transforms"],["tests/geo.spec.js"])
        self.assertEqual(p["license_files"],["LICENSE.md"])
        self.assertIn("different engine hints; assess adapter cost",r["modules"][0]["locations"][0]["review"])

    def test_budgets_and_filters(self):
        (self.a/"other.js").write_text("new ObjectPool();")
        self.assertTrue(index([self.a],max_files=1)["projects"][str(self.a)]["coverage"]["incomplete"])
        module=index([self.a],technologies=["object-pooling"])["modules"][0]
        self.assertIsNone(module["upstream_candidate"])
        self.assertEqual(module["locations"][0]["path"],"other.js")
        with self.assertRaises(ValueError):
            index([self.a],technologies=["invalid"])
        (self.a/"other.js").unlink()
        (self.b/"secret.js").symlink_to(self.a/"geo.js")
        self.assertEqual(index([self.b])["unique_files"],0)

    @unittest.skipUnless(shutil.which("git"),"requires local Git")
    def test_local_git_refs_and_worktree_changes(self):
        def git(*args):
            return subprocess.run(["git","-C",str(self.a),*args],check=True,text=True,capture_output=True).stdout.strip()
        git("init","-q")
        git("add","geo.js")
        git("-c","user.name=Fixture","-c","user.email=test@example.invalid","commit","-qm","fixture")
        sha=git("rev-parse","HEAD")
        git("update-ref","refs/pull/42/head",sha)
        git("update-ref","refs/remotes/origin/other",sha)
        report=index([self.a])
        self.assertEqual(report["modules"][0]["locations"][0]["revision"],sha)
        refs={item["ref"] for item in report["projects"][str(self.a)]["git"]["known_refs"]}
        self.assertTrue({"refs/pull/42/head","refs/remotes/origin/other"} <= refs)
        (self.a/"geo.js").write_text(self.code+"\n// changed")
        self.assertIsNone(index([self.a])["modules"][0]["locations"][0]["revision"])

    def test_cli_json_only(self):
        result=subprocess.run([sys.executable,str(SCRIPTS/"reuse_index.py"),str(self.a),"--target",str(self.c),
                               "--technology","geospatial-coordinate-transforms"],capture_output=True,text=True,check=True)
        self.assertEqual(json.loads(result.stdout)["unique_files"],1)


if __name__=="__main__":
    unittest.main()
