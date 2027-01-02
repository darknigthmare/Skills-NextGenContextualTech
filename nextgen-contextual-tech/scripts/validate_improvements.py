"""Validate the release's 50-item source/test traceability ledger."""
import argparse
import ast
from pathlib import Path
import sys
from toolkit_io import dumps, read_bytes, read_json, relative_path


def validate(repo, ledger):
    errors = []
    if not isinstance(ledger, dict) or type(ledger.get("version")) is not int or ledger["version"] != 1 or not isinstance(ledger.get("improvements"), list):
        return ["Expected improvement ledger version 1"]
    rows = ledger["improvements"]
    ids = [r.get("id") for r in rows if isinstance(r, dict)]
    if ids != list(range(1, 51)) or any(type(i) is not int for i in ids):
        errors.append("Ledger must contain ordered unique IDs 1..50")
    for row in rows:
        if not isinstance(row, dict):
            errors.append("Invalid ledger row"); continue
        key = str(row.get("id"))
        if row.get("status") != "implemented" or not isinstance(row.get("title"), str) or not row["title"].strip():
            errors.append(key + ": implementation status/title missing")
        for field in ("sources", "tests"):
            paths = row.get(field)
            if not isinstance(paths, list) or not paths:
                errors.append(key + ": missing " + field); continue
            for entry in paths:
                try:
                    name, _, symbol = entry.partition("#")
                    path = relative_path(repo, name)
                    data = read_bytes(path, 2 * 1024 * 1024).decode("utf-8")
                    if field == "tests" and (not name.startswith("tests/") or not symbol):
                        raise ValueError("Tests must name a test symbol or case")
                    if symbol and path.suffix == ".py":
                        if symbol not in {n.name for n in ast.walk(ast.parse(data)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}:
                            raise ValueError("Missing Python symbol: " + symbol)
                    elif symbol and symbol not in data:
                        raise ValueError("Missing test case or source symbol: " + symbol)
                except (OSError, ValueError, SyntaxError, UnicodeError, AttributeError) as exc:
                    errors.append(key + ": " + str(exc))
    return errors


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repository", type=Path)
    p.add_argument("--ledger", type=Path)
    a = p.parse_args()
    try:
        ledger = a.ledger or Path(__file__).resolve().parents[1]/"assets/improvements-50.json"
        errors = validate(a.repository, read_json(ledger))
        print(dumps({"status": "fail" if errors else "pass", "errors": errors,
                     "meaning": "Traceability exists; run the named tests to verify behavior"}), end="")
        sys.exit(bool(errors))
    except (ValueError, OSError) as exc:
        p.error(str(exc))
