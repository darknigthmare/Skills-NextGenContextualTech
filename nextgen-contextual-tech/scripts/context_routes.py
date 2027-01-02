"""Bounded evidence-based profile hints and optional collaborator discovery."""
import hashlib
import os
from pathlib import Path
import re
import stat
import unicodedata

from audit_technologies import SKIP
from detect_project import detect

# Independent cues. The first is a high-specificity declaration or API.
CUES = {
    "open-world": ("open world|monde ouvert|world partition|worldpartition", "streaming|terrain", "biomes?|world cells?|chunks?"),
    "fps-tps": ("first person shooter|third person shooter|jeu de tir|fps tps|fps controller|firstpersoncontroller|fps vr|fps de|jeu fps|fps cooperatif|version fps|fps tactique|fps solo|fps multijoueur|tps de", "first person|premiere personne|third person|troisieme personne|vue subjective", "shooter|aim down sights|hitscan|recoil|visee|cockpit"),
    "fighting-2d": ("2d (?:browser |web |local |pixel art )?(?:fighting|fighter)|fighting 2d|combat 2d", "hitboxes?|hurtboxes?|frame data", "combos?|rounds?|rollback"),
    "horde-survival": ("survie en horde|horde survival|survivors like|bullet heaven", "hordes?|swarm|essaims?", "zombies?|waves?|vagues?|survie|survival"),
    "racing": ("racing game|jeu de course|kart racing|course automobile", "laps?|lap time|race track|racetrack|circuits?", "racing|courses?|vehicles?|vehicules?|bolides?|racecar"),
    "vr-xr": ("web ?xr|open ?xr|fps vr|xr session|xrsession|virtual reality|realite virtuelle|vr headset", "vr|xr", "headset|stereo|casque|controllers?|manettes?"),
    "city-builder-rts": ("city builder|city building|real time strategy|strategie en temps reel|rts game", "rts|colony|colonie|settlement", "economy|economie|construction|production|buildings?|batiments?"),
    "geospatial": ("open ?street ?map|earth centralisations?|geospatial|geographique|map ?libre|geodetic|cesium|ecef|wgs84", "gps|osm|latitude", "longitude|map tiles?|cartographie|geolocalisation"),
    "web": ("web ?gl2?|web ?gpu|html5|html ?canvas ?element|request ?animation ?frame|jouer dans le navigateur|web hors ligne|jeu web|web game|web app|navigator gpu", "browser|navigateur", "javascript|typescript|canvas"),
    "general-app": ("application web|web application|desktop application|application mobile|productivity app|gestion de depenses|expense tracker|outil de gestion", "dashboard|tableau de bord", "forms?|formulaire|tables?|data grid"),
    "multiplayer": ("multiplayer|multijoueur|mode cooperatif|cooperatif et solo|netcode|networkreconciliation|replicatedusing", "authoritative|serveur autoritaire|game server|serveur de jeu|server tick", "(?:[2-9]|[1-9][0-9]+) (?:players|joueurs)|online players|joueurs en ligne|matchmaking|replication"),
    "temporal-gameplay": ("time travel|voyage temporel|voyage dans le temps|temporal gameplay|time shift|time rewind|superposer plusieurs epoques", "past|passe|rewind|rembobinage", "future|futur|timelines?|chronologie"),
    "mobile": ("android|iphone|ipad|ios|react native|jeu mobile|mobile game|(?:navigateurs?|browsers?|mobiles?|desktop|pc) (?:et|and|or|ou) (?:phones?|smartphones?|telephones?|tablets?|tablettes?|mobiles?)|(?:mobiles?|phones?|smartphones?|telephones?) (?:et|and|or|ou) (?:navigateurs?|browsers?|tablets?|tablettes?|desktop|pc)|(?:phones?|smartphones?|telephones?) (?:d )?(?:entree|bas|milieu) de gamme|low end (?:phones?|mobiles?|smartphones?)", "mobile|smartphones?|phones?", "touch|tactile|battery|batterie"),
    "2d-world": ("metroidvania|side scroller|platformer|plateforme 2d|2d world|monde 2d|tilemaplayer|jeu (?:video )?(?:en )?2d|2d (?:[a-z]+ ){0,2}game", "2d|tilemap|tile map|pixel art", "sprites?|platforms?|plateformes?|tilesets?|tuiles?"),
}
COMPILED = {k:[re.compile(r"\b(?:"+expr+r")\b",re.I) for expr in v] for k,v in CUES.items()}
FORMATS = {".glb", ".gltf", ".fbx", ".obj", ".png", ".ktx2", ".webp", ".blend", ".aseprite"}
READ = {".js",".jsx",".tsx",".ts",".mjs",".cs",".gd",".godot",".uproject",".cpp",".rs",".lua",".tscn",".html"}
ROLES = [
    ("gamefactory-3a", ("gamefactory-3a","gamefactory"), "plan production and acceptance milestones"),
    ("level-design-master", ("level-design-master","leveldesignmaster"), "own scale, placement and playable routes"),
    ("quest-storymakers", ("quest-storymakers","quest-story-makers","quest-and-story-makers"), "check objectives, pacing and progression"),
    ("fidelity-followers", ("fidelity-followers","fidelityfollowers"), "own authorized reference fidelity and review"),
    ("agent-sprite-forge", ("agent-sprite-forge","sprite-forge"), "prepare sprite sheets and animation checks"),
    ("img2threejs", ("img2threejs",), "prepare authorized 3D assets and measure rendering"),
    ("earth-centralisations", ("earth-centralisations","earth-centralisation"), "reuse coordinate and tile infrastructure"),
]
SPATIAL_3D = {"open-world", "fps-tps", "racing", "vr-xr", "geospatial"}
ENGINES_3D = {"Unreal", "three", "@babylonjs/core", "@react-three/fiber", "playcanvas", "cesium"}
GAME = set(CUES)-{"web","mobile","general-app","geospatial"}

