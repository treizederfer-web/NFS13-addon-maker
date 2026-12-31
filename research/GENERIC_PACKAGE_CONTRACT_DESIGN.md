# Generic ADDON Package Contract and Resource-Graph Design

**Status:** architectural target agreed on 2026-12-28. This is a design document, not a claim that the generic retargeter or no-donor builder exists.

## 1. Non-negotiable end goal

Addon Maker is a vehicle package compiler. It must support any PC MW2012 vehicle whose resources and schemas can be understood by the supported toolchain, not only cars matching the previously validated GT-R profile.

The output is a standalone ADDON package. NFS13Fix Plus loads the package through a stable generic runtime; it must not need new source code, a new ID list or a plugin update for each car.

A general system is not one that silently guesses every unknown layout. It is one that discovers supported layouts from schemas/resource graphs, validates what it understands, reports unsupported constructs precisely, and refuses unsafe output rather than borrowing a donor vehicle.

## 2. Two real creation modes, one shared backend

### REPLACE → ADDON

Input is the actual vehicle being ported. Its own complete vehicle-owned resource graph is the source material.

Required sequence:
1. Read immutable HI/LO BNDLs and record hashes.
2. Identify vehicle roots by verified schemas/types and semantic links, not fixed low IDs or one donor fingerprint.
3. Build the typed dependency closure. Traverse data-resource edges and include every supported owned resource class, including object, collision/ConvexHull, graphics and other relevant typed resources.
4. Separately classify schema/type metadata, runtime key aliases, own-identity fields, semantic references, shared/global resources and unresolved edges.
5. Use global incoming-reference evidence plus semantic/type/ownership evidence to decide whether a resource is package-owned or shared. An incomplete scan with no incoming edge does not prove exclusive ownership.
6. Allocate collision-free target ResourceIDs across the complete 64-bit namespaces; do not constrain allocation to sourceID + a small delta.
7. Rewrite import ResourceIDs and only those own-identity GCID/UniqueId fields whose schema semantics have been proven. Leave shared/global references and ordinary semantic IDs unchanged.
8. Serialize HI/LO to staged output, reopen with an independent reader, verify import closure, IDs, streams, schema fields, semantic values and resource counts.
9. Publish atomically only after all validations pass. Source BNDLs must remain byte-identical.

### FROM SCRATCH

Input is a technical specification and supported 3D/material/texture/collision assets. It contains no vehicle HI/LO pair, donor ID, donor resource IDs or copied donor vehicle graph.

Required sequence:
1. Build a complete new BND2 container/resource graph using documented Genesys schema constructors and serializers.
2. Generate vehicle identity, physical definition, handling, powertrain/gearbox, aero, suspension, collision, graphics/model/material/texture and required associated resources.
3. Allocate every new resource identity in the appropriate namespace with collision checks.
4. Resolve only explicitly approved game-shared resources.
5. Compile/import provided assets and connect them to the new vehicle graph.
6. Serialize HI/LO, reopen independently, validate all required roots, imports, pointers, arrays, stream placement and semantic read-back.
7. Produce the same package contract and validation report as REPLACE.

A placeholder workspace or an approximate donor model is not a FROM SCRATCH implementation.

## 3. Shared typed resource-graph model

Each node should retain at least:
- complete ResourceID (64-bit);
- type ID and decoded type/schema;
- HI/LO variant and stream/chunk location;
- schema fields, including pointer/offset/array/count relationships;
- candidate own-identity fields with evidence;
- incoming/outgoing import edges and edge type;
- ownership classification and confidence/evidence;
- source package/source vehicle information for reports only.

Each edge must not be treated as equivalent:
- import/resource reference;
- Genesys type/schema metadata reference;
- inline/pointer/array traversal inside an object;
- own-identity GCID field;
- semantic vehicle ID or gameplay reference;
- runtime key/symbol lookup;
- external shared/global dependency.

The graph engine should separate discovery, ownership classification, identity allocation, rewriting and validation. A change to one phase must not silently alter the others.

### Ownership classes

- **vehicle_owned:** generated/copied into this ADDON and eligible for new identity allocation.
- **game_shared:** external game resource with documented purpose and runtime lifetime; keep its reference unchanged.
- **addon_dependency:** optional future dependency on another versioned package; only after deterministic dependency resolution and lifetime ownership are implemented.
- **unresolved:** unknown ownership, missing target or ambiguous semantics; blocks publication when mandatory.

### Package-owned ResourceID isolation across concurrently loaded ADDONs

The native child-import resolver is manager-wide: a child ResourceID can be resolved from the primary map or any attached resource context, without being restricted to the parent's package. Therefore, package-local uniqueness is insufficient.

**Normative requirement:** every resource owned by an ADDON package must receive a deterministic full 64-bit ResourceID that is unique across every other package-owned resource that may be loaded/attached at the same time. The allocator must validate against the installed game's resource catalogue and all concurrently loadable ADDON package graphs before publication.

Allocation contract:

1. Use an immutable, canonical package identity (prefer an explicit stable package ID; a normalized slug plus vehicle ID may seed it, but display names are not identity).
2. Derive each resource identity from a versioned, domain-separated deterministic function of the package identity and a stable logical resource key. Include the valid ResourceID namespace required by that resource family; do not assume BNDL `type_id`, ResourceID.high32, VehicleId, GameChangerID and other UniqueId values are interchangeable.
3. A logical resource paired between HI and LO must retain the same full ResourceID in both variants. A genuinely variant-specific resource must have its own stable logical key and distinct identity. Keep HI and LO graphs separate; do not merge them to achieve identity reuse.
4. Check the resulting full 64-bit IDs against native/game resources and every package-owned ID in the complete install/package catalogue. Detect duplicates before writing; fail closed or apply a deterministic, recorded collision-resolution procedure. Never resolve a collision by load order, by changing an existing package silently, or by borrowing a donor resource.
5. Preserve `game_shared` ResourceIDs unchanged and record the explicit shared dependency. Do not allocate a private replacement merely because a shared node is imported by a package.
6. Keep schema-proven own-identity GCID/UniqueId fields in their separate identity domains. Rewrite them only where schema semantics and graph evidence prove they are owned identity fields; do not blindly copy the ResourceID hash into them.
7. Emit the package identity, allocator algorithm/version, logical-key→full-ResourceID mapping, collision-check scope and validation result in the conversion report.

A hash-derived candidate alone is not proof of uniqueness: the global full-64-bit collision check is mandatory. The exact namespace pools and allocator implementation must follow the resource-family evidence; this contract does not authorize inventing an engine namespace or rewriting unresolved/shared identities.

Never infer ownership from:
- ResourceID low32 distance from vehicle ID;
- a hard-coded list of sourceID offsets;
- a single known vehicle's exact number of children;
- missing incoming references in one/two source BNDLs;
- a UniqueId field solely because it equals a low32 value without checking schema semantics and graph evidence.

## 4. Lessons from the validated GT-R / inspected Supra

The previous GT-R V4 profile proves one concrete car layout, not a Chameleon format rule.

