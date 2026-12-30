# Native engine runtime collection

Instrument only authorized benchmark or development builds. Use a single measurement source per case, preserve existing engine loops, record all ordinary stalls, and export outside the measured interval. Never treat frame intervals as GPU execution duration. Verify exact engine/platform/runtime version, licensing, availability, profiler units and overhead.

## Godot 4.x: opt-in interval recorder

The asset `assets/runtime/godot/frame_interval_recorder.gd` is a small RefCounted recorder. It measures the intervals between calls using Time.get_ticks_usec(), not the _process delta or a GPU timer. It preallocates bounded sample storage and does not attach nodes, modify the engine loop, write files or launch a game. Import it into an authorized project and call once in the same existing _process callback (not physics ticks or multiple nodes), at a consistent point. Example:

```gdscript
const IntervalRecorder = preload("res://benchmark/frame_interval_recorder.gd")
# Capture 120 warmup + 1200 measured intervals (plus the initial clock anchor).
var recorder = IntervalRecorder.new(1320)

# Integrate these methods into the existing benchmark controller; call once per frame.
func record_existing_frame() -> void:
    recorder.sample()

func interrupted() -> void:
    recorder.invalidate()

func export_capture_if_ready() -> String:
    return recorder.csv_text()
```

Use the reviewed project export path to save the CSV only after collection. An empty string means an incomplete or invalidated trial; discard and restart. Hook intentional pauses, loss of focus and benchmark interruption through the project's lifecycle handlers, not ordinary stalls. It does not collect GPU work, CPU work, memory or draw calls. Use Godot's profiler separately for meaningful additional counters and validate their units/scope.

Normalize the raw CSV:
```bash
python scripts/capture_runtime.py frames.csv --config config.json --source godot-process-interval --capture-id before-01 --revision BASE_COMMIT --origin runtime --warmup-frames 120 > before-01.json
```

Set config.clock to the actual Godot ticks clock and measurement_scope to process-callback-interval (not display latency). Match before and after conditions. Source: https://docs.godotengine.org/en/4.4/classes/class_time.html . Validate the installed Godot version before integrating.

The repository smoke test calls deterministic timestamps and actual headless process callbacks, then imports the CSV in Python. Its headless smoke data is synthetic evidence, never actual game performance. Run it with Godot 4.x available via godot or godot4:
```bash
python -m unittest discover -s tests -p test_godot_recorder.py -v
```
If Godot is missing, the test explicitly skips; do not report native runtime coverage in that environment.

## Unity

Use a representative standalone player, the Unity Profiler and version-appropriate ProfilerRecorder APIs. Discover available marker/counter handles instead of assuming strings exist on every build/device. Check recorder validity, unit types, frame scope, sampling and disposal. Missing or unsupported GPU/counter data stays unknown. Wall-clock intervals from an existing frame boundary are a different metric from profiler CPU/GPU duration. Export a reviewed per-frame table and normalize exact headers and units using capture_runtime.py. No tested Unity plug-in is included in this release.

Official Unity 6 references:
- https://docs.unity3d.com/6000.0/Documentation/ScriptReference/Unity.Profiling.ProfilerRecorder.html
- https://docs.unity3d.com/6000.0/Documentation/ScriptReference/Unity.Profiling.LowLevel.Unsafe.ProfilerRecorderHandle.html

## Unreal Engine

Use Unreal Insights or the CSV profiler available for the installed engine/build. For versions where supported, CSV profiler capture commands permit bounded in-game measurements; verify the exact syntax in the matching engine documentation before use. The documented UE 4.27 CSV profiler, for example, records separate game/render-thread information. Do not sum overlapping thread or pass durations or guess which CSV column represents frame time. For UE5 verify its profiler and export format in the installed version, including scope and availability in the chosen build.

Normalize actual per-frame headers and explicit units with capture_runtime.py. No tested Unreal native plug-in is included in this release.

Official references:
- https://dev.epicgames.com/documentation/unreal-engine/csv-profiler?application_version=4.27
- https://dev.epicgames.com/documentation/unreal-engine/stat-commands-in-unreal-engine

For all engines, use the [scenario matrix](scenario-matrix.md) to cover the real project, not just a smoke scene.
