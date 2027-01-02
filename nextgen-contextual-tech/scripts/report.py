"""Combine bounded static evidence, manifest leads and explicit context choices."""
import argparse
import hashlib
import json
from pathlib import Path

import audit_technologies
from audit_technologies import audit
from detect_project import detect
from context_routes import infer, is_2d_only, routes
from hotspots import find
from recommend import recommend, execution_plan
from project_config import load_config, resolve_context
from validate_registry import validate

REGISTRY = Path(__file__).resolve().parents[1] / "assets/technology-registry.json"


def _apply_context_exclusions(decisions, inference, config, *, auto, exclusions):
    """Apply text-derived scope restrictions beneath explicit caller decisions."""
    proposed = inference.get("automatic_exclusions", {})
    explicit_map = exclusions is not None or "exclusions" in config
    origin = "explicit" if exclusions is not None else "config"
    decisions["exclusions"] = dict(decisions["exclusions"])
    decisions["exclusion_origins"] = {key: origin for key in decisions["exclusions"]}
    applied, overridden = [], []
    for key, value in sorted(proposed.items()):
        reason = ("Exploratory --all/API auto=False bypasses inferred scope exclusions" if not auto else
                  "An explicit exclusion map replaces inferred exclusions" if explicit_map else
                  "An explicit technology declaration takes priority over inferred scope" if key in decisions["capability_evidence"] else None)
        if reason:
            overridden.append({"technology": key, "reason": reason})
        else:
            decisions["exclusions"][key] = value
            decisions["exclusion_origins"][key] = "inferred_constraint"
            applied.append(key)
    decisions["origins"]["exclusions"] = origin if explicit_map else "inferred_constraint" if applied else "default"
    decisions["automatic_exclusion_policy"] = {"status": "applied" if applied else "overridden" if overridden else "not_applicable",
                                               "applied": applied, "overridden": overridden,
                                               "interpretation": "Profile/domain flags select a shortlist; they do not waive declared design constraints. These exclusions describe project scope, not unavailable hardware."}


def report(root, *, profiles=None, domains=None, capabilities=None, blocked=None, auto=True,
           max_files=20000, max_total_bytes=128*1024*1024, use_config=True, exclusions=None, priorities=None):
    root = Path(root)
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    errors = validate(registry)
    if errors:
        raise ValueError("; ".join(errors))
    config, config_metadata = load_config(root, registry, enabled=use_config)
    # Capability statements come ONLY from explicit declarations, never lexical matches.
    context = infer(root, min(1500,max_files), min(8*1024*1024,max_total_bytes))
    decisions = resolve_context(registry, context["profiles"], config, profiles=profiles, domains=domains,
                                capabilities=capabilities, blocked=blocked, auto=auto,
                                exclusions=exclusions, priorities=priorities)
    _apply_context_exclusions(decisions, context, config, auto=auto, exclusions=exclusions)
    profiles = decisions["profiles"]
    recommendations = recommend(registry, decisions["domains"], decisions["declared_capabilities"], decisions["blocked"],
                                profiles, exclusions=decisions["exclusions"], priorities=decisions["priorities"], strict=True)
    if auto and not profiles:
        recommendations = []
    entries = {entry["id"]: entry for entry in registry["entries"]}
    detection = detect(root)
    excluded_3d = []
    if auto and is_2d_only(context, profiles, [e.get("candidate") for e in detection["evidence"]]):
        excluded_3d = [r["technology"] for r in recommendations if entries[r["technology"]].get("dimension") == "3d"
                       and r["status"] != "excluded" and r["technology"] not in decisions["capability_evidence"]]
        recommendations = [r for r in recommendations if r["technology"] not in excluded_3d]
    result = audit(root, max_files=max_files, max_total_bytes=max_total_bytes)
    by_id = {f["technology"]: f for f in result["findings"]}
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
        row["exclusion_origin"] = decisions["exclusion_origins"].get(row["technology"])
    costs = find(root, max_files=min(5000, max_files))
    scope = {"root": str(root.resolve()), "project_id": config.get("project_id", str(root.resolve())),
             "scanner_sha256": hashlib.sha256(Path(audit_technologies.__file__).read_bytes()).hexdigest(),
             "max_files": max_files, "max_total_bytes": max_total_bytes,
             "interpretation": "Selected root and its descendants. Configuration is root-local; run discovered projects individually for separate decisions."}
    return {"schema_version": 1, "project": str(root), "project_detection": detection,
            "hotspots": costs["hotspots"],
            "hotspot_scan": {k: costs[k] for k in ("scanned_files", "incomplete")},
            "candidates": candidates, "recommendations": recommendations,
            "routing": routes(root, context, profiles), "inference": context,
            "context": {**decisions, "excluded_3d": excluded_3d}, "configuration": config_metadata, "audit_scope": scope,
            "exclusions": [{"technology": key, **value, "origin": decisions["exclusion_origins"][key]} for key, value in sorted(decisions["exclusions"].items())],
            "execution_plan": execution_plan(registry, recommendations),
            "coverage": result["coverage"], "skipped_files": result["skipped_files"],
            "runtime_verified": False}


