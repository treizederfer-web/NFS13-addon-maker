# NFS13 Addon Maker

**Version 0.2.0a10 — nested physical pointer bounds fix**

A small command-line tool for preparing Need for Speed: Most Wanted (2012) PC replacement-vehicle bundles as independent NFS13Fix ADDON folders.

This alpha release remains intentionally conservative. It improves the Genesys schema reader so pointer/array layouts are decoded explicitly, but the complete identity graph transformer is still profile-limited. It does not yet claim universal vehicle portability.

## What it does today

- Reads retail PC BND2 v5 vehicle bundles (`HI` + `LO`), including their compressed resource chunks and import tables.
- Inspects resource counts, type IDs, streams, namespaces, and duplicate IDs.
- Identifies the `VehicleComponent`, `RaceCarPhysicalDefinition`, `HandlingBehaviour` and `VehicleGraphicsSpec` roots for a source vehicle.
- Retargets the verified identity resources while preserving each resource's 64-bit namespace prefix.
- Rewrites matching import-table references in both bundles.
- Walks the Genesys object graph and updates only schema-declared inline `CgsCore.UniqueId` fields whose values belong to the source vehicle's validated `sourceVehicleId .. sourceVehicleId + 0x100` window.
- Generates the `addon.json` file used by the NFS13Fix dynamic ADDON registry.
- Loads native manufacturer names and IDs from the installed PC game (`VEHICLES\VEHICLELIST.BNDL` + `UI\LANGUAGE\0001.BNDL`) instead of requiring a guessed numeric ID.
- Offers a `Custom` manufacturer choice for brands not present in the base game; its private ID is generated consistently from the normalized brand name.
- Writes a JSON conversion report with the remap table, GameChangerID updates, resource counts, output sizes and SHA-256 hashes.
- Reopens each written BNDL and verifies resource rows, decompressed chunks and import tables.
- Adds a single-source technical specification (power, torque, RPM, redline, mass, target speed) and a three-knot Hermite curve generator.
- Adds `inspect-performance`, a read-only Genesys schema walk that resolves the inline `Point2D.XY` child offsets for TangentIn/TangentOut separately in HI and LO, plus power-curve scalars, gearbox final drives, aerodynamic speed fields and each rigid-body mass offset.
- Decodes the four ordered Genesys value-type slots (value/pointer/array/offset) and follows supported TorqueCurve array layouts: pointer → inline records or pointer → array → chunk-local record pointers. It validates the array's linked count property against the schema and rejects unsupported/external-import-backed point storage.
- Adds a schema-driven writer with no vehicle ID, donor hash or per-car offset fingerprint. In the current REPLACE path it writes torque-curve data and scales the source vehicle's rigid-body mass distribution, detected aero speed values and gearbox final drives. This is a source-preserving prototype, not the no-donor FROM SCRATCH builder.
- The converter reopens both generated BNDLs and re-inspects the physics. It verifies the curve points/tangents, scalar values, individual masses and total mass, aero speed fields and every gearbox final drive before publishing the ADDON folder.
- Adds an ADDON category selector (inherit donor by default) and preview metadata for transmission, forward-gear count and tyre/grip profile. The category remains in `vehicleClass`; the seven numerical technical-sheet values plus transmission, gear count and tyre profile are saved under `custom_performance` in `addon.json`. Those three configuration values remain preview-only and are not applied to the BNDL or consumed by the current NFS13Fix runtime.
- Adds **Ouvrir un ADDON déjà généré…** to restore identity, configuration and the seven-field sheet from manifest metadata when its HI/LO fingerprints match, or from the current BNDLs via the read-only physical inspector when metadata is missing or stale.
- Adds `3. Mettre à jour les stats` plus the CLI command `update-addon --addon-dir ...`; it modifies the existing ADDON's physical HI/LO data without performing a second identity retarget.
- The targeted updater publishes the new HI/LO pair, the updated `custom_performance` block and HI/LO SHA-256 fingerprints in `addon.json`, and `conversion-report.json` as one rollback-protected update. Identity fields and unrelated assets/user files are preserved.
- Read-only physical root discovery is independent from the V4 five-child identity-retarget requirement. That makes inspection possible on more vehicle layouts; it does not yet broaden the identity converter's supported graph.

