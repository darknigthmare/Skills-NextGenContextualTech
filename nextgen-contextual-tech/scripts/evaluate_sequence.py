"""Flag motion changes in synchronized PNG captures of two game revisions."""
import argparse
import json
from pathlib import Path

from evaluate_quality import (MAX_IMAGE, MAX_JSON, fields, fingerprint, load_json,
                              nonblank, number, read_png, safe_relative, validate_scope)

MAX_FRAMES = 120
MAX_BYTES = 384 * 1024**2
MAX_TOTAL_PIXELS = 256 * 1024**2


def check(ok, message):
    if not ok:
        raise ValueError(message)


def validate_sequence(contract):
    fields(contract, {"version", "scope", "source", "before_revision", "after_revision",
                      "before", "after", "frame_count", "step_ms", "tolerance_ms", "gates"})
    check(type(contract["version"]) is int and contract["version"] == 1, "invalid version")
    validate_scope(contract["scope"])
    for key in ("before", "after", "source", "before_revision", "after_revision"):
        nonblank(contract[key], key)
    check(contract["before_revision"] != contract["after_revision"], "distinct revisions required")
    n = contract["frame_count"]
    check(type(n) is int and 3 <= n <= MAX_FRAMES, "expected 3 to 120 frames per sequence")
    step = number(contract["step_ms"], "step_ms", 60000)
    tol = number(contract["tolerance_ms"], "tolerance_ms", 60000)
    check(0.001 <= step and tol < step / 2, "ambiguous or invalid sampling cadence")
    gates = contract["gates"]
    fields(gates, {"channel_tolerance", "max_new_motion_pct", "max_new_flash_pct",
                   "max_lost_motion_pct", "freeze_intervals"})
    t = gates["channel_tolerance"]
    check(type(t) is int and 0 <= t <= 254, "invalid channel_tolerance")
    for key in ("max_new_motion_pct", "max_new_flash_pct", "max_lost_motion_pct"):
        number(gates[key], key, 100)
    k = gates["freeze_intervals"]
    check(type(k) is int and 2 <= k < n, "invalid freeze interval count")


def read_run(contract, role, evidence):
    path = evidence(contract[role], ".json", MAX_JSON)
    capture = load_json(path, MAX_JSON)
    fields(capture, {"version", "scope", "source", "origin", "revision", "frames"})
    check(type(capture["version"]) is int and capture["version"] == 1, "invalid capture version")
    check(capture["origin"] == "runtime", f"{role} requires declared runtime origin")
    check(capture["revision"] == contract[role+"_revision"], f"{role} revision mismatch")
    check(capture["source"] == contract["source"], f"{role} source mismatch")
    check(fingerprint(capture["scope"]) == fingerprint(contract["scope"]), f"{role} scope mismatch")
    frames = capture["frames"]
    check(isinstance(frames, list) and len(frames) == contract["frame_count"], f"{role} frame count mismatch")
    result = []
    for i, frame in enumerate(frames):
        fields(frame, {"index", "time_ms", "state", "file"})
        check(type(frame["index"]) is int and frame["index"] == i, f"{role} missing or reordered frame {i}")
        time = number(frame["time_ms"], "time_ms")
        check(abs(time-i*contract["step_ms"]) <= contract["tolerance_ms"], f"{role} timestamp drift at {i}")
        check(isinstance(frame["state"], dict) and frame["state"], f"{role} missing camera or replay state at {i}")
        result.append((time, fingerprint(frame["state"]), evidence(frame["file"], ".png", MAX_IMAGE)))
    return result


def motion(a, b, lookup):
    """Binary mask of RGB change over tolerance."""
    from PIL import ImageChops
    r, g, blue = ImageChops.difference(a, b).split()
    return ImageChops.lighter(ImageChops.lighter(r, g), blue).point(lookup)


def flash(a, c, first_motion, second_motion, lookup):
    """A→B and B→C changed at this pixel while A and C agree."""
    from PIL import ImageChops
    both = ImageChops.darker(first_motion, second_motion)
    return ImageChops.subtract(both, motion(a, c, lookup))


