# Scenario and hardware coverage matrix

A single scene, quick benchmark, or average frame rate cannot represent all content or target devices. Design the verification matrix before optimizing, with project-specific acceptance budgets and unchanged gameplay requirements. The template is intentionally unpopulated and non-passing; its numerical limits are examples, not mandatory targets.

## Choose representative scenarios

For each applicable profile, cover steady state, peak content load, transitions, and known bottlenecks. Include distinct target hardware/quality tiers where users or the design require them. Use exact scene/configuration identifiers and revision IDs. Do not select only fast or empty scenes, disable intended gameplay, reduce world size, exclude real stalls, alter asset fidelity or replace required physics to pass a gate. For long-running systems capture enough time to exercise resource lifetime and garbage collection, and repeat unpredictable or stochastic scenarios with recorded seeds. If the intended content is missing, record an incomplete test rather than substituting a small demo.

| Profile | Suggested required investigations (adapt to real features) |
| --- | --- |
| Open world | dense landmark, long traversal crossing multiple streaming boundaries, distant views, high-speed movement, return to unloaded region |
| FPS/TPS | combat with typical and peak AI density, effects and impacts, indoor/outdoor transition, traversal and aiming |
| Fighting 2D | normal and worst-case effect-heavy combos, multi-layer arena, input latency/rollback, sprite animation and collision equivalence |
| Horde survival | max supported crowd density, overlapping effects, spawn/despawn and long session, offscreen simulation correctness |
| Racing | sustained maximum speed, busy grid, weather/visibility transition, restart and streaming at speed |
| VR/XR | actual headset target refresh/reprojection, both eyes, dense scene, controller input, head-turn and interaction comfort |
| City builder/RTS | large representative settlement/army, simulation tick, camera zoom/pan, economy consistency, save/load |
| Geospatial | tile boundaries, GPS/origin changes, high latitude/altitude if relevant, slow/offline data, coordinate correctness |
| Web | cold/warm asset cache, main thread stalls, device/browser tier, slow network, fallback capability |
| General app | first meaningful interaction, high-data list/table, repeated edits/search, background/foreground, accessibility and offline/error path |
| Multiplayer | latency/loss fixtures, representative session, synchronization, contention and reconnect; verify server separately |
| Temporal gameplay | state/time transition, snapshot/replay, repeated transitions, divergence and memory lifetime |
| Mobile | real device and thermal steady state, touch interaction, background/resume, low memory/energy constraints |
| 2D world | multi-room traversal, tile streaming, dense sprite effects, entity lifecycle and collision/navigation |

For apps without a meaningful frame-loop metric, use project-specific interaction/network/throughput measurements and tests instead of forcing this frame matrix. For VR, server simulation, audio, input latency, save/load, accessibility and load times, validate dedicated quality/correctness gates as well. This matrix only evaluates the existing per-frame metric contract.

## Prepare a matrix

Copy assets/runtime/runtime-matrix.example.json to a new measurement directory. For each required case:
- Use a unique ID and distinct config (scene, hardware, route, settings, clock, measurement scope, etc.). Include API/engine build/version, driver and runtime settings where relevant.
- Set one exact source and one before/after revision pair across the matrix. Every capture must match its case config, source and group revision. Do not mix editor with standalone builds.
- Specify at least three trials on each side and at least 120 recorded frames per trial; these are minimum guardrails, not a sufficient sample size for every workload. Require real-project absolute p95 and p99 budgets; optionally include regression, CPU/GPU/memory and other meaningful counters. A zero baseline needs an absolute threshold.
- List explicit manual gameplay, fidelity and accessibility checks; the tool reports these as pending review and cannot mark them complete.
- Save raw captures separately and place normalized capture JSONs inside the matrix directory. List each distinct relative file in before/after. Empty lists record not-yet-run coverage; never generate synthetic passing evidence. Use sufficiently long trials for stable tails.

From the skill directory:
```bash
python scripts/evaluate_matrix.py /path/to/measurements/matrix.json
```

All declared cases are mandatory. Each case is evaluated independently; a bad case is not averaged against a fast case. Duplicate path, configuration or case IDs invalidate a malformed matrix; repeated file identities, capture IDs, unexpected source/revision, missing artifacts and incompatible captures prevent a numerical pass. Explicit relative JSON paths only, no symlinks. Bounded to 48 cases, 288 captures and a 192 MiB aggregate file-size budget; split large matrices into reviewed submatrices and require every submatrix to pass. Invalid/missing evidence in a case yields insufficient rather than evaluating a potentially cherry-picked subset.

Exit 0 = all declared cases numerically pass, 1 = at least one evaluated case fails a numerical gate, 2 = invalid or insufficient evidence. If both failure and missing coverage exist, failure is shown first; inspect every row. The runner does not know which scenarios are omitted from the plan or prove that files originated in a real project. No automatic application, sign-off or runtime/fidelity certification. Review coverage against the design and explicitly confirm functional checks outside the tool.
