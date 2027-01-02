# Runtime diagnostics: retained evidence and resumable controllers

Use these optional diagnostics when a project has relevant runtime measurements: frame pacing, repeated performance runs, input presentation, network probes or a memory soak. Choose budgets and evidence requirements for the actual scene, device, build and user experience. They do not select a technology or justify changing an unrelated project.

The implementation is [scripts/runtime_diagnostics.py](../scripts/runtime_diagnostics.py). It uses the Python standard library and the existing capture validator. It neither records a runtime nor alters a capture. All examples below contain synthetic fixture numbers. No example certifies runtime performance.

## Invocation and contract

From the repository root:

```bash
python nextgen-contextual-tech/scripts/runtime_diagnostics.py nextgen-contextual-tech/assets/runtime/diagnostics/21-stutters.json
```

Each request has exactly three fields:

```json
{
  "version": 1,
  "kind": "stutters",
  "parameters": {
    "samples_ms": [16, 17, 50, 16],
    "budget_ms": 16.666666666666668
  }
}
```

The result is a JSON object with `version`, `kind` and `result`. Exit **0** means the descriptive result is available, including an explicit warning. Exit **2** with JSON output means insufficient evidence. Invalid input also exits 2, with an error on stderr and no result. There is deliberately no performance-approval exit code. The original `capture_runtime.py`, `evaluate_runtime.py`, `compare_benchmarks.py` and `evaluate_matrix.py` interfaces remain unchanged.

The [JSON schema](../assets/runtime/runtime-diagnostics.schema.json) describes the structural input contract. Python additionally checks references, order, matching configurations, finite values and aggregate limits that cannot all be expressed by a simple structural schema. The CLI rejects duplicate JSON keys, unknown fields, booleans used as numbers, NaN, infinity, symlink inputs and oversized files. It does not fetch files, follow commands or install dependencies.

| Resource | Bound |
| --- | --- |
| Request file | 16 MiB |
| Samples, events, frames or declared intervals in one list | 100,000 |
| Captures or explicit pairs | 1,000 per group |
| Total frames across a repetition/paired analysis | 1,000,000 |
| Ordinary metric and timestamp magnitude | At most 10¹²; timestamps nonnegative |
| Identifier/source strings | 128 characters |
| Nested configuration | Depth 12, 10,000 nodes, 1,000 entries per collection |

Input arrays remain in their supplied order. The tool does not silently sort chronology, fill missing values with zero, discard slow frames or create measurements. It may sort a copy to calculate a statistic. Nearest-rank p95/p99 and the ordinary median are descriptive statistics. All percentages use the stated denominator. Numerical overflow or a zero relative baseline yields an unavailable result rather than infinity.

## 21 — Stutters against an explicit frame budget

`analyze_stutters(samples_ms, budget_ms)` defines an over-budget frame as **strictly greater than** the supplied budget. A frame exactly at budget is within budget. A burst is a maximal consecutive sequence of over-budget input indices; a one-frame burst is included.

The result reports the count and ratio over **all supplied frames**, the count and length of bursts, each burst's inclusive indices, cumulative excess duration above budget, and the maximum frame interval. Every frame contributes. A long stall is not removed or clipped. This definition measures budget overruns; it does not claim that every overrun is perceptually identical. Choose the frame budget explicitly, such as a measured display target.

Executable fixture: [21-stutters.json](../assets/runtime/diagnostics/21-stutters.json).

## 22 — Variability between repeated runs

`summarize_repetitions(captures, metric="frame_ms.p95", max_cv_percent=10, min_runs=3)` accepts the existing version-1 capture objects. The metric is a supported `FIELD.STAT`, including median, p95, p99 or max. All runs must have the same configuration, seed, source, normalization, warmup policy and revision. Their capture IDs must be unique.

First calculate the requested statistic independently for each run. Then calculate the arithmetic mean, sample standard deviation with denominator **n − 1**, and coefficient of variation **100 × sample SD / mean** of those run statistics. Runs have equal weight even when their frame counts differ. Frames are never pooled. The result retains every per-run row and its sample coverage.

