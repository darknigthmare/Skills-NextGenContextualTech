# NextGen Contextual Tech

Portable Agent Skill for context-sensitive AAA engineering, technology discovery, validation and cross-project reuse.

## 3.1.0-rc.1 — small 2D and web games

Short routes and a decision ladder now open the skill, so that a small game gets the right fix before a long list of technologies. The [2D web guide](nextgen-contextual-tech/references/web-2d.md) covers fixed timestep, neighbor search, pre-rendered effects, touch and scaling. `scripts/bench_web.mjs` measures an unmodified browser game, compares two versions, checks that its speed does not depend on the refresh rate, and tests phone layout and touch. Profiles now recognize phone targets and 2D games, and 3D-only candidates leave the 2D recommendations.

## 3.0.0-rc.2 — 50 implemented improvements

This release adds 50 traceable changes across project context, asset validation, runtime diagnostics, evidence tooling and distribution. See [the complete implementation ledger](docs/IMPROVEMENTS_50.md) and its [machine-readable source/test mapping](nextgen-contextual-tech/assets/improvements-50.json). Each item links to implementation files and named regression tests.

Local release validation: **321 tests passed, zero skipped** (284 Python, 37 Node), with native Blender 4.3.2 and Godot 4.8 fixture tests. See [the validation record](docs/VALIDATION_3.0.0-rc.2.json). An independent fixture evaluation also checked non-game projects, constrained Canvas 2D, monorepo isolation and the report/evidence workflow. This does not establish consumer-game performance or native Codex/Claude activation.

- Root-local `.nextgen.json` decisions, bounded monorepo discovery, sourced capability declarations, exclusions, prerequisite order and conservative before/after audits.
- Deeper glTF geometry/material/rig/animation inspection, world bounds, mip-chain estimates, LOD comparison and explicit asset budgets.
- Stutter, repeated-trial, paired-run, timeline, memory, outlier, input-latency and network diagnostics; resumable quality state and simulation backlog forecasts.
- A unified CLI, local doctor, redacted HTML/Markdown/SARIF, evidence manifests, five-category acceptance and read-only workflow orchestration.
- Reproducible ZIP packaging, session-pinned revisions, cooperative cache locks, protected pruning, two-client rollback, stronger resource validation and release checks.

These are working skill tools, not claims that 50 technologies have already been activated in every consumer game. Static leads, estimates, supplied measurements and native tests have distinct meanings. The recorded deployment inventory is [132 merged / 7 open PRs at the 2027-01-02 snapshot](docs/deployment/central-bridge-inventory-2027-01-02.md); consumer bridges and native client activation still have their own validation scopes.

```bash
python -B nextgen-contextual-tech/scripts/nextgen.py doctor PROJECT
python -B nextgen-contextual-tech/scripts/nextgen.py report PROJECT --brief
python -B nextgen-contextual-tech/scripts/nextgen.py workflow PROJECT --output OUTPUT_OUTSIDE_PROJECT --revision PROJECT_REVISION
python -B nextgen-contextual-tech/scripts/nextgen.py export OUTPUT_OUTSIDE_PROJECT/report.json report.html
python -B nextgen-contextual-tech/scripts/nextgen.py release-check . --tests
```

Read the [toolkit guide](nextgen-contextual-tech/references/toolkit.md) for all formats, bounds, exit codes and evidence limitations. The core stays dependency-light and usable without access to the author's repositories.

## Start with the shared skill

Use the central entry points for Codex and Claude Code to resolve the latest successful validation on main. Each task records one revision. The resolver checks local file integrity for offline use and supports rollback. Review [deployment](nextgen-contextual-tech/references/deployment.md) before installation.

```bash
python -I -B bridge/install.py PROJECT
python -I -B bridge/install.py PROJECT --apply
python -I -B bridge/resolve.py
```

For a first investigation, run from a reviewed checkout or resolve paths from the selected snapshot.

```bash
python -B nextgen-contextual-tech/scripts/report.py PROJECT --brief --limit 6
python -B nextgen-contextual-tech/scripts/report.py PROJECT --profile web --profile racing --focus streaming
```

