"""Plan perspective LOD transitions or export static Blender mesh proxies into a new directory."""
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
    require(1 <= len(values) <= 8 and all(math.isfinite(x) and 0 < x < y
            for x, y in zip(values, [start, *values])), "supply strictly decreasing positive values")


def plan(height, viewport, vfov, thresholds, hysteresis=0.1):
    """Estimate depth thresholds for an upright segment parallel to the image plane."""
    require(1e-8 <= height <= 1e9 and 1 <= viewport <= 65536 and 0.1 <= vfov < 179,
            "invalid height, viewport height or vertical field of view")
    require(0 <= hysteresis < 1, "invalid hysteresis fraction")
    decreasing(thresholds, 1e9)
    factor = height * viewport / (2 * math.tan(math.radians(vfov) / 2))
    rows = []
    for i, size in enumerate(thresholds, 1):
        up, down = size*(1+hysteresis), size*(1-hysteresis)
        require(down > 1e-6 and (not rows or up < rows[-1]["coarsen_below_px"]),
                "overlapping or invalid transition bands")
        rows.append(dict(from_level=i-1, to_level=i, coarsen_below_px=down, refine_above_px=up,
                         coarsen_beyond_depth=factor/down, refine_inside_depth=factor/up))
    return {"transitions": rows, "hold_in_band": True, "runtime_verified": False}


def select_level(projected_px, previous, transitions):
    require(math.isfinite(projected_px) and projected_px >= 0 and type(previous) is int
            and 0 <= previous <= len(transitions), "invalid observation")
    while previous < len(transitions) and projected_px < transitions[previous]["coarsen_below_px"]:
        previous += 1
    while previous > 0 and projected_px > transitions[previous-1]["refine_above_px"]:
        previous -= 1
    return previous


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
    for option in ("height", "viewport", "vfov"):
        p.add_argument("--"+option, type=float, required=True)
    p.add_argument("--pixels", type=float, action="append", required=True)
    p.add_argument("--hysteresis", type=float, default=0.1)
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
        result = plan(args.height, args.viewport, args.vfov, args.pixels, args.hysteresis) if args.action == "plan" else build(args)
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        if worker:
            raise
        parser.error(str(exc))


if __name__ == "__main__":
    inside = "bpy" in sys.modules and "--" in sys.argv
    run(sys.argv[sys.argv.index("--")+1:] if inside else sys.argv[1:], inside)
