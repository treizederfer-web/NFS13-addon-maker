# ADDON creation modes — architecture proposal

**Status:** architecture decision / implementation plan (not yet implemented in code)  
**Applies to:** NFS13 Addon Maker  
**Current code baseline:** v0.2.0a5, HEAD `4103a21287d46acd0901e2c396f52a0c08c9f69c`  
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
- A donor is "supported" only after both HI and LO pass the identity profile and the selected physics profile's complete structural/fingerprint checks.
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
2. Run the existing identity retarget plan for HI and LO.
3. Inspect the handling/physical layout and evaluate registered donor/physics profiles.
4. If the identity profile is accepted, standard identity conversion remains available.
5. Enable only the physics writers whose donor fingerprint and field layout match this exact pair in both HI and LO. Unknown/unmatched layouts keep custom writes disabled; dry-run and read-only inspection remain available.
6. Write to a temporary sibling output, reopen and validate both bundles, then publish atomically (including the existing opt-in overwrite/rollback behavior).

This mode must not lose the ability to convert a valid mod that has no custom performance sheet.

### Mode B — FROM SCRATCH (native donor)

Source panel:
- installed MW2012 game root
- native donor vehicle selector populated from matching `VEH_*_HI.BNDL` / `VEH_*_LO.BNDL` pairs under `VEHICLES`
- show source vehicle ID and file pair; enrich labels with manufacturer/model/category only after their VehicleList fields are decoded and verified
- display donor support status, e.g. `Identity profile: supported`, `Physics profile: GT-R Egoist / U9X only`, or `Physics: inspect-only`

Workflow:
1. Scan the native `VEHICLES` folder for HI files and pair each one with the exact matching LO file. Ignore incomplete pairs and report them rather than guessing.
2. Open candidate pairs read-only and resolve their source ID from Genesys data. The filename ID is a cross-check, not the sole source of truth.
3. Validate each candidate against the current identity profile. Do not list an incompatible pair as ready to convert; it may be shown under an unsupported/inspection-only list with a reason.
4. User chooses a target ADDON vehicle ID and fills manufacturer/model/year/category plus the technical specification.
5. Set the NFS13Fix fallback donor reference to the selected native donor by default. Keep the new ADDON's own vehicle identity separate from that donor ID.
6. Run the exact same ID-retarget pipeline on an in-memory copy of both native BNDLs. Original `VEHICLES\VEH_..._HI/LO.BNDL` files must remain byte-identical.
7. Apply a physics writer only when the exact registered donor profile matches HI and LO and all read-back assertions pass.
8. Generate the same `addon.json`, `conversion-report.json`, HI and LO outputs as Mode A, plus a clearly labelled asset-workspace scaffold.

### Important physics boundary for FROM SCRATCH

The existing standalone V4.0.3 writer is a **strict GT-R Egoist donor / U9X calibration path**. It verifies the GT-R's known resource graph and data fingerprints, updates both local HI/LO HandlingBehaviour copies, validates the five PhysicalDefinition child-resource mappings and checks the serialized read-back. Its U9X handling calculation preserves/scales the GT-R curve shape and uses explicit U9X calibration anchors (virtual RPM, aggregate power, target speed and nominal tyre size); the optional total-mass write is also guarded by the known GT-R rigid-body profile.

Therefore:
- Selecting the GT-R Egoist as a native donor can expose the registered V4.0.3/U9X profile, with its assumptions and limitations displayed to the user.
- This does **not** mean any seven-field custom performance sheet is automatically writable for every GT-R-based target. The current U9X path is a specific calibration profile, not a universal spec-to-physics engine.
- Other native donors are not "unlocked" merely because their BNDLs are present in the game. They need a separately validated physics profile.
- Third-party REPLACE pairs can use the same writer only if their full HI/LO fingerprint matches a registered supported donor profile. A filename or source ID match alone is insufficient.
- For the S2000 AP2, first inspect both HI and LO. Build a separate S2000 identity/physics profile from its own schemas, imports, tangent layout, gearbox, masses and read-back evidence; do not borrow GT-R offsets or fingerprints.

A future registry can make support explicit, for example:

| Profile key | Accepted donor fingerprint | Physics writer | State |
|---|---|---|---|
| `gtr_egoist_u9x_v4_0_3` | exact GT-R Egoist HI + LO data/layout | existing U9X calibration + guarded GT-R mass | known restricted profile |
| `s2000_ap2_<revision>` | to be established from actual AP2 HI + LO | AP2-specific writer | not yet implemented |
| other native/mod donors | exact profile required | profile-specific | inspect-only until proven |

Each profile should have `matches(hi, lo)`, `plan(...)`, `apply(...)` and `verify_readback(...)` operations. The match step must fail closed if HI and LO differ or if any expected schema, import, array count, donor value or resource relationship is absent.

## Shared backend architecture

Refactor the current command flow around one source request/plan rather than branching into separate converters:

- `CreationMode`: `replace_to_addon` or `from_scratch`.
- `VehicleSource`: source kind, HI path, LO path, verified source vehicle ID, optional native game root, and user-facing donor label.
- `ConversionRequest`: creation mode, source pair, new ADDON ID, NFS13Fix donor/fallback ID, manufacturer/model metadata, selected technical inputs, output and overwrite policy.
- `DonorProfileRegistry`: identifies supported identity and physics profiles from actual HI/LO content.
- `ConversionPlan`: stores the resolved source identity graph, resource ID map, optional physics write plans, manifest preview, output scaffold plan and report evidence.
- One executor performs staged writes, read-back, semantic validation and final publication for either mode.

Potential module boundaries:
- `native_vehicles.py`: scan and pair native HI/LO files; resolve display metadata when its VehicleList structure is documented.
- `sources.py`: source selection and validation shared by both modes.
- `physics_profiles/`: explicit donor fingerprints and writer adapters; no donor-specific code in GUI widgets.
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
6. A supported GT-R pair selects only the explicit V4.0.3/U9X profile; report records the profile assumptions.
7. A non-GT-R or mismatched HI/LO pair cannot enter that writer and returns an inspect-only reason.
8. Physics writes are checked by fresh BNDL reopen and exact value read-back in each variant.
9. Asset scaffold is created with README markers and no false claim of compiled model/texture support.
10. Overwrite works in both modes and never targets the game's native `VEHICLES` directory.
11. End-to-end test in Solo Free Roam for each donor profile before labelling it game-validated.

## Recommended implementation order

1. User validates the current a5 package/tests and confirms the GUI state; do not mix untested a5 changes with the new architecture.
2. Implement native vehicle discovery/pairing and an inspection-only donor picker.
3. Add the FROM SCRATCH identity-only path using the existing retarget engine, source immutability checks, report mode marker and asset scaffold. The user can test cloning native donor assets before physics is integrated.
4. Register V4.0.3 as an explicit restricted GT-R Egoist/U9X profile and route only exact-matching donors through it.
5. Establish and add more profiles one donor at a time (S2000 AP2 is a candidate after HI/LO inspection).
6. Generalize the single-source technical-spec-to-physics engine once each physical field/tangent convention has a proven writer and read-back.
7. Develop the 3D/material/texture importer as a separate subsystem after the BNDL graph and resource dependency rules are documented.

## Current decision

Adopt the two-mode architecture. Keep one shared conversion/validation engine, add a native donor catalog and profile registry, and make physics availability depend on verified donor fingerprints rather than the UI mode alone. The mode selector must never act as a bypass around structural validation.