The Supra 122682 reports demonstrated why numeric-profile retargeting is insufficient:
- the physical definition imports five ConvexHull nodes at deltas 5442, 5443, 5444, 5445 and 397809, not five resources at sourceID +4..+8;
- HandlingBehaviour is at source delta 2459, beyond the current +0x100 retarget window;
- VehicleComponent links additional objects such as VehicleCameraContainer, HandlingBehaviour, Vehicle_Sound, VehicleCategoryInfo, ControlMesh and TyreVfxBehaviour;
- resource IDs, GenesysType metadata, GCIDs and semantic UniqueId fields need separate handling.

The 2026-12-28 full incoming-import scan for the Supra graph found 3,853 filtered edges and no unresolved edges in the scanned root, but every edge target had multiple matching resource-table locations. The root also contained installed mods. Classification was therefore scoped to serialized BNDL import tables in that root. It did not prove global runtime ownership or absence of non-import references.

The resulting classification is evidence for further analysis, not a blanket ownership rule:
- 24 graph ResourceIDs had observed incoming refs from other game BNDLs;
- 30 were observed only from the same Supra HI/LO pair in that scanned import catalog;
- 4 roots had no incoming edges observed.
The 24 externally referenced resources must not be renumbered in place. Clone/rewire only if semantics require package-private data; otherwise preserve a proven shared dependency. The 30 pair-only resources are candidates for deeper ownership validation, not automatically owned. Four root resources are not automatic allocator candidates.

See the companion file `SUPRA_122682_GLOBAL_IMPORT_CLASSIFICATION_2026-12-28.md` in dumps-and-other-files for scope and counts.

## 5. Current implementation blockers (main audited 2026-12-28)

### Manifest generation

`src/nfs13_addon_maker/manifest.py`:
- `build_addon_manifest()` currently requires `donor_vehicle_id` as a mandatory argument.
- It writes `donorVehicleId` to the manifest.
- This is current schema-v1 compatibility behavior, not the target contract.

### CLI orchestration

`src/nfs13_addon_maker/cli.py`:
- conversion defaults donor_id to source_id when the optional `--donor-vehicle-id` is omitted;
- the plan command still describes/uses the verified V4 identity retarget profile;
- conversion's current manifest creation passes donor_vehicle_id into the manifest builder.

Removing this argument from the CLI before the runtime supports package-owned resource routing would only hide the dependency.

### Identity retargeter

`src/nfs13_addon_maker/retarget.py`:
- `_identify_bundle()` hard-requires the five physical child IDs in namespace 0x01000000 at sourceID +4..+8.
- `build_id_map()` constrains candidate resource/GCID identities to sourceID..sourceID+0x100.
- The target ID is also required to leave a +0x100 range.
- own GCID updates are currently associated with the narrow ID map/profile assumptions.

Replace these rules with the graph model above. Do not simply remove the child guard or increase the numeric range. The implementation must discover the actual typed graph and prove ownership before allocating or rewriting.

## 6. Manifest / package contract direction

The package contract is shared by Addon Maker and NFS13Fix Plus. The Maker is the producer/compiler; NFS13Fix is the consumer/runtime. They need a single versioned specification plus compatibility fixtures.

Conceptual package contents:
- `addon.json`: package schema version, vehicle/manufacturer identity, bundle paths, runtime compatibility, display metadata;
- HI/LO BNDLs;
- optional generated resource catalog mapping runtime lookup symbols/context to typed ResourceIDs/streams;
- explicit shared/global dependencies;
- SHA-256 hashes and conversion/validation report.

The actual catalog is not optional if runtime key-to-ResourceID mapping cannot be derived unambiguously from BNDL contents at startup. The final decision must follow the runtime lookup audit, not preference.

ResourceID must be serialized as a 16-hex-digit string. Vehicle ID can remain a constrained integer if the engine's signed/unsigned rules are proven.

No executable scripts, per-package DLL hooks or per-vehicle code. The runtime can maintain compatibility with the current schema v1 temporarily, but a true standalone package schema must omit mandatory donorVehicleId. A schema v2 example must not be treated as released until the runtime contract and parser/loader are implemented together.

## 7. Runtime integration contract

The consumer requires:
1. package discovery with isolated validation;
2. deterministic registration of manufacturer and vehicle metadata;
3. a vehicle-context lookup path that survives nested resource requests;
4. resource routing keyed by package context plus the true lookup identity/type/variant, not a donor alias;
5. exact resolution of vehicle-owned resources from the package's own bundles;
6. an explicit allowlist/manifest for shared resources;
7. a defined failure path for mandatory unresolved resources;
8. bounded native allocations and rollback-safe publication.

The runtime audit must determine the meaning of every native 32-bit key before building the catalog. A key passed to a native resource lookup is not assumed to be ResourceID.low32. For handling, physical, sound, competitor sound, camera, upgrade, collision, model and other resources, document the producer of the key, request context, BNDL relation and current fallback behavior.

## 8. Conversion report and package validation

A package should carry or generate a reopenable report containing:
- creation mode and source/input file hashes;
- source/target vehicle IDs and package identity;
- HI/LO root identities and resource counts;
- every discovered node and typed dependency edge;
- ownership classification with reason/evidence;
- ID allocation table and all import/own-identity rewrites;
- unchanged external shared references;
- unresolved/unsupported resources and their severity;
- schema versions and stream placement;
- semantic physics read/write results;
- independent reopen/read-back checks;
- asset importer/geometry/material/texture/collision status;
- final package hashes.

The package publisher must refuse a package with an unresolved mandatory edge, target ID collision, inconsistent HI/LO graphs or failed read-back. Source BNDLs are immutable.

## 9. Required test strategy

### Unit / synthetic
- variable root IDs and namespace prefixes;
- arbitrary child counts and ResourceID deltas;
- multiple streams and duplicate resource IDs in different bundle tables;
- package-owned/shared/unresolved graph cases;
- own GCID versus unrelated UniqueId fields;
- collision handling against existing game IDs and other installed packages;
- pointer → array → pointer and inline array storage paths;
- malformed graphs, missing imports and rollback behavior.

### Real retail inputs
- validated GT-R 435169;
- Supra 122682;
- at least two more vehicles with materially different object/physical/graphics layouts;
- clean retail import catalogs where possible, distinct from a modded install root.

### Package/runtime acceptance
- two ADDON packages load together with disjoint vehicle and resource identities;
- neither package can resolve the other's private resources accidentally;
- a donorless manifest loads in the runtime with no donor alias;
- missing required resources cause an explicit package failure;
- Solo Free Roam verifies list selection, CarSwap, handling/physics, model, collision, audio, upgrades and reload behavior.

## 10. Implementation order

1. Finish runtime request/context/key audit in NFS13Fix Plus.
2. Finish the typed resource graph and ownership model in Addon Maker.
3. Lock the shared manifest/catalog contract from the evidence above.
4. Implement collision-free identity allocation and REPLACE graph transform.
5. Validate more real vehicles and independent read-back.
6. Implement the generic NFS13Fix Package Registry and Resource Resolver.
7. Coordinate v2 manifest writing/parsing and keep explicit legacy-v1 migration.
8. Implement FROM SCRATCH BND2/Genesys construction and asset import.
9. Complete multi-package Solo Free Roam tests.
10. Performance optimization only after functional portability is proven.

