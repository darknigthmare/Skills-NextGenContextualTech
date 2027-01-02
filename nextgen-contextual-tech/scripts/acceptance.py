"""Combine explicit performance, assets, visual, coverage and human-review evidence."""
import argparse
from pathlib import Path
import sys
from toolkit_io import dumps, read_json, relative_path, sha256, read_bytes, parse_json

REQUIRED = ("performance", "assets", "visual", "coverage", "manual")
STATES = {"pass", "fail", "insufficient"}


def evaluate(manifest, root):
    if not isinstance(manifest, dict) or set(manifest) != {"version", "revision", "checks"} or type(manifest["version"]) is not int or manifest["version"] != 1:
        raise ValueError("Expected acceptance manifest version 1")
    revision = manifest["revision"]
    if not isinstance(revision, str) or not revision.strip() or len(revision) > 128:
        raise ValueError("Expected explicit target revision")
    checks = manifest["checks"]
    if not isinstance(checks, dict) or set(checks) != set(REQUIRED):
        raise ValueError("All five independent evidence categories are required")
    rows = {}
    used = set()
    for name in REQUIRED:
        entry = checks[name]
        if not isinstance(entry, dict) or set(entry) != {"file", "sha256"}:
            raise ValueError("Each check requires a relative file and SHA-256")
        try:
            path = relative_path(root, entry["file"])
            if path in used:
                raise ValueError("Evidence file reused across independent categories")
            used.add(path)
            raw = read_bytes(path)
            if sha256(raw) != entry["sha256"]:
                raise ValueError("Evidence digest mismatch")
            evidence = parse_json(raw)
            if not isinstance(evidence, dict) or type(evidence.get("version")) is not int or evidence["version"] != 1 or evidence.get("category") != name:
                raise ValueError("Expected category-specific evidence envelope version 1")
            if evidence.get("revision") != revision or evidence.get("status") not in STATES:
                raise ValueError("Revision or status mismatch")
            status = evidence["status"]
            reason = "Declared evidence; provenance is not independently authenticated"
            def strings(value, minimum=1, maximum=1000):
                return (isinstance(value, list) and minimum <= len(value) <= maximum
                        and all(isinstance(s, str) and s.strip() and len(s) <= 4096 for s in value)
                        and len(value) == len(set(value)))
            if not strings(evidence.get("evidence"), maximum=256):
                status, reason = "insufficient", "Missing evidence references"
            if name == "coverage" and (not strings(evidence.get("required_cases")) or
                                        not strings(evidence.get("completed_cases"), minimum=0) or
                                        set(evidence["required_cases"]) != set(evidence.get("completed_cases", []))):
                status, reason = "insufficient", "Required representative cases are incomplete"
            if name == "manual" and (evidence.get("reviewed") is not True or
                                      not isinstance(evidence.get("reviewer"), str) or
                                      not evidence["reviewer"].strip() or len(evidence["reviewer"]) > 256):
                status, reason = "insufficient", "Human gameplay, fidelity and accessibility review is missing"
            # A declared failure cannot be hidden by incomplete supplementary fields.
            if evidence["status"] == "fail":
                status = "fail"
            rows[name] = {"status": status, "file": entry["file"], "reason": reason}
        except (OSError, ValueError, TypeError) as exc:
            rows[name] = {"status": "insufficient", "reason": str(exc)}
    states = [r["status"] for r in rows.values()]
    status = "fail" if "fail" in states else "insufficient" if "insufficient" in states else "pass"
    return {"version": 1, "status": status, "revision": revision, "checks": rows,
            "meaning": "Completeness and declared acceptance of the supplied evidence only",
            "runtime_verified": False, "provenance_authenticated": False}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", type=Path)
    a = p.parse_args()
    try:
        result = evaluate(read_json(a.manifest), a.manifest.parent)
        print(dumps(result), end="")
        sys.exit({"pass": 0, "fail": 1, "insufficient": 2}[result["status"]])
    except (OSError, ValueError, TypeError) as exc:
        p.error(str(exc))
