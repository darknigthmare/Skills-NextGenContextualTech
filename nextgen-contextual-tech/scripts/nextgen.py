"""One entry point for the bundled NextGen tools. No shell command evaluation."""
import argparse
from pathlib import Path
import subprocess
import sys

COMMANDS = {
    "report": "report.py", "discover": "discover_projects.py", "diff": "compare_audits.py",
    "assets": "audit_assets.py", "lod": "lod_tools.py", "runtime": "runtime_diagnostics.py",
    "capture": "capture_runtime.py", "evaluate": "evaluate_runtime.py", "matrix": "evaluate_matrix.py",
    "quality": "evaluate_quality.py", "sequence": "evaluate_sequence.py",
    "doctor": "doctor.py", "export": "export_report.py", "acceptance": "acceptance.py",
    "evidence": "evidence_bundle.py", "workflow": "run_workflow.py", "sources": "registry_health.py",
    "coordinate": "coordinate_skills.py", "package": "package_skill.py",
    "release-check": "release_check.py", "rollout": "rollout_report.py",
}


def command_argv(command, args=()):
    if command not in COMMANDS:
        raise ValueError("Unknown bundled command")
    script = Path(__file__).resolve().parent / COMMANDS[command]
    if script.is_symlink() or not script.is_file():
        raise ValueError("Bundled command is unavailable")
    return [sys.executable, "-B", str(script), *args]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, epilog="Append COMMAND --help for its own arguments. Tools that write require explicit output paths or apply flags.")
    p.add_argument("command", choices=sorted(COMMANDS))
    p.add_argument("arguments", nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    try:
        return subprocess.run(command_argv(a.command, a.arguments), check=False).returncode
    except (ValueError, OSError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
