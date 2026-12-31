# GT-R 435169 — pair-unresolved target incoming provenance (31 December 2026)

**Scope:** MW2012 PC installed-root BNDL catalogue, GT-R Egoist VehicleId 435169 HI/LO pair, exact full 64-bit ResourceIDs.  
**Purpose:** aggregate the 47,890 incoming import edges targeting the 94 ResourceIDs absent from the source HI/LO pair's ResourceTables.  
**Status:** read-only provenance and ResourceTable-presence evidence. This does not assign definitive runtime ownership.

## 1. Result

The complete compact incoming-edge archive was processed by a new streaming audit. All counts reconcile with the archive projection:

| Measure | Result |
|---|---:|
| Pair-unresolved target IDs audited | **94** |
| Targets with at least one incoming edge | **94 / 94** |
| Incoming edges to those targets | **47,890** |
| Distinct source ResourceIDs | **4,271** |
| Distinct source BNDL paths | **386** |
| Distinct foreign base-game vehicle IDs | **103** |
| Distinct foreign mod vehicle IDs | **14** |
| ResourceTable match rows across the 94 IDs | **239** |
| Targets with a non-mod ResourceTable copy | **94 / 94** |
| Targets with only mod-side ResourceTable copies | **0** |
| Targets with only mod-origin cross-vehicle references | **0** |

Every one of the 94 targets has at least one serialized incoming reference from a different vehicle in the non-mod installed catalogue, and each target has at least one direct ResourceTable copy outside mods. The evidence therefore strengthens the existing `base-game-present / game_shared_candidate` classification for this GT-R sample. No target is missing from the scanned ResourceTable catalogue, and none depends solely on a mod-side copy.

This is not a claim that all 94 are interchangeable or globally available at every runtime stage. It records exact incoming-import provenance and direct ResourceTable locations in the scanned installation.

## 2. Source categories

The audit's lexical `_source_identity` classifier grouped the 47,890 incoming edges as follows:

| Source bundle category | Edges |
|---|---:|
| Vehicle-identified bundle path | 40,091 |
| Mod bundle path | 4,365 |
| Hawaii / track-unit path without a vehicle ID | 3,402 |
| Global bundle path | 12 |
| GameLogic path | 17 |
| EN_US path | 2 |
| Sound path | 1 |
| **Total** | **47,890** |

The 40,091 `vehicle` category is intentionally path-identity based: it includes any source path from which a `VEH_<id>` identity is extracted, not only the two HI/LO car bundles. The category labels do not imply archive mount order or runtime lifetime. The previous location-family review remains useful for its separate split of vehicle HI/LO versus shared `VEHICLES/*` paths.

The 4,365 mod-origin edges identify 14 foreign mod vehicle IDs in the source paths. Because all 94 targets also have non-mod cross-vehicle references, none of the 94 is classified as mod-only.

## 3. Resource type and owning-reference context

The previously published direct ResourceTable review gives the target-type distribution:

| Target resource type | BNDL type_id | Unique target IDs |
|---|---:|---:|
| Texture | `0x001` | 37 |
| Material | `0x002` | 12 |
| BearEffect | `0x301` | 11 |
| Shader | `0x053` | 19 |
| Wave | `0x081` | 15 |
| **Total** | | **94** |

The referring owner types in the GT-R ResourceGraph form this cross-tab:

| GT-R owner type | Target type | Unique target IDs |
|---|---|---:|
| VehicleGraphicsSpec `0x106` | Texture `0x001` | 8 |
| Material `0x002` | Texture `0x001` | 29 |
| Material `0x002` | Shader `0x053` | 19 |
| GenesysObject `0x015` | Material `0x002` | 12 |
| GenesysObject `0x015` | BearEffect `0x301` | 11 |
| GenesysObject `0x015` | Wave `0x081` | 15 |

The human-readable type labels are reference-map terminology. They do not independently validate every PC payload layout.

## 4. Duplicate copies and payload identity remain separate questions

The 94-target payload inspection found 239 ResourceTable copies across 18 BNDL paths. Of 70 ResourceIDs with more than one copy, 44 had byte-identical uncompressed chunks and 26 had divergent payloads:
- 13 Shader IDs (`0x053`);
- 7 BearEffect IDs (`0x301`);
- 4 Wave IDs (`0x081`);
- 2 Texture IDs (`0x001`).

