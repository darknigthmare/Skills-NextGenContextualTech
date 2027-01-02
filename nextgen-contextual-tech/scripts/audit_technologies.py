"""Bounded, read-only lexical evidence scan. Never proves runtime activation."""
import argparse
import json
import os
import re
import stat
from collections import Counter
from pathlib import Path

# Preserve v1 report keys; canonical registry keys below provide more precision.
# Patterns are generic naming/API leads, not a feature-support table.
SIGNALS = {
    "lod": r"LOD|HLOD|InstancedMesh|MultiMesh",
    "culling": r"frustumCulled|occlusionCulling|FrustumCulling",
    "streaming": r"WorldPartition|Addressables|loadChunk|streamingManager",
    "webgpu": r"WebGPURenderer|navigator\.gpu|GPUDevice",
    "workers": r"new\s+Worker|WorkerPool|SharedArrayBuffer",
    "physics": r"XPBD|CCD|RigidBody|RigidBody3D",
    "temporal-upscaling": r"TSR|DLSS|FSR2|FSR3|XeSS|TemporalUpscal(?:er|ing)",
    "gpu-culling": r"GPUCulling|gpu[_-]culling|ComputeCulling|CullComputeShader",
    "world-streaming": r"WorldPartition|WorldStreaming|world[_-]streaming|loadChunk|ChunkStreamer",
    "rollback": r"RollbackNetcode|rollbackFrame|RollbackManager|rollback[_-]netcode",
    "virtual-texturing": r"VirtualTexture|VirtualTexturing|virtual[_-]texturing",
    "floating-origin": r"FloatingOrigin|OriginRebas(?:ing|e)|floating[_-]origin|originRebase",
    "mesh-shaders": r"MeshShader|MeshShaders|mesh[_-]shader|DispatchMesh",
    "variable-rate-shading": r"VariableRateShading|ShadingRateImage|variable[_-]rate[_-]shading",
    "clustered-shading": r"ClusteredShading|ClusteredLighting|ForwardPlus|clustered[_-]shading",
    "path-tracing": r"PathTracer|PathTracing|path[_-]tracing|RayPathIntegrator",
    "gpu-particles": r"GPUParticles[23]D|GPUParticleSystem|GpuParticles|gpu[_-]particles",
    "motion-matching": r"MotionMatching|PoseSearch|motion[_-]matching",
    "texture-streaming": r"TextureStreaming|TextureStreamer|MipStreaming|texture[_-]streaming",
    "crowd-simulation": r"CrowdSimulation|CrowdManager|CrowdAgent|crowd[_-]simulation",
    "spatial-audio": r"SpatialAudio|PannerNode|spatialBlend|AudioStreamPlayer3D|spatial[_-]audio",
    "foveated-rendering": r"FoveatedRendering|foveationLevel|foveated[_-]rendering",
    "predictive-streaming": r"PredictiveStreaming|predictive[_-]streaming|prefetchChunks|predictTraversal",
    "interest-management": r"InterestManagement|interest[_-]management|ReplicationGraph|relevancyFilter",
    "sprite-batching": r"SpriteBatch|SpriteBatcher|sprite[_-]batching|SpriteBatching",
    "shader-precache": r"PSOPrecach(?:e|ing)|ShaderPrecache|ShaderWarmup|PipelineCache|shader[_-]precache",
    "dynamic-resolution": r"DynamicResolution|dynamic[_-]resolution|renderScale|ScalableBufferManager",
    "deterministic-replay": r"DeterministicReplay|deterministic[_-]replay|ReplayInputStream|recordInputFrame",
    "frustum-culling": r"frustumCulled|FrustumCulling|frustum[_-]culling|intersectsFrustum",
    "occlusion-culling": r"OcclusionCulling|OccluderInstance3D|occlusion[_-]culling|HiZOcclusion",
    "backface-culling": r"BackfaceCulling|backface[_-]culling|CULL_BACK|CullMode\.Back",
    "instanced-rendering": r"InstancedMesh|MultiMesh(?:Instance3D|Instance2D)?|DrawMeshInstanced|thinInstanceAdd|instanced[_-]rendering",
    "hierarchical-lod": r"HLOD|HierarchicalLOD|hierarchical[_-]lod|HLODLayer",
    "impostors": r"ImpostorAtlas|ImpostorRenderer|impostorBake|ImpostorBillboard",
    "indirect-drawing": r"DrawIndirect|DrawIndexedIndirect|MultiDrawIndirect|DispatchIndirect|DrawMeshInstancedIndirect",
    "virtual-geometry": r"VirtualGeometry|VirtualizedGeometry|Nanite|virtual[_-]geometry",
    "probe-global-illumination": r"LightProbeGrid|IrradianceProbe|ProbeGlobalIllumination|DDGI|LightProbeVolume",
    "dynamic-global-illumination": r"DynamicGlobalIllumination|Lumen|SDFGI|RadianceCascades|dynamic[_-]global[_-]illumination",
    "screen-space-reflections": r"ScreenSpaceReflections|SSRPass|screen[_-]space[_-]reflections",
    "volumetric-lighting": r"VolumetricFog|VolumetricLighting|volumetric[_-]lighting|FroxelGrid",
    "virtual-shadow-maps": r"VirtualShadowMaps|VirtualShadowMap|virtual[_-]shadow[_-]maps",
    "terrain-clipmaps": r"TerrainClipmap|GeometryClipmap|terrain[_-]clipmaps",
    "asynchronous-asset-loading": r"LoadAssetAsync|loadResourceThreaded|ResourceLoader\.load_threaded_request|AsyncAssetLoader|asynchronous[_-]asset[_-]loading",
    "procedural-persistence": r"ProceduralPersistence|procedural[_-]persistence|persistChunkState|ChunkSaveData",
    "atmospheric-scattering": r"AtmosphericScattering|RayleighScattering|MieScattering|atmospheric[_-]scattering",
    "weather-simulation": r"WeatherSimulation|WeatherSystem|WeatherController|weather[_-]simulation",
    "fft-ocean": r"FFTOcean|OceanFFT|fft[_-]ocean|WaveSpectrum",
    "shallow-water-simulation": r"ShallowWaterSolver|ShallowWaterSimulation|shallow[_-]water[_-]simulation",
    "vegetation-instancing": r"VegetationInstancing|FoliageInstancing|vegetation[_-]instancing|InstancedFoliageActor",
    "spatial-partitioning": r"SpatialHash|SpatialPartition|spatial[_-]partitioning|QuadTree|Octree",
    "object-pooling": r"ObjectPool|ObjectPooling|object[_-]pooling|EntityPool",
    "ecs": r"EntityComponentSystem|ComponentSystemGroup|EntityManager|ECSWorld|bevy_ecs",
    "job-system": r"JobSystem|IJobParallelFor|IJobFor|JobHandle|job[_-]system",
    "offscreen-simulation": r"OffscreenSimulation|SimulationLOD|offscreen[_-]simulation|simulateInactive",
    "continuous-collision": r"ContinuousCollisionDetection|continuous_cd|collisionDetectionMode|continuous[_-]collision",
    "xpbd": r"XPBD|ExtendedPositionBasedDynamics|XPBDSolver",
    "persistent-destruction": r"PersistentDestruction|persistent[_-]destruction|DestructionSaveData|persistFracture",
    "utility-ai": r"UtilityAI|UtilityScoring|utility[_-]ai|UtilitySelector",
    "goap": r"GOAP|GoalOrientedActionPlanning|GOAPPlanner",
    "hierarchical-navigation": r"HierarchicalNavigation|HPAStar|hierarchical[_-]navigation|HierarchicalPathfinder",
    "incremental-navmesh": r"IncrementalNavMesh|incremental[_-]navmesh|rebuildNavMeshTile|UpdateNavMeshDataAsync",
    "inverse-kinematics": r"InverseKinematics|SkeletonIK3D|TwoBoneIKConstraint|IKSolver|inverse[_-]kinematics",
    "motion-warping": r"MotionWarping|MotionWarpingComponent|motion[_-]warping",
    "animation-compression": r"AnimationCompression|AnimationCompressionSettings|animation[_-]compression|CompressAnimation",
    "animation-retargeting": r"AnimationRetargeting|IKRetargeter|retargetAnimation|animation[_-]retargeting",
    "sprite-atlas": r"SpriteAtlas|TextureAtlas|AtlasTexture|sprite[_-]atlas",
    "tile-chunk-streaming": r"TileChunkStreamer|tile[_-]chunk[_-]streaming|loadTileChunk|TileChunkManager",
    "pixel-perfect-rendering": r"PixelPerfectCamera|pixelPerfect|pixel[_-]perfect[_-]rendering|snapToPixel",
    "audio-occlusion": r"AudioOcclusion|audio[_-]occlusion|SoundOcclusion|occlusionLowPass",
    "audio-voice-virtualization": r"VoiceVirtualization|VirtualVoice|audio[_-]voice[_-]virtualization|VoicePriority",
    "hrtf-audio": r"HRTF|hrtf[_-]audio|BinauralRenderer",
    "client-prediction": r"ClientPrediction|client[_-]prediction|predictInput|ClientSidePrediction",
    "network-reconciliation": r"NetworkReconciliation|network[_-]reconciliation|reconcileState|ServerReconciliation",
    "snapshot-interpolation": r"SnapshotInterpolation|snapshot[_-]interpolation|SnapshotBuffer",
    "webgpu-backend": r"WebGPURenderer|navigator\.gpu|GPUDevice|webgpu[_-]backend",
    "offscreen-canvas": r"OffscreenCanvas|transferControlToOffscreen|offscreen[_-]canvas",
    "web-workers": r"new\s+Worker|WorkerPool|SharedWorker|web[_-]workers",
    "wasm-compute": r"WebAssembly\.(?:instantiate|compile)(?:Streaming)?|wasm[_-]compute|wasm_bindgen",
    "texture-compression": r"KTX2Loader|BasisTextureLoader|CompressedTexture|TextureCompression|texture[_-]compression",
    "mesh-compression": r"DRACOLoader|MeshoptDecoder|MeshCompression|mesh[_-]compression",
    "asset-content-cache": r"ContentAddressedCache|AssetContentCache|asset[_-]content[_-]cache|contentHashCache",
    "shader-variant-reduction": r"ShaderVariantStripper|ShaderVariantReduction|shader[_-]variant[_-]reduction|StripShaderVariants",
    "geospatial-tiles": r"Cesium3DTileset|TilesRenderer|geospatial[_-]tiles|3DTileset|tileMatrixSet",
    "geospatial-coordinate-transforms": r"ECEF|geodeticToCartesian|proj4|geospatial[_-]coordinate[_-]transforms",
    "terrain-elevation-streaming": r"TerrainElevationStreamer|terrain[_-]elevation[_-]streaming|CesiumTerrainProvider|ElevationTileProvider",
    "virtualized-lists": r"VirtualizedList|VirtualList|useVirtualizer|virtualized[_-]lists",
    "input-remapping": r"InputRemapping|PerformInteractiveRebinding|input[_-]remapping|rebindAction",
    "reduced-motion": r"prefers-reduced-motion|ReducedMotion|reduced[_-]motion",
    "offline-sync": r"OfflineSync|offline[_-]sync|SyncQueue|BackgroundSync",
    "frame-pacing-instrumentation": r"FramePacing|frame[_-]pacing[_-]instrumentation|frameTimeHistogram|FrameTimingManager",
    "visual-regression-testing": r"toHaveScreenshot|VisualRegression|visual[_-]regression[_-]testing|pixelmatch",
}
# Symbol aliases for the expanded catalogue. Match identifier boundaries only.
# Keep these literal and independent from the registry data, which is not code.
EXTENDED_ALIASES = {
    "meshlets": "meshopt_buildMeshlets meshopt_computeMeshletBounds meshlet",
    "vertex-remapping": "meshopt_generateVertexRemap meshopt_remapVertexBuffer",
    "vertex-cache-reordering": "meshopt_optimizeVertexCache meshopt_analyzeVertexCache",
    "overdraw-reordering": "meshopt_optimizeOverdraw meshopt_analyzeOverdraw",
    "vertex-fetch-reordering": "meshopt_optimizeVertexFetch meshopt_analyzeVertexFetch",
    "vertex-quantization": "meshopt_quantizeUnorm KHR_mesh_quantization",
    "degenerate-triangle-filtering": "meshopt_filterIndexBuffer meshopt_filterIndexBufferMulti",
    "shadow-index-buffer": "meshopt_generateShadowIndexBuffer meshopt_generateShadowIndexBufferMulti",
    "mesh-distance-lod": "lod_bias mesh_lod_threshold LODGroup",
    "terrain-tessellation": "TerrainTessellation TessellationControlShader",
    "descriptor-indexing": "VK_EXT_descriptor_indexing nonuniformEXT",
    "asynchronous-compute": "AsyncCompute VK_QUEUE_COMPUTE_BIT",
    "tile-local-subpasses": "subpassLoad VkSubpassDescription",
    "shader-specialization": "VkSpecializationInfo constant_id",
    "half-precision-shading": "shaderFloat16 float16_t",
    "gpu-timeline-semaphores": "VkSemaphoreTypeCreateInfo VK_SEMAPHORE_TYPE_TIMELINE",
    "gpu-memory-budgeting": "VK_EXT_memory_budget heapBudget",
    "depth-peeling": "DepthPeeling PeelLayer",
    "per-pixel-linked-lists": "OITLinkedLists PPLLBuffer",
    "sparse-textures": "VK_IMAGE_CREATE_SPARSE_RESIDENCY_BIT vkQueueBindSparse",
    "restir-direct": "ReSTIRDI RTXDI_DIReservoir",
    "restir-indirect": "ReSTIRGI RTXDI_GIReservoir",
    "ddgi": "DDGIVolume DDGIProbeData",
    "probe-relocation": "probeRelocationEnabled DDGIProbeRelocation",
    "probe-classification": "probeClassificationEnabled DDGIProbeClassification",
    "radiance-cascades": "RadianceCascades RadianceCascadePass",
    "screen-space-ambient-occlusion": "SSAOPass ssao_enabled",
    "screen-space-indirect-lighting": "SSILPass ssil_enabled",
    "signed-distance-field-gi": "SDFGI sdfgi_enabled",
    "cascaded-shadow-maps": "PSSM CascadedShadowMaps SHADOW_PARALLEL_4_SPLITS",
    "contact-hardening-shadows": "PCSS PercentageCloserSoftShadows",
    "shadow-atlas": "ShadowAtlas positional_shadow_atlas_size",
    "shadow-distance-fade": "shadow_fade_start ShadowDistanceFade",
    "hdr-tonemapping": "tonemap_mode ToneMappingOperator ACESFilmicToneMapping",
    "selective-bloom": "glow_hdr_threshold UnrealBloomPass",
    "material-clearcoat": "KHR_materials_clearcoat clearcoatRoughness",
    "material-anisotropy": "KHR_materials_anisotropy anisotropyRotation",
    "material-transmission": "KHR_materials_transmission transmissionFactor",
    "material-variants": "KHR_materials_variants MaterialVariantMap",
    "material-sheen": "KHR_materials_sheen sheenColorFactor",
    "gerstner-waves": "GerstnerWave GerstnerWater",
    "water-normal-synthesis": "WaterNormalSynthesis GenerateWaveNormals",
    "water-caustics": "WaterCaustics CausticsPass",
    "flip-fluids": "FLIPSolver FLIPFluid",
    "whitewater-particles": "WhitewaterSolver WhitewaterSource",
    "pontoon-buoyancy": "BuoyancyComponent BuoyancyPontoon",
    "volumetric-clouds": "VolumetricCloud CloudRayMarch",
    "cloud-shadow-maps": "CloudShadowMap CastCloudShadows",
    "cloud-empty-space-skipping": "ConservativeDensity CloudEmptySpaceSkipping",
    "aerial-perspective-lut": "AerialPerspectiveLUT AerialPerspectiveViewDistanceScale",
    "implicit-tileset-indexing": "implicitTiling subtreeLevels",
    "geometric-error-refinement": "maximumScreenSpaceError geometricError",
    "tile-multiple-contents": "3DTILES_multiple_contents TileMultipleContents",
    "terrain-height-morphing": "TerrainGeomorph HeightMorphFactor",
    "clipmap-incremental-refill": "ClipmapRefill UpdateClipmapStrips",
    "tile-terrain-autoconnection": "set_cells_terrain_connect TerrainPeeringBit",
    "tile-alternative-variants": "create_alternative_tile get_alternative_tile_id",
    "sprite-normal-lighting": "CanvasTexture SpriteNormalMap",
    "polygon-shadow-2d": "LightOccluder2D OccluderPolygon2D",
    "parallax-scrolling": "Parallax2D ParallaxBackground",
    "pose-search": "PoseSearchDatabase UPoseSearchLibrary PoseSearch",
    "trajectory-features": "PoseSearchGenerateTrajectory PoseSearchTrajectory",
    "animation-budgeting": "AnimationBudgetAllocator SkeletalMeshComponentBudgeted",
    "animation-sharing": "AnimationSharingManager AnimationSharingSetup",
    "animation-blend-space": "AnimationNodeBlendSpace2D BlendSpace1D",
    "animation-state-machine": "AnimationNodeStateMachine AnimationStateMachine",
    "inertial-blending": "Inertialization DeadBlending",
    "layered-bone-blending": "LayeredBoneBlend LayeredBlendPerBone",
    "skeletal-deformation-2d": "Skeleton2D Bone2D",
    "particle-ribbon-trails": "RibbonTrailMesh trail_lifetime",
    "physics-substepping": "subStepCount PhysicsSubstepping",
    "body-sleeping": "enableSleep SetSleepThreshold",
    "dynamic-aabb-tree": "b2DynamicTree DynamicAABBTree",
    "shape-casting": "b2ShapeCast ShapeCast3D",
    "soft-body-springs": "SoftBodySpring SoftBodySettings",
    "cloth-pinning": "ClothPinning vertex_group_mass",
    "hierarchical-fracture": "GeometryCollection FractureCluster",
    "destruction-fields": "FieldSystemComponent ExternalClusterStrain",
    "collision-filtering": "b2Filter collision_mask",
    "physics-body-events": "b2World_GetBodyEvents b2BodyMoveEvent",
    "behavior-trees": "BehaviorTreeComponent BehaviorTreeAsset",
    "shared-blackboard": "BlackboardComponent BlackboardData",
    "hierarchical-state-machines": "StateTreeComponent HierarchicalStateMachine",
    "environment-queries": "EnvQueryManager RunEQSQuery",
    "stimulus-perception": "AIPerceptionComponent RegisterStimuliSource",
    "navigation-area-costs": "NavModifierVolume NavigationAreaCost",
    "off-mesh-links": "NavLinkProxy NavigationLink3D",
    "reciprocal-avoidance": "RVOAgent avoidance_enabled",
    "influence-maps": "InfluenceMap TacticalInfluenceGrid",
    "flow-field-pathfinding": "FlowFieldTile IntegrationField",
    "ambisonic-rendering": "AmbisonicsDecode IPLAmbisonicsDecodeEffect",
    "acoustic-transmission": "IPL_DIRECTSIMULATIONFLAGS_TRANSMISSION AcousticTransmission",
    "air-absorption": "IPLAirAbsorptionModel AirAbsorptionFilter",
    "source-directivity": "IPLDirectivity coneOuterGain",
    "baked-acoustic-reflections": "IPL_BAKEDDATATYPE_REFLECTIONS BakeReflections",
    "acoustic-pathing": "IPL_SIMULATIONFLAGS_PATHING AcousticPathing",
    "offline-audio-rendering": "OfflineAudioContext startRenderingOffline",
    "dynamic-range-compression": "DynamicsCompressorNode createDynamicsCompressor",
    "xr-composition-layers": "OpenXRCompositionLayerQuad OpenXRCompositionLayerCylinder",
    "xr-hand-tracking": "XRHandTracker OpenXRHandTracking",
    "server-lag-compensation": "LagCompensation RewindHitTest ServerSideRewind",
    "snapshot-delta-compression": "SnapshotDelta DeltaCompressSnapshot",
    "rotation-quantization": "SmallestThree CompressQuaternion",
    "replication-priority-accumulator": "PriorityAccumulator ReplicationPriorityAccumulator",
    "network-jitter-buffer": "JitterBuffer PacketPlayoutBuffer",
    "state-synchronization": "StateSynchronization StateUpdatePacket",
    "reliable-ordered-channel": "ReliableOrderedChannel ReliableOrderedMessages",
    "packet-fragment-reassembly": "FragmentReassembly PacketFragmentBuffer",
    "deterministic-lockstep": "LockstepSession DeterministicLockstep",
    "input-playout-buffer": "InputPlayoutBuffer LockstepInputBuffer",
    "wasm-simd": "v128 wasm_f32x4_add wasm_simd128 __wasm_simd128__ f32x4",
    "wasm-streaming-compilation": "instantiateStreaming compileStreaming",
    "shared-worker-memory": "SharedArrayBuffer AtomicsNotify",
    "stream-decompression": "DecompressionStream CompressionStream",
    "parallel-shader-compilation": "KHR_parallel_shader_compile COMPLETION_STATUS_KHR",
    "async-gpu-readback": "PIXEL_PACK_BUFFER getBufferSubData",
    "framebuffer-discard": "invalidateFramebuffer invalidateSubFramebuffer",
    "service-worker-cache": "CacheStorage skipWaiting",
    "long-task-observation": "PerformanceLongTaskTiming longtask",
    "thermal-headroom-scaling": "GetThermalHeadroom AThermal_getThermalHeadroom",
    "fixed-timestep": "FixedUpdate fixedDeltaTime _physics_process fixedStep timeAccumulator",
    "prerendered-effect-sprites": "glowSprite prerenderedGlow bakeGlow prerenderEffect",
    "unified-pointer-input": "pointerdown pointermove pointercancel setPointerCapture onpointerdown",
}
for _key, _names in EXTENDED_ALIASES.items():
    _forms = [_key, _key.replace("-", "_"), _key.replace("-", ""), *_names.split()]
    SIGNALS[_key] = "|".join(re.escape(s) for s in dict.fromkeys(_forms))