The warning threshold is configurable; 10% is an example default, not a universal repeatability standard. Missing metric samples invalidate that run's statistic rather than calculating a deceptively complete partial statistic. Fewer than `min_runs`, a zero mean, an invalidated capture, or synthetic/unknown origin produces `insufficient`. A numerical variability warning remains visible alongside insufficient evidence.

Executable fixture: [22-repetitions.json](../assets/runtime/diagnostics/22-repetitions.json). It intentionally remains insufficient because its captures identify themselves as synthetic.

## 23 — Explicit paired comparisons

`compare_paired_runs(before, after, pairs, metric="frame_ms.p95", min_pairs=3)` requires a list of `{pair_id, before_capture_id, after_capture_id}` objects. Every supplied capture must appear exactly once, capture IDs must be unique across both groups, and pair IDs must be unique. Input list position never establishes a pair.

All non-seed configurations and measurement policies must match across the analysis. Seeds may vary between pairs, but must match exactly within each pair. Revision must be consistent within each before/after group. This supports deliberate repeats of the same seeded scenario and rejects an invented pairing of unrelated runs. A matching identifier is a declared experimental design, not proof that the measurements were actually taken as described.

The tool returns each pair's independently calculated before/after statistic, **after − before** delta and percentage change relative to that pair's baseline. The aggregate is the median of those paired deltas and, when all are defined, the median of the paired percentages. It is not a percentage formed from pooled frames. Missing metrics, inadequate pairs, invalidated captures and zero relative baselines remain explicit. No statistical significance or causal claim is made.

Executable fixture: [23-paired.json](../assets/runtime/diagnostics/23-paired.json), with intentionally reordered after captures and synthetic evidence status.

## 24 — Capture chronology and temporal warmup

`analyze_timeline(clock, capture_start_ms, capture_end_ms, frames, warmup_ms, intervals)` takes an explicit monotonic clock `{kind:"monotonic", id:"...", unit:"ms"}` and a declared capture window. Frames have unique `frame_id`, `start_ms` and `end_ms`. They must be chronological, nonoverlapping and contained in the capture window.

Warmup occupies the half-open interval from capture start to capture start plus `warmup_ms`. Any frame that intersects warmup is marked as a warmup frame. A frame crossing the warmup boundary retains its **entire** duration. It is not shortened to create a better frame-time statistic.

Declared intervals have unique `interval_id`, `start_ms`, `end_ms`, `kind` (`pause` or `invalid`) and a nonblank reason. Intervals must be chronological and nonoverlapping. The output preserves every frame, annotates intersecting interval IDs, and reports unrecorded gaps before, between and after frames. Declaring a pause does not delete a stalled frame that spans it. Gaps, declared interruptions, or no eligible post-warmup frame make uninterrupted evidence insufficient.

This analysis annotates eligibility but does not automatically filter another analysis. Keep the original capture alongside the report. The legacy version-1 exporter can already remove an explicitly requested frame-count warmup before producing its capture; this tool cannot reconstruct those removed frames or timestamps absent from an old capture. Export a timestamp sidecar or explicit timeline for this analysis.

Executable fixture: [24-timeline.json](../assets/runtime/diagnostics/24-timeline.json) preserves a 100 ms stall that crosses both warmup and a declared pause.

## 25 — Memory soak trend with evidence requirements

`analyze_memory_soak(...)` requires a monotonic clock, declared capture bounds, `memory_scope`, timestamped `{at_ms, memory_mib}` readings, and explicit `min_duration_ms`, `min_coverage_ratio`, `max_gap_ms` and `max_growth_mib_per_min`. `min_samples` defaults to 3. Use a single consistent counter, such as a declared resident-set or managed-heap measurement; these scopes are not interchangeable.

The descriptive slope is ordinary least squares in **MiB per minute**, with timestamps relative to the first present reading and equal weight for each present reading. Missing values are counted. The slope can be shown when evidence is insufficient, but is never promoted to a complete result merely because it is positive.