Unknown resources, meshes, Renderables, Model keys, materials and texture keys are preserved. This release does **not** indiscriminately retarget every resource whose ID happens to be near the replaced vehicle ID.

## What it does not do yet

- The dynamic physics writer has no donor fingerprint and does not contain GT-R-specific offsets. The reader now follows two TorqueCurve layouts and verifies the linked count field, but external import-backed point resources and other storage chains remain read-only until their ownership semantics are implemented. The Supra 122682 HI/LO pair has not yet been rerun with this resolver. Do not remove a guard until the actual pointer/import graph is decoded.
- The writer uses the existing 3-knot Hermite model and, in REPLACE mode, preserves the source vehicle's point count and mass distribution while scaling detected aero speed values and gearbox final drives. These are explicit source-preserving approximations, not a fully calibrated drivetrain/aero simulation. FROM SCRATCH must generate these values from technical inputs and assets, not copy them from a donor car.
- Transmission type, gear count, gear/shift thresholds, tyre grip, downforce, 0–100 and Rollout are not modified by the seven-field writer. Transmission, gear count and tyre/grip family are saved in `custom_performance` as preview-only metadata; they are not yet applied to the BNDL.
- The physical writer is donor-independent, but this does not yet make the entire BNDL converter universal: the current identity-retarget path still requires its validated VehicleComponent / RaceCarPhysicalDefinition / HandlingBehaviour / VehicleGraphicsSpec resource graph and child-resource relationships. Pairs outside that identity profile are rejected before writing.
- The two-mode architecture is still only partly implemented. The current GUI exposes REPLACE → ADDON and existing-ADDON update. The intended FROM SCRATCH mode must build a complete standalone BND2/Genesys vehicle graph from technical data and supplied assets, with no vehicle donor/reference; its graph builder, asset importer and GUI/executor do not exist yet.
- Manual `displayStats` injection has been removed from the manifest builder. Display HP, top speed, 0–100, and NFS13Fix Rollout ratings will only be generated after physics is serialized, reopened, decoded, and calibrated.
- The single-source writer now serializes the seven-field specification into the discovered power curve, rigid-body masses, aerodynamic speed scalars and gearbox final drives. It does not yet predict every in-game handling attribute or display metric.
- It does not rebuild or convert model geometry, skeletons, materials or textures between different formats.
- It does not generate UI/LANGUAGE BNDLs. NFS13Fix's in-memory localized-text resolver is intended to provide ADDON labels.
- It does not rewrite shared/global game resources or external dependencies referenced by the replacement vehicle.

These are planned stages. They must be implemented against identified schemas and validated against actual in-game loads before being labelled supported.

The target architecture is documented in [research/CREATION_MODES_DESIGN.md](research/CREATION_MODES_DESIGN.md). The generic identity-retarget design remains research-only in [research/GENERIC_IDENTITY_RETARGET_DESIGN.md](research/GENERIC_IDENTITY_RETARGET_DESIGN.md). The first complete installed-root GT-R audit is now documented in [research/GTR_435169_PAIR_UNRESOLVED_INCOMING_PROVENANCE_2026-12-31.md](research/GTR_435169_PAIR_UNRESOLVED_INCOMING_PROVENANCE_2026-12-31.md): all 94 pair-unresolved external targets have base-game cross-vehicle references and non-mod ResourceTable copies, but duplicated-payload/runtime-precedence questions remain. The evidence is specific to GT-R 435169; the universal identity graph transformer, no-donor BND2/Genesys builder, asset importer and FROM SCRATCH executor remain to be implemented. The current GUI supports REPLACE → ADDON and reopening/updating an existing ADDON only.

