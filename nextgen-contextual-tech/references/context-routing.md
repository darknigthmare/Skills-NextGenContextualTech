# Context inference and coordination

From the reviewed skill directory, run the shortest useful report first.

```bash
python -B scripts/report.py PROJECT --brief --limit 6
python -B scripts/report.py PROJECT --profile open-world --profile web --focus streaming
python -B scripts/report.py PROJECT --profile fighting-2d --blocked webgpu-api
python -B scripts/report.py PROJECT --all
```

With no explicit profile, inspect the manifest, selected code and design text for English/French cues. One distinctive marker or two complementary cues suggest a profile. A weak cue stays visible as evidence only. If none qualify the queue is empty. Explicit profiles replace inference. The full report includes all static candidates. The compact view limits the investigation queue, separates declared and blocked technologies and lists up to three evidence locations per row. The `--focus` options cpu, gpu, memory, streaming and stutter prioritize a symptom selected by the caller. Confirm that symptom with measurements. For a project with a 2D profile and no 3D profile, engine, asset or wording, 3D-only candidates are removed from the recommendations and listed in `context.excluded_3d` (the compact view gives their number); use `--all` to see everything. An unknown prerequisite stays unresolved.

The inference pass is separate from the [source scanner](static-audit.md). It considers up to 1,500 code/design files, 4,000 directories, 512 KiB per file and 8 MiB total, subject to lower CLI budgets. Very long lines over 8192 characters are skipped. Check inference.scope.limited, evidence, and file coverage. Manifest and asset hints can describe planned features, tooling or cut content. A mention of units, a genre, a rendering API or a file extension cannot establish live support or world dimensions. Verify the actual client, hardware, route, art direction, entity count and implementation. Split mixed projects by root or use explicit profiles. A game with multiple modes may need a separate run for each.

## Root-local project contract

An optional `.nextgen.json` in the exact selected project root records repeatable decisions. It is read only, limited to 128 KiB and rejected if it is a symlink, contains duplicate JSON fields, unknown fields or invalid registry identifiers. The format is versioned by [project-context.schema.json](../assets/project-context.schema.json). Ancestor configuration is never inherited. The report includes the config hash, root and field origins.

```json
{
  "schema_version": 1,
  "project_id": "my-web-game",
  "profiles": ["web"],
  "capabilities": {
    "webgpu-api": {
      "status": "unknown",
      "source": "docs/target-matrix.md",
      "reason": "Target browser and adapter have not been checked"
    }
  },
  "exclusions": {
    "webgpu-backend": {
      "source": "docs/decisions/rendering.md",
      "reason": "This iteration must preserve the current renderer"
    }
  },
  "priorities": {
    "frustum-culling": {
      "benefit": 3,
      "confidence": 0.6,
      "effort": 2,
      "risk": 1,
      "source": "docs/profiling-plan.md",
      "reason": "A bounded experiment on the recorded camera route"
    }
  }
}
```

Precedence is explicit CLI/API profiles and domains, then configured values, then inferred profiles. Explicit capability declarations override the configured status of that identifier; unrelated configured declarations remain. `--all` selects the complete registry instead of configured/inferred profiles, retains explicit configuration constraints and bypasses inferred scope exclusions. `--no-config` ignores the configuration. An empty configured profile list leaves the automatic queue empty. Invalid profiles, domains, capability identifiers, or simultaneous available/blocked declarations fail with a diagnostic. An available technology cannot also be explicitly excluded.

Capability statuses are `available`, `blocked` and `unknown`. Each configured declaration needs a source and reason. Source text records caller provenance; the tool does not fetch it or certify it. Even `available` remains a declaration with `runtime_verified: false`. Renderer symbols, package names, engine versions and source matches never create available hardware capabilities.

```bash
python -B scripts/report.py PROJECT --profile open-world --domain world
python -B scripts/report.py PROJECT --blocked webgpu-api
python -B scripts/report.py PROJECT --exclude 'webgpu-backend=Keep the existing renderer for this release'
python -B scripts/report.py PROJECT --no-config --all
```

`--exclude` replaces the configured and inferred exclusion maps for that invocation. An explicit configuration/API exclusion map, including an empty map, also takes priority over inferred exclusions. Exclusion reasons remain in full and compact reports, including exclusions outside the active profile. Excluded technologies are omitted from the actionable compact queue; their dependent technologies remain blocked. `execution_plan.steps` provides prerequisite order independently of recommendation ranking. Entries with unknown prerequisites remain investigation steps. Completing a planned step does not automatically make a dependency available. Dependencies outside a domain-filtered selection are listed explicitly.

Priority estimates are optional and caller-supplied: benefit 0–5, confidence 0–1, effort 1–5, risk 0–5. The transparent score is `benefit × confidence / (effort × (1 + risk))`. Readiness groups still precede estimates, and dependencies still precede dependents in the execution plan. The score is a prioritization aid; `measured_gain` stays `null`. Static match counts do not influence it. Use measured benchmark results to decide whether an experiment succeeded.

## Explicit Canvas 2D design constraints

Profile inference recognizes a declaration such as “2D browser fighting game”. Negated API mentions such as “No WebGL” or “WebGPU is not supported” do not count as positive profile evidence; `inference.negative_hints` retains their locations when encountered. They never declare hardware support or hardware absence.

