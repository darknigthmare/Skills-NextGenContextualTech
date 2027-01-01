# Context inference and coordination

From the reviewed skill directory, run the shortest useful report first.

```bash
python -B scripts/report.py PROJECT --brief --limit 6
python -B scripts/report.py PROJECT --profile open-world --profile web --focus streaming
python -B scripts/report.py PROJECT --profile fighting-2d --blocked webgpu-api
python -B scripts/report.py PROJECT --all
```

With no explicit profile, inspect the manifest, selected code and design text for English/French cues. One distinctive marker or two complementary cues suggest a profile. A weak cue stays visible as evidence only. If none qualify the queue is empty. Explicit profiles replace inference. The full report includes all static candidates. The compact view limits the investigation queue, separates declared and blocked technologies and lists up to three evidence locations per row. The `--focus` options cpu, gpu, memory, streaming and stutter prioritize a symptom selected by the caller. Confirm that symptom with measurements. An unknown prerequisite stays unresolved.

The inference pass is separate from the [source scanner](static-audit.md). It considers up to 1,500 code/design files, 4,000 directories, 512 KiB per file and 8 MiB total, subject to lower CLI budgets. Very long lines over 8192 characters are skipped. Check inference.scope.limited, evidence, and file coverage. Manifest and asset hints can describe planned features, tooling or cut content. A mention of units, a genre, a rendering API or a file extension cannot establish live support or world dimensions. Verify the actual client, hardware, route, art direction, entity count and implementation. Split mixed projects by root or use explicit profiles. A game with multiple modes may need a separate run for each.

## Coordinate the work

Review each discovered guide inside the relevant client's skills folder or the project skills folder. Where bytes differ, compare instructions and preserve the applicable local behavior. A missing role may be covered by the project's existing process. Never install a dependency just because a role is listed.

1. Establish design scope and deliverables with GameFactory when relevant. Let LevelDesignMaster define traversal, gameplay density and spatial constraints. Use Quest & StoryMakers to check meaningful objectives and progression where available.
2. Use Earth Centralisations for shared geographic infrastructure after checking interfaces and licenses. Inside that repository, compare consumer needs and version the shared contract.
3. Coordinate Fidelity Followers with the asset owner. Use Sprite Forge for sprite sheets and animation work, or img2threejs for the authorized 3D pipeline. Compare both where a game mixes scenes and sprite assets.
4. Assign one owner per modified file. Use NextGen for technical compatibility, implementation ordering, runtime measurements, fallback and final regression gates. Record disagreements, assumptions and unresolved checks. Preserve gameplay authority when visibility or visual fidelity changes.

Example decision: if a fast-moving camera shows holes while switching tiles, compare request time, decode/upload stalls and eviction. Check visibility bounds and persistent state. Test predictive loading on the same recorded path including a sudden reversal, then compare peak memory, late tiles and frame times. Reject changes that shorten the route or lower required draw distance to mask the symptom.
