# Offscreen simulation and adaptive rendering

Both ES modules are optional, local and host-driven. Import them from the reviewed skill assets into an authorized benchmark or project. Each works independently. Use the existing game loop, persistence layer and renderer. Neither starts a timer, contacts a service or writes files. All numeric defaults below are examples for tuning.

## Persistent zones

Use `assets/runtime/zone-simulation.mjs` for populations, work, trade or migration that can be represented as zone-level counts and accumulated state. Store each population once. Visible NPCs represent members of that same population. When a zone becomes visible, reconcile its existing identities with saved counts and events before spawning. Exclude individual characters that require their own authoritative position, inventory or quest state, or maintain a separate identity reconciliation layer. In multiplayer, drive the ledger from one authoritative simulation.

The following complete example accrues work even when workers migrate between a nearby workshop and a distant port. Run it from the skill folder as an ES module.

```js
import {ZoneSimulation} from "./assets/runtime/zone-simulation.mjs";

function integrate({counts, data, elapsedMs}) {
  const prior = data.workerMs ?? 0;
  return {workerMs: prior + (counts.workers ?? 0) * elapsedMs};
}
const world = new ZoneSimulation({
  nowMs: 0,
  zones: [
    {id: "workshop", distanceM: 10, counts: {workers: 12}},
    {id: "port", distanceM: 4000, counts: {workers: 3}}
  ],
  settings: {bandsM: [30, 120, 500, 2000], marginM: 5,
             periodsMs: [16, 100, 500, 5000], maxSteps: 20000},
  integrate
});
world.scheduleTransfer({
  sequence: 1, atMs: 500, from: "workshop", to: "port", kind: "workers", count: 4
});
world.advance(375);
const save = JSON.stringify(world.snapshot());
const resumed = ZoneSimulation.restore(JSON.parse(save), {integrate});
const events = resumed.advance(1000, {workshop: 4000, port: 15});
console.log(events.transfers[0].moved, resumed.totals().workers); // 4, 15
console.log(resumed.read("port").data.workerMs); // 5000
```

- Supply a monotonic integer **game time** in milliseconds. Use pause-aware time and explicitly choose offline progression. Retain the same timeline on restore. Record the reducer version and game save schema in the host save envelope.
- The four increasing distance boundaries define immediate, near, middle, far and unloaded tiers. Distances are in metres. Convert project units at the integration boundary. Account for all nearby observers and active co-op clients, using the closest relevant distance. The hysteresis margin prevents a small boundary jitter from changing tiers.
- `advance(toMs, distances = {}, {flush = false} = {})` advances the elapsed interval first, then applies changed distances. The first four tiers use their respective periods. The unloaded tier settles in one aggregated interval on a transfer, tier change or explicit flush. `read(id).integratedMs` records the last processed timestamp. For an exact inspection, call `advance(world.nowMs, {}, {flush:true})`. Save snapshots already include partial intervals and pending migrations. Repeated flushes may change the integration of nonlinear game equations.
- The optional synchronous reducer receives `{id, tier, fromMs, toMs, elapsedMs, counts, data}` and returns a fresh plain JSON data object. Use deterministic math and explicit saved RNG state. Handle partial periods at migrations and transitions, and potentially very long unloaded intervals. For nonlinear systems use an accurate aggregate model or split at meaningful event times. Reuse the same reducer on restore. The module checks whether a reducer was present and the host must verify its identity. With no reducer only the clock and population ledger advance.
- Transfers require strictly increasing positive integer sequence numbers at submission. They execute in timestamp order, then by sequence. An event moves up to the available count, reports any shortfall and consumes the sequence. A replayed sequence is refused after restore. A transfer settles both sides at the event time so transferred members cannot generate work in two places simultaneously.
- The ledger conserves population. Births, deaths, active pathfinding, simulation of individual actors and creation of world events need project-specific logic. The callback cannot change counts. Keep it free of side effects, as exceptions and step-budget overruns leave the ledger and clock unchanged while the host may retry. Publish external effects only after success, with your own deduplication.
- The implementation iterates all zones on each advance and sorts pending transfers at insertion. Maximums are 10,000 zones and 10,000 pending transfers. Profile representative workloads and select update frequency per simulation partition. Use smaller time slices on a budget error, or explicitly adjust the budget after profiling. Ensure a single slice can accommodate the workload at one timestamp. Use separate partitions only with explicit ownership of boundary transfers.

## Adaptive quality

Use `assets/runtime/adaptive-quality.mjs` when a renderer exposes safe, bounded settings and timing measurements. Keep gameplay, authoritative AI, simulation rates, input, HUD and accessibility settings outside these controls. Preset order selects which eligible control degrades first. Levels run from lowest to highest quality and must map to renderer-supported values.

