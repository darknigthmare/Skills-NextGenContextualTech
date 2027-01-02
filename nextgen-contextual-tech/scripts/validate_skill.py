"""Local structural checks for this skill's deliberately simple frontmatter."""
import re
import sys
from pathlib import Path
from toolkit_io import read_bytes, safe_path

def validate(root):
    root = Path(root)
    errors = []
    try:
        root = safe_path(root)
        text = read_bytes(root / "SKILL.md", 256 * 1024).decode("utf-8")
    except (OSError, ValueError, UnicodeError) as exc:
        return [str(exc)]
    parts = text.split("---", 2)
    if len(parts) != 3 or parts[0].strip():
        return ["Missing frontmatter"]
    name = re.search(r"^name: (.+)$", parts[1], re.M)
    desc = re.search(r"^description: (.+)$", parts[1], re.M)
    keys = re.findall(r"^([a-z][a-z-]*):", parts[1], re.M)
    if len(keys) != len(set(keys)):
        errors.append("Duplicate frontmatter key")
    if not name or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name[1]) or len(name[1]) > 64 or name[1] != root.name:
        errors.append("Invalid skill name")
    if not desc or not 1 <= len(desc[1].strip()) <= 1024:
        errors.append("Invalid description")
    for ref in re.findall(r"(?:references|scripts|assets)/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_.-]+", parts[2]):
        ref=ref.rstrip(".")
        try:
            if not safe_path(root / ref).is_file():
                errors.append("Missing resource: " + ref)
        except ValueError:
            errors.append("Symlink resource: " + ref)
    paths = sorted(root.rglob("*.md"))
    if len(paths) > 1024:
        return errors + ["Too many Markdown resources"]
    for path in paths:
        try:
            body = read_bytes(path, 512 * 1024).decode("utf-8")
            for link in re.findall(r"\]\(([^\s)]+)\)", body):
                if link.startswith(("https://", "http://", "#", "mailto:")):
                    continue
                target = link.split("#", 1)[0]
                lexical = path.parent/target
                if not target or "\\" in target or ":" in target or Path(target).is_absolute():
                    errors.append("Unsupported local link: " + link); continue
                checked = safe_path(lexical)
                if not checked.is_relative_to(root) or not checked.is_file():
                    errors.append("Missing or escaping local link: " + path.name + " -> " + target)
        except (OSError, ValueError, UnicodeError) as exc:
            errors.append(path.name + ": " + str(exc))
    ui = root/"agents/openai.yaml"
    if ui.exists() or ui.is_symlink():
        try:
            import json
            data = read_bytes(ui, 16384).decode("utf-8")
            fields = {}
            for key in ("display_name", "short_description", "default_prompt"):
                matches = re.findall(r"^  " + key + r": (.+)$", data, re.M)
                if len(matches) != 1:
                    raise ValueError("Missing or duplicate UI field: " + key)
                fields[key] = json.loads(matches[0])
                if not isinstance(fields[key], str):
                    raise ValueError("UI fields must be quoted strings")
            if not 25 <= len(fields["short_description"]) <= 64:
                raise ValueError("UI short description must contain 25..64 characters")
            if name and "$" + name[1] not in fields["default_prompt"]:
                raise ValueError("Default prompt must mention the skill")
        except (OSError, ValueError, UnicodeError) as exc:
            errors.append("UI metadata: " + str(exc))
    return errors

if __name__ == "__main__":
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    errors = validate(root)
    print("\n".join(errors) if errors else "Local structural checks passed")
    sys.exit(bool(errors))
