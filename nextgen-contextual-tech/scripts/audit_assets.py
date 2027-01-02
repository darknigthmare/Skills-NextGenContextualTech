"""Read-only inventory of local mesh and texture assets with optional project rules."""
import argparse
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import struct

from asset_inspection import inspect_document, mip_estimate
from asset_budgets import evaluate_budgets, validate_budget_policy

MESH = {".glb", ".gltf", ".obj"}
TEXTURE = {".png", ".jpg", ".jpeg", ".tga", ".bmp", ".webp", ".dds", ".tif", ".tiff"}
SKIP = {".git", ".agents", ".claude", "node_modules", ".venv", "__pycache__", "Library", ".godot"}
MAX_FILE = 64 * 1024**2
MAX_TOTAL = 512 * 1024**2
MAX_ITEMS = 5000
MAX_ENTRIES = 100000
LOD = re.compile(r"(?:^|[_. -])h?lod[_. -]?\d+", re.I)


def need(test, reason):
    if not test:
        raise ValueError(reason)


def finite(v):
    return type(v) in (float, int) and -1e15 < v < 1e15 and math.isfinite(v)


def image(raw):
    try:
        from PIL import Image
    except ImportError as exc:
        raise ValueError("Pillow unavailable for texture metadata") from exc
    try:
        with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "TGA", "BMP", "WEBP", "DDS", "TIFF"]) as im:
            w, h = im.size
            need(0 < w*h <= 67108864, "texture pixel limit")
            memory = {}
            declared_mips, source_format, layers, dimension_complete = 1, None, 1, True
            known = None
            if im.format == "DDS" and len(raw) >= 128:
                declared_mips = max(1, struct.unpack_from("<I", raw, 28)[0])
                caps2 = struct.unpack_from("<I", raw, 112)[0]
                dimension_complete = not bool(caps2 & 0x200000)
                if caps2 & 0x200:
                    layers = (caps2 & 0xfc00).bit_count()
                    need(layers > 0, "DDS cube has no declared faces")
                fourcc = bytes(raw[84:88])
                blocks = {b"DXT1": ("BC1", (4, 4, 8)), b"DXT3": ("BC2", (4, 4, 16)),
                          b"DXT5": ("BC3", (4, 4, 16)), b"ATI1": ("BC4", (4, 4, 8)),
                          b"BC4U": ("BC4", (4, 4, 8)), b"BC4S": ("BC4_SNORM", (4, 4, 8)),
                          b"ATI2": ("BC5", (4, 4, 16)), b"BC5U": ("BC5", (4, 4, 16)),
                          b"BC5S": ("BC5_SNORM", (4, 4, 16))}
                known = blocks.get(fourcc)
                if fourcc == b"DX10":
                    need(len(raw) >= 148, "truncated DDS DX10 header")
                    dxgi, dimension, flags, count, _ = struct.unpack_from("<IIIII", raw, 128)
                    need(1 <= count <= 2048, "invalid DDS array count")
                    layers = count*(6 if flags & 4 else 1)
                    dimension_complete = dimension in (2, 3)
                    dxgi_blocks = {71: ("BC1", 8), 72: ("BC1_SRGB", 8), 74: ("BC2", 16), 75: ("BC2_SRGB", 16),
                                   77: ("BC3", 16), 78: ("BC3_SRGB", 16), 80: ("BC4", 8), 81: ("BC4_SNORM", 8),
                                   83: ("BC5", 16), 84: ("BC5_SNORM", 16), 95: ("BC6H", 16), 96: ("BC6H_SF16", 16),
                                   98: ("BC7", 16), 99: ("BC7_SRGB", 16)}
                    if dxgi in dxgi_blocks:
                        name, block_bytes = dxgi_blocks[dxgi]
                        known = name, (4, 4, block_bytes)
                    elif dxgi in (28, 29):
                        known = ("RGBA8" if dxgi == 28 else "RGBA8_SRGB"), (1, 1, 4)
            need(0 < layers <= 2048 and w*h*layers <= 67108864, "texture surface pixel limit")
            memory["rgba8"] = mip_estimate(w, h, layers=layers)
            need(declared_mips <= memory["rgba8"]["level_count"], "invalid declared mip level count")
            if known:
                source_format, block = known
                memory["declared_gpu_format"] = dict(format=source_format, **mip_estimate(w, h, block, layers))
                header_size = 148 if im.format == "DDS" and bytes(raw[84:88]) == b"DX10" else 128
                if dimension_complete:
                    need(len(raw)-header_size >= sum(v["bytes"] for v in memory["declared_gpu_format"]["levels"][:declared_mips]),
                         "DDS declared mip payload truncated")
            alpha_present = "A" in im.getbands() or "transparency" in im.info
            alpha_range = [255, 255] if not alpha_present else None
            if alpha_present and w*h <= 2_000_000:
                alpha_range = list(im.convert("RGBA").getchannel("A").getextrema())
            return dict(size_px=[w, h], channels=im.mode, rgba8_base_bytes=w*h*4, format=im.format,
                        texture_memory=memory, declared_mip_levels=declared_mips,
                        texture_surface_count=layers, texture_memory_scope_complete=dimension_complete,
                        source_gpu_format=source_format, alpha_present=alpha_present, alpha_range=alpha_range,
                        alpha_inspection="decoded" if alpha_present and alpha_range is not None else
                                         "unknown_pixel_limit" if alpha_present else "no_alpha_channel",
                        source_transfer="srgb" if "srgb" in im.info else "icc_profile_unspecified_transfer"
                                        if "icc_profile" in im.info else "unspecified",
                        memory_estimate_note="Logical full mip-chain estimate, including declared DDS 2D surfaces. "
                                             "Volume depth, driver alignment, residency and render targets are not measured.")
    except Image.DecompressionBombError as exc:
        raise ValueError("texture pixel limit") from exc