## Read-only cross-vehicle identity profiling

The research helper `research/compare_identity_profiles.py` compares nested UniqueId v3 reports
from multiple vehicles and, when available, their typed HI/LO resource-graph reports. It reports
how many resource-own GameChangerIDs fall inside the legacy GT-R V4 `sourceID..sourceID+0x100`
window, groups those identities by Genesys schema, and lists direct imports from each
`RaceCarPhysicalDefinition` root. This is intended to expose vehicle-to-vehicle differences
before broadening the production retargeter.

Example (after placing the reports in the working folder):

```powershell
$env:PYTHONPATH = "src"
python .\research\compare_identity_profiles.py `
  --nested-report .\supra-nested-identity-report-v3.json `
  --nested-report .\gtr-egoist-435169-nested-identity-report-v3.json `
  --resource-graph-report .\supra-resource-graph-report.json `
  --output .\identity-profile-comparison-v1.json
```

The output is strictly diagnostic: it does not build an ID map, modify BNDLs, or infer exclusive
ownership. The `+0x100` window is measured as a legacy-profile characteristic, not assumed to be
a universal identity-allocation rule. Physical imports and HI/LO-local incoming references still
require exact 64-bit global incoming-reference analysis before any production retarget.

## Read-only identity/resource consistency inspection

Use `research/inspect_identity_consistency.py` after generating both a nested
UniqueId v3 report and a typed HI/LO resource graph v1 report for the same
vehicle. It links every schema-declared own GameChangerID to its full
ResourceID and stream, identifies graph nodes without an own identity field
(such as ConvexHull), reports HI/LO identity consistency, and lists non-own
UniqueId fields whose numeric value matches one or more graph ResourceID low32
keys.

```powershell
$env:PYTHONPATH = "src"
python .\research/inspect_identity_consistency.py `
  --nested-report .\supra-nested-identity-report-v3.json `
  --resource-graph-report .\supra-resource-graph-report.json `
  --output .\supra-identity-resource-consistency-v1.json
```

A matching low32 key is only a candidate relationship. The tool does not infer
field semantics, allocate IDs, or authorize a rewrite; it is a read-only
consistency inventory intended to keep ResourceID rows and own GameChangerID
fields together in the later allocator design.

## Read-only global identity import classification

After creating an exact full-64-bit incoming-import scan for all ResourceIDs in a
vehicle's typed HI/LO graph, use `research/classify_identity_imports.py` to group
incoming BNDL import edges by the source HI/LO pair, other vehicle BNDLs, mod BNDLs
and other game BNDLs.

```powershell
$env:PYTHONPATH = "src"
python .\research\classify_identity_imports.py `
  --resource-graph-report .\supra-resource-graph-report.json `
  --global-import-report .\supra-122682-global-incoming-imports.json `
  --output .\supra-identity-import-ownership-v1.json
```

By default, the source pair is matched by the basenames
`VEH_<sourceVehicleId>_HI.BNDL` and `VEH_<sourceVehicleId>_LO.BNDL`.
Use repeated `--source-bundle-name` arguments to override those names.

The classifier requires exact target-filter coverage of every ResourceID in the
typed graph and refuses a scan with bundle/resource errors. It compares full
64-bit IDs, not low32 aliases. Its labels describe only observed serialized BNDL
import edges; they do not prove exclusive ownership or authorize a production
retarget. No BNDL is modified.

## Read-only candidate ResourceID pool collision scan

Before reserving a contiguous low32 identity range for a future generic ADDON,
use `research/check_resource_id_pool.py`. It reads only BND2 headers and
resource tables and checks the requested low32 range in every namespace prefix
found in the supplied typed HI/LO graph. It includes all BNDLs under the chosen
root, including installed mods.

Example for an initial conservative 55-ID window beginning at ADDON vehicle ID
`2000000100`:

