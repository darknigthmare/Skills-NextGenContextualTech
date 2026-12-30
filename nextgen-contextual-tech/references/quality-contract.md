# Content preservation and matched visual regression contracts

Use before performance-oriented changes (streaming, culling, LOD, impostors, AI scheduling, physics, atlas compression, content pipeline changes) and for any upgrade that may reduce required content. Pair with the [scenario matrix](scenario-matrix.md); do not treat a fast, empty scene as an improvement.

## Define the protected scope before changing code

Use the approved design bible, gameplay requirements, current working build and existing repository skills (including LevelDesignMaster and Fidelity Followers if installed and applicable). Preserve the project's own original/authorized design, rather than duplicating another game's specific levels or assets. For levels, check actual walkable/driveable extent, meaningful route lengths and completion-time distributions, progression, encounter density and spacing, environmental storytelling, meaningful side routes, contextual prop placement, cover and navigation. Bounds alone do not measure playability; object counts alone do not measure meaningful content. Preserve source/authoring assets when introducing runtime simplification. Do not silently reduce population, shorten levels, delete objectives, replace diverse models with duplicates, remove collisions or disable systems to meet an FPS gate.

Choose independent, context-specific observations:

| Context | Examples of protected measures and stable IDs | Manual review |
| --- | --- | --- |
| Open world, geospatial | playable area, route length, landmarks, distinct districts, POI/biome and meaningful encounter IDs | streaming seams, terrain/map alignment, exploration pacing |
| FPS/TPS and horde | playable encounters, authenticated AI archetypes, wave/mission IDs, actual supported population | enemy behavior, cover, fair spawn positions, combat pacing |
| 2D world and fighting | walkable rooms/routes, animation-state IDs, sprite variants, attack and stage IDs | alignment, hit/hurt boxes, timing, layer composition, inputs |
| Racing | complete driveable route length, checkpoints, track variant IDs | turns, shortcuts, race rules, streaming at speed |
| Builder/RTS | supported building/unit types, construction/economy/production stages, simulation capacity | pathfinding, valid placement, progression and save consistency |
| VR/XR/mobile | retained interactions, readable UI, actual interaction paths, fallback features | comfort, input/accessibility, visual stability on devices |
| Multiplayer/temporal | session rules, state/transition IDs, supported players/objects, persistence and recovery | synchronization, temporal consistency and reconnection |
| General apps, card/strategy and web | supported actions and meaningful data, distinct card/effect/feature IDs, accessibility paths | interaction, layout, data correctness, accessibility, network/offline |

Do not force a world-size metric onto a card game or application. Determine acceptable budgets and expected content from the design, not arbitrary AAA numbers. If an intentional content revision conflicts with the original contract, keep the old results and obtain review; create a separately justified revised contract, not a retroactive threshold change to hide failures.

## File contract
Copy assets/quality/contract.example.json and snapshot.example.json into a measurement directory. Define every protected metric (units and explicit thresholds), stable identity set, matched screenshot view, and manual acceptance check. The template's thresholds are illustrative; replace scope, source, revisions and states. Snapshots refer to before/after builds and record:
- `scope`: exact same scene, target (engine version, hardware/build/resolution), settings and reproducible export/capture method as the contract. Use optional extra fields for fixed settings. The source must match.
- `origin`: static for independently inspected inventories only; runtime for declared game capture/measurement; unknown or synthetic never satisfies a contract. Runtime is a caller declaration, not independently authenticated.
- `metrics`: metric names with explicit units and finite nonnegative recorded values, or null when unknown. Both snapshots must supply a value even for an absolute-only gate. For counts use actual integral counts and stable definitions; do not infer missing values as zero. Per-metric gates may use min_after, max_after, max_decrease_pct (0–100), max_increase_pct. A relative threshold with zero baseline is insufficient; use an absolute gate instead where appropriate.
- `sets`: lists of meaningful stable unique IDs (e.g. authored objective, landmark, enemy or asset variant IDs). No baseline ID may be removed; changed IDs require explicit migration review. An empty baseline is insufficient; omit inapplicable gates at contract design time. Adding duplicates or empty variants is not equivalent to adding content.
- `views`: each named view must include a relative PNG path and the exact declared state: camera pose/projection, exposure, resolution, simulation seed, frame/time, effects and UI state where relevant. Both snapshots must use distinct files. Record screenshot provenance and raw originals outside this contract; do not use generated images as game evidence. Do not substitute screenshots after seeing results.
- `manual_checks`: specific functional, artistic, temporal and accessibility verification. Always pending in the tool; perform them separately.

Store raw export data and reproduction commands alongside the snapshots; the tool does not discover content, launch games or verify truth of caller declarations. Project-specific exporters are required. No absolute or parent traversal paths, symlink evidence, reused file identities or hard links accepted; input limits are 8 MiB per JSON, 250,000 stable IDs per snapshot, 12 screenshot pairs, 32 MiB/8,388,608 pixels per PNG. Run on a quiescent reviewed measurement directory. Inspect each scope separately.

## PNG pixel regression review

The optional visual path requires Pillow in an approved Python environment; structural checks use the standard library only. The tested optional dependency is Pillow 13.0.0 under Python 3.12. To reproduce the visual tests with a compatible approved environment, install the pinned CI version:
```bash
python -m pip install --only-binary=:all: Pillow==13.0.0
```
Other compatible reviewed Pillow versions may work; keep dependencies updated for security. No automatic installation occurs. See https://pypi.org/project/pillow/13.0.0/.

Use matched 8-bit RGB or opaque RGBA PNG without implicit scaling, color conversion, transparency or animation. The comparator refuses incompatible dimensions and differing ICC/gamma/sRGB/chromaticity metadata. Use a consistent capture pipeline and SDR/display transform; this is a raw RGB pixel check, not a perceptual, HDR or color-accurate fidelity score. Record render and camera states before capture; matching metadata alone does not prove equivalence.

The comparator reports:
- Changed pixel percentage: pixels where the largest channel difference exceeds the explicit 0–254 tolerance.
- Mean absolute channel difference across RGB channels (0–255).
- Worst changed percentage in an up-to-8×8 partition of the complete image, with exact pixel bounds. This makes some local changes visible even when the global changed fraction is small.

No masks, cropping, image rescaling or hidden ignored regions. Match animation/time when possible and review multiple views; isolated screenshots cannot detect flicker, temporal reconstruction instability, animation or movement correctness. An intentional lighting, material or visual improvement may exceed a threshold; report it and obtain manual review instead of claiming the difference proves a defect. Conversely an identical image does not prove a feature is integrated. Missing Pillow, absent files, mismatched views or unsupported image format are insufficient, not passes.

## Run and interpret

From the skill directory:
```bash
python scripts/evaluate_quality.py /path/to/measurements/contract.json
```

Exit 0: all declared measurable/identity/pixel thresholds met; 1: at least one threshold or preservation gate failed; 2: invalid or insufficient evidence. Failure takes precedence over insufficient when both are observed. Examine every row and pending manual check. Missing snapshots or invalid source/revision/scope prevent comparison. Review all required contracts and runtime matrices before recommending deployment. A numeric pass is never automatic approval, evidence of commercial quality, proof of runtime provenance, fidelity certification, or proof of scene completeness.
