import importlib.util
import tempfile
import unittest
from pathlib import Path
spec = importlib.util.spec_from_file_location("installer", Path(__file__).resolve().parents[1] / "nextgen-contextual-tech/scripts/install.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)

class InstallTests(unittest.TestCase):
    def test_both_agents_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            for agent in ("codex", "claude"):
                target = installer.install(d, agent)
                self.assertTrue((target / "SKILL.md").is_file())
                self.assertTrue((target / "references/catalog.md").is_file())
                with self.assertRaises(FileExistsError):
                    installer.install(d, agent)
