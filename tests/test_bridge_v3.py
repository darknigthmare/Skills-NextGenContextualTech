"""Session pinning, contention, pruning and transactional installation failures."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT/"bridge"/file)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module
bridge = load("bridge_v3", "resolve.py")
installer = load("bridge_install_v3", "install.py")


class BridgeV3Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name); self.cache = self.root/"cache"
        self.shas = [str(n)*40 for n in range(1, 5)]
        history = []
        for sha in self.shas:
            path = self.cache/sha/bridge.NAME
            for name in bridge.REQUIRED:
                p = path/name; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(sha)
            history.append({"sha": sha, "files": bridge.inventory(path)})
        (self.cache/"versions.json").write_text(json.dumps(history))

    def test_session_keeps_exact_revision_offline_and_online(self):
        session = self.root/"session.json"
        a = bridge.resolve(self.cache, offline=True, session=session)
        self.assertEqual(a["mode"], "session-pinned")
        with patch.object(bridge, "latest", return_value=self.shas[-1]) as latest:
            b = bridge.resolve(self.cache, session=session)
        latest.assert_not_called()
        self.assertEqual(a["commit"], b["commit"])
        with self.assertRaises(ValueError):
            bridge.resolve(self.cache, session=session, pin=self.shas[-1])
        with self.assertRaises(ValueError):
            bridge.resolve(self.cache, session=session, rollback=True)

    def test_session_rejects_tampered_snapshot(self):
        session = self.root/"session.json"
        bridge.resolve(self.cache, offline=True, session=session)
        (self.cache/self.shas[0]/bridge.NAME/"SKILL.md").write_text("edited")
        with self.assertRaises(ValueError):
            bridge.resolve(self.cache, offline=True, session=session)

    def test_contention_and_lock_cleanup(self):
        with bridge.cache_lock(self.cache):
            with self.assertRaisesRegex(ValueError, "locked"):
                bridge.resolve(self.cache, offline=True)
        self.assertFalse((self.cache/".nextgen-cache.lock").exists())
        with self.assertRaises(RuntimeError):
            with bridge.cache_lock(self.cache):
                raise RuntimeError("operation failed")
        self.assertFalse((self.cache/".nextgen-cache.lock").exists())

    def test_symlink_ancestor_and_invalid_history_rejected(self):
        link = self.root/"alias"; link.symlink_to(self.cache, target_is_directory=True)
        with self.assertRaises(ValueError):
            bridge.resolve(link/"child", offline=True)
        (self.cache/"versions.json").write_text('[{"sha":"' + self.shas[0] + '","sha":"' + self.shas[1] + '","files":{}}]')
        with self.assertRaises(ValueError):
            bridge.resolve(self.cache, offline=True)

    def test_prune_protects_two_current_and_explicit_session(self):
        session = self.root/"session.json"
        history = json.loads((self.cache/"versions.json").read_text())
        session.write_text(json.dumps({"version": 1, "repository": bridge.REPO, "commit": self.shas[2], "files": history[2]["files"]}))
        unrelated = self.cache/"unindexed"; unrelated.mkdir(); (unrelated/"keep").write_text("keep")
        before = (self.cache/"versions.json").read_bytes()
        preview = bridge.prune(self.cache, [session])
        self.assertEqual(preview["remove"], [self.shas[3]])
        self.assertEqual(before, (self.cache/"versions.json").read_bytes())
        result = bridge.prune(self.cache, [session], apply=True)
        self.assertTrue(result["applied"])
        self.assertFalse((self.cache/self.shas[3]).exists())
        self.assertTrue((unrelated/"keep").is_file())
        self.assertEqual(bridge.resolve(self.cache, offline=True, session=session)["commit"], self.shas[2])

    def test_prune_rolls_back_on_index_failure(self):
        before = (self.cache/"versions.json").read_bytes()
        with patch.object(bridge.os, "replace", side_effect=OSError("publication failed")):
            with self.assertRaises(OSError):
                bridge.prune(self.cache, apply=True)
        self.assertEqual(before, (self.cache/"versions.json").read_bytes())
        self.assertTrue(all((self.cache/s/bridge.NAME/"SKILL.md").is_file() for s in self.shas))

    def test_prune_preserves_unmanaged_sidecar_files(self):
        sidecar = self.cache/self.shas[2]/"personal-notes.txt"
        sidecar.write_text("user data")
        result = bridge.prune(self.cache, apply=True)
        self.assertNotIn(self.shas[2], result["remove"])
        self.assertEqual(sidecar.read_text(), "user data")

    def test_malformed_ci_metadata_preserves_cache_fallback(self):
        malformed = {"run_number": 1, "event": "push", "head_branch": "main", "conclusion": "success", "status": "completed",
                     "path": ".github/workflows/validate.yml", "head_repository": 1}
        with patch.object(bridge, "latest", side_effect=lambda: bridge.choose([malformed])):
            result = bridge.resolve(self.cache)
        self.assertEqual(result["commit"], self.shas[0])
        self.assertTrue(result["warnings"])

    def test_two_client_install_rolls_back_second_write_failure(self):
        project = self.root/"project"; project.mkdir()
        original = Path.rename
        def fail_second(source, target):
            if ".claude" in Path(target).parts:
                raise OSError("second destination failure")
            return original(source, target)
        with patch.object(Path, "rename", fail_second):
            with self.assertRaises(OSError):
                installer.install(project, installer.CLIENTS, True)
        self.assertEqual(list(project.iterdir()), [])

    def test_install_failure_preserves_concurrent_edits(self):
        project = self.root/"project"; project.mkdir()
        original = Path.rename
        def fail_after_edit(source, target):
            if ".claude" in Path(target).parts:
                (project/".agents/skills"/installer.NAME/"SKILL.md").write_text("concurrent edit")
                raise OSError("second destination failure")
            return original(source, target)
        with patch.object(Path, "rename", fail_after_edit):
            with self.assertRaisesRegex(ValueError, "concurrent edits preserved"):
                installer.install(project, installer.CLIENTS, True)
        self.assertEqual((project/".agents/skills"/installer.NAME/"SKILL.md").read_text(), "concurrent edit")
        self.assertFalse((project/".claude").exists())


if __name__ == "__main__":
    unittest.main()
