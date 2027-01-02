"""Fixed release checks for the authoring repository; never install dependencies."""
import argparse
import ast
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from toolkit_io import dumps, read_json, safe_path
from validate_skill import validate as validate_skill
from validate_registry import validate as validate_registry
from validate_improvements import validate as validate_improvements
from package_skill import build, verify


def check(repo, tests=False):
    repo = safe_path(repo)
    skill = repo/"nextgen-contextual-tech"
    if not (repo/"tests").is_dir() or not (skill/"SKILL.md").is_file():
        raise ValueError("Release checks require the complete authoring repository, including tests")
    rows = []
    for name, errors in (("skill", validate_skill(skill)),
                         ("registry", validate_registry(read_json(skill/"assets/technology-registry.json"))),
                         ("traceability", validate_improvements(repo, read_json(skill/"assets/improvements-50.json")))):
        rows.append({"check": name, "status": "fail" if errors else "pass", "errors": errors})
    errors = []
    for path in [*skill.glob("scripts/*.py"), *repo.glob("bridge/*.py")]:
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=path.name)
        except (SyntaxError, UnicodeError) as exc:
            errors.append(str(exc))
    rows.append({"check": "python-syntax", "status": "fail" if errors else "pass", "errors": errors})
    archive = build(skill, "working-tree")
    rows.append({"check": "distribution", "status": "pass" if archive == build(skill, "working-tree") else "fail", "package": verify(archive)})
    for name, command, available in (
            ("python-tests", [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-q"], True),
            ("node-tests", ["node", "--test", *[str(p.relative_to(repo)) for p in sorted((repo/"tests").glob("*.mjs"))]], shutil.which("node") is not None)):
        if not tests:
            rows.append({"check": name, "status": "not_run"}); continue
        if not available:
            rows.append({"check": name, "status": "unavailable"}); continue
        with tempfile.TemporaryFile() as output:
            try:
                r = subprocess.run(command, cwd=repo, stdout=output, stderr=subprocess.STDOUT, timeout=120, check=False)
                code = r.returncode
            except subprocess.TimeoutExpired:
                code = 124
            length = output.tell(); output.seek(max(0, length - 3000))
            tail = output.read().decode("utf-8", errors="replace")
        rows.append({"check": name, "status": "pass" if code == 0 else "fail", "exit_code": code, "output_tail": tail})
    status = "fail" if any(r["status"] == "fail" for r in rows) else "incomplete" if any(r["status"] != "pass" for r in rows) else "pass"
    return {"version": 1, "status": status, "checks": rows, "native_clients_verified": False,
            "scope": "Bundled tools and tests on this host; not consumers, every platform, or native agent activation"}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repository", type=Path); p.add_argument("--tests", action="store_true")
    a = p.parse_args()
    try:
        result = check(a.repository, a.tests)
        print(dumps(result), end="")
        sys.exit({"pass": 0, "fail": 1, "incomplete": 2}[result["status"]])
    except (ValueError, OSError) as exc:
        p.error(str(exc))
