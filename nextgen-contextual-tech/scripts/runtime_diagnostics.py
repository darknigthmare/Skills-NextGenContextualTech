"""Bounded, descriptive runtime diagnostics. Samples are retained, never filtered.

Run with one versioned JSON request; see references/runtime-diagnostics.md.
No measurement, provenance authentication, inferential test or leak proof occurs.
"""
import argparse
import json
import math
import statistics
from pathlib import Path

from capture_runtime import CONFIG_FIELDS, METRICS, checked_path, validate_capture

MAX_SAMPLES = 100_000
MAX_RUNS = 1_000
MAX_TOTAL_SAMPLES = 1_000_000
MAX_INPUT_BYTES = 16 * 1024 * 1024
MAX_NUMBER = 1e12
STATISTICS = {"median", "p95", "p99", "max"}


def _object(value, required, optional=(), name="object"):
    if not isinstance(value, dict) or set(value) - set(required) - set(optional) or set(required) - set(value):
        raise ValueError(f"{name} has missing or unknown fields")
    return value


def _number(value, name, minimum=0, maximum=MAX_NUMBER, positive=False):
    if type(value) not in (int, float) or not minimum <= value <= maximum or not math.isfinite(value) or (positive and value == 0):
        raise ValueError(f"{name} must be a finite number in the supported range")
    return value


def _integer(value, name, minimum=0, maximum=MAX_SAMPLES):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be a bounded integer")
    return value


def _text(value, name, limit=128):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{name} must be a nonblank string of at most {limit} characters")
    return value


def _list(value, name, maximum=MAX_SAMPLES, minimum=1):
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ValueError(f"{name} must be a bounded list")
    return value


def _values(samples_ms):
    _list(samples_ms, "samples_ms")
    for value in samples_ms:
        _number(value, "sample", positive=True)
    return samples_ms


def _clock(clock):
    _object(clock, ("kind", "id", "unit"), name="clock")
    if clock["kind"] != "monotonic" or clock["unit"] != "ms":
        raise ValueError("clock must explicitly declare monotonic milliseconds")
    _text(clock["id"], "clock.id")


def _window(start, end):
    _number(start, "capture_start_ms")
    _number(end, "capture_end_ms")
    if end <= start:
        raise ValueError("capture_end_ms must follow capture_start_ms")


def _stat(values, statistic):
    if statistic not in STATISTICS:
        raise ValueError("unsupported statistic")
    ordered = sorted(values)
    if statistic == "median":
        return statistics.median(ordered)
    if statistic == "max":
        return ordered[-1]
    return ordered[math.ceil((.95 if statistic == "p95" else .99) * len(ordered)) - 1]


def _summary(values):
    return {name: _stat(values, name) for name in ("median", "p95", "p99", "max")} if values else None


def analyze_stutters(samples_ms, budget_ms):
    """A stutter is one provided frame strictly above the explicit budget."""
    _values(samples_ms)
    _number(budget_ms, "budget_ms", positive=True)
    bursts, active = [], None
    count = 0
    excess = 0.0
    for index, value in enumerate(samples_ms):
        if value > budget_ms:
            count += 1
            excess += value - budget_ms
            if active is None:
                active = {"start_index": index, "end_index": index, "frames": 0, "excess_ms": 0.0}
                bursts.append(active)
            active["end_index"] = index
            active["frames"] += 1
            active["excess_ms"] += value - budget_ms
        else:
            active = None
    return {"status": "descriptive", "frame_count": len(samples_ms), "budget_ms": budget_ms,
            "over_budget_count": count, "over_budget_ratio": count / len(samples_ms),
            "total_excess_ms": excess, "maximum_frame_ms": max(samples_ms),
            "burst_count": len(bursts), "longest_burst_frames": max((b["frames"] for b in bursts), default=0),
            "bursts": bursts, "removed_samples": 0,
            "definition": "frame_ms > budget_ms; bursts are consecutive over-budget input indices"}


