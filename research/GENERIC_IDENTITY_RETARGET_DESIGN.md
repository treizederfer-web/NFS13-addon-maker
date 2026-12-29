# Generic vehicle identity retargeting design

Status: research/design only. No production retarget code or source BNDL is modified by this document.

## Why this redesign is required

The production REPLACE → ADDON path is still the verified GT-R V4 profile, not a universal vehicle graph transformer.

Current `src/nfs13_addon_maker/retarget.py` has several coupled assumptions:

1. It identifies `VehicleComponent`, `RaceCarPhysicalDefinition`, `HandlingBehaviour` and `VehicleGraphicsSpec` through the expected root schemas / source ID.
2. It falls back to `sourceVehicleId + 23` when resolving HandlingBehaviour if the VehicleComponent import cannot be resolved.
3. It requires exactly five physical-child IDs in namespace `0x01000000`, with low32 values `sourceVehicleId + 4..+8`.
4. `build_id_map()` currently maps only the two primary roots, HandlingBehaviour, GraphicsSpec and those five physical children.
5. The later GameChangerID pass walks the broader reachable GenesysObject graph and rewrites every schema-declared scalar UniqueId inside `sourceVehicleId..sourceVehicleId+0x100`.

That separation is a consistency risk: the ResourceID map is built from a small fixed candidate list, while the GameChangerID pass operates over a wider graph. A resource's own GameChangerID can match its ResourceID low32 yet be changed without the same resource row being present in the ID map. The generic implementation must build one authoritative mapping before either resource rows, imports or fields are changed.

## Evidence from two vehicles

Inputs: nested UniqueId v3 reports and typed resource graph v1 reports already published for the GT-R Egoist 435169 and Supra 122682.

| Measurement | GT-R Egoist 435169 | Supra 122682 |
|---|---:|---:|
| GenesysObject resources in nested report, per HI/LO | 42 | 51 |
| Own-identity GameChangerIDs, per variant | 42 | 51 |
| Own-identity IDs inside legacy `sourceID..sourceID+0x100` window | 20 | 3 |
| Typed graph nodes, per variant | not currently attached to the cross-vehicle comparison | 57 |
| Supra graph node types | — | 51 Object, 5 ConvexHull, 1 GraphicsSpec |

The Supra's RaceCarPhysicalDefinition imports these five ConvexHull ResourceIDs directly:

- `0x010000000007F12B`
- `0x010000000001F47C`
- `0x010000000001F47D`
- `0x010000000001F47E`
- `0x010000000001F47F`

They are not the GT-R V4 `sourceID+4..+8` child pattern. The GraphicsSpec also has distinct HI and LO namespaces while sharing the source vehicle low32.

This demonstrates that neither the +0x100 GameChangerID window nor the five fixed physical child IDs is a universal vehicle identity rule.

## Proposed data model

Represent every candidate as a typed node, preserving full IDs and ownership provenance:

- full 64-bit ResourceID (never reduce identity to low32);
- target resource type, stream, and owning HI/LO bundle;
- schema name/ID for GenesysObject;
- own-identity evidence: schema-declared UniqueId field, field path/hash/index, stored value, and whether it equals the ResourceID low32;
- graph provenance: semantic root and import path from that root;
- incoming references from the global exact-ResourceID scan, including source bundle/resource/type/stream/offset;
- allocation decision and reason (owned, shared/global, external/other-vehicle dependency, unresolved/unknown).

The graph walk should include typed dependencies needed by the vehicle, not only GenesysObject imports. In particular, ConvexHull children referenced by RaceCarPhysicalDefinition must be represented explicitly. GraphicsSpec remains a typed root with its HI/LO namespace distinction.

## Ownership and rewrite policy

No single heuristic is sufficient:

- A field named UniqueId is not automatically a vehicle identity or a resource reference.
- Equality between a schema-declared own GameChangerID and ResourceID low32 is strong identity evidence, but not proof of exclusive ownership.
- An import edge is evidence of a serialized dependency, not proof that the target belongs exclusively to the importing vehicle.
- Absence of incoming imports in the scanned BNDLs does not prove that no runtime lookup, non-import reference or unscanned external dependency exists.

Use the global scan of exact full 64-bit target ResourceIDs to separate source HI/LO importers from other vehicle BNDLs, mod BNDLs and other game BNDLs. Keep the four categories distinct. A resource referenced by another native vehicle or a global game BNDL is not silently treated as vehicle-private.

Classify schema-declared UniqueIds by semantic field path and resolved target type:
- own identity fields on approved vehicle-owned nodes;
- references to other resources in the same graph;
- shared/global resources such as known SurfaceLink, UpgradeBase.Icon, VehiclePaint or audio dependencies;
- symbolic / unresolved / unknown values, which are preserved until their semantics are established.

Do not rewrite all UniqueIds based on numeric proximity.

## One authoritative ID allocation and rewrite plan

Build the complete plan before mutating either BNDL:

