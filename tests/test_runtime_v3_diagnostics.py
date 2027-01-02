import copy
import inspect
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nextgen-contextual-tech/scripts"))
import runtime_diagnostics as runtime

CLOCK = {"kind": "monotonic", "id": "fixture", "unit": "ms"}
CONFIG = dict(scene="arena", hardware="fixture", resolution=[1280, 720], settings={"quality": "test"},
              build_mode="release", camera_path="route", seed=42, clock="fixture", measurement_scope="frame interval")


def capture(key, values, revision="r", seed=42, **updates):
    result = dict(version=1, capture_id=key, source="fixture-clock", revision=revision,
                  origin="runtime", config={**copy.deepcopy(CONFIG), "seed": seed}, warmup_frames=0,
                  invalidated_intervals=0, frames=[{"frame_ms": v} for v in values])
    return result | updates


def event(key, at, clock_id="fixture"):
    return {"event_id": key, "clock_id": clock_id, "at_ms": at}


def packet(sequence, sent, received=None, outcome="received", **updates):
    return dict(packet_id=f"p{sequence}", sequence=sequence, clock_id="fixture", sent_ms=sent,
                received_ms=received, outcome=outcome) | updates


class StutterTests(unittest.TestCase):
    def test_explicit_budget_counts_ratio_bursts_and_exact_boundary(self):
        samples = [16, 17, 40, 16, 30]
        result = runtime.analyze_stutters(samples, 16)
        self.assertEqual(result["over_budget_count"], 3)
        self.assertEqual(result["over_budget_ratio"], .6)
        self.assertEqual(result["total_excess_ms"], 39)
        self.assertEqual([(b["start_index"], b["end_index"]) for b in result["bursts"]], [(1, 2), (4, 4)])
        self.assertEqual(result["longest_burst_frames"], 2)
        self.assertEqual(result["removed_samples"], 0)
        self.assertEqual(samples, [16, 17, 40, 16, 30])

    def test_no_stutter_and_stall_is_retained(self):
        self.assertEqual(runtime.analyze_stutters([10, 10], 10)["bursts"], [])
        r = runtime.analyze_stutters([10, 100000, 10], 10)
        self.assertEqual(r["maximum_frame_ms"], 100000)
        self.assertEqual(r["frame_count"], 3)

    def test_invalid_budget_samples_and_sizes(self):
        for value in (0, -1, True, float("nan"), float("inf"), 10**500):
            with self.subTest(value=value), self.assertRaises(ValueError):
                runtime.analyze_stutters([16], value)
        for values in ([], [0], [None], [True], [float("inf")], [1] * (runtime.MAX_SAMPLES + 1)):
            with self.assertRaises(ValueError):
                runtime.analyze_stutters(values, 16)


class RepetitionTests(unittest.TestCase):
    def test_unbalanced_frame_counts_do_not_pool_and_warning_is_configurable(self):
        captures = [capture("a", [10] * 100), capture("b", [20]), capture("c", [30] * 10)]
        result = runtime.summarize_repetitions(captures, metric="frame_ms.median", max_cv_percent=49)
        self.assertEqual(result["mean_of_run_statistics"], 20)
        self.assertEqual(result["sample_sd"], 10)
        self.assertEqual(result["cv_percent"], 50)
        self.assertEqual(result["status"], "warning")
        self.assertFalse(result["frames_pooled"])
        self.assertEqual(runtime.summarize_repetitions(captures, max_cv_percent=51)["status"], "ok")

    def test_missing_metric_does_not_compute_partial_run_or_pool(self):
        captures = [capture(str(i), [10, 10]) for i in range(3)]
        for c in captures:
            c["frames"][0]["gpu_ms"] = 1
        result = runtime.summarize_repetitions(captures, metric="gpu_ms.p95")
        self.assertEqual(result["status"], "insufficient")
        self.assertTrue(all(r["value"] is None for r in result["per_run"]))
        self.assertIsNone(result["cv_percent"])

    def test_zero_mean_and_insufficient_run_evidence(self):
        captures = [capture(str(i), [10], frames=[{"frame_ms": 10, "gpu_ms": 0}]) for i in range(3)]
        self.assertIsNone(runtime.summarize_repetitions(captures, metric="gpu_ms.p95")["cv_percent"])
        self.assertEqual(runtime.summarize_repetitions(captures[:1])["status"], "insufficient")
        captures[0]["origin"] = "synthetic"
        self.assertEqual(runtime.summarize_repetitions(captures)["status"], "insufficient")

    def test_incomparable_repeats_duplicates_and_unknown_fields_rejected(self):
        for mutate in (
            lambda c: c[1].update(capture_id="a"),
            lambda c: c[1].update(revision="different"),
            lambda c: c[1].update(source="different"),
            lambda c: c[1].update(warmup_frames=1),
            lambda c: c[1]["config"].update(seed=999),
            lambda c: c[1].update(typo=True),
        ):
            captures = [capture("a", [10]), capture("b", [20])]
            mutate(captures)
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                runtime.summarize_repetitions(captures, min_runs=2)

    def test_zero_or_extremely_small_baseline_never_emits_infinity(self):
        captures = [capture("a", [5e-324]), capture("b", [1e-323])]
        result = runtime.summarize_repetitions(captures, min_runs=2)
        json.dumps(result, allow_nan=False)