def _bounded_json(value, depth=0, counter=None):
    counter = [0] if counter is None else counter
    counter[0] += 1
    if depth > 12 or counter[0] > 10_000:
        raise ValueError("configuration is too large or deeply nested")
    if value is None or type(value) is bool:
        return
    if type(value) in (int, float):
        _number(value, "configuration number", minimum=-MAX_NUMBER)
    elif isinstance(value, str):
        if len(value) > 1024:
            raise ValueError("configuration string too long")
    elif isinstance(value, (list, dict)):
        if len(value) > 1000:
            raise ValueError("configuration collection too large")
        if isinstance(value, dict):
            for key in value:
                _text(key, "configuration key")
            children = value.values()
        else:
            children = value
        for item in children:
            _bounded_json(item, depth + 1, counter)
    else:
        raise ValueError("configuration must be JSON data")


def _captures(captures):
    _list(captures, "captures", MAX_RUNS)
    total = 0
    for capture in captures:
        _object(capture, ("version", "capture_id", "source", "revision", "origin", "config",
                          "warmup_frames", "invalidated_intervals", "frames"), ("normalization",), "capture")
        _list(capture["frames"], "frames")
        total += len(capture["frames"])
        if total > MAX_TOTAL_SAMPLES:
            raise ValueError("total sample limit exceeded")
        for field in ("capture_id", "source", "revision"):
            _text(capture[field], field)
        for field in ("warmup_frames", "invalidated_intervals"):
            _integer(capture[field], field, maximum=MAX_TOTAL_SAMPLES)
        _object(capture["config"], CONFIG_FIELDS, name="config")
        _bounded_json(capture["config"])
        if "normalization" in capture:
            _bounded_json(capture["normalization"])
        validate_capture(capture)
    ids = [c["capture_id"] for c in captures]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate capture_id")


def _policy(capture, with_seed=True):
    config = capture["config"] if with_seed else {k: v for k, v in capture["config"].items() if k != "seed"}
    return json.dumps([config, capture["source"], capture["warmup_frames"], capture.get("normalization")],
                      sort_keys=True, allow_nan=False, separators=(",", ":"))


def _metric(metric):
    if not isinstance(metric, str) or metric.count(".") != 1:
        raise ValueError("metric must be FIELD.STAT")
    field, statistic = metric.split(".")
    if field not in METRICS or statistic not in STATISTICS:
        raise ValueError("unsupported metric")
    return field, statistic


def _run_summary(capture, field, statistic):
    values = [frame.get(field) for frame in capture["frames"]]
    complete = all(value is not None for value in values)
    return {"capture_id": capture["capture_id"], "frame_count": len(values),
            "present_samples": sum(v is not None for v in values),
            "value": _stat(values, statistic) if complete else None}


def _evidence(captures):
    reasons = []
    if any(c["origin"] != "runtime" for c in captures):
        reasons.append("synthetic or unknown capture origin")
    if any(c["invalidated_intervals"] for c in captures):
        reasons.append("invalidated capture intervals")
    return reasons


def summarize_repetitions(captures, metric="frame_ms.p95", max_cv_percent=10, min_runs=3):
    """Compute sample SD/CV across per-run statistics; do not pool frames."""
    _captures(captures)
    field, statistic = _metric(metric)
    _number(max_cv_percent, "max_cv_percent")
    _integer(min_runs, "min_runs", 2, MAX_RUNS)
    if len({_policy(c) for c in captures}) != 1 or len({c["revision"] for c in captures}) != 1:
        raise ValueError("repetitions require identical policies, configurations and revision")
    per_run = [_run_summary(c, field, statistic) for c in captures]
    reasons = _evidence(captures)
    if len(captures) < min_runs:
        reasons.append("insufficient repeated runs")
    if any(r["value"] is None for r in per_run):
        reasons.append("incomplete metric samples; no partial-run statistic computed")
    complete = all(r["value"] is not None for r in per_run)
    values = [r["value"] for r in per_run] if complete else []
    mean = statistics.mean(values) if values else None
    sd = statistics.stdev(values) if len(values) >= 2 else None
    cv = 100 * sd / mean if sd is not None and mean else None
    if cv is not None and not math.isfinite(cv):
        cv = None
    if cv is None:
        reasons.append("coefficient of variation unavailable (missing evidence or zero mean)")
    return {"status": "insufficient" if reasons else "warning" if cv > max_cv_percent else "ok",
            "metric": metric, "revision": captures[0]["revision"], "source": captures[0]["source"],
            "per_run": per_run, "run_count": len(captures), "min_runs": min_runs,
            "mean_of_run_statistics": mean, "sample_sd": sd, "cv_percent": cv,
            "max_cv_percent": max_cv_percent, "variability_warning": cv is not None and cv > max_cv_percent,
            "reasons": reasons, "frames_pooled": False, "removed_samples": 0,
            "definition": "sample SD (n-1) / arithmetic mean of per-run statistics * 100"}


