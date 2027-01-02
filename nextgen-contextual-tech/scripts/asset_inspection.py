"""Bounded, local-only glTF inspection. This is not a complete glTF validator.

Unknown compressed/sparse data stays unknown. No network request, code execution,
resource conversion, source edit, runtime rendering or inferred zero buffer occurs.
"""
import base64
import binascii
import math
import os
from pathlib import Path
import re
import stat
import struct
from urllib.parse import unquote_to_bytes, urlsplit

MAX_RESOURCE = 64 * 1024**2
MAX_RESOURCES = 1024
MAX_SCALARS = 2_000_000
MAX_RECORDS = 10000
MAX_ISSUES = 100
COMPONENTS = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2),
              5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


class Unknown(ValueError):
    """Evidence cannot be assessed within supported formats or resource limits."""


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


def number(value):
    return type(value) in (float, int) and math.isfinite(value)


def array(data, key):
    value = data.get(key, [])
    need(isinstance(value, list) and len(value) <= MAX_RECORDS, "invalid or oversized " + key)
    return value


def at(values, i):
    need(type(i) is int and 0 <= i < len(values), "invalid reference")
    value = values[i]
    need(isinstance(value, dict), "expected object record")
    return value


def state(issues):
    return "review" if any(i["status"] == "review" for i in issues) else "unknown" if issues else "pass"


def issue(issues, code, location, status="review"):
    if len(issues) < MAX_ISSUES:
        issues.append({"code": str(code)[:160], "location": str(location)[:120], "status": status})


def failure(issues, exc, location):
    issue(issues, str(exc), location, "unknown" if isinstance(exc, Unknown) else "review")


