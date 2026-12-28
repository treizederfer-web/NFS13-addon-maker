# GT-R Egoist — preliminary physics schema notes

This note combines the decoded GT-R Egoist resource report with the extracted Genesys schemas. It is an analysis aid for future physics editing; it is **not** yet a complete unit-validated physics specification.

## HandlingBehaviour root

The `Genesys.Gen.HandlingBehaviour` object is the root of the car's handling graph. The extracted schema identifies pointers at these object offsets:

| Offset | Referenced object |
|---:|---|
| `0x10` | AerodynamicBehaviour |
| `0x14` | AligningTorque |
| `0x18` | BodyMovementBehaviour |
| `0x1C` | BrakeBehaviour |
| `0x20` | DonutAbility |
| `0x24` | DriftBehaviour |
| `0x28` | Engine |
| `0x2C` | HandbrakeAbility |
| `0x30` | HardDrivingBehaviour |
| `0x34` | SteeringBehaviour |
| `0x38` | SteeringWheelPhysics |
| `0x3C` | Suspension |
| `0x40` | Tyres |

The `GameChangerID` for this object is at `+0x0C` (schema-declared scalar). The runtime addon key used by NFS13Fix is the vehicle ID +23.

## Engine and torque curve

The `Engine` schema includes a `Power_curve` reference. The decoded GT-R resource places:

- Engine object within HandlingBehaviour at `+0x28`.
- `TorqueCurve` pointer in the Power_curve object at `+0x4C`.
- Torque curve point count at `+0x50`.
- Curve points use a `Point2DWithTangents` representation, suitable for Hermite interpolation once the independent variable, dependent variable and tangent units are fully validated.

The decoded stock GT-R torque samples were:

| RPM | Torque |
|---:|---:|
| 1,000 | 350 Nm |
| 3,200 | 612 Nm |
| 7,000 | 550 Nm |

These are useful as a parser fixture, not as a substitute for the torque curve of another engine. A future spec-to-physics function must derive a curve from the supplied torque/power data and preserve physically consistent endpoints/tangents.

## Gearbox

The decoded stock gearbox lists six forward ratios:

`4.06, 2.30, 1.60, 1.25, 1.00, 0.80`

The reported final drive is `3.70`. The resource also contains an upgrade gearbox block. Shift thresholds and the exact semantics of every related field still require cross-vehicle comparison before automation.

## Aerodynamics

The decoded report contains several AeroBehaviour scalars, including a design-top-speed value at `+0x60`. Reverse-engineering and previous runtime checks have confirmed that this field is a design top-speed scalar, **not downforce**. Addon Maker must not expose it as a downforce coefficient.

For the future WTAC/downforce feature, identify the actual native aerodynamic force fields (and their speed dependence and units) before editing. Drag, speed cap, front/rear load distribution and downforce must remain separate concepts.

## Physical definition and mass

The previous GT-R V4 mass-retarget report identified this physical-definition layout for that tested bundle:

- Physical definition data offset: 48 bytes.
- Rigid-body array offset: 144 bytes.
- Five rigid bodies; main body index 0.
- Main-body mass scalar offset: 312 bytes.
- Original masses: `[1632, 26, 26, 28, 28]` kg (total 1,740 kg).
- Example target total: 2,480 kg, achieved by changing the main body to 2,372 kg while keeping the four secondary masses unchanged.

These offsets are specific evidence from the GT-R test asset. Do not apply them blindly to another replacement vehicle. The future converter should parse the physical-definition schema/array rather than hardcode one donor's byte offsets, and should reconcile the mass total and distribution against the user's specification.

## Automation roadmap

For each new REPLACE source, the Addon Maker should eventually:

1. Resolve the physical and handling object graph from the root resources.
2. Decode engine torque/power curve points and Hermite tangents.
3. Generate a target torque curve from peak power, peak torque and RPM/redline data.
4. Calculate final drive / gear ratios and shift thresholds using validated drivetrain models.
5. Update physical body masses and centre-of-mass / distribution fields with schema-aware writes.
6. Update aero parameters only after their field meanings and units are known.
7. Verify all modified resources by read-back and compare calculated outputs against in-game measurements.

The current `0.1.0` Addon Maker intentionally performs none of these physics modifications. Its current job is identity retargeting and ADDON packaging only.
