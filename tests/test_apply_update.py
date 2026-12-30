import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "nextgen-contextual-tech/scripts"))
from apply_update import apply_update
from plan_update import inventory
from stage_update import stage


class UpdateIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.old = base / "old"
        self.new = base / "new"
        self.installed = base / "nextgen-contextual-tech"
        self.output = base / "staged"
        for root in (self.old, self.new, self.installed):
            root.mkdir()
            (root / "assets").mkdir()
            (root / "assets/technology-registry.json").write_text('{"entries":[]}')
            (root / "SKILL.md").write_text(
                "---\nname: nextgen-contextual-tech\ndescription: Test skill\n---\n"
            )
            (root / "replace.txt").write_text("old")
            (root / "local.txt").write_text("base")
            (root / "remove.txt").write_text("old")
        (self.installed / "local.txt").write_text("custom")
        (self.installed / "user.txt").write_text("preserved")
        (self.new / "replace.txt").write_text("new")
        (self.new / "new.txt").write_text("new")
        (self.new / "remove.txt").unlink()

    def test_stage_preserves_original_and_customizations(self):
        before = inventory(self.installed)
        stage(self.old, self.installed, self.new, self.output)
        self.assertEqual(inventory(self.installed), before)
        self.assertEqual((self.output / "replace.txt").read_text(), "new")
        self.assertEqual((self.output / "local.txt").read_text(), "custom")
        self.assertEqual((self.output / "user.txt").read_text(), "preserved")
        self.assertFalse((self.output / "remove.txt").exists())

    def test_stage_conflict(self):
        (self.new / "local.txt").write_text("upstream edit")
        with self.assertRaises(ValueError):
            stage(self.old, self.installed, self.new, self.output)
        self.assertFalse(self.output.exists())

    def test_apply_and_backup(self):
        before = inventory(self.installed)
        result = apply_update(self.old, self.installed, self.new)
        self.assertTrue(result["verified"])
        self.assertEqual(inventory(result["backup"]), before)
        self.assertEqual((self.installed / "local.txt").read_text(), "custom")
        self.assertEqual((self.installed / "replace.txt").read_text(), "new")
        self.assertFalse((self.installed / "remove.txt").exists())

    def test_invalid_staged_skill_is_not_promoted(self):
        before = inventory(self.installed)
        (self.new / "SKILL.md").write_text("broken")
        with self.assertRaises(ValueError):
            apply_update(self.old, self.installed, self.new)
        self.assertEqual(inventory(self.installed), before)

    def test_failed_rename_restores_original(self):
        before = inventory(self.installed)
        real_rename = Path.rename
        def fail_promote(path, dest):
            if path.name == self.installed.name and dest == self.installed:
                raise OSError("injected promotion failure")
            return real_rename(path, dest)
        with patch.object(Path, "rename", fail_promote):
            with self.assertRaisesRegex(RuntimeError, "original restored"):
                apply_update(self.old, self.installed, self.new)
        self.assertEqual(inventory(self.installed), before)

    def test_failed_post_promotion_verification_restores_original(self):
        before = inventory(self.installed)
        real_inventory = inventory
        def fail_final(path):
            if Path(path) == self.installed:
                # First snapshot and pre-promotion check succeed.
                if (self.installed / "replace.txt").read_text() == "new":
                    raise ValueError("injected final verification failure")
            return real_inventory(path)
        with patch("apply_update.inventory", side_effect=fail_final):
            with self.assertRaisesRegex(RuntimeError, "original restored"):
                apply_update(self.old, self.installed, self.new)
        self.assertEqual(inventory(self.installed), before)
        recovery = list(self.installed.parent.glob(".nextgen-update-*/rejected"))
        self.assertEqual(len(recovery), 1)
        self.assertEqual((recovery[0] / "replace.txt").read_text(), "new")

    def test_reject_symlink(self):
        link = self.new / "link.txt"
        try:
            link.symlink_to(self.old / "replace.txt")
        except OSError:
            self.skipTest("symlinks not available")
        with self.assertRaises(ValueError):
            stage(self.old, self.installed, self.new, self.output)

    def test_reject_overlapping_snapshots(self):
        with self.assertRaises(ValueError):
            apply_update(self.installed, self.installed, self.new)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO unavailable")
    def test_reject_special_file(self):
        os.mkfifo(self.new / "fifo")
        with self.assertRaises(ValueError):
            stage(self.old, self.installed, self.new, self.output)
