"""Build reproducible skill ZIPs and verify them without extracting or running code."""
import argparse
import io
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import zipfile
from toolkit_io import dumps, parse_json, read_bytes, relative_path, safe_path, sha256, write_new

NAME = "nextgen-contextual-tech"
MANIFEST = "PACKAGE-MANIFEST.json"
LIMIT, MAX_FILES = 32 * 1024 * 1024, 1024
ALLOWED = {".md", ".py", ".mjs", ".json", ".yaml", ".yml", ".gd", ".txt"}


def valid_name(name):
    if not isinstance(name, str) or not name or len(name) > 240:
        raise ValueError("Invalid package path")
    if any(not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", part) for part in name.split("/")):
        raise ValueError("Invalid package path")
    if name != "SKILL.md" and (name.split("/")[0] not in {"scripts", "references", "assets", "agents"} or PurePosixPath(name).suffix not in ALLOWED):
        raise ValueError("Unexpected skill payload type")
    return name


def payload(root):
    root = safe_path(root)
    if root.name != NAME or not root.is_dir():
        raise ValueError("Expected the canonical skill directory")
    result, total, seen, pending = {}, 0, 0, [root]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                seen += 1
                if seen > 4096:
                    raise ValueError("Package traversal budget exceeded")
                if entry.name == "__pycache__" or Path(entry.name).suffix in {".pyc", ".pyo"}:
                    continue
                path = Path(entry.path)
                if entry.is_symlink():
                    raise ValueError("Symlink in skill payload")
                if entry.is_dir(follow_symlinks=False):
                    pending.append(path); continue
                name = valid_name(path.relative_to(root).as_posix())
                data = read_bytes(path, LIMIT)
                total += len(data)
                if total > LIMIT or len(result) >= MAX_FILES:
                    raise ValueError("Package budget exceeded")
                result[name] = data
    if not {"SKILL.md", "scripts/report.py", "assets/technology-registry.json"}.issubset(result):
        raise ValueError("Incomplete skill")
    return dict(sorted(result.items()))


def build(root, revision):
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}|working-tree", revision):
        raise ValueError("Use a full revision or working-tree")
    files = payload(root)
    manifest = {"format": 1, "skill": NAME, "revision": revision,
                "files": [{"path": n, "bytes": len(b), "sha256": sha256(b)} for n, b in files.items()],
                "signature_verified": False}
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, data in [(MANIFEST, dumps(manifest).encode("utf-8")), *[(NAME + "/" + n, b) for n, b in files.items()]]:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, data)
    return output.getvalue()


def verify(raw):
    if len(raw) > LIMIT + 2 * 1024 * 1024:
        raise ValueError("ZIP exceeds byte budget")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            names = [e.filename for e in entries]
            if not 2 <= len(entries) <= MAX_FILES + 1 or len(names) != len(set(names)) or MANIFEST not in names:
                raise ValueError("Duplicate, missing or excessive ZIP entries")
            if sum(e.file_size for e in entries) > LIMIT + 1024 * 1024:
                raise ValueError("Expanded ZIP exceeds budget")
            for e in entries:
                if e.flag_bits & 1 or e.is_dir() or stat.S_ISLNK(e.external_attr >> 16):
                    raise ValueError("Unsupported ZIP entry")
                if e.filename != MANIFEST:
                    if not e.filename.startswith(NAME + "/"):
                        raise ValueError("Wrong package root")
                    valid_name(e.filename[len(NAME) + 1:])
            if archive.getinfo(MANIFEST).file_size > 1024 * 1024:
                raise ValueError("Manifest exceeds budget")
            m = parse_json(archive.read(MANIFEST))
            if (not isinstance(m, dict) or type(m.get("format")) is not int or m["format"] != 1 or
                    m.get("skill") != NAME or not isinstance(m.get("files"), list) or
                    not isinstance(m.get("revision"), str) or not re.fullmatch(r"[0-9a-f]{40}|working-tree", m["revision"])):
                raise ValueError("Invalid package manifest")
            expected = {}
            for row in m["files"]:
                if (not isinstance(row, dict) or set(row) != {"path", "bytes", "sha256"} or
                        type(row["bytes"]) is not int or not 0 <= row["bytes"] <= LIMIT or
                        not isinstance(row["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", row["sha256"])):
                    raise ValueError("Malformed package file inventory")
                name = valid_name(row["path"])
                if name in expected:
                    raise ValueError("Duplicate manifest path")
                expected[name] = row
            actual = {name[len(NAME)+1:] for name in names if name != MANIFEST}
            if actual != set(expected) or not {"SKILL.md", "scripts/report.py", "assets/technology-registry.json"}.issubset(actual):
                raise ValueError("Manifest inventory mismatch")
            for name in sorted(actual):
                content = archive.read(NAME + "/" + name)
                if expected[name].get("bytes") != len(content) or expected[name].get("sha256") != sha256(content):
                    raise ValueError("Package content mismatch: " + name)
            return {"status": "pass", "skill": NAME, "revision": m.get("revision"), "files": len(actual),
                    "sha256": sha256(raw), "extracted": False, "signature_verified": False}
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, KeyError, TypeError) as exc:
        raise ValueError("Invalid ZIP: " + str(exc)) from exc


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    b = sub.add_parser("build"); b.add_argument("skill", type=Path); b.add_argument("output", type=Path)
    b.add_argument("--revision", default="working-tree")
    v = sub.add_parser("verify"); v.add_argument("archive", type=Path)
    a = p.parse_args()
    try:
        if a.action == "build":
            raw = build(a.skill, a.revision)
            result = verify(raw)
            write_new(a.output, raw)
        else:
            result = verify(read_bytes(a.archive, LIMIT + 2 * 1024 * 1024))
        print(dumps(result), end="")
    except (ValueError, OSError) as exc:
        p.error(str(exc))
