"""Static inventory, projected transitions and an optional native Blender round trip."""
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "nextgen-contextual-tech" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from audit_assets import audit_assets, gltf, obj
from lod_tools import plan, select_level

QUAD = b"""v 0 0 0
v 1 0 0
v 1 2 0
v 0 2 0
vt 0 0
vt 1 0
vt 1 1
vt 0 1
vn 0 0 1
usemtl stone
f -4/1/1 -3/2/1 -2/3/1 -1/4/1
"""


def gltf_json():
    return json.dumps({"asset":{"version":"2.0"},"accessors":[
        {"count":4,"min":[0,0,0],"max":[1,2,0],"type":"VEC3","componentType":5126},
        {"count":6,"type":"SCALAR","componentType":5123}],
        "meshes":[{"name":"house_LOD1","primitives":[
            {"attributes":{"POSITION":0},"indices":1,"material":0},
            {"attributes":{"POSITION":0},"mode":5},
            {"attributes":{"POSITION":0},"mode":6},
            {"attributes":{"POSITION":0},"mode":1}]}],
        "materials":[{"pbrMetallicRoughness":{}}]}).encode()


def glb(json_bytes):
    padded = json_bytes + b" "*(-len(json_bytes)%4)
    return struct.pack("<4sIII4s",b"glTF",2,20+len(padded),len(padded),b"JSON")+padded


class Inventory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_obj_dimensions_and_project_density(self):
        (self.root/"stone.obj").write_bytes(QUAD)
        result = audit_assets(self.root, {"stone.obj":{"metres_per_unit":0.5,"texture_px":[1024,512],
            "min_extent_m":1,"max_triangles":1,"min_texels_per_m":1024}})
        row = result["assets"][0]
        self.assertEqual(row["dimensions_local"], [1,2,0])
        self.assertEqual(row["materials"],1)
        self.assertEqual(row["triangles"],2)
        self.assertEqual(row["estimated_texels_per_m"],1024)
        self.assertEqual(row["checks"],{"min_extent_m":"within","max_triangles":"review","min_texels_per_m":"within"})

    def test_obj_bad_indices_and_attributes(self):
        for bad in (b"0", b"42", b"1//5", b"1/0"):
            with self.assertRaises(ValueError):
                obj(QUAD.replace(b"-4/1/1",bad))

    def test_duplicates_and_coverage(self):
        for name in ("a.obj","b.obj"):
            (self.root/name).write_bytes(QUAD)
        result = audit_assets(self.root)
        self.assertEqual(result["identical_files"],[["a.obj","b.obj"]])
        self.assertTrue(result["coverage"]["complete_for_supported_files"])
        self.assertFalse(result["runtime_verified"])
        self.assertTrue(audit_assets(self.root,max_files=1)["coverage"]["truncated"])
        self.assertTrue(audit_assets(self.root,max_total_bytes=1)["coverage"]["truncated"])

    def test_unavailable_evidence(self):
        (self.root/"bad.glb").write_bytes(b"bad")
        (self.root/"linked.obj").symlink_to(self.root/"bad.glb")
        (self.root/"model.obj").write_bytes(QUAD)
        result = audit_assets(self.root, {"model.obj":{"min_extent_m":3},"other.obj":{"max_triangles":3}})
        self.assertEqual(result["coverage"]["skipped_count"],2)
        self.assertEqual(result["coverage"]["unassessed_rules"],["other.obj"])
        self.assertEqual(result["assets"][0]["checks"]["min_extent_m"],"unknown")

    def test_gltf_metadata_and_topologies(self):
        for raw,binary in ((gltf_json(),False),(glb(gltf_json()),True)):
            info = gltf(raw,binary)
            self.assertEqual(info["triangles"],6)
            self.assertEqual(info["primitives_without_uv0"],4)
            self.assertEqual(info["explicit_metallic_roughness_materials"],1)
            self.assertEqual(info["largest_primitive_local_extent"],2)
            self.assertTrue(info["lod_hint"])

    def test_invalid_glb_and_indices(self):
        with self.assertRaises(ValueError):
            gltf(glb(gltf_json())[:-1], True)
        with self.assertRaises(ValueError):
            gltf(gltf_json().replace(b'"indices": 1',b'"indices": -1'), False)

    @unittest.skipUnless(importlib.util.find_spec("PIL"),"requires Pillow")
    def test_texture_header_and_glb_embedded_image(self):
        from PIL import Image
        f = self.root/"tile.png"
        Image.new("RGB",(32,8)).save(f)
        row = audit_assets(self.root,{"tile.png":{"max_texture_edge":16}})["assets"][0]
        self.assertEqual(row["size_px"],[32,8])
        self.assertEqual(row["checks"]["max_texture_edge"],"review")
        texture = f.read_bytes()
        doc = json.loads(gltf_json())
        doc.update(images=[{"bufferView":0}],bufferViews=[{"buffer":0,"byteLength":len(texture)}])
        raw = glb(json.dumps(doc).encode())
        payload = texture + b"\x00"*(-len(texture)%4)
        raw += struct.pack("<I4s",len(payload),b"BIN\x00")+payload
        raw = raw[:8]+struct.pack("<I",len(raw))+raw[12:]
        self.assertEqual(gltf(raw,True)["embedded_images"][0]["size_px"],[32,8])


