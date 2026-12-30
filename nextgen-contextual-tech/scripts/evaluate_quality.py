"""Compare declared content and matched PNG regression evidence.

The result is a threshold comparison, not a fidelity, gameplay or AAA certification.
No project files are modified. Pillow is optional, needed only for PNG checks.
"""
import argparse
import json
import math
from pathlib import Path, PurePosixPath

from capture_runtime import checked_path, load_json, nonblank
from evaluate_matrix import fingerprint

MAX_JSON = 8 * 1024 * 1024
MAX_IMAGE = 32 * 1024 * 1024
MAX_PIXELS = 8_388_608
MAX_VIEWS = 12
MAX_IDS = 250_000
TILE_GRID = 8
ORIGINS = {"static", "runtime", "unknown", "synthetic"}


def fields(obj, required, optional=()):
    if not isinstance(obj, dict) or not set(required) <= set(obj) or set(obj) - set(required) - set(optional):
        raise ValueError("unexpected or missing fields: expected " + ", ".join(sorted(required)))


def number(value, name, maximum=1e12):
    if type(value) not in (int, float) or not 0 <= value <= maximum or not math.isfinite(value):
        raise ValueError(f"{name} must be finite and between 0 and {maximum}")
    return value


def mapping(value, name, cap=1000):
    if not isinstance(value, dict) or len(value) > cap:
        raise ValueError(f"{name} must be a bounded object")
    for key in value:
        nonblank(key, name + " key")
    return value


def safe_relative(root, name, suffix, cap):
    nonblank(name, "evidence path")
    path = PurePosixPath(name)
    if path.is_absolute() or "\\" in name or ":" in name or ".." in path.parts or path.suffix.lower() != suffix:
        raise ValueError(f"expected a relative {suffix} path")
    result = root
    for part in path.parts:
        result /= part
        if result.is_symlink():
            raise ValueError("symlink evidence paths are not allowed")
    return checked_path(result, cap)


def validate_scope(scope):
    fields(scope, {"scene", "target", "settings", "method"}, {"extra"})
    for key in ("scene", "target", "method"):
        nonblank(scope[key], key)
    mapping(scope["settings"], "settings")
    fingerprint(scope)


def validate_contract(contract):
    fields(contract, {"version", "scope", "source", "expected_origin", "before_revision",
                      "after_revision", "before", "after", "metrics", "preserve_sets", "views", "manual_checks"})
    if type(contract["version"]) is not int or contract["version"] != 1:
        raise ValueError("unsupported contract version")
    validate_scope(contract["scope"])
    for key in ("source", "before_revision", "after_revision", "before", "after"):
        nonblank(contract[key], key)
    if contract["before_revision"] == contract["after_revision"] or contract["before"] == contract["after"]:
        raise ValueError("before and after must differ")
    if contract["expected_origin"] not in {"runtime", "static"}:
        raise ValueError("expected_origin must be static or runtime")
    metrics = mapping(contract["metrics"], "metrics")
    for key, gate in metrics.items():
        fields(gate, {"unit"}, {"min_after", "max_after", "max_decrease_pct", "max_increase_pct"})
        nonblank(gate["unit"], "metric unit")
        if len(gate) < 2:
            raise ValueError("metric gate needs a threshold")
        for threshold, value in gate.items():
            if threshold != "unit":
                number(value, threshold, 100 if threshold == "max_decrease_pct" else 1e12)
        if "min_after" in gate and "max_after" in gate and gate["min_after"] > gate["max_after"]:
            raise ValueError("inverted absolute metric range")
    sets = contract["preserve_sets"]
    if not isinstance(sets, list) or len(sets) > 1000:
        raise ValueError("preserve_sets must be an array")
    for key in sets:
        nonblank(key, "set name")
    if len(sets) != len(set(sets)):
        raise ValueError("duplicate preserve set")
    views = mapping(contract["views"], "views", MAX_VIEWS)
    if views and contract["expected_origin"] != "runtime":
        raise ValueError("visual evidence requires runtime origin")
    for view in views.values():
        fields(view, {"state", "channel_tolerance", "max_changed_pct", "max_tile_changed_pct", "max_mean_delta"})
        if not isinstance(view["state"], dict) or not view["state"]:
            raise ValueError("view requires explicit camera/UI state")
        fingerprint(view["state"])
        tolerance = view["channel_tolerance"]
        if type(tolerance) is not int or not 0 <= tolerance <= 254:
            raise ValueError("channel_tolerance must be an integer from 0 to 254")
        for key in ("max_changed_pct", "max_tile_changed_pct"):
            number(view[key], key, 100)
        number(view["max_mean_delta"], "max_mean_delta", 255)
    if not metrics and not sets and not views:
        raise ValueError("contract needs at least one measurable check")
    checks = contract["manual_checks"]
    if not isinstance(checks, list) or not checks:
        raise ValueError("explicit manual checks required")
    for check in checks:
        nonblank(check, "manual check")
    return contract