```powershell
$env:PYTHONPATH = "src"
python .\research\check_resource_id_pool.py `
  --bndl-root "D:\\EA\\Need for Speed(TM) Most Wanted" `
  --resource-graph-report .\supra-resource-graph-report.json `
  --start-id 2000000100 `
  --count 55 `
  --output .\supra-candidate-resource-id-pool-v1.json
```

The 55 slots are a conservative inventory window based on 50 distinct own
GameChangerID values plus five ConvexHull nodes in the current Supra graph.
This is only a collision scan, not an allocation recommendation: the global
incoming-import classifier must first establish which resources should actually
receive new IDs. A clear scan proves only that no exact full ResourceID collision
was found in the BNDLs successfully scanned under that root; it does not prove
that the game's ID allocator accepts the range or that the IDs are semantically
safe to assign.

## Custom-performance writer

The GUI accepts one technical sheet: peak power, peak torque, the RPM for each, redline, curb mass and target top speed. **Analyser / Dry-run** computes a mathematical curve preview and a read-only compatibility report. **2. Générer l'ADDON** runs the schema-driven writer only when both HI and LO are write-ready; otherwise it stops without publishing an ADDON. The low-RPM torque assumption remains explicit and the generated curve is not claimed to be an OEM engine map.

To inspect a donor vehicle before any custom-physics write, use the new read-only command:

```powershell
$hi = "D:\Path\To\Vehicle files\VEH_435169_HI.BNDL"
$lo = "D:\Path\To\Vehicle files\VEH_435169_LO.BNDL"

.\run.ps1 inspect-performance --hi $hi --lo $lo | Tee-Object -FilePath ".\performance-layout.json"
```

The JSON includes the point records, the parent `XY` offset and the nested schema-resolved `Point2D.XY` offset for both tangents, import refs, power-curve fields, every detected gearbox final drive, aero speed fields and individual rigid-body mass offsets. It declares `write_performed: false` (inspection itself is always read-only) and `write_ready: true/false` with explicit blockers. Offsets are calculated separately for each HI and LO file; none are borrowed from a donor-specific constant.

When the pair is write-ready, `convert` consumes those offsets before retargeting the resource IDs, writes the custom physics into the in-memory source copies, then reopens both staged BNDLs and verifies every written field before publishing. The writer does not require the GT-R Egoist fingerprint. Compare the HI/LO reports and review the assumptions recorded under `performance_physics_write` in `conversion-report.json`.

The 0–100 value and seven Rollout ratings are still not predicted. They need a calibrated model against actual NFS13 in-game data; no guessed values are written.

## Requirements

- Windows 10/11
- Python 3.10 or newer (`py -3 --version`)
- Two PC vehicle bundles from the same replacement mod:
  - `VEH_<source>_HI.BNDL`
  - `VEH_<source>_LO.BNDL`

The first profile accepts compressed retail PC BND2 v5 vehicle bundles. PS3/Xbox bundles and uncompressed retail variants are not accepted by the REPLACE → ADDON profile.

## Install on Windows

Open PowerShell in this folder and run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\install.ps1
```

The installer creates a local `.venv`. The PowerShell launchers add the project `src` folder to `PYTHONPATH`, so no package-install step is needed. No third-party Python runtime libraries are required by the converter itself.

To check the install:

```powershell
.\run.ps1 --version
.\run.ps1 --help
```

A small Windows GUI is also included. Start it with:

```powershell
.\run-gui.ps1
```

In the GUI, select the game root folder (the folder containing `VEHICLES` and `UI`) and press **Charger la liste**. Native manufacturer names and IDs are read directly from the installed game. The `Custom` option is for a brand absent from the game; enter its name and the tool assigns a stable private ID.

Leave **Donneur NFS13Fix** empty unless you deliberately want a fallback donor different from the REPLACE source. Empty means the detected source vehicle ID is used automatically.

