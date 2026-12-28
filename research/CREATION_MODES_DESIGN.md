# ADDON creation modes — architecture proposal

**Status:** two-mode UI/backend is still a design plan; schema-driven physics writer is implemented  
**Applies to:** NFS13 Addon Maker  
**Current code baseline:** v0.2.0a7 (dynamic writer; REPLACE → ADDON plus existing ADDON performance update; FROM SCRATCH still pending)  
**Date:** 2026-12-28

## Objective

Expose two explicit creation modes in the GUI while keeping one shared conversion engine:

1. **REPLACE → ADDON** — use a third-party mod's existing PC retail HI/LO BNDL pair as the source.
2. **FROM SCRATCH (native donor base)** — select an intact native vehicle from the installed game, clone its HI/LO vehicle bundles into a new ADDON identity, and use that native vehicle as the donor/fallback reference.

"From scratch" means that the ADDON is newly created from a selected native donor, not that the physical resource graph is fabricated from zero. The first generated package will initially retain the donor's 3D model/material/texture assets unless a later asset-conversion pipeline replaces them.

## Non-negotiable invariants

- Both modes use the same validated BND2 reader, Genesys identity discovery, ID retargeting, atomic output, report and read-back verification.
- Input BNDLs are always read-only. In FROM SCRATCH, native game BNDLs are never edited in place; only new output copies are written under the selected output/Mods folder.
- Never infer a vehicle resource ID from a filename alone when the BNDL itself can verify the VehicleComponent GameChangerID.
- Never retarget every nearby resource ID by numeric range alone. Preserve the existing schema/reachability rules and expand only with explicit evidence.
- A donor is eligible for custom physics only after both HI and LO pass the identity-retarget checks and the dynamic inspector resolves every required physical field without ambiguity. Physics eligibility is schema/layout-driven, not donor-fingerprint-driven.
- A successful file read-back is not equivalent to an in-game validation. Reports must keep these proof levels separate.
- The current NFS13Fix runtime manifest contract remains unchanged unless runtime support for new fields is implemented and tested. Store creation mode, donor source paths, asset-workspace details and physics profile evidence in `conversion-report.json`, not speculative `addon.json` fields.

## User experience

Place a prominent mode selector at the top of the main window (two tabs or a two-option selector):

- `REPLACE → ADDON`
- `FROM SCRATCH — Base donneur natif`

The common lower sections remain shared: ADDON identity, technical specification, drivetrain/gear preview, output destination, overwrite option, dry-run, physical inspection and conversion. Only the source-selection panel changes with the selected mode. This avoids maintaining two independent GUIs.

### Mode A — REPLACE → ADDON

Source panel:
- HI BNDL path
- LO BNDL path
- optional explicit source vehicle ID
- optional NFS13Fix fallback donor ID (current behavior)

Workflow:
1. Read the selected pair and detect/validate the source ID.
2. Run the dynamic physical inspection on the original HI/LO pair, resolving nested tangent XY, power scalars, mass offsets, aero speed fields and gearbox final drives through Genesys schemas.
3. Run the existing identity retarget plan for HI and LO.
4. If the identity profile is accepted, standard identity conversion remains available.
5. Enable the generic physical writer only when the inspector returns `write_ready: true` for both variants. No GT-R/U9X or per-car fingerprint is required; unknown/ambiguous layouts keep custom writes disabled.
6. Write to a temporary sibling output, reopen and re-inspect both bundles, verify every physical value written, then publish atomically (including the existing opt-in overwrite/rollback behavior).

This mode must not lose the ability to convert a valid mod that has no custom performance sheet.

### Mode B — FROM SCRATCH (native donor)

Source panel:
- installed MW2012 game root
- native donor vehicle selector populated from matching `VEH_*_HI.BNDL` / `VEH_*_LO.BNDL` pairs under `VEHICLES`
- show source vehicle ID and file pair; enrich labels with manufacturer/model/category only after their VehicleList fields are decoded and verified
- display donor support status, e.g. `Identity profile: supported` and `Physics layout: ready for dynamic writer` or `Physics layout: inspect-only` with the exact HI/LO blockers

