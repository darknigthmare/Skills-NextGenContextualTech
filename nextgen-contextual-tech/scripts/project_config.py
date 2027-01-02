"""Read and validate root-local .nextgen.json declarations without executing them."""
import hashlib
import json
import math
import re
import stat
from pathlib import Path

MAX_BYTES = 128 * 1024
ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
FIELDS = {"schema_version", "project_id", "profiles", "domains", "capabilities", "exclusions", "priorities"}


def identifiers(registry):
    entries = registry["entries"]
    return ({row["id"] for row in entries}, {row["domain"] for row in entries},
            set(registry.get("profiles", {})),
            {row["id"] for row in entries} | {key for row in entries for key in row["prerequisites"]})


def _object(value, path, allowed):
    if not isinstance(value, dict):
        raise ValueError(f"{path} must be an object")
    extra = set(value) - allowed
    if extra:
        raise ValueError(f"{path}: unknown fields: {', '.join(sorted(extra))}")


def _text(value, path, maximum=2000):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or "\x00" in value:
        raise ValueError(f"{path} must be nonempty text of at most {maximum} characters")


def _list(value, path):
    if not isinstance(value, list) or len(value) > 256 or any(not isinstance(item, str) or not ID.fullmatch(item) for item in value):
        raise ValueError(f"{path} must be a list of at most 256 identifiers")
    if len(value) != len(set(value)):
        raise ValueError(f"{path} contains duplicate identifiers")


def validate_selection(registry, profiles=(), domains=(), capabilities=(), blocked=()):
    """Strict entry points reject typos; declarations never establish runtime support."""
    _, known_domains, known_profiles, known_capabilities = identifiers(registry)
    for label, values, known in (("profile", profiles, known_profiles), ("domain", domains, known_domains),
                                 ("capability", capabilities, known_capabilities), ("blocked capability", blocked, known_capabilities)):
        if any(not isinstance(item, str) for item in values):
            raise ValueError(f"{label} identifiers must be strings")
        unknown = set(values) - known
        if unknown:
            raise ValueError(f"unknown {label}: {', '.join(sorted(unknown))}")
    overlap = set(capabilities) & set(blocked)
    if overlap:
        raise ValueError("contradictory capability declarations (available and blocked): " + ", ".join(sorted(overlap)))


def validate_config(data, registry=None):
    _object(data, ".nextgen.json", FIELDS)
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError(".nextgen.json.schema_version must be 1")
    if "project_id" in data:
        _text(data["project_id"], "project_id", 128)
    for field in ("profiles", "domains"):
        if field in data:
            _list(data[field], field)
    for field in ("capabilities", "exclusions", "priorities"):
        mapping = data.get(field, {})
        if not isinstance(mapping, dict) or len(mapping) > 1024:
            raise ValueError(f"{field} must be an object of at most 1024 entries")
        for key, row in mapping.items():
            if not isinstance(key, str) or not ID.fullmatch(key):
                raise ValueError(f"{field}: invalid identifier {key!r}")
            path = f"{field}.{key}"
            allowed = {"reason", "source"} | ({"status"} if field == "capabilities" else
                        {"benefit", "confidence", "effort", "risk"} if field == "priorities" else set())
            _object(row, path, allowed)
            for name in ("reason", "source"):
                _text(row.get(name), f"{path}.{name}")
            if field == "capabilities" and row.get("status") not in {"available", "blocked", "unknown"}:
                raise ValueError(f"{path}.status must be available, blocked or unknown")
            if field == "priorities":
                for name, lower, upper in (("benefit", 0, 5), ("confidence", 0, 1), ("effort", 1, 5), ("risk", 0, 5)):
                    number = row.get(name)
                    if type(number) not in (int, float) or not math.isfinite(number) or not lower <= number <= upper:
                        raise ValueError(f"{path}.{name} must be a finite number between {lower} and {upper}")
    overlap = {key for key, row in data.get("capabilities", {}).items() if row["status"] == "available"} & set(data.get("exclusions", {}))
    if overlap:
        raise ValueError("contradictory available and excluded technologies: " + ", ".join(sorted(overlap)))
    if registry is not None:
        tech, _, _, _ = identifiers(registry)
        validate_selection(registry, data.get("profiles", []), data.get("domains", []), data.get("capabilities", {}))
        for field in ("exclusions", "priorities"):
            unknown = set(data.get(field, {})) - tech
            if unknown:
                raise ValueError(f"{field}: unknown technology: {', '.join(sorted(unknown))}")
    return data


