"""Read-only, local cross-project reuse registry for explicitly supplied roots."""
import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
from collections import defaultdict
from pathlib import Path

from audit_technologies import PATTERNS, audit
from detect_project import detect
from recommend import recommend

REGISTRY = Path(__file__).resolve().parents[1] / "assets/technology-registry.json"
EARTH = {"geospatial-tiles", "geospatial-coordinate-transforms", "terrain-elevation-streaming",
         "implicit-tileset-indexing", "geometric-error-refinement", "tile-multiple-contents"}
ENGINES = {"three", "@babylonjs/core", "phaser", "pixi.js", "playcanvas", "Unity", "Unreal", "Godot"}
TEST = re.compile(r"(?:^|[/._-])(?:tests?|specs?|__tests__)(?:[/._-]|$)", re.I)
SPDX = re.compile(r"SPDX-License-Identifier:\s*([a-zA-Z0-9.+-]+)(?=\s*(?:\*/|$))", re.M)


def local_git(root, *args):
    """Metadata only. No shell, filters, hooks, remote operations or lazy fetch."""
    if (root / ".git").is_symlink() or not (root / ".git").exists():
        return None
    env = {k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0",
               GIT_ALLOW_PROTOCOL="", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_LITERAL_PATHSPECS="1")
    try:
        proc = subprocess.run(["git", "--no-pager", "--no-replace-objects", "-C", str(root),
                               "-c", "core.fsmonitor=false", "-c", "core.hooksPath="+os.devnull, *args],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, timeout=10)
        if proc.returncode == 0:
            return proc.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def git_info(root, files):
    head = (local_git(root, "rev-parse", "--verify", "HEAD^{commit}") or "").strip() or None
    branch = (local_git(root, "symbolic-ref", "-q", "--short", "HEAD") or "").strip() or None
    raw = local_git(root, "for-each-ref", "--count=201", "--format=%(objectname) %(refname)",
                    "refs/heads", "refs/remotes", "refs/pull", "refs/merge-requests")
    refs = []
    for line in (raw or "").splitlines():
        revision, ref = line.split(" ", 1)
        refs.append({"ref":ref, "revision":revision, "at_head":revision == head})
    blobs = {}
    if head:
        for i in range(0, len(files), 32):
            result = local_git(root, "ls-tree", "-z", head, "--", *files[i:i+32])
            for row in (result or "").split("\0"):
                if not row:
                    continue
                header, path = row.split("\t", 1)
                mode, kind, oid = header.split()
                if mode in {"100644","100755"} and kind == "blob":
                    blobs[path] = oid
    return {"head":head, "branch":branch, "known_refs":refs[:200], "refs_truncated":len(refs)>200,
            "refs_available":raw is not None, "scan_scope":"working tree only"}, blobs


def read(root, rel, cap=1_000_000):
    path = root / rel
    try:
        if path.is_symlink() or not stat.S_ISREG(path.lstat().st_mode) or path.resolve() != path:
            return None
        with path.open("rb") as stream:
            data = stream.read(cap + 1)
        return data if len(data) <= cap else None
    except (OSError, RuntimeError):
        return None


def meta(root):
    evidence = detect(root)["evidence"]
    pkg = read(root, "package.json")
    try:
        license_id = json.loads(pkg).get("license") if pkg else None
    except (ValueError, TypeError, AttributeError):
        license_id = None
    if not isinstance(license_id, str) or not re.fullmatch(r"[a-zA-Z0-9.+-]{1,80}",license_id):
        license_id = None
    licenses = [p for p in ("LICENSE","LICENSE.txt","LICENSE.md","COPYING","COPYING.txt")
                if read(root,p) is not None]
    return {"project": str(root), "manifest_evidence": evidence, "license_files": licenses,
            "package_license_hint": license_id,
            "tests_directories": [p for p in ("test","tests","__tests__","spec","Tests")
                                  if not (root/p).is_symlink() and (root/p).is_dir()]}


def inspect(root, wanted, limits):
    project = meta(root)
    report = audit(root, **limits)
    evidence, tests = defaultdict(dict), defaultdict(set)
    truncated = []
    for hit in report["findings"]:
        tech = hit["technology"]
        if tech not in wanted:
            continue
        if hit["evidence_truncated"]:
            truncated.append(tech)
        for loc in hit["evidence"]:
            path = loc["file"]
            if TEST.search(path):
                tests[tech].add(path)
            else:
                evidence[path].setdefault(tech,loc["line"])
    project.update(coverage=report["coverage"], truncated_signals=sorted(truncated),
                   test_signals={k:sorted(v) for k,v in tests.items()}, unavailable_sources=[])
    project["git"], blobs = git_info(root, sorted(evidence))
    modules = []
    for path, hits in sorted(evidence.items()):
        raw = read(root,path)
        if raw is None:
            project["unavailable_sources"].append(path)
            continue
        blob = blobs.get(path)
        # Compare raw bytes. A file with checkout line-ending conversions remains unverified.
        matched = False
        if blob:
            algo = "sha256" if len(blob)==64 else "sha1"
            payload = b"blob " + str(len(raw)).encode() + b"\0" + raw
            matched = hashlib.new(algo,payload,usedforsecurity=False).hexdigest() == blob
        header = raw[:4096].decode("utf-8","replace")
        hints = set(SPDX.findall(header))
        license_id = next(iter(hints)) if len(hints)==1 else None
        if "SPDX-License-Identifier:" not in header:
            license_id = project["package_license_hint"]
        modules.append({"path":path, "sha256":hashlib.sha256(raw).hexdigest(),
                        "revision":project["git"]["head"] if matched else None,
                        "license_hint":license_id, "technologies":hits})
    return project, modules


