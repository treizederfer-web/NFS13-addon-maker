# Changelog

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
