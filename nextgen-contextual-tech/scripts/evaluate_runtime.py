"""Evaluate repeated capture groups against explicit metric budgets.

A pass means the supplied capture data meets the specified numerical gates.
It is not proof of provenance, implementation quality, or gameplay equivalence.
"""
import argparse
import json
import math
import statistics
from pathlib import Path

from capture_runtime import METRICS, load_json, validate_capture

STATS = {"median", "p95", "p99", "max"}
GATE_FIELDS = {"metric", "max_after", "max_regression_pct"}


def stat_value(values, kind):
    ordered = sorted(values)
    if kind == "median":
        return statistics.median(ordered)
    if kind == "max":
        return ordered[-1]
    percentile = .95 if kind == "p95" else .99
    return ordered[math.ceil(percentile * len(ordered)) - 1]


def validate_budgets(budgets):
    if not isinstance(budgets, dict) or not isinstance(budgets.get("gates"), list) or not budgets["gates"]:
        raise ValueError("budgets must contain at least one gate")
    for key, default in (("min_runs", 3), ("min_frames", 120)):
        value = budgets.get(key, default)
        if type(value) is not int or value < 1:
            raise ValueError(key + " must be a positive integer")
    seen = set()
    for gate in budgets["gates"]:
        if not isinstance(gate, dict) or set(gate) - GATE_FIELDS:
            raise ValueError("invalid gate")
        metric = gate.get("metric")
        if not isinstance(metric, str) or metric.count(".") != 1:
            raise ValueError("metric must be FIELD.STAT")
        field, kind = metric.split(".")
        if field not in METRICS or kind not in STATS or metric in seen:
            raise ValueError("unknown or duplicate gate metric: " + metric)
        seen.add(metric)
        if not any(k in gate for k in ("max_after", "max_regression_pct")):
            raise ValueError("gate needs a threshold")
        for key in ("max_after", "max_regression_pct"):
            if key in gate:
                value = gate[key]
                if type(value) not in (int, float) or not 0 <= value <= 1e12 or not math.isfinite(value):
                    raise ValueError(key + " must be finite and non-negative")


def capture_checks(before, after, budgets):
    captures = [*before, *after]
    if not before or not after:
        raise ValueError("both capture groups must be non-empty")
    for capture in captures:
        validate_capture(capture)
    ids = [c["capture_id"] for c in captures]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate capture_id across comparison")
    baseline = captures[0]
    # Compare serialized config to distinguish differing JSON types.
    config = json.dumps(baseline["config"], sort_keys=True, allow_nan=False)
    if any(json.dumps(c["config"], sort_keys=True, allow_nan=False) != config for c in captures[1:]):
        raise ValueError("capture configurations differ")
    if any(c["warmup_frames"] != baseline["warmup_frames"] for c in captures[1:]):
        raise ValueError("warmup policies differ")
    if any(c.get("normalization") != baseline.get("normalization") for c in captures[1:]):
        raise ValueError("CSV normalization policies differ")
    if any(c["source"] != baseline["source"] for c in captures[1:]):
        raise ValueError("measurement source differs")
    if len({c["revision"] for c in before}) != 1 or len({c["revision"] for c in after}) != 1:
        raise ValueError("mixed revisions within one capture group")
    reasons = []
    min_runs = budgets.get("min_runs", 3)
    min_frames = budgets.get("min_frames", 120)
    if len(before) < min_runs or len(after) < min_runs:
        reasons.append("insufficient repeated trials")
    if any(len(c["frames"]) < min_frames for c in captures):
        reasons.append("insufficient frame samples")
    if any(c["origin"] != "runtime" for c in captures):
        reasons.append("synthetic or unknown capture origin")
    if any(c["invalidated_intervals"] for c in captures):
        reasons.append("capture contains invalidated intervals; repeat uninterrupted")
    return reasons


def evaluate(before, after, budgets):
    validate_budgets(budgets)
    reasons = capture_checks(before, after, budgets)
    output = []
    for gate in budgets["gates"]:
        field, kind = gate["metric"].split(".")
        summaries = []
        incomplete = []
        for c in [*before, *after]:
            values = [frame.get(field) for frame in c["frames"]]
            present = [v for v in values if v is not None]
            if len(present) != len(values):
                incomplete.append({"capture_id": c["capture_id"], "present": len(present), "total": len(values)})
                continue
            summaries.append(stat_value(present, kind))
        result = {"metric": gate["metric"], "thresholds": {k:v for k,v in gate.items() if k != "metric"}}
        if incomplete:
            result.update(status="insufficient", missing_metric_samples=incomplete)
            output.append(result)
            continue
        b, a = summaries[:len(before)], summaries[len(before):]
        baseline = statistics.median(b)
        post = statistics.median(a)
        worst = max(a)
        regression = (100 * ((post-baseline)/baseline)) if baseline != 0 else None
        if regression is not None and not math.isfinite(regression):
            regression = None
        checks = {}
        if "max_after" in gate:
            checks["max_after"] = "pass" if worst <= gate["max_after"] else "fail"
        if "max_regression_pct" in gate:
            checks["max_regression_pct"] = ("insufficient" if regression is None else
                                           "pass" if regression <= gate["max_regression_pct"] else "fail")
        numeric_status = ("fail" if "fail" in checks.values() else
                          "insufficient" if "insufficient" in checks.values() else "pass")
        status = "insufficient" if reasons and numeric_status != "fail" else numeric_status
        result.update(status=status, numeric_status=numeric_status, before_runs=b, after_runs=a,
                      median_before=baseline, median_after=post, worst_after=worst,
                      regression_percent=regression, checks=checks)
        output.append(result)
    states = {row["status"] for row in output}
    overall = "fail" if "fail" in states else "insufficient" if reasons or "insufficient" in states else "pass"
    return {
        "status": overall, "evidence_limitations": reasons, "gates": output,
        "before_run_count": len(before), "after_run_count": len(after),
        "before_revision": before[0]["revision"], "after_revision": after[0]["revision"],
        "provenance_verified": False, "runtime_verified": False,
        "note": "Numerical gates only. Absolute thresholds use worst after run; regression uses medians of run statistics. Independently validate provenance, repeatability, visual/gameplay and compatibility."
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, nargs="+", required=True)
    parser.add_argument("--after", type=Path, nargs="+", required=True)
    parser.add_argument("--budgets", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = evaluate([load_json(p) for p in args.before], [load_json(p) for p in args.after],
                          load_json(args.budgets, 1_000_000))
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    # 0 = numerical pass, 1 = threshold failure, 2 = insufficient evidence.
    raise SystemExit({"pass": 0, "fail": 1, "insufficient": 2}[result["status"]])
