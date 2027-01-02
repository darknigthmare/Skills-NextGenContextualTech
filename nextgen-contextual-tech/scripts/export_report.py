"""Redacted, inert HTML/Markdown/JSON/SARIF exports of a static project audit."""
import argparse
import copy
import html
from pathlib import Path
import re
from urllib.parse import quote
from toolkit_io import dumps, read_json, write_new

SECRET_KEY = re.compile(r"(?:^|_)(?:password|passwd|secret|token|credential|api_key|authorization|cookie|set_cookie|environment|env|snippet|excerpt|source_text)(?:$|_)", re.I)
ABS_PATH = re.compile(r"(?:[A-Za-z]:[\\/]|/(?:home|Users|workspace|tmp|private|var|mnt)/)[^\s\"'<>]*")


def redact(data, roots=()):
    """Omit raw excerpts and common sensitive fields; this is not a DLP guarantee."""
    roots = {str(r).rstrip("/\\") for r in roots if str(r).rstrip("/\\")}
    def normalized_key(key):
        return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key).replace("-", "_").lower()
    def find_roots(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if normalized_key(key) in {"project", "root", "project_root", "scope"} and isinstance(child, str):
                    if child.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", child):
                        if child.rstrip("/\\"):
                            roots.add(child.rstrip("/\\"))
                find_roots(child)
        elif isinstance(value, list):
            for child in value:
                find_roots(child)
    find_roots(data)
    roots = sorted(roots, key=len, reverse=True)
    def walk(value):
        if isinstance(value, dict):
            return {k: "[redacted]" if SECRET_KEY.search(normalized_key(k)) else walk(v) for k, v in value.items()}
        if isinstance(value, list):
            return [walk(v) for v in value]
        if isinstance(value, str):
            for root in roots:
                # Boundaries prevent /a/project from changing /a/project-other.
                value = re.sub(re.escape(root) + r"(?=$|[/\\\s:#])", "<PROJECT>", value)
            return ABS_PATH.sub("<LOCAL_PATH>", value)
        return value
    result = walk(copy.deepcopy(data))
    if isinstance(result, dict):
        result["export_policy"] = {"redacted": True, "raw_excerpts": False,
                                  "manual_privacy_review_required": True}
    return result


def safe_uri(value):
    if not isinstance(value, str) or not value or value.startswith(("/", "\\", "<")) or ":" in value or "\\" in value:
        return None
    if any(part in ("", ".", "..") for part in value.split("/")):
        return None
    return quote(value, safe="/-._~")


def sarif(report):
    rows = report.get("candidates")
    if not isinstance(rows, list) or len(rows) > 5000:
        raise ValueError("Expected a bounded audit candidate list")
    rules, results = {}, []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid audit candidate")
        key = row.get("id", row.get("technology"))
        if (not isinstance(key, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key) or len(key) > 128
                or not isinstance(row.get("status"), str) or not row["status"].strip()
                or not isinstance(row.get("evidence"), list)):
            raise ValueError("Expected full audit candidates with id/technology, status and evidence list")
        rules[key] = {"id": key, "shortDescription": {"text": "Static NextGen lead: " + key}}
        status = str(row.get("status", "unknown"))
        result = {"ruleId": key, "level": "note", "message": {"text": f"{status}: static evidence only; runtime verification required."},
                  "properties": {"runtimeVerified": False}}
        locations = []
        for evidence in row["evidence"][:50]:
            file, line = None, 1
            if isinstance(evidence, dict):
                file, line = evidence.get("file", evidence.get("path")), evidence.get("line", 1)
            elif isinstance(evidence, str):
                match = re.match(r"^(.+?):([0-9]+)(?::.*)?$", evidence)
                if match:
                    file, line = match.group(1), int(match.group(2))
            else:
                raise ValueError("Invalid static evidence record")
            uri = safe_uri(file)
            if uri and type(line) is int and line > 0:
                locations.append({"physicalLocation": {"artifactLocation": {"uri": uri}, "region": {"startLine": line}}})
        if locations:
            result["locations"] = locations
        results.append(result)
    return {"$schema": "https://json.schemastore.org/sarif-2.1.0.json", "version": "2.1.0",
            "runs": [{"tool": {"driver": {"name": "NextGen static audit", "rules": list(rules.values())}}, "results": results}]}


def render(report, format="html", roots=()):
    if not isinstance(report, dict):
        raise ValueError("Expected an audit object")
    project = report.get("project")
    if isinstance(project, str) and (project.startswith("/") or re.match(r"^[A-Za-z]:", project)):
        roots = (*roots, project)
    report = redact(report, roots)
    if format == "sarif":
        return dumps(sarif(report))
    text = dumps(report)
    if format == "json":
        return text
    if format == "markdown":
        # HTML-escaped fenced JSON also remains inert in permissive Markdown renderers.
        fence = "`" * max(3, max((len(x) for x in re.findall(r"`+", text)), default=0) + 1)
        return "# NextGen audit\n\nStatic leads; no runtime certification. Review privacy before sharing.\n\n" + fence + "json\n" + html.escape(text, quote=False) + fence + "\n"
    if format != "html":
        raise ValueError("Unknown export format")
    return ("<!doctype html><html lang=\"en\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'\">"
            "<title>NextGen audit</title><style>body{font:16px system-ui;margin:2rem auto;max-width:90ch;padding:0 1rem;background:#111827;color:#e5e7eb}pre{white-space:pre-wrap;overflow-wrap:anywhere;padding:1.5rem;background:#1f2937;border-radius:12px}h1{color:#93c5fd}</style>"
            "<h1>NextGen audit</h1><p>Static leads; no runtime certification. Review privacy before sharing.</p><pre>" + html.escape(text) + "</pre></html>\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("report", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--format", choices=("html", "markdown", "json", "sarif"), default="html")
    p.add_argument("--redact-root", action="append", default=[])
    a = p.parse_args()
    try:
        write_new(a.output, render(read_json(a.report), a.format, a.redact_root))
        print(dumps({"output": str(a.output), "format": a.format, "manual_privacy_review_required": True}), end="")
    except (OSError, ValueError, TypeError) as exc:
        p.error(str(exc))