def compare_paired_runs(before, after, pairs, metric="frame_ms.p95", min_pairs=3):
    """Pair by explicit one-to-one capture IDs, never by list position."""
    _captures(before)
    _captures(after)
    _integer(min_pairs, "min_pairs", 2, MAX_RUNS)
    _list(pairs, "pairs", MAX_RUNS)
    field, statistic = _metric(metric)
    all_runs = before + after
    if sum(len(c["frames"]) for c in all_runs) > MAX_TOTAL_SAMPLES:
        raise ValueError("total sample limit exceeded")
    if len({c["capture_id"] for c in all_runs}) != len(all_runs):
        raise ValueError("capture IDs must be unique across both groups")
    if any(len({c["revision"] for c in group}) != 1 for group in (before, after)):
        raise ValueError("mixed revisions within one group")
    if len({_policy(c, with_seed=False) for c in all_runs}) != 1:
        raise ValueError("all non-seed configurations and measurement policies must match")
    left = {c["capture_id"]: c for c in before}
    right = {c["capture_id"]: c for c in after}
    used_left, used_right, pair_ids = set(), set(), set()
    results = []
    for pair in pairs:
        _object(pair, ("pair_id", "before_capture_id", "after_capture_id"), name="pair")
        for key in pair:
            _text(pair[key], key)
        pid, bid, aid = pair["pair_id"], pair["before_capture_id"], pair["after_capture_id"]
        if pid in pair_ids or bid in used_left or aid in used_right or bid not in left or aid not in right:
            raise ValueError("pairs must contain unique known IDs with no reused capture")
        pair_ids.add(pid); used_left.add(bid); used_right.add(aid)
        b, a = left[bid], right[aid]
        if _policy(b) != _policy(a):
            raise ValueError("paired configurations differ, including seed")
        bs, ass = _run_summary(b, field, statistic), _run_summary(a, field, statistic)
        bv, av = bs["value"], ass["value"]
        delta = av - bv if bv is not None and av is not None else None
        relative = 100 * delta / bv if delta is not None and bv else None
        if relative is not None and not math.isfinite(relative):
            relative = None
        results.append({**pair, "before": bs, "after": ass, "delta": delta, "change_percent": relative})
    if used_left != set(left) or used_right != set(right):
        raise ValueError("pairs must cover every supplied capture exactly once")
    reasons = _evidence(all_runs)
    if len(pairs) < min_pairs:
        reasons.append("insufficient pairs")
    if any(p["delta"] is None for p in results):
        reasons.append("incomplete metric samples; incomplete pairs are retained")
    if any(p["change_percent"] is None for p in results):
        reasons.append("relative change undefined for zero or missing baseline")
    deltas = [p["delta"] for p in results]
    changes = [p["change_percent"] for p in results]
    return {"status": "insufficient" if reasons else "descriptive", "metric": metric,
            "before_revision": before[0]["revision"], "after_revision": after[0]["revision"],
            "pairs": results, "pair_count": len(pairs), "min_pairs": min_pairs,
            "median_paired_delta": statistics.median(deltas) if all(d is not None for d in deltas) else None,
            "median_paired_change_percent": statistics.median(changes) if all(c is not None for c in changes) else None,
            "reasons": reasons, "frames_pooled": False, "provenance_verified": False,
            "note": "After minus before per explicit pair. Descriptive effects only; no significance or causal claim."}


