"""Conservative project-profile recommendations with transitive prerequisites."""
import argparse
import json
from pathlib import Path

from validate_registry import validate


def recommend(registry, domains, capabilities, blocked, profiles=()):
    domains, capabilities, blocked = map(set, (domains, capabilities, blocked))
    if capabilities & blocked:
        raise ValueError("conflicting capability declarations")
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
        conflicts = sorted(required & blocked)
        missing = sorted(required - capabilities - blocked)
        directly_blocked = key in blocked
        status = "blocked" if conflicts or directly_blocked else "investigate" if missing else "candidate"
        results.append({
            "technology": key,
            "domain": entry["domain"],
            "status": status,
            "explicitly_blocked": directly_blocked,
            "declared_available": key in capabilities,
            "unknown_prerequisites": missing,
            "blocked_prerequisites": conflicts,
            "internal_dependency_order": internal,
            "external_prerequisites": sorted(external),
            "alternatives": entry["alternatives"],
            "profiles": profile_matches[key],
            "use_when": entry.get("use_when"),
            "validation": entry.get("validation"),
            "runtime_verified": False
        })
    # Recommendation priority is illustrative; dependency order is separate.
    return sorted(results, key=lambda x: (
        {"candidate": 0, "investigate": 1, "blocked": 2}[x["status"]],
        priority.get(x["technology"], len(by_id)),
        x["technology"]
    ))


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
        result = recommend(registry, args.domain, args.capability, args.blocked, args.profile)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
