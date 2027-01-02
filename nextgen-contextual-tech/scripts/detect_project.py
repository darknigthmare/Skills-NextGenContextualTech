"""Read-only project detection. Manifest evidence is not runtime proof."""
import argparse
import json
import os
import re
import stat
from pathlib import Path
try:
    import tomllib
except ImportError:  # Python 3.10 remains supported for the core workflow.
    tomllib = None

MAX_MANIFEST_BYTES = 1_000_000


def _read(root, relative):
    path = root / relative
    if any(parent.is_symlink() for parent in path.parents if parent.is_relative_to(root)) or not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f"{relative} is not a regular file in the project root")
    with path.open("rb") as stream:
        raw = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ValueError(f"{relative} exceeds manifest byte limit")
    return raw.decode("utf-8-sig")


def _json(root, relative):
    data = json.loads(_read(root, relative))
    if not isinstance(data, dict):
        raise ValueError(f"{relative} must be an object")
    return data


def detect(root):
    root = Path(root)
    if not root.is_dir():
        raise ValueError("root must be a directory")
    evidence, pipelines, errors = [], [], []
    manifest_count = 0
    unreal, directory_limited = [], False
    try:
        with os.scandir(root) as entries:
            for index, entry in enumerate(entries):
                if index >= 4096:
                    directory_limited = True
                    break
                if entry.name.endswith(".uproject") and entry.is_file(follow_symlinks=False):
                    unreal.append(Path(entry.path))
    except OSError as exc:
        errors.append({"file": ".", "error": str(exc)})
        directory_limited = True
    for pattern, engine in [
        ("*.uproject", "Unreal"), ("project.godot", "Godot"),
        ("ProjectSettings/ProjectVersion.txt", "Unity"),
        ("Cargo.toml", "Rust"), ("CMakeLists.txt", "CMake"),
    ]:
        for p in sorted(unreal) if pattern == "*.uproject" else [root / pattern]:
            if manifest_count >= 32:
                break
            if p.is_file() and not p.is_symlink() and not any(parent.is_symlink() for parent in p.parents if parent != root and parent.is_relative_to(root)):
                manifest_count += 1
                relative = p.relative_to(root).as_posix()
                row = {"candidate": engine, "file": relative, "evidence_kind": "declared_manifest"}
                evidence.append(row)
                try:
                    if engine == "Unreal":
                        data = _json(root, relative)
                        association = data.get("EngineAssociation")
                        if isinstance(association, str) and len(association) <= 256:
                            row["declared_engine_association"] = association
                            if re.fullmatch(r"\d+(?:\.\d+){1,3}", association):
                                row["declared_version"] = association
                    elif engine == "Unity":
                        text = _read(root, relative)
                        match = re.search(r"(?m)^m_EditorVersion:\s*([^\s]+)", text)
                        if match:
                            row["declared_version"] = match.group(1)[:128]
                    elif engine == "Godot":
                        text = _read(root, relative)
                        match = re.search(r'(?m)^config/features\s*=\s*PackedStringArray\(\s*"(\d+(?:\.\d+){1,3})"', text)
                        if match:
                            row["declared_version"] = match.group(1)
                        section = None
                        for line_no, line in enumerate(text.splitlines(), 1):
                            heading = re.fullmatch(r"\s*\[([^]]+)\]\s*", line)
                            if heading:
                                section = heading.group(1)
                            match = re.fullmatch(r'\s*(renderer/rendering_method(?:\.mobile)?)\s*=\s*"([^"\n]{1,128})"\s*', line)
                            if section == "rendering" and match and len(pipelines) < 128:
                                pipelines.append({"engine": "Godot", "file": relative, "line": line_no,
                                                  "setting": match.group(1), "value": match.group(2),
                                                  "evidence_kind": "declared_renderer_setting"})
                    elif engine == "Rust":
                        if tomllib is None:
                            row["version_detection"] = "unavailable_without_standard_library_toml_reader"
                            continue
                        data = tomllib.loads(_read(root, relative))
                        rust_version = data.get("package", {}).get("rust-version")
                        if isinstance(rust_version, str):
                            row["declared_version"] = rust_version[:128]
                            row["version_meaning"] = "minimum declared Rust compiler version"
                        for name in ("bevy", "wgpu"):
                            dependency = data.get("dependencies", {}).get(name)
                            version = dependency.get("version") if isinstance(dependency, dict) else dependency
                            if isinstance(version, str):
                                pipelines.append({"engine": "Rust", "candidate": name, "file": relative,
                                                  "declared_version": version[:256], "evidence_kind": "declared_dependency"})
                except (ValueError, OSError, UnicodeError, TypeError, AttributeError, RecursionError) as exc:
                    errors.append({"file": relative, "error": str(exc)})
    manifest = root / "package.json"
    if manifest.exists() or manifest.is_symlink():
        try:
            data = _json(root, "package.json")
            deps = {}
            for field in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
                value = data.get(field, {})
                if not isinstance(value, dict):
                    raise ValueError(field + " must be an object")
                deps.update(value)
            for name in ("three", "@babylonjs/core", "phaser", "pixi.js", "react", "vite",
                         "playcanvas", "@react-three/fiber", "cesium", "maplibre-gl"):
                if isinstance(deps.get(name), str):
                    evidence.append({"candidate": name, "file": "package.json", "declared_version": deps[name][:256],
                                     "evidence_kind": "declared_dependency"})
        except (ValueError, OSError, TypeError, UnicodeError, RecursionError) as exc:
            evidence.append({"error": str(exc), "file": "package.json"})
    for relative in ("Packages/manifest.json", "Config/DefaultEngine.ini"):
        path = root / relative
        if not (path.exists() or path.is_symlink()):
            continue
        try:
            if relative.endswith(".json"):
                data = _json(root, relative)
                deps = data.get("dependencies", {})
                if not isinstance(deps, dict):
                    raise ValueError("dependencies must be an object")
                for name, label in (("com.unity.render-pipelines.universal", "URP"),
                                    ("com.unity.render-pipelines.high-definition", "HDRP")):
                    if isinstance(deps.get(name), str):
                        pipelines.append({"engine": "Unity", "candidate": label, "package": name, "file": relative,
                                          "declared_version": deps[name][:256], "evidence_kind": "declared_pipeline_dependency"})
            else:
                for line_no, line in enumerate(_read(root, relative).splitlines(), 1):
                    match = re.fullmatch(r"\s*(DefaultGraphicsRHI|r\.DynamicGlobalIlluminationMethod|r\.ReflectionMethod|r\.RayTracing)\s*=\s*([^;\r\n]{1,128})\s*", line)
                    if match and len(pipelines) < 128:
                        pipelines.append({"engine": "Unreal", "file": relative, "line": line_no,
                                          "setting": match.group(1), "value": match.group(2).strip(),
                                          "evidence_kind": "declared_renderer_setting"})
        except (ValueError, OSError, UnicodeError, TypeError, RecursionError) as exc:
            errors.append({"file": relative, "error": str(exc)})
    return {"root": str(root), "evidence": evidence, "pipeline_evidence": pipelines[:128], "manifest_errors": errors,
            "scope": {"manifest_limit": 32, "manifest_byte_limit": MAX_MANIFEST_BYTES, "directory_entry_limit": 4096,
                      "limited": directory_limited or manifest_count >= 32 or len(pipelines) >= 128},
            "interpretation": "Manifest versions, packages and renderer settings are declarations; verify the installed version and active pipeline at runtime.",
            "runtime_verified": False}

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error("root must be a directory")
    print(json.dumps(detect(args.root), indent=2))
