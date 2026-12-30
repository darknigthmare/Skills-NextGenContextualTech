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