def index(values, i):
    need(type(i) is int and 0 <= i < len(values), "invalid reference")
    return values[i]


def gltf(raw, binary, source_path=None, asset_root=None, resource_budget=None):
    payload = None
    if binary:
        need(len(raw) >= 20, "invalid GLB header")
        magic, version, size, n, chunk = struct.unpack_from("<4sIII4s", raw)
        need((magic, version, size, chunk) == (b"glTF", 2, len(raw), b"JSON")
             and n % 4 == 0 and n + 20 <= size, "invalid GLB header")
        pos = 20 + n
        while pos < size:
            length, kind = struct.unpack_from("<I4s", raw, pos)
            pos += 8
            need(length % 4 == 0 and pos + length <= size, "invalid GLB chunk")
            if kind == b"BIN\x00":
                need(payload is None, "duplicate GLB buffer")
                payload = memoryview(raw)[pos:pos+length]
            pos += length
        raw = raw[20:20+n]
    need(len(raw) <= 16 * 1024**2, "glTF JSON size limit")
    data = json.loads(raw.decode("utf-8-sig"))
    need(data["asset"]["version"] == "2.0", "expected glTF 2.0")
    for field in ("meshes", "materials", "nodes", "images", "buffers", "bufferViews", "accessors"):
        need(isinstance(data.get(field, []), list), "invalid glTF array")
    accessors = data.get("accessors", [])
    mats = data.get("materials", [])
    triangles = 0
    primitive_count = 0
    missing_uv = missing_normals = missing_material = 0
    local_extents = []
    lod = "MSFT_lod" in data.get("extensionsUsed", [])
    lod |= any(LOD.search(node.get("name", "")) is not None for node in data.get("nodes", []))

    def accessor(i):
        a = index(accessors, i)
        need(type(a["count"]) is int and 0 < a["count"] < 2**32, "invalid accessor count")
        return a

    for mesh in data.get("meshes", []):
        lod |= bool(LOD.search(mesh.get("name", "")))
        for p in mesh["primitives"]:
            attrs = p["attributes"]
            origin = accessor(attrs["POSITION"])
            count = accessor(p["indices"])["count"] if "indices" in p else origin["count"]
            mode = p.get("mode", 4)
            need(type(mode) is int and mode in range(7), "invalid primitive mode")
            if mode == 4:
                need(count % 3 == 0, "incomplete triangle list")
                triangles += count // 3
            if mode in (5, 6):
                need(count >= 3, "incomplete triangle strip/fan")
                triangles += count - 2
            primitive_count += 1
            if "material" in p:
                index(mats, p["material"])
            else:
                missing_material += 1
            for key, i in attrs.items():
                need(accessor(i)["count"] == origin["count"], "vertex attribute count mismatch")
            missing_uv += "TEXCOORD_0" not in attrs
            missing_normals += "NORMAL" not in attrs
            if "min" in origin and "max" in origin:
                lo, hi = origin["min"], origin["max"]
                need(len(lo) == len(hi) == 3 and all(finite(v) for v in lo+hi)
                     and all(a <= b for a,b in zip(lo,hi)), "invalid primitive bounds")
                local_extents.append([b-a for a,b in zip(lo,hi)])
    embedded = []
    budget = MAX_FILE
    for i, record in enumerate(data.get("images", [])[:128]):
        if payload is None or "bufferView" not in record:
            continue
        view = index(data["bufferViews"], record["bufferView"])
        if view["buffer"] != 0:
            continue
        off, size = view.get("byteOffset", 0), view["byteLength"]
        need(type(off) is type(size) is int and 0 <= off < off+size <= len(payload), "invalid image range")
        budget -= size
        if budget < 0:
            break
        try:
            embedded.append(dict(id=i, **image(payload[off:off+size])))
        except (ValueError, OSError):
            embedded.append(dict(id=i, warning="unsupported or unreadable embedded texture"))
    result = dict(triangles=triangles, primitives=primitive_count, materials=len(mats),
                primitives_without_uv0=missing_uv, primitives_without_normals=missing_normals,
                primitives_without_material=missing_material,
                explicit_metallic_roughness_materials=sum("pbrMetallicRoughness" in m for m in mats),
                unlit_materials=sum("KHR_materials_unlit" in m.get("extensions", {}) for m in mats),
                skins=len(data.get("skins", [])), animation_clips=len(data.get("animations", [])),
                largest_primitive_local_extent=max(map(max, local_extents), default=None),
                extent_bounds_covered=len(local_extents), lod_hint=bool(lod),
                image_count=len(data.get("images", [])), embedded_images=embedded)
    result.update(inspect_document(data, payload, image, source_path, asset_root, resource_budget))
    return result