FOCUS = {
    "streaming": ["world-streaming", "tile-chunk-streaming", "geospatial-tiles", "predictive-streaming",
                  "asynchronous-asset-loading", "texture-streaming", "asset-content-cache", "terrain-clipmaps"],
    "cpu": ["spatial-partitioning", "prerendered-effect-sprites", "fixed-timestep", "offscreen-simulation", "animation-budgeting", "object-pooling",
            "web-workers", "sprite-batching", "job-system", "instanced-rendering", "virtualized-lists"],
    "gpu": ["frustum-culling","occlusion-culling","mesh-distance-lod","hierarchical-lod","sprite-batching",
            "dynamic-resolution","texture-compression","variable-rate-shading","impostors"],
    "memory": ["gpu-memory-budgeting","asset-content-cache","texture-compression","texture-streaming",
               "mesh-compression","sprite-atlas","object-pooling","animation-compression","world-streaming"],
    "stutter": ["frame-pacing-instrumentation","fixed-timestep","long-task-observation","shader-precache","parallel-shader-compilation",
                "asynchronous-asset-loading","predictive-streaming","object-pooling","deterministic-replay"],
}


def brief(result, limit=10, focus=None):
    """Provide an investigation queue, preserving blockers and available evidence."""
    if type(limit) is not int or not 1<=limit<=100:
        raise ValueError("limit must be between 1 and 100")
    ranked=FOCUS.get(focus,[])
    lookup={r["technology"]:r for r in result["candidates"]}
    rows=result["recommendations"]
    todo=[r for r in rows if r["status"] not in {"blocked", "excluded"} and not r["declared_available"]]
    queue=sorted(todo,key=lambda r:ranked.index(r["technology"]) if r["technology"] in ranked else len(ranked))
    selected=[]
    for row in queue[:limit]:
        source=lookup[row["technology"]]
        selected.append({**row,"source":source["source"],"evidence":source["evidence"][:3]})
    found=[r for r in result["routing"] if r["status"]!="not_found"]
    return {k:result[k] for k in ("schema_version", "project_detection","hotspots","hotspot_scan","configuration","audit_scope","inference","coverage","runtime_verified", "exclusions")} | {
        "context":{**result["context"],"excluded_3d":len(result["context"]["excluded_3d"])},
        "routing":found,"missing_collaborators":[r["role"] for r in result["routing"] if r["status"]=="not_found"],
        "focus":focus,"recommendations":selected,"more_for_review":len(queue)-len(selected),
        "blocked":[r["technology"] for r in rows if r["status"]=="blocked"],
        "declared_available":[r["technology"] for r in rows if r["declared_available"]],
        "execution_order": [step["technology"] for step in result["execution_plan"]["steps"] if step["technology"] in {row["technology"] for row in selected}],
        "interpretation":"Inspect and measure hotspots before considering recommendations. Review the selection and evidence before acting. Focus and priority estimates are supplied by the caller. The complete report preserves prerequisites outside the compact queue. Static leads never establish measured gains."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--profile", action="append", default=None)
    parser.add_argument("--domain", action="append", default=None)
    parser.add_argument("--capability", action="append", default=None)
    parser.add_argument("--blocked", action="append", default=None)
    parser.add_argument("--no-config", action="store_true", help="ignore root-local .nextgen.json")
    parser.add_argument("--exclude", action="append", metavar="TECHNOLOGY=REASON", help="replace config exclusions with justified explicit exclusions")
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
        exclusions = None
        if args.exclude is not None:
            exclusions = {}
            for value in args.exclude:
                key, separator, reason = value.partition("=")
                if not separator or not reason.strip() or key in exclusions:
                    raise ValueError("each --exclude must be a unique TECHNOLOGY=REASON")
                exclusions[key] = {"reason": reason, "source": "explicit CLI declaration"}
        data=report(args.root, profiles=args.profile, domains=args.domain, auto=not args.all,
                                 capabilities=args.capability, blocked=args.blocked,
                                 max_files=args.max_files, max_total_bytes=args.max_total_bytes,
                                 use_config=not args.no_config, exclusions=exclusions)
        if args.brief or args.focus or args.limit is not None:
            data=brief(data,10 if args.limit is None else args.limit,args.focus)
        print(json.dumps(data,indent=2))
    except ValueError as exc:
        parser.error(str(exc))
