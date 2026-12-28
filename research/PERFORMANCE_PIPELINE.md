# Single-source performance and physics pipeline

## Required user-facing behavior

A mod author must not enter one set of numbers for the garage / vehicle-list display and a second set for the serialized handling resources. Both must be generated from one canonical vehicle specification and agree by construction.

The current technical-sheet preview accepts: peak power, peak torque, peak torque RPM, peak power RPM, redline RPM, curb mass, and target top speed. A constrained three-knot Hermite curve preview is solved to honour the torque peak and the requested power point. The low-RPM knot currently uses a documented provisional 70% torque assumption. This is a calculation preview, not yet the game's final interpolation.

## Creation modes

The target GUI has two source modes: **REPLACE → ADDON** (third-party HI/LO pair) and **FROM SCRATCH** (a native game HI/LO pair selected as donor). Both must share source validation, identity retargeting, physical inspection, staged writes, read-back and report generation. FROM SCRATCH is donor-based cloning, not zero-resource synthesis.

The custom-physics writer is no longer gated by a donor fingerprint. It is gated by the *actual Genesys layout* found in both supplied BNDLs: each required scalar, torque curve, nested inline tangent XY, gearbox final-drive field, aerodynamic speed field and rigid-body mass must be unambiguously resolved and pass bounds/overlap checks. HI and LO use their own detected offsets. An unknown or ambiguous layout remains inspection-only and is refused.

The writer API is mode-independent. The current v0.2.0a7 GUI implements REPLACE → ADDON and a targeted reopen/update path for already generated ADDONs. Native vehicle discovery, source-pair selection and the FROM SCRATCH executor remain future work. The two-mode design is documented in [CREATION_MODES_DESIGN.md](CREATION_MODES_DESIGN.md).

## Pipeline

1. **Technical specification (single input).** Accept published or measured source facts: peak power and its RPM, peak torque and its RPM or plateau, redline, mass, drivetrain, gear count (and known ratios when available), tyre dimensions, and aerodynamic facts when available. Each value carries a source / confidence marker; unknown values are estimated explicitly rather than silently treated as facts.
2. **Derived powertrain.** Build a torque curve from the supplied torque and power constraints, derive its knots and Hermite tangents, calculate gearbox / final-drive and shift thresholds using a documented gearbox model, and preserve the power / torque relationship.
3. **Derived chassis and aero.** Apply total mass and a documented mass distribution model. Keep drag, speed cap, front/rear load distribution and downforce separate. Do not write an aero field until its semantics and units have been established for the active schema.
4. **Serialize physics.** Write only schema-resolved fields in the handling and physical-definition object graph. Do not use hard-coded offsets from one donor vehicle as universal offsets.
5. **Read back the final resources.** Re-open the generated BNDLs, decode the physical graph again, and calculate the final effective power / torque envelope, gear speeds, acceleration model and handling attributes from the values actually written.
6. **Generate presentation data from the read-back model.** Derive display HP, top speed, 0–100, and NFS13Fix Rollout ratings from that same final model. Never accept independent user overrides for those presentation fields in the normal workflow.
7. **Report assumptions and validation.** Include inputs, assumptions, derived values, read-back values, and any in-game calibration residuals in the conversion report.

## Current implementation boundary (v0.2.0a7)

