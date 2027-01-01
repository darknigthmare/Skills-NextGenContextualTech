"""Install new Codex and Claude Code entry points without modifying existing skills."""
import argparse
import json
from pathlib import Path
import tempfile

SOURCE = Path(__file__).resolve().parent
NAME = "nextgen-contextual-tech"
CLIENTS = {"codex":".agents", "claude":".claude"}


def install(root, clients, apply=False):
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Expected project directory")
    sources = {f:(SOURCE/f).read_bytes() for f in ("SKILL.md","resolve.py")}
    targets = {}
    for client in dict.fromkeys(clients):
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
    if apply:
        for dest,status in targets.items():
            if status!="create":
                continue
            dest.parent.mkdir(parents=True,exist_ok=True)
            with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
                stage=Path(tmp)/NAME
                stage.mkdir()
                for name,data in sources.items():
                    (stage/name).write_bytes(data)
                if dest.exists() or dest.is_symlink():
                    raise ValueError("Destination appeared during installation")
                stage.rename(dest)
            targets[dest]="created"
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
