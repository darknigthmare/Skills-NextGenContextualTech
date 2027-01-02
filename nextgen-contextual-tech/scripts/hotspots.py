"""Locate known per-frame and per-object costs in source code. Static leads, never measurements."""
import argparse
import json
import os
from pathlib import Path
import re

from audit_technologies import LOCK_FILES, SKIP

EXT = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".cs", ".gd"}
CROWD = 32  # a literal loop below this size is ordinary scene setup
LIGHT_CROWD = 4  # each shadow light renders the scene again
# id: cost, first correction, check
RULES = {
    "object-per-draw": (
        "Each repeated object is a separate draw call and scene node",
        "Use instancing or batching for identical geometry, keeping the same count and transforms",
        "Compare draw calls and visible instance count in the same view"),
    "shadow-light-loop": (
        "Each shadow light renders the scene again, six times for a point light",
        "Keep every light source visible, limit real shadow casters to the nearest few, bake or fake the others",
        "Compare GPU time and captures with every light still visible"),
    "light-loop": (
        "In a forward renderer, each lit pixel evaluates every real-time light, including distant ones",
        "Keep every source visible, use real lights only near the camera and bake or fake the others",
        "Compare GPU time and captures with every source still visible"),
    "resource-per-object": (
        "Geometry and material are rebuilt for each object, multiplying memory and state changes",
        "Create them once before the loop and share them",
        "Compare geometry, program and memory counters"),
    "pixel-ratio-uncapped": (
        "Shaded pixels grow with the square of the device pixel ratio",
        "Cap the ratio per quality tier and expose the setting",
        "Compare GPU time and sharpness on the densest target screen"),
    "lookup-per-frame": (
        "Searching or loading inside the frame callback repeats work",
        "Resolve the reference once at startup and reuse it",
        "Compare CPU frame time, then test reload and destroyed objects"),
    "allocation-per-frame": (
        "Objects created every frame trigger garbage collection pauses",
        "Reuse objects created outside the callback",
        "Compare p99 frame time and heap growth over one minute"),
    "frame-dependent-motion": (
        "A constant step per frame changes game speed with the refresh rate",
        "Multiply the original speed by elapsed time, clamped after a pause",
        "Compare the distance travelled at 30, 60 and 120 Hz"),
}
NEWLINES = re.compile(r"[^\n]")
NOISE = re.compile(r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`""", re.S)
MESH = re.compile(r"\bnew\s+(?:THREE\.)?(?:Mesh|SkinnedMesh|Sprite)\s*\(")
RESOURCE = re.compile(r"\bnew\s+(?:THREE\.)?\w+(?:Geometry|Material)\s*\(")
ALLOCATION = re.compile(r"\bnew\s+(?:THREE\.)?(?:Vector[234]|Matrix[34]|Quaternion|Euler|Color|Box3|Sphere|Ray|Raycaster|\w+Geometry|\w+Material)\s*\(")
SHADOW = re.compile(r"\.castShadow\s*=\s*true")
LIGHT = re.compile(r"\bnew\s+(?:THREE\.)?(?:Point|Spot|Directional)Light\s*\(")
SHADOWS_ON = re.compile(r"\.shadowMap\.enabled\s*=\s*true|<Canvas\b[^>]*\sshadows\b")
RATIO = re.compile(r"\.setPixelRatio\(\s*(?:window\.)?devicePixelRatio\s*\)")
STEP = re.compile(r"\.(?:position|rotation)\.[xyz]\s*[+-]=\s*\d*\.?\d+\s*(?=[;,}\n])")
UNITY = re.compile(r"\b(?:GetComponent\w*\s*[<(]|(?:GameObject\.)?Find(?:WithTag|ObjectOfType|ObjectsOfType|FirstObjectByType)?\s*[<(]|Resources\.Load)")
GODOT = re.compile(r"(?<![\w.])(?:load|find_child|get_nodes_in_group)\s*\(|\.(?:find_child|get_nodes_in_group)\s*\(")


class Code(str):
    """Source with every bracket pair resolved in a single pass."""
    def __new__(cls, text):
        self = super().__new__(cls, text)
        self.ends, stacks = {}, {")": [], "}": []}
        for m in re.finditer(r"[(){}]", text):
            c = m[0]
            if c in "({":
                stacks[")" if c == "(" else "}"].append(m.start())
            elif stacks[c]:
                self.ends[stacks[c].pop()] = m.end()
        return self


def closing(code, start):
    """Index after the matching bracket. An unbalanced one yields an empty span, not the rest of the file."""
    return code.ends.get(start, start + 1)


def block(code, i):
    """Span of the braces or the single statement at i."""
    while i < len(code) and code[i].isspace():
        i += 1
    if code[i:i+1] == "{":
        return i, closing(code, i)
    end = re.compile(r"[;\n]").search(code, i)
    return i, end.end() if end else len(code)


def loops(code):
    """Yield (span, literal repetition count or None)."""
    for m in re.finditer(r"\b(?:for|while)\s*(?:await\s*)?\(", code):
        end = closing(code, m.end()-1)
        size = re.search(r"<=?\s*(\d[\d_]*)\s*;", code[m.end():end])
        yield block(code, end), int(size[1].replace("_", "")) if size else None
    for m in re.finditer(r"\.forEach\s*\(", code):
        yield (m.end(), closing(code, m.end()-1)), None


def callback(code, name):
    """Body of a named JavaScript function."""
    m = re.search(r"\bfunction\s+"+re.escape(name)+r"\s*\(", code)
    if m:
        return block(code, closing(code, m.end()-1))
    m = re.search(r"\b"+re.escape(name)+r"\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>", code)
    return block(code, m.end()) if m else None


def frames(code, ext):
    """Spans executed at each rendered frame."""
    if ext == ".cs":
        for m in re.finditer(r"\bvoid\s+(?:Update|LateUpdate|FixedUpdate)\s*\(\s*\)", code):
            yield block(code, m.end())
    elif ext == ".gd":
        for m in re.finditer(r"^func\s+_(?:physics_)?process\b[^\n]*\n((?:[ \t]+[^\n]*\n?|\n)*)", code, re.M):
            yield m.span(1)
    else:
        for m in re.finditer(r"\b(?:requestAnimationFrame|setAnimationLoop|useFrame)\s*\(", code):
            end = closing(code, m.end()-1)
            name = re.fullmatch(r"\s*([\w$]+)\s*", code[m.end():end-1])
            span = callback(code, name[1]) if name else (m.end(), end)
            if span:
                yield span


def scan(source, ext):
    """Return {rule: set of line numbers} for one file, plus SHADOWS_ON when the file enables shadows."""
    noise = re.compile(r"#[^\n]*|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'") if ext == ".gd" else NOISE
    code = Code(noise.sub(lambda m: NEWLINES.sub(" ", m[0]), source))
    found = {}

    def add(rule, pattern, span=(0, None)):
        for m in pattern.finditer(code, span[0], len(code) if span[1] is None else span[1]):
            found.setdefault(rule, set()).add(code.count("\n", 0, m.start()) + 1)

    for span in frames(code, ext):
        if ext in {".cs", ".gd"}:
            add("lookup-per-frame", UNITY if ext == ".cs" else GODOT, span)
        else:
            add("allocation-per-frame", ALLOCATION, span)
            add("frame-dependent-motion", STEP, span)
    if ext not in {".cs", ".gd"}:
        add("pixel-ratio-uncapped", RATIO)
        for span, size in loops(code):
            if size is None or size >= CROWD:
                if MESH.search(code, *span):
                    add("object-per-draw", MESH, span)
                    add("resource-per-object", RESOURCE, span)
            if (size is None or size >= LIGHT_CROWD) and LIGHT.search(code, *span):
                add("light-loop", LIGHT, span)
                add("shadow-light-loop", SHADOW, span)
        add(SHADOWS_ON, SHADOWS_ON)
    return found


def find(root, *, max_files=5000, max_file_bytes=1_000_000, max_evidence=5):
    root = Path(root)
    if not root.is_dir() or min(max_files, max_file_bytes, max_evidence) < 1:
        raise ValueError("Expected a project directory and positive limits")
    hits = {rule: [] for rule in RULES}
    scanned = skipped = 0
    limited = shadows = False

    def unreadable(_):
        nonlocal skipped
        skipped += 1

    for folder, dirs, names in os.walk(root, followlinks=False, onerror=unreadable):
        dirs[:] = [] if limited else [
            d for d in sorted(dirs) if d not in SKIP and not d.startswith(".")
            and not (Path(folder)/d).is_symlink() and not (Path(folder)/d/"SKILL.md").is_file()]
        for name in sorted(names):
            path = Path(folder)/name
            if path.suffix.lower() not in EXT or ".min." in name or name.lower() in LOCK_FILES or path.is_symlink():
                continue
            if scanned + skipped >= max_files:
                limited = True
                break
            try:
                if path.stat().st_size > max_file_bytes:
                    skipped += 1
                    continue
                source = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError):
                skipped += 1
                continue
            scanned += 1
            found = scan(source, path.suffix.lower())
            shadows |= bool(found.pop(SHADOWS_ON, None))
            for rule, lines in found.items():
                hits[rule] += [f"{path.relative_to(root).as_posix()}:{n}" for n in sorted(lines)]
    if not shadows:
        hits["shadow-light-loop"] = []  # castShadow costs nothing while the renderer draws no shadow
    return {"hotspots": [
        {"id": rule, "status": "static_lead", "evidence": hits[rule][:max_evidence], "matches": len(hits[rule]),
         "cost": cost, "first_fix": fix, "check": check}
        for rule, (cost, fix, check) in RULES.items() if hits[rule]],
        "scanned_files": scanned, "incomplete": bool(limited or skipped), "runtime_verified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(find(args.root), indent=2))
    except ValueError as exc:
        parser.error(str(exc))
