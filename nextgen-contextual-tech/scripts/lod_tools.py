"""Plan screen-space LODs, compare an explicit chain, or export static Blender proxies."""
import argparse
import json
import math
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile


def require(value, message):
    if not value:
        raise ValueError(message)


def decreasing(values, start):
    require(isinstance(values, (list, tuple)) and 1 <= len(values) <= 8
            and all(type(x) in (float, int) and math.isfinite(x) and 0 < x < y
            for x, y in zip(values, [start, *values])), "supply strictly decreasing positive values")


def plan(height, viewport, vfov, thresholds, hysteresis=0.1, *, projection="perspective",
         ortho_height=None, render_scale=1., category="generic", importance=1., hfov=None,
         aspect_ratio=None, near=None, far=None):
    """Estimate thresholds for an upright image-plane-parallel segment, with explicit camera units."""
    numeric = (height, viewport, hysteresis, render_scale, importance)
    require(all(type(v) in (float, int) and math.isfinite(v) for v in numeric), "finite numeric projection values required")
    require(projection in ("perspective", "orthographic"), "unknown projection")
    categories = {
        "generic": "Review representative silhouettes, shading and loaded fallback resources.",
        "architecture": "Review spatial cells, openings, skyline silhouette and shadow continuity.",
        "character": "Use rig-aware LODs and compare poses; this planner does not validate deformation.",
        "vegetation": "Review alpha coverage, wind, impostor orientation and overdraw.",
        "vehicle": "Review articulated parts, cockpit views and damage states.",
        "terrain": "Use geometric-error and seam checks in addition to projected object height.",
        "sprite": "Review atlas filtering, anchors and animation; mesh decimation may be inapplicable.",
    }
    require(category in categories, "unknown asset category")
    require(1e-8 <= height <= 1e9 and 1 <= viewport <= 65536 and float(viewport).is_integer(),
            "invalid height or integer viewport height")
    require(0.1 <= render_scale <= 4 and 0.1 <= importance <= 10, "invalid render scale or importance")
    viewport_rendered = viewport*render_scale
    require(1 <= viewport_rendered <= 65536, "rendered viewport outside supported range")
    if hfov is not None:
        require(projection == "perspective" and vfov is None and type(hfov) in (float, int)
                and math.isfinite(hfov) and 0.1 <= hfov < 179 and type(aspect_ratio) in (float, int)
                and math.isfinite(aspect_ratio) and 0.1 <= aspect_ratio <= 10,
                "horizontal FOV needs an explicit aspect ratio and no vertical FOV")
        vfov = math.degrees(2*math.atan(math.tan(math.radians(hfov)/2)/aspect_ratio))
    elif aspect_ratio is not None:
        require(type(aspect_ratio) in (float, int) and math.isfinite(aspect_ratio)
                and 0.1 <= aspect_ratio <= 10, "invalid aspect ratio")
    if projection == "perspective":
        require(type(vfov) in (float, int) and math.isfinite(vfov) and 0.1 <= vfov < 179
                and ortho_height is None, "perspective needs a valid vertical FOV or horizontal FOV/aspect")
        factor = height*viewport_rendered/(2*math.tan(math.radians(vfov)/2))
    else:
        require(vfov is None and hfov is None and type(ortho_height) in (float, int)
                and math.isfinite(ortho_height) and 1e-8 <= ortho_height <= 1e12,
                "orthographic needs a positive world-space vertical span and no FOV")
        factor = height*viewport_rendered
    require((near is None and far is None) or (type(near) in (float, int) and type(far) in (float, int)
            and math.isfinite(near) and math.isfinite(far) and 0 < near < far <= 1e15),
            "supply a finite positive near/far pair")
    require(0 <= hysteresis < 1, "invalid hysteresis fraction")
    decreasing(thresholds, 1e9)
    rows = []
    for i, size in enumerate(thresholds, 1):
        size *= importance
        up, down = size*(1+hysteresis), size*(1-hysteresis)
        require(down > 1e-6 and (not rows or up < rows[-1]["coarsen_below_px"]),
                "overlapping or invalid transition bands")
        row = dict(from_level=i-1, to_level=i, coarsen_below_px=down, refine_above_px=up)
        if projection == "perspective":
            row.update(coarsen_beyond_depth=factor/down, refine_inside_depth=factor/up)
            if near is not None:
                row["coarsen_depth_within_clip_range"] = near <= factor/down <= far
                row["refine_depth_within_clip_range"] = near <= factor/up <= far
        else:
            row.update(coarsen_above_ortho_height=factor/down, refine_below_ortho_height=factor/up)
        rows.append(row)
    result = {"transitions": rows, "hold_in_band": True, "runtime_verified": False,
              "projection": projection, "rendered_viewport_height": viewport_rendered,
              "vertical_fov_degrees": vfov, "category": category, "importance": importance,
              "category_review": categories[category],
              "scope": "Upright segment parallel to the image plane; use measured projected bounds for angled or off-axis assets."}
    if projection == "orthographic":
        result.update(ortho_height=ortho_height, projected_height_px=factor/ortho_height,
                      depth_changes_screen_size=False,
                      initial_level=select_level(factor/ortho_height, 0, rows))
    return result


