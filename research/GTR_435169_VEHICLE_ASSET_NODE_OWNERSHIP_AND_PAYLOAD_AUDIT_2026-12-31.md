# GT-R 435169 — full vehicle graph ownership candidates and archived asset payload comparison (31 December 2026)

**Scope:** MW2012 PC GT-R Egoist source VehicleId 435169; HI/LO ResourceGraph union; installed-root incoming-ownership audit; four exact archived vehicle BNDLs from the repository.  
**Status:** read-only classification and byte-level comparison. This does not establish definitive engine ownership, archive mount precedence, or a working donorless runtime.

## 1. Executive result

The 241-node GT-R HI/LO ResourceGraph has now been classified by incoming-reference provenance, exact target BNDL type, ResourceTable locations, and per-variant stream placement.

| Evidence class | Nodes | Meaning |
|---|---:|---|
| Base-game cross-vehicle | **55** | At least one incoming source is a different non-mod vehicle bundle |
| Mod-only cross-vehicle | **86** | Foreign-vehicle incoming references exist, but only from mod paths |
| GT-R vehicle sources only | **96** | Filtered incoming edges originate from GT-R vehicle bundles only |
| Root / no incoming edge | **4** | Explicit graph roots; not orphan resources |
| **Total** | **241** | Full HI/LO ResourceGraph union |

The most useful result for donorless construction is a set of **71 vehicle 3D/physics asset-type candidates** whose target BNDL type is Renderable, Model, ConvexHull, Skeleton, AnimationList or PolygonSoupList. None of these 71 has an incoming cross-vehicle reference from the non-mod game catalogue. This makes them the strongest package-owned candidates in this GT-R sample, but it does not yet prove that each node is mandatory, self-owned or safe to rewrite.

A second audit hashed the uncompressed payload chunks and outgoing import tables for those 71 full ResourceIDs in four exact archived BNDLs:
- all 71 occur in the archived GT-R HI/LO source pair;
- 30 also occur in the archived Nissan Skyline 2027 HI/LO package;
- among those 30, **18 have different uncompressed chunk payloads** and 12 are byte-identical;
- 13 of the 30 also have different outgoing import tables, while 17 have identical import tables.

This demonstrates that a full ResourceID match across vehicle packages is not a guarantee of payload identity. The runtime resolver must not assume that the first or last copy is interchangeable.

## 2. Full 241-node type inventory

The direct ResourceTable target type distribution is:

| BNDL type_id | Reference label | Node count |
|---|---|---:|
| `0x001` | Texture | 37 |
| `0x002` | Material | 48 |
| `0x005` | Renderable | 45 |
| `0x007` | SamplerState | 5 |
| `0x015` | GenesysObject | 76 |
| `0x051` | Model | 16 |
| `0x060` | PolygonSoupList | 2 |
| `0x0B0` | AnimationList | 2 |
| `0x0B2` | Skeleton | 1 |
| `0x303` | ConvexHull | 5 |
| Graph root / no ResourceTable match | Four explicit graph seeds | 4 |
| **Total** | | **241** |

The names above are type-map reference labels taken from the research map; they are not a claim that the PC payload layout for every type has been decoded. The four graph roots have no ordinary target ResourceTable row in this projection and must remain distinct from payload-bearing nodes.

The four root ResourceIDs are:
- VehicleComponent root: `0x010000000006A3E1`;
- RaceCarPhysicalDefinition root: `0x010000020006A3E1`;
- HI VehicleGraphicsSpec root: `0x010100010006A3E1`;
- LO VehicleGraphicsSpec root: `0x010200010006A3E1`.

These four are explicit seeds of the graph, not orphan nodes. No incoming edge is expected merely because the graph walk starts from them.

## 3. The 71 vehicle 3D/physics asset candidates

The candidate set is selected by target BNDL type, not by guessing from a resource name:

| BNDL type_id | Reference label | IDs | HI-only | LO-only | Present in both HI and LO |
|---|---|---:|---:|---:|---:|
| `0x005` | Renderable | 45 | 19 | 26 | 0 |
| `0x051` | Model | 16 | 8 | 8 | 0 |
| `0x303` | ConvexHull | 5 | 0 | 0 | 5 |
| `0x0B2` | Skeleton | 1 | 0 | 0 | 1 |
| `0x0B0` | AnimationList | 2 | 0 | 0 | 2 |
| `0x060` | PolygonSoupList | 2 | 1 | 1 | 0 |
| **Total** | | **71** | **28** | **35** | **8** |

