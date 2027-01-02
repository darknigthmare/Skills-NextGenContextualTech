# Static audit and contextual report
Use the lexical scanner as an investigation accelerator, not a feature detector. It searches 208 canonical registry identifiers through curated generic symbol/API/name patterns plus six legacy categories. Patterns are not version-specific support checks; a match in a declaration, comment, test, disabled flag or configuration is not runtime activation. Conversely a custom implementation may not use any of these names. Inspect real code paths and runtime before assigning stronger statuses.

Run the scanner or combined report from the reviewed skill directory:
```bash
python scripts/audit_technologies.py PROJECT
python scripts/report.py PROJECT --profile open-world --profile web
python scripts/report.py PROJECT --profile web --blocked webgpu-api
python scripts/scan_projects.py PROJECT_A PROJECT_B
```
Pass only authorized local project roots. On each scan, the default search cap is 20,000 eligible files, 20,000 visited directories, 1 MB per file and 128 MiB total source bytes. CLI flags can lower or raise file and total-byte caps for a deliberate scope. The audit never executes project code or contacts the network; use stable local read-only snapshots and do not assume safety against concurrent filesystem mutations. It excludes common generated directories, hidden directories, lockfiles, skill directories and symlink/special files. Binary, oversized and unreadable eligible files are counted. The manifest detector additionally reads up to 1 MB plus a size-check byte of root package.json.

## Frame cost hotspots
`python -B scripts/hotspots.py PROJECT` inspects JavaScript, TypeScript, C# and GDScript for eight patterns, from the usual largest cost to the smallest: one object per draw in a large loop, shadow-casting lights in a loop when the renderer enables shadows, real-time lights in a loop, a geometry or material per object, uncapped pixel ratio, scene lookups per frame, allocations per frame and motion without elapsed time. Each entry gives evidence, the likely cost, a first fix and the check that confirms it. `report.py` prints the same list before technology recommendations.

Every entry is a `static_lead`. The scan reads text, ignores comments and strings, and cannot see dynamic calls, engine scenes or shader code. Confirm in a profiler. `incomplete: true` means that files were skipped.

## Coverage and statuses
Interpret coverage and statuses:
- static_lead: one or more lexical matches in the scanned scope. Evidence gives relative file/line, at most 30 per rule; match_lines counts all matching lines, not unique features. evidence_truncated signals omitted hits.
- not_detected: no match for that rule within the selected readable scope; not evidence that the feature is missing.
- unknown: rule not available or the scan was incomplete and gave no match. Review coverage.limit and coverage.skipped before drawing conclusions.

The full combined report keeps the full audit, even when profiles narrow the recommendation shortlist. A recommendation's audit_status and status describe different things: static evidence and explicitly declared capability requirements. Never pass --capability based solely on a lexical match or dependency declaration. If requirements are unknown, the status remains investigate. If blocked requirements occur anywhere in the dependency chain, the status remains blocked even when a symbol exists.

For cross-project reuse, scan_projects reports shared_static_leads for distinct supplied roots. It does not compare implementation bodies, Git history, licenses or interfaces. Treat overlap as a lead to inspect, then follow the reuse protocol and test a shared interface. No project files are copied or modified by these tools. Reports can reveal relative source paths and project locations: review before sharing externally.

For profile inference, compact reports and skill coordination, read [context routing](context-routing.md). For exact duplicate grouping and revision evidence use the [reuse index](reuse-index.md).