- The technical sheet accepts peak power, peak torque and its RPM, peak-power RPM, redline, curb mass and target speed. The curve model builds three Hermite knots; the initial low-RPM torque is assumed to be 70% of peak torque.
- `inspect-performance` remains read-only and discovers only the physical writer roots. It no longer calls the V4 identity-profile validator and therefore does not require the exact five `sourceID+4..+8` physical child imports. It resolves the true nested `Point2D.XY` schema member inside `TangentIn` and `TangentOut`, separately for HI and LO, plus power-curve scalars, aero speed fields, gearbox final drives and rigid-body mass offsets.
- The inspector declares `write_ready` only when both variants have a complete, supported, non-overlapping field layout. It reports blockers for missing/ambiguous tangent schemas, insufficient curve points, invalid mass/speed/final-drive values, field overlaps and HI/LO count mismatch.
- `convert` inspects the original source pair before retargeting IDs, then uses those per-file offsets to write the custom physics into the in-memory resource copies. The generated torque-point count is preserved; the new curve is sampled at the donor's existing points.
- The writer proportionally scales all donor rigid-body masses to the requested total, scales DesignTopSpeed and BoostTopSpeed by the requested/donor DesignTopSpeed ratio, and scales each discovered Gearbox.Differential inversely by that ratio. These are explicit, donor-preserving approximations. They do not constitute a complete engine/drivetrain/aero simulation.
- The output is reopened and re-inspected. Read-back verifies all five Power_curve scalar values, every torque XY and tangent pair, each rigid-body mass and total, both aero speed values and every gearbox final drive. Publication is refused if the checks fail.
- No donor ID, resource hash, GT-R-specific offset or rigid-body count is embedded in the writer. Eligibility comes from schema resolution in the actual HI/LO pair, not from a per-car physics profile.
- This does not make the entire converter universal by itself: the existing identity-retargeter still validates its current VehicleComponent / RaceCarPhysicalDefinition / HandlingBehaviour / VehicleGraphicsSpec resource graph and child-resource relationships. A vehicle pair that fails identity retargeting is still rejected.
- The GUI supports opening an existing Addon Maker folder and preloading its last recorded technical sheet. `update-addon` rewrites only HI/LO and `conversion-report.json`, without running identity retarget again; `addon.json` and other assets/files remain unchanged. The update is staged and verified, with rollback on publication failure.
- The GUI's new-vehicle source path is REPLACE → ADDON. The writer API is mode-independent, but native-donor enumeration and FROM SCRATCH execution are not yet implemented.
- Important distinction: physical inspection is now independent of the V4 identity child-resource pattern, but `convert` still uses the currently validated V4 identity retarget graph. A non-V4 vehicle can now be inspectable while still being non-convertible by the present identity profile.
- Transmission type, gear count, gear/shift thresholds, tyre grip, downforce, 0–100 and Rollout are not changed by the seven-field writer. Manual display-stat injection remains removed; these derived presentation values require a later calibrated model and repeatable in-game measurements.

## GT-R research anchors (not universal layouts)

The GT-R Egoist dataset provides useful parser fixtures: the HandlingBehaviour root has an Engine reference, the Power_curve object has a TorqueCurve pointer, and the torque point records use a Point2DWithTangents shape. Its physical definition also has a main-body mass field. Those findings are specific to the inspected GT-R resources until the converter resolves every active field through schemas and confirms it across multiple replacement cars.

The AeroBehaviour scalar at `+0x60` is a design-top-speed value, not downforce. Do not expose it as a downforce control.


## ADDON manifest persistence and read-only reopen (2026-12-28)

The GUI now persists a complete `custom_performance` block in `addon.json` when generating a new ADDON and when updating an existing ADDON. It contains the seven numerical technical-sheet values (`power_hp`, `peak_torque_nm`, `peak_torque_rpm`, `peak_power_rpm`, `redline_rpm`, `mass_kg`, `top_speed_kmh`), together with `transmission`, `gear_count`, `tire_profile` and `metadata_version`. If no custom numerical sheet was supplied during initial generation, those seven values are stored as JSON null while the selected configuration is retained.

The manifest also records SHA-256 fingerprints of the generated HI and LO BNDLs. On **Ouvrir un ADDON déjà généré…**:
1. If all seven values are present and both current BNDL fingerprints match, the GUI restores the technical sheet directly from `addon.json`.
2. If `custom_performance` is missing/incomplete, fingerprints are missing, or either BNDL has been changed externally, the program opens both current BNDLs and runs `inspect_performance_layout()` read-only. It derives the technical sheet from the current HI values, while resolving the paired HI/LO layout.
3. For older packages only, if physical inspection itself fails, the previous conversion report remains a final compatibility fallback. The GUI reports where the values came from and any fallback error.

The physical readback derives maximum HP and its RPM from the serialized torque curve (the inspector's Hermite tangent representation when available), uses the schema-resolved peak-torque / peak-torque RPM / redline scalars, sums rigid-body masses, and converts `AerodynamicBehaviour.DesignTopSpeed` from mph to km/h. In this currently supported physical layout the curve's X axis and RPM scalars are already RPM, torque is Nm and mass is kg; no unsupported rad/s, m/s or W/kW conversion is assumed. The boost top speed is deliberately not substituted for design top speed.

A schema correction was also made in `inspect_performance_layout()`: `Point2D.XY` may be represented as an inline array of two float32 elements with a separate count property (element size 4, count 2), rather than a single 8-byte inline field. The reader now resolves the declared count field from the GenesysType schema, requires exactly two elements and checks schema/chunk bounds before reading. This preserves strict validation and restores read-only curve extraction for that schema form.

The `update-addon` transaction now stages and validates HI, LO, the updated `addon.json` and `conversion-report.json`, then publishes all four with rollback. It updates the saved numerical values, preview-only configuration choices and HI/LO hashes together. Vehicle identity fields, assets and unrelated user files remain intact; it does not run identity retargeting a second time.

Validation: GitHub Actions run #98, commit `c972b5fc043f2ddb12c9abf5df638fbdf2972ef2`, compiled the package and passed 87 unit tests. These are synthetic/unit tests; no user-local GUI session or actual ADDON BNDL reopen has yet been confirmed.
