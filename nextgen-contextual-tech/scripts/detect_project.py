"""Read-only project detection. Manifest evidence is not runtime proof."""
import argparse
import json
import stat
from pathlib import Path

def detect(root):
    root = Path(root)
    if not root.is_dir():
        raise ValueError("root must be a directory")
    evidence = []
    for pattern, engine in [
        ("*.uproject", "Unreal"), ("project.godot", "Godot"),
        ("ProjectSettings/ProjectVersion.txt", "Unity"),
        ("Cargo.toml", "Rust"), ("CMakeLists.txt", "CMake"),
    ]:
        for p in root.glob(pattern):
            if p.is_file() and not p.is_symlink() and not any(parent.is_symlink() for parent in p.parents if parent != root and parent.is_relative_to(root)):
                evidence.append({"candidate": engine, "file": str(p.relative_to(root))})
    manifest = root / "package.json"
    if manifest.exists() or manifest.is_symlink():
        try:
            if not stat.S_ISREG(manifest.lstat().st_mode):
                raise ValueError("package.json is not a regular file")
            with manifest.open("rb") as stream:
                raw = stream.read(1_000_001)
            if len(raw) > 1_000_000:
                raise ValueError("package.json exceeds manifest byte limit")
            data = json.loads(raw.decode("utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("package.json must be an object")
            deps = {}
            for field in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
                value = data.get(field, {})
                if not isinstance(value, dict):
                    raise ValueError(field + " must be an object")
                deps.update(value)
            for name in ("three", "@babylonjs/core", "phaser", "pixi.js", "react", "vite",
                         "playcanvas", "@react-three/fiber", "cesium", "maplibre-gl"):
                if isinstance(deps.get(name), str):
                    evidence.append({"candidate": name, "file": "package.json", "declared_version": deps[name]})
        except (ValueError, OSError, TypeError) as exc:
            evidence.append({"error": str(exc), "file": "package.json"})
    return {"root": str(root), "evidence": evidence, "runtime_verified": False}

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error("root must be a directory")
    print(json.dumps(detect(args.root), indent=2))