The [context guide](nextgen-contextual-tech/references/context-routing.md) covers automatic English/French profile selection, explicit overrides and project skill coordination. If no profile matches, the automatic queue stays empty. Use --all to explore the full registry. Review the project's actual runtime, design scope and target devices before selecting changes.

| Engineering task | Resource |
| --- | --- |
| Improve a small 2D or Canvas browser game, prove its speed and behavior | [2D web guide and bench](nextgen-contextual-tech/references/web-2d.md) |
| Find reusable modules, check revisions and group exact duplicates | [Local reuse index](nextgen-contextual-tech/references/reuse-index.md) |
| Inspect models, textures and LODs, generate new Blender proxies | [Asset analysis and export](nextgen-contextual-tech/references/asset-tools.md) |
| Carry populations across distance bands, restore a session and adapt visual settings | [Optional JavaScript controllers](nextgen-contextual-tech/references/runtime-controllers.md) |
| Detect potential animation freezes, flashes or abrupt transitions | [Synchronized image sequences](nextgen-contextual-tech/references/sequence-review.md) |
| Review technology sources, prerequisites and alternatives | [Catalogue v3](nextgen-contextual-tech/references/expanded-registry.md) |

## Standalone installation

Review a pinned version of this repository, then copy the entire `nextgen-contextual-tech/` directory into the supported skill directory of the agent (for example `.agents/skills/` for Codex or `.claude/skills/` for Claude Code, subject to client version and configuration). Do not copy SKILL.md alone. Core scripts use Python 3.10+ and the standard library; image analysis uses optional Pillow. Blender is required for generating proxies. Node is used for testing JavaScript modules. Godot 4 enables the native smoke test.

From this repository:
```bash
python nextgen-contextual-tech/scripts/install.py /path/to/project --agent codex
python nextgen-contextual-tech/scripts/install.py /path/to/project --agent claude
```

The installer refuses to overwrite an existing installation. For other agents consult their documentation and use the complete skill folder.

Invoke: **Apply nextgen-contextual-tech to this project. Discover missing, underused and emerging technologies, select compatible improvements, implement them and validate the results.**

## Tools

Run from the repository root; replace PROJECT with an explicit project path.
```bash
python nextgen-contextual-tech/scripts/detect_project.py PROJECT
python nextgen-contextual-tech/scripts/report.py PROJECT
python nextgen-contextual-tech/scripts/scan_projects.py PROJECT_A PROJECT_B
python nextgen-contextual-tech/scripts/recommend.py --domain rendering --capability compute-support
python nextgen-contextual-tech/scripts/validate_registry.py
python nextgen-contextual-tech/scripts/validate_skill.py
python -m unittest discover -s tests -v
```

Static matches are not runtime evidence; a recommendation is a candidate, not an assurance of compatibility or performance.

### Combine contextual profiles

The registry includes 208 structured candidate techniques and 14 combinable profiles: open-world, fps-tps, fighting-2d, horde-survival, racing, vr-xr, city-builder-rts, geospatial, web, general-app, multiplayer, temporal-gameplay, mobile, 2d-world.

Example for a browser game with large terrain:
```bash
python nextgen-contextual-tech/scripts/recommend.py --profile open-world --profile web --blocked asset-lifetime
```
This reports the profile shortlist (including internal prerequisites) and propagates blocked requirements through the dependency graph. Use `--capability NAME` only with evidence for that capability; a profile does not imply hardware support. An explicit `--domain` narrows the returned rows. Review use cases, acceptance tests and alternatives, and verify documentation for the exact engine version. The registry is an investigation seed, not a closed list.

### Frame cost hotspots

`python -B nextgen-contextual-tech/scripts/hotspots.py PROJECT` lists likely per-frame costs by file and line, with a first fix and a check. These are static leads to confirm in a profiler.

### Combined static audit

The scanner searches 214 lexical signal categories (208 canonical technologies and six legacy categories), reports file/line evidence, and explicitly reports incomplete scan scope. The combined report keeps static leads separate from capability checks:
```bash
python nextgen-contextual-tech/scripts/report.py PROJECT --profile open-world --profile web --blocked asset-lifetime
python nextgen-contextual-tech/scripts/audit_technologies.py PROJECT --max-files 5000 --max-total-bytes 33554432
python nextgen-contextual-tech/scripts/scan_projects.py PROJECT_A PROJECT_B
```
The multi-project output includes shared static signals for distinct project roots. These are inspection leads, not proof of portable modules. No technology is confirmed by name matching. See [static audit scope and limits](nextgen-contextual-tech/references/static-audit.md).