The 13 Shader IDs have copies in `SHADERS.BNDL`, `SHADERS0.BNDL` and `SHADERS1.BNDL` with distinct payload/import variants. Do not select one as canonical by first/last archive order. Preserve all three records and resolve the native context/mount precedence before depending on a particular copy.

The existing 94-target review also found 51 target IDs in mod folders (106 mod-side location rows); all 51 also have base-game locations. Those mod copies do not make a target mod-owned, but they are potential duplicate contexts whose runtime precedence is still unknown.

## 5. Donorless package implications

For this sample, the 94 pair-unresolved targets should remain **unchanged full-ResourceID shared-dependency candidates** in the package design. The fact that the source HI/LO pair does not contain a target is not a reason to synthesize a replacement or to copy it into a donor-derived vehicle bundle.

That policy is not yet a runtime guarantee:
1. The global bundle/context that contains a shared candidate must actually be mounted and attached in the target game mode.
2. The native manager-wide Queue2 lookup can see multiple attached contexts, but the winning duplicate context and archive attachment order remain unproven.
3. The 26 divergent duplicate ResourceIDs require explicit variant handling; the 13 shader variants are a known case where one canonical payload must not be guessed.
4. This is a GT-R 435169 sample. Do not generalize its 94-target set, target-type distribution or reference counts to other donor vehicles or FROM SCRATCH packages.

The immediate donorless ownership work therefore moves away from attempting to clone these 94 external resources by default and toward the 241 nodes inside the vehicle ResourceGraph: identify which of the 55 base cross-vehicle graph nodes are genuine shared candidates (the five high-degree SamplerState IDs remain a priority), then isolate the package-owned geometry/graphics/physics/collision resources and their full dependency closure. Keep HI and LO graphs separate.

The runtime/resource-loader work remains open: the final Resource Catalog/Resolver must distinguish package-owned IDs, explicit shared references and unresolved mandatory dependencies without donor fallback. Nothing in this audit authorizes first-hit/last-hit precedence.

## 6. Reproduction and provenance

The audit is streaming and read-only; it opens the published JSON archive only. It does not open any BNDL, rescan the PC installation, change a BNDL, modify runtime code, or require an in-game test.

- Source archive: `gtr-435169-graph-incoming-edge-provenance-v1.json`, blob `fc892b7d8f9f7a26f69fa1a9dd9681ee940be95d`, SHA-256 `42c00db9457ef03e3bfb35fbf4d0ca5adc0ccb68f802099cd33ecda084fffbd6`.
- Output: `gtr-435169-unresolved-incoming-provenance-v1.json`, blob `4feaf92b8447afb17da0bf3de499d1d585667935`, SHA-256 `1438c19732aa49004d427327715171e707b31fca09b1234077f8c48ec5993b7d`, 9,195,518 bytes.
- Audit script: `research/audit_resource_graph_unresolved_incoming_provenance.py`, blob `4e8460e3e72e8556fd911364f06b5afde8f8f1fc`.
- Regression tests: `tests/test_resource_graph_unresolved_incoming_provenance.py`, blob `72817dfff06d06db843f9aac2de2a9d6bf0a51d3`.
- Addon Maker `main` commit `2477ed26fd1ebbcc4d6a919701fa2213bc7c4059`; Python CI run `52918612008` succeeded (164 tests, including the new fixture tests).
- Private audit workflow: `dumps-and-other-files/.github/workflows/audit-gtr-incoming-ownership.yml`, blob `92c4bba6858270f38283bfdae89447bd5a552acb`, commit `6a8333b1108adfb2f94e93da9e50539c04e325e9`.
- Workflow run `52918661671` succeeded. Its result commit is `f60f97f0596c8026d28e0d8e548cd01de570ec17`.

Related evidence:
- `GTR_435169_GLOBAL_UNRESOLVED_TARGET_REVIEW_2026-12-30.md` — direct ResourceTable target types, base locations and owner-type cross-tab.
- `GTR_435169_TARGET_PAYLOAD_RESULTS_2026-12-30.md` — duplicate payload identity and outgoing import results.
- `GTR_435169_BASE_GAME_RESOURCE_ID_CLOSURE_2026-12-30.md` — full recursive base-only closure.

No production runtime change is included in this milestone.