# These are renderer/design scope decisions, never inferred device capabilities.
# An explicit Canvas-only contract is required before considering these groups.
CANVAS_PIPELINE_EXCLUSIONS = {
    "webgpu-backend", "texture-compression", "shader-variant-reduction", "parallel-shader-compilation",
    "async-gpu-readback", "framebuffer-discard", "tile-local-subpasses", "shader-specialization",
    "half-precision-shading", "gpu-memory-budgeting", "shadow-atlas",
}
CANVAS_GEOMETRY_EXCLUSIONS = {
    "mesh-compression", "instanced-rendering", "vertex-remapping", "vertex-cache-reordering",
    "overdraw-reordering", "vertex-fetch-reordering", "vertex-quantization", "degenerate-triangle-filtering",
    "material-variants", "material-sheen", "backface-culling",
}
PRESERVED_LIGHTING_EXCLUSIONS = {"radiance-cascades", "selective-bloom", "sprite-normal-lighting", "polygon-shadow-2d"}
THREE_D_FORMATS = {".glb", ".gltf", ".fbx", ".obj", ".blend"}
THREE_D_DEPENDENCIES = {"three", "@react-three/fiber", "@babylonjs/core", "cesium"}
API_TERMS = {"webgl": re.compile(r"\bweb ?gl2?\b"), "webgpu": re.compile(r"\bweb ?gpu\b")}
GPU_CALL = re.compile(r"getContext\s*\(\s*['\"](?:webgl2?|experimental-webgl|webgpu)['\"]|\b(?:WebGLRenderer|WebGPURenderer)\s*\(|navigator\s*\.\s*gpu\s*\.\s*requestAdapter\s*\(", re.I)
CANVAS_LOCK = re.compile(r"\b(?:(?:keep|retain|preserve|conserver|garder|maintenir) (?:the |le |rendu )?canvas ?2d|(?:stick|continue) (?:to|with|using) canvas ?2d|canvas ?2d (?:only|is the only renderer|must remain the renderer)|(?:renderer|rendering backend) (?:must remain|remains) canvas ?2d)\b")
FIXED_RESOLUTION = re.compile(r"\b(?:(?:retain|keep|preserve|conserver|garder|maintenir) .{0,100}?\b\d{2,5}\s*x\s*\d{2,5} (?:logical )?resolution|fixed (?:logical |internal )?resolution|resolution (?:logique )?fixe)\b")
PRESERVE_ART = re.compile(r"\b(?:(?:retain|keep|preserve|conserver|garder|maintenir) .{0,80}?\bpixel art exactly|(?:retain|keep|preserve) .{0,100}?\boriginal colo[u]?rs?|pixel art (?:must remain|remains) (?:unchanged|exact))\b")
PRESERVE_FRAMES = re.compile(r"\b(?:retain|keep|preserve) (?:every|all) animation frames?\b")
NO_ONLINE = re.compile(r"\b(?:no online (?:mode|multiplayer)|no networked multiplayer|offline only|pas de mode en ligne|sans mode en ligne)\b")


def normalize(data):
    data = re.sub(r"(?<=[a-z])(?=[A-Z])"," ",data)
    return re.sub(r"[^a-z0-9]+"," ", unicodedata.normalize("NFKD", data.lower()).encode("ascii","ignore").decode())