def analyze_timeline(clock, capture_start_ms, capture_end_ms, frames, warmup_ms, intervals):
    """Annotate temporal warmup and declared gaps without deleting a frame."""
    _clock(clock); _window(capture_start_ms, capture_end_ms)
    _number(warmup_ms, "warmup_ms", maximum=capture_end_ms - capture_start_ms)
    _list(frames, "frames"); _list(intervals, "intervals", minimum=0)
    prior = capture_start_ms
    interval_ids = set()
    for interval in intervals:
        _object(interval, ("interval_id", "start_ms", "end_ms", "kind", "reason"), name="interval")
        _text(interval["interval_id"], "interval_id"); _text(interval["reason"], "reason", 512)
        if interval["interval_id"] in interval_ids or interval["kind"] not in ("pause", "invalid"):
            raise ValueError("duplicate interval ID or unknown interval kind")
        interval_ids.add(interval["interval_id"])
        _number(interval["start_ms"], "interval.start_ms", minimum=prior, maximum=capture_end_ms)
        _number(interval["end_ms"], "interval.end_ms", maximum=capture_end_ms)
        if interval["end_ms"] <= interval["start_ms"]:
            raise ValueError("intervals must have positive duration and be ordered/nonoverlapping")
        prior = interval["end_ms"]
    prior, interval_index, frame_ids = capture_start_ms, 0, set()
    output, gaps = [], []
    warmup_end = capture_start_ms + warmup_ms
    for frame in frames:
        _object(frame, ("frame_id", "start_ms", "end_ms"), name="frame")
        _text(frame["frame_id"], "frame_id")
        if frame["frame_id"] in frame_ids:
            raise ValueError("duplicate frame ID")
        frame_ids.add(frame["frame_id"])
        start, end = frame["start_ms"], frame["end_ms"]
        _number(start, "frame.start_ms", minimum=prior, maximum=capture_end_ms)
        _number(end, "frame.end_ms", maximum=capture_end_ms)
        if end <= start:
            raise ValueError("frames must have positive duration and be ordered/nonoverlapping")
        if start > prior:
            gaps.append({"start_ms": prior, "end_ms": start, "duration_ms": start - prior})
        while interval_index < len(intervals) and intervals[interval_index]["end_ms"] <= start:
            interval_index += 1
        overlaps, j = [], interval_index
        while j < len(intervals) and intervals[j]["start_ms"] < end:
            overlaps.append(intervals[j]["interval_id"]); j += 1
        warm = start < warmup_end
        output.append({**frame, "frame_ms": end - start, "overlaps_warmup": warm,
                       "declared_interval_ids": overlaps, "measurement_eligible": not warm and not overlaps})
        prior = end
    if prior < capture_end_ms:
        gaps.append({"start_ms": prior, "end_ms": capture_end_ms, "duration_ms": capture_end_ms - prior})
    eligible = sum(f["measurement_eligible"] for f in output)
    reasons = []
    if gaps:
        reasons.append("unrecorded timeline gaps retained; not continuous evidence")
    if intervals:
        reasons.append("declared pauses or invalid intervals; not uninterrupted evidence")
    if not eligible:
        reasons.append("no complete frame after warmup outside declared intervals")
    return {"status": "insufficient" if reasons else "complete", "clock": dict(clock),
            "capture_start_ms": capture_start_ms, "capture_end_ms": capture_end_ms,
            "warmup_ms": warmup_ms, "warmup_end_ms": warmup_end,
            "frame_count": len(frames), "measurement_eligible_frames": eligible,
            "frames": output, "declared_intervals": [dict(x) for x in intervals], "gaps": gaps,
            "maximum_recorded_frame_ms": max(f["frame_ms"] for f in output),
            "recorded_frame_duration_ms": sum(f["frame_ms"] for f in output),
            "removed_samples": 0, "reasons": reasons,
            "note": "Half-open intervals. Boundary-crossing frames retain their entire duration; no stall is clipped."}


