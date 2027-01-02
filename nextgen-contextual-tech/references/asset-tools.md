# Mesh, texture and detail tooling

Run the commands below from the skill folder. Keep source assets, authoring units and the original high-detail version. Review output locally before sharing inventory paths. Use objective budgets and representative camera views from the project.

## Read-only inventory

```bash
python scripts/audit_assets.py PROJECT/assets
python scripts/audit_assets.py PROJECT/assets --rules budgets.json --max-files 1500
python scripts/audit_assets.py PROJECT/assets --budgets asset-budgets.json --fail-on-budget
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

- glTF 2.0 and GLB retain declared triangle-list, strip and fan counts per mesh definition. Every mesh definition is counted once, including unused variants. Instancing, pixel cost, culling and material passes change runtime cost. Additional structured sections inspect local resources, actual readable positions/indices, scene transforms, textures, materials, skin weights and animation storage. The reader is deliberately a bounded static inspection, **not a complete glTF validator**. The report always sets `complete_gltf_validation: false` and `runtime_verified: false`.
- OBJ supports regular one-line polygon faces and positive or negative indices for already-defined vertices. Triangulated areas assume valid fan triangulation. Use triangulated source for concave geometry. The longest local axis multiplied by the declared metres per unit estimates physical extent. UV density uses square root of total texture pixels times summed UV triangle area divided by physical surface area. Supply a single effective texture resolution, consistent units and a nondegenerate mesh. Mixed resolutions, overlap, tiling and distortion need separate inspection. Material counts are distinct usemtl names. The script never loads MTL files.
- Pillow reads PNG, JPEG, BMP, TGA, WebP, TIFF and DDS metadata, subject to decoder support. The same inspection handles up to 128 glTF images from local files, supported base64 data URIs or readable buffer views. Each known image dimension has a full RGBA8 mip-chain estimate. Recognized DDS BC1–BC7/BC6H headers also have a block-format estimate, including tiny mip blocks and declared 2D cube/array surfaces when supported by the installed Pillow decoder. DDS volume depth remains unmeasured. Estimates exclude driver alignment, residency, extra streaming copies and render targets. They are **not measured VRAM**. Identical SHA-256 digests remain reuse leads, not proof of artistic identity.
- Empty inventories, missed rules, skipped entries, unresolved inspections and exceeded limits leave coverage incomplete. Inspect `checks`, `coverage`, each section's `status` and `summary` even on exit 0. With `--fail-on-budget`, a budget status of `review` or `unknown` exits 1 after printing JSON; otherwise an inspection prints its findings and exits 0. Invalid command/root/policy inputs exit 2. Supported-file coverage and declared policy coverage are separate fields. The walker skips symlinks, .git, .agents, .claude, node_modules, .venv, __pycache__, Library and .godot. Limits remain 100,000 directory entries, 5,000 assets, 512 MiB charged input including resolved resources, 64 MiB/file, 16 MiB glTF JSON, 1 MiB policy and 67,108,864 surface pixels/image. OBJ retains one million vertex/UV/normal records combined, 1 MiB/line and 4,096 face corners. Split large inventories deliberately; a limit hit never means pass.

## Evidence from glTF resources, geometry and scenes

`resource_validation` follows **only local relative URIs inside the explicit audit root**. Percent-encoded filenames and parent-relative paths inside that root are supported. HTTP(S), other URI schemes, absolute paths, queries/fragments, paths escaping the root and symlinks are refused. POSIX directory-descriptor opens with `O_NOFOLLOW` prevent symlink substitution in path components. Platforms without that secure operation report local resource evidence as unknown. Missing resources, declared-length mismatches and invalid ranges are reported without network access. The default total input allowance is shared across primary files and resolved resources; rereads and base64 decoding are charged conservatively. `supporting_files` identifies resolved local binaries so an ordinary `.bin` is not mistaken for an unexplained asset.

`geometry_integrity` reads supported packed/interleaved numeric accessors, checks byte ranges/strides, requires finite base POSITION values and verifies every decoded index against the vertex count. Actual min/max values are compared to declared float POSITION bounds. Sparse accessors, Draco primitives, meshopt buffer views and unsupported shapes remain `unknown`; no fallback zeros or decompression guesses are used. Up to two million scalar values are decoded per document, with separate visit budgets preventing repeated references from creating unbounded work. MAT4 float accessors are supported for inverse binds; MAT2/MAT3 layout decoding is outside scope.

`world_bounds` composes column-major matrix or TRS transforms and traverses declared scene trees. It detects cycles, duplicate children, multiple parents and malformed references. Negative scale is retained, and negative world determinants are counted rather than rejected. Each primitive's local envelope is transformed through all eight corners. If actual positions are unreadable, a declared accessor envelope may be reported **with unknown evidence**, explicitly labeled `declared_accessor_bounds`. Per-scene bounds remain available when there is no chosen default scene, but the top-level selected bounds stays null. Counts are limited to 10,000 records per array, 128 scenes and a shared corner-visit budget.

These are conservative **default-pose base-geometry envelopes**, not a rendered or animated bounding box. Skins, morph weights, animation, GPU displacement and culling can move or remove visible geometry. Bounds computed from a rotated local AABB can be larger than the exact transformed mesh. The historical `largest_primitive_local_extent` still means the largest declared local primitive extent; it is not silently relabeled as world size.

## Texture intent, rig and animation integrity

| Report section | Measured or checked | Remaining review |
| --- | --- | --- |
| `texture_inventory` | Image resolution, alpha metadata, full logical mip sum, known DDS block/surface layout | Actual imported format, device allocation, volume textures and streaming residency |
| `material_usage` | Core texture slots and listed material extensions, sRGB versus linear roles, alpha mode/cutoff, used UV set | Runtime importer behavior and intended visual appearance |
| `skin_integrity` | Joint-node references, inverse-bind MAT4 shape/finiteness, joint index range, matching JOINTS/WEIGHTS sets, finite nonnegative weights, duplicate nonzero influences, weight sums | Animated deformation, pose error, rig semantics, hit volumes |
| `animation_integrity` | Sampler/channel references, finite outputs, nonnegative strictly increasing key times, interpolation/output shapes, CUBICSPLINE factor three, quaternion values, duplicate targets | Motion quality, runtime interpolation implementation and gameplay timing |

RGBA8 memory is the exact sum of `max(1, floor(width/2^level)) × max(1, floor(height/2^level)) × 4` through 1×1, as a format assumption. Compressed estimates round **each** mip independently to whole blocks. For example, a 12×5 RGBA8 texture has `240 + 48 + 12 + 4 = 304` logical bytes; a 6×3 BC1 texture has `16 + 8 + 8 = 32`. Neither uses the approximate 4/3 shortcut. `declared_mip_levels` describes the file; `level_count` in an estimate describes a hypothetical complete chain even if the file stores only its base image.

Core base-color/emissive color channels require sRGB interpretation; normal, metallic/roughness and occlusion data require linear interpretation. Reusing an image in both roles generates a review lead because separate runtime views/import settings may be intentional. An sRGB image tag on a linear slot is likewise a warning to check that the importer applies the role correctly, not proof that the glTF material is invalid. Opaque materials with authored nonopaque base alpha generate an intent review. Alpha pixels are decoded only up to two million pixels; larger alpha ranges remain unknown. **Unlit or stylized materials do not need PBR texture maps**, and no missing metallic/roughness map is automatically a defect.

Skin sums use an explicit absolute tolerance of 0.01 across every supported weight set. Normalized unsigned integer weights are decoded according to their component type; unsupported sparse/compressed weights stay unknown. A document has a bounded 500,000 skin-vertex visit allowance. Animation-pointer extensions and unknown payloads remain unassessed. These checks do not authorize a rigged mesh to use the static Blender decimator.

## Category and total budgets

`--rules` keeps its existing exact-file checks. `--budgets` adds an explicit policy with independently chosen category and total limits. Start with [asset-budgets.example.json](../assets/asset-budgets.example.json) and the [policy schema](../assets/asset-budgets.schema.json); remove unused categories and choose actual device/project targets. Example numbers are illustrative, not recommendations.

```json
{
  "version": 1,
  "categories": [
    {"name": "meshes", "patterns": ["models/*.glb"],
     "limits": {"max_triangles": 240000, "max_materials": 24}},
    {"name": "textures", "patterns": ["textures/*.png"],
     "limits": {"max_texture_mip_bytes": 67108864, "max_bytes": 33554432}}
  ],
  "totals": {"max_files": 100, "max_bytes": 134217728, "max_triangles": 240000},
  "ignore": ["README.md"]
}
```

Supported limits are `max_files`, `max_bytes`, `max_triangles`, `max_materials` and `max_texture_mip_bytes`. Glob matching is case-sensitive, uses `fnmatch` semantics (`*` can span directory separators), and also allows leading `**/` to match root files. Every included file must match exactly one category. Empty categories, overlapping categories, unmatched files, incomplete geometry/resources, unexplained formats, skipped files and truncation prevent a complete policy pass. Explicit `ignore` patterns are shown in the report; a pass applies only to that declared scope. Unknown values never become zero to make a budget pass. A known subtotal over its limit remains a failure even when more evidence is unavailable.

Embedded/data-URI images count inside their model; local image files count once by path. Referenced binary files count toward file/byte limits. This avoids counting the same external image both inside a glTF and as a separate image file. It does not deduplicate equivalent image contents, separate model copies or runtime instances. OBJ/MTL image dependencies are not resolved: a texture-memory budget involving an OBJ is unknown. Every check returns its limit, known subtotal and `within`, `review` or `unknown`; summary status and `complete_for_policy` are machine-readable. This gate establishes only that explicit static budgets were assessed, not visual or runtime acceptance.

## Screen-size transitions

```bash
python scripts/lod_tools.py plan --height 2.2 --viewport 1080 --vfov 65 --pixels 180 --pixels 64 --hysteresis 0.1
python scripts/lod_tools.py plan --height 2.2 --viewport 1080 --hfov 90 --aspect-ratio 1.7777778 --render-scale 0.75 --category character --importance 1.2 --pixels 180 --pixels 64
python scripts/lod_tools.py plan --projection orthographic --height 2 --viewport 1080 --ortho-height 20 --category sprite --pixels 180 --pixels 64
```

Supply an upright segment's height in world units, integer viewport height, vertical perspective field of view in degrees and progressively smaller target sizes in rendered pixels. `--render-scale` explicitly multiplies viewport height; `--importance` multiplies each threshold, retaining higher detail longer for a larger importance value. Neither category nor importance silently invents a project's quality targets. Categories add relevant review requirements for architecture, characters, vegetation, vehicles, terrain and sprites.

Perspective projection uses world height × rendered viewport height divided by twice view depth × tangent of half vertical FOV. A horizontal FOV requires an explicit aspect ratio and is converted to vertical FOV. Optional `--near`/`--far` must form a valid pair; reported booleans identify unreachable transition depths without silently clamping them. Inputs reject nonfinite values, invalid resolutions, unknown categories and overlapping hysteresis bands. Use actual projected bounds for angled, close-up or off-axis objects and recompute after zoom/resolution/FOV changes.

For orthographic cameras, `--ortho-height` is the world-space vertical span. Projected height equals world height × rendered viewport height / span. **Depth does not change screen size.** The planner reports zoom-span transitions, observed pixel size and an initial level; it does not fabricate perspective depth thresholds. FOV options and orthographic span are mutually exclusive in the validated model.

Use `select_level(projected_px, previous, transitions)` with the previous frame's level per instance. It chooses coarser levels below the lower pixel boundary, refines above the higher boundary and holds within the band. It handles jumps past multiple tiers. Ensure resources are ready before switching, cross-fade where appropriate and test oscillation, high speed, extreme zoom, shadow continuity and both stereo views. A missing proxy must keep a loaded valid fallback.

## Compare an explicit LOD chain

```bash
python scripts/lod_tools.py compare --asset-root PROJECT/assets --asset-id tower-west --file PROJECT/assets/tower-lod0.glb --file PROJECT/assets/tower-lod1.glb --file PROJECT/assets/tower-lod2.glb --max-materials 3 --bounds-tolerance 0.05
```

Files are ordered from highest to lowest detail by the caller, with two to nine unique paths. The comparison checks strictly decreasing triangle counts, nonincreasing material counts, an optional material ceiling and comparable bounds/pivot drift relative to the first level. `--bounds-tolerance` is maximum coordinate drift divided by the first envelope's longest axis, not a silhouette-error metric. glTF uses its declared default scene and transformed base-geometry envelope; OBJ uses local coordinates. Mixed coordinate scopes stay unknown. Missing binary evidence, invalid scene transforms or rigged/animated chains cannot receive a complete geometric pass.

`--asset-id` is an explicit caller assertion of chain identity. Without it, identity is unknown; filenames are never used as proof. Even with it, passing counts and bounds do not establish matching material meaning, UVs, collision, picking, animation, silhouette or source-art quality. Review those separately and use runtime/quality evidence before adoption. The comparison reads bounded local files and never edits or generates a chain.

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

From the repository root run `python -m unittest discover -s tests -p 'test_assets*.py' -v`. The original round-trip test creates original geometry in a temporary scene and verifies real Blender output when the executable is present. The additional fixtures exercise missing/escaping/symlink resources, actual invalid indices and nonfinite positions, nested/negative transforms and cycles, sparse/compressed unknowns, NPOT/BC mip sums, DDS cube surfaces, color/alpha roles, invalid rigs, monotonic animation time, chain identity, orthographic zoom and category budget failure modes. Texture tests use optional Pillow. Check skipped tests before reporting coverage.

- [Khronos glTF 2.0 specification](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html)
- [Khronos glTF quick reference](https://www.khronos.org/assets/uploads/developers/presentations/gltf20-reference-guide.pdf)
- [Microsoft DDS header](https://learn.microsoft.com/en-us/windows/win32/direct3ddds/dds-header)
- [Microsoft DDS DX10 arrays and cube metadata](https://learn.microsoft.com/en-us/windows/win32/direct3ddds/dds-header-dxt10)
- [Microsoft DDS programming guide](https://learn.microsoft.com/en-us/windows/win32/direct3ddds/dx-graphics-dds-pguide)
- [Blender 4.3 Decimate modifier](https://docs.blender.org/manual/fr/4.3/modeling/modifiers/generate/decimate.html)

Primary format documentation checked on 2027-01-02. Format rules above describe the implemented subset; they do not imply support for every extension in the current specification.