def _clauses(line):
    # Keep API member access intact; split prose sentences and explicit contrasts.
    return [normalize(part) for part in re.split(r"(?:[.!?;](?:\s+|$)|\b(?:but|however|mais|toutefois)\b)", line, flags=re.I) if part.strip()]


def _negative(before, after):
    before = re.sub(r"\bnot (?:only|just|limited to)\b", "", before)
    return bool(re.search(r"\b(?:no|not|never|without|avoid|exclude|excluded|sans|aucun[e]?|pas|interdit[e]?)\b", before) or
                re.match(r"\s*(?:(?:support|backend|renderer|api|mode)\s+)?(?:(?:is|are|will be|est|sera)\s+)?(?:not|unavailable|unsupported|disabled|excluded|prohibited|interdit[e]?)\b", after))


def _match(pattern, clauses, negated=False):
    for clause in clauses:
        for match in pattern.finditer(clause):
            if _negative(clause[:match.start()], clause[match.end():]) == negated:
                return match.group()
    return None


def _canvas_decisions(declarations, mixed, complete):
    """Return conservative policy proposals with bounded source provenance."""
    fixed = declarations.get("canvas_renderer")
    denied = [declarations[key] for key in ("no_webgl", "no_webgpu") if key in declarations]
    if not fixed and not denied:
        return [], {}
    contract = bool(fixed and len(denied) == 2)
    proof = ([fixed] if fixed else []) + denied
    reason = ("Positive 3D or alternative-renderer leads conflict with applying one Canvas-only policy across this root" if mixed else
              "The context scan is incomplete; unscanned mixed pipelines must remain unknown" if not complete else
              "Explicit Canvas 2D renderer contract with WebGL and WebGPU excluded" if contract else
              "Automatic exclusions require both a fixed Canvas 2D renderer and explicit WebGL/WebGPU restrictions")
    constraints = [{"id": "canvas-2d-renderer", "status": "applicable" if contract and not mixed and complete else "review_required",
                    "evidence": proof, "conflicting_evidence": mixed[:8],
                    "reason": reason,
                    "scope_complete": complete, "runtime_verified": False}]
    if not contract or mixed or not complete:
        return constraints, {}
    proposals = {}
    def exclude(keys, reason, evidence):
        source = "; ".join(dict.fromkeys(row["location"] for row in evidence))
        for key in sorted(keys):
            proposals[key] = {"reason": reason, "source": source}
    exclude(CANVAS_PIPELINE_EXCLUSIONS,
            "The declared release keeps Canvas 2D and does not permit a WebGL/WebGPU renderer or shader pipeline; review a renderer-scope change separately.", proof)
    exclude(CANVAS_GEOMETRY_EXCLUSIONS,
            "The declared Canvas 2D release has no positive mixed/3D lead in the bounded context scan; mesh and material pipeline work is outside this inferred scope.", proof)
    for field, identifier, keys, reason in (
            ("fixed_resolution", "fixed-logical-resolution", {"dynamic-resolution"},
             "The declared logical resolution is fixed; varying that resolution conflicts with the presentation contract."),
            ("preserved_art", "preserved-pixel-art", PRESERVED_LIGHTING_EXCLUSIONS,
             "The declared pixel-art/color identity must remain exact; adding light transport, bloom or new surface/shadow response changes that presentation."),
            ("no_online", "no-online-mode", {"rollback"},
             "The declared game has no planned online mode; network-latency rollback is outside that scope, while deterministic replay remains available.")):
        if field in declarations:
            evidence = [declarations[field]]
            constraints.append({"id": identifier, "status": "applicable", "evidence": evidence,
                                "conflicting_evidence": [], "scope_complete": complete, "runtime_verified": False})
            exclude(keys, reason, proof + evidence)
    if "preserved_art" in declarations and "preserved_frames" in declarations:
        evidence = [declarations["preserved_art"], declarations["preserved_frames"]]
        constraints.append({"id": "preserved-animation-frames", "status": "applicable", "evidence": evidence,
                            "conflicting_evidence": [], "scope_complete": complete, "runtime_verified": False})
        exclude({"skeletal-deformation-2d"},
                "Exact existing pixel art and every animation frame are protected; replacing those frames with weighted sprite deformation is outside the declared presentation scope.", proof + evidence)
    return constraints, proposals


