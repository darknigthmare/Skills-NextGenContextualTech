"""Independent tiny geometry fixtures for asset enhancements 11–20.

No downloaded assets or source-project writes. Values are chosen so the expected
bounds, mip bytes, weight sums, key times and budget totals can be calculated by hand.
"""
import base64
import copy
import importlib.util
import io
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "nextgen-contextual-tech" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from audit_assets import audit_assets, gltf, image
from asset_inspection import mip_estimate
from lod_tools import compare_chain, plan, select_level

POINTS = [(0., 0., 0.), (2., 0., 0.), (0., 3., 0.)]
QUAD = b"v 0 0 0\nv 2 0 0\nv 2 3 0\nv 0 3 0\nusemtl stone\nf 1 2 3 4\n"
TRIANGLE = QUAD.replace(b"f 1 2 3 4", b"f 1 2 4")


class Fixture:
    def __init__(self):
        self.payload = bytearray()
        self.doc = {"asset": {"version": "2.0"}, "accessors": [], "bufferViews": [],
                    "meshes": [{"primitives": []}], "nodes": [{"mesh": 0}], "scenes": [{"nodes": [0]}], "scene": 0}
        position = self.add(POINTS, "VEC3", 5126, bounds=True)
        indices = self.add([(0,), (1,), (2,)], "SCALAR", 5123)
        self.doc["meshes"][0]["primitives"] = [{"attributes": {"POSITION": position}, "indices": indices}]

    def add(self, rows, shape, component, bounds=False, normalized=False):
        code = {5121: "B", 5123: "H", 5126: "f"}[component]
        self.payload.extend(b"\0"*(-len(self.payload)%4))
        offset = len(self.payload)
        packed = b"".join(struct.pack("<"+code*len(row), *row) for row in rows)
        self.payload.extend(packed)
        view = len(self.doc["bufferViews"])
        self.doc["bufferViews"].append({"buffer": 0, "byteOffset": offset, "byteLength": len(packed)})
        a = {"bufferView": view, "count": len(rows), "componentType": component, "type": shape}
        if normalized:
            a["normalized"] = True
        if bounds:
            a.update(min=[min(r[i] for r in rows) for i in range(len(rows[0]))],
                     max=[max(r[i] for r in rows) for i in range(len(rows[0]))])
        self.doc["accessors"].append(a)
        return len(self.doc["accessors"])-1

    def bytes(self, uri=None):
        self.doc["buffers"] = [{"byteLength": len(self.payload),
                                "uri": uri or "data:application/octet-stream;base64,"+base64.b64encode(self.payload).decode()}]
        return json.dumps(self.doc, allow_nan=False).encode()

    def inspect(self):
        return gltf(self.bytes(), False)

    def skin(self, joints=None, weights=None):
        self.doc["nodes"].extend([{}, {}])
        self.doc["scenes"][0]["nodes"] = [0, 1, 2]
        self.doc["nodes"][0]["skin"] = 0
        self.doc["skins"] = [{"joints": [1, 2]}]
        attrs = self.doc["meshes"][0]["primitives"][0]["attributes"]
        attrs["JOINTS_0"] = self.add(joints or [(0, 1, 0, 0)]*3, "VEC4", 5121)
        attrs["WEIGHTS_0"] = self.add(weights or [(0.75, 0.25, 0., 0.)]*3, "VEC4", 5126)
        return self

    def animation(self, times=(0., 1., 2.), interpolation="LINEAR", output=None, path="translation"):
        inp = self.add([(t,) for t in times], "SCALAR", 5126, bounds=True)
        shape = "VEC4" if path == "rotation" else "VEC3"
        values = output or [(0., float(i), 0.) for i in range(len(times))]
        out = self.add(values, shape, 5126)
        self.doc["animations"] = [{"samplers": [{"input": inp, "output": out, "interpolation": interpolation}],
                                   "channels": [{"sampler": 0, "target": {"node": 0, "path": path}}]}]
        return self


def codes(section):
    return {entry["code"] for entry in section["issues"]}