def obj(raw):
    """Count OBJ polygon triangles and accumulate triangulated UV and surface areas."""
    vertices, uv, materials = [], [], set()
    normals = faces = triangles = missing_uv = missing_normals = 0
    area = uv_area = 0.
    lod = False

    def position(text, count):
        i = int(text)
        i = count + i if i < 0 else i - 1
        need(0 <= i < count, "invalid OBJ index")
        return i

    for line in io.BytesIO(raw):
        need(len(line) <= 1048576, "OBJ line too long")
        fields = line.partition(b"#")[0].split()
        if not fields:
            continue
        key, *rest = fields
        if key in (b"v", b"vt", b"vn"):
            length = 2 if key == b"vt" else 3
            coords = tuple(map(float, rest[:length]))
            need(len(coords) == length and all(map(finite, coords)), "invalid OBJ coordinates")
            if key == b"v":
                vertices.append(coords)
            elif key == b"vt":
                uv.append(coords)
            else:
                normals += 1
            need(len(vertices)+len(uv)+normals <= 1000000, "OBJ vertex budget exceeded")
        elif key in (b"o", b"g"):
            lod |= bool(LOD.search(b" ".join(rest).decode("utf-8", "replace")))
        elif key == b"usemtl" and rest:
            materials.add(b" ".join(rest))
        elif key == b"f":
            need(3 <= len(rest) <= 4096, "invalid OBJ face")
            points, coords = [], []
            has_normals = True
            for ref in rest:
                parts = ref.split(b"/")
                need(len(parts) <= 3, "invalid OBJ face reference")
                points.append(vertices[position(parts[0], len(vertices))])
                if len(parts) >= 2 and parts[1]:
                    coords.append(uv[position(parts[1], len(uv))])
                if len(parts) >= 3 and parts[2]:
                    position(parts[2], normals)
                else:
                    has_normals = False
            missing_uv += len(coords) != len(points)
            missing_normals += not has_normals
            faces += 1
            triangles += len(points)-2
            for i in range(1, len(points)-1):
                a, b, c = points[0], points[i], points[i+1]
                x,y,z = [v-u for u,v in zip(a,b)]
                X,Y,Z = [v-u for u,v in zip(a,c)]
                area += math.hypot(y*Z-z*Y, z*X-x*Z, x*Y-y*X)/2
                if len(coords) == len(points):
                    (u,v), (s,t), (p,q) = coords[0], coords[i], coords[i+1]
                    uv_area += abs((s-u)*(q-v)-(t-v)*(p-u))/2
    need(vertices and faces, "expected OBJ polygon geometry")
    dims = [max(v[i] for v in vertices)-min(v[i] for v in vertices) for i in range(3)]
    return dict(triangles=triangles, materials=len(materials), faces=faces,
                faces_without_uv=missing_uv, faces_without_normals=missing_normals,
                dimensions_local=dims, surface_area_local=area,
                uv_area=None if missing_uv else uv_area, lod_hint=lod,
                bounds_local={"min": [min(v[i] for v in vertices) for i in range(3)],
                              "max": [max(v[i] for v in vertices) for i in range(3)]})