def infer(root, max_files=1500, max_total_bytes=8*1024*1024):
    root = Path(root)
    if not root.is_dir() or min(max_files, max_total_bytes) <= 0:
        raise ValueError("Expected project and positive context limits")
    hits = {key:{} for key in CUES}
    metadata = detect(root)
    declarations, mixed, negative_hints = {}, [], {}
    for entry in metadata["evidence"]:
        engine = entry.get("candidate")
        if engine in {"vite","@react-three/fiber","phaser","pixi.js","maplibre-gl","cesium"}:
            hits["web"][0] = "package.json#"+engine
        if engine in {"maplibre-gl","cesium"}:
            hits["geospatial"][0] = "package.json#"+engine
        if engine in THREE_D_DEPENDENCIES:
            mixed.append({"term": engine, "location": "package.json#" + engine, "kind": "declared_dependency"})
        elif engine in {"Unreal", "Unity", "Godot"} and len(mixed) < 8:
            mixed.append({"term": engine, "location": entry["file"], "kind": "declared_engine"})
    scanned = total = skipped = visited = 0
    formats = {}
    evidence = {}
    limit = False
    def unreadable(_):
        nonlocal skipped
        skipped += 1
    if (root/"index.html").is_file() and not (root/"index.html").is_symlink():
        hits["web"][0]="index.html"
    for parent, dirs, names in os.walk(root, followlinks=False, onerror=unreadable):
        visited += 1
        if visited > 4000:
            limit = True
            break
        dirs[:] = [d for d in sorted(dirs) if not d.startswith(".") and d not in SKIP
                   and d.lower() not in {"skills","nextgen-contextual-tech","tests","fixtures","examples","vendor"}
                   and not (Path(parent)/d).is_symlink()]
        for name in sorted(names,key=lambda n:(not n.lower().endswith(".md"),n)):
            path = Path(parent)/name
            suffix = path.suffix.lower()
            if name.startswith(".") or ".min." in name or path.is_symlink():
                continue
            if suffix in FORMATS:
                formats[suffix] = formats.get(suffix,0)+1
                if suffix in THREE_D_FORMATS and len(mixed) < 8:
                    mixed.append({"term": suffix, "location": path.relative_to(root).as_posix(), "kind": "asset_lead"})
                continue
            if name!="package.json" and suffix not in READ and not (suffix==".md" and re.search("readme|bible|design|gdd|gameplay|concept",name,re.I)):
                continue
            if scanned+skipped >= max_files or total>=max_total_bytes:
                limit=True
                break
            try:
                meta = path.lstat()
                if not stat.S_ISREG(meta.st_mode) or meta.st_size>min(512*1024,max_total_bytes-total):
                    skipped+=1
                    continue
                with path.open("rb") as stream:
                    raw = stream.read(min(512*1024,max_total_bytes-total)+1)
                if len(raw)>min(512*1024,max_total_bytes-total):
                    skipped+=1
                    continue
                total+=len(raw)
                lines = raw.decode("utf-8-sig").splitlines()
            except (OSError, UnicodeError):
                skipped+=1
                continue
            scanned+=1
            rel = path.relative_to(root).as_posix()
            if name=="package.json":
                import json
                try:
                    fields=json.loads(raw)
                    lines=[str(fields.get(key,"")) for key in ("description","keywords")] if isinstance(fields,dict) else []
                    rel += "#description+keywords"
                except (ValueError,RecursionError):
                    skipped+=1
                    continue
            for i,line in enumerate(lines,1):
                if len(line)>8192:
                    limit=True
                    continue
                clauses = _clauses(line)
                location = f"{rel}:{i}"
                if suffix == ".md":
                    for field, pattern in (("canvas_renderer", CANVAS_LOCK), ("fixed_resolution", FIXED_RESOLUTION),
                                           ("preserved_art", PRESERVE_ART), ("preserved_frames", PRESERVE_FRAMES)):
                        if field not in declarations and (term := _match(pattern, clauses)):
                            declarations[field] = {"term": term, "location": location, "kind": "project_text_declaration"}
                    # Here negation is the intended declaration, never an API support hint.
                    for api, pattern in API_TERMS.items():
                        if "no_" + api not in declarations and (term := _match(pattern, clauses, negated=True)):
                            declarations["no_" + api] = {"term": "explicit restriction on " + term, "location": location, "kind": "project_text_declaration"}
                        if len(mixed) < 8 and (term := _match(pattern, clauses)):
                            mixed.append({"term": term, "location": location, "kind": "positive_renderer_lead"})
                    if "no_online" not in declarations and (match := NO_ONLINE.search(normalize(line))):
                        declarations["no_online"] = {"term": match.group(), "location": location, "kind": "project_text_declaration"}
                elif len(mixed) < 8:
                    call = GPU_CALL.search(line)
                    if call and not _negative(normalize(line[:call.start()]), normalize(line[call.end():])):
                        mixed.append({"term": call.group()[:160], "location": location, "kind": "static_renderer_lead"})
                    else:
                        # Even a multiline API call or feature probe warrants review of
                        # mixed scope; it still cannot establish API/hardware availability.
                        term = next((term for pattern in API_TERMS.values() if (term := _match(pattern, clauses))), None)
                        if term:
                            mixed.append({"term": term, "location": location, "kind": "static_api_mention"})
                for key, patterns in COMPILED.items():
                    if 0 in hits[key] or len(hits[key])>=2:
                        continue
                    for j,pattern in enumerate(patterns):
                        if j not in hits[key] and _match(pattern, clauses):
                            hits[key][j]=location
                        elif key not in negative_hints and (term := _match(pattern, clauses, negated=True)):
                            negative_hints[key] = {"profile": key, "term": term, "location": location, "interpretation": "Negated mention; not positive profile or capability evidence"}
                for attr,expr in (("2d",r"\b(2d|sprites?|tilemap)\b"),("3d",r"\b(3d|mesh|three js|from three|babylon|perspective camera|node3d|gltf)\b"),
                                  ("art",r"\b(pixel art|stylized|photorealistic|photor[e]?aliste|cel shading|low poly)\b"),
                                  ("density",r"\b[0-9]+ (units|entities|agents|pnj|unites|entites)\b"),
                                  ("narrative",r"\b(quests?|quetes?|missions?|dialogues?|storyline)\b")):
                    if attr not in evidence and (term := _match(re.compile(expr), clauses)):
                        evidence[attr]={"term":term,"location":location}
                        if attr == "3d" and len(mixed) < 8:
                            mixed.append({"term": term, "location": location, "kind": "positive_3d_lead"})
        if scanned+skipped>=max_files or total>=max_total_bytes:
            limit=True
            break
    hints = [{"profile":key, "evidence":list(dict.fromkeys(match.values())),
              "strength":"direct" if 0 in match else "combined" if len(match)>=2 else "weak"}
             for key, match in hits.items() if match]
    constraints, proposals = _canvas_decisions(declarations, mixed, not (limit or skipped))
    return {"profiles":[h["profile"] for h in hints if h["strength"]!="weak"],"hints":hints,
            "context_signals":evidence,"asset_extensions":formats,
            "negative_hints": list(negative_hints.values()), "constraints": constraints,
            "automatic_exclusions": proposals,
            "scope":{"files":scanned,"bytes":total,"skipped":skipped,"limited":limit or bool(skipped)},
            "runtime_verified":False}