The GUI no longer asks for display HP / top speed / 0–100 or Rollout ratings. In this build those values are not computed from physics, so separate manual entry could make the front-end disagree with the actual handling data.

The ADDON identity section also offers `Hériter du donneur` (default), `Exotic`, `Sports`, `Muscle`, `Race`, `SUV` and `Everyday`. The class choice is stored as `vehicleClass` in `addon.json`. The performance preview offers RWD/AWD/FWD, 4–8 gears (default 6), and Série/Sport, Super-Sport or Hypercar/Track tyre profiles. The seven numerical fields and these three configuration choices are recorded under `custom_performance` in `addon.json`; transmission, gear count and tyre profile remain preview-only and are not applied by the current game runtime.

The GUI calls the same CLI engine for dry-run, conversion and targeted existing-ADDON updates; it does not contain a separate retargeting or physics writer implementation.

In the GUI, the optional **Générer directement dans le dossier mods de NFS13Fix** checkbox directs the final output to the selected `mods` directory. The default is `<game root>\mods`; use **Parcourir…** beside the mods path if your NFS13Fix setup uses a different folder. The converter writes the ADDON directly to that final destination (no intermediate copy) and creates the `mods` directory if needed.

The checkbox **Mettre à jour un ADDON existant** is unchecked by default. When enabled, the GUI asks for confirmation before replacing the complete destination folder. Replacement is allowed only when the existing folder has an `addon.json`, matching HI/LO BNDL filenames, and the same `vehicleId` as the requested update. New BNDLs are written and read back in a sibling temporary folder before the old folder is moved aside and the new folder is published; the old folder is restored if publication fails. Any extra files placed manually in the ADDON folder are also removed on successful replacement, so keep such files elsewhere.

CLI users can request the same operation with `convert ... --overwrite`. Without that flag, an existing destination remains protected.

## Reopen and update the performance of an existing ADDON

To change a vehicle you have already generated, press **Ouvrir un ADDON déjà généré…** and choose its package folder (the folder containing `addon.json` and the matching HI/LO BNDLs). The GUI restores its vehicle ID and model metadata, then reads the technical sheet from `addon.json` if the stored HI/LO SHA-256 fingerprints match. Older ADDONs or packages whose BNDLs were changed externally are inspected in read-only mode to reconstruct the current physical values. The transmission, gear count and tyre profile are restored from `custom_performance` (or the legacy report preview). Edit the values and press **3. Mettre à jour les stats**.

The targeted update does not repeat REPLACE → ADDON identity retargeting and does not replace the complete folder. It stages the new HI/LO pair, rebuilds `custom_performance` with the current numerical values, transmission, gear count, tyre profile and new BNDL fingerprints, and writes an updated `addon.json`. It reopens and verifies the files before publishing HI, LO, manifest and report as one rollback-protected update; assets and unrelated user files are preserved. Older ADDON folders without `custom_performance` can be opened through the physical-inspector fallback.

CLI equivalent:

```powershell
.\run.ps1 update-addon `
    --addon-dir "D:\Path\To\ADDON_SKYLINE_2027" `
    --power-hp 405 `
    --peak-torque-nm 475 `
    --peak-torque-rpm 4000 `
    --peak-power-rpm 6400 `
    --redline-rpm 7000 `
    --mass-kg 1740 `
    --top-speed-kmh 270
```

The previous technical sheets are retained under `performance_update_history` in the conversion report.

## Example: inspect a replacement vehicle

```powershell
$hi = "D:\Path\To\Vehicle files\VEH_435169_HI.BNDL"
$lo = "D:\Path\To\Vehicle files\VEH_435169_LO.BNDL"

.\run.ps1 inspect-bundle $hi
.\run.ps1 inspect-bundle $lo
```

## Example: dry-run a conversion