def apply_rules(row, rules):
    """Apply explicit per-file policy. Bounds and density need a known physical scale."""
    allowed = {"max_triangles", "min_triangles", "max_materials", "max_texture_edge", "max_texture_mip_bytes",
               "metres_per_unit", "min_extent_m", "max_extent_m", "texture_px", "min_texels_per_m"}
    need(isinstance(rules, dict) and not set(rules)-allowed, "invalid asset rule name")
    for k,v in rules.items():
        if k == "texture_px":
            need(isinstance(v, list) and len(v) == 2 and all(type(n) is int and 0 < n <= 65536 for n in v),
                 "expected [width,height]")
        else:
            need(finite(v) and v > 0, "invalid rule value")
    values = {"triangles": row.get("triangles"), "materials": row.get("materials"),
              "texture_edge": max(row.get("size_px", []), default=None),
              "texture_mip_bytes": row.get("texture_memory", {}).get("rgba8", {}).get("full_chain_bytes")}
    if "dimensions_local" in row and "metres_per_unit" in rules:
        scale = rules["metres_per_unit"]
        need(1e-12 <= scale <= 1e12, "invalid scale")
        values["extent_m"] = max(row["dimensions_local"]) * scale
        row["extent_m"] = values["extent_m"]
        if "texture_px" in rules and row["surface_area_local"] > 0 and row["uv_area"] is not None:
            estimate = math.sqrt(math.prod(rules["texture_px"])*row["uv_area"]/row["surface_area_local"])/scale
            need(math.isfinite(estimate), "unbounded UV density")
            values["texels_per_m"] = row["estimated_texels_per_m"] = estimate
    checks = {}
    for key, limit in rules.items():
        if key.startswith(("min_", "max_")):
            metric = values.get(key[4:])
            ok = metric is not None and (metric <= limit if key.startswith("max_") else metric >= limit)
            checks[key] = "unknown" if metric is None else "within" if ok else "review"
    return checks


