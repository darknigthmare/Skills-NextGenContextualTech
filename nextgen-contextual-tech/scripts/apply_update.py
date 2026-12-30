"""Promote a validated three-way staged update, retaining the original backup.

Use only reviewed, trusted snapshots and a quiescent installation. The two
directory renames are not a single atomic transaction; the backup is retained
for recovery even if the second rename or subsequent verification fails.
"""
import argparse
import json
import shutil
import tempfile
from pathlib import Path

from plan_update import inventory
from stage_update import stage
from validate_skill import validate as validate_skill
from validate_registry import validate as validate_registry


def checked_directory(value):
    path = Path(value).absolute()
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError(f"Symlinked input path: {path}")
    if not path.is_dir():
        raise ValueError(f"Directory unavailable: {path}")
    return path.resolve()


def apply_update(old, installed, new):
    old, installed, new = map(checked_directory, (old, installed, new))
    if installed.name != "nextgen-contextual-tech":
        raise ValueError("Expected the installed nextgen-contextual-tech directory")
    for a, b in ((old, installed), (old, new), (installed, new)):
        if a.is_relative_to(b) or b.is_relative_to(a):
            raise ValueError("Input directories must be disjoint")
    original = inventory(installed)
    transaction = Path(tempfile.mkdtemp(prefix=".nextgen-update-", dir=installed.parent))
    staged = transaction / installed.name
    backup = transaction / "backup"
    rejected = transaction / "rejected"
    moved = False
    promoted = False
    try:
        stage(old, installed, new, staged)
        errors = validate_skill(staged)
        registry = json.loads((staged / "assets/technology-registry.json").read_text(encoding="utf-8"))
        errors += validate_registry(registry)
        if errors:
            raise ValueError("Staged skill failed validation: " + "; ".join(errors))
        expected = inventory(staged)
        if inventory(installed) != original:
            raise ValueError("Installed skill changed during preparation")
        installed.rename(backup)
        moved = True
        try:
            if inventory(backup) != original:
                raise ValueError("Original backup failed verification")
            if installed.exists() or installed.is_symlink():
                raise RuntimeError("Installation path unexpectedly occupied")
            staged.rename(installed)
            promoted = True
            if inventory(installed) != expected:
                raise ValueError("Promoted skill failed verification")
        except BaseException as exc:
            # Never discard the original backup. Preserve an unsuccessful
            # promoted copy separately if it belongs to this transaction.
            try:
                if promoted and installed.is_dir():
                    installed.rename(rejected)
                if installed.exists() or installed.is_symlink():
                    raise RuntimeError("Installation path occupied; manual recovery required")
                backup.rename(installed)
                if inventory(installed) != original:
                    raise RuntimeError("Restored installation failed verification")
            except BaseException as recovery_error:
                raise RuntimeError(
                    f"Update failed; inspect recovery files in {transaction}: {recovery_error}"
                ) from exc
            raise RuntimeError(f"Update failed; original restored. Recovery files: {transaction}") from exc
    except BaseException:
        # Keep recovery files if the original was moved or a failed promotion
        # was retained. Before promotion, only our private staging tree exists.
        if not moved and installed.is_dir():
            shutil.rmtree(transaction)
        raise
    return {"installed": str(installed), "backup": str(backup), "verified": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("old", "installed", "new"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--apply", action="store_true", help="explicitly authorize replacement")
    args = parser.parse_args()
    if not args.apply:
        parser.error("Use plan_update.py to review changes first, then pass --apply")
    try:
        print(json.dumps(apply_update(args.old, args.installed, args.new), indent=2))
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