The next immediate Addon Maker task is generic graph discovery/ownership classification, while NFS13Fix work continues the resource lookup lifecycle audit. Do not implement donorless parsing before the runtime resource map is understood.


## 11. Production graph-walker audit (2026-12-28)

The current production graph helpers are not yet a generic ResourceGraph engine:

- §genesys.py::reachable_objects§ follows import edges only when the target type is TYPE_OBJECT (0x015). It does not traverse ConvexHull (0x303) or GraphicsSpec (0x106) dependencies.
- §scalar_unique_id_fields§ reads only inline scalar UniqueId fields with type UNIQUE_ID_TYPE, size 4 and flags 0.
- §update_unique_id_fields§ rewrites those scalar values only when they fall in sourceVehicleId..sourceVehicleId+max_delta; the default max_delta is 0x100. This is schema-aware field access, but ownership is still inferred from the numeric window.
- §retarget.py::_identify_bundle§ finds VehicleComponent and RaceCarPhysicalDefinition through their GCID and schema, finds GraphicsSpec by low32(vehicle ID), has a +23 HandlingBehaviour fallback, and hard-requires the five physical child IDs source+4..+8.
- §build_id_map§ includes the fixed roots/children and rejects IDs outside the +0x100 identity window.
- The read-only §research/inspect_resource_graph.py§ is broader: it reports OBJECT, CONVEX_HULL and GRAPHICS_SPEC nodes, and imports to those node types. Its FOLLOW_TYPES set is still only TYPE_OBJECT, so ConvexHull and GraphicsSpec are reported as leaves rather than recursively traversed dependencies. Its incoming-reference index is scoped to the supplied HI/LO pair.
- The BNDL reader itself retains full 64-bit ResourceID, type_id and stream; it supports duplicate ResourceIDs across streams and can remap IDs/imports using an explicit map. It does not currently determine ownership or generate that map.
- There is no production §resource_graph.py§ module in the current source tree. Resource-graph ownership/discovery remains a research diagnostic plus profile-bound retargeter.

Next Maker implementation should add a production graph abstraction only after tests define typed edge semantics. The first safe milestone is read-only generic graph inventory (all supported node/edge types, explicit HI/LO matching and external reference classification), followed by an ownership classifier that refuses ambiguity. Do not turn the research inspector's local incoming-owner boolean into a production ownership decision.

Current code references: §src/nfs13_addon_maker/genesys.py§, §src/nfs13_addon_maker/retarget.py§, §research/inspect_resource_graph.py§, §src/nfs13_addon_maker/bndl.py§.


## 12. Read-only graph traversal milestone — implemented and CI-verified

Commit `52b711a9489fd109933b5752f4f2659cd29d48db` changes the research inspector's follow set from only TYPE_OBJECT to all supported data-node types in NODE_TYPES:
- GenesysObject (0x015)
- ConvexHull (0x303)
- GraphicsSpec (0x106)

GenesysType (0x014) remains a distinct schema-metadata category and is not recursively treated as vehicle payload. This is intentionally a small read-only discovery change; it does not change `retarget.py`, rewrite IDs, or classify ownership.

Commit `b6ed177d9832e06b7f2ba03b71531adf058ca616` adds a synthetic regression test where a GraphicsSpec imports a ConvexHull which itself imports another GraphicsSpec. GitHub Actions run **52289606295** completed successfully (`Python tests`, conclusion `success`).

Next evidence step: run the expanded inspector against the existing GT-R and Supra HI/LO source bundles and compare graph/resource/import counts with the earlier reports. Do not infer new ownership from increased graph reachability alone; external incoming-reference and schema semantics remain required.


## 13. Existing Supra report reveals a previously untraversed GraphicsSpec import branch

The existing `supra-resource-graph-report.json` was re-read after widening the walker. It was generated by the previous inspector version (`pc-retail-typed-resource-graph-inspection-v1`) and contains, per variant:
- 57 discovered nodes: 51 GenesysObject, 5 ConvexHull, 1 GraphicsSpec;
- 62 data edges;
- 1 unresolved import in the old report;
- the root GraphicsSpec resource has **95 imports** in HI and **95 imports** in LO.

The previous walker recorded the GraphicsSpec node and its import_count but did not enumerate those 95 imports because it only followed TYPE_OBJECT. Therefore the old 57-node graph is not a complete graphics dependency closure. The newly widened read-only walker is expected to expose these edges and any additional recognized data-node targets they lead to; exact additional node/edge/unresolved counts require running the new script on the actual source HI/LO BNDLs.

This is a high-priority real-input validation, but it does not yet establish that all 95 imports are vehicle-owned. GraphicsSpec dependencies may include shared schema/material/texture/graphics resources or unsupported types. Every type and edge needs classification, plus global incoming-reference and schema/runtime evidence before the retargeter can copy or rewrite it.


## 14. Report profile versioning and real-input command

The first recursive inspector generation used profile **pc-retail-typed-resource-graph-inspection-v2** and output **resource-graph-report-v2.json**. It followed GenesysObject, ConvexHull and GraphicsSpec, but stopped at other data-resource types. Those v2 reports are useful historical evidence, not the complete generic dependency closure.

The current inspector emits profile **pc-retail-typed-resource-graph-inspection-v3** and defaults to **resource-graph-report-v3.json**. It follows imports from every locally resolved resource type except GenesysType (0x014), which remains separately classified as schema metadata. Missing imports are reported with owner type and stream; they are not automatically treated as missing assets because the target may live in another game BNDL.

Read-only command template for the exact source HI/LO pair:

~~~powershell
$env:PYTHONPATH = (Join-Path $PWD "src")
.\.venv\Scripts\python.exe .\research\inspect_resource_graph.py --hi "<exact source HI BNDL path>" --lo "<exact source LO BNDL path>" --source-vehicle-id 122682 --output ".\supra-resource-graph-report-v3.json"
~~~

Repeat with source ID 435169 and the exact GT-R source HI/LO pair. The tool opens the input bundles and writes only the JSON report; it does not rewrite either input BNDL. Keep the v1/v2 reports as historical evidence and do not overwrite or relabel them.

## 15. Final CI verification for report v2

The profile-versioning follow-up is included in code commit `18b2ab75aeedd2887c0971d47009261fa707c1c5`; the matching regression assertion is in `8352d3e02603839bf0c2de793e56377cc13e2b94`. GitHub Actions run **52290357368** completed successfully. The unittest job executed **116 tests**, and `test_graph_walk_follows_graphics_and_convex_hull_imports` passed.

No package BNDL was opened or modified by this CI run. The real Supra/GT-R v2 inspection remains separate and must use the exact source HI/LO pairs that generated the v1 reports.


## 16. Stream-aware and ambiguous-target reporting milestone

The v2 inspector now makes duplicate/multi-stream target resolution explicit:
- _key() already distinguishes resource entries by full ResourceID, stream and in-memory entry identity.
- Edge records now include target_type_ids, target_streams and ambiguous_target_type.
- _edge_kind() reports ambiguous_target_types whenever one ResourceID resolves to more than one type in the active bundle, rather than silently selecting the first known type category.
- This is diagnostic only; it does not decide which stream the native runtime uses. ResourceID + type + stream + runtime request context must still be mapped before retargeting or loader routing.