def audit_assets(root, rules=None, max_files=MAX_ITEMS, max_total_bytes=MAX_TOTAL, budgets=None):
    root = Path(root)
    need(root.is_dir() and not root.is_symlink(), "provide an explicit local asset directory")
    rules = {} if rules is None else rules
    need(isinstance(rules, dict), "rules must be keyed by relative path")
    need(type(max_files) is type(max_total_bytes) is int and 0 < max_files <= MAX_ITEMS
         and 0 < max_total_bytes <= MAX_TOTAL, "invalid audit limits")
    if budgets is not None:
        validate_budget_policy(budgets)
    rows, skipped, seen = [], [], {}
    unrecognized, supporting = [], {}
    resource_budget = {"remaining": max_total_bytes, "bytes_read": 0, "files_read": 0}
    nbytes = entries = 0
    stack, cut = [root], False
    while stack and not cut:
        folder = stack.pop()
        try:
            with os.scandir(folder) as listing:
                for entry in listing:
                    entries += 1
                    if entries > MAX_ENTRIES:
                        cut = True
                        break
                    path = Path(entry.path)
                    rel = path.relative_to(root).as_posix()
                    try:
                        if entry.is_symlink():
                            skipped.append([rel,"symlink"])
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name not in SKIP:
                                stack.append(path)
                            continue
                        ext = path.suffix.lower()
                        if ext not in MESH | TEXTURE:
                            if len(unrecognized) >= MAX_ITEMS:
                                cut = True
                                break
                            unrecognized.append(rel)
                            continue
                        if len(rows) + len(skipped) >= max_files:
                            cut = True
                            break
                        info = path.lstat()
                        need(stat.S_ISREG(info.st_mode), "non-regular file")
                        need(info.st_size <= MAX_FILE, "file size limit")
                        if info.st_size > resource_budget["remaining"]:
                            cut = True
                            break
                        with path.open("rb") as file:
                            raw = file.read(info.st_size+1)
                        need(len(raw) == info.st_size, "file size changed")
                        nbytes += len(raw)
                        resource_budget["remaining"] -= len(raw)
                        digest = hashlib.sha256(raw).hexdigest()
                        seen.setdefault(digest, []).append(rel)
                        if ext in TEXTURE:
                            result = image(raw)
                        elif ext == ".obj":
                            result = obj(raw)
                        else:
                            result = gltf(raw, ext == ".glb", path, root, resource_budget)
                            for resource in result["resource_validation"]["resources"]:
                                if resource.get("status") == "pass" and resource.get("storage") == "external_local":
                                    supporting[resource["path"]] = {"path": resource["path"], "bytes": resource["bytes"]}
                        leads = []
                        if ext in MESH:
                            result["lod_hint"] |= bool(LOD.search(path.stem))
                            if not result["lod_hint"]:
                                leads.append("Check runtime or sibling LODs and projected size before simplification.")
                            if any(value for k,value in result.items() if "_without_" in k):
                                leads.append("Check intended shading, materials, UVs and runtime attribute generation.")
                            if result.get("skins") or result.get("animation_clips"):
                                leads.append("Use a rig-aware pipeline and compare poses. Skip static decimation.")
                        checks = apply_rules(result, rules.get(rel, {}))
                        if any(v != "within" for v in checks.values()):
                            leads.append("Review project thresholds, import settings and missing measurements.")
                        rows.append(dict(path=rel, bytes=len(raw), sha256=digest, checks=checks,
                                         asset_kind="mesh" if ext in MESH else "texture",
                                         suggestions=leads, **result))
                    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError,
                            OverflowError, struct.error, RecursionError, SyntaxError) as exc:
                        skipped.append([rel, str(exc)[:180]])
        except OSError as exc:
            skipped.append([folder.relative_to(root).as_posix(), exc.strerror])
    missed = sorted(set(rules)-{r["path"] for r in rows})
    unresolved = [r["path"] for r in rows if r.get("static_inspection", {}).get("status") in ("unknown", "review")]
    report = {"assets": sorted(rows, key=lambda a:a["path"]),
            "identical_files": sorted(sorted(v) for v in seen.values() if len(v)>1),
            "coverage": {"bytes_read": nbytes+resource_budget["bytes_read"], "asset_file_bytes_read": nbytes,
                         "resource_bytes_read": resource_budget["bytes_read"],
                         "skipped_count": len(skipped), "skipped": skipped[:100],
                         "truncated": cut, "unassessed_rules": missed,
                         "unrecognized_files": sorted(set(unrecognized)-set(supporting)),
                         "supporting_files": sorted(supporting.values(), key=lambda r:r["path"]),
                         "unresolved_asset_inspections": unresolved,
                         "complete_for_supported_files": bool(rows) and not (cut or skipped or missed or unresolved)},
            "runtime_verified": False, "note": "Static leads only. Review on target hardware and compare source art."}
    if budgets is not None:
        report["budgets"] = evaluate_budgets(report, budgets)
    report["summary"] = {"supported_assets": len(rows), "meshes": sum(r["asset_kind"] == "mesh" for r in rows),
                         "textures": sum(r["asset_kind"] == "texture" for r in rows),
                         "unresolved_inspections": len(unresolved), "skipped_files": len(skipped),
                         "unrecognized_files": len(report["coverage"]["unrecognized_files"]),
                         "budget_status": report.get("budgets", {}).get("status", "not_configured"),
                         "runtime_verified": False}
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--rules", type=Path)
    parser.add_argument("--budgets", type=Path, help="explicit category and total asset budget policy")
    parser.add_argument("--fail-on-budget", action="store_true", help="exit 1 for a review/unknown budget report")
    parser.add_argument("--max-files", type=int, default=MAX_ITEMS)
    parser.add_argument("--max-total-bytes", type=int, default=MAX_TOTAL)
    args = parser.parse_args()
    try:
        policy = None
        if args.rules:
            need(stat.S_ISREG(args.rules.lstat().st_mode) and args.rules.stat().st_size <= 1048576, "invalid rules file")
            policy = json.loads(args.rules.read_text(encoding="utf-8"))
        budget_policy = None
        if args.budgets:
            need(stat.S_ISREG(args.budgets.lstat().st_mode) and args.budgets.stat().st_size <= 1048576, "invalid budget file")
            budget_policy = json.loads(args.budgets.read_text(encoding="utf-8"))
        need(not args.fail_on_budget or budget_policy is not None, "--fail-on-budget needs --budgets")
        report = audit_assets(args.root, policy, args.max_files, args.max_total_bytes, budget_policy)
        print(json.dumps(report, indent=2, allow_nan=False))
        if args.fail_on_budget and report["budgets"]["status"] != "pass":
            raise SystemExit(1)
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        parser.error(str(exc))
