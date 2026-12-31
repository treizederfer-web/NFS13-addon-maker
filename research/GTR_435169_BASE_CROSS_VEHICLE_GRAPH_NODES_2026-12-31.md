# GT-R 435169 — base-game cross-vehicle ResourceGraph nodes (31 December 2026)

**Scope:** MW2012 PC installed-root BNDL catalogue; GT-R Egoist `VehicleId 435169`; 241 ResourceIDs in the source HI/LO ResourceGraph.  
**Purpose:** isolate the 55 graph nodes with at least one incoming edge from a different non-mod vehicle bundle, and separate genuine vehicle references from track/environment volume.  
**Status:** static provenance classification. This is not a runtime ownership, payload-equivalence or ResourceManager winner report.

## 1. Result

The source incoming-edge audit contains 241 unique graph target IDs: 237 have at least one incoming edge in the filtered catalogue and four have none. Its source classes reconcile as follows:

| Classification | Targets | Meaning |
|---|---:|---|
| Base-game cross-vehicle reference | **55** | At least one incoming edge from a non-mod bundle path identifying a vehicle other than 435169 |
| Mod-only cross-vehicle reference | **86** | Cross-vehicle incoming reference exists, but only from mod vehicle paths, not a base-game foreign vehicle |
| GT-R vehicle sources only | **96** | All observed incoming edges identify the GT-R itself |
| No incoming reference in filtered catalogue | **4** | No matching incoming edge in this projection |

The 55 base-game cross-vehicle targets are the next ownership-review set. The other 186 must not be blindly classified as package-owned: 86 have only mod-side cross-vehicle provenance, 96 are GT-R-only in the filtered source set, and four have no observed incoming edge.

### Resource type breakdown

| Target BNDL `type_id` | Resource type | Targets | Incoming edges | Base foreign-vehicle edges | GT-R own-vehicle edges | Foreign mod-vehicle edges | ResourceTable match rows (non-mod / mods) |
|---|---|---:|---:|---:|---:|---:|---:|
| `0x07` | SamplerState | 5 | 108,531 | 16,918 | 186 | 2,164 | 1,440 (1,349 / 91) |
| `0x15` | GenesysObject | 44 | 9,118 | 7,885 | 104 | 902 | 7,439 (6,713 / 726) |
| `0x02` | Material | 4 | 1,540 | 1,470 | 25 | 45 | 439 (419 / 20) |
| `0x01` | Texture | 2 | 218 | 204 | 4 | 10 | 218 (208 / 10) |
| **Total** | | **55** | **119,407** | **26,477** | **319** | **3,121** | **9,536 (8,689 / 847)** |

The 55 targets have incoming references from **103 distinct base-game vehicle IDs** and **14 distinct mod vehicle IDs**. The target copy values are ResourceTable match rows/locations from the installed-root scan, not counts of mounted runtime instances.

## 2. Source bundle provenance is not vehicle-only

The lexical source-bundle categories for all 119,407 edges to the 55 targets are:

| Source category | Incoming edges |
|---|---:|
| Hawaii / track-unit paths | **88,853** |
| Vehicle-identified paths | 26,796 |
| Mod paths | 3,145 |
| Global paths | 352 |
| Sound paths | 52 |
| EN_US paths | 51 |
| GameLogic paths | 48 |
| UI paths | 40 |
| Character paths | 9 |
| Vehicle-unidentified paths | 61 |
| **Total** | **119,407** |

The Hawaii/track-unit category alone accounts for 74.4% of the incoming edges to these 55 targets. `vehicle` is a lexical path class for bundles containing a `VEH_<id>` identity; it can include shared `VEHICLES/*` bundles and is not restricted to the two GT-R HI/LO files. `mod` is also a path class and therefore does not exactly equal the foreign-mod-vehicle edge counter in the preceding table.

This distinction is especially important for SamplerState. The five `0x07` targets account for 108,531 edges (90.9% of the 55-target edge total), but **88,817 of those edges come from Hawaii/track-unit paths** and 17,104 from vehicle-identified paths. The 108,531 figure must not be described as 108,531 references from cars.

### SamplerState detail