def validate_snapshot(data):
    fields(data, {"version", "revision", "scope", "source", "origin", "metrics", "sets", "views"})
    if type(data["version"]) is not int or data["version"] != 1:
        raise ValueError("unsupported snapshot version")
    validate_scope(data["scope"])
    for key in ("revision", "source"):
        nonblank(data[key], key)
    if data["origin"] not in ORIGINS:
        raise ValueError("bad snapshot origin")
    for metric in mapping(data["metrics"], "snapshot metrics").values():
        fields(metric, {"unit", "value"})
        nonblank(metric["unit"], "metric unit")
        if metric["value"] is not None:
            number(metric["value"], "metric")
    total = 0
    for ids in mapping(data["sets"], "snapshot sets").values():
        if not isinstance(ids, list):
            raise ValueError("content identity set must be a list")
        total += len(ids)
        if total > MAX_IDS:
            raise ValueError("snapshot identity count limit exceeded")
        for item in ids:
            nonblank(item, "stable content ID")
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate content ID in set")
    for view in mapping(data["views"], "snapshot views", MAX_VIEWS).values():
        fields(view, {"state", "file"})
        if not isinstance(view["state"], dict):
            raise ValueError("view state must be an object")
        fingerprint(view["state"])
        nonblank(view["file"], "image file")
    return data


def metric_result(before, after, gate):
    if (before is None or after is None or before["unit"] != gate["unit"] or after["unit"] != gate["unit"]
            or before["value"] is None or after["value"] is None):
        return {"status": "insufficient", "reason": "missing metric or incompatible units"}
    b, a = before["value"], after["value"]
    delta = (a - b) / b * 100 if b else None
    if delta is not None and not math.isfinite(delta):
        delta = None
    checks = {}
    if "min_after" in gate:
        checks["min_after"] = "pass" if a >= gate["min_after"] else "fail"
    if "max_after" in gate:
        checks["max_after"] = "pass" if a <= gate["max_after"] else "fail"
    for key, direction in (("max_decrease_pct", -1), ("max_increase_pct", 1)):
        if key in gate:
            checks[key] = "insufficient" if delta is None else "pass" if delta * direction <= gate[key] else "fail"
    return {"status": aggregate(checks.values()), "before": b, "after": a,
            "unit": gate["unit"], "change_pct": delta, "checks": checks}


def aggregate(states):
    states = set(states)
    return "fail" if "fail" in states else "insufficient" if "insufficient" in states or not states else "pass"


def read_png(path):
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError("PNG checks need optional Pillow; install in an approved environment") from exc
    # Reject 16-bit and indexed inputs before Pillow can implicitly convert them.
    with path.open("rb") as stream:
        header = stream.read(29)
    if (len(header) != 29 or header[:8] != b"\x89PNG\r\n\x1a\n"
            or header[8:16] != b"\x00\x00\x00\x0dIHDR" or header[24] != 8 or header[25] not in (2, 6)):
        raise ValueError("expected an 8-bit RGB or RGBA PNG")
    # Inspect before decoding; bound memory and refuse implicit conversion/resizing.
    try:
        with Image.open(path, formats=["PNG"]) as image:
            if image.width * image.height > MAX_PIXELS or image.width < 1 or image.height < 1:
                raise ValueError("PNG pixel limit exceeded")
            if image.mode not in {"RGB", "RGBA"} or getattr(image, "n_frames", 1) != 1 or "transparency" in image.info:
                raise ValueError("expected single-frame RGB or opaque RGBA PNG")
            metadata = tuple(image.info.get(key) for key in ("icc_profile", "gamma", "srgb", "chromaticity"))
            image.load()
            if image.mode == "RGBA" and image.getchannel("A").getextrema() != (255, 255):
                raise ValueError("transparent PNG must be composited consistently by the capture pipeline")
            return image.convert("RGB"), metadata
    except Image.DecompressionBombError as exc:
        raise ValueError("unsafe image dimensions") from exc


