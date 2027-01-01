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
    "fighting-2d": ("2d fighting|fighting 2d|combat 2d|2d fighter", "hitboxes?|hurtboxes?|frame data", "combos?|rounds?|rollback"),
    "horde-survival": ("survie en horde|horde survival|survivors like|bullet heaven", "hordes?|swarm|essaims?", "zombies?|waves?|vagues?|survie|survival"),
    "racing": ("racing game|jeu de course|kart racing|course automobile", "laps?|lap time|race track|racetrack|circuits?", "racing|courses?|vehicles?|vehicules?|bolides?|racecar"),
    "vr-xr": ("web ?xr|open ?xr|fps vr|xr session|xrsession|virtual reality|realite virtuelle|vr headset", "vr|xr", "headset|stereo|casque|controllers?|manettes?"),
    "city-builder-rts": ("city builder|city building|real time strategy|strategie en temps reel|rts game", "rts|colony|colonie|settlement", "economy|economie|construction|production|buildings?|batiments?"),
    "geospatial": ("open ?street ?map|earth centralisations?|geospatial|geographique|map ?libre|geodetic|cesium|ecef|wgs84", "gps|osm|latitude", "longitude|map tiles?|cartographie|geolocalisation"),
    "web": ("web ?gl2?|web ?gpu|html5|html ?canvas ?element|request ?animation ?frame|jouer dans le navigateur|web hors ligne|jeu web|web game|web app|navigator gpu", "browser|navigateur", "javascript|typescript|canvas"),
    "general-app": ("application web|web application|desktop application|application mobile|productivity app|gestion de depenses|expense tracker|outil de gestion", "dashboard|tableau de bord", "forms?|formulaire|tables?|data grid"),
    "multiplayer": ("multiplayer|multijoueur|mode cooperatif|cooperatif et solo|netcode|networkreconciliation|replicatedusing", "authoritative|serveur autoritaire|game server|serveur de jeu|server tick", "players?|joueurs?|matchmaking|replication"),
    "temporal-gameplay": ("time travel|voyage temporel|voyage dans le temps|temporal gameplay|time shift|time rewind|superposer plusieurs epoques", "past|passe|rewind|rembobinage", "future|futur|timelines?|chronologie"),
    "mobile": ("android|iphone|ipad|ios|react native|jeu mobile|mobile game", "mobile|smartphone", "touch|tactile|battery|batterie"),
    "2d-world": ("metroidvania|side scroller|platformer|plateforme 2d|2d world|monde 2d|tilemaplayer", "2d|tilemap|tile map", "sprites?|platforms?|plateformes?|tilesets?|tuiles?"),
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
GAME = set(CUES)-{"web","mobile","general-app","geospatial"}


def normalize(data):
    data = re.sub(r"(?<=[a-z])(?=[A-Z])"," ",data)
    return re.sub(r"[^a-z0-9]+"," ", unicodedata.normalize("NFKD", data.lower()).encode("ascii","ignore").decode())


def infer(root, max_files=1500, max_total_bytes=8*1024*1024):
    root = Path(root)
    if not root.is_dir() or min(max_files, max_total_bytes) <= 0:
        raise ValueError("Expected project and positive context limits")
    hits = {key:{} for key in CUES}
    metadata = detect(root)
    for entry in metadata["evidence"]:
        engine = entry.get("candidate")
        if engine in {"vite","@react-three/fiber","phaser","pixi.js","maplibre-gl","cesium"}:
            hits["web"][0] = "package.json#"+engine
        if engine in {"maplibre-gl","cesium"}:
            hits["geospatial"][0] = "package.json#"+engine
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
                line=normalize(line)
                for key, patterns in COMPILED.items():
                    if 0 in hits[key] or len(hits[key])>=2:
                        continue
                    for j,pattern in enumerate(patterns):
                        if j not in hits[key] and pattern.search(line):
                            hits[key][j]=f"{rel}:{i}"
                for attr,expr in (("2d",r"\b(2d|sprites?|tilemap)\b"),("3d",r"\b(3d|mesh|three js|gltf)\b"),
                                  ("art",r"\b(pixel art|stylized|photorealistic|photor[e]?aliste|cel shading|low poly)\b"),
                                  ("density",r"\b[0-9]+ (units|entities|agents|pnj|unites|entites)\b"),
                                  ("narrative",r"\b(quests?|quetes?|missions?|dialogues?|storyline)\b")):
                    if attr not in evidence and (m:=re.search(expr,line)):
                        evidence[attr]={"term":m.group(),"location":f"{rel}:{i}"}
        if scanned+skipped>=max_files or total>=max_total_bytes:
            limit=True
            break
    hints = [{"profile":key, "evidence":list(dict.fromkeys(match.values())),
              "strength":"direct" if 0 in match else "combined" if len(match)>=2 else "weak"}
             for key, match in hits.items() if match]
    return {"profiles":[h["profile"] for h in hints if h["strength"]!="weak"],"hints":hints,
            "context_signals":evidence,"asset_extensions":formats,
            "scope":{"files":scanned,"bytes":total,"skipped":skipped,"limited":limit or bool(skipped)},
            "runtime_verified":False}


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