Workflow:
1. Scan the native `VEHICLES` folder for HI files and pair each one with the exact matching LO file. Ignore incomplete pairs and report them rather than guessing.
2. Open candidate pairs read-only and resolve their source ID from Genesys data. The filename ID is a cross-check, not the sole source of truth.
3. Validate each candidate against the current identity profile. Do not list an incompatible pair as ready to convert; it may be shown under an unsupported/inspection-only list with a reason.
4. User chooses a target ADDON vehicle ID and fills manufacturer/model/year/category plus the technical specification.
5. Set the NFS13Fix fallback donor reference to the selected native donor by default. Keep the new ADDON's own vehicle identity separate from that donor ID.
6. Run the exact same ID-retarget pipeline on an in-memory copy of both native BNDLs. Original `VEHICLES\VEH_..._HI/LO.BNDL` files must remain byte-identical.
7. Apply the same schema-driven physics writer as Mode A when the HI/LO inspector returns write-ready; do not introduce a separate FROM SCRATCH physics implementation.
8. Generate the same `addon.json`, `conversion-report.json`, HI and LO outputs as Mode A, plus a clearly labelled asset-workspace scaffold.

### Generic physical writer — current implementation

The historical standalone V4.0.3 tool remains a GT-R Egoist / U9X calibration utility, but Addon Maker no longer imports its donor fingerprint or static offsets. The new Addon Maker writer uses dynamic field offsets returned by `inspect_performance_layout(hi, lo)`:

- `Power_curve` scalar fields are resolved through Genesys member hashes and checked as inline float32 fields.
- `TorqueCurve` and its count are resolved through the schema. Each torque-point record is bounded by the schema stride. The nested `TangentIn` and `TangentOut` type IDs must resolve to a `Point2D` schema containing an inline float2 `XY` member.
- Every gearbox schema child is discovered through the Engine schema; its `Differential` member must be an inline float32 field.
- Aero DesignTopSpeed and BoostTopSpeed are resolved through the AerodynamicBehaviour schema.
- The PhysicalDefinition → RigidBodies array is decoded through schema fields, and each RigidBody.Mass absolute offset is returned.
- HI and LO offsets are computed independently. Missing schemas, pointers where inline values are expected, fields outside the data chunk, import overlap, writable-field overlap, invalid values or mismatched torque-point counts block writing.

The seven-field writer keeps the donor's torque-point count, samples the generated three-knot Hermite curve, scales existing rigid-body masses proportionally to the requested total, scales both detected aero speed scalars by the target/donor design-speed ratio and scales each detected gearbox final drive inversely by that ratio. These are explicit approximations and are recorded in `conversion-report.json`. Gear count, individual gear ratios, shift thresholds, transmission topology, tire grip, downforce, 0–100 and Rollout are not rewritten.

This removes per-car physics fingerprints and hard-coded offsets. It does **not** remove the existing identity-retarget restrictions: the selected pair must still satisfy the current verified VehicleComponent / RaceCarPhysicalDefinition / HandlingBehaviour / VehicleGraphicsSpec graph and resource relationship checks. Expanding those identity graph rules is separate work from making physics writes schema-driven.

The same function is intended for both REPLACE → ADDON and FROM SCRATCH. It is wired to the **2. Générer l'ADDON** action and to the targeted `update-addon` flow for already generated packages (which deliberately skips identity retargeting). The FROM SCRATCH UI and native donor scanner are not implemented yet.

## Shared backend architecture

Refactor the current command flow around one source request/plan rather than branching into separate converters:

- `CreationMode`: `replace_to_addon` or `from_scratch`.
- `VehicleSource`: source kind, HI path, LO path, verified source vehicle ID, optional native game root, and user-facing donor label.
- `ConversionRequest`: creation mode, source pair, new ADDON ID, NFS13Fix donor/fallback ID, manufacturer/model metadata, selected technical inputs, output and overwrite policy.
- `IdentityProfileRegistry`: retains the validated resource-graph rules for retargeting. The physical writer itself is schema-driven and does not require a donor profile.
- `ConversionPlan`: stores the resolved source identity graph, resource ID map, optional physics write plans, manifest preview, output scaffold plan and report evidence.
- One executor performs staged writes, read-back, semantic validation and final publication for either mode.

Potential module boundaries:
- `native_vehicles.py`: scan and pair native HI/LO files; resolve display metadata when its VehicleList structure is documented.
- `sources.py`: source selection and validation shared by both modes.
- `physical_layout.py` / `performance.py`: dynamic Genesys field discovery, write plan, staged application and read-back. Additional adapters are only needed if another schema family genuinely differs; never create a registry of per-car offsets.
- `assets.py`: create workspace folders and marker/readme files only until a genuine model/texture compiler exists.