def difference_percent(left, right):
    from PIL import ImageChops
    exclusive = ImageChops.subtract(left, right)
    return 100 * exclusive.histogram()[255] / (left.width * left.height)


def evaluate_sequence(contract, root):
    root = Path(root).resolve(strict=True)
    validate_sequence(contract)
    report = {"status": "insufficient", "coverage_issues": [], "intervals": [], "flags": [],
              "provenance_verified": False, "runtime_verified": False, "manual_review_complete": False,
              "note": "Pixel-change thresholds only. Review each flagged interval in motion and verify capture alignment."}
    used = set()
    total_bytes = total_pixels = 0

    def evidence(name, suffix, cap):
        nonlocal total_bytes
        path = safe_relative(root, name, suffix, cap)
        stat = path.stat()
        key = (stat.st_dev, stat.st_ino)
        check(key not in used, "reused capture file or hard link")
        used.add(key)
        total_bytes += stat.st_size
        check(total_bytes <= MAX_BYTES, "aggregate byte budget exceeded")
        return path

    try:
        before, after = [read_run(contract, role, evidence) for role in ("before", "after")]
        gates = contract["gates"]
        lookup = [255 if v > gates["channel_tolerance"] else 0 for v in range(256)]
        signature = prior = older = previous_masks = None
        quiet = 0
        for i, (left, right) in enumerate(zip(before, after)):
            check(abs(left[0]-right[0]) <= contract["tolerance_ms"], f"timestamps disagree at {i}")
            check(left[1] == right[1], f"state mismatch at {i}")
            pair = []
            for entry in (left, right):
                image, metadata = read_png(entry[2])
                total_pixels += image.width * image.height
                check(total_pixels <= MAX_TOTAL_PIXELS, "aggregate pixel budget exceeded")
                if signature is None:
                    signature = (image.size, metadata)
                check((image.size, metadata) == signature, f"resolution or color metadata differs at {i}")
                pair.append(image)
            if prior is not None:
                masks = [motion(prior[j], pair[j], lookup) for j in (0,1)]
                new = difference_percent(masks[1], masks[0])
                lost = difference_percent(masks[0], masks[1])
                row = {"from": i-1, "to": i, "before_ms": left[0], "after_ms": right[0],
                       "new_motion_pct": new, "lost_motion_pct": lost}
                if new > gates["max_new_motion_pct"]:
                    report["flags"].append({"kind": "jump_candidate", "from": i-1, "to": i})
                quiet = quiet + 1 if lost > gates["max_lost_motion_pct"] else 0
                if quiet == gates["freeze_intervals"]:
                    report["flags"].append({"kind": "freeze_candidate", "from": i-quiet, "to": i})
                elif quiet > gates["freeze_intervals"]:
                    freeze = next(x for x in reversed(report["flags"]) if x["kind"] == "freeze_candidate")
                    freeze["to"] = i
                if older is not None:
                    flashes = [flash(older[j], pair[j], previous_masks[j], masks[j], lookup) for j in (0,1)]
                    row["new_flash_pct"] = difference_percent(flashes[1], flashes[0])
                    if row["new_flash_pct"] > gates["max_new_flash_pct"]:
                        report["flags"].append({"kind": "flicker_candidate", "from": i-2, "to": i})
                report["intervals"].append(row)
                previous_masks = masks
            older, prior = prior, pair
        report.update(status="fail" if report["flags"] else "pass", matched_frames=len(before),
                      dimensions_px=list(signature[0]))
    except (OSError, ValueError, TypeError, KeyError, ImportError, RecursionError, SyntaxError) as exc:
        report["coverage_issues"].append(str(exc))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contract", type=Path)
    args = parser.parse_args()
    try:
        report = evaluate_sequence(load_json(args.contract, MAX_JSON), args.contract.parent)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
        parser.error(str(exc))
    return {"pass": 0, "fail": 1, "insufficient": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
