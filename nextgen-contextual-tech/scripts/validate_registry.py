"""Validate registry structure and internal prerequisite cycles."""
import json
import re
import sys
from pathlib import Path

def validate(data):
    errors = []
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return ["entries must be a list"]
    if "version" in data and (type(data["version"]) is not int or data["version"] < 1):
        errors.append("invalid registry version")
    def valid_id(value):
        return isinstance(value, str) and bool(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", value))
    graph = {}
    for entry in entries:
        if not isinstance(entry, dict):
            errors.append("entry must be an object")
            continue
        key = entry.get("id")
        if not valid_id(key) or key in graph:
            errors.append("invalid or duplicate id")
            continue
        for field in ("domain", "maturity", "source"):
            if not isinstance(entry.get(field), str) or not entry[field].strip():
                errors.append(f"{key}: missing {field}")
        for field in ("prerequisites", "alternatives"):
            value = entry.get(field)
            if not isinstance(value, list) or any(not valid_id(x) for x in value):
                errors.append(f"{key}: invalid {field}")
            elif len(value) != len(set(value)):
                errors.append(f"{key}: duplicate {field}")
            elif field == "alternatives" and key in value:
                errors.append(f"{key}: self alternative")
        for field in ("use_when", "validation"):
            if field in entry and (not isinstance(entry[field], str) or not entry[field].strip()):
                errors.append(f"{key}: invalid {field}")
        if "dimension" in entry and entry["dimension"] != "3d":
            errors.append(f"{key}: invalid dimension")
        deps = entry.get("prerequisites")
        graph[key] = [x for x in deps if isinstance(x,str)] if isinstance(deps,list) else []
    profiles = data.get("profiles", {})
    if not isinstance(profiles, dict):
        errors.append("profiles must be an object")
    else:
        for name, ids in profiles.items():
            if not valid_id(name) or not isinstance(ids, list) or not ids or any(not valid_id(x) for x in ids):
                errors.append(f"invalid profile: {name}")
                continue
            if len(ids) != len(set(ids)):
                errors.append(f"{name}: duplicate technology")
            for key in ids:
                if key not in graph:
                    errors.append(f"{name}: unknown technology {key}")
    active, done = set(), set()
    def visit(key):
        if key in active:
            errors.append("dependency cycle: " + key)
            return
        if key in done or key not in graph:
            return
        active.add(key)
        for dep in graph[key]:
            visit(dep)
        active.remove(key)
        done.add(key)
    for key in graph:
        visit(key)
    return errors

if __name__ == "__main__":
    path = Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parents[1]/"assets/technology-registry.json"
    errors = validate(json.loads(path.read_text(encoding="utf-8")))
    print("\n".join(errors) if errors else "Registry checks passed")
    sys.exit(bool(errors))