PATTERNS = {key: re.compile(r"\b(?:" + expr + r")\b", re.I) for key, expr in SIGNALS.items()}
PREFILTER = re.compile(r"\b(?:" + "|".join(dict.fromkeys(SIGNALS.values())) + r")\b", re.I)
SKIP = {".git", "node_modules", "vendor", "dist", "build", ".venv", "Library",
        "target", "DerivedDataCache", "Intermediate", "Saved", "Binaries", "__pycache__", "coverage"}
EXT = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".cs", ".cpp", ".c", ".h", ".hpp",
       ".gd", ".rs", ".wgsl", ".glsl", ".hlsl", ".usf", ".ush", ".gdshader", ".shader",
       ".py", ".lua", ".java", ".kt", ".swift", ".json", ".ini", ".toml", ".yaml", ".yml",
       ".xml", ".gltf", ".wat", ".metal", ".vert", ".frag", ".comp", ".godot", ".tscn", ".tres", ".uproject", ".unity", ".prefab", ".css"}
LOCK_FILES = {"package-lock.json", "pnpm-lock.yaml", "composer.lock", "cargo.lock", "packages-lock.json"}


def audit(root, *, max_files=20000, max_file_bytes=1_000_000, max_total_bytes=128*1024*1024,
          max_evidence=30, max_dirs=20000):
    root = Path(root)
    if not root.is_dir():
        raise ValueError("root must be a directory")
    if min(max_files, max_file_bytes, max_total_bytes, max_evidence, max_dirs) < 1:
        raise ValueError("scan budgets must be positive")
    findings = {key: [] for key in PATTERNS}
    hits = Counter()
    skipped = Counter()
    scanned, visited, attempted, byte_count = 0, 0, 0, 0
    limit = None

    def on_error(_):
        skipped["unreadable_directory"] += 1

    for directory, dirs, files in os.walk(root, followlinks=False, onerror=on_error):
        visited += 1
        if visited > max_dirs:
            limit = "directory_budget"
            break
        allowed = []
        for name in sorted(dirs):
            path = Path(directory) / name
            if name in SKIP or name.startswith(".") or path.is_symlink():
                skipped["excluded_directory"] += 1
            elif name == "nextgen-contextual-tech" and (path / "SKILL.md").is_file():
                skipped["skill_directory"] += 1
            else:
                allowed.append(name)
        dirs[:] = allowed
        for name in sorted(files):
            p = Path(directory) / name
            if name.startswith(".") or name.lower() in LOCK_FILES or p.suffix.lower() not in EXT:
                continue
            if attempted >= max_files:
                limit = "file_budget"
                break
            attempted += 1
            try:
                meta = p.lstat()
                if not stat.S_ISREG(meta.st_mode):
                    skipped["non_regular"] += 1
                    continue
                if meta.st_size > max_file_bytes:
                    skipped["oversized"] += 1
                    continue
                remaining = max_total_bytes - byte_count
                if remaining <= 0 or meta.st_size > remaining:
                    limit = "byte_budget"
                    break
                with p.open("rb") as stream:
                    raw = stream.read(min(max_file_bytes + 1, remaining))
                byte_count += len(raw)
                if len(raw) == remaining and p.stat().st_size > len(raw):
                    limit = "byte_budget"
                    break
                if len(raw) > max_file_bytes:
                    skipped["oversized"] += 1
                    continue
                if b"\x00" in raw:
                    skipped["binary"] += 1
                    continue
                lines = raw.decode("utf-8-sig").splitlines()
            except (OSError, UnicodeError):
                skipped["unreadable"] += 1
                continue
            scanned += 1
            rel = p.relative_to(root).as_posix()
            for i, line in enumerate(lines, 1):
                if not PREFILTER.search(line):
                    continue
                for key, pattern in PATTERNS.items():
                    if pattern.search(line):
                        hits[key] += 1
                        if len(findings[key]) < max_evidence:
                            findings[key].append({"file": rel, "line": i})
        if limit:
            break

    file_skips = sum(v for k, v in skipped.items() if k not in {
        "excluded_directory", "skill_directory", "unreadable_directory"})
    incomplete = bool(limit or file_skips or skipped["unreadable_directory"])
    return {
        "findings": [
            {"technology": key, "status": "static_lead" if evidence else "unknown" if incomplete else "not_detected",
             "evidence": evidence, "match_lines": hits[key], "evidence_truncated": hits[key] > len(evidence)}
            for key, evidence in findings.items()
        ],
        "skipped_files": file_skips,
        "coverage": {"rules": len(PATTERNS), "scanned_files": scanned, "attempted_files": attempted,
                     "visited_directories": min(visited, max_dirs), "bytes_read": byte_count,
                     "skipped": dict(skipped), "limit": limit, "incomplete": incomplete,
                     "scope": "Lexical signals in selected UTF-8 code/config files; not exhaustive."},
        "runtime_verified": False
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--max-files", type=int, default=20000)
    parser.add_argument("--max-total-bytes", type=int, default=128*1024*1024)
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.root, max_files=args.max_files, max_total_bytes=args.max_total_bytes), indent=2))
    except ValueError as exc:
        parser.error(str(exc))
