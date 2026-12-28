# Changelog

## 0.2.0a10 — nested physical-structure pointer bounds correction

- Corrected `RaceCarPhysicalDefinition.PhysicalDefinition` validation: a plain Genesys pointer occupies a four-byte slot in the parent object; it must not be bounded using the target struct's full size.
- Added descriptor-aware nested-structure validation for inline values and simple pointers, applied to HandlingBehaviour.Engine, AerodynamicBehaviour, Engine.Power_curve, PhysicalDefinition and gearbox structs.
- Corrected `PhysicalDefinition.RigidBodies`: the parent stores a 32-bit pointer to an inline array, while `mu_type_size` is the RigidBody element stride (for the Supra extraction, the schema describes a RigidBody record rather than a four-byte array element).
- Nested object bases and target struct spans are checked against the owning Genesys chunk. Pointer slots that are external resource imports fail closed with an explicit resource-aware-resolution blocker.
- Added regressions for a small RaceCarPhysicalDefinition parent containing a pointer to a larger PhysicalDefinition schema, pointer metadata-width variants, true out-of-bounds slots, and RigidBody element-size semantics.
- GitHub Actions Python tests run #62 (`52237020092`): package compileall succeeded and all 61 tests passed.
- Validation boundary: no new inspection of the user's real Supra HI/LO pair or in-game ADDON test is included. This fixes descriptor/bounds handling; it does not yet implement external-resource import resolution or universal identity retargeting.

## 0.2.0a9 — TorqueCurve pointer-slot bounds correction

- Corrected the interpretation of Genesys `mu_type_size`: it describes each array element, not the storage width of a pointer field inside its parent object.
- Validate the in-object TorqueCurve pointer as a four-byte slot within the Power_curve schema, while separately checking that the declared element size matches the Point2DWithTangents schema.
- Keep rejection of genuinely out-of-bounds pointer slots, unsupported storage paths, external resource imports, duplicate point pointers and malformed element schemas.
- Added a regression fixture matching the independently extracted MW2012 layout: TorqueCurve at offset `0x4C`, element size `0x48`, Power_curve schema size `0x54`. Also tests out-of-bounds pointers and element-size mismatches.
- GitHub Actions Python tests run #54 (`52235507653`): package compileall succeeded and all 59 tests passed.
- Validation boundary: this is a schema-level regression fix, not yet a successful inspection of the user's real Supra HI/LO pair or an in-game ADDON test.

## 0.2.0a8 — Genesys value-type and array indirection resolver

- Decode the four ordered 2-bit Genesys value-type slots as value, pointer, array and offset operators instead of treating raw flags as a single pointer bit.
- Resolve TorqueCurve storage from the declared operator chain. The inspector supports pointer → inline-struct array and pointer → array → chunk-local point pointers; point records are validated individually for bounds, alignment and duplicate addresses.
- Resolve an array's count property from its owning GenesysType field-table pointer and verify that it identifies the declared TorqueCurveCount / RigidBodiesCount field.
- Reject unsupported nested object storage paths and external resource-import-backed torque-point entries rather than assuming they are inline or chunk-local.
- Keep physical mass inspection aligned with the actual RigidBodies pointer → inline-array schema.
- Add synthetic regression coverage for descriptor decoding, count-property links, pointer arrays, inline arrays, external import rejection and duplicate point pointers.
- GitHub Actions Python tests run #46 (`52234563539`): compileall succeeded and 58 tests passed.
- Validation boundary: no real Supra 122682 HI/LO run or in-game ADDON test is included in this release. The V4 identity graph remains a separate portability blocker; no-donor FROM SCRATCH construction is still an architecture target, not an implemented feature.

## 0.2.0a7 — Reopen existing ADDON and update performance data
- Added `Ouvrir un ADDON déjà généré` to the GUI. It validates addon.json and the matching HI/LO pair, restores the existing identity/metadata and preloads the latest saved seven-field technical sheet when present.
- Added the GUI action `3. Mettre à jour les stats` and CLI command `update-addon --addon-dir ...`; it modifies the existing ADDON's physical HI/LO data without performing a second identity retarget.
- The updater stages new HI/LO bundles, reopens and verifies the physical read-back, then replaces only HI, LO and conversion-report.json. addon.json, model/texture assets and unrelated user files remain untouched.
- The updater records a performance update history and uses rollback if publication fails. Older Addon Maker folders without a saved technical sheet can still be opened; the seven fields must be supplied before updating.
- Decoupled read-only physical root discovery from the V4 five-child identity-retarget requirement. Physical inspection no longer rejects a pair merely because its RaceCarPhysicalDefinition does not import the exact sourceID+4..+8 child pattern; the existing identity converter still requires that validated V4 graph.
- Added tests for reopening manifests/reports, regular HI/LO pair validation, update command parsing, asset/manifest preservation and rollback. The current CI run covers 53 tests.

