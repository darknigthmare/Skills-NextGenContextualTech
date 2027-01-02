"""Create or verify an integrity manifest for explicit local evidence files."""
import argparse
from pathlib import Path
import re
import sys
from toolkit_io import dumps, read_bytes, read_json, relative_path, sha256, write_new

MAX_FILES, MAX_BYTES = 256, 32 * 1024 * 1024
PRIVATE = re.compile(r"(^|/)(?:\.env(?:\..*)?|id_rsa|credentials[^/]*|secrets[^/]*)$|\.(?:pem|key|p12)$", re.I)


def build(root, paths, revision, commands=()):
    if not isinstance(revision, str) or not revision.strip() or len(revision) > 128:
        raise ValueError("An explicit revision identifier is required")
    if not isinstance(paths, (tuple, list)) or not 1 <= len(paths) <= MAX_FILES or len(set(paths)) != len(paths):
        raise ValueError("Expected a nonempty unique bounded file list")
    records, total = [], 0
    for name in sorted(paths):
        if PRIVATE.search(name):
            raise ValueError("Private key or environment files cannot be bundled")
        raw = read_bytes(relative_path(root, name), MAX_BYTES)
        total += len(raw)
        if total > MAX_BYTES:
            raise ValueError("Evidence bundle exceeds byte budget")
        records.append({"path": name, "bytes": len(raw), "sha256": sha256(raw)})
    if not isinstance(commands, (list, tuple)) or len(commands) > 64:
        raise ValueError("Too many recorded commands")
    for command in commands:
        if (not isinstance(command, dict) or set(command) != {"argv", "exit_code"} or
            not isinstance(command["argv"], list) or not 1 <= len(command["argv"]) <= 64 or
            any(not isinstance(x, str) or len(x) > 1024 for x in command["argv"]) or
            type(command["exit_code"]) is not int):
            raise ValueError("Commands require argv and a recorded integer exit_code")
    return {"version": 1, "revision": revision, "files": records, "commands": list(commands),
            "bytes": total, "provenance_authenticated": False,
            "note": "Digests detect changes to this supplied evidence; they do not attest its origin or benchmark validity."}


def verify(root, manifest):
    if not isinstance(manifest, dict) or type(manifest.get("version")) is not int or manifest["version"] != 1 or not isinstance(manifest.get("files"), list):
        raise ValueError("Expected evidence manifest version 1")
    for row in manifest["files"]:
        if (not isinstance(row, dict) or set(row) != {"path", "bytes", "sha256"} or
                not isinstance(row["path"], str) or type(row["bytes"]) is not int or not 0 <= row["bytes"] <= MAX_BYTES or
                not isinstance(row["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", row["sha256"])):
            raise ValueError("Malformed evidence file inventory")
    if type(manifest.get("bytes")) is not int:
        raise ValueError("Manifest byte total must be an integer")
    fresh = build(root, [r["path"] for r in manifest["files"]], manifest.get("revision"), manifest.get("commands", []))
    errors = []
    if fresh["files"] != manifest["files"] or fresh["bytes"] != manifest.get("bytes"):
        errors.append("Evidence contents, sizes or order differ from manifest")
    return {"status": "fail" if errors else "pass", "errors": errors,
            "checked_files": len(fresh["files"]), "provenance_authenticated": False}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    c = sub.add_parser("create")
    c.add_argument("root", type=Path); c.add_argument("manifest", type=Path)
    c.add_argument("--file", action="append", required=True)
    c.add_argument("--revision", required=True)
    c.add_argument("--commands", type=Path, help="JSON array of already executed argv/exit_code records; never executed here")
    v = sub.add_parser("verify")
    v.add_argument("root", type=Path); v.add_argument("manifest", type=Path)
    a = p.parse_args()
    try:
        if a.action == "create":
            data = build(a.root, a.file, a.revision, read_json(a.commands) if a.commands else [])
            write_new(a.manifest, dumps(data))
            print(dumps(data), end="")
        else:
            data = verify(a.root, read_json(a.manifest))
            print(dumps(data), end="")
            sys.exit(data["status"] != "pass")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        p.error(str(exc))