All 71 candidates have zero base-game cross-vehicle incoming edges in the filtered installed catalogue. Their provenance split is:
- **45** are referenced only from GT-R vehicle bundle paths in this filtered catalogue;
- **26** also have foreign-vehicle references from mod paths only;
- **0** have base-game cross-vehicle references.

The ResourceTable match inventory for these 71 nodes contains 129 rows: 79 non-mod locations and 50 mod-side locations. The 79 non-mod rows correspond to the target copies in the source GT-R HI/LO pair; the 50 mod rows are further catalogue copies, not proof that those mods are mounted or that their payloads are interchangeable.

### Why these are package-owned candidates, not proven ownership

The lack of base-game cross-vehicle references plus the source pair's own graph edges is strong evidence that the 71 resources belong to the vehicle package's graphics/physics closure. However:
1. 26 also have mod-only cross-vehicle references, so mods may reuse or replace them;
2. a node's type label does not prove its PC payload structure or required runtime lifetime;
3. ResourceTable presence does not prove that the matched BNDL is mounted in Solo;
4. the four root nodes and their outgoing dependency closure still have to be connected to the package-owned resources correctly;
5. the native ResourceManager's duplicate-context winner is still unknown.

Keep the 71 as the first target set for package-owned resource construction, not as permission to rewrite every field immediately.

## 4. Archived GT-R vs Skyline payload comparison

The read-only comparison opened only the following exact repository paths:

| Bundle | File bytes | ResourceTable rows | Asset candidate rows |
|---|---:|---:|---:|
| `GTR_EGOIST/VEH_435169_HI.BNDL` | 4,144,416 | 829 | 36 |
| `GTR_EGOIST/VEH_435169_LO.BNDL` | 1,580,189 | 602 | 43 |
| `Nissan Skyline 2027/Vehicle files/VEH_435169_HI.BNDL` | 16,866,954 | 851 | 29 |
| `Nissan Skyline 2027/Vehicle files/VEH_435169_LO.BNDL` | 14,751,625 | 617 | 29 |

The comparison hashed 206 non-empty chunks (6,872,266 stored bytes / 15,348,736 uncompressed bytes) and inspected 292 outgoing import references. It compared chunk SHA-256 + uncompressed size and import signatures containing the exact target ResourceID, raw/decoded offset, high-bit flag and padding.

### 4.1 Overlap and payload identity

| Result | Count |
|---|---:|
| Asset candidate IDs audited | 71 |
| Present in GT-R source pair | 71 |
| Present in archived Skyline pair | 30 |
| Present in both pairs | 30 |
| Not present in either pair | 0 |
| Identical payload across observed copies | **12** |
| Divergent payload across observed copies | **18** |
| Identical import tables across observed copies | 17 |
| Divergent import tables across observed copies | **13** |

“Not present in the Skyline pair” means only that the ID was not found in those two archived Skyline BNDLs. It does not imply absence from all mods or the installed game.

### 4.2 Result by target type

| Type | Shared IDs in both pairs | Payload identical | Payload divergent | Import tables identical | Import tables divergent |
|---|---:|---:|---:|---:|---:|
| Renderable `0x005` | 12 | 0 | **12** | 4 | 8 |
| Model `0x051` | 8 | 3 | **5** | 3 | 5 |
| ConvexHull `0x303` | 5 | 5 | 0 | 5 | 0 |
| Skeleton `0x0B2` | 1 | 0 | **1** | 1 | 0 |
| AnimationList `0x0B0` | 2 | 2 | 0 | 2 | 0 |
| PolygonSoupList `0x060` | 2 | 2 | 0 | 2 | 0 |
| **Total** | **30** | **12** | **18** | **17** | **13** |

All 12 byte-identical ResourceIDs also have identical import tables. Five of the 18 payload-divergent IDs retain an identical outgoing import table; they are:
- Renderable `0x0000000004D17B14`;
- Renderable `0x000000003CB1135E`;
- Renderable `0x000000005844820D`;
- Renderable `0x000000005F294614`;
- Skeleton `0x01000000000DCB4E`.

The other 13 payload-divergent IDs also have different outgoing import tables. This is important: replacing only a resource chunk while preserving its old imports would not be a valid generic retargeting rule.

The 12 identical targets are:
- Models: `0x000000001F2AB25E`, `0x00000000804A2B4B`, `0x00000000A849CFCC`;
- ConvexHull: `0x010000000006A3E6`, `0x010000000006A3E7`, `0x010000000006A3E8`, `0x010000000006A3E9`, `0x01000000001C4D60`;
- AnimationList: `0x01000000000F59B2`, `0x0100000000177A8B`;
- PolygonSoupList: `0x01000060000F5458`, `0x01000060000F5462`.