Commits:
- Inspector: `e863130ee2adb9a0c0cf3c5f15d9f130266f2c0f`
- Synthetic test: `6166d7794f0caa67351fe73fe8df89a3eb38801b`
- GitHub Actions run **52291050169**: success; **117 tests**. Both the recursive GraphicsSpec/ConvexHull test and the duplicate ResourceID across stream 0/2 with mixed target type test passed.

The new test demonstrates that two local entries sharing one ResourceID but appearing in streams 0 and 2 are both kept in the discovered node list, and the importing edge is explicitly flagged as ambiguous across target types. This is an important safeguard: do not collapse entries solely by ResourceID or infer a single runtime target from an arbitrary match.


## 17. Generic all-type BNDL import closure — implemented and CI-verified

The v3 inspector removes the previous NODE_TYPES traversal allowlist. It now follows every locally resolved BNDL resource import, regardless of the target resource type, and stops only at GenesysType (0x014), which remains schema metadata rather than vehicle payload.

This change matters because the GT-R/Supra data shows real dependencies behind non-Object resource types. A generic compiler cannot assume every data branch is a GenesysObject, ConvexHull or GraphicsSpec. For every edge it continues to preserve full ResourceID, target types and streams; when the target is missing from the current HI/LO pair, the report records the owner resource type and stream and whether a match exists in the opposite variant.

Synthetic regression test:
- GraphicsSpec → resource type 0x051 → resource type 0x0B0 → resource type 0x060.
- All three non-GenesysType targets must appear as graph nodes and both nested edges must be followed.
- GenesysType schema metadata must remain outside the data graph.

Commits:
- Inspector: **bce10bf38bbabca4c58ca1b994c92cbe641f2a53**
- Test and v3 profile assertion: **ba629da721450e3303ecaca0635e4e3dc515fbf1**
- GitHub Actions run **52293887252**: success; **120 tests** executed. Both the earlier GraphicsSpec/ConvexHull recursive test and the new arbitrary-data-type chain test passed.

The first run briefly failed because one earlier regression still asserted profile v2; the assertion was updated to v3 and the final run passed. This milestone changes only the read-only research inspector and synthetic tests. It does not change retarget.py, classify ownership, allocate IDs, or write any BNDL.

## 18. GT-R 435169 ResourceGraph v2 real-input findings (historical partial graph)

A real-input v2 report for GT-R 435169 was available in the working artifacts and has been analysed. It predates the new v3 all-data-type closure, so use it as an intermediate snapshot, not as the final generic graph.

Per HI and LO:
- 84 discovered entries: 78 GenesysObject (0x015), 5 ConvexHull (0x303), 1 GraphicsSpec (0x106);
- 258 data edges, 148 imports not found in the supplied HI/LO pair, and 916 schema-metadata edges;
- 78 nodes with a schema-declared own-identity GCID matching ResourceID.low32;
- 3 nodes without incoming references observed within that bundle pair.

The GraphicsSpec root has 95 imports in each variant:
- 72 targets are not present in the supplied HI/LO pair (not proof that the assets are absent from the game; they may be global/shared BNDL dependencies);
- 19 resolve locally to non-GenesysObject data types: 17 × 0x051, 1 × 0x0B2, and 1 × 0x060;
- 4 resolve locally to GenesysObject (0x015).

Across the full v2 graph edge census, additional local non-Object imports include 2 × type 0x0B0. The v3 inspector will now recursively follow these and any further locally resolved data types instead of stopping at the first non-allowlisted type.

HI/LO comparison after normalizing the paired GraphicsSpec root identity:
- the set of discovered ResourceIDs is the same;
- 7 GenesysObject resources change stream placement between HI and LO;
- 18 logical GraphicsSpec imports differ between variants: 17 type 0x051 targets and 1 type 0x060 target;
- therefore the variants share most graph identities, but they are not interchangeable. The writer must preserve per-variant stream placement and per-variant GraphicsSpec references.

The 148 pair-local unresolved imports are owned by these source schemas:
- 72 from the GraphicsSpec root (type 0x106);
- 33 from Genesys.Gen.Sequence;
- 33 from Genesys.Gen.Corona;
- 8 from Genesys.Gen.VehicleVfxBehaviour;
- 2 from Genesys.Gen.Light_ProjectedTexture.

Do not label those as missing mandatory assets until a global BNDL import-catalog scan has checked whether they resolve elsewhere. Likewise, the 78 GCID matches and the small count of pair-local external owners are identity/reference evidence, not automatic ownership authorization.

Historical report files were retained locally:
- raw v2 JSON SHA-256: 55685ee7aba27d26ab8cb5d2120e59540755f9ba936511c4ae8c29cf41ce7482;
- root-normalized v2 JSON SHA-256: a6be8afaf73d2d8bb616e03a4f5a26daa63a9e2a12bcfa5847fa94e320927803;
- normalized ZIP SHA-256: a6b605f16fddba982a4d06b44597c21bb86ce0ea48a31ebb338b4cec768df3dd.

Next real-input validation is to run the new v3 inspector on the same GT-R source pair and then on Supra 122682, preserving both old report files for direct comparison. The v3 result should expose any imports nested behind 0x051/0x0B0/0x0B2/0x060 and give their type/stream/import-count details. Global ownership classification remains a separate step.


## 19. Resource type name registry — diagnostic labels only

A reference-name table now exists in `src/nfs13_addon_maker/resource_types.py`. The read-only v3 inspector annotates:
- every discovered resource node with `type_name`;
- each import edge with `target_type_names`;
- each local target detail with `type_name`;
- unresolved imports with readable `other_variant_type_names` when the opposite variant contains a match.

The current type-name list is transcribed from BNDLExplorer `bndlx/restypes.py` at revision `9e2ed011d9497adc417c203798304d2c0fa34e5b`. BNDLExplorer explicitly attributes the names to PS3 prototype debug data. Treat these labels as a cross-platform research aid, not proof that PC payload layouts are identical or fully decoded. A readable type name is not a schema, a semantic ownership decision or permission to rewrite that resource.

Useful labels for the real GT-R report include:
- `0x051 Model`;
- `0x060 PolygonSoupList`;
- `0x0B0 AnimationList`;
- `0x0B2 Skeleton`;
- `0x0B3 Animation`;
- `0x106 VehicleGraphicsSpec`;
- `0x303 ConvexHull`.

Unknown values get a stable fallback such as `Type 0x0FE`. Do not add a type to the known table merely because an import edge or filename suggests a name; require an authoritative/traceable reference and record its provenance.

Implementation:
- Type table commit: `c3c750ccf19bdb439f5b6d737e266162c4ac07df`.
- Inspector annotations: `a52e7d9478b1a8609e3f4f581a910ab4acad82cd`.
- Tests: `69710a2aa06068c6b29fa81cd5806ac46f015b8c` introduced the assertions; `568a635721608445e90ee2371d28dcbc08f3549d` fixed the cross-class helper call.
- GitHub Actions run **52295091433**: success; **123 tests** executed.