Temporal coverage is the sum of durations between **adjacent nonmissing readings** separated by at most `max_gap_ms`, divided by the **entire declared capture duration**. A null reading breaks coverage; a long gap does not count as observed time. No coverage is extrapolated before the first or after the last sample. Both the declared duration and the span between first/last present readings must meet the minimum duration. This is a declared sampling-coverage rule, not continuous memory observation between samples.

A slope above the configured growth threshold produces a warning only when the evidence requirements are met. The result always includes `leak_proven:false`. Caches, asset residency, unfinished work and legitimate allocations can produce growth. Investigating retained objects and repeating a representative soak is a separate task.

Executable fixture: [25-memory-soak.json](../assets/runtime/diagnostics/25-memory-soak.json).

## 26 — Retained outlier annotations

`annotate_outliers(samples_ms, iqr_multiplier=1.5)` uses quartiles linearly interpolated at position `(n − 1) × p`, also known as type 7. A value is annotated only when strictly outside `Q1 − k × IQR` or `Q3 + k × IQR`. With zero IQR the fences coincide; unequal values can therefore be annotated. Fewer than four values produces an insufficient result with unknown outlier flags.

Every output annotation contains the original index and value. `retained_samples` is the input length and `removed_samples` is always zero. The definition is deterministic and configurable; it neither proves a measurement error nor grants permission to trim a performance result.

Executable fixture: [26-outliers.json](../assets/runtime/diagnostics/26-outliers.json).

## 27 — Input-to-presentation latency

`analyze_input_latency(clock, inputs, presentations, input_source, presentation_source, min_events=1)` matches unique `event_id` values between independently chronological input and presentation records. Each record explicitly carries the same `clock_id` and an `at_ms` timestamp. Presentation order may differ from input order; positional matching is never used.

Latency is **presentation completion timestamp minus input timestamp** for that ID. A presentation cannot precede its input. Unknown IDs, duplicate IDs and mixed clocks are rejected. Missing presentations remain in the per-event output with null latency. Coverage divides matched events by all supplied inputs, and any missing presentation makes overall evidence insufficient. The report can still show descriptive statistics for matched events, with their count.

The host must supply genuine presentation feedback for a real capture. A render callback, frame interval or requestAnimationFrame callback is not automatically presentation completion. These inputs also do not establish device input latency or photon timing. Frame-time and input-latency statistics remain distinct.

Executable fixture: [27-input-latency.json](../assets/runtime/diagnostics/27-input-latency.json).

## 28 — Probe RTT, jitter and timeout loss

`analyze_network(clock, packets, capture_end_ms, timeout_ms, observation_complete, min_packets=2)` accepts uniquely identified probe records with strictly increasing `sequence`, nondecreasing `sent_ms`, optional `received_ms`, a matching explicit `clock_id` and one declared outcome:

| Outcome | Required evidence |
| --- | --- |
| `received` | An observed response no later than the probe deadline |
| `timeout` | An elapsed deadline with no on-time response; an observed late response may still be recorded |
| `pending` | No response and a deadline after the observation end |
| `unknown` | No reliable response/outcome evidence; the sample remains unavailable |

RTT is local monotonic receive minus send, including observed late replies. Jitter here means the **mean absolute difference between RTTs for consecutive sequence numbers with both replies observed**. Its denominator is the reported count of qualifying adjacent pairs. A missing probe is never bridged by compacting the samples. This is a descriptive RTT-variation measure, not a one-way delay measurement or an implementation of another protocol's jitter estimator.

The timeout-loss ratio is **confirmed timeouts / all recorded probes**, only when observation is declared complete, every outcome is resolved, and there are no internal sequence gaps. Otherwise that ratio is null and evidence is insufficient. Missing packets are not silently reclassified as losses. A late reply still counts as a timeout under the configured deadline, and its RTT remains available. The tool cannot distinguish forward-path loss, reply loss, server delay or instrumentation failure from a timeout alone. Initial/final omissions outside the declared sequence range require honest observation metadata and cannot be inferred.

All-timeout data can describe the timeout ratio while RTT and jitter remain unavailable. Every record is retained with its derived RTT and late-response annotation.

