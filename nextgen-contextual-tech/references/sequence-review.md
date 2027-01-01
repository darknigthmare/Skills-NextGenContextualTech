# Short visual replay comparisons

Pair this review with [quality contracts](quality-contract.md) and [runtime measurements](runtime-instrumentation.md). Choose repeatable routes where scene updates matter, such as a LOD boundary on approach and retreat, camera rotation near streaming seams, character motion across animation tiers, a moving shadow or a sprite loop. Use independently captured runtime frames from the baseline and candidate at synchronized simulation times. Record camera pose, projection, lighting, replay inputs, seed, simulation tick, render settings and capture method. For an animation test hold the camera steady. For camera motion tests use a deterministic camera path.

## Prepare a sequence

Place a contract, two capture JSON files and their PNG files under one measurement directory. This example uses a three-frame window to illustrate the schema. Replace the sample identifiers and budgets with project data. Use longer windows for motion changes. Set the thresholds before reviewing the candidate.

`sequence.json`

```json
{
  "version": 1,
  "scope": {
    "scene": "stone-yard",
    "method": "fixed-step-replay-4",
    "target": "test-device-build-mode-and-resolution",
    "settings": {"quality": "high", "seed": 52, "lighting": "noon"}
  },
  "source": "game-frame-export",
  "before_revision": "baseline-build",
  "after_revision": "candidate-build",
  "before": "before.json",
  "after": "after.json",
  "frame_count": 3,
  "step_ms": 20,
  "tolerance_ms": 0.25,
  "gates": {
    "channel_tolerance": 3,
    "max_new_motion_pct": 2,
    "max_new_flash_pct": 0.25,
    "max_lost_motion_pct": 1,
    "freeze_intervals": 2
  }
}
```

`before.json` structure. For the other capture set the candidate revision, supply its own frame files and use its recorded relative timestamps. The example uses unknown origin and cannot pass. Use runtime origin only for genuine game captures. Synthetic tests belong outside release evidence.

```json
{
  "version": 1,
  "scope": {
    "scene": "stone-yard",
    "method": "fixed-step-replay-4",
    "target": "test-device-build-mode-and-resolution",
    "settings": {"quality": "high", "seed": 52, "lighting": "noon"}
  },
  "source": "game-frame-export",
  "revision": "baseline-build",
  "origin": "unknown",
  "frames": [
    {"index": 0, "time_ms": 0, "state": {"camera": "fixed-a", "tick": 500}, "file": "before/000.png"},
    {"index": 1, "time_ms": 20, "state": {"camera": "fixed-a", "tick": 501}, "file": "before/001.png"},
    {"index": 2, "time_ms": 40, "state": {"camera": "fixed-a", "tick": 502}, "file": "before/002.png"}
  ]
}
```

The scope and source of both records must match the contract. Every frame needs its own file, consecutive zero-based index and nonempty state matching the corresponding frame across both revisions. Scope.extra can record fixed camera matrices and environment details. Include changing pose or replay state in each state object. Time is relative to the beginning of the captured replay window. Each timestamp must be within tolerance of index times step. The pairwise time difference must also be within tolerance. The allowed tolerance is strictly less than half the sampling interval, keeping ordered capture slots unambiguous. Recover omitted or interrupted evidence by repeating the runs.

## Execute and interpret

From the skill directory, with Pillow available, run

```bash
python scripts/evaluate_sequence.py /path/to/measurements/sequence.json
```

For each consecutive pair in each build, the tool marks a pixel as changed if any absolute RGB channel difference exceeds the channel tolerance. Percentages use the entire frame as denominator.

- A jump candidate occurs when too many pixels change only in the candidate at that time. Inspect popping, streaming gaps, appearing shadow maps and genuine new effects.
- A flicker candidate occurs when a pixel changes over two consecutive intervals and returns within tolerance of its initial color, in the candidate only. Inspect the middle frame and neighbors. Legitimate flashing effects or animated UI may trigger this signal.
- A freeze candidate occurs when, across consecutive intervals, the percentage of pixels changing only in the baseline remains above the lost-motion threshold. The affected pixels can differ across intervals. Check animation, moving props and simulation separately. A slow or shifted animation can also produce this signal.

Exit 0 means the supplied clip stays within thresholds. Exit 1 means at least one review flag. Exit 2 indicates insufficient or invalid evidence, including synthetic, unknown or static origins. The tool cannot authenticate capture declarations. Reports leave manual review and runtime verification open. The reviewed input can include 3–120 frames per build, up to 384 MiB of evidence files and 268,435,456 pixels across both sequences. Each frame follows the existing PNG size, bit depth, opacity, color metadata and relative-path checks in the quality contract. Use overlapping windows covering at least the freeze interval count plus one frame to catch changes across splits.

This is a full-frame motion-mask comparison. A small affected region can be obscured by the denominator. Identical changed locations can hide different motion amplitudes, direction or quality. Changes that stay constant over time need the matched-view checks. The tool does not track objects, estimate optical flow, infer visual intent or measure frame pacing. Isolate exposure, camera jitter, particles, UI, stochastic rendering and animation offsets before assigning a cause. Review visuals at normal and slowed playback with real game controls.