class PairedTests(unittest.TestCase):
    def setUp(self):
        self.before = [capture("b1", [100], "base", 1), capture("b2", [10], "base", 2)]
        self.after = [capture("a2", [20], "candidate", 2), capture("a1", [90], "candidate", 1)]
        self.pairs = [dict(pair_id="seed1", before_capture_id="b1", after_capture_id="a1"),
                      dict(pair_id="seed2", before_capture_id="b2", after_capture_id="a2")]

    def test_explicit_pairs_ignore_list_order_and_use_paired_effects(self):
        r = runtime.compare_paired_runs(self.before, self.after, self.pairs, min_pairs=2)
        self.assertEqual([p["delta"] for p in r["pairs"]], [-10, 10])
        self.assertEqual(r["median_paired_delta"], 0)
        self.assertEqual(r["median_paired_change_percent"], 45)
        self.assertFalse(r["frames_pooled"])
        self.assertEqual(r["status"], "descriptive")

    def test_pairing_is_exhaustive_unique_and_known(self):
        for pairs in (self.pairs[:1], self.pairs + [self.pairs[0]],
                      [self.pairs[0], self.pairs[1] | {"after_capture_id": "missing"}],
                      [self.pairs[0], self.pairs[1] | {"before_capture_id": "b1"}]):
            with self.assertRaises(ValueError):
                runtime.compare_paired_runs(self.before, self.after, pairs, min_pairs=2)

    def test_matching_seed_required_within_pairs_and_other_config_across_all(self):
        self.after[1]["config"]["seed"] = 2
        with self.assertRaisesRegex(ValueError, "seed"):
            runtime.compare_paired_runs(self.before, self.after, self.pairs)
        self.after[1]["config"]["seed"] = 1
        self.before[1]["config"]["hardware"] = "other"
        self.after[0]["config"]["hardware"] = "other"
        with self.assertRaisesRegex(ValueError, "non-seed"):
            runtime.compare_paired_runs(self.before, self.after, self.pairs)

    def test_missing_and_zero_baseline_pairs_retained_as_insufficient(self):
        for c in self.before + self.after:
            c["frames"][0]["gpu_ms"] = 0
        r = runtime.compare_paired_runs(self.before, self.after, self.pairs, metric="gpu_ms.median", min_pairs=2)
        self.assertEqual(r["median_paired_delta"], 0)
        self.assertIsNone(r["median_paired_change_percent"])
        self.assertEqual(r["status"], "insufficient")
        del self.after[0]["frames"][0]["gpu_ms"]
        r = runtime.compare_paired_runs(self.before, self.after, self.pairs, metric="gpu_ms.median", min_pairs=2)
        self.assertEqual(len(r["pairs"]), 2)
        self.assertIsNone(r["median_paired_delta"])