### 4.3 HI/LO comparison boundaries

The direct family comparison is also reported by variant:
- HI: 18 divergent, 11 identical, 1 not comparable;
- LO: 1 divergent, 8 identical, 21 not comparable.

“Not comparable” means that both archived families did not contain that ResourceID in the same HI or LO variant. It is not evidence that the target is missing from the game. The Renderable and Model IDs are variant-specific in the source graph (19/26 Renderables and 8/8 Models split HI-only/LO-only); they must not be collapsed into one assumed cross-variant identity. The single Skeleton ID exists in both variants and differs between the two vehicle packages.

## 5. Donorless package design implications

The first practical package-owned graph slice is now explicit:
1. Preserve all 71 full ResourceIDs and their exact HI/LO graph placement as the comparison baseline.
2. Treat each Renderable/Model whose Skyline copy changes payload as package-private content requiring a deterministic, collision-checked new identity when placed in a different ADDON package. Do not copy its donor ResourceID into multiple simultaneously attachable packages and assume it identifies equivalent bytes.
3. Keep the 12 observed identical-copy targets as *shared/unchanged candidates only*. Their equality in these four archives does not prove a global runtime resource or a guaranteed available context.
4. Keep all import-table differences. The 13 targets with changed imports require graph retargeting of their outgoing edges, not payload-only replacement.
5. Preserve HI/LO separation: 63 of 71 IDs are present in only one variant in the GT-R source graph; only eight share a ResourceID across both variants.
6. Continue the same payload comparison across more vehicle/mod pairs before adopting any universal canonicalization rule.

The five ConvexHull targets are especially useful as a controlled baseline: all five have identical payload/import content in both HI and LO of the GT-R and the archived Skyline pair. But their runtime availability and safe reuse still depend on context mounting and duplicate resolution.

This is still a static, one-donor/two-package sample. It does not prove:
- all supported vehicles use the same type layouts;
- every Renderable or Model is mandatory;
- the correct ResourceManager duplicate wins;
- the standalone runtime can load the package without donor metadata, audio or resource fallback;
- a non-zero independent ADDON 3D resource pair has been validated in game.

## 6. Reproduction and immutable evidence

- Source incoming ownership audit: `gtr-435169-incoming-edge-ownership-audit-v1.json`, blob `5d0d3fe584467177d0fe681991c762119129650f`, SHA-256 `ebdd633ab9ee4666a1c74117576609fe08a7d9dac0dc49f32283708ff2685e92`.
- Full 241-node classification: `gtr-435169-resource-graph-node-reference-classes-v1.json`, blob `c966613b34c4b560d3231d734deb108ff6982ed8`, SHA-256 `8af51df2f4c3d28368389ab52cfe344eba0808d83c7f520af3133febf0996e09`.
- 55 base-cross summary: `gtr-435169-cross-vehicle-graph-node-audit-v1.json`, blob `97e3eecbbf2b6d01c9e24aeb9d045e89db2184f2`, SHA-256 `81af2cf24d3ebfbcd80e83cd8595be4048b103716c2c95abe349cc68cb7792d4`.
- Archived payload comparison: `gtr-435169-archived-graph-asset-payload-comparison-v1.json`, blob `7a93ab5d6825c9f2e91cfa639d1f37ee8115b3f3`.
- Addon Maker tool `research/audit_resource_graph_node_reference_classes.py`, blob `87eb9cc0f0ba15ce4e4f9c7e57f781a1ea6cbb79`; tests blob `caa96e51bd79ee5ca041df34018498ad070b38dc`.
- Addon Maker tool `research/inspect_archived_graph_asset_payload_copies.py`, blob `3438e3ab42701d519c93c0841c266c70ddbab537`; tests blob `7800e9d1d5fca268c88d676eb714dc4e58d00154`.
- Addon Maker `main` commit `01746f439bf7615b652ff44116a38e3fc0661155`; CI run `52923670768` succeeded (173 tests).
- Private audit workflow run `52923721824` succeeded; generated report commit `5b7d0bedc8b7548c74f9db0c3786e8f32e240559`.
- Source bundle content SHA-256 values are embedded in the JSON report under `summary.bundle_metadata`.

The inspection was read-only. No local PC scan, BNDL write, NFS13Fix runtime change, build or in-game test was performed.