def _no_duplicates(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("duplicate JSON field: " + key)
        data[key] = value
    return data


def load_config(root, registry=None, enabled=True):
    root = Path(root)
    path = root / ".nextgen.json"
    metadata = {"path": ".nextgen.json", "scope": str(root.resolve()), "status": "disabled" if not enabled else "absent"}
    if not enabled or not (path.exists() or path.is_symlink()):
        return {}, metadata
    try:
        if root.is_symlink() or not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError("configuration must be a regular file in the selected project root")
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError(f"configuration exceeds {MAX_BYTES} bytes")
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_no_duplicates)
        validate_config(data, registry)
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        raise ValueError(f".nextgen.json: {exc}") from exc
    return data, metadata | {"status": "loaded", "schema_version": 1, "sha256": hashlib.sha256(raw).hexdigest()}


def resolve_context(registry, inferred_profiles, config, *, profiles=None, domains=None,
                    capabilities=None, blocked=None, auto=True, exclusions=None, priorities=None):
    """CLI/API fields override config fields; profiles then fall back to inference."""
    origins = {}
    if profiles is not None and profiles:
        selected_profiles, origins["profiles"] = list(dict.fromkeys(profiles)), "explicit"
    elif not auto:
        selected_profiles, origins["profiles"] = [], "all"
    elif "profiles" in config:
        selected_profiles, origins["profiles"] = config["profiles"], "config"
    else:
        selected_profiles, origins["profiles"] = inferred_profiles, "auto"
    selected_domains = list(dict.fromkeys(config.get("domains", []) if domains is None else domains))
    origins["domains"] = "config" if domains is None and "domains" in config else "explicit" if domains is not None else "default"
    declarations = {key: dict(row, origin="config", runtime_verified=False) for key, row in config.get("capabilities", {}).items()}
    supplied_available, supplied_blocked = set(capabilities or ()), set(blocked or ())
    validate_selection(registry, selected_profiles, selected_domains, supplied_available, supplied_blocked)
    # Overrides are per identifier: unrelated root-local declarations survive.
    for status, values in (("available", supplied_available), ("blocked", supplied_blocked)):
        for key in sorted(values):
            declarations[key] = {"status": status, "source": "explicit CLI/API declaration",
                                 "reason": "Declared by the caller; verify on the target runtime",
                                 "origin": "explicit", "runtime_verified": False}
    effective_exclusions = config.get("exclusions", {}) if exclusions is None else exclusions
    effective_priorities = config.get("priorities", {}) if priorities is None else priorities
    # Revalidate merged data so overrides cannot leave a contradictory decision.
    merged = {"schema_version": 1, "profiles": selected_profiles, "domains": selected_domains,
              "capabilities": {key: {k: row[k] for k in ("status", "reason", "source")} for key, row in declarations.items()},
              "exclusions": effective_exclusions, "priorities": effective_priorities}
    validate_config(merged, registry)
    return {"profiles": selected_profiles, "selection": origins["profiles"], "domains": selected_domains,
            "declared_capabilities": sorted(key for key, row in declarations.items() if row["status"] == "available"),
            "blocked": sorted(key for key, row in declarations.items() if row["status"] == "blocked"),
            "unknown_capabilities": sorted(key for key, row in declarations.items() if row["status"] == "unknown"),
            "capability_evidence": dict(sorted(declarations.items())), "origins": origins,
            "exclusions": effective_exclusions, "priorities": effective_priorities}
