"""Bounded, local-only IO shared by the optional toolkit. No project execution."""
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import stat
import tempfile

MAX_JSON = 8 * 1024 * 1024


def safe_path(path):
    path = Path(os.path.abspath(path))
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError("Symlink paths are not supported")
    return path


def relative_path(root, name):
    if not isinstance(name, str) or not name or "\\" in name or ":" in name:
        raise ValueError("Expected a portable relative path")
    p = PurePosixPath(name)
    if p.is_absolute() or any(x in ("", ".", "..") for x in name.split("/")):
        raise ValueError("Path escapes its declared root")
    return safe_path(safe_path(root).joinpath(*p.parts))


def read_bytes(path, limit=MAX_JSON):
    path = safe_path(path)
    mode = path.stat()
    if not stat.S_ISREG(mode.st_mode) or mode.st_size > limit:
        raise ValueError("Expected a bounded regular file")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError("File grew beyond limit")
    return data


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key: " + key)
        result[key] = value
    return result


def json_value(data, depth=0):
    if depth > 64:
        raise ValueError("JSON is too deeply nested")
    if isinstance(data, float) and not math.isfinite(data):
        raise ValueError("Nonfinite JSON number")
    if isinstance(data, dict):
        for value in data.values():
            json_value(value, depth + 1)
    elif isinstance(data, list):
        for value in data:
            json_value(value, depth + 1)
    return data


def parse_json(raw):
    try:
        return json_value(json.loads(raw, object_pairs_hook=_pairs))
    except (RecursionError, UnicodeError) as exc:
        raise ValueError("Invalid JSON encoding or depth") from exc


def read_json(path, limit=MAX_JSON):
    return parse_json(read_bytes(path, limit))


def dumps(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"


def write_new(path, data):
    """Publish a new artifact; never replace an existing path, even a symlink."""
    path = safe_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = data.encode("utf-8") if isinstance(data, str) else data
    with path.open("xb") as f:
        f.write(data)
    return path


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def atomic_json(path, data):
    path = safe_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as f:
            name = f.name
            f.write(dumps(data))
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)