def index(roots, *, target=None, technologies=(), allowed_licenses=(), blocked=(),
          max_files=20000, max_total_bytes=128*1024*1024):
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    rules = {r["technology"]:r for r in recommend(registry,(),(),blocked)}
    wanted = set(technologies) if technologies else set(rules) & set(PATTERNS)
    unknown = wanted - (set(rules) & set(PATTERNS))
    if unknown:
        raise ValueError("unrecognized technology: " + ", ".join(sorted(unknown)))
    sources = list(dict.fromkeys(Path(p).resolve(strict=True) for p in roots))
    if not sources:
        raise ValueError("provide at least one source")
    target = Path(target).resolve(strict=True) if target is not None else None
    paths = list(dict.fromkeys(sources + ([target] if target else [])))
    projects, groups, consumer_files = {}, defaultdict(list), set()
    for path in paths:
        project, modules = inspect(path, wanted, dict(max_files=max_files,max_total_bytes=max_total_bytes))
        projects[str(path)] = project
        for row in modules:
            digest = row.pop("sha256")
            if path == target:
                consumer_files.add(digest)
            else:
                row["project"] = str(path)
                groups[digest].append(row)
    def engines(name):
        return {r["candidate"]:r.get("declared_version") for r in projects[name]["manifest_evidence"]
                if r.get("candidate") in ENGINES}
    consumer = engines(str(target)) if target else {}
    output = []
    for digest, locations in sorted(groups.items()):
        for loc in locations:
            project = projects[loc["project"]]
            source = engines(loc["project"])
            issues, checks = [], ["verify actual implementation and interfaces", "review license scope and provenance",
                                  "run source and consumer tests", "measure representative runtime"]
            if not loc["revision"]:
                checks.append("establish exact revision for working-tree bytes")
            if not loc["license_hint"]:
                checks.append("identify applicable license")
            elif allowed_licenses and loc["license_hint"] not in allowed_licenses:
                issues.append("license hint outside supplied allowlist")
            if target:
                if consumer and source and not consumer.keys() & source.keys():
                    checks.append("different engine hints; assess adapter cost")
                elif not consumer or not source:
                    checks.append("engine compatibility unknown")
                for engine in sorted(consumer.keys() & source.keys()):
                    if consumer[engine] != source[engine]:
                        checks.append("compare version declarations for " + engine)
            if not any(k in project["test_signals"] for k in loc["technologies"]):
                checks.append("locate relevant test coverage")
            classifications = {}
            for tech in loc["technologies"]:
                rule = rules[tech]
                reasons = issues + rule["blocked_prerequisites"] + ([tech] if rule["explicitly_blocked"] else [])
                classifications[tech] = {"status":"blocked" if reasons else "already_present" if digest in consumer_files
                                         else "review_required", "blockers":reasons,
                                         "verify_prerequisites":rule["unknown_prerequisites"]}
            loc.update(review=checks, decisions=classifications)
        geo = any(EARTH.intersection(loc["technologies"]) for loc in locations)
        output.append({"sha256":digest,"locations":locations,"also_in_target":digest in consumer_files,
                       "upstream_candidate":"darknigthmare/earth-centralisations" if geo else None})
    return {"version":1,"target":str(target) if target else None, "projects":projects,
            "modules":output, "unique_files":len(output),"locations":sum(map(len,groups.values())),
            "runtime_verified":False,"tests_run":False,"reuse_approved":False,
            "note":"Local lexical candidates only. Audit coverage, licensing, interfaces and tests need review."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument("--target",type=Path)
    parser.add_argument("--technology", action="append",default=[])
    parser.add_argument("--allow-license",action="append", default=[])
    parser.add_argument("--blocked",action="append",default=[])
    parser.add_argument("--max-files",type=int,default=20000)
    parser.add_argument("--max-total-bytes",type=int,default=128*1024*1024)
    args = parser.parse_args()
    try:
        print(json.dumps(index(args.sources,target=args.target,technologies=args.technology,
                               allowed_licenses=args.allow_license,blocked=args.blocked,
                               max_files=args.max_files,max_total_bytes=args.max_total_bytes),indent=2))
    except (OSError,ValueError,TypeError) as exc:
        parser.error(str(exc))
