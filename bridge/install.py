"""Install new Codex and Claude Code entry points without modifying existing skills."""
import argparse
import json
import os
from pathlib import Path
import shutil
import tempfile

SOURCE = Path(__file__).resolve().parent
NAME = "nextgen-contextual-tech"
CLIENTS = {"codex":".agents", "claude":".claude"}


def install(root, clients, apply=False):
    root = Path(os.path.abspath(root))
    if any(p.is_symlink() for p in (root, *root.parents)):
        raise ValueError("Symlink project root or ancestor")
    if not root.is_dir():
        raise ValueError("Expected project directory")
    sources = {f:(SOURCE/f).read_bytes() for f in ("SKILL.md","resolve.py")}
    targets = {}
    for client in dict.fromkeys(clients):
        if client not in CLIENTS:
            raise ValueError("Unknown client")
        dest = root/CLIENTS[client]/"skills"/NAME
        if any(path.is_symlink() or (path.exists() and not path.is_dir())
               for path in (dest.parent.parent,dest.parent,dest)):
            raise ValueError("Unsafe destination: "+str(dest))
        if dest.exists():
            if any((dest/name).is_symlink() or not (dest/name).is_file()
                   or (dest/name).read_bytes()!=data for name,data in sources.items()):
                raise ValueError("Existing installation preserved: "+str(dest))
            targets[dest]="unchanged"
        else:
            targets[dest]="create"
    if apply and any(v == "create" for v in targets.values()):
        lock = root/".nextgen-install.lock"
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError as exc:
            raise ValueError("Another bridge installation is active; inspect stale locks manually") from exc
        os.close(fd)
        created, directories = [], []
        try:
            with tempfile.TemporaryDirectory(dir=root, prefix=".nextgen-install-") as tmp:
                stages = {}
                for i, (dest, status) in enumerate(targets.items()):
                    if status != "create":
                        continue
                    stage = Path(tmp)/str(i)
                    stage.mkdir()
                    for name, data in sources.items():
                        (stage/name).write_bytes(data)
                    stages[dest] = stage
                for dest, stage in stages.items():
                    for folder in (dest.parent.parent, dest.parent):
                        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
                            raise ValueError("Destination parent changed during installation")
                        if not folder.exists():
                            folder.mkdir(); directories.append(folder)
                    # mkdir is exclusive: an external install cannot be silently replaced.
                    dest.mkdir()
                    created.append(dest)
                    for name in sources:
                        (stage/name).rename(dest/name)
                    targets[dest] = "created"
        except BaseException as exc:
            preserved = []
            for dest in reversed(created):
                names = {p.name for p in dest.iterdir()} if dest.is_dir() and not dest.is_symlink() else None
                if names is not None and names.issubset(sources) and all(
                        not (dest/n).is_symlink() and (dest/n).is_file() and (dest/n).read_bytes() == sources[n] for n in names):
                    shutil.rmtree(dest)
                else:
                    preserved.append(str(dest))
            for folder in reversed(directories):
                try:
                    folder.rmdir()
                except OSError:
                    pass
            if preserved:
                raise ValueError("Install failed; concurrent edits preserved for recovery: " + ", ".join(preserved)) from exc
            raise
        finally:
            lock.unlink()
    return {str(k):v for k,v in targets.items()}


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project",type=Path)
    cli.add_argument("--agent",action="append",choices=CLIENTS)
    cli.add_argument("--apply",action="store_true")
    args=cli.parse_args()
    try:
        print(json.dumps(install(args.project,args.agent or CLIENTS,args.apply),indent=2))
    except (ValueError,OSError) as exc:
        cli.error(str(exc))
