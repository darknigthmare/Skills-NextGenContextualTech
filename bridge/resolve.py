"""Resolve a validated central skill snapshot without executing downloaded code."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid
from urllib.request import Request, urlopen

REPO = "darknigthmare/Skills-NextGenContextualTech"
REMOTE = "https://github.com/" + REPO + ".git"
NAME = "nextgen-contextual-tech"
CACHE = Path.home() / ".cache" / NAME
RUNS = ("https://api.github.com/repos/" + REPO +
        "/actions/workflows/validate.yml/runs?branch=main&event=push&status=success&per_page=10")
REQUIRED = {"SKILL.md", "assets/technology-registry.json", "scripts/report.py"}
LIMIT = 16 * 1024 * 1024


def revision(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{40}", value):
        raise ValueError("Invalid commit identifier")
    return value


def choose(runs):
    if not isinstance(runs, list) or len(runs) > 100:
        raise ValueError("Invalid validation run list")
    valid = [r for r in runs if isinstance(r, dict) and type(r.get("run_number")) is int]
    for run in sorted(valid, key=lambda row: row["run_number"], reverse=True):
        if (run.get("event") == "push" and run.get("head_branch") == "main"
                and run.get("conclusion") == "success" and run.get("status") == "completed"
                and run.get("path") == ".github/workflows/validate.yml"
                and isinstance(run.get("head_repository"), dict)
                and run["head_repository"].get("full_name") == REPO):
            try:
                return revision(run.get("head_sha"))
            except ValueError:
                continue
    raise ValueError("No matching successful validation run")


def latest():
    req = Request(RUNS, headers={"Accept": "application/vnd.github+json",
                                 "User-Agent": "nextgen-skill-resolver"})
    with urlopen(req, timeout=12) as res:
        return choose(json.loads(res.read(2_000_000))["workflow_runs"])


def git(repo, *args):
    env = {k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="https")
    return subprocess.run(["git", "-c", "core.hooksPath=" + os.devnull, *args],
                          cwd=repo, env=env, check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=75).stdout


def export(repo, sha, dest):
    """Read blobs only. No symlinks, submodules, filters, hooks or checkout."""
    prefix = NAME + "/"
    rows = git(repo, "ls-tree", "-rlz", revision(sha), "--", NAME).split(b"\x00")
    total = 0
    if len(rows) > 1025:
        raise ValueError("Too many files")
    for row in filter(None, rows):
        meta, name = row.decode("utf-8").split("\t", 1)
        mode, kind, oid, size = meta.split()
        if (not name.startswith(prefix) or mode not in {"100644", "100755"} or kind != "blob"
                or any(not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", part)
                       for part in name.split("/"))):
            raise ValueError("Unsupported Git entry")
        total += int(size)
        if total > LIMIT:
            raise ValueError("Skill exceeds size limit")
        path = dest / name[len(prefix):]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(git(repo, "cat-file", "blob", revision(oid)))


def inventory(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Invalid skill directory")
    result, total, visited = {}, 0, 0
    for p in root.rglob("*"):
        visited += 1
        if visited > 4096:
            raise ValueError("Cache entry traversal budget exceeded")
        if p.is_symlink():
            raise ValueError("Symlink in cache")
        if p.is_dir():
            continue
        if not p.is_file():
            raise ValueError("Invalid cache entry")
        total += p.stat().st_size
        if total > LIMIT or len(result) >= 1024:
            raise ValueError("Cache limits exceeded")
        result[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    if not REQUIRED.issubset(result):
        raise ValueError("Incomplete snapshot")
    return result


def checked(cache, item):
    folder = cache / revision(item["sha"])
    if folder.is_symlink() or inventory(folder / NAME) != item["files"]:
        raise ValueError("Cache integrity mismatch")
    return folder / NAME


def download(cache, sha):
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        temp = Path(tmp)
        git(temp, "init", "--bare", "--template=", "repo")
        repo = temp / "repo"
        git(repo, "-c", "fetch.fsckObjects=true", "fetch", "--no-tags", "--depth=1", REMOTE, revision(sha))
        if git(repo, "rev-parse", "FETCH_HEAD").decode().strip() != sha:
            raise ValueError("Unexpected upstream revision")
        stage = temp / "snapshot"
        export(repo, sha, stage / NAME)
        item = {"sha": sha, "files": inventory(stage / NAME)}
        target = cache / sha
        if target.is_symlink():
            raise ValueError("Unsafe target")
        if not target.exists():
            stage.rename(target)
        checked(cache, item)
        return item


def safe_path(path):
    path = Path(os.path.abspath(path))
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("Symlink ancestor is not allowed")
    return path


def read_json(path, limit=1024 * 1024):
    path = safe_path(path)
    if not path.is_file() or path.stat().st_size > limit:
        raise ValueError("Invalid or oversized metadata file")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Metadata grew beyond limit")
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate metadata key")
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=pairs)


def history_at(cache):
    index = cache / "versions.json"
    history = read_json(index) if index.exists() else []
    if not isinstance(history, list) or len(history) > 64:
        raise ValueError("Invalid cache history")
    seen = set()
    for item in history:
        if not isinstance(item, dict) or set(item) != {"sha", "files"}:
            raise ValueError("Invalid history entry")
        sha = revision(item["sha"])
        if sha in seen or not isinstance(item["files"], dict) or len(item["files"]) > 1024:
            raise ValueError("Duplicate or invalid history entry")
        seen.add(sha)
        for path, digest in item["files"].items():
            if (not path or any(not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", part) for part in path.split("/"))
                    or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
                raise ValueError("Invalid history file inventory")
    return history


@contextmanager
def cache_lock(cache, wait_seconds=0):
    """Cooperating processes only; never remove a lock merely because it is old."""
    if not isinstance(wait_seconds, (int, float)) or not 0 <= wait_seconds <= 10:
        raise ValueError("Lock wait must be 0..10 seconds")
    cache = safe_path(cache)
    cache.mkdir(parents=True, mode=0o700, exist_ok=True)
    lock = cache / ".nextgen-cache.lock"
    deadline, token = time.monotonic() + wait_seconds, uuid.uuid4().hex
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise ValueError("Cache is locked by another process; retry after it finishes. Stale locks require manual inspection.")
            time.sleep(min(0.1, max(0, deadline - time.monotonic())))
    try:
        with os.fdopen(fd, "w") as f:
            json.dump({"version": 1, "pid": os.getpid(), "token": token}, f)
            f.flush(); os.fsync(f.fileno())
        yield cache
    finally:
        try:
            if read_json(lock, 4096).get("token") == token:
                lock.unlink()
        except (OSError, ValueError, TypeError, AttributeError):
            pass


def _resolve(cache, offline=False, rollback=False, pin=None):
    if cache.is_symlink():
        raise ValueError("Use a private cache directory")
    cache.mkdir(parents=True, mode=0o700, exist_ok=True)
    index = cache / "versions.json"
    if index.is_symlink():
        raise ValueError("Invalid cache index")
    history = history_at(cache)
    warnings = []
    selected = None
    if pin:
        revision(pin)
    if not offline and not rollback:
        try:
            sha = pin or latest()
            selected = next((e for e in history if e["sha"] == sha), None)
            if selected is None:
                selected = download(cache, sha)
            checked(cache, selected)
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as err:
            if pin:
                raise
            selected = None
            warnings.append("Remote unavailable or invalid: " + type(err).__name__)
    if selected is None:
        for item in history[1:] if rollback else history:
            try:
                if pin and item["sha"] != pin:
                    continue
                checked(cache, item)
                selected = item
                break
            except (OSError, KeyError, ValueError, TypeError):
                warnings.append("Ignored a damaged cache entry")
    if not selected:
        raise ValueError("No verified cache available for this selection")
    path = checked(cache, selected)
    if not offline and (not history or selected != history[0]):
        history = [selected] + [e for e in history if e["sha"] != selected["sha"]]
        with tempfile.NamedTemporaryFile(mode="w", dir=cache, delete=False, encoding="utf-8") as f:
            json.dump(history[:8], f)
        os.replace(f.name, index)
    return {"commit": selected["sha"], "skill": str(path / "SKILL.md"),
            "mode": "rollback" if rollback else "cache" if offline or warnings else "pin" if pin else "validated",
            "warnings": warnings}


def read_session(path):
    data = read_json(path)
    if (not isinstance(data, dict) or set(data) != {"version", "repository", "commit", "files"}
            or data["version"] != 1 or data["repository"] != REPO or not isinstance(data["files"], dict)):
        raise ValueError("Invalid session lockfile")
    revision(data["commit"])
    return data


def resolve(cache, offline=False, rollback=False, pin=None, session=None, wait_seconds=0):
    if rollback and (pin or session):
        raise ValueError("Rollback cannot change a pinned session")
    session = safe_path(session) if session is not None else None
    with cache_lock(cache, wait_seconds) as cache:
        locked = read_session(session) if session and session.exists() else None
        if locked and pin and pin != locked["commit"]:
            raise ValueError("Pin differs from reviewed session lock")
        result = _resolve(cache, offline, rollback, locked["commit"] if locked else pin)
        if session is not None:
            files = inventory(Path(result["skill"]).parent)
            if locked and files != locked["files"]:
                raise ValueError("Session inventory mismatch")
            if locked is None:
                data = {"version": 1, "repository": REPO, "commit": result["commit"], "files": files}
                session.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with session.open("x", encoding="utf-8") as f:
                        json.dump(data, f, sort_keys=True, indent=2)
                        f.flush(); os.fsync(f.fileno())
                except FileExistsError:
                    if read_session(session) != data:
                        raise ValueError("Another process selected a different session revision")
            result["session_lock"] = str(session)
            result["selection_mode"] = result["mode"]
            result["mode"] = "session-pinned"
        return result


def cache_status(cache, session_locks=()):
    cache = safe_path(cache)
    history = history_at(cache)
    if len(session_locks) > 64:
        raise ValueError("Too many session locks")
    protected = {e["sha"] for e in history[:2]}
    for lock in session_locks:
        protected.add(read_session(lock)["commit"])
    rows = []
    for item in history:
        try:
            folder = checked(cache, item)
            size = sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())
            integrity = "pass"
            # Only the exported skill directory is managed. Never remove sidecar files.
            prunable = all(p.name == NAME for p in folder.parent.iterdir())
        except (OSError, ValueError, TypeError, KeyError):
            size, integrity, prunable = None, "fail", False
        rows.append({"commit": item["sha"], "integrity": integrity, "bytes": size,
                     "protected": item["sha"] in protected, "prunable": prunable})
    return {"version": 1, "entries": rows, "protected_commits": sorted(protected),
            "unindexed_directories": "not traversed or deleted"}


def prune(cache, session_locks=(), apply=False):
    """Preview by default. Keep current/previous/explicit session locks; ignore unindexed directories."""
    with cache_lock(cache) as cache:
        status = cache_status(cache, session_locks)
        remove = [r["commit"] for r in status["entries"] if not r["protected"] and r["integrity"] == "pass" and r["prunable"]]
        result = {"remove": remove, "protected_commits": status["protected_commits"], "applied": False}
        if not apply or not remove:
            return result
        history = history_at(cache)
        # Move only verified indexed snapshots into a private quarantine first.
        # Roll back moves if history publication fails. Never follow symlinks.
        with tempfile.TemporaryDirectory(dir=cache, prefix=".prune-") as temp:
            moved = []
            try:
                for sha in remove:
                    checked(cache, next(e for e in history if e["sha"] == sha))
                    if any(p.name != NAME for p in (cache/sha).iterdir()):
                        raise ValueError("Snapshot acquired unmanaged sidecar files; purge cancelled")
                    (cache/sha).rename(Path(temp)/sha); moved.append(sha)
                with tempfile.NamedTemporaryFile(mode="w", dir=cache, delete=False, encoding="utf-8") as f:
                    json.dump([e for e in history if e["sha"] not in remove], f)
                    f.flush(); os.fsync(f.fileno())
                try:
                    os.replace(f.name, cache/"versions.json")
                finally:
                    if os.path.exists(f.name):
                        os.unlink(f.name)
            except BaseException:
                for sha in reversed(moved):
                    (Path(temp)/sha).rename(cache/sha)
                raise
            result["applied"] = True
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true")
    mode.add_argument("--rollback", action="store_true")
    mode.add_argument("--pin", help="explicitly reviewed full commit, bypasses CI selection")
    mode.add_argument("--inspect", action="store_true", help="read indexed cache state")
    mode.add_argument("--prune", action="store_true", help="preview old indexed snapshot removal")
    parser.add_argument("--session", type=Path, help="create or reuse an exact revision lockfile")
    parser.add_argument("--protect-session", type=Path, action="append", default=[])
    parser.add_argument("--apply", action="store_true", help="apply an explicitly requested cache prune")
    parser.add_argument("--lock-wait", type=float, default=0)
    parser.add_argument("--cache", type=Path, default=CACHE)
    options = parser.parse_args()
    try:
        if options.apply and not options.prune:
            raise ValueError("--apply is only valid with --prune")
        if options.inspect or options.prune:
            if options.session:
                raise ValueError("Use --protect-session for cache maintenance")
            result = prune(options.cache, options.protect_session, options.apply) if options.prune else cache_status(options.cache, options.protect_session)
        else:
            if options.protect_session:
                raise ValueError("--protect-session is only for cache inspection or prune")
            result = resolve(options.cache, options.offline, options.rollback, options.pin, options.session, options.lock_wait)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.error(str(error))