Executable fixture: [28-network.json](../assets/runtime/diagnostics/28-network.json).

## 29 — AdaptiveQuality snapshot and restore

`AdaptiveQuality.snapshot()` now returns a version-1 plain JSON state containing policy, control definitions, preferences, current level indices, the partial observation window, pressure/recovery streak, previous reason, remaining cooldown, ordered adjustment debt and sample serial. `AdaptiveQuality.restore(snapshot)` returns a new independent policy instance.

```js
const saved = JSON.stringify(policy.snapshot());
const resumed = AdaptiveQuality.restore(JSON.parse(saved));
console.log(resumed.settings, resumed.preferences());
// The host chooses when to apply these settings to its renderer.
```

Restore validates the full shape and version, control definitions, all indices against the selected ceilings, and the ordered debt against the resulting indices. It validates sample windows, counters, cooldown consistency and the minimum sample history required by the retained adaptation state. Invalid state fails before a live instance is replaced. Returned data is copied; changing a snapshot does not mutate either instance. The sample serial cannot exceed JavaScript's safe integer range.

Limits remain 64 controls, 2–32 levels per control, 10,000 frames per observation window and four pressure axes. String control levels are bounded to 256 characters. Debt is bounded by the sum of ceiling indices, at most 1,984 steps. The snapshot does not contain GPU resources or execute renderer callbacks. Manual preferences remain manual after restore.

Use `preferences()` for durable user choices and full `snapshot()` for resuming a comparable adaptation session. The host still owns adapter compatibility, policy migrations and persistence. After a device/scene change or intentional pause that makes the old observations incomparable, explicitly call `resetWindow()`; that clears observation/cooldown history while preserving settings and debt. Neither method edits the original measurement capture.

## 30 — ZoneSimulation backlog and step-budget forecast

`world.diagnostics(toMs = world.nowMs, distances = {}, {flush = false} = {})` computes the step count that the existing `advance` would require. It accounts for pending transfer timestamps, both transfer endpoints, the current tier periods, partial intervals, unloaded zones, endpoint distance transitions and explicit flush. Its work is bounded by **zones plus queued events**, not by simulated elapsed time.

```js
const plan = world.diagnostics(nextGameTimeMs, observerDistances);
console.log(plan.requiredSteps, plan.overBudget, plan.currentBacklogMs);
// The host decides whether/how to advance; diagnostics itself changes nothing.
```

The result reports per-zone lag before/after the proposed call, exact required steps, due/remaining transfers, the configured step budget and whether it would be exceeded. It never invokes a reducer, consumes a transfer, changes the clock or alters population. Deferred unloaded time is explicit backlog, not missing population. Backlog totals are sums across zones and are not wall-clock elapsed duration.

The forecast uses integer arithmetic. If an aggregate exceeds the safe JavaScript numeric range, the numeric field is null and its companion `...Decimal` string preserves the exact integer. The output remains JSON serializable. A proposed advance spanning an enormous duration does not loop over the predicted steps.

This is a forecast of reducer-call **counts**, not a CPU-time estimate and not a promise that a reducer will succeed. It cannot predict callback exceptions, external side effects or nonlinear game costs. Smaller slices can help a budget overrun, but a large set of events at one timestamp may still exceed a slice budget. Validate the existing pure reducer and population invariants independently.

## Verification

```bash
python -m unittest discover -s tests -p 'test_runtime_v3*.py' -v
node --test tests/test_adaptive_quality.mjs tests/test_zone_simulation.mjs tests/test_adaptive_quality_v3.mjs tests/test_zone_simulation_v3.mjs
```

Tests cover exact arithmetic fixtures, mismatched pairing/configurations, missing data, duplicated IDs, reversed clocks, retained stalls/outliers, bounded input and malformed requests. Controller tests compare resumed decision sequences with uninterrupted execution and compare forecasts with actual reducer-call counts while checking snapshots and population remain unchanged during diagnostics. Synthetic tests validate implementations; they are not project performance measurements.
