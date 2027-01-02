"""Assess source provenance metadata at an explicit date without claiming online verification."""
import argparse
from datetime import date
from pathlib import Path
from urllib.parse import urlparse
from toolkit_io import dumps, read_json
from validate_registry import validate


def inspect(registry, as_of, max_age_days=180):
    errors = validate(registry)
    if errors:
        raise ValueError("Invalid registry: " + "; ".join(errors[:8]))
    now = date.fromisoformat(as_of)
    if type(max_age_days) is not int or not 1 <= max_age_days <= 3650:
        raise ValueError("Invalid maximum source age")
    rows = []
    for e in registry["entries"]:
        source = e["source"]
        urls = [x.rstrip(".,);]") for x in source.split() if x.startswith("https://")]
        valid_urls = [u for u in urls if urlparse(u).hostname and not urlparse(u).username]
        checked = e.get("source_checked_on")
        status, age = "unverified", None
        if checked is not None:
            try:
                checked_date = date.fromisoformat(checked)
                age = (now - checked_date).days
                status = "invalid_future_date" if age < 0 else "stale" if age > max_age_days else "recent_metadata"
            except (TypeError, ValueError):
                status = "invalid_date"
        if not valid_urls:
            status = "missing_source_url"
        rows.append({"id": e["id"], "sources": valid_urls, "status": status, "age_days": age,
                     "compatibility_version": e.get("source_version", "unspecified"),
                     "support_verified": False})
    return {"version": 1, "as_of": now.isoformat(), "max_age_days": max_age_days,
            "counts": {s: sum(r["status"] == s for r in rows) for s in sorted({r["status"] for r in rows})},
            "entries": rows, "network_used": False,
            "meaning": "Source metadata triage only. Recent dates do not establish current engine/device support."}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--registry", type=Path, default=Path(__file__).resolve().parents[1]/"assets/technology-registry.json")
    p.add_argument("--as-of", required=True, help="YYYY-MM-DD, chosen by the operator")
    p.add_argument("--max-age-days", type=int, default=180)
    a = p.parse_args()
    try:
        print(dumps(inspect(read_json(a.registry), a.as_of, a.max_age_days)), end="")
    except (OSError, ValueError, TypeError) as exc:
        p.error(str(exc))