Choose a new vehicle ID that is not already used by the game or another ADDON. The source ID can usually be detected from the `VehicleComponent` GameChangerID; pass it explicitly if a replacement mod changed that identity.

```powershell
$hi = "D:\Path\To\Vehicle files\VEH_435169_HI.BNDL"
$lo = "D:\Path\To\Vehicle files\VEH_435169_LO.BNDL"

.\run.ps1 plan `
    --hi $hi `
    --lo $lo `
    --vehicle-id 2000000100
```

The command writes nothing. Inspect the JSON report and confirm that the detected source ID, HI/LO resource counts, identity roots and retarget map make sense.

## Example: generate an ADDON folder

For a Nissan ADDON, the native manufacturer ID is `126418`; the GUI resolves this from the installed game rather than asking you to type it:

```powershell
$hi = "D:\Path\To\Vehicle files\VEH_435169_HI.BNDL"
$lo = "D:\Path\To\Vehicle files\VEH_435169_LO.BNDL"
$out = "D:\Path\To\Output\ADDON_SKYLINE_2027"

.\run.ps1 convert `
    --hi $hi `
    --lo $lo `
    --vehicle-id 2000000100 `
    --manufacturer-id 126418 `
    --model "Skyline 2027" `
    --description "Converted replacement vehicle" `
    --year 2027 `
    --output $out
```

For CLI use with a custom manufacturer, provide both a custom `--manufacturer-id` and `--manufacturer-name "My Manufacturer"`. In the GUI, choose `Custom`; the tool generates a stable private ID from the brand name. For a native manufacturer ID, omit `--manufacturer-name`.

You may also provide `--donor-vehicle-id` when the NFS13Fix fallback should refer to a different existing vehicle. It defaults to the detected source/replaced vehicle ID. This is not a performance or physics input.

The converter deliberately does not write manual HP / top-speed / 0–100 / Rollout metadata. The seven technical fields are accepted by `plan` for inspection/preview and by `convert` for the dynamic writer. If the HI/LO inspector cannot validate the required fields, conversion fails closed. See `research/PERFORMANCE_PIPELINE.md` for the exact generated fields and current limitations.

By default the tool refuses to overwrite an existing output folder. For a previously generated ADDON with the same `vehicleId`, pass `--overwrite` to replace the complete folder after BNDL validation. On success it creates:

```text
ADDON_SKYLINE_2027/
  VEH_2000000100_HI.BNDL
  VEH_2000000100_LO.BNDL
  addon.json
  conversion-report.json