| Full ResourceID | Incoming edges | Distinct base foreign vehicles | Base foreign-vehicle edges | GT-R edges | Foreign mod-vehicle edges | ResourceTable rows (non-mod / mods) |
|---|---:|---:|---:|---:|---:|---:|
| `0x000000000A6A777F` | 80,066 | 103 | 11,905 | 130 | 1,678 | 403 (379 / 24) |
| `0x000000002F914FD5` | 27,466 | 103 | 4,095 | 46 | 415 | 400 (382 / 18) |
| `0x000000002E0D7D60` | 393 | 103 | 363 | 4 | 26 | 212 (197 / 15) |
| `0x000000006DD82A74` | 393 | 103 | 363 | 4 | 26 | 212 (197 / 15) |
| `0x000000009A8CB689` | 213 | 100 | 192 | 2 | 19 | 213 (194 / 19) |

The two dominant SamplerState IDs contribute 107,532 edges combined. Four of the five SamplerState targets have all their incoming source edges under source `type_id 0x02`; the second target also has source type IDs `0x216`, `0x50` and `0x51`. `0x02` is the established Material type in this map. The additional numeric source types are intentionally left unnamed here rather than guessed. This source-type count is separate from the target's own `0x07` SamplerState type.

## 3. GenesysObject graph-node schemas

All 44 GenesysObject targets have ResourceGraph schema labels. The labels below are copied from the graph report; they are not names inferred from incoming source types. Counts and edge totals reconcile to 44 targets, 9,118 incoming edges and 7,885 foreign base-game vehicle edges.

| ResourceGraph node schema | Targets | Incoming edges | Base foreign-vehicle edges |
|---|---:|---:|---:|
| `Genesys.Gen.CameraGameplayShakeEffect` | 1 | 220 | 184 |
| `Genesys.Gen.Corona` | 11 | 2,177 | 1,933 |
| `Genesys.Gen.Light_Cone` | 1 | 201 | 180 |
| `Genesys.Gen.Light_ProjectedTexture` | 2 | 426 | 376 |
| `Genesys.Gen.Light_Spot` | 3 | 614 | 551 |
| `Genesys.Gen.MixerChannel` | 2 | 733 | 636 |
| `Genesys.Gen.NitrousParameters` | 8 | 2,094 | 1,820 |
| `Genesys.Gen.PassbySequenceBehaviour` | 1 | 12 | 8 |
| `Genesys.Gen.Sequence` | 3 | 36 | 24 |
| `Genesys.Gen.SoundDistanceFalloff` | 2 | 1,324 | 1,017 |
| `Genesys.Gen.TyreVfxBehaviour` | 1 | 35 | 26 |
| `Genesys.Gen.VehiclePaint` | 3 | 268 | 236 |
| `Genesys.Gen.Vehicles.PerformanceUpgrades` | 1 | 181 | 166 |
| `Genesys.Gen.Vehicles.VehicleCategoryInfo` | 1 | 73 | 64 |
| `Genesys.Gen.WheelDamage` | 4 | 724 | 664 |
| **Total** | **44** | **9,118** | **7,885** |

These schemas describe a varied set of effects, audio, paint, vehicle configuration and damage-related graph nodes. The 44 should not be treated as one homogeneous asset class or mistaken for the vehicle's 3D geometry. The four Material targets, two Texture targets and five SamplerState targets have no corresponding schema label in the current graph-node-use projection; their schema/semantics remain opaque here.

## 4. Donorless package implications

For this GT-R sample, the 55 IDs are **base-game cross-vehicle usage candidates**, not yet guaranteed globally shared resources. The evidence establishes serialized import references from other base-game vehicle paths and direct ResourceTable locations in the scanned catalogue. It does not establish that the matching contexts are mounted when an ADDON is loaded, nor that copies with the same full ResourceID have interchangeable payloads.

Do not renumber or clone these 55 merely because they occur in the GT-R graph. Equally, do not omit them as unconditional global dependencies yet. Preserve full 64-bit ResourceIDs and all located variants pending:
1. payload-hash comparison across copies, especially the five high-degree SamplerState IDs;
2. native archive mount and ResourceManager context-attachment order;
3. duplicate full-ResourceID winner/precedence;
4. schema/payload interpretation for the four Material and two Texture nodes whose graph schema labels remain unavailable.

The next package-owned isolation task remains the other part of the 241-node HI/LO graph: determine which Model, Renderable, VehicleGraphicsSpec, physical-definition and collision/ConvexHull nodes form the ADDON-owned HI/LO resource pair and dependency closure. Keep HI and LO independent. The four nodes without any incoming reference also need root/use analysis before deciding whether they are unused or required root resources.

No ResourceID rewrite, bundle mutation, runtime-hook change, or in-game validation is authorised by this report. All results are specific to the scanned MW2012 PC installation and GT-R 435169.

