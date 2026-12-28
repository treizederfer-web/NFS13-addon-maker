# GT-R Egoist PC HI/LO dataset — initial findings

Source: [`pc/decompiled_gtr_egoist`](https://github.com/treizederfer-web/useful-decomp-files-mw2012/tree/main/pc/decompiled_gtr_egoist), repository commit `618ace8dd64c604e528ed6ee8faba5764aeced9f`.

## Dataset inventory

| Category | HI files | LO files | Same relative path in both | Notes |
|---|---:|---:|---:|---|
| `GenesysObject` | 324 | 161 | 161 | Vehicle object instances and nested data |
| `GenesysType` | 274 | 269 | 269 | Struct/type schemas |
| `Renderable` | 32 | 42 | 0 | Renderable resource descriptors and extracted model payloads |
| `Ginsu` | 8 | 2 | 2 | Geometry-related resources |
| `Texture` | 20 | 20 | 0 | Texture descriptors and extracted texture payloads |
| `Material` | 7 | 7 | 3 | Material data |
| `ConvexHull` | 5 | 5 | 5 | Collision hull data |
| `AnimationList` | 2 | 2 | 2 | Animation list resources |
| `Wave` | 58 | 1 | 1 | Audio waveform resources |
| `Model` | 7 | 7 | 0 | Model metadata/resources |
| `SamplerState` | 3 | 3 | 3 | Sampler state resources |
| `GraphicsSpec` | 1 | 1 | 0 | Vehicle graphics specification |
| `PolygonSoupList` | 1 | 1 | 0 | Collision/geometry list |
| `Skeleton` | 1 | 1 | 1 | Skeleton resource |
| `VehicleSound` | 2 | 1 | 1 | Vehicle sound metadata |
| `IDs_VEH_*_*.BIN` index | 1 | 1 | — | Decompilation resource index per variant |
| **Total, including index** | **746** | **524** | **448** | **1,270 files total** |

A hash comparison of the Git tree found **448 identical relative-path files with identical Git blob hashes** across HI and LO. This is strong evidence that the two variants intentionally share a substantial set of schema/object/common resources. It is not safe to treat every repeated ID as a distinct vehicle-owned resource or to rewrite every resource ID in the source vehicle's numeric neighborhood.

## BND2 bundle inventory from the matching original GTR files

The repository also contains original bundles in `GTR_EGOIST/`:

| Variant | File size | Resource entries |
|---|---:|---:|
| HI | 4,144,416 bytes | 829 |
| LO | 1,580,189 bytes | 602 |

Both are retail PC BND2 v5, little-endian, compressed. The HI resource table contains types `0x001, 0x002, 0x005, 0x007, 0x014, 0x015, 0x051, 0x060, 0x080, 0x081, 0x0B0, 0x0B2, 0x106, 0x207, 0x303`. LO has the same broad type families but different counts, as expected for detail/LOD-specific content.

## HandlingBehaviour object graph

The published Genesys schema extraction for the GT-R shows `Genesys.Gen.HandlingBehaviour` as a root object that references the following behaviour blocks:

- AerodynamicBehaviour
- AligningTorque
- BodyMovementBehaviour
- BrakeBehaviour
- DonutAbility
- DriftBehaviour
- Engine
- HandbrakeAbility
- HardDrivingBehaviour
- SteeringBehaviour
- SteeringWheelPhysics
- Suspension
- Tyres

The `Engine` object itself refers to the power curve, sound, differentials, transmission and gearbox structures. The power curve is represented as point data with tangents; this gives us a basis for a future spec-to-physics generator, but the complete semantic meaning and units of every field still need separate validation.

## Proven identity-retarget profile (GT-R V4)

Our earlier in-game-validated retarget from source vehicle `435169` to ADDON vehicle `2000000002` used nine identity resource mappings per bundle:

1. VehicleGraphicsSpec (type `0x106`): source low word → target low word, preserving the per-variant high namespace.
2. VehicleComponent root (type `0x15`): source ID → target ID.
3. RaceCarPhysicalDefinition root (type `0x15`): source ID → target ID in its physical namespace.
4. Five physical-definition children in namespace `0x01000000`, at source ID +4 through +8.
5. HandlingBehaviour sibling resource in namespace `0x01000000`, at source ID +23.

The exact retarget list and field-update evidence are in [`retarget_v4_write.json`](https://github.com/treizederfer-web/dumps-and-other-files/blob/main/retarget_v4_write.json). The NFS13Fix runtime code also documents/uses the `vehicleId + 23` HandlingBehaviour lookup for ADDON vehicles.

The report also documented schema-declared `CgsCore.UniqueId` changes through the reachable vehicle object graph. The converter therefore updates only those inline fields declared by the GenesysType database; it does not scan arbitrary 32-bit values and replace anything numerically close to the vehicle ID.

## Consequences for Addon Maker

- Preserve the HI/LO resource layout and every resource not proven to be vehicle identity.
- Remap resource IDs and import references as a paired operation.
- Treat the +23 HandlingBehaviour key and +4..+8 physical children as a named, versioned compatibility profile, not a universal BND2 rule.
- Keep shared and unknown resource IDs intact until a different vehicle demonstrates a separate identity pattern.
- Separate identity conversion from later physics retuning and geometry conversion.

## Current limitations

This dataset analysis and the V4 report provide a strong starting profile, but they do not prove that every third-party REPLACE mod has the same physical-child graph, resource namespaces, or external dependencies. Addon Maker therefore performs a strict dry-run and refuses input that does not match the currently supported profile. The next important compatibility test is the Nissan Skyline 2027 replacement bundle, followed by at least one unrelated stock vehicle replacement.


## ResourceGraph v3 update (2026-12-28)

The archived PC GT-R HI/LO pair was rescanned with the all-data-type ResourceGraph v3 walker. Results: HI 167 nodes / 550 data edges / 235 pair-local unresolved imports; LO 174 / 584 / 235. The full-ID set intersection is 100; union 241. After paired GraphicsSpec root normalization, 66 HI-only and 73 LO-only IDs remain, with 146 stream placement differences. The v3 report is a read-only graph inventory, not an ownership classification. Global BNDL import classification is pending a scan of the user's complete installed game root.

See [the full GT-R v3 findings and scan procedure](https://github.com/treizederfer-web/dumps-and-other-files/blob/main/contexte/GTR_435169_RESOURCE_GRAPH_V3_2026-12-28.md).
