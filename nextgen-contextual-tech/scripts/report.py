"""Combine bounded static evidence, manifest leads and explicit context choices."""
import argparse
import json
from pathlib import Path

from audit_technologies import audit
from detect_project import detect
from context_routes import infer, routes
from hotspots import find
from recommend import recommend
from validate_registry import validate

REGISTRY = Path(__file__).resolve().parents[1] / "assets/technology-registry.json"


def report(root, *, profiles=(), domains=(), capabilities=(), blocked=(), auto=True,
           max_files=20000, max_total_bytes=128*1024*1024):
    root = Path(root)
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    errors = validate(registry)
    if errors:
        raise ValueError("; ".join(errors))
    # Capability statements come ONLY from the caller, never lexical matches.
    context = infer(root, min(1500,max_files), min(8*1024*1024,max_total_bytes))
    explicit = bool(profiles)
    if auto and not explicit:
        profiles = context["profiles"]
    recommendations = recommend(registry, domains, capabilities, blocked, profiles)
    if auto and not profiles:
        recommendations = []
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
    costs = find(root, max_files=min(5000, max_files))
    return {"project": str(root), "project_detection": detect(root),
            "hotspots": costs["hotspots"],
            "hotspot_scan": {k: costs[k] for k in ("scanned_files", "incomplete")},
            "candidates": candidates, "recommendations": recommendations,
            "routing": routes(root, context, profiles), "inference": context,
            "context": {"profiles": list(profiles), "selection": "explicit" if explicit else "auto" if auto else "all", "domains": list(domains),
                        "declared_capabilities": sorted(set(capabilities)),
                        "blocked": sorted(set(blocked))},
            "coverage": result["coverage"], "skipped_files": result["skipped_files"],
            "runtime_verified": False}


FOCUS = {
    "streaming": ["world-streaming", "tile-chunk-streaming", "geospatial-tiles", "predictive-streaming",
                  "asynchronous-asset-loading", "texture-streaming", "asset-content-cache", "terrain-clipmaps"],
    "cpu": ["spatial-partitioning", "offscreen-simulation", "animation-budgeting", "object-pooling",
            "web-workers", "sprite-batching", "job-system", "instanced-rendering", "virtualized-lists"],
    "gpu": ["frustum-culling","occlusion-culling","mesh-distance-lod","hierarchical-lod","sprite-batching",
            "dynamic-resolution","texture-compression","variable-rate-shading","impostors"],
    "memory": ["gpu-memory-budgeting","asset-content-cache","texture-compression","texture-streaming",
               "mesh-compression","sprite-atlas","object-pooling","animation-compression","world-streaming"],
    "stutter": ["frame-pacing-instrumentation","long-task-observation","shader-precache","parallel-shader-compilation",
                "asynchronous-asset-loading","predictive-streaming","object-pooling","deterministic-replay"],
}


def brief(result, limit=10, focus=None):
    """Provide an investigation queue, preserving blockers and available evidence."""
    if type(limit) is not int or not 1<=limit<=100:
        raise ValueError("limit must be between 1 and 100")
    ranked=FOCUS.get(focus,[])
    lookup={r["technology"]:r for r in result["candidates"]}
    rows=result["recommendations"]
    todo=[r for r in rows if r["status"]!="blocked" and not r["declared_available"]]
    queue=sorted(todo,key=lambda r:ranked.index(r["technology"]) if r["technology"] in ranked else len(ranked))
    selected=[]
    for row in queue[:limit]:
        source=lookup[row["technology"]]
        selected.append({**row,"source":source["source"],"evidence":source["evidence"][:3]})
    return {k:result[k] for k in ("project_detection","hotspots","hotspot_scan","context","inference","coverage","routing","runtime_verified")} | {
        "focus":focus,"recommendations":selected,"more_for_review":len(queue)-len(selected),
        "blocked":[r["technology"] for r in rows if r["status"]=="blocked"],
        "declared_available":[r["technology"] for r in rows if r["declared_available"]],
        "interpretation":"Inspect and measure hotspots before considering recommendations, which are listed by context and not by the cause of a slowdown. Review the selection and evidence before acting. Focus is supplied by the caller. Use the complete report for details."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--profile", action="append", default=[])
    parser.add_argument("--domain", action="append", default=[])
    parser.add_argument("--capability", action="append", default=[])
    parser.add_argument("--blocked", action="append", default=[])
    parser.add_argument("--max-files", type=int, default=20000)
    parser.add_argument("--max-total-bytes", type=int, default=128*1024*1024)
    parser.add_argument("--all", action="store_true", help="show the entire registry if no profile is given")
    parser.add_argument("--brief",action="store_true",help="compact investigation queue with evidence")
    parser.add_argument("--focus",choices=sorted(FOCUS),help="prioritize the selected symptom in the compact queue")
    parser.add_argument("--limit",type=int,help="compact queue length, 1 to 100")
    args = parser.parse_args()
    if args.all and args.profile:
        parser.error("--all and --profile are exclusive")
    try:
        data=report(args.root, profiles=args.profile, domains=args.domain, auto=not args.all,
                                 capabilities=args.capability, blocked=args.blocked,
                                 max_files=args.max_files, max_total_bytes=args.max_total_bytes)
        if args.brief or args.focus or args.limit is not None:
            data=brief(data,10 if args.limit is None else args.limit,args.focus)
        print(json.dumps(data,indent=2))
    except ValueError as exc:
        parser.error(str(exc))