class AssetContext(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_external_buffer_is_read_and_accounted_once_as_supporting_file(self):
        f = Fixture()
        (self.root/"model.gltf").write_bytes(f.bytes("mesh%20data.bin"))
        (self.root/"mesh data.bin").write_bytes(f.payload)
        report = audit_assets(self.root)
        row = report["assets"][0]
        self.assertEqual(row["resource_validation"]["status"], "pass")
        self.assertEqual(row["geometry_integrity"]["primitives"][0]["indices_checked"], 3)
        self.assertEqual(report["coverage"]["supporting_files"], [{"path": "mesh data.bin", "bytes": len(f.payload)}])
        self.assertEqual(report["coverage"]["unrecognized_files"], [])
        self.assertTrue(report["coverage"]["complete_for_supported_files"])

    def test_missing_and_remote_resources_cannot_pass(self):
        for uri, status, code in (("missing.bin", "review", "missing_local_resource"),
                                  ("https://example.invalid/x.bin", "unknown", "network_or_absolute_uri_not_followed")):
            with self.subTest(uri=uri):
                f = Fixture()
                (self.root/"model.gltf").write_bytes(f.bytes(uri))
                report = audit_assets(self.root)
                resource = report["assets"][0]["resource_validation"]
                self.assertEqual(resource["status"], status)
                self.assertIn(code, codes(resource))
                self.assertFalse(resource["network_accessed"])
                self.assertFalse(report["coverage"]["complete_for_supported_files"])

    def test_escape_and_symlink_are_rejected_without_reading_target(self):
        f = Fixture()
        outside = self.root/"outside.bin"
        outside.write_bytes(f.payload)
        assets = self.root/"assets"
        assets.mkdir()
        (assets/"linked.bin").symlink_to(outside)
        for uri, code in (("../outside.bin", "resource_escapes_asset_root"),
                          ("%2e%2e/outside.bin", "resource_escapes_asset_root"),
                          ("linked.bin", "resource_unreadable_or_symlink")):
            with self.subTest(uri=uri):
                result = gltf(f.bytes(uri), False, assets/"model.gltf", assets)
                self.assertIn(code, codes(result["resource_validation"]))
                self.assertEqual(result["resource_validation"]["external_bytes_read"], 0)
        (assets/"directory").symlink_to(self.root, target_is_directory=True)
        result = gltf(f.bytes("directory/outside.bin"), False, assets/"model.gltf", assets)
        self.assertIn("resource_unreadable_or_symlink", codes(result["resource_validation"]))

    def test_legitimate_parent_path_inside_explicit_root(self):
        f = Fixture()
        models = self.root/"models"
        models.mkdir()
        (self.root/"mesh.bin").write_bytes(f.payload)
        result = gltf(f.bytes("../mesh.bin"), False, models/"model.gltf", self.root)
        self.assertEqual(result["geometry_integrity"]["status"], "pass")

    def test_resource_budget_and_short_buffer_are_explicit(self):
        f = Fixture()
        budget = {"remaining": 5, "bytes_read": 0, "files_read": 0}
        report = gltf(f.bytes(), False, resource_budget=budget)
        self.assertIn("resource_budget_exhausted", codes(report["resource_validation"]))
        (self.root/"tiny.bin").write_bytes(b"abc")
        report = gltf(f.bytes("tiny.bin"), False, self.root/"model.gltf", self.root)
        self.assertIn("buffer_shorter_than_declared_length", codes(report["resource_validation"]))


class GeometryAndTransforms(unittest.TestCase):
    def test_binary_positions_and_indices(self):
        report = Fixture().inspect()
        section = report["geometry_integrity"]
        self.assertEqual(section["status"], "pass")
        self.assertEqual(section["primitives"][0]["actual_bounds"],
                         {"min": [0, 0, 0], "max": [2, 3, 0], "source": "decoded_positions"})
        self.assertEqual(report["world_bounds"]["bounds"]["extent"], [2, 3, 0])

    def test_index_range_and_nonfinite_positions_are_detected(self):
        f = Fixture()
        offset = f.doc["bufferViews"][1]["byteOffset"]
        struct.pack_into("<H", f.payload, offset+4, 3)
        self.assertIn("mesh_index_out_of_vertex_range", codes(f.inspect()["geometry_integrity"]))
        f = Fixture()
        struct.pack_into("<f", f.payload, 0, float("nan"))
        self.assertIn("non_finite_position", codes(f.inspect()["geometry_integrity"]))

    def test_declared_bounds_do_not_hide_actual_drift(self):
        f = Fixture()
        f.doc["accessors"][0]["max"] = [200, 300, 0]
        report = f.inspect()
        self.assertIn("declared_position_bounds_disagree_with_data", codes(report["geometry_integrity"]))
        self.assertEqual(report["world_bounds"]["bounds"]["max"], [2, 3, 0])

    def test_sparse_and_compressed_payloads_stay_unknown(self):
        f = Fixture()
        f.doc["accessors"][0]["sparse"] = {"count": 1}
        self.assertEqual(f.inspect()["geometry_integrity"]["status"], "unknown")
        f = Fixture()
        f.doc["meshes"][0]["primitives"][0]["extensions"] = {"KHR_draco_mesh_compression": {}}
        self.assertEqual(f.inspect()["geometry_integrity"]["status"], "unknown")
        f = Fixture()
        f.doc["bufferViews"][0]["extensions"] = {"EXT_meshopt_compression": {}}
        self.assertEqual(f.inspect()["geometry_integrity"]["status"], "unknown")

    def test_accessor_stride_and_truncation(self):
        f = Fixture()
        f.doc["bufferViews"][0]["byteStride"] = 16
        self.assertIn("accessor_out_of_buffer_view", codes(f.inspect()["geometry_integrity"]))
        f.doc["bufferViews"][0]["byteStride"] = 13
        self.assertIn("invalid_accessor_stride", codes(f.inspect()["geometry_integrity"]))

    def test_nested_translation_and_negative_scale(self):
        f = Fixture()
        f.doc["nodes"] = [{"translation": [10, 0, 0], "scale": [-2, 1, 1], "children": [1]},
                          {"mesh": 0, "translation": [1, 2, 0]}]
        section = f.inspect()["world_bounds"]
        self.assertEqual(section["status"], "pass")
        self.assertEqual(section["bounds"], {"min": [4, 2, 0], "max": [8, 5, 0], "extent": [4, 3, 0]})
        self.assertEqual(section["scenes"][0]["negative_determinant_nodes"], 2)

    def test_quaternion_rotation_and_matrix_order(self):
        f = Fixture()
        f.doc["nodes"][0]["rotation"] = [0, 0, math.sqrt(0.5), math.sqrt(0.5)]
        box = f.inspect()["world_bounds"]["bounds"]
        for got, expected in zip(box["min"]+box["max"], [-3, 0, 0, 0, 2, 0]):
            self.assertAlmostEqual(got, expected)
        f = Fixture()
        f.doc["nodes"][0]["matrix"] = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 5, 7, 9, 1]
        self.assertEqual(f.inspect()["world_bounds"]["bounds"]["min"], [5, 7, 9])

    def test_cycles_and_ambiguous_scenes_are_not_traversed_as_valid_trees(self):
        f = Fixture()
        f.doc["nodes"] = [{"mesh": 0, "children": [1]}, {"children": [0]}]
        report = f.inspect()["world_bounds"]
        self.assertTrue(report["has_cycle"])
        self.assertEqual(report["status"], "review")
        self.assertIsNone(report["bounds"])
        f = Fixture()
        del f.doc["scene"]
        report = f.inspect()["world_bounds"]
        self.assertEqual(report["status"], "unknown")
        self.assertIsNone(report["bounds"])
        self.assertIsNotNone(report["scenes"][0]["bounds"])


