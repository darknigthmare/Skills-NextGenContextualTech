"""Report local tool availability without launching engines, clients or installers."""
import argparse
import importlib.util
from pathlib import Path
import platform
import shutil
import sys
from toolkit_io import dumps, safe_path


def doctor(root=None):
    tools = {name: {"available": shutil.which(name) is not None, "execution_tested": False}
             for name in ("git", "node", "blender", "godot", "codex", "claude")}
    clients = {}
    if root is not None:
        root = safe_path(root)
        if not root.is_dir():
            raise ValueError("Expected project directory")
        for client, folder in (("codex", ".agents"), ("claude", ".claude")):
            target = root/folder/"skills"/"nextgen-contextual-tech"/"SKILL.md"
            try:
                found = safe_path(target).is_file()
            except ValueError:
                found = False
            clients[client] = {"entry_present": found, "activation_verified": False}
    return {"version": 1, "python": {"version": platform.python_version(), "supported": sys.version_info >= (3, 10)},
            "tools": tools, "pillow_available": importlib.util.find_spec("PIL") is not None,
            "clients": clients, "network_tested": False, "gpu_capabilities": "unknown",
            "notes": ["Availability is not successful execution or client activation.",
                      "The core scanner uses Python's standard library. Image comparisons optionally use Pillow."]}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path, nargs="?")
    a = p.parse_args()
    try:
        print(dumps(doctor(a.project)), end="")
    except (ValueError, OSError) as exc:
        p.error(str(exc))
