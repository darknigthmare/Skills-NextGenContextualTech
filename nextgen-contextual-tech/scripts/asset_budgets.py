"""Explicit category/total budgets for a bounded local inventory; no preset targets."""
from fnmatch import fnmatchcase
import math
from pathlib import PurePosixPath

LIMITS = {"max_files": "files", "max_bytes": "bytes", "max_triangles": "triangles",
          "max_materials": "materials", "max_texture_mip_bytes": "texture_mip_bytes"}


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def patterns(values, name):
    need(isinstance(values, list) and 1 <= len(values) <= 64
         and all(isinstance(v, str) and 0 < len(v) <= 512 and not v.startswith("/")
                 and ".." not in PurePosixPath(v).parts and "\\" not in v for v in values),
         "invalid budget " + name)


def limits(values):
    need(isinstance(values, dict) and values and not set(values)-set(LIMITS), "invalid budget limits")
    need(all(type(v) in (float, int) and math.isfinite(v) and 0 <= v <= 1e15 for v in values.values()),
         "invalid budget value")


def validate_budget_policy(policy):
    need(isinstance(policy, dict) and not set(policy)-{"version", "categories", "totals", "ignore"}
         and type(policy.get("version")) is int and policy.get("version") == 1, "expected asset budget policy version 1")
    categories = policy.get("categories")
    need(isinstance(categories, list) and 1 <= len(categories) <= 64, "budget categories required")
    names = set()
    for category in categories:
        need(isinstance(category, dict) and set(category) == {"name", "patterns", "limits"}, "invalid category fields")
        name = category["name"]
        need(isinstance(name, str) and 0 < len(name) <= 80 and name not in names, "invalid or duplicate category name")
        names.add(name)
        patterns(category["patterns"], "patterns")
        limits(category["limits"])
    limits(policy.get("totals"))
    if "ignore" in policy:
        patterns(policy["ignore"], "ignore patterns")
    return policy


def matches(path, globs):
    # A leading **/ also matches files directly at the root, unlike fnmatch alone.
    return any(fnmatchcase(path, glob) or (glob.startswith("**/") and fnmatchcase(path, glob[3:])) for glob in globs)


def row_metrics(row):
    kind = row.get("asset_kind")
    texture_bytes = None
    if kind == "texture":
        if row.get("texture_memory_scope_complete", False):
            texture_bytes = row.get("texture_memory", {}).get("rgba8", {}).get("full_chain_bytes")
    elif kind == "resource":
        texture_bytes = 0
    elif row["path"].lower().endswith((".gltf", ".glb")):
        inventory = row.get("texture_inventory", {})
        if inventory.get("status") == "pass":
            # Local image files are counted as standalone inventory files. Count
            # only embedded/data-URI images inside the mesh record to avoid duplication.
            embedded = [i for i in inventory.get("images", []) if i.get("storage") != "external_local"]
            if all("rgba8" in i.get("texture_memory", {}) and i.get("texture_memory_scope_complete", False) for i in embedded):
                texture_bytes = sum(i["texture_memory"]["rgba8"]["full_chain_bytes"] for i in embedded)
    # OBJ material libraries are deliberately not resolved; a texture-memory budget
    # cannot give those meshes a zero-memory pass.
    return {"files": 1, "bytes": row.get("bytes"),
            "triangles": row.get("triangles") if kind == "mesh" else 0,
            "materials": row.get("materials") if kind == "mesh" else 0,
            "texture_mip_bytes": texture_bytes}


def group_report(rows, unknown, configured, incomplete=False):
    metrics = [row_metrics(row) for row in rows]
    checks, totals = {}, {}
    for key, limit in configured.items():
        metric = LIMITS[key]
        values = [row[metric] for row in metrics]
        known = sum(v for v in values if v is not None)
        missing = [rows[i]["path"] for i, v in enumerate(values) if v is None]
        complete = not (missing or unknown or incomplete) and bool(rows)
        status = "review" if known > limit else "within" if complete else "unknown"
        totals[metric] = {"known_total": known, "complete": complete, "unmeasured": missing}
        checks[key] = {"limit": limit, "known_total": known, "status": status}
    states = [c["status"] for c in checks.values()]
    return {"status": "review" if "review" in states else "unknown" if "unknown" in states else "pass",
            "files": [r["path"] for r in rows], "unassessed_files": sorted(set(unknown)),
            "totals": totals, "checks": checks}


def evaluate_budgets(report, policy):
    validate_budget_policy(policy)
    ignored, rows = [], []
    ignore = policy.get("ignore", [])
    supported = {row["path"] for row in report["assets"]}
    additional = [dict(row, asset_kind="resource") for row in report["coverage"].get("supporting_files", [])
                  if row["path"] not in supported]
    for row in report["assets"] + additional:
        if matches(row["path"], ignore):
            ignored.append(row["path"])
        else:
            rows.append(row)
    coverage = report["coverage"]
    unknown = set(coverage.get("unrecognized_files", [])) | {r[0] for r in coverage["skipped"]}
    unknown.update(coverage.get("unresolved_asset_inspections", []))
    unknown = {p for p in unknown if not matches(p, ignore)}
    ignored.extend(p for p in coverage.get("unrecognized_files", []) if matches(p, ignore))
    assignments, unassigned, ambiguous = {}, [], []
    for path in [row["path"] for row in rows] + sorted(unknown):
        found = [c["name"] for c in policy["categories"] if matches(path, c["patterns"])]
        if len(found) == 1:
            assignments[path] = found[0]
        elif not found:
            unassigned.append(path)
        else:
            ambiguous.append(path)
    incomplete = coverage["truncated"] or coverage["skipped_count"] > len(coverage["skipped"])
    categories = []
    for category in policy["categories"]:
        result = group_report([r for r in rows if assignments.get(r["path"]) == category["name"]],
                              [p for p in unknown if assignments.get(p) == category["name"]],
                              category["limits"], incomplete or bool(ambiguous))
        result["name"] = category["name"]
        categories.append(result)
    total = group_report(rows, list(unknown), policy["totals"], incomplete or bool(unassigned or ambiguous))
    states = [c["status"] for c in categories] + [total["status"]]
    status = "review" if "review" in states else "unknown" if "unknown" in states else "pass"
    return {"version": 1, "status": status, "categories": categories, "totals": total,
            "unassigned_files": sorted(set(unassigned)), "ambiguous_files": sorted(set(ambiguous)),
            "explicitly_ignored": sorted(set(ignored)), "complete_for_policy": status == "pass",
            "scope": "Declared files and categories only. No runtime instance multiplication or GPU allocations.",
            "texture_memory_basis": "RGBA8 full-chain estimate per inventoried image, without driver alignment; "
                                    "embedded images counted per model, local images counted once by path."}