def analyze_memory_soak(clock, capture_start_ms, capture_end_ms, samples, memory_scope,
                        min_duration_ms, min_coverage_ratio, max_gap_ms,
                        max_growth_mib_per_min, min_samples=3):
    _clock(clock); _window(capture_start_ms, capture_end_ms)
    _text(memory_scope, "memory_scope")
    _list(samples, "samples")
    _number(min_duration_ms, "min_duration_ms", positive=True)
    _number(min_coverage_ratio, "min_coverage_ratio", maximum=1)
    _number(max_gap_ms, "max_gap_ms", positive=True)
    _number(max_growth_mib_per_min, "max_growth_mib_per_min")
    _integer(min_samples, "min_samples", 3)
    prior = None
    present, covered_ms, largest_gap = [], 0.0, 0.0
    for sample in samples:
        _object(sample, ("at_ms", "memory_mib"), name="memory sample")
        t, value = sample["at_ms"], sample["memory_mib"]
        _number(t, "at_ms", minimum=capture_start_ms, maximum=capture_end_ms)
        if prior is not None and t <= prior["at_ms"]:
            raise ValueError("memory timestamps must strictly increase")
        if value is not None:
            _number(value, "memory_mib")
            present.append((t, value))
        if prior is not None:
            gap = t - prior["at_ms"]
            largest_gap = max(largest_gap, gap)
            if value is not None and prior["memory_mib"] is not None and gap <= max_gap_ms:
                covered_ms += gap
        prior = sample
    duration = capture_end_ms - capture_start_ms
    span = present[-1][0] - present[0][0] if present else 0
    coverage = covered_ms / duration
    reasons = []
    if len(present) < min_samples:
        reasons.append("insufficient nonmissing memory samples")
    if duration < min_duration_ms or span < min_duration_ms:
        reasons.append("insufficient observed soak duration")
    if coverage < min_coverage_ratio:
        reasons.append("insufficient temporal coverage")
    slope = None
    if len(present) >= 2:
        times = [(t - present[0][0]) / 60_000 for t, _ in present]
        values = [v for _, v in present]
        mean_t, mean_y = statistics.mean(times), statistics.mean(values)
        denominator = sum((t - mean_t) ** 2 for t in times)
        if denominator > 0:
            slope = sum((t - mean_t) * (v - mean_y) for t, v in zip(times, values)) / denominator
    if slope is None or not math.isfinite(slope):
        slope = None
        reasons.append("numerical slope unavailable")
    warning = slope is not None and slope > max_growth_mib_per_min
    return {"status": "insufficient" if reasons else "warning" if warning else "ok",
            "clock": dict(clock), "capture_start_ms": capture_start_ms, "capture_end_ms": capture_end_ms,
            "memory_scope": memory_scope, "sample_count": len(samples), "present_samples": len(present),
            "missing_samples": len(samples) - len(present), "capture_duration_ms": duration,
            "observed_span_ms": span, "covered_ms": covered_ms, "coverage_ratio": coverage,
            "largest_sample_gap_ms": largest_gap, "max_gap_ms": max_gap_ms,
            "min_duration_ms": min_duration_ms, "min_coverage_ratio": min_coverage_ratio, "min_samples": min_samples,
            "slope_mib_per_min": slope, "max_growth_mib_per_min": max_growth_mib_per_min,
            "growth_warning": warning, "reasons": reasons, "leak_proven": False, "removed_samples": 0,
            "note": "OLS descriptive trend over present readings. Adjacent present readings cover time only within max_gap_ms. Growth can reflect caches or legitimate work; it does not prove a leak."}


def annotate_outliers(samples_ms, iqr_multiplier=1.5):
    _values(samples_ms)
    _number(iqr_multiplier, "iqr_multiplier", maximum=1000, positive=True)
    ordered = sorted(samples_ms)
    def quantile(p):
        position = (len(ordered) - 1) * p
        lower = math.floor(position)
        upper = math.ceil(position)
        return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)
    sufficient = len(samples_ms) >= 4
    q1, q3 = (quantile(.25), quantile(.75)) if sufficient else (None, None)
    iqr = q3 - q1 if sufficient else None
    low, high = (q1 - iqr_multiplier * iqr, q3 + iqr_multiplier * iqr) if sufficient else (None, None)
    annotations = [{"index": i, "value_ms": v, "outlier": (v < low or v > high) if sufficient else None}
                   for i, v in enumerate(samples_ms)]
    return {"status": "descriptive" if sufficient else "insufficient", "q1_ms": q1, "q3_ms": q3,
            "iqr_ms": iqr, "iqr_multiplier": iqr_multiplier, "lower_fence_ms": low, "upper_fence_ms": high,
            "annotations": annotations, "outlier_count": sum(a["outlier"] is True for a in annotations),
            "retained_samples": len(samples_ms), "removed_samples": 0,
            "definition": "Linear quartiles at (n-1)*p (type 7); strict Tukey fences. With IQR=0, unequal values can be outliers. Annotation only, never trimming."}