## Runtime capture and regression gates

Normalize actual engine-profiler CSV or export captures from the standalone JavaScript frame recorder. Use the example config/budget files in `nextgen-contextual-tech/assets/runtime/` as templates, not as measured project data. Compare repeated trials with matching configurations, sources, warmup and unit conversion. Missing metrics, insufficient samples or unknown/synthetic origins cannot pass the evidence gate.

```bash
python nextgen-contextual-tech/scripts/capture_runtime.py frames.csv --config config.json --capture-id before-01 --source engine-profiler --revision BASE --origin runtime
python nextgen-contextual-tech/scripts/evaluate_runtime.py --before before-01.json before-02.json before-03.json --after after-01.json after-02.json after-03.json --budgets budgets.json
node --test tests/*.mjs
```
See [runtime instrumentation](nextgen-contextual-tech/references/runtime-instrumentation.md) for the measurement contract; the scripts cannot authenticate real runtime provenance. They do not automatically launch or instrument native games.

### Native Godot and multi-scenario gates

The Godot 4.x opt-in interval recorder is in `nextgen-contextual-tech/assets/runtime/godot/`. It requires an explicit existing-loop integration and measures callback intervals, not GPU work. Its native headless smoke test skips if Godot 4.x is not installed. Unity and Unreal collection guidance uses version-appropriate profiler exports; those engines are not tested by this release.

Copy `nextgen-contextual-tech/assets/runtime/runtime-matrix.example.json` into a measurement directory, specify required scene/device configurations and project-specific budgets, and list the normalized capture files. Empty capture lists deliberately remain insufficient. Each case must meet its own absolute p95/p99 gates and repeated-trial minimums; no average across cases can hide a regression.
```bash
python nextgen-contextual-tech/scripts/evaluate_matrix.py measurements/matrix.json
python -m unittest discover -s tests -p test_godot_recorder.py -v
```
See [native runtime collection](nextgen-contextual-tech/references/native-runtime.md) and [scenario coverage](nextgen-contextual-tech/references/scenario-matrix.md). The numerical tool cannot authenticate provenance, certify full scenario coverage or complete manual gameplay/visual checks.

### Content preservation and matched visuals

Before an optimization, define project-specific content/identity and matched-view thresholds using `nextgen-contextual-tech/assets/quality/contract.example.json` and `snapshot.example.json`. Capture independent before/after inventories and, if relevant, actual runtime screenshots with matched camera, settings and simulation state. Do not reduce level size, population, objectives, variety or interactions to improve frame-time scores. Optional PNG comparison uses Pillow and reports full-image changes plus the worst local tile; it does not certify art quality or gameplay.
```bash
python nextgen-contextual-tech/scripts/evaluate_quality.py measurements/contract.json
python -m unittest discover -s tests -p test_quality.py -v
```
See [content preservation and visual regression](nextgen-contextual-tech/references/quality-contract.md). A numeric pass still requires manual review; the tool never verifies the provenance or completeness of a supplied inventory.

## Updates

Use reviewed old and new repository snapshots. Paths OLD/NEW/INSTALLED refer to the **skill directories**, not repository roots. Stop all concurrent writers, review conflicts and deletions before promotion.
```bash
python nextgen-contextual-tech/scripts/plan_update.py OLD INSTALLED NEW
python nextgen-contextual-tech/scripts/stage_update.py OLD INSTALLED NEW OUTPUT
python nextgen-contextual-tech/scripts/apply_update.py OLD INSTALLED NEW --apply
```
The last command retains the original directory as a backup and attempts restoration on failure; keep that backup until verification is complete. See [deployment and recovery](nextgen-contextual-tech/references/deployment.md).

## Scope

The skill does not automatically grant repository access, install SDKs, prove runtime activation or guarantee performance. Agent discovery requires validation in each target client. See [Agent Skills format](https://agentskills.io/specification).