def mip_estimate(width, height, block=(1, 1, 4), layers=1):
    """Logical full-chain bytes, including small block-compressed mip levels."""
    need(type(width) is type(height) is type(layers) is int and 0 < width <= 65536
         and 0 < height <= 65536 and 0 < layers <= 2048, "invalid texture dimensions")
    bw, bh, size = block
    need(all(type(v) is int and v > 0 for v in block), "invalid texture block")
    levels, total = [], 0
    while True:
        byte_count = ((width+bw-1)//bw)*((height+bh-1)//bh)*size*layers
        levels.append({"size_px": [width, height], "bytes": byte_count})
        total += byte_count
        if width == height == 1:
            break
        width, height = max(1, width//2), max(1, height//2)
    return {"levels": levels, "level_count": len(levels), "full_chain_bytes": total,
            "estimated": True, "includes_driver_alignment": False,
            "includes_render_targets_or_streaming_copies": False}


class Resources:
    def __init__(self, source_path, root, budget=None):
        self.root = Path(root).absolute() if root is not None else None
        self.source = Path(source_path).absolute() if source_path is not None else None
        self.budget = budget if budget is not None else {"remaining": MAX_RESOURCE, "bytes_read": 0, "files_read": 0}
        self.records, self.cache = [], {}

    def reserve(self, size):
        if size > MAX_RESOURCE or size > self.budget["remaining"] or self.budget["files_read"] >= MAX_RESOURCES:
            raise Unknown("resource_budget_exhausted")
        self.budget["remaining"] -= size
        self.budget["bytes_read"] += size
        self.budget["files_read"] += 1

    def local(self, uri):
        parsed = urlsplit(uri)
        if parsed.scheme or parsed.netloc:
            raise Unknown("network_or_absolute_uri_not_followed")
        need(not parsed.query and not parsed.fragment, "resource_query_or_fragment_not_supported")
        need(not re.search(r"%(?![0-9a-fA-F]{2})", uri), "invalid_percent_encoding")
        try:
            name = unquote_to_bytes(parsed.path).decode("utf-8", "strict")
        except UnicodeError as exc:
            raise ValueError("resource_uri_not_utf8") from exc
        need(name and "\x00" not in name and "\\" not in name and not name.startswith("/")
             and ":" not in name, "unsafe_resource_path")
        if self.root is None or self.source is None:
            raise Unknown("local_resource_context_missing")
        target = Path(os.path.normpath(self.source.parent / name))
        try:
            relative = target.relative_to(self.root)
        except ValueError as exc:
            raise ValueError("resource_escapes_asset_root") from exc
        need(relative.parts, "invalid_resource_path")
        key = relative.as_posix()
        if key in self.cache:
            return self.cache[key], key
        if not hasattr(os, "O_NOFOLLOW") or not os.supports_dir_fd or os.open not in os.supports_dir_fd:
            raise Unknown("secure_local_resource_open_unavailable")
        handles = []
        try:
            directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            handles.append(directory)
            for part in relative.parts[:-1]:
                directory = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                handles.append(directory)
            fd = os.open(relative.parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                need(stat.S_ISREG(info.st_mode), "resource_not_regular_file")
                self.reserve(info.st_size)
                raw = stream.read(info.st_size+1)
                after = os.fstat(stream.fileno())
                need(len(raw) == info.st_size == after.st_size and after.st_mtime_ns == info.st_mtime_ns,
                     "resource_changed_during_read")
        except FileNotFoundError as exc:
            raise ValueError("missing_local_resource") from exc
        except OSError as exc:
            raise ValueError("resource_unreadable_or_symlink") from exc
        finally:
            for handle in reversed(handles):
                os.close(handle)
        self.cache[key] = raw
        return raw, key

    def read(self, uri, kind, i):
        record = {"kind": kind, "index": i, "status": "pass"}
        try:
            need(isinstance(uri, str) and uri, "invalid_resource_uri")
            if uri.startswith("data:"):
                header, comma, encoded = uri.partition(",")
                need(comma and header in {
                    "data:application/octet-stream;base64", "data:application/gltf-buffer;base64",
                    "data:image/png;base64", "data:image/jpeg;base64", "data:image/webp;base64",
                    "data:image/ktx2;base64"}, "unsupported_data_uri")
                if len(encoded) > (MAX_RESOURCE+2)//3*4:
                    raise Unknown("resource_budget_exhausted")
                self.reserve((len(encoded)+3)//4*3)
                try:
                    raw = base64.b64decode(encoded, validate=True)
                except (ValueError, binascii.Error) as exc:
                    raise ValueError("invalid_base64_resource") from exc
                padding_charge = (len(encoded)+3)//4*3-len(raw)
                self.budget["remaining"] += padding_charge
                self.budget["bytes_read"] -= padding_charge
                record["storage"] = "data_uri"
            else:
                need(len(uri) <= 8192, "resource_uri_too_long")
                raw, relative = self.local(uri)
                record.update(storage="external_local", path=relative)
            record["bytes"] = len(raw)
            return raw
        except (ValueError, OSError) as exc:
            record.update(status="unknown" if isinstance(exc, Unknown) else "review", reason=str(exc))
            raise
        finally:
            self.records.append(record)


class Accessors:
    def __init__(self, data, payload, resources):
        self.data, self.resources = data, resources
        self.accessors, self.views = array(data, "accessors"), array(data, "bufferViews")
        self.buffers, self.cache, self.used = [], {}, 0
        self.issues = []
        for i, record in enumerate(array(data, "buffers")):
            try:
                need(isinstance(record, dict), "invalid_buffer_record")
                size = record.get("byteLength")
                need(type(size) is int and 0 < size <= MAX_RESOURCE, "invalid_buffer_length")
                if "uri" in record:
                    raw = resources.read(record["uri"], "buffer", i)
                elif i == 0 and payload is not None:
                    raw = payload
                else:
                    raise Unknown("buffer_payload_unavailable")
                need(len(raw) >= size, "buffer_shorter_than_declared_length")
                if "uri" not in record:
                    need(len(raw)-size <= 3, "excess_glb_buffer_padding")
                self.buffers.append(memoryview(raw)[:size])
            except (ValueError, OSError) as exc:
                self.buffers.append(exc)
                failure(self.issues, exc, f"buffer:{i}")

    def view(self, i):
        view = at(self.views, i)
        if "EXT_meshopt_compression" in view.get("extensions", {}):
            raise Unknown("meshopt_buffer_view_not_decoded")
        index = view.get("buffer")
        need(type(index) is int and 0 <= index < len(self.buffers), "invalid_buffer_reference")
        raw = self.buffers[index]
        if isinstance(raw, Exception):
            raise raw
        offset, length = view.get("byteOffset", 0), view.get("byteLength")
        need(type(offset) is type(length) is int and offset >= 0 and length > 0
             and offset+length <= len(raw), "buffer_view_out_of_range")
        return raw[offset:offset+length], view

    def decode(self, i):
        if type(i) is int and i in self.cache:
            result = self.cache[i]
            if isinstance(result, Exception):
                raise result
            return result
        try:
            a = at(self.accessors, i)
            if "sparse" in a:
                raise Unknown("sparse_accessor_not_decoded")
            if "bufferView" not in a:
                raise Unknown("accessor_has_no_readable_buffer_view")
            component, kind, count = a.get("componentType"), a.get("type"), a.get("count")
            need(component in COMPONENTS and type(component) is int, "invalid_component_type")
            if kind not in WIDTHS:
                raise Unknown("accessor_shape_not_decoded")
            need(type(count) is int and 0 < count <= 2**32-1, "invalid_accessor_count")
            code, size = COMPONENTS[component]
            width = WIDTHS[kind]
            if count*width + self.used > MAX_SCALARS:
                raise Unknown("accessor_scalar_budget_exhausted")
            raw, view = self.view(a["bufferView"])
            stride, offset = view.get("byteStride", size*width), a.get("byteOffset", 0)
            need(type(offset) is int and offset >= 0 and offset % size == 0, "accessor_offset_misaligned")
            need(type(stride) is int and stride >= size*width and stride % size == 0, "invalid_accessor_stride")
            if "byteStride" in view:
                need(4 <= stride <= 252 and stride % 4 == 0, "invalid_buffer_view_stride")
            need((view.get("byteOffset", 0)+offset) % size == 0, "accessor_absolute_offset_misaligned")
            need(offset+(count-1)*stride+size*width <= len(raw), "accessor_out_of_buffer_view")
            normalized = a.get("normalized", False)
            need(type(normalized) is bool and (not normalized or component in (5120, 5121, 5122, 5123)),
                 "invalid_normalized_component")
            unpack = struct.Struct("<" + code*width).unpack_from
            result = [unpack(raw, offset+n*stride) for n in range(count)]
            self.used += count*width
            if normalized:
                denominator = {5120: 127, 5121: 255, 5122: 32767, 5123: 65535}[component]
                result = [tuple(max(-1., v/denominator) for v in row) for row in result]
            self.cache[i] = result
            return result
        except (ValueError, struct.error) as exc:
            if type(i) is int:
                self.cache[i] = exc
            raise


def geometry(data, reader):
    issues, rows, bounds, visits = [], [], {}, 0
    for m, mesh in enumerate(array(data, "meshes")):
        need(isinstance(mesh, dict), "invalid_mesh_record")
        for p, primitive in enumerate(array(mesh, "primitives")):
            if len(rows) >= MAX_RECORDS:
                issue(issues, "primitive_count_budget_exhausted", "meshes", "unknown")
                return {"status": state(issues), "primitives": rows, "issues": issues}, bounds
            location = f"mesh:{m}/primitive:{p}"
            row = {"mesh": m, "primitive": p, "positions_checked": 0, "indices_checked": 0}
            local = []
            try:
                need(isinstance(primitive, dict), "invalid_primitive")
                if "KHR_draco_mesh_compression" in primitive.get("extensions", {}):
                    raise Unknown("draco_primitive_not_decoded")
                a = at(reader.accessors, primitive.get("attributes", {}).get("POSITION"))
                need(a.get("type") == "VEC3", "position_must_be_vec3")
                need(a.get("componentType") == 5126 or "KHR_mesh_quantization" in data.get("extensionsUsed", []),
                     "integer_positions_need_mesh_quantization")
                positions = reader.decode(primitive["attributes"]["POSITION"])
                visits += len(positions)*3
                if visits > MAX_SCALARS:
                    raise Unknown("geometry_value_visit_budget_exhausted")
                need(all(number(x) for v in positions for x in v), "non_finite_position")
                row["positions_checked"] = len(positions)
                lo = [min(v[i] for v in positions) for i in range(3)]
                hi = [max(v[i] for v in positions) for i in range(3)]
                row["actual_bounds"] = bounds[(m, p)] = {"min": lo, "max": hi, "source": "decoded_positions"}
                if "min" not in a or "max" not in a:
                    issue(local, "position_accessor_bounds_missing", location)
                elif a.get("componentType") == 5126:
                    declared = a["min"]+a["max"]
                    need(len(declared) == 6 and all(number(v) for v in declared), "invalid_position_bounds")
                    if any(not math.isclose(x, y, rel_tol=1e-5, abs_tol=1e-6) for x, y in zip(lo+hi, declared)):
                        issue(local, "declared_position_bounds_disagree_with_data", location)
                if "indices" in primitive:
                    indices = at(reader.accessors, primitive["indices"])
                    need(indices.get("type") == "SCALAR" and indices.get("componentType") in (5121, 5123, 5125)
                         and not indices.get("normalized", False), "invalid_index_accessor_type")
                    values = reader.decode(primitive["indices"])
                    visits += len(values)
                    if visits > MAX_SCALARS:
                        raise Unknown("geometry_value_visit_budget_exhausted")
                    need(all(0 <= v[0] < len(positions) for v in values), "mesh_index_out_of_vertex_range")
                    row["indices_checked"] = len(values)
            except (ValueError, KeyError, TypeError) as exc:
                failure(local, exc, location)
            if (m, p) not in bounds:
                try:
                    a = at(reader.accessors, primitive.get("attributes", {}).get("POSITION"))
                    lo, hi = a["min"], a["max"]
                    if len(lo) == len(hi) == 3 and all(number(v) for v in lo+hi) and all(x <= y for x, y in zip(lo, hi)):
                        bounds[(m, p)] = {"min": lo, "max": hi, "source": "declared_accessor_bounds"}
                except (ValueError, TypeError, KeyError, AttributeError):
                    pass
            row.update(status=state(local), issues=local)
            rows.append(row)
            for entry in local:
                issue(issues, entry["code"], entry["location"], entry["status"])
    return {"status": state(issues), "primitives": rows, "issues": issues,
            "scope": "Base POSITION and index buffers; no morph, skin or compression decoding."}, bounds


IDENTITY = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)


def multiply(a, b):
    return tuple(sum(a[k*4+r]*b[c*4+k] for k in range(4)) for c in range(4) for r in range(4))


def local_matrix(node):
    if "matrix" in node:
        need(not any(k in node for k in ("translation", "rotation", "scale")), "matrix_and_trs_both_present")
        m = node["matrix"]
        need(isinstance(m, list) and len(m) == 16 and all(number(v) for v in m), "invalid_node_matrix")
        need(all(math.isclose(m[i], v, abs_tol=1e-8) for i, v in ((3, 0), (7, 0), (11, 0), (15, 1))),
             "non_affine_node_matrix")
        return tuple(m)
    t, s, q = node.get("translation", [0, 0, 0]), node.get("scale", [1, 1, 1]), node.get("rotation", [0, 0, 0, 1])
    need(all(isinstance(v, list) and len(v) == n and all(number(x) for x in v) for v, n in ((t, 3), (s, 3), (q, 4))),
         "invalid_node_trs")
    need(math.isclose(sum(v*v for v in q), 1., abs_tol=1e-3), "node_quaternion_not_unit_length")
    x, y, z, w = q
    # Column-major T*R*S, matching glTF. Negative scale is retained.
    return ((1-2*(y*y+z*z))*s[0], 2*(x*y+z*w)*s[0], 2*(x*z-y*w)*s[0], 0.,
            2*(x*y-z*w)*s[1], (1-2*(x*x+z*z))*s[1], 2*(y*z+x*w)*s[1], 0.,
            2*(x*z+y*w)*s[2], 2*(y*z-x*w)*s[2], (1-2*(x*x+y*y))*s[2], 0., *t, 1.)


def determinant(m):
    return m[0]*(m[5]*m[10]-m[9]*m[6])-m[4]*(m[1]*m[10]-m[9]*m[2])+m[8]*(m[1]*m[6]-m[5]*m[2])


def world_bounds(data, primitive_bounds):
    issues, matrices, children = [], [], []
    nodes, meshes = array(data, "nodes"), array(data, "meshes")
    parents = [0]*len(nodes)
    for i, node in enumerate(nodes):
        try:
            need(isinstance(node, dict), "invalid_node")
            child = array(node, "children")
            need(len(set(child)) == len(child), "duplicate_child_node")
            for index in child:
                at(nodes, index)
                parents[index] += 1
            children.append(child)
            matrices.append(local_matrix(node))
            if "mesh" in node:
                at(meshes, node["mesh"])
        except (ValueError, TypeError) as exc:
            failure(issues, exc, f"node:{i}")
            if len(children) <= i:
                children.append([])
            if len(matrices) <= i:
                matrices.append(None)
    if any(v > 1 for v in parents):
        issue(issues, "node_has_multiple_parents", "nodes")
    colors, cycle = [0]*len(nodes), False
    for start in range(len(nodes)):
        if colors[start]:
            continue
        pending = [(start, False)]
        while pending:
            i, leave = pending.pop()
            if leave:
                colors[i] = 2
            elif colors[i] == 1:
                cycle = True
            elif colors[i] == 0:
                colors[i] = 1
                pending.append((i, True))
                for child in reversed(children[i]):
                    pending.append((child, False))
    if cycle:
        issue(issues, "node_cycle", "nodes")
    scenes, reports, point_count = array(data, "scenes"), [], 0
    if not scenes:
        issue(issues, "no_declared_scene", "scenes", "unknown")
    for s, scene in enumerate(scenes[:128]):
        local, points, visited, reflected, sources = [], [], set(), 0, set()
        instances = 0
        try:
            roots = array(scene, "nodes")
            need(len(set(roots)) == len(roots), "duplicate_scene_root")
            for root in roots:
                at(nodes, root)
                need(parents[root] == 0, "scene_root_has_parent")
            if cycle:
                raise ValueError("bounds_unavailable_for_cyclic_graph")
            pending = [(i, IDENTITY) for i in roots]
            visits = 0
            while pending:
                i, parent = pending.pop()
                visits += 1
                if visits > MAX_RECORDS:
                    raise Unknown("scene_traversal_budget_exhausted")
                visited.add(i)
                need(matrices[i] is not None, "invalid_transform_in_scene")
                world = multiply(parent, matrices[i])
                need(all(number(v) for v in world), "non_finite_world_transform")
                reflected += determinant(world) < 0
                node = nodes[i]
                if "mesh" in node:
                    instances += 1
                    for p, _ in enumerate(array(at(meshes, node["mesh"]), "primitives")):
                        box = primitive_bounds.get((node["mesh"], p))
                        if box is None:
                            issue(local, "primitive_bounds_unavailable", f"node:{i}/primitive:{p}", "unknown")
                            continue
                        sources.add(box["source"])
                        if box["source"] != "decoded_positions":
                            issue(local, "world_bounds_use_unverified_accessor_metadata", f"node:{i}/primitive:{p}", "unknown")
                        for mask in range(8):
                            point_count += 1
                            if point_count > MAX_SCALARS//3:
                                raise Unknown("scene_bounds_point_budget_exhausted")
                            point = [box["max" if mask & (1 << axis) else "min"][axis] for axis in range(3)]
                            transformed = [sum(world[k*4+r]*point[k] for k in range(3))+world[12+r] for r in range(3)]
                            need(all(number(v) for v in transformed), "non_finite_world_bound")
                            points.append(transformed)
                pending.extend((child, world) for child in children[i])
            if not points:
                issue(local, "no_mesh_bounds_in_scene", f"scene:{s}", "unknown")
        except (ValueError, TypeError) as exc:
            failure(local, exc, f"scene:{s}")
            points = []
        box = None
        if points:
            lo, hi = [min(v[i] for v in points) for i in range(3)], [max(v[i] for v in points) for i in range(3)]
            box = {"min": lo, "max": hi, "extent": [b-a for a, b in zip(lo, hi)]}
        reports.append({"scene": s, "bounds": box, "status": state(local), "issues": local,
                        "mesh_instances": instances, "nodes_visited": len(visited),
                        "negative_determinant_nodes": reflected, "bounds_sources": sorted(sources)})
        for entry in local:
            issue(issues, entry["code"], entry["location"], entry["status"])
    if len(scenes) > 128:
        issue(issues, "scene_count_budget_exhausted", "scenes", "unknown")
    chosen = data.get("scene")
    selected = None
    if chosen is not None:
        try:
            at(scenes, chosen)
            if chosen < len(reports):
                selected = reports[chosen]["bounds"]
        except ValueError as exc:
            failure(issues, exc, "default_scene")
    elif scenes:
        issue(issues, "no_default_scene_selected", "scene", "unknown")
    return {"status": state(issues), "bounds": selected, "default_scene": chosen, "scenes": reports,
            "issues": issues, "node_count": len(nodes), "has_cycle": cycle,
            "scope": "Default-pose transformed base POSITION envelopes, per declared scene. "
                     "No skinning, morph weights, animation, camera clipping or runtime culling."}


def textures(data, reader, resources, image_reader):
    rows, issues = [], []
    images = array(data, "images")
    for i, record in enumerate(images[:128]):
        row = {"id": i, "status": "pass"}
        try:
            need(isinstance(record, dict) and ("uri" in record) != ("bufferView" in record), "invalid_image_source")
            if "uri" in record:
                raw = resources.read(record["uri"], "image", i)
                source = resources.records[-1]
                row["storage"] = source["storage"]
                if "path" in source:
                    row["path"] = source["path"]
            else:
                raw, _ = reader.view(record["bufferView"])
                row["storage"] = "buffer_view"
            row.update(image_reader(raw))
        except (ValueError, OSError, TypeError) as exc:
            row.update(status="unknown", reason=str(exc)[:160])
            issue(issues, str(exc), f"image:{i}", "unknown")
        rows.append(row)
    if len(images) > 128:
        issue(issues, "image_count_budget_exhausted", "images", "unknown")
    return {"status": state(issues), "images": rows, "declared_images": len(images),
            "images_measured": sum(r["status"] == "pass" for r in rows), "issues": issues,
            "memory_scope": "Logical full mip-chain estimates per image; GPU allocation is not measured."}


def material_usage(data, texture_report):
    issues, usages, images_used = [], [], {}
    textures_list, images = array(data, "textures"), array(data, "images")
    metadata = {r["id"]: r for r in texture_report["images"]}
    core = (("baseColorTexture", "srgb", "pbrMetallicRoughness"),
            ("metallicRoughnessTexture", "linear", "pbrMetallicRoughness"),
            ("normalTexture", "linear", None), ("occlusionTexture", "linear", None),
            ("emissiveTexture", "srgb", None))
    extension_roles = {
        "KHR_materials_clearcoat": (("clearcoatTexture", "linear"), ("clearcoatRoughnessTexture", "linear"), ("clearcoatNormalTexture", "linear")),
        "KHR_materials_transmission": (("transmissionTexture", "linear"),),
        "KHR_materials_volume": (("thicknessTexture", "linear"),),
        "KHR_materials_sheen": (("sheenColorTexture", "srgb"), ("sheenRoughnessTexture", "linear")),
        "KHR_materials_specular": (("specularTexture", "linear"), ("specularColorTexture", "srgb")),
        "KHR_materials_pbrSpecularGlossiness": (("diffuseTexture", "srgb"), ("specularGlossinessTexture", "srgb")),
    }
    for m, material in enumerate(array(data, "materials")):
        try:
            need(isinstance(material, dict), "invalid_material")
            alpha = material.get("alphaMode", "OPAQUE")
            need(alpha in ("OPAQUE", "MASK", "BLEND"), "invalid_material_alpha_mode")
            pbr = material.get("pbrMetallicRoughness", {})
            factor = pbr.get("baseColorFactor", [1, 1, 1, 1])
            need(isinstance(factor, list) and len(factor) == 4 and all(number(v) and 0 <= v <= 1 for v in factor),
                 "invalid_base_color_factor")
            if alpha == "OPAQUE" and factor[3] < 1:
                issue(issues, "opaque_material_ignores_base_color_alpha", f"material:{m}")
            if "alphaCutoff" in material:
                need(number(material["alphaCutoff"]) and material["alphaCutoff"] >= 0, "invalid_alpha_cutoff")
                if alpha != "MASK":
                    issue(issues, "alpha_cutoff_has_no_effect_outside_mask_mode", f"material:{m}")
            slots = [(name, transfer, material.get(parent, {}) if parent else material) for name, transfer, parent in core]
            for extension, parameters in material.get("extensions", {}).items():
                if extension in extension_roles:
                    slots.extend((name, transfer, parameters) for name, transfer in extension_roles[extension])
                elif extension != "KHR_materials_unlit" and any("texture" in k.lower() for k in parameters):
                    issue(issues, "extension_texture_roles_not_inspected", f"material:{m}/{extension}", "unknown")
            for name, transfer, container in slots:
                if name not in container:
                    continue
                info = container[name]
                texture = at(textures_list, info.get("index"))
                source = texture.get("extensions", {}).get("KHR_texture_basisu", {}).get("source", texture.get("source"))
                at(images, source)
                texcoord = info.get("extensions", {}).get("KHR_texture_transform", {}).get("texCoord", info.get("texCoord", 0))
                need(type(texcoord) is int and 0 <= texcoord < 32, "invalid_texture_coordinate_set")
                usages.append({"material": m, "texture": info["index"], "image": source, "role": name,
                               "required_transfer": transfer, "texcoord": texcoord})
                images_used.setdefault(source, set()).add(transfer)
                meta = metadata.get(source, {})
                if transfer == "linear" and meta.get("source_transfer") == "srgb":
                    issue(issues, "linear_role_requires_ignoring_image_srgb_tag", f"material:{m}/{name}")
                alpha_range = meta.get("alpha_range")
                if name == "baseColorTexture" and alpha == "OPAQUE" and alpha_range and alpha_range[0] < 255:
                    issue(issues, "opaque_material_ignores_texture_transparency", f"material:{m}/{name}")
        except (ValueError, TypeError, AttributeError) as exc:
            failure(issues, exc, f"material:{m}")
    for source, roles in images_used.items():
        if len(roles) > 1:
            issue(issues, "image_used_for_both_srgb_and_linear_roles", f"image:{source}")
    by_material = {}
    for usage in usages:
        by_material.setdefault(usage["material"], []).append(usage)
    for m, mesh in enumerate(array(data, "meshes")):
        for p, primitive in enumerate(array(mesh, "primitives")):
            for usage in by_material.get(primitive.get("material"), []):
                if "TEXCOORD_"+str(usage["texcoord"]) not in primitive.get("attributes", {}):
                    issue(issues, "used_texture_coordinate_set_missing", f"mesh:{m}/primitive:{p}")
    return {"status": state(issues), "usages": usages, "issues": issues,
            "scope": "Core slots and listed material extensions. Review transfer/alpha intent in the importer. "
                     "Unlit and stylized assets do not require metallic/roughness maps."}


def skin_integrity(data, reader):
    issues, bindings, checked, vertex_visits = [], [], 0, 0
    skins, nodes, meshes = array(data, "skins"), array(data, "nodes"), array(data, "meshes")
    valid_joints = {}
    for s, skin in enumerate(skins):
        try:
            joints = array(skin, "joints")
            need(joints and len(set(joints)) == len(joints), "invalid_or_duplicate_skin_joints")
            for joint in joints:
                at(nodes, joint)
            if "skeleton" in skin:
                at(nodes, skin["skeleton"])
            valid_joints[s] = len(joints)
            if "inverseBindMatrices" in skin:
                a = at(reader.accessors, skin["inverseBindMatrices"])
                need(a.get("type") == "MAT4" and a.get("componentType") == 5126 and a.get("count", 0) >= len(joints),
                     "invalid_inverse_bind_accessor")
                values = reader.decode(skin["inverseBindMatrices"])
                need(all(number(v) for row in values for v in row), "non_finite_inverse_bind_matrix")
        except (ValueError, TypeError, AttributeError) as exc:
            failure(issues, exc, f"skin:{s}")
    for n, node in enumerate(nodes):
        if "skin" not in node:
            continue
        local, count = [], 0
        try:
            s = node["skin"]
            at(skins, s)
            need(s in valid_joints, "skin_joint_list_unavailable")
            mesh = at(meshes, node.get("mesh"))
            for p, primitive in enumerate(array(mesh, "primitives")):
                if "KHR_draco_mesh_compression" in primitive.get("extensions", {}):
                    raise Unknown("draco_skin_attributes_not_decoded")
                attrs = primitive.get("attributes", {})
                sets = sorted(int(k[7:]) for k in attrs if re.fullmatch(r"JOINTS_[0-9]+", k))
                weight_sets = sorted(int(k[8:]) for k in attrs if re.fullmatch(r"WEIGHTS_[0-9]+", k))
                need(sets and sets == weight_sets and sets == list(range(len(sets))) and len(sets) <= 8,
                     "joint_and_weight_sets_missing_or_mismatched")
                vertex_count = at(reader.accessors, attrs.get("POSITION"))["count"]
                if type(vertex_count) is not int or not 0 < vertex_count:
                    raise ValueError("invalid_skin_vertex_count")
                vertex_visits += vertex_count
                if vertex_visits > MAX_SCALARS//4:
                    raise Unknown("skin_vertex_budget_exhausted")
                total_weights, active_joints = [0.]*vertex_count, [set() for _ in range(vertex_count)]
                for set_id in sets:
                    ji, wi = attrs[f"JOINTS_{set_id}"], attrs[f"WEIGHTS_{set_id}"]
                    j, w = at(reader.accessors, ji), at(reader.accessors, wi)
                    need(j.get("type") == w.get("type") == "VEC4" and j.get("componentType") in (5121, 5123)
                         and not j.get("normalized", False), "invalid_joint_accessor_type")
                    need(w.get("componentType") == 5126 or (w.get("componentType") in (5121, 5123) and w.get("normalized") is True),
                         "invalid_weight_accessor_type")
                    joints, weights = reader.decode(ji), reader.decode(wi)
                    need(len(joints) == len(weights) == vertex_count, "skin_attribute_count_mismatch")
                    for v, (joint_row, weight_row) in enumerate(zip(joints, weights)):
                        need(all(0 <= x < valid_joints[s] for x in joint_row), "joint_index_out_of_skin_range")
                        need(all(number(x) and 0 <= x <= 1 for x in weight_row), "invalid_skin_weight")
                        for joint, weight in zip(joint_row, weight_row):
                            if weight > 0:
                                need(joint not in active_joints[v], "duplicate_nonzero_joint_in_vertex")
                                active_joints[v].add(joint)
                        total_weights[v] += sum(weight_row)
                need(all(math.isclose(v, 1., abs_tol=0.01) for v in total_weights), "skin_weights_do_not_sum_to_one")
                count += vertex_count
        except (ValueError, TypeError, KeyError) as exc:
            failure(local, exc, f"node:{n}/skin")
        checked += count
        bindings.append({"node": n, "vertices_checked": count, "status": state(local), "issues": local})
        for entry in local:
            issue(issues, entry["code"], entry["location"], entry["status"])
    return {"status": state(issues), "skins": len(skins), "bindings": bindings,
            "vertices_checked": checked, "weight_sum_tolerance": 0.01, "issues": issues,
            "scope": "Stored joints, inverse binds and base vertex weights; no deformation or pose proof."}


def animation_integrity(data, reader):
    issues, clips, value_visits = [], [], 0
    nodes, meshes = array(data, "nodes"), array(data, "meshes")
    for a, animation in enumerate(array(data, "animations")):
        local, valid, channels_checked, times_checked = [], {}, 0, 0
        try:
            samplers, channels = array(animation, "samplers"), array(animation, "channels")
            need(samplers and channels, "animation_needs_samplers_and_channels")
            for s, sampler in enumerate(samplers):
                try:
                    interpolation = sampler.get("interpolation", "LINEAR")
                    need(interpolation in ("LINEAR", "STEP", "CUBICSPLINE"), "unsupported_animation_interpolation")
                    inp = at(reader.accessors, sampler.get("input"))
                    out = at(reader.accessors, sampler.get("output"))
                    need(inp.get("type") == "SCALAR" and inp.get("componentType") == 5126
                         and out.get("componentType") == 5126, "invalid_animation_accessor_type")
                    times, values = reader.decode(sampler["input"]), reader.decode(sampler["output"])
                    value_visits += len(times)+len(values)*(len(values[0]) if values else 0)
                    if value_visits > MAX_SCALARS:
                        raise Unknown("animation_value_visit_budget_exhausted")
                    need(all(number(v[0]) and v[0] >= 0 for v in times)
                         and all(x[0] < y[0] for x, y in zip(times, times[1:])), "animation_times_not_strictly_increasing")
                    need(all(number(v) for row in values for v in row), "non_finite_animation_output")
                    if interpolation == "CUBICSPLINE":
                        need(len(times) >= 2, "cubic_spline_needs_two_keys")
                    valid[s] = (len(times), values, out, interpolation)
                    times_checked += len(times)
                except (ValueError, TypeError, KeyError) as exc:
                    failure(local, exc, f"animation:{a}/sampler:{s}")
            targets = set()
            for c, channel in enumerate(channels):
                try:
                    sampler = channel.get("sampler")
                    at(samplers, sampler)
                    target = channel.get("target", {})
                    if "KHR_animation_pointer" in target.get("extensions", {}):
                        raise Unknown("animation_pointer_not_inspected")
                    node, path = at(nodes, target.get("node")), target.get("path")
                    need(path in ("translation", "rotation", "scale", "weights"), "invalid_animation_target_path")
                    target_key = (target["node"], path)
                    need(target_key not in targets, "duplicate_animation_target")
                    targets.add(target_key)
                    need("matrix" not in node or path == "weights", "animated_trs_node_has_matrix")
                    if sampler not in valid:
                        raise Unknown("animation_sampler_unavailable")
                    keys, values, out, interp = valid[sampler]
                    factor = 3 if interp == "CUBICSPLINE" else 1
                    multiplier = 1
                    expected_type = "VEC4" if path == "rotation" else "VEC3"
                    if path == "weights":
                        mesh = at(meshes, node.get("mesh"))
                        counts = {len(array(p, "targets")) for p in array(mesh, "primitives")}
                        need(len(counts) == 1 and next(iter(counts)) > 0, "morph_animation_target_count_unavailable")
                        multiplier, expected_type = next(iter(counts)), "SCALAR"
                    need(out.get("type") == expected_type and len(values) == keys*factor*multiplier,
                         "animation_output_shape_or_count_mismatch")
                    if path == "rotation":
                        rotations = values[1::3] if interp == "CUBICSPLINE" else values
                        value_visits += len(rotations)*4
                        if value_visits > MAX_SCALARS:
                            raise Unknown("animation_value_visit_budget_exhausted")
                        need(all(math.isclose(sum(v*v for v in q), 1., abs_tol=0.01) for q in rotations),
                             "animation_rotation_not_unit_quaternion")
                    channels_checked += 1
                except (ValueError, TypeError, KeyError) as exc:
                    failure(local, exc, f"animation:{a}/channel:{c}")
        except (ValueError, TypeError, AttributeError) as exc:
            failure(local, exc, f"animation:{a}")
        clips.append({"animation": a, "status": state(local), "key_times_checked": times_checked,
                      "channels_checked": channels_checked, "issues": local})
        for entry in local:
            issue(issues, entry["code"], entry["location"], entry["status"])
    return {"status": state(issues), "clips": clips, "issues": issues,
            "scope": "Core sampler/channel storage, finite values and key times; animation is not rendered."}


def inspect_document(data, payload, image_reader, source_path=None, asset_root=None, resource_budget=None):
    resources = Resources(source_path, asset_root, resource_budget)
    reader = Accessors(data, payload, resources)
    mesh_report, bounds = geometry(data, reader)
    texture_report = textures(data, reader, resources, image_reader)
    reports = {"geometry_integrity": mesh_report, "world_bounds": world_bounds(data, bounds),
               "texture_inventory": texture_report, "material_usage": material_usage(data, texture_report),
               "skin_integrity": skin_integrity(data, reader), "animation_integrity": animation_integrity(data, reader)}
    resource_issues = list(reader.issues)
    for row in resources.records:
        if row["status"] != "pass":
            issue(resource_issues, row["reason"], f"{row['kind']}:{row['index']}", row["status"])
    reports["resource_validation"] = {"status": state(resource_issues), "resources": resources.records,
                                      "issues": resource_issues, "network_accessed": False,
                                      "external_bytes_read": sum(len(v) for v in resources.cache.values()),
                                      "scope": "Declared local resources under the explicit root; symlinks are refused."}
    statuses = [value["status"] for value in reports.values()]
    reports["static_inspection"] = {"status": "review" if "review" in statuses else "unknown" if "unknown" in statuses else "pass",
                                    "decoded_scalars": reader.used, "complete_gltf_validation": False,
                                    "runtime_verified": False}
    return reports