```js
import {AdaptiveQuality, hardwareHints} from "./assets/runtime/adaptive-quality.mjs";

const controls = [
  {key: "reflectionSamples", levels: [2, 4, 8], affects: ["gpu", "thermal"]},
  {key: "resolutionScale", levels: [0.8, 0.9, 1], affects: ["gpu", "thermal"]},
  {key: "decorativePoseRate", levels: [15, 30, 60], affects: ["cpu"]},
  {key: "texturePoolMiB", levels: [256, 512], affects: ["memory"]}
];
const policy = new AdaptiveQuality({
  targetMs: 1000 / 60, controls, memoryBudgetMiB: 1024,
  windowFrames: 60, downWindows: 2, upWindows: 5, cooldownFrames: 120
});

// Invoke once with coherent measurements from an existing frame boundary.
// The host applies policy.settings on startup and supplies renderer adapters.
function onMeasuredFrame(measurements, applyRendererSettings, logDecision) {
  const decision = policy.sample(measurements);
  if (!decision) return;
  if (decision.action !== "hold") applyRendererSettings(decision.settings);
  logDecision(decision);
}

// Persist only user preferences in the project's approved settings store.
const savedPreferences = JSON.stringify(policy.preferences());
const selected = JSON.parse(savedPreferences);
selected.mode = "manual";
selected.ceilings.resolutionScale = 1; // index 1 selects 0.9
const manualSettings = policy.setPreferences(selected);
console.log(manualSettings.resolutionScale); // 0.9
```

- **No CPU or GPU timer.** Many browsers expose neither. By default the policy then reports `unattributed` and never lowers quality. If a test on the target shows that a resolution change moves the frame time, pass `assumeAxis: "gpu"` (or `"cpu"`). Decisions made this way carry `assumed: true`. Any real timer takes priority. Quality returns only when frames run well under the target, so it stays lowered on a display capped at the target rate until preferences are set again.

- `hardwareHints({navigator, gl})` reads available logical processor and approximate memory hints, WebGPU API presence and an existing GL context's maximum texture dimension. Missing or inaccessible values can be null. These observations cannot establish GPU speed, available VRAM or renderer compatibility. Validate actual format/features and measure on the target device. The module does not request a GPU device or collect renderer identifiers. Keep any hardware observations local unless authorized.
- `sample({frame_ms, cpu_ms, gpu_ms, memory_mib, thermal})` needs the measured frame interval. Other counters are optional and should be omitted or null when unavailable. Align asynchronous GPU samples with their originating frames. Only submit independently measured CPU/GPU timings. Match the memory budget to the scope of the supplied counter. Use `thermal` only with verified host data classified as `nominal`, `serious` or `critical`. The rendering policy cannot replace OS thermal protection.
- Every complete non-overlapping window reports nearest-rank p95 for each fully sampled numeric metric and the highest reported thermal pressure. Incomplete metrics remain unknown. The default thresholds require repeated windows of measured thermal pressure, excessive memory or frame time above 110% of target with a measured CPU or GPU cost at least at target. Priorities are thermal, memory, then the larger measured CPU/GPU pressure. Unattributed slow frames are logged for investigation. In particular, frame time alone cannot trigger a resolution drop.
- Automatic mode starts at the user's ceilings. One eligible step is changed per sustained decision, followed by a cooldown. Sustained recovery requires frame p95 within 102% of target, known numeric processing costs under the recovery threshold (80% by default), and adequate evidence from the original pressure sensor. Lowered controls recover in reverse order. A saturated control or missing adapter is reported as `atLimit`. Manual mode fixes every control to its selected index.
- `sample` returns null in manual mode, during cooldown or while filling a window. Other results contain `action` (hold, lower, raise), `reason`, `settings`, `p95` and thermal evidence. Apply returned settings at a safe boundary. On failure restore the previous renderer configuration, disable automatic changes and surface the error. Call `resetWindow()` after intentional pauses or invalid sample gaps. It clears partial samples, streaks and cooldown while preserving settings and adjustment history.
- Persist `preferences()` through the host's settings layer alongside a version for the control definitions. Supply those preferences at construction or via `setPreferences` after validation/migration. All control keys are required. The setter returns the newly selected settings, resets accumulated adaptation and starts at the requested ceilings. Larger project-specific changes such as rebuilding framebuffers require an appropriate renderer integration.

For capability semantics see [processor count](https://developer.mozilla.org/en-US/docs/Web/API/Navigator/hardwareConcurrency), [device memory](https://developer.mozilla.org/en-US/docs/Web/API/Navigator/deviceMemory), [WebGPU](https://developer.mozilla.org/en-US/docs/Web/API/Navigator/gpu) and [WebGL parameters](https://developer.mozilla.org/en-US/docs/Web/API/WebGLRenderingContext/getParameter).

## Acceptance

For versioned `AdaptiveQuality.snapshot()` / `AdaptiveQuality.restore()` and read-only `ZoneSimulation.diagnostics()` step-budget forecasts, see [runtime diagnostics and resumable controllers](runtime-diagnostics.md). That reference also defines retained stutter/outlier analysis, repeated/paired runs, temporal warmup, memory trends, input presentation latency and network probe diagnostics.

Run from the repository root with Node 22 or compatible ES module support.

```bash
node --test tests/test_zone_simulation.mjs tests/test_adaptive_quality.mjs
```

Unit tests exercise deterministic fixtures. Replay actual project scenarios, including teleportation, cross-zone migration during save/load, repeated return to unloaded areas, renderer saturation, device cooling and manual override. Compare fixed-quality baselines first, then test adaptive transitions separately with the same input routes and a logged quality timeline. Check visible transitions, functional equivalence and accessibility using the [quality contract](quality-contract.md) and [scenario coverage](scenario-matrix.md).