class TimelineTests(unittest.TestCase):
    def test_warmup_and_pause_do_not_clip_boundary_crossing_stall(self):
        frames = [dict(frame_id="a", start_ms=0, end_ms=10), dict(frame_id="stall", start_ms=10, end_ms=110),
                  dict(frame_id="b", start_ms=110, end_ms=120)]
        intervals = [dict(interval_id="pause", start_ms=60, end_ms=80, kind="pause", reason="host pause")]
        old = copy.deepcopy(frames)
        r = runtime.analyze_timeline(CLOCK, 0, 120, frames, 50, intervals)
        self.assertEqual(r["frames"][1]["frame_ms"], 100)
        self.assertTrue(r["frames"][1]["overlaps_warmup"])
        self.assertEqual(r["frames"][1]["declared_interval_ids"], ["pause"])
        self.assertEqual(r["measurement_eligible_frames"], 1)
        self.assertEqual(r["maximum_recorded_frame_ms"], 100)
        self.assertEqual(r["recorded_frame_duration_ms"], 120)
        self.assertEqual(r["removed_samples"], 0)
        self.assertEqual(frames, old)

    def test_gaps_preserved_and_complete_chronology(self):
        f = [dict(frame_id="a", start_ms=5, end_ms=10), dict(frame_id="b", start_ms=20, end_ms=30)]
        r = runtime.analyze_timeline(CLOCK, 0, 40, f, 0, [])
        self.assertEqual([g["duration_ms"] for g in r["gaps"]], [5, 10, 10])
        self.assertEqual(r["status"], "insufficient")
        self.assertEqual(runtime.analyze_timeline(CLOCK, 5, 10, f[:1], 0, [])["status"], "complete")

    def test_unknown_clock_negative_unordered_overlap_and_duplicate_rejected(self):
        f = [dict(frame_id="a", start_ms=0, end_ms=10)]
        for clock in (CLOCK | {"kind": "wall"}, CLOCK | {"unit": "seconds"}, CLOCK | {"extra": 1}):
            with self.assertRaises(ValueError):
                runtime.analyze_timeline(clock, 0, 10, f, 0, [])
        for frames in (f + f, [f[0] | {"end_ms": 0}], [f[0] | {"start_ms": -1}]):
            with self.assertRaises(ValueError):
                runtime.analyze_timeline(CLOCK, 0, 10, frames, 0, [])
        interval = dict(interval_id="x", start_ms=1, end_ms=5, kind="invalid", reason="clock reset")
        with self.assertRaises(ValueError):
            runtime.analyze_timeline(CLOCK, 0, 10, f, 0, [interval, interval | {"interval_id": "y"}])


class MemoryTests(unittest.TestCase):
    def run_soak(self, samples, **changes):
        args = dict(clock=CLOCK, capture_start_ms=0, capture_end_ms=120000, samples=samples,
                    memory_scope="resident-set", min_duration_ms=120000, min_coverage_ratio=.9,
                    max_gap_ms=60000, max_growth_mib_per_min=1)
        return runtime.analyze_memory_soak(**(args | changes))

    def test_known_slope_duration_coverage_and_no_leak_claim(self):
        r = self.run_soak([dict(at_ms=i * 60000, memory_mib=100 + 2 * i) for i in range(3)])
        self.assertAlmostEqual(r["slope_mib_per_min"], 2)
        self.assertEqual(r["coverage_ratio"], 1)
        self.assertEqual(r["status"], "warning")
        self.assertFalse(r["leak_proven"])

    def test_nominal_window_does_not_replace_observed_duration_or_coverage(self):
        r = self.run_soak([dict(at_ms=i * 60000, memory_mib=100 + i) for i in range(3)],
                          capture_end_ms=600000, min_duration_ms=300000)
        self.assertEqual(r["observed_span_ms"], 120000)
        self.assertEqual(r["coverage_ratio"], .2)
        self.assertEqual(r["status"], "insufficient")

    def test_null_samples_and_large_gaps_are_not_covered(self):
        values = [dict(at_ms=0, memory_mib=100), dict(at_ms=60000, memory_mib=None), dict(at_ms=120000, memory_mib=104)]
        r = self.run_soak(values)
        self.assertEqual(r["covered_ms"], 0)
        self.assertEqual(r["missing_samples"], 1)
        self.assertEqual(r["sample_count"], 3)
        self.assertEqual(r["status"], "insufficient")
        values[1]["memory_mib"] = 102
        self.assertEqual(self.run_soak(values, max_gap_ms=59999)["covered_ms"], 0)

    def test_invalid_memory_times_values_and_thresholds(self):
        valid = [dict(at_ms=i * 60000, memory_mib=100) for i in range(3)]
        for changes in ({"min_coverage_ratio": 1.1}, {"max_gap_ms": 0}, {"min_duration_ms": True}, {"min_samples": 2}):
            with self.assertRaises(ValueError):
                self.run_soak(valid, **changes)
        for bad in ([valid[0]] * 3, [dict(at_ms=0, memory_mib=-1)], [dict(at_ms=120001, memory_mib=1)]):
            with self.assertRaises(ValueError):
                self.run_soak(bad)