def _events(events, clock, label, minimum=0):
    _list(events, label, minimum=minimum)
    result, prior = {}, -1
    for event in events:
        _object(event, ("event_id", "clock_id", "at_ms"), name=label)
        _text(event["event_id"], "event_id")
        _number(event["at_ms"], "at_ms", minimum=prior)
        if event["clock_id"] != clock["id"] or event["event_id"] in result:
            raise ValueError("mixed clocks or duplicate event ID")
        result[event["event_id"]] = event["at_ms"]
        prior = event["at_ms"]
    return result


def analyze_input_latency(clock, inputs, presentations, input_source, presentation_source, min_events=1):
    _clock(clock)
    _text(input_source, "input_source"); _text(presentation_source, "presentation_source")
    _integer(min_events, "min_events", 1)
    entered = _events(inputs, clock, "inputs", minimum=1)
    shown = _events(presentations, clock, "presentations")
    if set(shown) - set(entered):
        raise ValueError("presentation references an unknown input event")
    rows, values = [], []
    for event_id, at in entered.items():
        end = shown.get(event_id)
        if end is not None and end < at:
            raise ValueError("presentation precedes input")
        latency = end - at if end is not None else None
        rows.append({"event_id": event_id, "input_ms": at, "presented_ms": end, "latency_ms": latency})
        if latency is not None:
            values.append(latency)
    missing = [row["event_id"] for row in rows if row["latency_ms"] is None]
    return {"status": "insufficient" if missing or len(values) < min_events else "descriptive",
            "clock": dict(clock), "input_source": input_source, "presentation_source": presentation_source,
            "input_count": len(entered), "matched_count": len(values), "missing_event_ids": missing,
            "coverage_ratio": len(values) / len(entered), "min_events": min_events, "events": rows,
            "latency_ms": _summary(values), "frame_time_equivalent": False, "provenance_verified": False,
            "note": "Presentation completion minus input timestamp for the same ID and declared monotonic clock. Frame intervals and requestAnimationFrame callbacks are not presentation feedback."}


