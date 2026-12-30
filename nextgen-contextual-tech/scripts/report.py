"""Combine bounded static evidence, manifest leads and explicit context choices."""
import argparse
import json
from pathlib import Path

from audit_technologies import audit
from detect_project import detect
from recommend import recommend
from validate_registry import validate

REGISTRY = Path(__file__).resolve().parents[1] / "assets/technology-registry.json"


def report(root, *, profiles=(), domains=(), capabilities=(), blocked=(),
           max_files=20000, max_total_bytes=128*1024*1024):
    root = Path(root)
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    errors = validate(registry)
    if errors:
        raise ValueError("; ".join(errors))
    # Capability statements come ONLY from the caller, never lexical matches.
    recommendations = recommend(registry, domains, capabilities, blocked, profiles)
    result = audit(root, max_files=max_files, max_total_bytes=max_total_bytes)
    by_id = {f["technology"]: f for f in result["findings"]}
    entries = {entry["id"]: entry for entry in registry["entries"]}
    selected = {row["technology"] for row in recommendations}
    candidates = []
    for key in dict.fromkeys([*by_id, *entries]):
        f = by_id.get(key, {"technology": key, "status": "unknown", "evidence": [],
                            "match_lines": 0, "evidence_truncated": False})
        evidence = [f"{e['file']}:{e['line']}" for e in f["evidence"]]
        action = ("Inspect runtime integration, feature flags and actual behavior" if evidence else
                  "Investigate manually; scan scope or rule coverage is incomplete" if f["status"] == "unknown" else
                  "Investigate applicability; absence of matches is not proof of absence")
        row = {"technology": key, "status": f["status"], "evidence": evidence,
               "next_action": action, "match_lines": f["match_lines"],
               "evidence_truncated": f["evidence_truncated"], "in_context_shortlist": key in selected}
        if key in entries:
            row["source"] = entries[key]["source"]
            row["fallback"] = ", ".join(entries[key]["alternatives"])
        candidates.append(row)
    for row in recommendations:
        finding = by_id.get(row["technology"])
        row["audit_status"] = finding["status"] if finding else "unknown"
        row["static_match_lines"] = finding["match_lines"] if finding else 0
    return {"project": str(root), "project_detection": detect(root),
            "candidates": candidates, "recommendations": recommendations,
            "context": {"profiles": list(profiles), "domains": list(domains),
                        "declared_capabilities": sorted(set(capabilities)),
                        "blocked": sorted(set(blocked))},
            "coverage": result["coverage"], "skipped_files": result["skipped_files"],
            "runtime_verified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--profile", action="append", default=[])
    parser.add_argument("--domain", action="append", default=[])
    parser.add_argument("--capability", action="append", default=[])
    parser.add_argument("--blocked", action="append", default=[])
    parser.add_argument("--max-files", type=int, default=20000)
    parser.add_argument("--max-total-bytes", type=int, default=128*1024*1024)
    args = parser.parse_args()
    try:
        print(json.dumps(report(args.root, profiles=args.profile, domains=args.domain,
                                 capabilities=args.capability, blocked=args.blocked,
                                 max_files=args.max_files, max_total_bytes=args.max_total_bytes), indent=2))
    except ValueError as exc:
        parser.error(str(exc))
