# Contextual registry v3
The structured catalogue is an expandable investigation aid. Its prerequisites are conservative engineering checks, not exhaustive or universal SDK requirements. The use_when/validation fields describe candidate problems and acceptance evidence. Verify current official documentation, platform support, license and fallback independently; no entry asserts an engine supports a technology or that the user's project implements it.

Profiles name candidate priorities based on project characteristics; combine profiles (such as open-world + web + multiplayer) if applicable. A profile is a shortlist, not a feature mandate. Internal prerequisites stay visible even when not listed by the profile. For every candidate with unknown capabilities, investigate rather than blindly implement. Record hardware measurements and gameplay/visual constraints. A blocked prerequisite propagates through internal technology dependencies; declaring a dependent capability does not override its blocked ancestor.

Start with the listed sources, then check primary documentation for the exact installed version. Evaluate each alternative against the same target constraints and evidence.

For real-world projects, inspect authorized Earth Centralisation consumers and source-data attribution rather than duplicating geographic infrastructure. For original 2D games prioritize rendering and animation based on the actual asset pipeline, not photorealism. For VR prioritize comfort, stable frame delivery and input. For large simulations audit real update costs, persistent state and transitions.

## Registry v3 expansion

The v3 data retains all 85 original technology IDs and adds 120 candidates across the existing 14 profiles. The registry now has 208 entries after three 2D and web additions. They include distinct engineering decisions within a pipeline. For example, meshlet construction, vertex cache order and vertex fetch order target different costs. Prioritize a measured bottleneck, select a small coherent subset, and stop if results deteriorate. The registry version is separate from the release version of the containing skill.

Every entry appears in at least one profile and includes an HTTPS reference to a specification, technical paper, implementation or author-maintained guide. These references identify a technique and an example context. Their API names, license, maturity and backend requirements need separate review for the target branch. Some references, including the radiance cascades manuscript, discuss experiments. The listed prerequisites, alternatives, suggested use and acceptance checks are the skill's engineering guidance. Treat unsupported dependencies as unresolved. Keep explicit capability declarations separate from static source matches.

Use the supplied CLI from the skill folder. Examples include an open-world game with sparse-image support blocked, a 2D fighter and network simulation:

```bash
python scripts/recommend.py --profile open-world --blocked sparse-residency-api
python scripts/recommend.py --profile fighting-2d --domain 2d
python scripts/recommend.py --profile multiplayer --domain network
```

For DDGI, blocking probe placement also blocks probe classification and relocation. Investigate stale light, leaks and update cost before recommending any of them. For FLIP and whitewater, distinguish offline authoring or baked playback from a runtime simulation. For web games, verify browser isolation and feature support separately before enabling shared worker memory or SIMD. Inspect game-specific fallback paths. A 2D fighting profile does not select the 3D probe pipeline.

The scanner covers all 208 canonical identifiers and six legacy categories. Expanded entries use bounded identifier matches for curated symbols and canonical names, including camel-style, hyphenated and underscored spellings. Added file types include text glTF, WebAssembly text, Metal, and vertex, fragment and compute shader sources. Binary containers need a separate asset inspection. Generic names may collide with unrelated code or appear only in documentation or tests. Review source paths, feature switches and runtime evidence before inferring support.
