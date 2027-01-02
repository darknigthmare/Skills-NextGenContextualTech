"""Compare static audit snapshots conservatively; missing scope stays unknown."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import stat

MAX_BYTES = 16 * 1024 * 1024
MAX_ROWS = 10000
STATUSES = {"static_lead", "not_detected", "unknown"}


def _rows(data, label):
    if not isinstance(data, dict):
        raise ValueError(f"{label} snapshot must be an object")
    values = data.get("candidates", data.get("findings"))
    if not isinstance(values, list) or len(values) > MAX_ROWS:
        raise ValueError(f"{label} needs a complete report with at most {MAX_ROWS} candidate rows; compact reports cannot be compared")
    result = {}
    for row in values:
        if not isinstance(row, dict) or not isinstance(row.get("technology"), str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", row["technology"]):
            raise ValueError(f"{label}: invalid technology row")
        key = row["technology"]
        if len(key) > 256 or key in result or row.get("status") not in STATUSES:
            raise ValueError(f"{label}: duplicate identifier or invalid status for {key}")
        evidence = row.get("evidence", [])
        if not isinstance(evidence, list) or len(evidence) > 1000:
            raise ValueError(f"{label}: evidence must be a bounded list for {key}")
        locations = []
        for value in evidence:
            if isinstance(value, dict):
                path, line = value.get("file"), value.get("line")
                if not isinstance(path, str) or type(line) is not int or line < 1:
                    raise ValueError(f"{label}: invalid evidence location for {key}")
                value = f"{path}:{line}"
            if not isinstance(value, str) or len(value) > 4096:
                raise ValueError(f"{label}: invalid evidence for {key}")
            locations.append(value)
        count = row.get("match_lines", len(evidence))
        if type(count) is not int or count < 0:
            raise ValueError(f"{label}: invalid match_lines for {key}")
        result[key] = {"status": row["status"], "evidence": sorted(set(locations)), "match_lines": count,
                       "evidence_truncated": bool(row.get("evidence_truncated", False))}
    return result


def compare(before, after, *, include_unchanged=False):
    left, right = _rows(before, "before"), _rows(after, "after")
    reasons, scopes = [], []
    for label, data in (("before", before), ("after", after)):
        scope, coverage = data.get("audit_scope"), data.get("coverage")
        if not isinstance(scope, dict) or not isinstance(scope.get("project_id"), str) or not scope["project_id"] or not isinstance(scope.get("scanner_sha256"), str) or not re.fullmatch(r"[a-f0-9]{64}", scope["scanner_sha256"]):
            reasons.append(f"{label}_scope_unknown")
            scopes.append(None)
        else:
            scopes.append({"project_id": scope["project_id"], "scanner_sha256": scope["scanner_sha256"]})
        if not isinstance(coverage, dict) or coverage.get("incomplete") is not False:
            reasons.append(f"{label}_coverage_unknown_or_incomplete")
    if all(scopes) and scopes[0] != scopes[1]:
        reasons.append("project_or_scanner_scope_changed")
    changes, counts = [], Counter()
    for key in sorted(set(left) | set(right)):
        previous, current = left.get(key), right.get(key)
        row_reasons = list(reasons)
        if previous is None or current is None:
            row_reasons.append("technology_missing_from_snapshot")
        elif "unknown" in {previous["status"], current["status"]}:
            row_reasons.append("technology_status_unknown")
        if row_reasons:
            change = "unknown"
        elif previous["status"] == "not_detected" and current["status"] == "static_lead":
            change = "lead_added"
        elif previous["status"] == "static_lead" and current["status"] == "not_detected":
            change = "lead_no_longer_detected"
        elif previous != current:
            change = "evidence_changed"
        else:
            change = "unchanged"
        counts[change] += 1
        if change != "unchanged" or include_unchanged:
            changes.append({"technology": key, "change": change, "reasons": row_reasons,
                            "before_status": previous["status"] if previous else "unknown",
                            "after_status": current["status"] if current else "unknown",
                            "before_match_lines": previous["match_lines"] if previous else None,
                            "after_match_lines": current["match_lines"] if current else None,
                            "before_evidence": previous["evidence"][:30] if previous else [],
                            "after_evidence": current["evidence"][:30] if current else [],
                            "evidence_truncated": any(row and (row["evidence_truncated"] or len(row["evidence"]) > 30) for row in (previous, current))})
    return {"schema_version": 1, "kind": "nextgen-static-audit-diff",
            "comparable": not reasons, "scope_reasons": reasons, "before_scope": scopes[0], "after_scope": scopes[1],
            "summary": {"technologies": len(set(left) | set(right)), "returned_changes": len(changes),
                        "counts": {key: counts[key] for key in ("lead_added", "lead_no_longer_detected", "evidence_changed", "unchanged", "unknown")}},
            "changes": changes, "runtime_verified": False,
            "interpretation": "Changes describe lexical evidence in comparable scans. No longer detected does not mean a feature was removed. Missing scope, incomplete coverage or absent rows remain unknown; no runtime or performance gain is inferred."}


def read_snapshot(path):
    path = Path(path)
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError("snapshot must be a regular, non-symlink file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError(f"snapshot exceeds {MAX_BYTES} bytes")
    return json.loads(raw.decode("utf-8-sig"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--include-unchanged", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(compare(read_snapshot(args.before), read_snapshot(args.after),
                                 include_unchanged=args.include_unchanged), indent=2))
    except (ValueError, OSError, UnicodeError, RecursionError) as exc:
        parser.error(str(exc))