@unittest.skipUnless(importlib.util.find_spec("PIL"), "Pillow is optional")
class TextureAndMaterial(unittest.TestCase):
    def png(self, size=(12, 5), alpha=False, srgb=False):
        from PIL import Image, PngImagePlugin
        image_file = io.BytesIO()
        info = PngImagePlugin.PngInfo()
        if srgb:
            info.add(b"sRGB", b"\x00")
        im = Image.new("RGBA" if alpha else "RGB", size, (255, 0, 0, 128) if alpha else (255, 0, 0))
        im.save(image_file, format="PNG", pnginfo=info)
        return image_file.getvalue()

    def test_full_mip_chain_non_power_of_two_and_small_blocks(self):
        row = image(self.png())
        self.assertEqual(row["texture_memory"]["rgba8"]["full_chain_bytes"], 304)
        self.assertEqual(row["texture_memory"]["rgba8"]["level_count"], 4)
        blocks = mip_estimate(6, 3, (4, 4, 8))
        self.assertEqual(blocks["full_chain_bytes"], 32)
        self.assertEqual([r["bytes"] for r in blocks["levels"]], [16, 8, 8])
        self.assertTrue(blocks["estimated"])

    def test_dds_compressed_mips_and_cube_faces_are_accounted(self):
        # A 4x4 DXT1 block is 8 bytes at every one of its three mip sizes.
        header = bytearray(128)
        header[:4] = b"DDS "
        for offset, value in ((4, 124), (8, 0xA1007), (12, 4), (16, 4), (20, 8), (28, 3),
                              (76, 32), (80, 4), (108, 0x401008), (112, 0xfe00)):
            struct.pack_into("<I", header, offset, value)
        header[84:88] = b"DXT1"
        row = image(bytes(header)+b"\0"*(8*3*6))
        self.assertEqual(row["texture_surface_count"], 6)
        self.assertEqual(row["texture_memory"]["declared_gpu_format"]["full_chain_bytes"], 144)
        self.assertEqual(row["texture_memory"]["rgba8"]["full_chain_bytes"], 504)
        with self.assertRaises(ValueError):
            image(bytes(header)+b"\0"*8)

    def test_alpha_and_conflicting_color_roles(self):
        f = Fixture()
        data = self.png(alpha=True, srgb=True)
        f.doc["images"] = [{"uri": "data:image/png;base64,"+base64.b64encode(data).decode()}]
        f.doc["textures"] = [{"source": 0}]
        f.doc["materials"] = [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}},
                                "normalTexture": {"index": 0}}]
        p = f.doc["meshes"][0]["primitives"][0]
        p["material"] = 0
        p["attributes"]["TEXCOORD_0"] = f.add([(0., 0.), (1., 0.), (0., 1.)], "VEC2", 5126)
        section = f.inspect()["material_usage"]
        self.assertIn("image_used_for_both_srgb_and_linear_roles", codes(section))
        self.assertIn("linear_role_requires_ignoring_image_srgb_tag", codes(section))
        self.assertIn("opaque_material_ignores_texture_transparency", codes(section))

    def test_unlit_style_does_not_require_pbr_textures(self):
        f = Fixture()
        f.doc["materials"] = [{"extensions": {"KHR_materials_unlit": {}}}]
        f.doc["meshes"][0]["primitives"][0]["material"] = 0
        self.assertEqual(f.inspect()["material_usage"]["status"], "pass")

    def test_external_image_is_inspected_under_same_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/"color.png").write_bytes(self.png())
            f = Fixture()
            f.doc["images"] = [{"uri": "color.png"}]
            result = gltf(f.bytes(), False, root/"mesh.gltf", root)
            self.assertEqual(result["texture_inventory"]["status"], "pass")
            self.assertEqual(result["texture_inventory"]["images"][0]["size_px"], [12, 5])