def select_level(projected_px, previous, transitions):
    require(type(projected_px) in (float, int) and math.isfinite(projected_px) and projected_px >= 0 and type(previous) is int
            and isinstance(transitions, list) and 1 <= len(transitions) <= 8
            and 0 <= previous <= len(transitions), "invalid observation")
    last = float("inf")
    for row in transitions:
        require(isinstance(row, dict), "invalid transition record")
        low, high = row.get("coarsen_below_px"), row.get("refine_above_px")
        require(all(type(v) in (float, int) and math.isfinite(v) for v in (low, high))
                and 0 < low <= high < last, "invalid or overlapping transition bands")
        last = low
    while previous < len(transitions) and projected_px < transitions[previous]["coarsen_below_px"]:
        previous += 1
    while previous > 0 and projected_px > transitions[previous-1]["refine_above_px"]:
        previous -= 1
    return previous


def compare_chain(files, asset_id=None, max_materials=None, bounds_tolerance=0.1, asset_root=None):
    """Compare a caller-ordered chain; filenames never establish asset identity."""
    from audit_assets import MAX_FILE, MAX_TOTAL, gltf, obj
    from asset_inspection import Resources
    require(isinstance(files, (list, tuple)) and 2 <= len(files) <= 9, "supply 2 to 9 explicit LOD files in detail order")
    require(type(bounds_tolerance) in (float, int) and math.isfinite(bounds_tolerance)
            and 0 <= bounds_tolerance <= 1, "invalid relative bounds tolerance")
    require(max_materials is None or type(max_materials) is int and 0 <= max_materials <= 10000,
            "invalid material limit")
    require(asset_id is None or isinstance(asset_id, str) and 0 < len(asset_id) <= 160,
            "invalid caller asset identity")
    paths = [Path(p).absolute() for p in files]
    require(len(set(paths)) == len(paths), "LOD chain contains duplicate paths")
    root = Path(asset_root).absolute() if asset_root is not None else None
    if root is not None:
        require(root.is_dir() and not root.is_symlink(), "invalid explicit asset root")
    rows, issues, total = [], [], 0
    resource_budget = {"remaining": MAX_TOTAL, "bytes_read": 0, "files_read": 0}
    for level, path in enumerate(paths):
        require(path.suffix.lower() in (".obj", ".gltf", ".glb") and stat.S_ISREG(path.lstat().st_mode)
                and not path.is_symlink() and path.stat().st_size <= MAX_FILE, "unsupported or unsafe LOD file")
        if root is not None:
            require(path.is_relative_to(root), "LOD file outside explicit root")
        raw, _ = Resources(path, root or path.parent, resource_budget).local(path.name)
        total += len(raw)
        require(len(raw) <= MAX_FILE and total <= MAX_TOTAL, "LOD chain input budget exhausted")
        data = obj(raw) if path.suffix.lower() == ".obj" else gltf(raw, path.suffix.lower() == ".glb", path, root or path.parent, resource_budget)
        bounds = data.get("bounds_local") if path.suffix.lower() == ".obj" else data.get("world_bounds", {}).get("bounds")
        scope = "obj_local_units" if path.suffix.lower() == ".obj" else "gltf_default_scene_base_pose"
        geometry_status = data.get("geometry_integrity", {}).get("status", "pass")
        row = {"level": level, "file": str(path), "triangles": data["triangles"], "materials": data["materials"],
               "bounds": bounds, "bounds_scope": scope, "geometry_status": geometry_status,
               "triangle_ratio_to_first": data["triangles"]/rows[0]["triangles"] if rows and rows[0]["triangles"] else 1.}
        if geometry_status != "pass":
            issues.append({"code": "geometry_integrity_incomplete", "level": level, "status": geometry_status})
        transform_status = data.get("world_bounds", {}).get("status", "pass")
        if transform_status != "pass":
            issues.append({"code": "scene_transform_inspection_incomplete", "level": level, "status": transform_status})
        if data.get("skins") or data.get("animation_clips"):
            issues.append({"code": "rigged_or_animated_chain_needs_pose_validation", "level": level, "status": "unknown"})
        if max_materials is not None and row["materials"] > max_materials:
            issues.append({"code": "material_limit_exceeded", "level": level, "status": "review"})
        if rows:
            previous, first = rows[-1], rows[0]
            if row["triangles"] >= previous["triangles"]:
                issues.append({"code": "detail_not_strictly_decreasing", "level": level, "status": "review"})
            if row["materials"] > previous["materials"]:
                issues.append({"code": "material_count_increased", "level": level, "status": "review"})
            if bounds is None or first["bounds"] is None or scope != first["bounds_scope"]:
                issues.append({"code": "comparable_bounds_unavailable", "level": level, "status": "unknown"})
            else:
                baseline = first["bounds"]
                reference_extent = max(b-a for a, b in zip(baseline["min"], baseline["max"]))
                delta = max(abs(a-b) for key in ("min", "max") for a, b in zip(bounds[key], baseline[key]))
                row["bounds_max_relative_delta"] = delta/max(reference_extent, 1e-12)
                if delta > max(reference_extent, 1e-12)*bounds_tolerance:
                    issues.append({"code": "bounds_or_pivot_drift", "level": level, "status": "review"})
        rows.append(row)
    if asset_id is None:
        issues.append({"code": "asset_identity_not_asserted", "status": "unknown"})
    states = [i["status"] for i in issues]
    return {"status": "review" if "review" in states else "unknown" if "unknown" in states else "pass",
            "asset_id": asset_id, "levels": rows, "issues": issues, "runtime_verified": False,
            "bounds_tolerance": bounds_tolerance,
            "identity_scope": "Caller-supplied ordered files. Counts and bounds do not prove the same asset, "
                              "material meaning, collision, silhouettes, UVs, rig behavior or artistic quality."}


