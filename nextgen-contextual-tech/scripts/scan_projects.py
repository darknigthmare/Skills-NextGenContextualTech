"""Read-only local project inventory and cross-project signal overlap."""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from detect_project import detect
from audit_technologies import audit


def scan(roots, *, max_files=20000, max_total_bytes=128*1024*1024):
    results = []
    overlap = defaultdict(list)
    seen = set()
    for root in roots:
        root = Path(root).resolve()
        if root in seen:
            continue
        seen.add(root)
        if not root.is_dir():
            results.append({"project": str(root), "error": "directory unavailable"})
            continue
        findings = audit(root, max_files=max_files, max_total_bytes=max_total_bytes)
        results.append({"project": str(root), "detection": detect(root), "audit": findings})
        for row in findings["findings"]:
            if row["technology"] in {"lod", "culling", "streaming", "webgpu", "workers", "physics"}:
                continue  # preserve legacy rows, but avoid duplicate overlap categories
            if row["status"] == "static_lead":
                overlap[row["technology"]].append(str(root))
    return {"projects": results,
            "shared_static_leads": [
                {"technology": key, "projects": projects, "project_count": len(projects),
                 "next_action": "Compare implementations, provenance, licenses and tests before reuse."}
                for key, projects in sorted(overlap.items()) if len(projects) > 1
            ],
            "note": "Lexical overlap only; no proof of implementation equivalence, missing features or portability."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", nargs="+", type=Path)
    parser.add_argument("--max-files", type=int, default=20000)
    parser.add_argument("--max-total-bytes", type=int, default=128*1024*1024)
    args = parser.parse_args()
    try:
        print(json.dumps(scan(args.roots, max_files=args.max_files,
                              max_total_bytes=args.max_total_bytes), indent=2))
    except ValueError as exc:
        parser.error(str(exc))
