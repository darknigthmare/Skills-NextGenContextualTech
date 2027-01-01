# Deployment and updates
Install the complete skill from a reviewed commit into each agent's supported project directory. Verify current client documentation. Inventory existing installations and local modifications first. Never overwrite customized skills silently. For updates compare old upstream, installed copy and new upstream; preserve local changes or report conflicts. Use a separate branch and PR for each authorized consumer repository, run its tests, record source commit and installed version. Do not copy private project code into this public repository. Verify discovery with activation-tests.md. Roll back by reverting the installation commit.


## Controlled local update
1. Obtain trusted, pinned old and new upstream directories; never execute code from unknown downloads.
2. Stop coding agents and other writers. Review the JSON from `scripts/plan_update.py OLD INSTALLED NEW`.
3. Resolve every conflict manually before proceeding; review deletions. The three directories must be disjoint.
4. Optionally run `scripts/stage_update.py OLD INSTALLED NEW OUTPUT` and inspect the resulting copy.
5. For an authorized installation named nextgen-contextual-tech, run `scripts/apply_update.py OLD INSTALLED NEW --apply`. It builds a fresh staging copy, validates its skill and registry, checks content hashes, renames the original to a sibling transaction backup and promotes the candidate.
6. Retain the returned backup and validate client discovery and project tests. Update the provenance record only after success.

The two directory renames are not atomic together. Do not run concurrently or on a shared/untrusted writable filesystem. A crash or interrupted filesystem operation may require manual recovery. If promotion fails, the tool attempts to restore the original; recovery paths are reported. Do not delete the transaction directory until verification is complete. For manual rollback, stop writers, inspect the backup, move the current installation to a separate unused quarantine path, then rename the backup to the original path and verify. Never overwrite an occupied recovery path.

## Shared entry points for Codex and Claude Code

The central repository also ships a small bridge. For a new consumer run these commands from a reviewed repository checkout. Preview first. Omit --agent to target both clients.

```bash
python -I -B bridge/install.py PROJECT
python -I -B bridge/install.py PROJECT --apply
python -I -B bridge/resolve.py
python -I -B bridge/resolve.py --offline
python -I -B bridge/resolve.py --rollback
```

The installer stages each destination separately and does not replace existing guides. For an existing installation review a separate diff per project, keep the full local guide as FALLBACK.md and keep local resources alongside it. Preserve custom rules in the active guide. Keep the existing UPSTREAM.md with the old bundle as its provenance. Avoid concurrent writers. Verify both client paths and review the diff before adoption. The bridge has no production hooks. Updating the central workflow, scripts, catalogue and references only requires a new successful central push. Changing the bootstrap itself or local overrides still needs a consumer update.

Use Python 3.10+ and Git on a trusted host. With the local resolver, use a private cache outside the project. The default is ~/.cache/nextgen-contextual-tech. The online path selects the most recent matching successful push by workflow run number on main, fetches that exact Git commit over HTTPS and exports regular files under nextgen-contextual-tech. Git filters and submodules are excluded. The resolver does not execute those files. Review code before use. Offline mode checks the recorded SHA-256 inventory before returning a cached directory. The inventory detects accidental changes and assumes local cache ownership. It cannot authenticate a maliciously rewritten index. Use Python -B while running cached tools and keep output elsewhere. Keep a single writer per cache and separate caches across trust boundaries.

The resolver keeps up to eight entries in the active history. Older snapshot directories remain until separately cleaned up. On network failure, including rate limits, look for cache warnings. A rollback selects the preceding intact snapshot and moves it to the front of the offline history. Use --offline to stay there. An online lookup follows successful builds again. An explicit --pin FULL_COMMIT bypasses CI selection and is for a known, reviewed revision. No network access or verified cache means using project fallback instructions and disclosing missing capabilities.

Check API behavior against [GitHub workflow runs](https://docs.github.com/en/rest/actions/workflow-runs). Client discovery and execution permissions depend on each installation.