def generate(args):
    """Run only inside the isolated Blender process. No save of the input file."""
    import bpy
    selected = [bpy.context.view_layer.objects.get(name) for name in args.objects]
    for name, obj in zip(args.objects, selected):
        require(obj is not None and obj.type == "MESH" and obj.visible_get() and not obj.hide_select
                and not (obj.library or obj.data.library or obj.modifiers or obj.constraints or obj.parent
                         or obj.animation_data or obj.data.animation_data or obj.data.shape_keys or obj.vertex_groups
                         or obj.rigid_body or obj.instance_type != "NONE"),
                f"{name}: require a visible independent static mesh without modifiers, rigs or simulation")
        require(len(obj.data.polygons) >= 4, f"{name}: too few faces for collapse")
    def count(obj):
        obj.data.calc_loop_triangles()
        return len(obj.data.loop_triangles)
    original = [count(obj) for obj in selected]
    levels = []
    for tier, ratio in enumerate(args.ratios, 1):
        group = args.hlod and tier == len(args.ratios)
        bpy.ops.object.select_all(action="DESELECT")
        copies = []
        for source in selected:
            clone = source.copy()
            clone.data = source.data.copy()
            bpy.context.scene.collection.objects.link(clone)
            clone.name = f"LOD{tier}_" + source.name
            bpy.context.view_layer.objects.active = clone
            clone.select_set(True)
            dec = clone.modifiers.new("Collapse", "DECIMATE")
            dec.ratio = ratio
            dec.use_collapse_triangulate = True
            require("FINISHED" in bpy.ops.object.modifier_apply(modifier=dec.name), "decimation failed")
            require(count(clone) > 0, "decimation removed a mesh")
            copies.append(clone)
        counts = [count(o) for o in copies]
        previous = levels[-1]["triangles"] if levels else sum(original)
        require(sum(counts) < previous, "level failed to reduce total triangle count")
        for clone in copies:
            clone.select_set(True)
        require(set(bpy.context.selected_objects) == set(copies), "unexpected export selection")
        if group:
            require("FINISHED" in bpy.ops.object.join(), "cluster join failed")
            bpy.context.object.name = f"HLOD{tier}_cluster"
        filename = ("hlod" if group else "lod") + str(tier) + ".glb"
        path = args.output / filename
        require("FINISHED" in bpy.ops.export_scene.gltf(
            filepath=str(path), use_selection=True, export_format="GLB",
            export_animations=False, export_skins=False, export_morph=False), "glTF export failed")
        levels.append(dict(file=filename, ratio_requested=ratio, joined=group, triangles=sum(counts),
                           triangles_by_input=counts))
        bpy.ops.object.delete()
    manifest = dict(blender=bpy.app.version_string, objects=args.objects, input_triangles=original,
                    levels=levels, runtime_verified=False, review_required=True)
    (args.output/"manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def build(args):
    from audit_assets import gltf
    require(args.source.suffix.lower() == ".blend" and stat.S_ISREG(args.source.lstat().st_mode),
            "expected one local, regular .blend file")
    require(args.output.parent.is_dir() and not args.output.exists() and not args.output.is_symlink(),
            "choose an unused output directory under an existing parent")
    require(1 <= len(args.objects) <= 512 and all(n.strip() for n in args.objects)
            and len(set(args.objects)) == len(args.objects), "choose unique named meshes")
    require(not args.hlod or len(args.objects) >= 2, "HLOD requires at least two objects")
    decreasing(args.ratios, 1)
    if not args.apply:
        return {"dry_run": True, "objects": args.objects, "ratios": args.ratios,
                "join_last_level": args.hlod, "output": str(args.output), "source_inspected": False}
    executable = shutil.which("blender")
    require(executable, "Blender executable unavailable")
    with tempfile.TemporaryDirectory(dir=args.output.parent) as stage:
        command = [executable, "--background", "--factory-startup", "--disable-autoexec",
                   str(args.source.resolve()), "--python-exit-code", "1", "--python",
                   str(Path(__file__).resolve()), "--", "worker", str(Path(stage).resolve())]
        command.extend("--object=" + n for n in args.objects)
        command.extend("--ratio=" + str(r) for r in args.ratios)
        if args.hlod:
            command.append("--hlod")
        subprocess.run(command, timeout=600, check=True, stdout=sys.stderr)
        directory = Path(stage)
        manifest = json.loads((directory/"manifest.json").read_text(encoding="utf-8"))
        for level in manifest["levels"]:
            glb = directory/level["file"]
            require(glb.stat().st_size <= 256 * 1024**2, "generated GLB exceeds 256 MiB verification budget")
            info = gltf(glb.read_bytes(), True)
            require(info["triangles"] == level["triangles"], "exported triangle count differs")
        args.output.mkdir()
        try:
            for file in directory.iterdir():
                file.rename(args.output/file.name)
        except OSError:
            # Never recursively delete a user path. Keep the recognizable partial directory.
            raise ValueError("publication interrupted, inspect the new output directory")
        return manifest


def run(argv, worker=False):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    p = commands.add_parser("plan")
    for option in ("height", "viewport"):
        p.add_argument("--"+option, type=float, required=True)
    fov = p.add_mutually_exclusive_group()
    fov.add_argument("--vfov", type=float)
    fov.add_argument("--hfov", type=float)
    p.add_argument("--aspect-ratio", type=float)
    p.add_argument("--projection", choices=("perspective", "orthographic"), default="perspective")
    p.add_argument("--ortho-height", type=float)
    p.add_argument("--render-scale", type=float, default=1.)
    p.add_argument("--category", default="generic")
    p.add_argument("--importance", type=float, default=1.)
    p.add_argument("--near", type=float)
    p.add_argument("--far", type=float)
    p.add_argument("--pixels", type=float, action="append", required=True)
    p.add_argument("--hysteresis", type=float, default=0.1)
    c = commands.add_parser("compare")
    c.add_argument("--file", dest="files", type=Path, action="append", required=True)
    c.add_argument("--asset-id")
    c.add_argument("--asset-root", type=Path)
    c.add_argument("--max-materials", type=int)
    c.add_argument("--bounds-tolerance", type=float, default=0.1)
    b = commands.add_parser("worker" if worker else "build")
    if not worker:
        b.add_argument("source", type=Path)
        b.add_argument("--apply", action="store_true")
    b.add_argument("output", type=Path)
    b.add_argument("--object", dest="objects", action="append", required=True)
    b.add_argument("--ratio", type=float, dest="ratios", action="append", required=True)
    b.add_argument("--hlod", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.action == "worker":
            generate(args)
            return
        if args.action == "plan":
            result = plan(args.height, args.viewport, args.vfov, args.pixels, args.hysteresis,
                          projection=args.projection, ortho_height=args.ortho_height, render_scale=args.render_scale,
                          category=args.category, importance=args.importance, hfov=args.hfov,
                          aspect_ratio=args.aspect_ratio, near=args.near, far=args.far)
        elif args.action == "compare":
            result = compare_chain(args.files, args.asset_id, args.max_materials, args.bounds_tolerance, args.asset_root)
        else:
            result = build(args)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        if worker:
            raise
        parser.error(str(exc))


if __name__ == "__main__":
    inside = "bpy" in sys.modules and "--" in sys.argv
    run(sys.argv[sys.argv.index("--")+1:] if inside else sys.argv[1:], inside)
