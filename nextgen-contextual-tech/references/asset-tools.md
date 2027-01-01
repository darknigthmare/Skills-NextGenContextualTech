# Mesh, texture and detail tooling

Run the commands below from the skill folder. Keep source assets, authoring units and the original high-detail version. Review output locally before sharing inventory paths. Use objective budgets and representative camera views from the project.

## Read-only inventory

```bash
python scripts/audit_assets.py PROJECT/assets
python scripts/audit_assets.py PROJECT/assets --rules budgets.json --max-files 1500
```

A policy is a JSON object keyed by exact paths relative to the scanned directory. Example numbers below are illustrative. Select actual production targets for each asset category.

```json
{
  "architecture/wall.obj": {
    "metres_per_unit": 1, "min_extent_m": 2, "max_extent_m": 6,
    "texture_px": [2048, 1024], "min_texels_per_m": 256,
    "max_triangles": 8000, "max_materials": 3
  },
  "vehicles/body.glb": {"min_triangles": 1000, "max_triangles": 120000},
  "tiles/stone.png": {"max_texture_edge": 2048}
}
```

- glTF 2.0 and GLB report declared triangle lists, triangle strips and triangle fans per mesh definition. Every mesh definition is counted once, including unused variants. Instancing, active scenes, pixel cost, culling and material passes can change runtime costs. The tool reads references and accessor metadata without following external resource URLs. The largest primitive extent is local, before node transforms. Review scale in engine. Missing material, normal, texture-coordinate or explicit metallic/roughness fields require checking defaults, unlit art and generated data. The reader does not validate all binary payloads or extension-specific geometry.
- OBJ supports regular one-line polygon faces and positive or negative indices for already-defined vertices. Triangulated areas assume valid fan triangulation. Use triangulated source for concave geometry. The longest local axis multiplied by the declared metres per unit estimates physical extent. UV density uses square root of total texture pixels times summed UV triangle area divided by physical surface area. Supply a single effective texture resolution, consistent units and a nondegenerate mesh. Mixed resolutions, overlap, tiling and distortion need separate inspection. Material counts are distinct usemtl names. The script never loads MTL files.
- Pillow reads metadata for PNG, JPEG, BMP, TGA, WebP, TIFF and DDS, subject to decoder support. It also examines up to 128 GLB image records in the first buffer within a 64 MiB image budget. Check declared image count against embedded results. External or data-URI images inside model documents are left unresolved. RGBA8 base sizes exclude mipmaps and GPU compression. Files with identical SHA-256 digests are reuse leads only. Distinct filenames or checksums cannot establish artistic variety.
- Empty inventories, missed rules, skipped entries and exceeded scan limits leave coverage incomplete. Inspect every `checks` value and the `coverage` object even on exit 0. Exit 2 indicates a command or root input error. A review or unknown measurement needs investigation. Bounds apply to supported files only. The walker skips symlinks, .git, .agents, .claude, node_modules, .venv, __pycache__, Library and .godot. Limits are 100,000 directory entries, 5,000 assets, 512 MiB input, 64 MiB/file, 16 MiB glTF JSON, 1 MiB rules and 67,108,864 pixels/image. OBJ limits include one million vertex, UV and normal records combined, 1 MiB per line and 4,096 corners per face. Split large reviewed inventories by directory. Inspect model-specific LOD grouping independently, as names and extension declarations only offer hints.

## Screen-size transitions

```bash
python scripts/lod_tools.py plan --height 2.2 --viewport 1080 --vfov 65 --pixels 180 --pixels 64 --hysteresis 0.1
```

Supply an upright segment's height in world units, viewport height in rendered pixels, vertical perspective field of view in degrees and progressively smaller target sizes in pixels. The approximation uses projected height equal to world height times viewport height divided by twice the view depth times the tangent of half the vertical field of view. Its depth estimate assumes an image-plane-parallel segment. Use actual projected bounds for angled, close-up or off-axis objects. Recompute after zoom, resolution or FOV changes. For orthographic cameras, drive the selector directly with observed screen size.

Use `select_level(projected_px, previous, transitions)` with the previous frame's level per instance. It chooses coarser levels below the lower pixel boundary, refines above the higher boundary and holds within the band. It handles jumps past multiple tiers. Ensure resources are ready before switching, cross-fade where appropriate and test oscillation, high speed, extreme zoom, shadow continuity and both stereo views. A missing proxy must keep a loaded valid fallback.

## Reversible Blender LOD and HLOD export

Use Blender with the glTF exporter in PATH. Only use trusted local .blend files and reviewed dependencies. The background process disables automatic script execution and uses factory startup. It does not sandbox third-party files. Start with one cluster of static meshes in the active view layer and run a preview.

```bash
python scripts/lod_tools.py build district.blend district-proxies --object Tower --object Depot --ratio 0.6 --ratio 0.25 --hlod
python scripts/lod_tools.py build district.blend district-proxies --object Tower --object Depot --ratio 0.6 --ratio 0.25 --hlod --apply
```

Preview validates arguments without loading the scene. The explicit apply flag creates an unused directory, leaves the input .blend unchanged, exports each tier as a separate GLB and records per-input triangle counts in manifest.json. Each tier uses fresh mesh copies and a Blender collapse modifier. The optional final HLOD joins the manually selected cluster into one geometry proxy. Blender can retain multiple material primitives, so measure draw calls after integration. The tool checks decreasing triangle totals, nonempty output meshes and GLB declared counts. It supports up to 512 named objects and eight ratios strictly decreasing between 1 and 0, with 256 MiB verification budget per GLB and a ten-minute Blender process timeout.

Use independent visible static meshes with applied transforms where appropriate, no rig, parent, modifiers, rigid-body, shape keys, linked data, vertex groups or animation. Include only approved spatially coherent objects. The exporter cannot infer scripted motion, gameplay semantics or client engine integration. Avoid combining a distant backdrop with interactive foreground objects, visibility cells across walls, moveable props or destructible structures. Keep the original material library, collision, picking, navmesh, transforms and authored gameplay intact. The optional HLOD does not bake textures or perform occlusion simplification. Exporting on its own does not switch a runtime mesh. Link the proxy in the target engine with a reversible feature switch and remove the reference to roll back.

| Context | Selection and review |
| --- | --- |
| Characters and crowds | Use rig-aware reduction, pose-error checks and separate animation frequency policies. Preserve gameplay simulation and hit volumes. |
| Vegetation | Compare instancing, billboard/impostor coverage, wind and alpha overdraw across views. |
| Buildings | Group spatially adjacent static sections per streaming cell and test silhouettes and occlusion from multiple directions. |
| Vehicles | Keep articulated parts and interiors separate. Verify close cockpit views, moving parts and damage states. |
| Planets | Use terrain patch selection based on projected geometric error and test seam stitching, bounds and precision. |
| 2D sprites | Check atlas grouping, padding, texture filtering, anchor points and animation timings. Skip mesh decimation. |

Compare matched before/after views with [quality contracts](quality-contract.md) and run the [scenario matrix](scenario-matrix.md). Audit normal maps, UVs, shading, shadows, pivots, submesh counts, memory and target-device frame times before accepting generated proxies.

## Verification and references

From the repository root run `python -m unittest discover -s tests -p test_assets.py -v`. The round-trip test creates original geometry in a temporary scene and verifies real Blender output when the executable is present. The texture test uses optional Pillow. Check skipped tests before reporting coverage.

- [Khronos glTF 2.0 specification](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html)
- [Blender 4.3 Decimate modifier](https://docs.blender.org/manual/fr/4.3/modeling/modifiers/generate/decimate.html)
