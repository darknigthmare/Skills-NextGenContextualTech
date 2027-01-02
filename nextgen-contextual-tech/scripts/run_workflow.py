"""Run bundled read-only audits into a fresh output directory. Never run project code."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
from toolkit_io import dumps, safe_path, write_new, read_json
from evidence_bundle import build

SCRIPTS = Path(__file__).resolve().parent
STEPS = {"context": "detect_project.py", "report": "report.py", "assets": "audit_assets.py"}


def plan(project, steps):
    root = safe_path(project)
    if not root.is_dir():
        raise ValueError("Expected a project directory")
    if not steps or len(steps) != len(set(steps)) or any(s not in STEPS for s in steps):
        raise ValueError("Choose unique bundled read-only steps")
    return [{"id": step, "argv": [sys.executable, "-B", str(SCRIPTS/STEPS[step]), str(root)],
             "reads": str(root), "executes_project_code": False} for step in steps]


def run(project, output, steps, revision="unknown", timeout=90):
    if type(timeout) is not int or not 1 <= timeout <= 120:
        raise ValueError("Timeout must be 1..120 seconds per step")
    commands = plan(project, steps)
    output = safe_path(output)
    if output.exists():
        raise ValueError("Output must be a new directory")
    if output.is_relative_to(safe_path(project)) or safe_path(project).is_relative_to(output):
        raise ValueError("Output must be outside and must not contain the project being audited")
    # Perform scans before creating the destination, so it cannot contaminate the scan.
    with tempfile.TemporaryDirectory(prefix="nextgen-audit-") as temp:
        temp = Path(temp)
        results, recorded, files = [], [], []
        for item in commands:
            name = item["id"]
            with (temp/(name + ".json")).open("wb") as out, (temp/(name + ".stderr.txt")).open("wb") as err:
                try:
                    result = subprocess.run(item["argv"], stdout=out, stderr=err, timeout=timeout, check=False)
                    code, reason = result.returncode, "completed"
                except subprocess.TimeoutExpired:
                    code, reason = 124, "timeout"
            for suffix in (".json", ".stderr.txt"):
                if (temp/(name + suffix)).stat().st_size > 16 * 1024 * 1024:
                    raise ValueError("Bundled audit exceeded output budget")
                files.append(name + suffix)
            valid_json = False
            if code == 0:
                try:
                    read_json(temp/(name + ".json"), 16 * 1024 * 1024)
                    valid_json = True
                except ValueError:
                    reason = "invalid bundled JSON output"
            results.append({"id": name, "exit_code": code, "json_valid": valid_json, "reason": reason})
            # Use portable command records in evidence; no absolute project paths or env.
            recorded.append({"argv": ["python", "-B", "scripts/" + STEPS[name], "PROJECT_ROOT"], "exit_code": code})
        summary = {"version": 1, "status": "completed" if all(r["exit_code"] == 0 and r["json_valid"] for r in results) else "incomplete",
                   "revision": revision, "revision_verified": False, "steps": results, "runtime_verified": False}
        write_new(temp/"workflow.json", dumps(summary)); files.append("workflow.json")
        manifest = build(temp, files, revision, recorded)
        output.mkdir(parents=True, exist_ok=False)
        for name in files:
            write_new(output/name, (temp/name).read_bytes())
        write_new(output/"evidence.json", dumps(manifest))
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path); p.add_argument("--output", type=Path)
    p.add_argument("--step", choices=sorted(STEPS), action="append")
    p.add_argument("--revision", default="unknown"); p.add_argument("--timeout", type=int, default=90)
    a = p.parse_args()
    try:
        steps = a.step or ["context", "report"]
        result = run(a.project, a.output, steps, a.revision, a.timeout) if a.output else {"plan": plan(a.project, steps), "executed": False}
        print(dumps(result), end="")
        sys.exit(result.get("status") == "incomplete")
    except (OSError, ValueError, TypeError) as exc:
        p.error(str(exc))