1. Identify semantic roots using schema and actual relationships. The VehicleComponent import to HandlingBehaviour is authoritative when resolved; numeric `+23` remains diagnostic evidence only, not a fallback for generic mode.
2. Walk typed graph edges and construct the union of HI/LO nodes, preserving each variant's owning bundle and full ResourceID.
3. Classify each node using own-identity evidence, import provenance and global incoming-reference evidence.
4. Allocate new low32 IDs only for approved private identity nodes. Allocation must be deterministic and collision-checked against the entire game BNDL resource catalog, the target pair, and all newly allocated IDs. Do not derive the entire mapping by adding the source-to-target delta to every old ID.
5. Preserve each node's 64-bit namespace prefix while replacing its low32 value. When several namespace-specific nodes share one verified own-identity value (for example VehicleComponent and RaceCarPhysicalDefinition roots), their mapped low32 / GameChangerID must remain consistent.
6. For approved GenesysObject identity nodes, write the same allocated low32 into the schema-declared own GameChangerID field and the ResourceID row.
7. For approved ConvexHull or other non-Genesys nodes with no own GameChangerID, allocate a ResourceID and rewrite the actual import edges that target it.
8. Rewrite only schema-declared references whose field semantics and target class authorize retargeting. Shared/global and unknown references remain byte-for-byte unchanged.
9. Keep HI/LO mapping coordinated, while preserving legitimate per-variant namespace prefixes (notably GraphicsSpec).

The user-supplied addon VehicleID is the allocated identity of the primary VehicleComponent / vehicle roots; subsidiary identity IDs are assigned by the allocator from a deterministic pool. The allocation strategy and valid pool bounds must be proven against the game's global resource index before implementation.

## Required verification

After writing temporary HI/LO outputs and before publication:

- every approved old ResourceID row is absent from both variants;
- every newly allocated full ResourceID is unique and does not collide with any scanned game BNDL ResourceID;
- every expected new ResourceID occurs with the expected type / stream count;
- no old imports remain for any approved mapping;
- every updated own GameChangerID equals the mapped ResourceID low32;
- no own-identity GameChangerID was changed without an associated ResourceID mapping;
- every shared/global/unknown reference retained its original value and target;
- HI/LO graph topology and cross-variant relationships remain valid;
- all outputs reopen and pass semantic read-back before the ADDON folder is published.

The conversion report should expose every node decision, every mapping, every rewritten edge/field, preserved dependencies, unresolved references, collision checks and the evidence used for each decision.

## Current next gate

The exact global incoming-import scan for all 58 full ResourceIDs in the Supra typed graph is being generated on the user's PC. Its result has not yet been received in this conversation. The new read-only helper `research/classify_identity_imports.py` is prepared to group these importers by source pair, other vehicle, mods and other game BNDLs. Use that result before deciding which graph nodes can be considered private.

Until that report is examined, production `retarget.py` remains unchanged and continues to reject graph layouts outside the validated GT-R V4 profile. No BNDL retargeting is authorized by the two sample reports alone.

## Deferred work

This design does not implement FROM SCRATCH BND2/Genesys construction, model/material/texture import, or the deferred Forza Game Porter. Those remain separate milestones after generic REPLACE → ADDON identity conversion is safely validated.


## Candidate ResourceID pool collision check

A second read-only helper, `research/check_resource_id_pool.py`, checks a proposed low32 allocation interval across every 32-bit namespace prefix present in a typed HI/LO graph. It scans BND2 headers and resource tables only, including mods under the selected game root, and emits every exact full-ResourceID collision. Namespace prefixes are derived from the graph; callers do not have to guess them.

For the current Supra 122682 graph:
- 57 typed nodes in HI and 57 in LO;
- four full ResourceID namespace prefixes: `0x01000000`, `0x01000002`, `0x01010001`, `0x01020001`;
- 55 distinct low32 values across those nodes;
- 50 distinct own GameChangerID values (the VehicleComponent and RaceCarPhysicalDefinition roots share the primary value), plus five Hull low32 values.

A conservative 55-ID block beginning at the chosen ADDON VehicleID therefore checks 55 × 4 = 220 full ResourceIDs. This is a pool inventory only. Global ownership classification must still decide which graph resources should actually receive new IDs, and a no-collision result only covers the BNDL files successfully scanned under the supplied root.

Example for the current candidate target ID 2000000100:

```powershell
$env:PYTHONPATH = "src"
python .\research\check_resource_id_pool.py `
  --bndl-root "D:\EA\Need for Speed(TM) Most Wanted" `
  --resource-graph-report .\supra-resource-graph-report.json `
  --start-id 2000000100 --count 55 `
  --output .\supra-candidate-resource-id-pool-v1.json
```

The command is diagnostic; no allocator or BNDL writer consumes this report yet.


## Legacy GCID updates versus ResourceID map — explicit distinction

The current profile has two separate operations:
- `build_id_map()` remaps a fixed set of root / physical dependency ResourceIDs;
- the later schema walk calls `update_unique_id_fields()` for every reachable GenesysObject and changes every scalar `CgsCore.UniqueId` value inside `sourceVehicleId..sourceVehicleId+0x100`.