def analyze_network(clock, packets, capture_end_ms, timeout_ms, observation_complete, min_packets=2):
    _clock(clock); _list(packets, "packets")
    _number(capture_end_ms, "capture_end_ms")
    _number(timeout_ms, "timeout_ms", positive=True)
    _integer(min_packets, "min_packets", 2)
    if type(observation_complete) is not bool:
        raise ValueError("observation_complete must be an explicit boolean")
    ids, prior_seq, prior_send = set(), None, 0
    missing_sequences = 0
    rows, rtts, jitter_changes = [], [], []
    counts = {"received": 0, "timeout": 0, "pending": 0, "unknown": 0}
    for packet in packets:
        _object(packet, ("packet_id", "sequence", "clock_id", "sent_ms", "received_ms", "outcome"), name="packet")
        _text(packet["packet_id"], "packet_id")
        seq = _integer(packet["sequence"], "sequence", 0, int(MAX_NUMBER))
        sent = _number(packet["sent_ms"], "sent_ms", minimum=prior_send, maximum=capture_end_ms)
        if packet["packet_id"] in ids or packet["clock_id"] != clock["id"] or (prior_seq is not None and seq <= prior_seq):
            raise ValueError("duplicate packet ID, mixed clock, or unordered sequence")
        ids.add(packet["packet_id"])
        if prior_seq is not None:
            missing_sequences += seq - prior_seq - 1
        received, outcome = packet["received_ms"], packet["outcome"]
        if outcome not in counts:
            raise ValueError("unknown packet outcome")
        if received is not None:
            _number(received, "received_ms", minimum=sent, maximum=capture_end_ms)
        deadline = sent + timeout_ms
        if outcome == "received" and (received is None or received > deadline):
            raise ValueError("received outcome requires an on-time response")
        if outcome == "timeout" and (capture_end_ms < deadline or (received is not None and received <= deadline)):
            raise ValueError("timeout requires an elapsed deadline and no on-time response")
        if outcome == "pending" and (received is not None or capture_end_ms >= deadline):
            raise ValueError("pending requires an unexpired deadline and no response")
        if outcome == "unknown" and received is not None:
            raise ValueError("unknown outcome cannot claim a measured response")
        rtt = received - sent if received is not None else None
        if rtt is not None:
            rtts.append(rtt)
            if rows and seq == rows[-1]["sequence"] + 1 and rows[-1]["rtt_ms"] is not None:
                jitter_changes.append(abs(rtt - rows[-1]["rtt_ms"]))
        rows.append({**packet, "rtt_ms": rtt, "late_response": received is not None and received > deadline})
        counts[outcome] += 1
        prior_seq, prior_send = seq, sent
    complete = observation_complete and not missing_sequences and not counts["unknown"] and not counts["pending"]
    reasons = []
    if not complete:
        reasons.append("incomplete observation, sequence gaps, pending or unknown outcomes")
    if len(packets) < min_packets:
        reasons.append("insufficient probes")
    if not jitter_changes:
        reasons.append("no consecutive sequence pair with two observed replies for jitter")
    return {"status": "insufficient" if reasons else "descriptive", "clock": dict(clock),
            "capture_end_ms": capture_end_ms,
            "packet_count": len(packets), "min_packets": min_packets, "outcome_counts": counts,
            "missing_sequence_count": missing_sequences, "observation_complete": observation_complete,
            "timeout_ms": timeout_ms, "loss_denominator": len(packets),
            "timeout_loss_ratio": counts["timeout"] / len(packets) if complete else None,
            "loss_status": "descriptive" if complete and len(packets) >= min_packets else "insufficient",
            "rtt_ms": _summary(rtts), "rtt_sample_count": len(rtts),
            "jitter_ms": statistics.mean(jitter_changes) if jitter_changes else None,
            "jitter_pair_count": len(jitter_changes), "late_response_count": sum(r["late_response"] for r in rows),
            "packets": rows, "reasons": reasons, "removed_samples": 0,
            "definitions": {"loss": "Confirmed probe timeouts / all recorded probes, only with complete outcomes and no sequence gaps; not one-way transport loss.",
                            "rtt": "Local monotonic receive minus send; includes observed late replies.",
                            "jitter": "Mean absolute RTT difference over consecutive sequence numbers with both replies observed, including late replies. Missing probes are never bridged."}}


OPERATIONS = {
    "stutters": analyze_stutters, "repetitions": summarize_repetitions, "paired": compare_paired_runs,
    "timeline": analyze_timeline, "memory_soak": analyze_memory_soak, "outliers": annotate_outliers,
    "input_latency": analyze_input_latency, "network": analyze_network,
}


def diagnose(request):
    _object(request, ("version", "kind", "parameters"), name="request")
    if type(request["version"]) is not int or request["version"] != 1:
        raise ValueError("unsupported diagnostic request version")
    kind = request["kind"]
    if not isinstance(kind, str) or kind not in OPERATIONS or not isinstance(request["parameters"], dict):
        raise ValueError("unknown diagnostic kind or invalid parameters")
    result = OPERATIONS[kind](**request["parameters"])
    return {"version": 1, "kind": kind, "result": result}


def load_request(path):
    path = checked_path(path, MAX_INPUT_BYTES)
    with path.open("rb") as stream:
        raw = stream.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("input byte limit exceeded")
    def unique_keys(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key: " + key)
            result[key] = value
        return result
    def constant(value):
        raise ValueError("non-finite JSON number: " + value)
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_keys, parse_constant=constant)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    args = parser.parse_args()
    try:
        result = diagnose(load_request(args.request))
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
        parser.error(str(exc))
    # This descriptive tool does not approve performance. 0 = usable result;
    # 2 = insufficient evidence; malformed requests also use argparse's 2.
    raise SystemExit(2 if result["result"]["status"] == "insufficient" else 0)
