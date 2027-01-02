"""Validate a paginated GitHub deployment snapshot. Does not fetch, approve or merge PRs."""
import argparse
from datetime import datetime
from pathlib import Path
import sys
from toolkit_io import dumps, read_json


def summarize(snapshot):
    if not isinstance(snapshot, dict) or type(snapshot.get("schema_version")) is not int or snapshot["schema_version"] != 1:
        raise ValueError("Expected rollout snapshot version 1")
    observed = datetime.fromisoformat(snapshot["observed_at_utc"].replace("Z", "+00:00"))
    if observed.tzinfo is None:
        raise ValueError("Snapshot timestamp must include a timezone")
    inventory, pending = snapshot.get("inventory"), snapshot.get("open_pull_requests")
    if not isinstance(inventory, list) or not isinstance(pending, list) or len(inventory) > 10000:
        raise ValueError("Invalid bounded rollout inventory")
    evidence = snapshot["search_evidence"]
    totals, page_counts, incomplete = evidence["total_counts"], evidence["page_item_counts"], evidence["incomplete_results"]
    if not totals or len(totals) != len(page_counts) or len(incomplete) != len(totals):
        raise ValueError("Missing pagination evidence")
    issues = []
    if any(v is not False for v in incomplete) or len(set(totals)) != 1 or sum(page_counts) != totals[0] or len(inventory) != totals[0]:
        issues.append("Search coverage incomplete or changed across pages")
    urls = [r["url"] for r in inventory]
    if len(urls) != len(set(urls)):
        raise ValueError("Duplicate pull request")
    merged = [r for r in inventory if r.get("merged_at") or r.get("merged") is True]
    opened = [r for r in inventory if r.get("state") == "open"]
    if any(r in merged for r in opened):
        raise ValueError("Inconsistent merged/open state")
    if {r["url"] for r in opened} != {r["url"] for r in pending} or len(pending) != len(opened):
        raise ValueError("Pending HEAD check coverage differs from open PR inventory")
    reviews = []
    for row in pending:
        checks, statuses = row.get("check_runs", {}), row.get("statuses", {})
        import re
        if not isinstance(row.get("head_sha"), str) or not re.fullmatch(r"[0-9a-f]{40}", row["head_sha"]):
            raise ValueError("Missing or invalid pending HEAD revision")
        not_good = checks.get("non_success", [])
        counts = checks.get("conclusion_counts")
        counts_valid = (isinstance(counts, dict) and all(type(v) is int and v >= 0 for v in counts.values()))
        complete = (checks.get("retrieved") == checks.get("total_reported") and
                    type(checks.get("retrieved")) is int and checks["retrieved"] >= 0 and
                    counts_valid and sum(counts.values()) == checks["retrieved"] and
                    isinstance(not_good, list) and len(not_good) == checks["retrieved"] - counts.get("success", 0) and
                    len(statuses.get("items", [])) == statuses.get("total_reported"))
        failures = [r["name"] for r in checks.get("non_success", []) if r.get("conclusion") in {"failure", "cancelled", "timed_out", "action_required", "startup_failure"}]
        failures += [s["context"] for s in statuses.get("items", []) if s.get("state") in {"failure", "error"}]
        waiting = any(r.get("status") != "completed" for r in checks.get("non_success", [])) or any(s.get("state") == "pending" for s in statuses.get("items", []))
        count = checks.get("retrieved", 0) + len(statuses.get("items", []))
        if failures:
            state = "observed_failures"
        elif not complete or not count:
            state = "insufficient"
        elif waiting:
            state = "pending"
        else:
            state = "no_observed_failure"
        if row.get("draft"):
            state = "draft"
        if not complete:
            issues.append("Recorded HEAD check inventory is incomplete: " + row["url"])
        reviews.append({"url": row["url"], "head_sha": row.get("head_sha"), "status": state,
                        "failures": failures, "check_coverage_complete": complete, "merge_authorized": False})
    return {"version": 1, "observed_at": observed.isoformat(), "status": "incomplete" if issues else "complete_snapshot",
            "counts": {"total": len(inventory), "merged": len(merged), "open": len(opened),
                       "closed_unmerged": len(inventory) - len(merged) - len(opened)},
            "open": reviews, "issues": issues, "live_state": False, "merge_authorized": False,
            "note": "Results belong to the recorded heads and timestamp. Branch rules/reviews and current quotas require a fresh authorized check."}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("snapshot", type=Path)
    a = p.parse_args()
    try:
        result = summarize(read_json(a.snapshot))
        print(dumps(result), end="")
        sys.exit(result["status"] != "complete_snapshot")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        p.error(str(exc))
