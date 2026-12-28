# Single-source performance and physics pipeline

## Required user-facing behavior

A mod author must not enter one set of numbers for the garage / vehicle-list display and a second set for the serialized handling resources. Both must be generated from one canonical vehicle specification and agree by construction.

The current technical-sheet preview accepts: peak power, peak torque, peak torque RPM, peak power RPM, redline RPM, curb mass, and target top speed. A constrained three-knot Hermite curve preview is solved to honour the torque peak and the requested power point. The low-RPM knot currently uses a documented provisional 70% torque assumption. This is a calculation preview, not yet the game's final interpolation.

## Creation modes

The future GUI has two source modes: **REPLACE → ADDON** (third-party HI/LO pair) and **FROM SCRATCH** (a native game HI/LO pair selected as donor). These modes must share source validation, identity retargeting, physics profile matching, staged writes, read-back and report generation. FROM SCRATCH is donor-based cloning, not zero-resource synthesis.

Physics availability is determined by the verified donor fingerprint, not simply by the selected GUI mode. The V4.0.3 writer remains a restricted GT-R Egoist / U9X calibration profile; it is not a universal technical-specification writer. A native donor without a matching registered profile remains inspect-only for custom physics. The full UI/backend design is in [CREATION_MODES_DESIGN.md](CREATION_MODES_DESIGN.md). This architecture is documented but not yet implemented in v0.2.0a5.

## Pipeline

1. **Technical specification (single input).** Accept published or measured source facts: peak power and its RPM, peak torque and its RPM or plateau, redline, mass, drivetrain, gear count (and known ratios when available), tyre dimensions, and aerodynamic facts when available. Each value carries a source / confidence marker; unknown values are estimated explicitly rather than silently treated as facts.
2. **Derived powertrain.** Build a torque curve from the supplied torque and power constraints, derive its knots and Hermite tangents, calculate gearbox / final-drive and shift thresholds using a documented gearbox model, and preserve the power / torque relationship.
3. **Derived chassis and aero.** Apply total mass and a documented mass distribution model. Keep drag, speed cap, front/rear load distribution and downforce separate. Do not write an aero field until its semantics and units have been established for the active schema.
4. **Serialize physics.** Write only schema-resolved fields in the handling and physical-definition object graph. Do not use hard-coded offsets from one donor vehicle as universal offsets.
5. **Read back the final resources.** Re-open the generated BNDLs, decode the physical graph again, and calculate the final effective power / torque envelope, gear speeds, acceleration model and handling attributes from the values actually written.
6. **Generate presentation data from the read-back model.** Derive display HP, top speed, 0–100, and NFS13Fix Rollout ratings from that same final model. Never accept independent user overrides for those presentation fields in the normal workflow.
7. **Report assumptions and validation.** Include inputs, assumptions, derived values, read-back values, and any in-game calibration residuals in the conversion report.

## Current implementation boundary (v0.2.0a5)

- The standard converter retargets the verified PC REPLACE identity graph and packages `addon.json`; it preserves the source handling and physical-definition data.
- The single-source specification model and three-knot Hermite calculator are implemented for preview. They do not serialize changes in the generic converter or write display stats.
- `inspect-performance` is a read-only probe for both HI and LO. It reports power-curve scalars, torque-point bytes, tangent blocks, candidate float-pair positions, gearbox final drive, aero speed fields and rigid-body masses.
- A separate V4.0.3 writer has been validated for a strict GT-R Egoist / U9X donor profile. It is fingerprinted to that donor's curve, gearbox and mass data and is not a generic writer for vehicles such as the S2000 AP2.
- `convert` therefore still refuses a custom-performance sheet until the donor-specific layout and physics model have been integrated and validated. A regular identity-retarget conversion without a custom-performance sheet remains available.
- Manual display-stat injection was removed from the manifest builder. It cannot accept standalone `displayStats`, so there is no second manual source of performance numbers.
- The 0–100 acceleration and seven Rollout ratings remain ungenerated until a physics model can be compared with repeatable in-game measurements.

## GT-R research anchors (not universal layouts)

The GT-R Egoist dataset provides useful parser fixtures: the HandlingBehaviour root has an Engine reference, the Power_curve object has a TorqueCurve pointer, and the torque point records use a Point2DWithTangents shape. Its physical definition also has a main-body mass field. Those findings are specific to the inspected GT-R resources until the converter resolves every active field through schemas and confirms it across multiple replacement cars.

The AeroBehaviour scalar at `+0x60` is a design-top-speed value, not downforce. Do not expose it as a downforce control.