The GUI should only collect a `ConversionRequest` and display plan/report output. It should not implement independent retargeting or physics logic.

## Asset workspace scaffold

Initial FROM SCRATCH output may contain:

```text
ADDON_<name>/
  VEH_<new-id>_HI.BNDL
  VEH_<new-id>_LO.BNDL
  addon.json
  conversion-report.json
  assets/
    source/
      models/
        README.md
      textures/
        README.md
      materials/
        README.md
    work/
      README.md
    converted/
      HI/
        README.md
      LO/
        README.md
    README.md
```

These folders are **workspace placeholders**, not runtime-loaded custom assets. The generated BNDLs continue to contain the donor's original assets until a later importer/compiler builds a valid Chameleon resource graph and rewrites all appropriate resource IDs/imports. The report and marker files must say this plainly. Do not claim that dropping FBX/OBJ/PNG files into the scaffold changes the in-game vehicle.

When a real asset pipeline is developed, it must distinguish vehicle-owned resources from shared/global resources, clone and retarget only the correct dependency closure, preserve external shared references, and validate both HI/LO. Blindly changing every nearby resource ID is prohibited.

## Output and safety

- Reuse the a5 safe overwrite mechanism in both modes.
- FROM SCRATCH output must be outside the game's original `VEHICLES` source directory. Reject any destination that resolves inside the native game `VEHICLES` tree.
- Keep source BNDL hashes and timestamps in the report before/after conversion; assert the source files did not change.
- Record `creation_mode`, verified donor ID, donor pair paths and hashes, identity profile result, physics profile key/status, write plan, read-back results and asset scaffold status in `conversion-report.json`.
- Do not change the manifest contract just to store UI mode. Existing `donorVehicleId` remains the runtime fallback ID unless a separately tested manifest contract is introduced.

## Test strategy

Before UI work, prove the engine functions using synthetic fixtures and the real donor pair:

1. Native scanner pairs matching HI/LO files and rejects missing/mismatched variants.
2. Native vehicle identity is resolved from BNDL Genesys content; filename ID is checked against it.
3. Both modes produce equivalent identity-retarget plans when given the same source HI/LO pair.
4. FROM SCRATCH sets the selected native donor as the NFS13Fix fallback by default and creates a new, non-overlapping ADDON identity.
5. Source HI/LO hashes remain unchanged after dry-run and conversion.
6. Synthetic schema variants with different nested offsets use the same writer without any vehicle-ID or donor-hash fingerprint.
7. Unknown/pointer-based/overlapping tangent or physical fields are rejected, with no mutation of the in-memory source resources.
8. Multiple real donor pairs (including a S2000 AP2 pair) are inspected; every ready pair is converted and reopened with exact value read-back in both variants.
9. Asset scaffold is created with README markers and no false claim of compiled model/texture support.
10. Overwrite works in both modes and never targets the game's native `VEHICLES` directory.
11. End-to-end test in Solo Free Roam for each donor profile before labelling it game-validated.

## Recommended implementation order

1. Run the complete automated suite on v0.2.0a6 and inspect the GUI with a known donor pair.
2. Exercise `inspect-performance` and custom `convert` on at least two real HI/LO pairs with different point/tangent offsets; the S2000 AP2 is a priority candidate.
3. Validate the generated BNDLs in game and compare their in-game torque, speed, shifting and handling to the technical-sheet model. Keep structural/read-back success separate from game validation.
4. Expand the identity-retarget resource graph where other valid donors differ; do not confuse identity-profile failures with physical-writer eligibility.
5. Implement native vehicle discovery/pairing and an inspection-only donor picker.
6. Add the FROM SCRATCH identity-only path using the existing retarget engine, source immutability checks, report mode marker and asset scaffold. Reuse the same dynamic writer when the selected native pair is write-ready.
7. Develop the 3D/material/texture importer as a separate subsystem after the BNDL graph and resource dependency rules are documented.

## Current decision

Adopt the two-mode architecture and one shared conversion engine. Keep identity-retarget validation explicit, but make physical-write eligibility depend on dynamically resolved Genesys fields in both HI and LO—not donor fingerprints or per-car offset tables. The current UI remains REPLACE-only until the native donor picker and FROM SCRATCH executor are built.