def compare_png(before, after, gate):
    a, meta_a = read_png(before)
    from PIL import ImageChops
    b, meta_b = read_png(after)
    if a.size != b.size or meta_a != meta_b:
        raise ValueError("PNG dimensions or color encoding differ")
    width, height = a.size
    diff = ImageChops.difference(a, b)
    r, g, blue = diff.split()
    peak = ImageChops.lighter(ImageChops.lighter(r, g), blue)
    tolerance = gate["channel_tolerance"]
    pixels = width * height
    changed = 100 * sum(peak.histogram()[tolerance+1:]) / pixels
    histogram = diff.histogram()
    mean = sum((i % 256) * v for i, v in enumerate(histogram)) / (3 * pixels)
    gx, gy = min(TILE_GRID, width), min(TILE_GRID, height)
    worst = {"changed_pct": -1, "bounds_px": None}
    for y in range(gy):
        for x in range(gx):
            box = (x*width//gx, y*height//gy, (x+1)*width//gx, (y+1)*height//gy)
            tile = peak.crop(box)
            fraction = 100 * sum(tile.histogram()[tolerance+1:]) / (tile.width*tile.height)
            if fraction > worst["changed_pct"]:
                worst = {"changed_pct": fraction, "bounds_px": list(box)}
    checks = {key: "pass" if observed <= gate[key] else "fail" for key, observed in (
        ("max_changed_pct", changed), ("max_tile_changed_pct", worst["changed_pct"]), ("max_mean_delta", mean))}
    return {"status": aggregate(checks.values()), "size": [width,height], "changed_pct": changed,
            "mean_channel_delta": mean, "worst_tile": worst, "checks": checks,
            "note": "Pixel difference threshold only. Review intentional effects, temporal behavior and fidelity manually."}


def evaluate_quality(contract, root):
    root = Path(root).resolve(strict=True)
    validate_contract(contract)
    report = {"status": "insufficient", "coverage_issues": [], "metrics": {}, "sets": {}, "views": {},
              "manual_checks_pending": contract["manual_checks"], "manual_review_complete": False,
              "provenance_verified": False, "runtime_verified": False,
              "note": "A threshold pass is not approval; inspect authored scope, origin, gameplay, accessibility and fidelity independently."}
    snapshots, used_files = {}, set()

    def evidence(name, suffix, cap):
        path = safe_relative(root, name, suffix, cap)
        stat = path.stat()
        key = (stat.st_dev, stat.st_ino)
        if key in used_files:
            raise ValueError("evidence file reused (including hard link)")
        used_files.add(key)
        return path

    for role in ("before", "after"):
        try:
            path = evidence(contract[role], ".json", MAX_JSON)
            data = validate_snapshot(load_json(path, MAX_JSON))
            if data["revision"] != contract[role+"_revision"] or data["source"] != contract["source"]:
                raise ValueError("revision or source mismatch")
            if fingerprint(data["scope"]) != fingerprint(contract["scope"]):
                raise ValueError("snapshot scope mismatch")
            if data["origin"] != contract["expected_origin"]:
                raise ValueError("origin does not match required static/runtime evidence")
            snapshots[role] = data
        except (OSError, ValueError, TypeError, KeyError) as exc:
            report["coverage_issues"].append(f"{role}: {exc}")
    if len(snapshots) != 2:
        return report
    b, a = snapshots["before"], snapshots["after"]
    for key, gate in contract["metrics"].items():
        report["metrics"][key] = metric_result(b["metrics"].get(key), a["metrics"].get(key), gate)
    for key in contract["preserve_sets"]:
        if key not in b["sets"] or key not in a["sets"] or not b["sets"][key]:
            row = {"status": "insufficient", "reason": "missing or empty baseline identity set"}
        else:
            old, new = set(b["sets"][key]), set(a["sets"][key])
            removed = sorted(old-new)
            row = {"status": "fail" if removed else "pass", "before_count": len(old), "after_count": len(new),
                   "removed_count": len(removed), "removed_examples": removed[:100], "added_count": len(new-old)}
        report["sets"][key] = row
    for key, gate in contract["views"].items():
        try:
            paths = []
            for snapshot in (b, a):
                view = snapshot["views"].get(key)
                if view is None or fingerprint(view["state"]) != fingerprint(gate["state"]):
                    raise ValueError("missing view or mismatched camera/UI state")
                paths.append(evidence(view["file"], ".png", MAX_IMAGE))
            row = compare_png(*paths, gate)
        except (OSError, ValueError, TypeError, KeyError, ImportError) as exc:
            row = {"status": "insufficient", "reason": str(exc)}
        report["views"][key] = row
    report["status"] = aggregate(row["status"] for category in ("metrics","sets","views") for row in report[category].values())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contract", type=Path)
    args = parser.parse_args()
    try:
        report = evaluate_quality(load_json(args.contract, MAX_JSON), args.contract.parent)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc))
    return {"pass": 0, "fail": 1, "insufficient": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