## 0.2.0a6 — Schema-driven dynamic physics writer
- Added Genesys schema resolution for inline nested Point2D XY members inside TangentIn and TangentOut; each HI/LO BNDL receives independent absolute offsets.
- Added write-readiness diagnostics for required scalar/tangent/aero/gearbox/mass fields, bounds, imports, overlapping writes and HI/LO torque-point count consistency.
- Added donor-fingerprint-free custom physics serialization for the generic REPLACE → ADDON converter and GUI button “2. Générer l'ADDON”.
- Writes a Hermite torque curve while preserving donor point count, scales each rigid-body mass proportionally to the requested total, scales detected aero speed scalars and detected gearbox final drives.
- Reopens both staged BNDLs and verifies written curve values/tangents, scalar values, individual/total mass, aero speed fields and gearbox final drives before publication.
- Added synthetic tests for dynamic nested offsets, writer operation without donor fingerprints, Hermite anchor preservation and fail-closed no-mutation behavior.
- Important boundaries: existing identity retarget graph restrictions remain; FROM SCRATCH/native donor UI is not implemented; gear count, shift thresholds, tires, downforce, 0–100 and Rollout are not written. Structural and byte-level read-back are not in-game physics validation.

## 0.2.0a5 — Safe ADDON updates and configuration validation
- Added an explicit GUI checkbox and CLI `--overwrite` option to update an existing Addon Maker output.
- Replacement is opt-in, confirmed in the GUI, and limited to a valid existing ADDON folder with matching `vehicleId` and HI/LO bundles.
- New files are staged and verified before a sibling-directory swap; the previous folder is restored if publishing fails.
- Added conversion-report overwrite metadata and tests for non-default class/drivetrain/gear/tyre selections.
- Clarified that only `vehicleClass` is stored in `addon.json`; transmission, gear count and tyre profile remain preview-only and do not alter BNDL physics.
- Clarified that the separate V4.0.3 GT-R Egoist/U9X physics writer is not yet integrated into this generic converter and cannot be used as a universal donor profile.

## 0.2.0a4 — Vehicle configuration preview
- Added donor-inherited ADDON category selection and explicit Exotic/Sports/Muscle/Race/SUV/Everyday overrides.
- Added preview-only transmission, gear-count (4–8) and tyre/grip-profile selections.
- Stored the category as `vehicleClass` in addon.json; drivetrain, gear count and tyre/grip selections remain report-only preview data and are not persisted or applied to BNDL.
- Expanded validation and unit tests for the new configuration model and manifest metadata.
- Widened the Destination label so “Dossier ADDON” is fully visible.

## 0.2.0a3 — Genesys inherited-field resolution
- Resolve duplicate inherited member hashes by preferring the most-derived schema declaration.
- Preserve duplicate declarations within a single schema so malformed type layouts still fail visibly.
- Add regression coverage for Point2DWithTangents redeclaring Point2D XY/XYCount fields.


## 0.2.0a2 — Inspector startup fix
- Fixed `inspect-performance` startup failure caused by the missing `TYPE_OBJECT` import in the Genesys object-type check.
- Added a regression test that executes `_locate_handling_nodes` against a synthetic HandlingBehaviour → Engine → Power_curve schema graph.
- Confirmed the full automated suite passes: 31 tests.


## 0.2.0a1 — Performance research preview

- Added a seven-field single-source vehicle technical sheet.
- Added a constrained three-knot Hermite torque-curve preview.
- Added read-only `inspect-performance` for HI/LO torque-point raw bytes, gearbox final-drive values, aerodynamic speed scalars and rigid-body mass layouts.
- Added a GUI action to inspect the donor physics layout without writing files.
- Blocked custom-performance conversion until inline tangent storage is verified against the actual retail bundle bytes.
- Removed independent `displayStats` injection from addon manifest generation.
- Preserved standard REPLACE → ADDON conversion and automatic mods-folder installation.

## 0.1.2

- Added optional direct generation into the NFS13Fix `mods` folder with overwrite protection.
