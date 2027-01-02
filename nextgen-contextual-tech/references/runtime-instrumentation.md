# Runtime instrumentation and numerical regression gates

## Measurement contract
- Choose a representative gameplay scenario, repeatable inputs/camera route, exact build/platform/driver/quality/resolution/settings, seed, measurement source and scope. Store revision identifiers outside the comparable config.
- Use the existing engine's profiler or instrument its existing loop; do not start a competing render loop. Measure identical intervals on before and after runs. Include actual stalls; exclude only documented warmup. Repeat at least three times under comparable conditions, ideally enough frames to represent tail latency. Record thermal, background activity, and capture overhead.
- Save raw captures and reproduction instructions. If capture origin or methodology cannot be established, mark unknown. Distinguish frame callback intervals, CPU work, GPU timing and displayed latency. Do not infer one from another.
- A capture flagged runtime is a caller declaration, not independently authenticated. The tools never start a game or claim activation, and numeric gates do not replace gameplay, visual or accessibility verification.

## CSV import
Normalize each row to one comparable measured frame. Required frame_ms is a positive number in milliseconds. Optional cpu_ms, gpu_ms and load_ms are milliseconds; memory_mib is MiB of the chosen consistent memory scope; draw_calls, triangles and active_entities are non-negative counts. Missing optional values remain null; zero is a measured zero only. The numeric range is finite, non-negative and at most 1e12 (frame_ms strictly positive).

Copy assets/runtime/runtime-config.example.json and replace all placeholders. Every key is mandatory and non-empty: scene, hardware, resolution ([width, height] integers), settings (object), build_mode, camera_path, seed (integer or string), clock, measurement_scope. Use "none" or "not applicable" where a field has no meaning. frame-recorder.mjs accepts an incomplete config, but the evaluator then rejects the capture. Example commands from the skill directory:
```bash
python scripts/capture_runtime.py capture.csv --config config.json --capture-id before-01 --source engine-profiler --revision BASE_COMMIT --origin runtime --warmup-frames 120 > before-01.json
python scripts/capture_runtime.py exported.csv --config config.json --capture-id before-02 --source engine-profiler --revision BASE_COMMIT --origin runtime --column "Frame (us)=frame_ms" --column "GPU (us)=gpu_ms" --scale frame_ms=0.001 --scale gpu_ms=0.001 > before-02.json
```
For the second command, map exact source headers and explicitly convert units; unknown headers must not be guessed. Use the same column maps, unit conversions, warmup policy and measurement source across a comparison. The examples demonstrate alternatives, not comparable captures. A plain canonical CSV with no mappings must have only documented metric columns. For Unreal, Unity, Godot, native engines or custom profilers, inspect the installed version's official export APIs and normalize the actual recorded columns; A Godot 4.x opt-in interval recorder and native smoke test are available; see [native runtime collection](native-runtime.md). Unity and Unreal collection still require project-specific integration. Do not treat raw per-pass or per-thread timings as automatically additive; resolve aggregation and sampling policy first.

## Web loop recorder
To measure a browser game without editing it, use `node scripts/bench_web.mjs capture` ([2D web guide](web-2d.md)); it writes complete captures. Use the recorder below when the measurement must live in the project's own loop.

assets/runtime/frame-recorder.mjs is a standalone ES module; it has no dependency on a framework. Instantiate FrameRecorder with captureId, source, revision, config, origin, warmupFrames and maxFrames. Pass the existing frame-boundary timestamp in milliseconds to sample(timestampMs, metrics). The first timestamp anchors the interval; warmup intervals are skipped and the following measured intervals are buffered. Never mix clocks or sample multiple times per frame. Use invalidate() on an intentional interruption (visibility/background, debugger pause, etc.) and repeat the trial; long uninterrupted stalls remain recorded. finish() returns a JSON-compatible capture. Missing GPU/CPU counters stay absent or null.

```js
import { FrameRecorder } from "./frame-recorder.mjs";
// config is the reviewed measurement configuration; use a distinct captureId per run.
const recorder = new FrameRecorder({
  captureId: "before-01", source: "existing-render-loop-interval",
  revision: "BASE_COMMIT", config, origin: "runtime", warmupFrames: 120, maxFrames: 1200
});
// Call from the existing render loop, once for each measured boundary:
// recorder.sample(frameTimestampMs, measuredCounters);
// Call recorder.invalidate() when a trial is interrupted.
// At the end, save JSON.stringify(recorder.finish()) via the project's approved export path.
```
A requestAnimationFrame timestamp is a callback timing reference, not a GPU execution duration. Background documents may suspend callbacks. GPU timestamp queries, when available, require separate support and engine-specific instrumentation. Verify actual device/API capabilities and overhead.
- https://developer.mozilla.org/en-US/docs/Web/API/Window/requestAnimationFrame
- https://developer.mozilla.org/en-US/docs/Web/API/Performance/now
- https://developer.mozilla.org/en-US/docs/Web/API/GPUQuerySet/type

## Repeated-run evaluation
Copy assets/runtime/runtime-budgets.example.json and define project-specific thresholds before collecting comparisons; example values are illustrative, not universal targets. Available statistics are median, p95, p99 and max for each metric. The absolute gate max_after uses the worst after-run statistic; max_regression_pct compares the median of before-run statistics to the median of after-run statistics (positive is deterioration for these cost/counter metrics). A zero baseline yields an undefined percentage; use a meaningful absolute threshold. Missing any samples for a gated metric results in insufficient evidence, not zero.
```bash
python scripts/evaluate_runtime.py --before before-01.json before-02.json before-03.json --after after-01.json after-02.json after-03.json --budgets budgets.json
```
Configuration, measurement source, mapping/scales and warmup must match; each group must represent one revision and have unique capture IDs. A synthetic/unknown origin, invalidated interval, insufficient repetitions or undersampled run cannot yield a numerical pass. Exit codes: 0 numerical pass, 1 threshold failure, 2 insufficient evidence or invalid input. A failure from synthetic inputs can still be useful as an algorithm test, but is not a real performance finding. Report per-run values, coverage, worst-case gate outcomes and the sampling limitations. Inspect fidelity, controls, saved state and fallbacks separately. Preserve the existing compare_benchmarks.py for lightweight legacy comparisons; prefer the repeated-run tool for acceptance gates.

For a required set of scenes/devices, use [scenario coverage](scenario-matrix.md) and the matrix evaluator. Do not select only successful runs.