This changes diagnostics only. It does not change all-type traversal, type-specific parsers, runtime routing, ownership classification or retargeting. The next step is to use these labels in the v3 GT-R/Supra reports, then decode actual PC payload formats for the types that form vehicle-owned branches.


## 20. Product roadmap alignment — five phases, Phase 1 is the active gate (2026-12-28)

The canonical product roadmap is `dumps-and-other-files/contexte/MASTER_SPEC_NFS13_ADDON_PLATFORM.md`. This Maker design is scoped to the content/package compiler and Phase 1 prerequisites. The five phases are:

1. **Phase 1 — donorless Package System (immediate):** v2 package contract without `donorVehicleId`; separate HI/LO graphs; generic resource identity/ownership/catalog; runtime Package Registry and Resource Resolver. Maker must emit only packages whose resource graph and dependency classification can be validated.
2. **Phase 2 — Forza Motorsport 2/4 Auto-Port:** Blender Headless extraction of models, modular parts, HI/LO LODs, ConvexHull and physics. This starts only after donorless runtime validation.
3. **Phase 3 — Garage / ProStreet builds:** modular body/aero and removed parts; stance; exhaust-to-sound; Shift 2 preset plus DDS vinyl editor; engine swap; Grip/Drift tyres; four specialization packs and body-kit unlocks; beta weapons.
4. **Phase 4 — career/economy/survival:** split SpeedPoints reputation and spendable currency, reputation Jackspots/extraction, impound/fine, fallback vehicle and Underdog, dynamic HP, service stations, Takedown/Drift/Drag events and reworked Most Wanted rivals.
5. **Phase 5 — optional visual polish:** native DX11 hooks for AO/filtering, without ReShade.

### Phase 1 semantics: source vehicle is not a runtime donor

For **REPLACE → ADDON**, the selected source car is the asset/input package being converted. Its HI/LO graph is read, classified, transformed and emitted. The output must then run without consulting that source car or any other native donor. `sourceVehicleId` is conversion metadata; it is not a runtime `donorVehicleId`.

For **FROM SCRATCH**, there is no source vehicle or donor graph. All vehicle-owned resource nodes are constructed from schemas, technical data and imported assets.

Do not disguise the current runtime donor by setting `donorVehicleId = sourceVehicleId`. Do not remove the field from the writer while the runtime still depends on it. The v2 writer/consumer change is a coordinated contract migration after the resource catalog and lookup context are validated.


## 21. GT-R 435169 ResourceGraph v3 — global import classification preparation