class OutlierTests(unittest.TestCase):
    def test_iqr_zero_strict_fence_and_all_samples_retained(self):
        r = runtime.annotate_outliers([10, 10, 10, 10, 100])
        self.assertEqual(r["iqr_ms"], 0)
        self.assertEqual([a["index"] for a in r["annotations"] if a["outlier"]], [4])
        self.assertEqual([a["value_ms"] for a in r["annotations"]], [10, 10, 10, 10, 100])
        self.assertEqual(r["retained_samples"], 5)
        self.assertEqual(r["removed_samples"], 0)

    def test_linear_quartiles_small_sample_and_invalid_multiplier(self):
        r = runtime.annotate_outliers([1, 2, 3, 4])
        self.assertEqual((r["q1_ms"], r["q3_ms"]), (1.75, 3.25))
        r = runtime.annotate_outliers([1, 100])
        self.assertEqual(r["status"], "insufficient")
        self.assertTrue(all(a["outlier"] is None for a in r["annotations"]))
        for multiplier in (0, True, -1, 1001, float("nan")):
            with self.assertRaises(ValueError):
                runtime.annotate_outliers([1, 2, 3, 4], multiplier)


class InputLatencyTests(unittest.TestCase):
    def analyze(self, inputs, presentations, **changes):
        args = dict(clock=CLOCK, inputs=inputs, presentations=presentations,
                    input_source="input callback", presentation_source="compositor feedback")
        return runtime.analyze_input_latency(**(args | changes))

    def test_id_matching_not_positional_and_distinct_from_frame_time(self):
        r = self.analyze([event("a", 0), event("b", 2)], [event("b", 3), event("a", 10)])
        self.assertEqual([e["latency_ms"] for e in r["events"]], [10, 1])
        self.assertEqual(r["latency_ms"]["median"], 5.5)
        self.assertFalse(r["frame_time_equivalent"])

    def test_missing_presentation_has_explicit_denominator(self):
        r = self.analyze([event("a", 0), event("b", 1)], [event("a", 5)])
        self.assertEqual(r["missing_event_ids"], ["b"])
        self.assertEqual(r["coverage_ratio"], .5)
        self.assertEqual(r["status"], "insufficient")

    def test_duplicate_unknown_negative_and_mixed_clock_rejected(self):
        for inputs, presentations in (
            ([event("a", 0)] * 2, []), ([event("a", 0)], [event("b", 1)]),
            ([event("a", 2)], [event("a", 1)]), ([event("a", 0)], [event("a", 1, "other")]),
            ([event("a", 2), event("b", 1)], []),
        ):
            with self.assertRaises(ValueError):
                self.analyze(inputs, presentations)