def is_2d_only(context, profiles, engines=()):
    """A 2D profile with no 3D profile, engine, asset or wording. Any doubt keeps 3D candidates."""
    profiles = set(profiles)
    return bool(profiles & {"2d-world", "fighting-2d"}) and not (
        profiles & SPATIAL_3D or set(engines) & ENGINES_3D or "3d" in context["context_signals"]
        or {".glb", ".gltf", ".fbx", ".obj", ".blend"} & set(context["asset_extensions"]))


def routes(root, context, profiles):
    profiles=set(profiles)
    signals = context["context_signals"]
    game=bool(GAME & profiles)
    formats=context["asset_extensions"]
    desired = {"gamefactory-3a":game,"level-design-master":game,"quest-storymakers":game and "narrative" in signals,
               "fidelity-followers":game or bool(formats),"agent-sprite-forge":bool(profiles & {"fighting-2d","2d-world"}) or "2d" in signals,
               "img2threejs":"3d" in signals or bool({".glb",".gltf",".blend",".obj"} & set(formats)),
               "earth-centralisations":"geospatial" in profiles}
    result=[]
    root=Path(root)
    for key, aliases, responsibility in ROLES:
        if not desired[key]:
            continue
        if key=="earth-centralisations" and root.resolve().name.lower() in aliases:
            result.append({"role":key, "action":"check consumer compatibility and isolate upstream changes",
                           "paths":[], "status":"current_project","upstream":None})
            continue
        paths={}
        for prefix in (".agents/skills",".claude/skills","skills"):
            for alias in aliases:
                p=root/prefix/alias/"SKILL.md"
                if any(x.is_symlink() for x in (p,p.parent,p.parent.parent,root/prefix.split("/")[0])):
                    continue
                try:
                    if p.is_file() and p.stat().st_size<=100000:
                        paths[p.relative_to(root).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
                except OSError:
                    continue
        state="review_conflict" if len(set(paths.values()))>1 else "available_for_review" if paths else "external_reference" if key=="earth-centralisations" else "not_found"
        result.append({"role":key,"action":responsibility,"paths":list(paths),"status":state,
                       "upstream":"darknigthmare/earth-centralisations" if key=="earth-centralisations" else None})
    return result