A narrow automatic policy applies when project design text explicitly keeps Canvas 2D as the renderer and explicitly rules out requiring WebGL and WebGPU. The selected context scan must be complete and contain no positive mixed-renderer/3D lead. Under that contract, GPU renderer/shader work and unrelated mesh/material pipeline changes are excluded from the actionable queue with their source lines. Additional explicit preservation statements are needed to exclude dynamic resolution, changed lighting/color response, or replacing existing animation frames with skeletal deformation. A declared absence of an online mode excludes network rollback while retaining deterministic replay for local debugging. A simple pixel-art mention or `getContext('2d')` call is insufficient to impose these restrictions.

Each decision appears in `inference.constraints`, with evidence, conflicts and review status. Reports label applied exclusions `origin: inferred_constraint`. A positive 3D asset, native-engine manifest, renderer dependency or alternative API/code lead makes the root ambiguous and keeps this policy in `review_required`; those leads still do not establish active hardware support. An incomplete context scan also leaves the decision for review. These are bounded lexical rules for explicit design contracts, not a general natural-language policy interpreter.

`--profile` and `--domain` narrow the shortlist while preserving those design constraints. To explore a deliberate change, use `--all`, provide an explicit exclusion map, declare the specific technology under review, or update the project design. For example, a declaration of `webgpu-backend` overrides an inferred exclusion of that technology and records the override; declaring only `webgpu-api` availability does not waive the Canvas renderer contract. `context.automatic_exclusion_policy` explains which inferred restrictions were applied or superseded. No command in this workflow changes the project renderer.

## Monorepos and manifest evidence

```bash
python -B scripts/discover_projects.py MONOREPO --max-depth 6 --max-projects 50
python -B scripts/report.py MONOREPO/apps/game --brief
python -B scripts/report.py MONOREPO/apps/dashboard --brief
```

Discovery returns root-relative project paths and their manifest markers. It skips symlinks, hidden directories, dependencies and generated output. Defaults bound the traversal to 8 levels, 4,000 directories, 50,000 entries and 100 project roots; coverage reports every reached limit. Discovery performs no project execution or installation. Run each returned root separately to keep its configuration and decisions scoped. A report of the monorepo root itself scans eligible descendants and can mix contexts; it does not pretend to be a per-package audit.

Manifest detection preserves declared Node dependency versions, Unreal engine associations, Unity editor versions, Godot feature versions, and Rust compiler requirements. Rust version/dependency parsing uses the standard TOML reader in Python 3.11+; Python 3.10 keeps the root marker and explicitly reports that version detection is unavailable. `pipeline_evidence` exposes Godot rendering-method settings, Unity URP/HDRP dependencies and selected Unreal renderer/RHI settings with source locations. These are configuration leads, not proof of the installed engine, enabled asset or active runtime pipeline. Invalid manifests appear as diagnostics, while other detectable engines remain visible.

## Compare before and after

Keep snapshots outside the audited root so they do not become source-scan inputs.

```bash
python -B scripts/report.py PROJECT > ../project-before.json
# Apply and validate the scoped change, then run the same report.
python -B scripts/report.py PROJECT > ../project-after.json
python -B scripts/compare_audits.py ../project-before.json ../project-after.json
```

The versioned diff follows [audit-diff.schema.json](../assets/audit-diff.schema.json). It compares complete reports, requires matching project identity and scanner hash, and checks complete scan coverage. `project_id` can identify the same explicitly selected project across checkout paths; give different projects different identifiers. Legacy reports without scope, compact reports, different scanner versions, missing candidate rows and incomplete scans never establish feature removal. Compact reports fail validation; missing or incomparable scope yields `unknown` changes. Comparable transitions can report `lead_added`, `lead_no_longer_detected`, or `evidence_changed`. They describe lexical evidence only; runtime behavior and performance require their own measurements.

## Coordinate the work

Review each discovered guide inside the relevant client's skills folder or the project skills folder. Where bytes differ, compare instructions and preserve the applicable local behavior. A missing role may be covered by the project's existing process. Never install a dependency just because a role is listed.

1. Establish design scope and deliverables with GameFactory when relevant. Let LevelDesignMaster define traversal, gameplay density and spatial constraints. Use Quest & StoryMakers to check meaningful objectives and progression where available.
2. Use Earth Centralisations for shared geographic infrastructure after checking interfaces and licenses. Inside that repository, compare consumer needs and version the shared contract.
3. Coordinate Fidelity Followers with the asset owner. Use Sprite Forge for sprite sheets and animation work, or img2threejs for the authorized 3D pipeline. Compare both where a game mixes scenes and sprite assets.
4. Assign one owner per modified file. Use NextGen for technical compatibility, implementation ordering, runtime measurements, fallback and final regression gates. Record disagreements, assumptions and unresolved checks. Preserve gameplay authority when visibility or visual fidelity changes.

Example decision: if a fast-moving camera shows holes while switching tiles, compare request time, decode/upload stalls and eviction. Check visibility bounds and persistent state. Test predictive loading on the same recorded path including a sudden reversal, then compare peak memory, late tiles and frame times. Reject changes that shorten the route or lower required draw distance to mask the symptom.