class NetworkTests(unittest.TestCase):
    def analyze(self, packets, **changes):
        args = dict(clock=CLOCK, packets=packets, capture_end_ms=200, timeout_ms=25, observation_complete=True)
        return runtime.analyze_network(**(args | changes))

    def test_rtt_jitter_timeout_denominator_and_late_reply(self):
        packets = [packet(1, 0, 10), packet(2, 20, 40), packet(3, 50, outcome="timeout"),
                   packet(4, 80, 95), packet(5, 100, 140, "timeout")]
        saved = copy.deepcopy(packets)
        r = self.analyze(packets)
        self.assertEqual(r["loss_denominator"], 5)
        self.assertEqual(r["timeout_loss_ratio"], .4)
        self.assertEqual(r["rtt_sample_count"], 4)
        self.assertEqual(r["jitter_pair_count"], 2)
        self.assertEqual(r["jitter_ms"], 17.5)
        self.assertEqual(r["late_response_count"], 1)
        self.assertEqual(packets, saved)

    def test_missing_data_pending_or_sequence_gaps_are_insufficient_not_loss(self):
        for packets in (
            [packet(1, 0, 10), packet(2, 20, outcome="unknown")],
            [packet(1, 0, 10), packet(2, 190, outcome="pending")],
            [packet(1, 0, 10), packet(3, 20, 30)],
        ):
            r = self.analyze(packets)
            self.assertEqual(r["status"], "insufficient")
            self.assertIsNone(r["timeout_loss_ratio"])
            self.assertIsNone(r["jitter_ms"])
        r = self.analyze([packet(1, 0, 10), packet(2, 20, 30)], observation_complete=False)
        self.assertIsNone(r["timeout_loss_ratio"])

    def test_all_timeouts_do_not_invent_rtt_or_jitter(self):
        r = self.analyze([packet(1, 0, outcome="timeout"), packet(2, 30, outcome="timeout")])
        self.assertEqual(r["timeout_loss_ratio"], 1)
        self.assertEqual(r["loss_status"], "descriptive")
        self.assertIsNone(r["rtt_ms"])
        self.assertIsNone(r["jitter_ms"])
        self.assertEqual(r["status"], "insufficient")

    def test_false_timeout_late_received_negative_rtt_unknown_and_clock_rejected(self):
        for bad in (packet(1, 190, outcome="timeout"), packet(1, 0, 40), packet(1, 20, 10),
                    packet(1, 0, 10, "timeout"), packet(1, 0, 10, "unknown"), packet(1, 0, 10, clock_id="other")):
            with self.assertRaises(ValueError):
                self.analyze([bad, packet(2, 195, outcome="pending")])


class RuntimeCLITests(unittest.TestCase):
    def test_examples_are_executable_and_schema_parameters_match_api(self):
        assets = ROOT / "nextgen-contextual-tech/assets/runtime"
        examples = sorted((assets / "diagnostics").glob("*.json"))
        self.assertEqual(len(examples), 8)
        statuses = []
        for path in examples:
            result = runtime.diagnose(runtime.load_request(path))
            json.dumps(result, allow_nan=False)
            statuses.append(result["result"]["status"])
        self.assertEqual(statuses, ["descriptive", "insufficient", "insufficient", "insufficient",
                                    "warning", "descriptive", "descriptive", "descriptive"])
        schema = json.loads((assets / "runtime-diagnostics.schema.json").read_text())
        for variant in schema["oneOf"]:
            kind = variant["properties"]["kind"]["const"]
            parameters = variant["properties"]["parameters"]
            signature = inspect.signature(runtime.OPERATIONS[kind])
            self.assertEqual(set(parameters["properties"]), set(signature.parameters))
            self.assertEqual(set(parameters["required"]), {key for key, param in signature.parameters.items()
                                                          if param.default is inspect.Parameter.empty})

    def test_request_version_dispatch_unknown_fields_and_parameters(self):
        valid = dict(version=1, kind="stutters", parameters=dict(samples_ms=[16, 20], budget_ms=16))
        self.assertEqual(runtime.diagnose(valid)["result"]["over_budget_count"], 1)
        for bad in (valid | {"version": True}, valid | {"extra": 1}, valid | {"kind": "execute"},
                    valid | {"parameters": {"samples_ms": [16], "budget_ms": 16, "typo": True}}):
            with self.assertRaises((ValueError, TypeError)):
                runtime.diagnose(bad)

    def test_duplicate_json_keys_nonfinite_size_and_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "input.json"
            for value in ('{"a":1,"a":2}', '{"x":NaN}'):
                path.write_text(value)
                with self.assertRaises(ValueError):
                    runtime.load_request(path)
            path.write_text('{"valid":1}')
            with patch.object(runtime, "MAX_INPUT_BYTES", 4), self.assertRaises(ValueError):
                runtime.load_request(path)
            link = Path(temp) / "link.json"
            link.symlink_to(path)
            with self.assertRaises(ValueError):
                runtime.load_request(link)

    def test_cli_insufficient_is_json_with_exit_two(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "request.json"
            path.write_text(json.dumps(dict(version=1, kind="outliers", parameters={"samples_ms": [1, 2]})))
            proc = subprocess.run([sys.executable, str(ROOT / "nextgen-contextual-tech/scripts/runtime_diagnostics.py"), str(path)],
                                  text=True, capture_output=True)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["result"]["status"], "insufficient")


if __name__ == "__main__":
    unittest.main()