The read-only ResourceGraph v3 report is produced by dumps-and-other-files workflow [52309829600](https://github.com/treizederfer-web/dumps-and-other-files/actions/runs/52309829600). The corresponding findings and user-machine scan command are recorded in `dumps-and-other-files/contexte/GTR_435169_RESOURCE_GRAPH_V3_2026-12-28.md`.

- HI: 167 nodes, 550 data edges, 235 imports unresolved within the HI BNDL, 916 schema metadata edges, 78 own-identity GCID matches.
- LO: 174 nodes, 584 data edges, 235 imports unresolved within the LO BNDL, 916 schema metadata edges, 78 own-identity GCID matches.
- 100 full ResourceIDs are present in both node sets; 241 distinct IDs exist in the union.
- After normalizing the paired GraphicsSpec root identity, 66 HI-only and 73 LO-only IDs remain; 146 stream placement differences remain.
- The graph is read-only. Pair-local unresolved imports are not proof that resources are absent from the game, and no ownership decision is made by this report.

### Exact full-64-bit global import filter — implemented

Commit `2f2ab4379d4c9e254427b8dbc1458b1486091441` adds `--resource-graph-report` to `research/inspect_bndl_import_graph.py`. It reads each HI/LO node's complete ResourceID, retains variant/type/stream provenance, and adds exact full-64-bit targets to the global import scan filter. It does not filter by ResourceID.low32 and does not modify any BNDL.

Commit `a77082cbdd478c97738e0e32494a7a26b54134ea` restricts accepted report profiles to v1/v2/v3 and fixes stream/depth aggregation where a ResourceID occurs more than once in a variant. `research/classify_identity_imports.py` accepts typed graph v1–v3 while preserving exact-ID coverage validation and the no-scan-errors requirement.

GitHub Actions [run 52311041288](https://github.com/treizederfer-web/NFS13-addon-maker/actions/runs/52311041288) completed successfully: compileall and **126 tests** passed.

**Still pending:** run the scanner against the user's complete installed game root `D:\EA\Need for Speed(TM) Most Wanted`, then classify incoming edges. The archived GT-R HI/LO pair alone is insufficient to identify global/shared ownership. Follow the exact PowerShell commands in the linked dumps-and-other-files report. The resulting labels describe serialized incoming BNDL imports only; they are not an ownership oracle.


## 22. VehiclePaint / VehicleColourPalette constructor contract v1 — static reverse (2026-12-29)

The detailed builder contract is now published in [`VEHICLE_PAINT_CONSTRUCTOR_SPEC.md`](VEHICLE_PAINT_CONSTRUCTOR_SPEC.md), current spec commit `f0a1df1054015b106dbe98612ea105280bfcaddf`. This section records the implementation boundary, not a claim that the constructor exists.

### What the native PC path establishes
- `VehiclePaint` schema `0x2AA7`, schema_id `0xACC8E627`, size `0xB0`; BNDL instance is GenesysObject type `0x015`, stream 3 in the sampled GT-R. Its chunk0 is `0xC0` bytes with the schema handle/import table at offset `0xB0`.
- `VehicleColourPalette` schema `0x2AA0`, schema_id `0x9C491DF2`, size `0x1C`; BNDL instance is GenesysObject `0x015`, stream 3 in the sample. `+0x0C` is a schema-declared UniqueId/GameChangerID; `+0x10` is primary paint array and its count link resolves to `+0x19`; `+0x14` is secondary ColourGroup pointer→array→pointer and its count link resolves to `+0x18`.
- A simple palette with one paint and no ColourGroups is the native-supported v1 shape: primary count `+0x19=1`, secondary count `+0x18=0`. Native `sub_584EA0` validates the current key against `VehiclePaint+0x74`; `sub_594560` selects the first primary entry as fallback when the current key is invalid and secondary count is zero.
- CarSwap HSM `row+0x70` is the paint selection key `VehiclePaint+0x74` (`GameChangerID`). It is not the full ResourceID and not `VehiclePaint+0x70`.

### Conservative paint authoring policy
- `VehiclePaint+0x70` is `Display_Texture`. No direct consumer was found in the PC paint resolver, render-state loader, palette validator, selection/name accessors or swatch getters examined; those use material vectors and/or `+0x74/+0x78`. This does not prove a global UI null contract. V1 requires a nonzero, verified image resource under `UI/IMAGES/STREAMED` and treats it as a shared/global reference; it does not duplicate that image in the car BNDL.
- Vectors: `+0x10 DirtColour`, `+0x20 DustColour` (copied to render state only when `VehicleComponent+0x93` is enabled), `+0x30` main linear diffuse, `+0x40` secondary/pearlescent swatch, `+0x50` specular colour, `+0x60` second diffuse/flake channel.
- The eight scalar slots `+0x7C..+0x98` are active inputs to the material state but their public names/units remain unresolved. `+0x9C PaintColour` and `+0x9E Type` are enum-typed Genesys fields backed by separate enum schema resources (`0x01000000000031F6` and `0x01000000000031F0`); observed values are not proof of their labels. `+0xA0 ExpungeCityscape` is a named byte whose operation is unknown; `+0xA1` is an unresolved byte field.
- Therefore v1 is template-preserving only: clone a verified vanilla `VehiclePaint` (candidate silver template `0x0100000000124627`), allocate a new full ResourceID and a new 32-bit `GameChangerID` at `+0x74`, keep a valid `Display_Texture`, and preserve every remaining field. Do not zero-init opaque fields or call the seed a mathematically neutral PBR paint.

### Exact one-paint palette chunk (static derivation; not serializer-tested yet)
- Palette chunk0 length `0x50`; schema handle slot at `0x00`, schema_id at `+0x08`, palette GameChangerID at `+0x0C`; primary pointer `+0x10=0x1C`; secondary pointer `+0x14=0x24`; secondary count `+0x18=0`; primary count `+0x19=1`.
- One 8-byte paint handle at `0x1C..0x23`; empty secondary array begins at `0x24`; align import table to `0x30`. Import count two: schema handle `{ResourceID:0x0100000000002AA0, raw_offset:0x80000000}` and paint handle `{ResourceID:defaultVehiclePaintResourceId, raw_offset:0x8000001C}`. BNDL entry `type_id=0x015`, `import_offset=0x30`, `import_count=2`; keep verified stream placement and match HI/LO.
- `VehicleComponent+0x1C` must import this palette's full ResourceID. `addon.json` should retain separate `defaultVehiclePaintResourceId` (full 64-bit BNDL object identity) and `defaultVehiclePaintSelectionId` (32-bit `VehiclePaint+0x74` used in HSM). An optional `defaultVehiclePaintDisplayTextureId` is independent UI metadata.

### Gaps / evidence boundaries
- Only six raw `VehiclePaint` payloads from GT-R 435169 were available for direct numerical comparison. The external 443-record / 93-car inventory is aggregate metadata and includes a shared paint ID used in a Veyron pack, but it does not supply raw chunks for a second vanilla vehicle in the inspected repository. Cross-vehicle raw comparison remains open.
- `Display_Texture=0` is not proven null-safe globally; v1 rejects zero. No evidence requires embedding a duplicate swatch image inside the vehicle bundle when a valid game-shared UI image exists.
- The `ColourGroup` secondary list is supported by schema and externally documented as a 0x28 structure with two paint handles and a group id, but its full serialized pointer/import allocation is not specified here. V1 keeps it empty; two-colour packs are a later extension.
- The BND2 writer already rebuilds entry/import offsets and its `save(verify=True)` reopens output, but the current workflow is resource-preserving. No Genesys object append/array writer is implemented yet.

No runtime code, generator, diagnostic hook or in-game test is part of this milestone. The next implementation step is schema-backed `genesys.py` constructors plus synthetic unit tests/read-back for both new resources; NFS13Fix runtime wiring is a separate coordinated change.


## 23. Cross-package 64-bit ResourceID isolation rule (2026-12-29)

The native nested-import path makes ResourceID uniqueness a package-system invariant, not merely a local BNDL validation:

- `sub_AD2AC0` resolves every serialized child import by calling `sub_AD0FD0` with the resource-manager object and the child's complete 64-bit ResourceID (low/high DWORDs). It does not pass or enforce the parent resource context.
- `sub_AD0FD0` searches the manager's primary ResourceID map and then every attached bundle context. The matched context is returned as an output; it is not used to scope the search.
- Therefore two independently loaded package graphs that publish the same full ResourceID can alias during child import fixup. This is a statically established possibility; no actual inter-ADDON collision has been demonstrated in the inspected data.

### Normative package rule

**Every `vehicle_owned` resource in an ADDON package must receive a deterministic full 64-bit ResourceID that is unique across every simultaneously installed/attached ADDON package and does not collide with any active game/shared ResourceID.** Uniqueness only within one HI/LO pair or one package is insufficient.

1. Each package must have a stable, immutable canonical `packageId` (for example a normalized slug or UUID). A display name, mutable folder name or vehicle display label is not a sufficient identity source by itself.
2. Each owned graph node must have a stable canonical local resource key. It must include enough provenance to distinguish separate logical resources (at minimum the source full ResourceID/type for REPLACE input, or a deterministic schema/semantic node key for FROM SCRATCH). Do not use stream placement alone as identity.
3. Derive the new ResourceID deterministically from a versioned, domain-separated combination of `packageId` and the canonical local resource key. A cryptographic digest such as SHA-256 truncated to 64 bits is a candidate derivation, **not yet the released allocator algorithm**. The final numeric encoding must first respect any native ResourceID namespace/high-DWORD constraints established by the registry/type reverse.
4. The allocator must validate the complete proposed package set against the installed game/global ResourceID catalog and every other ADDON package before serialization/publication. Any collision, ambiguous node identity or unresolved namespace rule must fail closed with a report; never silently reuse the conflicting ID or fall back to a donor ID.
5. The same logical resource present in both HI and LO uses the same package ResourceID when the graph comparison proves it is the same logical node. HI-only and LO-only logical resources receive distinct deterministic IDs. Preserve stream placement and per-variant edges separately; do not merge the HI/LO graphs merely because an identity is shared.
6. Rewrite serialized import targets and only schema-proven own-identity GCID/UniqueId fields through their separate typed mappings. A ResourceID is not interchangeable with a Genesys GameChangerID or an arbitrary UniqueId, and its low DWORD must not be copied into unrelated fields by numeric coincidence.
7. `game_shared` resources retain their existing game ResourceIDs and are explicitly declared as shared dependencies; they are not reallocated as package-owned nodes. `unresolved` ownership blocks output when the resource is mandatory.
8. The package catalog/report must record the allocator version, canonical packageId, source-node→target-ResourceID map, HI/LO correspondence, namespace policy, collision-check scope and any shared exceptions. Rebuilding the same package from the same inputs and allocator version must reproduce the same IDs.

This requirement is a contract/design decision grounded in the manager-wide native lookup. It does not claim that the allocator, runtime package registry or context-aware resolver has been implemented. Do not start runtime changes or tests as a substitute for completing the static handler/namespace reverse.


## IDA names for native ResourceID/import evidence (29 December 2026)

The active Chameleon IDB now exposes stable names for the relevant native import path. See the [complete rename register](https://github.com/treizederfer-web/dumps-and-other-files/blob/main/contexte/IDA_SYMBOL_RENAME_REGISTER_2026-12-29.md):

- `sub_AD2AC0` at `0x00AD2AC0` → `BNDL_MaterializeChildImports_AD2AC0`.
- `sub_AD0FD0` at `0x00AD0FD0` → `BNDL_ResolveResourceID_Thunk_AD0FD0` (an external-target thunk in this IDB, not a local resolver body).
- `sub_AD4810` at `0x00AD4810` → `BNDL_CompareResourceIDPair_AD4810`.

These names improve navigation but do not change the manager-wide lookup contract or the requirement for collision-free full 64-bit package-owned ResourceIDs.

## 2026-12-29 — Queue2 audio identity and unresolved-dependency gate before manifest v2

This is evidence-only. It does **not** define or freeze manifest v2.

- The NFS13Fix Queue2 audio keys are CRC values of `<VehicleId>_vehiclesound` and `<VehicleId>_competitorsound`. For the GT-R donor `435169`, the keys `0x642D499F` and `0xC5F44DA8` map to full BND2 ResourceIDs `0x00000000642D499F` and `0x00000000C5F44DA8`, each with BNDL `type_id=0x207 VehicleSound`.
- The Queue2 lookup DWORD called `resourceType` in the hook signature is the ResourceID high32, not the BNDL `type_id`. Both sound-root IDs above have high32=0; the BNDL `type_id=0x207` is read from the resolved ResourceTable record and selects its handler.
- The GT-R `VehicleSound` root `0x642D499F` imports five type `0x15` GenesysObject resources and three type `0x81` Wave resources. The competitor root `0xC5F44DA8` imports three type `0x15` resources. No type `0x80` Ginsu import is present in those two root records; Ginsu must not be added as a universal sound dependency based on registry presence alone.
- A separate `Vehicle_Sound+0x10=0x226BE` scalar resolves to `ResourceID 0x01000000000226BE`, type `0x15`, stream 0 in `SOUND/METALCAR.BNDL`, requested by the MetalCar/TrafficData audio initializers. It is not the same Queue2 VehicleSound root key.
- The existing mod example `ADDON_Skyline_V38_2000000100` carries duplicate donor-keyed VehicleSound ResourceIDs in its package BNDLs, while the custom CRC values derived from VehicleId `2000000100` are different (`0x5E16FEAF`, `0xFB107959`) and were absent as type-0x207 roots in the earlier filtered catalogue. The current hook therefore falls back to donor-derived audio keys for this example.
- Those full ResourceIDs also occur in the vanilla donor bundle. The native Queue2 resolver is manager-wide (primary map then attached contexts), not scoped to the parent bundle; the current static evidence does not establish which duplicate record/context wins. A future contract must not silently equate key aliasing with package ownership.

### Manifest v2 gate still open

Before specifying generic `game_shared` versus `package_owned` audio declarations or finalizing v2 resource-routing rules, classify the 94 exact full ResourceIDs referenced by the GT-R graph's 235 unresolved imports per HI/LO variant. The previous 2,067-BNDL report filtered different low32 UniqueId values and source type 0x207, so it cannot classify these targets. `inspect_bndl_import_graph.py --resource-graph-report` now includes unresolved import targets, and `classify_resource_graph_unresolved_imports.py` produces the candidate classes; the actual full-root scan has not yet been run because the game BNDL root was not mounted in the analysis session.

Do not infer a universal resource graph from the GT-R sample. Retain the full ResourceID, BNDL type_id, stream, target bundle locations, source-owner provenance, HI/LO variant and duplicate candidate records as separate fields.


## 2026-12-29 — ResourceTable presence is independent of reverse import edges

The exact ResourceGraph unresolved-import scan now emits a direct `resource_graph_unresolved_import_target_matches` array for every full uint64 target ID, including all bundle/type/stream/table-index candidates found in the complete scanned root. This is separate from importer edges.

This matters for ownership decisions: a resource can be present in a global BNDL ResourceTable even when no other resource in the scanned root imports it. `target_matches_in_scanned_bundles` on an edge is not a complete existence index. The classifier now derives `game_shared_candidate`, `package_owned_candidate`, mod-only or missing status from the direct ResourceTable match list and reports reverse importers separately. A test covers a globally present resource with zero reverse import edges.

The CI test workflow passed on `main` commit `6e2c6f7b10d2a640784bb3aebb2da8fa0d23c7e7` (132 tests). The full installed-game root scan has still not run in this analysis environment because the local PC BNDL directory is not available. Manifest v2 shared/owned routing remains gated on that real report.


## 24. GT-R external dependency provenance: all 94 pair-unresolved targets (2026-12-31)

The follow-up incoming-provenance audit in `GTR_435169_PAIR_UNRESOLVED_INCOMING_PROVENANCE_2026-12-31.md` now aggregates the 47,890 archive edges that target the 94 ResourceIDs absent from the source GT-R HI/LO ResourceTables.

- All 94 targets have at least one incoming edge from a different non-mod vehicle in the installed-root catalogue; the source paths identify 103 distinct foreign base-game vehicle IDs.
- The 94 targets also have at least one non-mod ResourceTable copy each (239 direct match rows in total). None is present only under mods, and none has only mod-origin cross-vehicle references.
- The audit covers 4,271 distinct source ResourceIDs across 386 BNDL paths. Mod-origin edges account for 4,365 of the 47,890 edges and identify 14 foreign mod vehicle IDs.
- This strengthens the GT-R-specific `game_shared_candidate` evidence. It does not prove that the matching contexts are mounted in every mode or which duplicate wins.
- Keep the 94 external full ResourceIDs unchanged as explicit shared-dependency candidates; do not allocate package-private replacements solely because the IDs are unresolved within this vehicle pair. Preserve every archive variant until runtime precedence is known.

The 94-target payload audit still reports 26 divergent ResourceIDs among 70 duplicated targets, including 13 Shader IDs with three distinct `SHADERS*.BNDL` variants. This is why a ResourceTable presence hit or an incoming reference must not be used as a canonical-payload decision.

The next ownership task is the separate set of 241 ResourceIDs inside the GT-R HI/LO ResourceGraph: further classify the 55 base cross-vehicle graph nodes (including the five high-degree SamplerState candidates) against schemas, payload identity and runtime context evidence, then identify the package-owned geometry/graphics/physics/collision graph. Do not generalize this GT-R result to another vehicle or to FROM SCRATCH construction.

Tooling evidence: Addon Maker `main` commit `2477ed26fd1ebbcc4d6a919701fa2213bc7c4059`, script blob `4e8460e3e72e8556fd911364f06b5afde8f8f1fc`, regression test blob `72817dfff06d06db843f9aac2de2a9d6bf0a51d3`, Python CI run `52918612008` succeeded (164 tests). The full archive workflow run `52918661671` succeeded and published output blob `4feaf92b8447afb17da0bf3de499d1d585667935` (SHA-256 `1438c19732aa49004d427327715171e707b31fca09b1234077f8c48ec5993b7d`).

## 25. GT-R 435169: base-game cross-vehicle nodes inside the 241-node HI/LO graph (2026-12-31)

The follow-up classification is documented in GTR_435169_BASE_CROSS_VEHICLE_GRAPH_NODES_2026-12-31.md. It isolates the 55 of 241 ResourceGraph targets with at least one incoming edge from a different non-mod vehicle bundle.

- The 241-node source projection divides into 55 base-game cross-vehicle targets, 86 additional targets with mod-only cross-vehicle provenance, 96 targets referenced only by GT-R vehicle bundles, and four targets with no incoming edge in the filtered catalogue.
- The 55-target subset contains 5 SamplerState (0x07), 44 GenesysObject (0x15), 4 Material (0x02) and 2 Texture (0x01) resources.
- These 55 targets account for 119,407 incoming edges and 9,536 ResourceTable match rows (8,689 non-mod, 847 under mods). The edges include 26,477 foreign base-game vehicle references, 319 GT-R own-vehicle references and 3,121 foreign mod-vehicle references.
- 88,853 incoming edges are attributed to Hawaii/track-unit paths (74.4% of the subset). The five SamplerState IDs contribute 108,531 edges (90.9%), including 88,817 Hawaii/track-unit edges and 17,104 vehicle-identified path edges. This must not be represented as 108,531 car-only references.
- The 44 GenesysObject graph nodes have 15 distinct ResourceGraph schema labels, ranging from Genesys.Gen.Corona and Genesys.Gen.NitrousParameters to paint, sound, lighting, wheel-damage and other vehicle systems. The Material, Texture and SamplerState nodes have no schema label in the current graph-node-use projection; their schema remains opaque.
- The five SamplerState IDs each have 100–103 foreign base-game vehicle identities. The two highest-degree IDs together account for 107,532 edges; most of that volume is track/environment material use. Numeric source type IDs 0x216, 0x50 and 0x51 remain unnamed in this analysis.

The 55 are base-game cross-vehicle usage candidates, not proven runtime-global dependencies. ResourceTable locations and incoming serialized imports do not prove that the correct context is mounted in Solo, that duplicate payloads are equivalent, or which ResourceManager context wins. Do not renumber or clone these IDs merely because they occur in the GT-R graph, but do not omit them as unconditional global dependencies yet. Preserve full 64-bit ResourceIDs and all located variants.

The 86 mod-only nodes must not be upgraded to base-game shared status. The remaining 96 GT-R-only nodes and four nodes without incoming edges also need payload/root-use analysis before assigning package ownership. The next work is payload-hash comparison for the 55 candidate targets (especially the five SamplerState IDs), then isolate the package-owned HI/LO Model/Renderable/VehicleGraphicsSpec/physics/collision graph and establish native archive/context attachment order and duplicate ResourceID precedence.

Reproduction:
- Input dumps-and-other-files/gtr-435169-incoming-edge-ownership-audit-v1.json, blob 5d0d3fe584467177d0fe681991c762119129650f, SHA-256 ebdd633ab9ee4666a1c74117576609fe08a7d9dac0dc49f32283708ff2685e92.
- Output dumps-and-other-files/gtr-435169-cross-vehicle-graph-node-audit-v1.json, blob 97e3eecbbf2b6d01c9e24aeb9d045e89db2184f2, workflow run 52921426468, result commit fd035f17eddfec5bdb6913858b39b265faef53f2.
- Audit script blob 32bbbd8f6841f75424d7bf3f5d184f7172eff846; tests blob 364f727e54e2b9d57cdd6fc368fbbb536a76a223; Addon Maker CI 52921314385 passed (167 tests).

No ResourceID rewrite, bundle mutation, runtime change or in-game validation is included.

## 26. GT-R 435169: 71 vehicle asset nodes and archived payload identity (2026-12-31)

The follow-on report `GTR_435169_VEHICLE_ASSET_NODE_OWNERSHIP_AND_PAYLOAD_AUDIT_2026-12-31.md` classifies all 241 graph nodes and inspects the actual uncompressed chunks/imports for the 71 Renderable/Model/physics asset-type candidates in four archived HI/LO bundles.

- The 241-node evidence buckets are 55 base-game cross-vehicle, 86 mod-only cross-vehicle, 96 GT-R-only and four explicit graph roots.
- The 71 asset candidate nodes comprise 45 Renderable (`0x005`), 16 Model (`0x051`), 5 ConvexHull (`0x303`), 1 Skeleton (`0x0B2`), 2 AnimationList (`0x0B0`) and 2 PolygonSoupList (`0x060`). None has a base-game cross-vehicle incoming reference in the filtered catalogue; 45 are GT-R-only and 26 have mod-only cross-vehicle references.
- HI/LO identity remains split: 28 HI-only, 35 LO-only and 8 present in both variants. Renderable and Model IDs are all one-variant-only in this sample.
- The 71 IDs account for 129 ResourceTable match rows in the installed-root audit (79 non-mod and 50 mod-side rows). These locations do not prove that the matched contexts are mounted or selected.
- Four archived BNDLs were opened read-only (GT-R HI/LO and one Nissan Skyline 2027 archived HI/LO package). All 71 targets occur in the GT-R source pair; 30 also occur in that Skyline pair. Of those 30, 18 have different uncompressed chunk payloads and 12 are byte-identical.
- Outgoing imports differ for 13 of the 30 shared ResourceIDs; the other 17 have identical import tables. Five of the 18 payload-divergent resources keep their old import table, so a payload-only/whole-table-only heuristic is unsafe.
- By type: all 12 shared Renderables differ; 5/8 shared Models differ; all 5 ConvexHull, 2 AnimationList and 2 PolygonSoupList candidates match exactly; the single Skeleton differs in payload while its outgoing import table remains identical.
- The 12 byte-identical targets are 3 Models, 5 ConvexHull, 2 AnimationList and 2 PolygonSoupList. Equality in these four archives makes them unchanged-copy candidates only; it does not prove a global runtime resource.

**Package compiler consequence:** treat modified Renderable/Model/other asset payloads as package-owned content and allocate deterministic, collision-checked full 64-bit ResourceIDs when converting them into another concurrently attachable ADDON package. Retarget the exact outgoing import graph along with changed payloads. Do not copy donor ResourceIDs unchanged into two distinct vehicle packages on the assumption that equal full IDs imply equal bytes. Preserve HI/LO placement and every alternate archive record.

This is still one donor vehicle plus one archived mod sample. It does not define a universal vehicle graph, prove all 71 nodes are mandatory, or establish which ResourceManager context wins. The five high-degree SamplerState resources and the remaining 55 base-game cross-vehicle nodes still require their own payload/context investigation.

Evidence:
- Full graph report: `research/GTR_435169_VEHICLE_ASSET_NODE_OWNERSHIP_AND_PAYLOAD_AUDIT_2026-12-31.md`.
- Classification JSON: `gtr-435169-resource-graph-node-reference-classes-v1.json`, blob `c966613b34c4b560d3231d734deb108ff6982ed8`.
- Archived chunk/import comparison JSON: `gtr-435169-archived-graph-asset-payload-comparison-v1.json`, blob `7a93ab5d6825c9f2e91cfa639d1f37ee8115b3f3`.
- Classifier script blob `87eb9cc0f0ba15ce4e4f9c7e57f781a1ea6cbb79`; tests blob `caa96e51bd79ee5ca041df34018498ad070b38dc`.
- Payload comparison script blob `3438e3ab42701d519c93c0841c266c70ddbab537`; tests blob `7800e9d1d5fca268c88d676eb714dc4e58d00154`.
- Addon Maker CI run `52923670768` succeeded (173 tests); private archived-bundle workflow run `52923721824` succeeded and published result commit `5b7d0bedc8b7548c74f9db0c3786e8f32e240559`.
- No runtime source, hooks, builds, BNDL writes or in-game tests are included.