## 5. Reproduction and provenance

This audit is a deterministic aggregation of an already-published incoming-edge ownership JSON; it does not open BNDLs or rescan the PC.

- Input: `gtr-435169-incoming-edge-ownership-audit-v1.json`, blob `5d0d3fe584467177d0fe681991c762119129650f`, SHA-256 `ebdd633ab9ee4666a1c74117576609fe08a7d9dac0dc49f32283708ff2685e92`.
- Output: `gtr-435169-cross-vehicle-graph-node-audit-v1.json`, blob `97e3eecbbf2b6d01c9e24aeb9d045e89db2184f2`, generated by private workflow run `52921426468`; result commit `fd035f17eddfec5bdb6913858b39b265faef53f2`.
- Tool: `research/audit_resource_graph_cross_vehicle_targets.py`, blob `32bbbd8f6841f75424d7bf3f5d184f7172eff846`.
- Tests: `tests/test_resource_graph_cross_vehicle_targets.py`, blob `364f727e54e2b9d57cdd6fc368fbbb536a76a223`.
- Addon Maker `main` commit `7418f128c55b94b5b603b0b5c0308a3764d0a628`; CI run `52921314385` passed (167 tests).
- Workflow: `dumps-and-other-files/.github/workflows/audit-gtr-incoming-ownership.yml`, commit `f9ddb56e6a98d16edec3ae3141af33989ca3d476`.
- Source ResourceGraph and ownership review: `dumps-and-other-files/contexte/GTR_435169_RESOURCE_GRAPH_V3_2026-12-28.md` and the existing per-target ownership JSON.

The report is descriptive only. No package classification was promoted from candidate to a proven runtime ownership state.


## Follow-up completed on 31 December 2026 — the rest of the 241-node graph

The broader classification and asset-payload audit has now been completed; see [GTR_435169_VEHICLE_ASSET_NODE_OWNERSHIP_AND_PAYLOAD_AUDIT_2026-12-31.md](GTR_435169_VEHICLE_ASSET_NODE_OWNERSHIP_AND_PAYLOAD_AUDIT_2026-12-31.md).

- The full 241-node evidence buckets are 55 base-game cross-vehicle, 86 mod-only cross-vehicle, 96 GT-R-vehicle-sources-only and four explicit graph roots. The four roots are VehicleComponent `0x010000000006A3E1`, RaceCarPhysicalDefinition `0x010000020006A3E1`, HI VehicleGraphicsSpec `0x010100010006A3E1`, and LO VehicleGraphicsSpec `0x010200010006A3E1`; they are not orphaned nodes.
- The 71 Renderable/Model/physics asset-type candidates were isolated: 45 Renderable, 16 Model, 5 ConvexHull, 1 Skeleton, 2 AnimationList, 2 PolygonSoupList. None has a base-game cross-vehicle incoming reference in the filtered catalogue. Forty-five are GT-R-only; 26 have mod-only cross-vehicle references.
- HI/LO remains distinct for those 71: 28 HI-only, 35 LO-only and 8 present in both variants. The 45 Renderables and 16 Models are all present in only one of HI/LO in the source graph.
- The 71 targets have 129 ResourceTable match rows in the installed-root audit (79 non-mod and 50 mod-side rows). Do not interpret that as 129 unique resources.
- A separate read-only comparison opened the GT-R source HI/LO pair and one archived Skyline HI/LO mod pair. All 71 targets occur in the GT-R pair; 30 occur in both packages. Among the 30 shared ResourceIDs, 18 have divergent uncompressed payload chunks and 12 are byte-identical. Thirteen also have divergent outgoing import tables; 17 have identical import tables.
- All 12 identical targets are 3 Models, 5 ConvexHull, 2 AnimationList and 2 PolygonSoupList. The 18 divergent targets are 12 Renderables, 5 Models and the single Skeleton. All 12 shared Renderables differ; 5 of the 8 shared Models differ.
- The five SamplerState targets and the rest of the 55 base-game cross-vehicle subset still need their own payload/context audit. The 71-node result does not resolve the shared/duplicate SamplerState question or prove ResourceManager precedence.

This advances the package-owned HI/LO 3D/physics candidate isolation, but it does not mark those resources as definitively owned or prove a standalone 3D runtime. The duplicate-context winner, full import closure, PC payload schemas for unknown nodes and actual donorless in-game loading remain open.