```

When automatic installation is enabled in the GUI, the complete output folder is already generated inside the selected `mods` directory. Otherwise, copy that complete output folder into the game's `mods` directory manually. Restart the game with an NFS13Fix build supporting the dynamic `addon.json` registry.

## The currently validated identity profile

The profile is based on the earlier V4 GT-R Egoist retarget (`435169` → `2000000002`) and the accompanying dry-run/write reports. The current identity mapping recognises:

- `VehicleComponent` root (schema `0x2AA1`)
- `RaceCarPhysicalDefinition` root (schema `0x279D`)
- `HandlingBehaviour` sibling resource (schema `0x2834`; runtime key is the vehicle GameChangerID + 23)
- `VehicleGraphicsSpec` resource (type `0x106`)
- Five physical-definition children in the `0x01000000` namespace at source ID +4 through +8

For these resources, the converter preserves the upper 32-bit resource namespace and shifts the validated low-word identity to the new vehicle ID. It rewrites imports that refer to these resources. It then uses GenesysType schemas to update inline `CgsCore.UniqueId` fields in the reachable object graph.

The `conversion-report.json` also contains `gcid_resource_linkage_audit`. It distinguishes fields updated on resources that were included in the ResourceID map from fields updated on resources whose ResourceID stayed unchanged, and flags the subset whose old GameChangerID matched that resource's low32 key. These are diagnostics, not automatic failures: a GameChangerID can be a semantic vehicle identity while a ResourceID remains a stable content key. Review the field/schema evidence before extending this behavior to a new vehicle profile.

The exact five-child and +23 rules are a *profile*, not universal Chameleon rules. If a replacement vehicle does not match them, the converter stops rather than guessing. The next development step is to expand the profile using additional known-good vehicles from the decompiled library.

## Research references

The BND2 reader was implemented independently from the public format descriptions and the observed PC files. Useful public research references include:

- [BNDLExplorer](https://github.com/FrankHUN88453/BNDLExplorer) — public BND2/Genesys format research and an independent bundle inspector.
- [fudge-chameleon-tools](https://github.com/fudgepop01/fudge-chameleon-tools) — published Genesys schema extraction reports, including the GT-R Egoist `HandlingBehaviour` graph.
- [Our decompiled PC GT-R Egoist library](https://github.com/treizederfer-web/useful-decomp-files-mw2012/tree/main/pc/decompiled_gtr_egoist) — HI/LO decompiled `.dat` resources and ID indexes.
- [Our validated V4 retarget report](https://github.com/treizederfer-web/dumps-and-other-files/blob/main/retarget_v4_write.json) — previous GT-R ID retarget and GameChangerID update evidence.

No third-party source code or game assets are bundled in this repository. Supply your own BNDLs from your own mod/game installation.

## Safety and validation

1. Keep the original REPLACE bundles untouched.
2. Run `plan` before `convert`.
3. Use a new vehicle ID.
4. Review `conversion-report.json` before installing.
5. Keep backups of any existing ADDON folder.
6. Validate the generated ADDON in Solo Free Roam before treating it as supported.

A successful BNDL read-back is a file-integrity check, not proof of in-game compatibility. This prototype has not yet been validated against every third-party REPLACE mod.


## Long-term product specification

The canonical NFS13 vehicle-platform goal and five-phase roadmap are maintained in [MASTER_SPEC_NFS13_ADDON_PLATFORM.md](https://github.com/treizederfer-web/dumps-and-other-files/blob/main/contexte/MASTER_SPEC_NFS13_ADDON_PLATFORM.md).

**Current priority: Phase 1 — fully donorless ADDON packages.** The Maker's REPLACE source vehicle is an input to conversion, not a native donor dependency at runtime. FROM SCRATCH has no source vehicle. Forza FM2/FM4 Blender Headless auto-port, Garage/ProStreet tuning, career/survival and optional DX11 polish are later phases gated behind Phase 1 validation.


### Phase 1 graph research — GT-R v3

The ResourceGraph v3 workflow and the next required full-install global import scan are documented in [GTR_435169_RESOURCE_GRAPH_V3_2026-12-28.md](https://github.com/treizederfer-web/dumps-and-other-files/blob/main/contexte/GTR_435169_RESOURCE_GRAPH_V3_2026-12-28.md). The global scanner now accepts exact HI/LO graph ResourceIDs through `--resource-graph-report`. This is read-only tooling; no retargeting or BNDL writes are performed by the scan.

The latest GT-R audit has now classified all 241 HI/LO nodes and isolated 71 Renderable/Model/physics asset-type candidates. Read-only hashing of the archived GT-R HI/LO pair against one archived Skyline package found 18 divergent payloads among 30 shared candidate ResourceIDs, with 13 also having different outgoing import tables. The evidence and limits are documented in [the 71-node ownership/payload report](research/GTR_435169_VEHICLE_ASSET_NODE_OWNERSHIP_AND_PAYLOAD_AUDIT_2026-12-31.md), [the generic package contract](research/GENERIC_PACKAGE_CONTRACT_DESIGN.md), and the [published comparison JSON](https://github.com/treizederfer-web/dumps-and-other-files/blob/main/gtr-435169-archived-graph-asset-payload-comparison-v1.json). This supports package-private IDs for altered vehicle assets; it does not prove ResourceManager precedence or a fully donorless runtime.

