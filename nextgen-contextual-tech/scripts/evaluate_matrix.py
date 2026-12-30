"""Evaluate required performance scenarios without hiding missing coverage.

This program does not launch games or authenticate capture provenance.
"""
import argparse
import json
import re
from pathlib import Path, PurePosixPath

from capture_runtime import checked_path, load_json, nonblank, validate_capture, validate_config
from evaluate_runtime import evaluate, validate_budgets

MAX_CASES = 48
MAX_CAPTURES = 288
MAX_TOTAL_BYTES = 192 * 1024 * 1024


def fingerprint(config):
    return json.dumps(config, sort_keys=True, allow_nan=False)


def relative_path(name):
    """Validate path syntax without consulting the working directory."""
    nonblank(name, "capture path")
    path = PurePosixPath(name)
    if path.is_absolute() or "\\" in name or ":" in name or ".." in path.parts or path.suffix != ".json":
        raise ValueError("capture must be a relative JSON path within the matrix directory")
    return path


def capture_path(root, name):
    """Only explicit relative regular files, with no symlink components."""
    path = relative_path(name)
    current = root
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("symlink capture paths are not allowed")
    return current


def validate_matrix(matrix):
    if not isinstance(matrix, dict) or set(matrix) != {"version", "before_revision", "after_revision", "cases"}:
        raise ValueError("expected version, before_revision, after_revision and cases")
    if type(matrix["version"]) is not int or matrix["version"] != 1:
        raise ValueError("unsupported matrix version")
    for key in ("before_revision", "after_revision"):
        nonblank(matrix[key], key)
    if matrix["before_revision"] == matrix["after_revision"]:
        raise ValueError("matrix must compare distinct revision identifiers")
    cases = matrix["cases"]
    if not isinstance(cases, list) or not 1 <= len(cases) <= MAX_CASES:
        raise ValueError("invalid number of required cases")
    ids, configs, paths = set(), set(), set()
    for case in cases:
        if not isinstance(case, dict) or set(case) != {"id", "config", "source", "budgets", "before", "after", "checks"}:
            raise ValueError("invalid matrix case fields")
        key = case["id"]
        if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", key) or key in ids:
            raise ValueError("invalid or duplicate case ID")
        ids.add(key)
        nonblank(case["source"], "source")
        validate_config(case["config"])
        config = fingerprint(case["config"])
        if config in configs:
            raise ValueError("duplicate scenario configuration")
        configs.add(config)
        budgets = case["budgets"]
        validate_budgets(budgets)
        if set(budgets) - {"min_runs", "min_frames", "gates"}:
            raise ValueError("unknown budget fields")
        if budgets.get("min_runs", 3) < 3 or budgets.get("min_frames", 120) < 120:
            raise ValueError("matrix requires at least 3 trials and 120 samples per trial")
        by_metric = {gate["metric"]: gate for gate in budgets["gates"]}
        for metric in ("frame_ms.p95", "frame_ms.p99"):
            if metric not in by_metric or "max_after" not in by_metric[metric]:
                raise ValueError("every case needs absolute p95 and p99 frame budgets")
        checks = case["checks"]
        if not isinstance(checks, list) or not checks or any(not isinstance(c, str) or not c.strip() for c in checks):
            raise ValueError("case needs explicit non-numerical review checks")
        for group in ("before", "after"):
            if not isinstance(case[group], list):
                raise ValueError("capture paths must be arrays")
            for name in case[group]:
                candidate = relative_path(name)
                if candidate in paths:
                    raise ValueError("capture path repeated across matrix")
                paths.add(candidate)
    if len(paths) > MAX_CAPTURES:
        raise ValueError("matrix capture count limit exceeded")
    return matrix


def evaluate_matrix(matrix, root):
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("matrix root must be a directory")
    validate_matrix(matrix)
    results, used_ids, used_files = [], set(), set()
    total_bytes = 0

    for case in matrix["cases"]:
        reasons, groups = [], {}
        for role in ("before", "after"):
            captures = []
            expected_revision = matrix[role + "_revision"]
            for name in case[role]:
                try:
                    path = checked_path(capture_path(root, name))
                    stat = path.stat()
                    file_id = (stat.st_dev, stat.st_ino)
                    if file_id in used_files:
                        raise ValueError("capture file reused (including hard link)")
                    used_files.add(file_id)
                    total_bytes += stat.st_size
                    if total_bytes > MAX_TOTAL_BYTES:
                        raise ValueError("matrix total byte limit exceeded")
                    data = validate_capture(load_json(path))
                    if data["capture_id"] in used_ids:
                        raise ValueError("capture ID reused across matrix")
                    used_ids.add(data["capture_id"])
                    if data["revision"] != expected_revision:
                        raise ValueError("unexpected revision")
                    if data["source"] != case["source"]:
                        raise ValueError("unexpected measurement source")
                    if fingerprint(data["config"]) != fingerprint(case["config"]):
                        raise ValueError("configuration differs from declared scenario")
                    captures.append(data)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    reasons.append(f"{role}: {name}: {exc}")
            groups[role] = captures
            if len(captures) < case["budgets"].get("min_runs", 3):
                reasons.append(f"{role}: insufficient valid captures")
        row = {"id": case["id"], "scene": case["config"]["scene"],
               "hardware": case["config"]["hardware"], "status": "insufficient",
               "manual_review_required": case["checks"], "coverage_issues": reasons,
               "valid_capture_counts": {role: len(items) for role, items in groups.items()}}
        if not reasons:
            try:
                numerical = evaluate(groups["before"], groups["after"], case["budgets"])
                row.update(status=numerical["status"], numerical_result=numerical)
            except (ValueError, KeyError, TypeError) as exc:
                reasons.append(str(exc))
        results.append(row)
    states = {row["status"] for row in results}
    overall = "fail" if "fail" in states else "insufficient" if "insufficient" in states else "pass"
    return {"status": overall, "case_count": len(results),
            "coverage": {s: sum(r["status"] == s for r in results) for s in ("pass", "fail", "insufficient")},
            "cases": results, "provenance_verified": False, "runtime_verified": False,
            "manual_review_complete": False,
            "note": "All declared cases are mandatory; numerical pass is not approval. Independently validate scenario coverage, provenance, gameplay, fidelity and accessibility."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix", type=Path)
    args = parser.parse_args()
    try:
        matrix = load_json(args.matrix, 2_000_000)
        result = evaluate_matrix(matrix, args.matrix.parent)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    return {"pass": 0, "fail": 1, "insufficient": 2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