class RigAndAnimation(unittest.TestCase):
    def test_valid_joints_weights_and_inverse_binds(self):
        f = Fixture().skin()
        identity = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)
        f.doc["skins"][0]["inverseBindMatrices"] = f.add([identity, identity], "MAT4", 5126)
        section = f.inspect()["skin_integrity"]
        self.assertEqual(section["status"], "pass")
        self.assertEqual(section["vertices_checked"], 3)

    def test_invalid_joint_weight_sum_and_duplicate_influence(self):
        cases = [(Fixture().skin(joints=[(0, 2, 0, 0)]*3), "joint_index_out_of_skin_range"),
                 (Fixture().skin(weights=[(.25, .25, 0, 0)]*3), "skin_weights_do_not_sum_to_one"),
                 (Fixture().skin(joints=[(0, 0, 0, 0)]*3), "duplicate_nonzero_joint_in_vertex")]
        for f, expected in cases:
            with self.subTest(expected=expected):
                self.assertIn(expected, codes(f.inspect()["skin_integrity"]))

    def test_normalized_integer_weights_and_sparse_unknown(self):
        f = Fixture().skin()
        attrs = f.doc["meshes"][0]["primitives"][0]["attributes"]
        attrs["WEIGHTS_0"] = f.add([(255, 0, 0, 0)]*3, "VEC4", 5121, normalized=True)
        self.assertEqual(f.inspect()["skin_integrity"]["status"], "pass")
        f.doc["accessors"][attrs["WEIGHTS_0"]]["sparse"] = {"count": 1}
        self.assertEqual(f.inspect()["skin_integrity"]["status"], "unknown")

    def test_huge_declared_skin_arrays_stop_before_allocation(self):
        f = Fixture().skin()
        for index in f.doc["meshes"][0]["primitives"][0]["attributes"].values():
            f.doc["accessors"][index]["count"] = 2**31
        section = f.inspect()["skin_integrity"]
        self.assertEqual(section["status"], "unknown")
        self.assertIn("skin_vertex_budget_exhausted", codes(section))

    def test_animation_monotonic_time_and_output_count(self):
        section = Fixture().animation().inspect()["animation_integrity"]
        self.assertEqual(section["status"], "pass")
        self.assertEqual(section["clips"][0]["key_times_checked"], 3)
        self.assertEqual(section["clips"][0]["channels_checked"], 1)
        for times in ((0., 1., 1.), (-1., 0., 1.), (2., 1., 0.)):
            self.assertIn("animation_times_not_strictly_increasing", codes(Fixture().animation(times=times).inspect()["animation_integrity"]))
        f = Fixture().animation(output=[(0., 0., 0.)]*2)
        self.assertIn("animation_output_shape_or_count_mismatch", codes(f.inspect()["animation_integrity"]))

    def test_cubic_spline_output_multiplier_and_unit_rotations(self):
        f = Fixture().animation(interpolation="CUBICSPLINE", output=[(0., 0., 0.)]*9)
        self.assertEqual(f.inspect()["animation_integrity"]["status"], "pass")
        f = Fixture().animation(path="rotation", output=[(0., 0., 0., 1.)]*3)
        self.assertEqual(f.inspect()["animation_integrity"]["status"], "pass")
        f = Fixture().animation(path="rotation", output=[(0., 0., 0., 2.)]*3)
        self.assertIn("animation_rotation_not_unit_quaternion", codes(f.inspect()["animation_integrity"]))

    def test_duplicate_animation_channels_are_rejected(self):
        f = Fixture().animation()
        channels = f.doc["animations"][0]["channels"]
        channels.append(copy.deepcopy(channels[0]))
        self.assertIn("duplicate_animation_target", codes(f.inspect()["animation_integrity"]))


