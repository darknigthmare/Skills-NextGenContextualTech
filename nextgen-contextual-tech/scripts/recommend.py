"""Conservative project-profile recommendations with transitive prerequisites."""
import argparse
import json
from pathlib import Path

from validate_registry import validate
from project_config import validate_config, validate_selection


def recommend(registry, domains, capabilities, blocked, profiles=(), *, exclusions=None, priorities=None, strict=False):
    domains, capabilities, blocked = map(set, (domains, capabilities, blocked))
    if capabilities & blocked:
        raise ValueError("conflicting capability declarations: " + ", ".join(sorted(capabilities & blocked)))
    exclusions, priorities = exclusions or {}, priorities or {}
    validate_config({"schema_version": 1, "exclusions": exclusions, "priorities": priorities}, registry)
    if strict:
        validate_selection(registry, profiles, domains, capabilities, blocked)
    if capabilities & set(exclusions):
        raise ValueError("contradictory available and excluded technologies: " + ", ".join(sorted(capabilities & set(exclusions))))
    by_id = {entry["id"]: entry for entry in registry["entries"]}
    profile_map = registry.get("profiles", {})
    requested = list(dict.fromkeys(profiles))
    if set(requested) - set(profile_map):
        raise ValueError("unknown profile: " + ", ".join(sorted(set(requested) - set(profile_map))))

    # Include internal prerequisites recursively. External identifiers remain
    # explicit capability checks; never infer them from an engine name.
    def closure(key):
        done, active, internal, external = set(), set(), [], set()
        def visit(node):
            if node in active:
                raise ValueError("dependency cycle involving " + node)
            if node in done:
                return
            active.add(node)
            for dep in by_id[node]["prerequisites"]:
                if dep in by_id:
                    visit(dep)
                    if dep not in internal:
                        internal.append(dep)
                else:
                    external.add(dep)
            active.remove(node)
            done.add(node)
        visit(key)
        return internal, external

    selected = set(by_id) if not requested else set()
    profile_matches = {key: [] for key in by_id}
    priority = {}
    for profile in requested:
        for index, key in enumerate(profile_map[profile]):
            if key not in by_id:
                raise ValueError(f"unknown technology in profile {profile}: {key}")
            internal, _ = closure(key)
            for candidate in [*internal, key]:
                selected.add(candidate)
                if profile not in profile_matches[candidate]:
                    profile_matches[candidate].append(profile)
                priority[candidate] = min(index, priority.get(candidate, index))

    results = []
    for key in sorted(selected):
        entry = by_id[key]
        if domains and entry["domain"] not in domains:
            continue
        internal, external = closure(key)
        required = set(internal) | external
        conflicts = sorted(required & (blocked | set(exclusions)))
        missing = sorted(required - capabilities - blocked - set(exclusions))
        directly_blocked = key in blocked
        status = "excluded" if key in exclusions else "blocked" if conflicts or directly_blocked else "investigate" if missing else "candidate"
        assessment = priorities.get(key)
        if assessment:
            assessment = {**assessment, "score": round(assessment["benefit"] * assessment["confidence"] /
                          (assessment["effort"] * (1 + assessment["risk"])), 6),
                          "basis": "explicit_estimate", "measured_gain": None}
        results.append({
            "technology": key,
            "domain": entry["domain"],
            "status": status,
            "explicitly_blocked": directly_blocked,
            "declared_available": key in capabilities,
            "unknown_prerequisites": missing,
            "blocked_prerequisites": conflicts,
            "excluded_prerequisites": sorted(required & set(exclusions)),
            "exclusion": exclusions.get(key),
            "internal_dependency_order": internal,
            "external_prerequisites": sorted(external),
            "alternatives": entry["alternatives"],
            "profiles": profile_matches[key],
            "use_when": entry.get("use_when"),
            "validation": entry.get("validation"),
            "priority_assessment": assessment,
            "runtime_verified": False
        })
    # Recommendation priority is illustrative; dependency order is separate.
    return sorted(results, key=lambda x: (
        {"candidate": 0, "investigate": 1, "blocked": 2, "excluded": 3}[x["status"]],
        0 if x["priority_assessment"] is not None else 1,
        -(x["priority_assessment"]["score"] if x["priority_assessment"] else 0),
        priority.get(x["technology"], len(by_id)),
        x["technology"]
    ))


def execution_plan(registry, recommendations):
    """Topological review sequence; readiness remains a distinct declaration."""
    entries = {row["id"]: row for row in registry["entries"]}
    rows = {row["technology"]: row for row in recommendations}
    selected = {key for key, row in rows.items() if row["status"] not in {"blocked", "excluded"} and not row["declared_available"]}
    active, done, ordered = set(), set(), []
    def visit(key):
        if key in active:
            raise ValueError("execution plan dependency cycle involving " + key)
        if key in done:
            return
        active.add(key)
        for dependency in rows[key].get("internal_dependency_order", entries[key]["prerequisites"]):
            if dependency in selected:
                visit(dependency)
        active.remove(key)
        done.add(key)
        ordered.append(key)
    for row in recommendations:
        if row["technology"] in selected:
            visit(row["technology"])
    return {"steps": [{"technology": key, "status": rows[key]["status"],
                       "prerequisites_to_verify": rows[key]["unknown_prerequisites"],
                       "dependencies_outside_selection": [dep for dep in rows[key]["internal_dependency_order"] if dep not in rows],
                       "action": "validate_on_target_before_implementation" if rows[key]["status"] == "candidate" else "resolve_prerequisites_before_implementation"}
                      for key in ordered],
            "candidate_order": [key for key in ordered if rows[key]["status"] == "candidate"],
            "blocked": [key for key, row in rows.items() if row["status"] == "blocked"],
            "excluded": [key for key, row in rows.items() if row["status"] == "excluded"],
            "interpretation": "Dependencies precede dependents. Completing a planned step does not automatically declare its capability available.",
            "runtime_verified": False}


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1] / "assets/technology-registry.json"
    registry = json.loads(path.read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain", action="append", default=[])
    parser.add_argument("--capability", action="append", default=[])
    parser.add_argument("--blocked", action="append", default=[])
    parser.add_argument("--profile", action="append", default=[], choices=sorted(registry.get("profiles", {})))
    args = parser.parse_args()
    errors = validate(registry)
    if errors:
        parser.error("; ".join(errors))
    try:
        result = recommend(registry, args.domain, args.capability, args.blocked, args.profile, strict=True)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