These sets are not equivalent. The second pass is a numeric-window rule and can update a GameChangerID even when its owning full ResourceID is not in the ResourceID map. It also updates semantic UniqueId values that do not equal their owner's ResourceID low32 (the synthetic Engine fixture deliberately exercises that behavior). This is not automatically wrong: the field may be a per-vehicle semantic identifier while the ResourceID remains a stable content key. However, the current report previously did not make this distinction visible.

A new diagnostic `gcid_resource_linkage_audit` is now included in the conversion report. For each changed GameChangerID field it records whether the owning full ResourceID was present in the ResourceID map and whether the old field value matched that ResourceID's low32. It separately lists own-GCID updates where the resource row was not remapped. These are review flags, not automatic conversion failures, and the binary write behavior is unchanged.

Evidence from the archived Supra nested v3 + typed graph reports:
- `VehicleCameraContainer` is directly imported by `VehicleComponent` at offset `0x0C`, so it is reachable from the roots walked by the current converter.
- Its resource is `0x010000000001E00F` (low32 = source ID + 213), and its own GameChangerID is 122895 = 122682 + 213.
- The current ResourceID map builder includes VehicleComponent, RaceCarPhysicalDefinition, HandlingBehaviour, VehicleGraphicsSpec and only the five physical child IDs +4..+8. It does not include this camera container.
- The current scalar UniqueId pass includes +213 within its +0x100 window. Thus the current code will update this object's own GameChangerID while leaving its ResourceID row unchanged.

This is a confirmed distinction in the source logic and supplied Supra graph, not yet a proven runtime defect. The generic retargeter must decide this relationship by schema path, resource role, global import ownership and runtime semantics; it must not blindly force every own GameChangerID to follow the ResourceID map, nor blindly rewrite every UID by numeric proximity.


## 8. Phase 1 product constraint — no native donor survives package publication

The master roadmap is `dumps-and-other-files/contexte/MASTER_SPEC_NFS13_ADDON_PLATFORM.md`. Its Phase 1 is the immediate priority; the later Forza Auto-Port, Garage/ProStreet tuning, Career/Survival and optional DX11 polish phases are gated behind donorless runtime validation.

For REPLACE → ADDON, the source vehicle is only the immutable conversion input. It supplies its own source HI/LO graphs and assets; it is not a vehicle the game may query later. For FROM SCRATCH there is no source vehicle at all. The output resource identity map must be complete enough that neither path needs an additional native donor.

A generic identity transform must:
- operate on separate HI and LO graphs while preserving stream and variant data;
- retain full 64-bit ResourceIDs and handle duplicate ResourceIDs across streams without collapsing entries;
- distinguish package-owned resource IDs, own GameChangerID fields, shared/global references and ordinary semantic UniqueIds;
- map all discovered owned nodes rather than a fixed GT-R child list or a numeric `+0x100` window;
- allocate collision-free IDs with an explicit old→new map and validate every rewritten import / own-identity field after independent reopen;
- preserve shared IDs or clone/rewire only when a semantic ownership decision justifies it.

The current +4..+8 physical child check, +0x100 range and +23 HandlingBehaviour fallback are historical profile assumptions. They are not acceptable as universal rules and must not be widened or deleted without replacing them with graph/schema discovery and tests.

## 2026-12-29 — Audio ResourceID and unresolved import scan constraints

Static reverse evidence relevant to any future identity retarget profile:

- The Queue2 CRC for GT-R `435169` (`0x642D499F` vehiclesound, `0xC5F44DA8` competitorsound) aliases the low32 of two full ResourceIDs with high32 zero. Their ResourceTable `type_id` is `0x207 VehicleSound`. Do not treat either CRC as a BNDL type or as a full package-ownership decision.
- The root `0x642D499F` imports 5 GenesysObject (`0x15`) and 3 Wave (`0x81`) resources; the competitor root `0xC5F44DA8` imports 3 GenesysObject (`0x15`). These are GT-R-specific observed counts only.
- The different scalar key `0x226BE` in the Genesys `Vehicle_Sound` object is an import/lookup into `SOUND/METALCAR.BNDL` with full ResourceID `0x01000000000226BE`, type `0x15`; it is not the Queue2 VehicleSound root.
- The current Queue2 hook first asks the native manager for the Addon-derived CRC key, then falls back to the donor-derived key only on miss. A sample ADDON package still stores donor-keyed VehicleSound records; this is fallback-dependent, not donorless audio ownership.
- Full ResourceIDs `0x642D499F` and `0xC5F44DA8` exist in both the donor's vanilla BNDLs and the ADDON package's BNDLs. Since the native resolver is manager-wide, the winning context among duplicates is not yet proven.

Do not generalize this GT-R graph to all vehicles. The exact unresolved-import scanner has been corrected to include `unresolved_imports[].resource_id` in addition to reachable graph nodes, and a separate read-only classifier requires 100% exact target coverage and zero scan errors. The complete installed BNDL root is still required to produce the real 94-target classification report. This constraint is a blocker for finalizing manifest v2 shared/owned routing.
