"""List bounded monorepo project roots without reading or following dependencies."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path

from audit_technologies import SKIP

SKIP_DIRS = {item.casefold() for item in SKIP} | {"packages-cache", "third_party", "third-party", "externals", "deps", "venv"}
MARKERS = {"package.json", "project.godot", "cargo.toml", "cmakelists.txt", "pyproject.toml", "go.mod", ".nextgen.json"}


def discover(root, *, max_depth=8, max_directories=4000, max_entries=50000, max_projects=100):
    root = Path(root)
    if not root.is_dir() or root.is_symlink():
        raise ValueError("root must be a non-symlink directory")
    for key, value, lower, upper in (("max_depth", max_depth, 0, 64), ("max_directories", max_directories, 1, 100000),
                                     ("max_entries", max_entries, 1, 1000000), ("max_projects", max_projects, 1, 10000)):
        if type(value) is not int or not lower <= value <= upper:
            raise ValueError(f"{key} must be an integer between {lower} and {upper}")
    root = root.resolve()
    projects, skipped, pending, visited, inspected, limits = {}, Counter(), [(root, 0)], 0, 0, set()
    while pending and visited < max_directories and inspected < max_entries:
        directory, depth = pending.pop()
        visited += 1
        children, files = [], []
        try:
            with os.scandir(directory) as stream:
                for entry in stream:
                    if inspected >= max_entries:
                        limits.add("entry_budget")
                        break
                    inspected += 1
                    if entry.is_symlink():
                        skipped["symlink"] += 1
                    elif entry.is_dir(follow_symlinks=False):
                        if entry.name.startswith(".") or entry.name.casefold() in SKIP_DIRS:
                            skipped["excluded_directory"] += 1
                        elif depth >= max_depth:
                            limits.add("depth_budget")
                            skipped["depth"] += 1
                        else:
                            children.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False):
                        files.append(entry.name)
                    else:
                        skipped["non_regular"] += 1
        except OSError:
            skipped["unreadable_directory"] += 1
            continue
        for name in sorted(files):
            candidate = directory
            if name.casefold() not in MARKERS and not name.lower().endswith(".uproject"):
                if directory.name == "ProjectSettings" and name == "ProjectVersion.txt" and directory != root:
                    candidate = directory.parent
                else:
                    continue
            relative = candidate.relative_to(root).as_posix()
            if relative not in projects and len(projects) >= max_projects:
                limits.add("project_budget")
                continue
            projects.setdefault(relative, []).append((directory / name).relative_to(root).as_posix())
        pending.extend((child, depth + 1) for child in sorted(children, reverse=True))
    if pending and visited >= max_directories:
        limits.add("directory_budget")
    if pending and inspected >= max_entries:
        limits.add("entry_budget")
    return {"schema_version": 1, "root": str(root), "projects": [
                {"relative_root": key, "root": str(root / key), "markers": sorted(value),
                 "config_scope": "Only this root's .nextgen.json; no ancestor inheritance"}
                for key, value in sorted(projects.items())],
            "coverage": {"visited_directories": visited, "inspected_entries": inspected,
                         "limits": sorted(limits), "incomplete": bool(limits or skipped["unreadable_directory"]),
                         "skipped": dict(skipped), "max_depth": max_depth},
            "runtime_verified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--max-depth", type=int, default=8)
    parser.add_argument("--max-directories", type=int, default=4000)
    parser.add_argument("--max-entries", type=int, default=50000)
    parser.add_argument("--max-projects", type=int, default=100)
    args = parser.parse_args()
    try:
        print(json.dumps(discover(args.root, max_depth=args.max_depth, max_directories=args.max_directories,
                                  max_entries=args.max_entries, max_projects=args.max_projects), indent=2))
    except ValueError as exc:
        parser.error(str(exc))
