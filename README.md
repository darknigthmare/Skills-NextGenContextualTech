# NextGen Contextual Tech

Portable Agent Skill for context-sensitive AAA engineering, technology discovery, validation and cross-project reuse.

## Install

Review a pinned version of this repository, then copy the entire `nextgen-contextual-tech/` directory into the supported skill directory of the agent (for example `.agents/skills/` for Codex or `.claude/skills/` for Claude Code, subject to client version and configuration). Do not copy SKILL.md alone. The scripts use Python 3.10+ and the standard library.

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