class LodTests(unittest.TestCase):
    def test_perspective_hysteresis_and_jump(self):
        transitions = plan(2,1000,90,[100,50])["transitions"]
        self.assertAlmostEqual(transitions[0]["coarsen_beyond_depth"],1000/90)
        self.assertEqual(select_level(95,0,transitions),0)
        self.assertEqual(select_level(95,1,transitions),1)
        self.assertEqual(select_level(10,0,transitions),2)
        self.assertEqual(select_level(300,2,transitions),0)

    def test_invalid_projection(self):
        for args in ((2,1080,180,[40]),(1,1080,60,[50,48]),(1,1080,60,[30,60]),
                     (1,1080,60,[float("nan")]),(1,1080,60,[])):
            with self.assertRaises(ValueError):
                plan(*args)

    def test_dry_run_and_existing_destination(self):
        with tempfile.TemporaryDirectory() as root:
            src = Path(root)/"demo.blend"
            dest = Path(root)/"generated"
            src.touch()
            cmd = [sys.executable,str(SCRIPTS/"lod_tools.py"),"build",str(src),str(dest),
                   "--object","Tower","--ratio",".5"]
            report = subprocess.run(cmd,text=True,capture_output=True,check=True)
            self.assertTrue(json.loads(report.stdout)["dry_run"])
            self.assertFalse(dest.exists())
            dest.mkdir()
            self.assertEqual(subprocess.run(cmd+["--apply"],capture_output=True).returncode,2)

    @unittest.skipUnless(shutil.which("blender"),"native Blender executable unavailable")
    def test_blender_lod_hlod_roundtrip(self):
        with tempfile.TemporaryDirectory() as root:
            src = Path(root)/"demo.blend"
            dest = Path(root)/"generated"
            code = ("import bpy; bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3); "
                    "bpy.context.object.name='A'; "
                    "bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3,location=(3,0,0)); "
                    "bpy.context.object.name='B'; "
                    f"bpy.ops.wm.save_as_mainfile(filepath={str(src)!r})")
            subprocess.run(["blender","--background","--factory-startup","--disable-autoexec",
                            "--python-exit-code","1","--python-expr",code],check=True,capture_output=True,timeout=90)
            original = src.read_bytes()
            cmd = [sys.executable,str(SCRIPTS/"lod_tools.py"),"build",str(src),str(dest),
                   "--object","A","--object","B","--ratio",".6","--ratio",".3","--hlod","--apply"]
            proc = subprocess.run(cmd,capture_output=True,text=True,timeout=120)
            self.assertEqual(proc.returncode,0,proc.stderr)
            manifest = json.loads(proc.stdout)
            self.assertEqual(manifest,json.loads((dest/"manifest.json").read_text()))
            self.assertEqual(src.read_bytes(),original)
            lod, hlod = manifest["levels"]
            self.assertGreater(sum(manifest["input_triangles"]),lod["triangles"])
            self.assertGreater(lod["triangles"],hlod["triangles"])
            self.assertTrue(hlod["joined"])
            self.assertEqual(gltf((dest/lod["file"]).read_bytes(),True)["primitives"],2)
            self.assertEqual(gltf((dest/hlod["file"]).read_bytes(),True)["primitives"],1)


if __name__ == "__main__":
    unittest.main()
