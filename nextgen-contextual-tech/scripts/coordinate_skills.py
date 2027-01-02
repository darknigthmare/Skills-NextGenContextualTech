"""Build a scoped collaboration plan; never install or execute another skill."""
import argparse
from pathlib import Path
import re
from toolkit_io import dumps, safe_path, read_bytes, sha256

ROLES = {
    "fidelity": {"aliases": ("fidelity-followers", "skills-fidelityfollowers"), "purpose": "Review references, scale, silhouettes and protected project identity", "after": []},
    "level-design": {"aliases": ("level-design-master", "leveldesignmaster", "skills-leveldesignmaster"), "purpose": "Review traversal, encounter spacing and density before content reduction", "after": ["fidelity"]},
    "sprites": {"aliases": ("agent-sprite-forge",), "purpose": "Review sprite sources, atlases and animation coverage for 2D assets", "after": ["fidelity"]},
    "story": {"aliases": ("quest-storymakers", "skills-quest-storymakers"), "purpose": "Review simulation and quest state consequences", "after": ["level-design"]},
    "geospatial": {"aliases": ("earth-centralisation", "earth-centralisations"), "purpose": "Review shared coordinates, precision and geographic data provenance", "after": []},
}


def plan(root, roles):
    root = safe_path(root)
    if not root.is_dir() or not roles or any(r not in ROLES for r in roles):
        raise ValueError("Expected a project and supported roles")
    installed = {}
    for folder in (".agents", ".claude"):
        parent = safe_path(root/folder/"skills")
        if not parent.is_dir():
            continue
        entries = []
        for entry in parent.iterdir():
            if len(entries) >= 256:
                raise ValueError("Skill directory exceeds discovery budget")
            entries.append(entry)
        for entry in sorted(entries):
            if entry.is_symlink() or not entry.is_dir():
                continue
            path = entry/"SKILL.md"
            if not path.is_file() or path.is_symlink():
                continue
            raw = read_bytes(path, 256 * 1024)
            text = raw.decode("utf-8")
            parts = text.split("---", 2)
            name = re.search(r"(?m)^name:\s*([a-z0-9-]+)\s*$", parts[1] if text.startswith("---") and len(parts) == 3 else "")
            if name:
                installed.setdefault(name[1], []).append({"path": path.relative_to(root).as_posix(), "sha256": sha256(raw)})
    needed = set(roles)
    def add(role):
        for dep in ROLES[role]["after"]:
            needed.add(dep); add(dep)
    for role in roles:
        add(role)
    ordered = []
    while needed:
        available = sorted(r for r in needed if not any(d in needed for d in ROLES[r]["after"]))
        if not available:
            raise ValueError("Collaboration dependency cycle")
        for role in available:
            matches = [p for alias in ROLES[role]["aliases"] for p in installed.get(alias, [])]
            sources = [p["path"] for p in matches]
            conflicts = len({p["sha256"] for p in matches}) > 1
            ordered.append({"role": role, "purpose": ROLES[role]["purpose"], "after": ROLES[role]["after"],
                            "installed_paths": sources, "variants": matches, "review_conflict": conflicts,
                            "status": "review_conflict" if conflicts else "available_for_review" if sources else "manual_review_or_missing_skill",
                            "activation_verified": False})
            needed.remove(role)
    return {"version": 1, "plan": ordered, "executed": False,
            "instructions": "Read installed skills only when relevant and authorized. Preserve their local instructions. Missing skills do not authorize an install."}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    p.add_argument("--role", action="append", choices=sorted(ROLES), required=True)
    a = p.parse_args()
    try:
        print(dumps(plan(a.project, a.role)), end="")
    except (ValueError, OSError, UnicodeError, IndexError) as exc:
        p.error(str(exc))
