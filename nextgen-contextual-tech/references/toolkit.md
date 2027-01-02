# Toolkit operations

Run from the selected skill directory. Every command has `--help`; replace uppercase placeholders with explicit paths. The tools do not install dependencies, run project scripts, authenticate evidence or deploy consumers.

## Unified entry point

```bash
python -B scripts/nextgen.py doctor PROJECT
python -B scripts/nextgen.py discover MONOREPO
python -B scripts/nextgen.py report PROJECT --brief
python -B scripts/nextgen.py workflow PROJECT
python -B scripts/nextgen.py workflow PROJECT --output NEW_OUTPUT --revision PROJECT_REVISION
```

Doctor reports executable and entry-point availability, without launching clients, initializing a GPU or inferring VRAM. Availability never proves activation. Workflow previews by default. With a new output directory **outside the project**, it runs only bundled context/report/optional asset audits, with bounded timeouts. It never runs project hooks, package managers or builds. Exit codes and timeouts are recorded. `completed` means audits finished; the revision is declared and runtime is unverified. Export raw reports before sharing because they may contain project paths.

## Report export

```bash
python -B scripts/nextgen.py export audit.json audit.html --format html
python -B scripts/nextgen.py export audit.json audit.md --format markdown
python -B scripts/nextgen.py export audit.json audit.sarif --format sarif
```

Outputs must be new files. Default redaction removes common credential fields, raw excerpt fields and absolute local roots. Add `--redact-root PATH` for other known roots. Review privacy manually: pattern-based redaction is not comprehensive DLP. HTML is escaped and self-contained, with no script/external requests and a restrictive content policy. Markdown uses escaped fenced content. SARIF 2.1.0 exports informational static leads with relative file locations; these are neither vulnerabilities nor runtime confirmations.

## Evidence and acceptance

```bash
python -B scripts/nextgen.py evidence create MEASUREMENTS manifest.json --revision REV --file capture-a.json --file quality.json
python -B scripts/nextgen.py evidence verify MEASUREMENTS manifest.json
python -B scripts/nextgen.py acceptance MEASUREMENTS/acceptance.json
```

Evidence manifests inventory selected relative files with byte counts and SHA-256 values. Optional command records have `argv` and `exit_code`; these are already-executed declarations, never commands run by the manifest tool. Do not include tokens. Environment/private-key filenames, escaping paths and symlinks are rejected. Digests detect subsequent changes, not authenticity.

An acceptance manifest has integer `version: 1`, a nonempty `revision`, and `checks` containing exactly `performance`, `assets`, `visual`, `coverage`, `manual`. Each check maps to `{ "file": "relative-envelope.json", "sha256": "64-hex-digest" }`. Example incomplete envelope:

```json
{
  "version": 1,
  "category": "coverage",
  "revision": "actual-target-revision",
  "status": "insufficient",
  "evidence": ["actual matrix report and reviewed scenario definition"],
  "required_cases": ["low-device", "dense-scene"],
  "completed_cases": []
}
```

Use the actual evaluator/review outcome: `pass`, `fail`, `insufficient`. Missing categories, mismatched revisions, digest drift, empty references and missing scenarios cannot pass. References and case IDs must be unique nonempty strings. Coverage requires the exact declared case set. Manual review additionally requires `reviewed: true` and a reviewer identity, covering gameplay, fidelity and accessibility. Do not invent a review on someone's behalf. The tool cannot authenticate identity or capture provenance. Failure takes precedence; CLI codes are 0 accepted declarations, 1 failure, 2 insufficient/invalid. No automatic release follows acceptance.

## Source review and skill coordination

```bash
python -B scripts/nextgen.py sources --as-of 2027-01-02 --max-age-days 180
python -B scripts/nextgen.py coordinate PROJECT --role fidelity --role level-design --role sprites
```

Source triage checks registry URLs and optional `source_checked_on`/`source_version`. The operator supplies the date; no automatic network request occurs. Missing dates stay unverified, future dates invalid. A recent date alone never confirms support; check official docs for the exact engine/API/device. Coordination reads local names in `.agents/skills` and `.claude/skills`, orders relevant reviews and lists missing collaborators. It never executes, installs or overwrites skills. Aliases are hints; other names can be considered manually.

## Distribution and release

```bash
python -B scripts/nextgen.py package build SKILL_DIRECTORY nextgen.zip --revision FULL_REVIEWED_COMMIT
python -B scripts/nextgen.py package verify nextgen.zip
python -B scripts/nextgen.py release-check AUTHORING_REPOSITORY --tests
```

ZIPs use a sorted resource allowlist, fixed timestamps/permissions and stored entries. Equal payloads/revisions produce identical bytes. Default revision `working-tree` does not imply a commit. Verification checks paths, counts, sizes and digests without extraction, rejecting traversal, duplicates and symlinks. Integrity checking is not a signature.

Release checks require the complete authoring repository with tests. They check resources, registry, Python syntax, the 50-item source/test ledger, reproducible packaging and optionally Python/Node tests. Without `--tests`, the result is `incomplete`. Missing Node is explicit; optional Blender/Godot tests state their skips. Passing on one host does not establish all platforms or actual client activation. The ledger in `assets/improvements-50.json` is checked by `scripts/validate_improvements.py`; named test existence is distinct from a passing run.

## Deployment inventory

```bash
python -B scripts/nextgen.py rollout deployment-snapshot.json
```

An already-collected snapshot is checked for search pagination, unique PR URLs, merged/open classification and recorded HEAD checks/statuses. Neutral/pending/failure states remain distinct. The tool never fetches, approves or merges PRs. A snapshot belongs to its timestamp; refresh authorized reads before acting on quotas, branch rules or changing HEADs.

## Primary compatibility sources

- [Agent Skills specification](https://agentskills.io/specification).
- [OpenAI skill documentation](https://learn.chatgpt.com/docs/build-skills): `.agents/skills` and optional UI metadata.
- [Claude Code skills](https://code.claude.com/docs/en/skills): `.claude/skills` and client-specific discovery.
- [SARIF 2.1.0](https://docs.oasis-open.org/sarif/sarif/v2.1.0/os/sarif-v2.1.0-os.html).

Use the activation protocol on the actual client before claiming native Codex/Claude loading.