class LodAndBudgets(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.high, self.low = self.root/"high.obj", self.root/"low.obj"
        self.high.write_bytes(QUAD)
        self.low.write_bytes(TRIANGLE)

    def policy(self, limit=3):
        return {"version": 1, "categories": [{"name": "meshes", "patterns": ["*.obj"],
                                             "limits": {"max_triangles": limit, "max_materials": 2}}],
                "totals": {"max_triangles": limit, "max_files": 2}}

    def test_explicit_lod_chain_identity_and_monotonicity(self):
        report = compare_chain([self.high, self.low], asset_id="original-fixture")
        self.assertEqual(report["status"], "pass")
        self.assertEqual([r["triangles"] for r in report["levels"]], [2, 1])
        self.assertEqual(report["levels"][1]["triangle_ratio_to_first"], .5)
        self.assertEqual(compare_chain([self.high, self.low])["status"], "unknown")
        self.assertIn("detail_not_strictly_decreasing", codes(compare_chain([self.low, self.high], asset_id="x")))

    def test_lod_material_limit_and_pivot_drift(self):
        self.low.write_bytes(TRIANGLE.replace(b"v 0 0 0", b"v -1 0 0")+b"usemtl new\n")
        report = compare_chain([self.high, self.low], asset_id="x", max_materials=1)
        self.assertIn("material_count_increased", codes(report))
        self.assertIn("material_limit_exceeded", codes(report))
        self.assertIn("bounds_or_pivot_drift", codes(report))

    def test_orthographic_zoom_and_render_scale(self):
        report = plan(2, 1000, None, [100, 50], projection="orthographic", ortho_height=20,
                      render_scale=.5, category="sprite")
        self.assertEqual(report["projected_height_px"], 50)
        self.assertFalse(report["depth_changes_screen_size"])
        self.assertEqual(report["initial_level"], 1)
        self.assertAlmostEqual(report["transitions"][0]["coarsen_above_ortho_height"], 1000/90)
        self.assertNotIn("coarsen_beyond_depth", report["transitions"][0])

    def test_horizontal_fov_importance_and_clipping(self):
        report = plan(2, 1000, None, [100], hfov=90, aspect_ratio=2, importance=2,
                      near=.1, far=5, category="character")
        self.assertAlmostEqual(report["vertical_fov_degrees"], 53.13010235415598)
        self.assertEqual(report["transitions"][0]["coarsen_below_px"], 180)
        self.assertFalse(report["transitions"][0]["coarsen_depth_within_clip_range"])

    def test_projection_rejects_bad_resolutions_and_injected_bands(self):
        for kwargs in ({"render_scale": float("nan")}, {"importance": True}, {"category": "unknown"},
                       {"near": 1, "far": .1}, {"projection": "orthographic"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                plan(2, 1000, 60, [100], **kwargs)
        with self.assertRaises(ValueError):
            plan(2, 1000.5, 60, [100])
        with self.assertRaises(ValueError):
            select_level(10, 0, [{"coarsen_below_px": float("nan"), "refine_above_px": 30}])

    def test_category_and_total_budgets_are_measured(self):
        report = audit_assets(self.root, budgets=self.policy())
        self.assertEqual(report["budgets"]["status"], "pass")
        self.assertEqual(report["budgets"]["totals"]["checks"]["max_triangles"]["known_total"], 3)
        self.assertEqual(report["summary"]["budget_status"], "pass")
        self.assertEqual(audit_assets(self.root, budgets=self.policy(2))["budgets"]["status"], "review")

    def test_unknown_files_missing_categories_and_truncation_never_full_pass(self):
        (self.root/"unreadable.blend").write_bytes(b"opaque authoring file")
        report = audit_assets(self.root, budgets=self.policy())
        self.assertEqual(report["budgets"]["status"], "unknown")
        self.assertIn("unreadable.blend", report["budgets"]["unassigned_files"])
        self.assertFalse(report["budgets"]["complete_for_policy"])
        policy = self.policy()
        policy["ignore"] = ["*.blend"]
        self.assertEqual(audit_assets(self.root, budgets=policy)["budgets"]["status"], "pass")
        report = audit_assets(self.root, max_files=1, budgets=policy)
        self.assertFalse(report["budgets"]["complete_for_policy"])

    def test_unresolved_payload_prevents_budget_pass_even_with_declared_counts(self):
        f = Fixture()
        (self.root/"bad.gltf").write_bytes(f.bytes("missing.bin"))
        policy = {"version": 1, "categories": [{"name": "all", "patterns": ["*"], "limits": {"max_triangles": 100}}],
                  "totals": {"max_triangles": 100}}
        self.assertEqual(audit_assets(self.root, budgets=policy)["budgets"]["status"], "unknown")

    def test_ambiguous_categories_and_obj_texture_memory_are_unknown(self):
        policy = self.policy()
        policy["categories"].append({"name": "overlap", "patterns": ["high.*"], "limits": {"max_bytes": 1000}})
        report = audit_assets(self.root, budgets=policy)["budgets"]
        self.assertEqual(report["status"], "unknown")
        self.assertIn("high.obj", report["ambiguous_files"])
        policy = self.policy()
        policy["totals"]["max_texture_mip_bytes"] = 100000
        self.assertEqual(audit_assets(self.root, budgets=policy)["budgets"]["status"], "unknown")

    def test_cli_json_summary_and_nonzero_budget_gate(self):
        policy = self.root.parent/(self.root.name+"-policy.json")
        self.addCleanup(lambda: policy.unlink(missing_ok=True))
        policy.write_text(json.dumps(self.policy(2)))
        result = subprocess.run([sys.executable, str(SCRIPTS/"audit_assets.py"), str(self.root),
                                 "--budgets", str(policy), "--fail-on-budget"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(json.loads(result.stdout)["summary"]["budget_status"], "review")


if __name__ == "__main__":
    unittest.main()
