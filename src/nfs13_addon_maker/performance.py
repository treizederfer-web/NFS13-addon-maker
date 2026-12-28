"""Single-source technical-spec model and read-only MW2012 physics inspection.

The calculator can preview a three-knot Hermite torque curve. The BNDL probe
reports the exact donor layout without writing it. Physics serialization is
intentionally gated until inline Point2DWithTangents storage is fully verified
against the retail resource bytes and in-game measurements.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import struct
from typing import Any

from .bndl import Bundle, BundleError, Resource
from .genesys import TYPE_OBJECT, TypeDatabase, object_schema

SCHEMA_HANDLING = 0x2834
SCHEMA_ENGINE = 0x27D6
SCHEMA_POWER_CURVE = 0x32A7
SCHEMA_TORQUE_POINT = 0x18826D
SCHEMA_GEARBOX = 0x2822
SCHEMA_AERO = 0x2716
SCHEMA_RACE_PHYSICAL = 0x279D

HASH_REDLINE_RPM = 0x1CDDE238
HASH_PEAK_TORQUE_RPM = 0xF71BE7C6
HASH_START_TORQUE = 0x8C227E4D
HASH_REDLINE_TORQUE = 0x91C58956
HASH_PEAK_TORQUE = 0x12AD185D
HASH_TORQUE_CURVE = 0xFD4709E4
HASH_TORQUE_CURVE_COUNT = 0x2967902A
HASH_AERO_BOOST_SPEED = 0x4AADB133
HASH_AERO_DESIGN_SPEED = 0xF1538C51
HASH_GEARBOX_DIFFERENTIAL = 0xAD14F0FF
HASH_PHYSICAL_DEFINITION = 0xF373FF3E
HASH_RIGID_BODIES = 0x535A06B7
HASH_RIGID_BODIES_COUNT = 0x52C5349C
HASH_MAIN_RIGID_BODY_INDEX = 0x64BE2AEF
HASH_RIGID_BODY_MASS = 0x4D617373
HASH_POINT_XY = 0x44F09125
HASH_POINT_TANGENT_IN = 0x3E827829
HASH_POINT_TANGENT_OUT = 0xDB35BFA5

HP_RPM_PER_NM = 7127.0

VEHICLE_CLASS_VALUES = ("inherit", "Exotic", "Sports", "Muscle", "Race", "SUV", "Everyday")
TRANSMISSION_VALUES = ("RWD", "AWD", "FWD")
TIRE_PROFILE_VALUES = ("series_sport", "super_sport", "hypercar_track")


@dataclass(frozen=True, slots=True)
class VehicleConfigurationSpec:
    """Identity and chassis-configuration choices; metadata/preview only for now."""

    vehicle_class: str = "inherit"
    transmission: str = "RWD"
    gear_count: int = 6
    tire_profile: str = "series_sport"

    def validate(self) -> None:
        if self.vehicle_class not in VEHICLE_CLASS_VALUES:
            raise ValueError(f"vehicle_class must be one of: {', '.join(VEHICLE_CLASS_VALUES)}")
        if self.transmission not in TRANSMISSION_VALUES:
            raise ValueError(f"transmission must be one of: {', '.join(TRANSMISSION_VALUES)}")
        if isinstance(self.gear_count, bool) or not isinstance(self.gear_count, int) or not 4 <= self.gear_count <= 8:
            raise ValueError("gear_count must be an integer between 4 and 8")
        if self.tire_profile not in TIRE_PROFILE_VALUES:
            raise ValueError(f"tire_profile must be one of: {', '.join(TIRE_PROFILE_VALUES)}")

    def to_preview_profile(self) -> dict[str, Any]:
        self.validate()
        return {
            "transmission": self.transmission,
            "gearCount": self.gear_count,
            "tireProfile": self.tire_profile,
            "application": "preview_only",
            "bndlApplied": False,
        }

    def to_preview_dict(self) -> dict[str, Any]:
        self.validate()
        return {
            "vehicleClass": self.vehicle_class,
            "categoryInheritsDonor": self.vehicle_class == "inherit",
            **self.to_preview_profile(),
            "status": "PREVIEW_ONLY_NOT_WRITTEN_TO_BNDL",
        }


@dataclass(frozen=True, slots=True)
class VehiclePerformanceSpec:
    power_hp: float
    peak_torque_nm: float
    peak_torque_rpm: int
    peak_power_rpm: int
    redline_rpm: int
    mass_kg: float
    top_speed_kmh: float

    @classmethod
    def from_mapping(cls, value: dict[str, Any]) -> "VehiclePerformanceSpec":
        required = {
            "power_hp", "peak_torque_nm", "peak_torque_rpm", "peak_power_rpm",
            "redline_rpm", "mass_kg", "top_speed_kmh",
        }
        missing = sorted(required - value.keys())
        extra = sorted(value.keys() - required)
        if missing or extra:
            bits = []
            if missing:
                bits.append("missing: " + ", ".join(missing))
            if extra:
                bits.append("unknown: " + ", ".join(extra))
            raise ValueError("invalid performance specification (" + "; ".join(bits) + ")")
        spec = cls(
            power_hp=float(value["power_hp"]),
            peak_torque_nm=float(value["peak_torque_nm"]),
            peak_torque_rpm=int(value["peak_torque_rpm"]),
            peak_power_rpm=int(value["peak_power_rpm"]),
            redline_rpm=int(value["redline_rpm"]),
            mass_kg=float(value["mass_kg"]),
            top_speed_kmh=float(value["top_speed_kmh"]),
        )
        spec.validate()
        return spec

    def validate(self) -> None:
        finite = (self.power_hp, self.peak_torque_nm, self.mass_kg, self.top_speed_kmh)
        if not all(math.isfinite(x) for x in finite):
            raise ValueError("all performance values must be finite numbers")
        if not 50 <= self.power_hp <= 2500:
            raise ValueError("power_hp must be between 50 and 2500")
        if not 80 <= self.peak_torque_nm <= 4000:
            raise ValueError("peak_torque_nm must be between 80 and 4000")
        if not 800 <= self.peak_torque_rpm <= 12000:
            raise ValueError("peak_torque_rpm must be between 800 and 12000")
        if not self.peak_torque_rpm < self.peak_power_rpm < self.redline_rpm:
            raise ValueError("RPM order must be: peak torque < peak power < redline")
        if self.redline_rpm > 15000:
            raise ValueError("redline_rpm must not exceed 15000")
        if not 500 <= self.mass_kg <= 5000:
            raise ValueError("mass_kg must be between 500 and 5000")
        if not 80 <= self.top_speed_kmh <= 600:
            raise ValueError("top_speed_kmh must be between 80 and 600")
        torque_at_power = self.power_hp * HP_RPM_PER_NM / self.peak_power_rpm
        if torque_at_power >= self.peak_torque_nm:
            raise ValueError(
                "power and torque are inconsistent: at peak_power_rpm, requested power requires "
                f"{torque_at_power:.1f} Nm, not less than peak torque {self.peak_torque_nm:.1f} Nm"
            )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class TorqueKnot:
    rpm: float
    torque_nm: float
    tangent_in: tuple[float, float]
    tangent_out: tuple[float, float]


def _solve_2x2(a: float, b: float, c: float, d: float, e: float, f: float) -> tuple[float, float]:
    det = a * d - b * c
    if abs(det) < 1e-12:
        raise ValueError("cannot fit the requested power point to a 3-knot Hermite torque curve")
    return ((e * d - b * f) / det, (a * f - e * c) / det)


def build_torque_knots(spec: VehiclePerformanceSpec) -> tuple[TorqueKnot, TorqueKnot, TorqueKnot]:
    """Fit a preview curve to a single technical specification.

    This is a mathematical preview, not yet the byte-accurate BNDL writer. The
    low-RPM torque point is a clearly declared modelling assumption.
    """
    spec.validate()
    x0 = max(650, min(1000, int(spec.peak_torque_rpm * 0.55)))
    x1 = float(spec.peak_torque_rpm)
    x2 = float(spec.redline_rpm)
    xp = float(spec.peak_power_rpm)
    y0 = spec.peak_torque_nm * 0.70
    y1 = spec.peak_torque_nm
    yp = spec.power_hp * HP_RPM_PER_NM / xp

    h = x2 - x1
    t = (xp - x1) / h
    if not 0.0 < t < 1.0:
        raise ValueError("peak_power_rpm must fall between peak torque RPM and redline")
    h00 = 2 * t**3 - 3 * t**2 + 1
    h01 = -2 * t**3 + 3 * t**2
    h11 = t**3 - t**2
    dh00 = 6 * t**2 - 6 * t
    dh01 = -dh00
    dh11 = 3 * t**2 - 2 * t
    y2, m2 = _solve_2x2(
        h01, h11 * h,
        dh01 / h, dh11,
        yp - h00 * y1,
        -yp / xp - (dh00 / h) * y1,
    )
    if not 0.05 * y1 <= y2 < yp:
        raise ValueError(
            f"requested power/rpm/redline would require an implausible redline torque ({y2:.1f} Nm); "
            "adjust the technical specifications"
        )
    if m2 >= 0:
        raise ValueError("calculated post-peak torque slope is not negative; check the input figures")

    h0 = x1 - x0
    secant0 = (y1 - y0) / h0
    m0 = 1.5 * secant0
    d0 = h0 / 3.0
    d1 = h / 3.0
    return (
        TorqueKnot(float(x0), y0, (d0, m0 * d0), (d0, m0 * d0)),
        TorqueKnot(x1, y1, (d0, 0.0), (d1, 0.0)),
        TorqueKnot(x2, y2, (d1, m2 * d1), (d1, m2 * d1)),
    )


def _hermite(x: float, x0: float, y0: float, m0: float, x1: float, y1: float, m1: float) -> float:
    h = x1 - x0
    t = (x - x0) / h
    h00 = 2*t**3 - 3*t**2 + 1
    h10 = t**3 - 2*t**2 + t
    h01 = -2*t**3 + 3*t**2
    h11 = t**3 - t**2
    return h00*y0 + h10*h*m0 + h01*y1 + h11*h*m1


def _sample_curve(knots: tuple[TorqueKnot, ...], samples_per_segment: int = 500) -> dict[str, float]:
    best_hp = -1.0
    best_torque = 0.0
    best_rpm = 0.0
    for left, right in zip(knots, knots[1:]):
        m0 = left.tangent_out[1] / left.tangent_out[0]
        m1 = right.tangent_in[1] / right.tangent_in[0]
        for i in range(samples_per_segment + 1):
            rpm = left.rpm + (right.rpm - left.rpm) * i / samples_per_segment
            tq = _hermite(rpm, left.rpm, left.torque_nm, m0, right.rpm, right.torque_nm, m1)
            if tq < 0:
                continue
            hp = tq * rpm / HP_RPM_PER_NM
            if hp > best_hp:
                best_hp, best_torque, best_rpm = hp, tq, rpm
    return {"peak_power_hp": best_hp, "peak_power_rpm": best_rpm, "peak_torque_nm": best_torque}


def preview_custom_performance(spec: VehiclePerformanceSpec) -> dict[str, Any]:
    knots = build_torque_knots(spec)
    sampled = _sample_curve(knots)
    return {
        "specification": spec.to_dict(),
        "generated_torque_curve_preview": sampled,
        "knots_preview": [
            {"rpm": k.rpm, "torque_nm": k.torque_nm,
             "tangent_in_preview": list(k.tangent_in), "tangent_out_preview": list(k.tangent_out)}
            for k in knots
        ],
        "display_stats_candidate": {
            "powerHp": int(round(sampled["peak_power_hp"])),
            "topSpeedKmh": int(round(spec.top_speed_kmh)),
        },
        "status": "PREVIEW_ONLY_NOT_WRITTEN_TO_BNDL_OR_ADDON_JSON",
        "assumptions": [
            "low-RPM knot torque is provisionally 70% of peak torque",
            "the Hermite curve is a constrained mathematical estimate, not yet the game's final interpolation",
            "topSpeedKmh is the user's technical target; tyre drag and gearbox effects have not been calibrated",
        ],
    }


def _schema_field(type_db: TypeDatabase, schema, name_hash: int, label: str):
    matches = [f for f in type_db.all_fields(schema) if f.name_hash == name_hash]
    if len(matches) != 1:
        raise BundleError(f"{label}: expected exactly one schema field hash {name_hash:#010x}, found {len(matches)}")
    return matches[0]


def _field_of_schema(type_db: TypeDatabase, parent_schema, child_schema_id: int, label: str):
    matches = []
    for field in type_db.all_fields(parent_schema):
        child = type_db.for_resource(field.type_id) if field.type_id else None
        if child and child.schema_id == child_schema_id:
            matches.append(field)
    if len(matches) != 1:
        raise BundleError(f"{label}: expected exactly one field referencing schema {child_schema_id:#x}, found {len(matches)}")
    return matches[0]


def _read_u32(data: bytes, offset: int, label: str, endian: str = "<") -> int:
    if offset < 0 or offset + 4 > len(data):
        raise BundleError(f"{label}: offset {offset:#x} is outside Genesys chunk 0")
    return struct.unpack_from(endian + "I", data, offset)[0]


def _read_f32(data: bytes, offset: int, label: str, endian: str = "<") -> float:
    if offset < 0 or offset + 4 > len(data):
        raise BundleError(f"{label}: offset {offset:#x} is outside Genesys chunk 0")
    value = struct.unpack_from(endian + "f", data, offset)[0]
    if not math.isfinite(value):
        raise BundleError(f"{label}: field is not a finite float")
    return value


def _read_u16(data: bytes, offset: int, label: str, endian: str = "<") -> int:
    if offset < 0 or offset + 2 > len(data):
        raise BundleError(f"{label}: offset {offset:#x} is outside Genesys chunk 0")
    return struct.unpack_from(endian + "H", data, offset)[0]


def _nested_base(data: bytes, parent_base: int, field, label: str) -> int:
    position = parent_base + field.offset
    if field.flags & 0x01:
        pointer = _read_u32(data, position, label + " pointer")
        if pointer == 0:
            raise BundleError(f"{label}: null Genesys pointer")
        return pointer
    return position


def _resolve_inline_xy(type_db: TypeDatabase, field, label: str):
    """Resolve the XY pair inside an inline nested Genesys value by schema."""
    if field.flags & 0x01:
        raise BundleError(f"{label}: expected inline storage, found a pointer field")
    nested_schema = type_db.for_resource(field.type_id) if field.type_id else None
    if nested_schema is None:
        raise BundleError(f"{label}: nested Genesys schema is missing")
    if nested_schema.size <= 0 or field.size < nested_schema.size:
        raise BundleError(
            f"{label}: inline field size {field.size:#x} is smaller than nested schema "
            f"size {nested_schema.size:#x}"
        )
    xy_field = _schema_field(type_db, nested_schema, HASH_POINT_XY, label + ".XY")
    if xy_field.flags != 0 or xy_field.size != 8:
        raise BundleError(f"{label}.XY: expected an inline float2 field, got size={xy_field.size:#x}, flags={xy_field.flags:#x}")
    if xy_field.offset < 0 or xy_field.offset + 8 > nested_schema.size:
        raise BundleError(f"{label}.XY: schema field extends beyond its nested value")
    return nested_schema, xy_field


def _locate_handling_nodes(resource: Resource, type_db: TypeDatabase) -> dict[str, Any]:
    if resource.type_id != TYPE_OBJECT:
        raise BundleError("HandlingBehaviour resource is not a GenesysObject")
    root_schema = object_schema(resource, type_db, "<")
    if not root_schema or root_schema.schema_id != SCHEMA_HANDLING:
        raise BundleError("vehicle HandlingBehaviour schema does not match the supported PC retail profile")
    data = resource.chunks[0]
    engine_field = _field_of_schema(type_db, root_schema, SCHEMA_ENGINE, "HandlingBehaviour.Engine")
    aero_field = _field_of_schema(type_db, root_schema, SCHEMA_AERO, "HandlingBehaviour.AerodynamicBehaviour")
    engine_base = _nested_base(data, 0, engine_field, "Engine")
    aero_base = _nested_base(data, 0, aero_field, "AerodynamicBehaviour")
    engine_schema = type_db.for_resource(engine_field.type_id)
    aero_schema = type_db.for_resource(aero_field.type_id)
    assert engine_schema is not None and aero_schema is not None
    power_field = _field_of_schema(type_db, engine_schema, SCHEMA_POWER_CURVE, "Engine.Power_curve")
    power_base = _nested_base(data, engine_base, power_field, "Engine.Power_curve")
    power_schema = type_db.for_resource(power_field.type_id)
    assert power_schema is not None
    return {
        "data": data,
        "resource": resource,
        "root_schema": root_schema,
        "engine_schema": engine_schema,
        "engine_base": engine_base,
        "power_schema": power_schema,
        "power_base": power_base,
        "aero_schema": aero_schema,
        "aero_base": aero_base,
    }


def _inspect_physical_mass(resource: Resource, type_db: TypeDatabase, endian: str) -> dict[str, Any]:
    root_schema = object_schema(resource, type_db, endian)
    if root_schema is None or root_schema.schema_id != SCHEMA_RACE_PHYSICAL:
        raise BundleError("RaceCarPhysicalDefinition root does not match the supported schema")
    data = resource.chunks[0]
    physical_field = _schema_field(type_db, root_schema, HASH_PHYSICAL_DEFINITION, "RaceCarPhysicalDefinition.PhysicalDefinition")
    physical_base = _nested_base(data, 0, physical_field, "PhysicalDefinition")
    physical_schema = type_db.for_resource(physical_field.type_id)
    if physical_schema is None:
        raise BundleError("PhysicalDefinition schema is missing")
    bodies_field = _schema_field(type_db, physical_schema, HASH_RIGID_BODIES, "PhysicalDefinition.RigidBodies")
    count_field = _schema_field(type_db, physical_schema, HASH_RIGID_BODIES_COUNT, "PhysicalDefinition.RigidBodiesCount")
    main_field = _schema_field(type_db, physical_schema, HASH_MAIN_RIGID_BODY_INDEX, "PhysicalDefinition.MainRigidBodyIndex")
    bodies_pointer = _read_u32(data, physical_base + bodies_field.offset, "RigidBodies pointer", endian)
    count = _read_u16(data, physical_base + count_field.offset, "RigidBodiesCount", endian)
    main_index = struct.unpack_from(endian + "i", data, physical_base + main_field.offset)[0]
    body_schema = type_db.for_resource(bodies_field.type_id)
    if body_schema is None or body_schema.size <= 0:
        raise BundleError("RigidBody element schema is missing or has invalid size")
    if not 1 <= count <= 64 or not 0 <= main_index < count:
        raise BundleError(f"invalid physical rigid-body array (count={count}, main_index={main_index})")
    mass_field = _schema_field(type_db, body_schema, HASH_RIGID_BODY_MASS, "RigidBody.Mass")
    bodies = []
    for index in range(count):
        base = bodies_pointer + index * body_schema.size
        mass = _read_f32(data, base + mass_field.offset, f"RigidBody[{index}].Mass", endian)
        bodies.append({
            "index": index,
            "base": f"0x{base:X}",
            "mass_offset": f"0x{base + mass_field.offset:X}",
            "mass_kg": mass,
            "is_main_body": index == main_index,
        })
    return {
        "physical_definition_base": f"0x{physical_base:X}",
        "rigid_bodies_pointer": f"0x{bodies_pointer:X}",
        "rigid_body_schema_size": body_schema.size,
        "rigid_body_count": count,
        "main_rigid_body_index": main_index,
        "mass_field_offset_in_body": f"0x{mass_field.offset:X}",
        "rigid_bodies": bodies,
        "total_mass_kg": sum(item["mass_kg"] for item in bodies),
    }


def inspect_performance_layout(hi: Bundle, lo: Bundle, source_vehicle_id: int | None = None) -> dict[str, Any]:
    """Read-only probe for ambiguous inline torque-point storage and physical roots."""
    from .retarget import _identify_bundle, detect_source_vehicle_id

    bundles = [hi, lo]
    source_id = source_vehicle_id if source_vehicle_id is not None else detect_source_vehicle_id(bundles)
    type_db = TypeDatabase(bundles)
    report: dict[str, Any] = {
        "profile": "pc-retail-performance-layout-probe-v1",
        "source_vehicle_id": source_id,
        "write_performed": False,
        "write_ready": False,
        "write_blockers": [],
        "variants": {},
        "interpretation": "Schema-driven inspection; inline tangent coordinates are only writeable when their nested XY fields resolve unambiguously in both HI and LO.",
    }

    for variant, bundle in (("HI", hi), ("LO", lo)):
        identity = _identify_bundle(bundle, type_db, bundles, source_id, variant)
        node = _locate_handling_nodes(identity.handling_resource, type_db)
        data = node["data"]
        power_schema, power_base = node["power_schema"], node["power_base"]
        pointer_field = _schema_field(type_db, power_schema, HASH_TORQUE_CURVE, "Power_curve.TorqueCurve")
        count_field = _schema_field(type_db, power_schema, HASH_TORQUE_CURVE_COUNT, "Power_curve.TorqueCurveCount")
        point_schema = type_db.for_resource(pointer_field.type_id)
        if point_schema is None or point_schema.schema_id != SCHEMA_TORQUE_POINT:
            raise BundleError(f"{variant}: TorqueCurve element schema is not Point2DWithTangents")
        pointer = _read_u32(data, power_base + pointer_field.offset, "TorqueCurve pointer")
        count_pos = power_base + count_field.offset
        if count_pos >= len(data):
            raise BundleError("TorqueCurveCount outside Genesys chunk")
        count = data[count_pos]
        power_fields = {
            "redline_rpm": HASH_REDLINE_RPM,
            "peak_torque_rpm": HASH_PEAK_TORQUE_RPM,
            "start_torque_nm": HASH_START_TORQUE,
            "redline_torque_nm": HASH_REDLINE_TORQUE,
            "peak_torque_nm": HASH_PEAK_TORQUE,
        }
        power_scalars = {}
        for key, name_hash in power_fields.items():
            field = _schema_field(type_db, power_schema, name_hash, "Power_curve." + key)
            power_scalars[key] = {
                "value": _read_f32(data, power_base + field.offset, "Power_curve." + key, bundle.endian),
                "offset": f"0x{power_base + field.offset:X}",
            }
        if not 1 <= count <= 32:
            raise BundleError(f"{variant}: unreasonable TorqueCurveCount {count}")

        xy_field = _schema_field(type_db, point_schema, HASH_POINT_XY, "Point2DWithTangents.XY")
        tangent_in_field = _schema_field(type_db, point_schema, HASH_POINT_TANGENT_IN, "Point2DWithTangents.TangentIn")
        tangent_out_field = _schema_field(type_db, point_schema, HASH_POINT_TANGENT_OUT, "Point2DWithTangents.TangentOut")
        tangent_resolution_errors: list[str] = []
        tangent_in_nested = tangent_in_xy = None
        tangent_out_nested = tangent_out_xy = None
        try:
            tangent_in_nested, tangent_in_xy = _resolve_inline_xy(
                type_db, tangent_in_field, "Point2DWithTangents.TangentIn"
            )
        except BundleError as exc:
            tangent_resolution_errors.append(str(exc))
        try:
            tangent_out_nested, tangent_out_xy = _resolve_inline_xy(
                type_db, tangent_out_field, "Point2DWithTangents.TangentOut"
            )
        except BundleError as exc:
            tangent_resolution_errors.append(str(exc))
        if xy_field.flags != 0 or xy_field.size != 8:
            tangent_resolution_errors.append(
                f"Point2DWithTangents.XY: expected inline float2, got size={xy_field.size:#x}, flags={xy_field.flags:#x}"
            )
        point_records = []
        imports = identity.handling_resource.imports(bundle.endian)
        for index in range(count):
            base = pointer + index * point_schema.size
            if base < 0 or base + point_schema.size > len(data):
                raise BundleError(f"{variant}: torque point {index} lies outside chunk 0")
            ti = base + tangent_in_field.offset
            to = base + tangent_out_field.offset
            if ti < base or ti + tangent_in_field.size > base + point_schema.size:
                raise BundleError(f"{variant}: TangentIn field extends beyond torque point {index}")
            if to < base or to + tangent_out_field.size > base + point_schema.size:
                raise BundleError(f"{variant}: TangentOut field extends beyond torque point {index}")
            tangent_in_xy_offset = ti + tangent_in_xy.offset if tangent_in_xy is not None else None
            tangent_out_xy_offset = to + tangent_out_xy.offset if tangent_out_xy is not None else None
            record = {
                "index": index,
                "base": f"0x{base:X}",
                "stride": point_schema.size,
                "parent_xy_offset": f"0x{base + xy_field.offset:X}",
                "parent_xy_float2": list(struct.unpack_from(bundle.endian + "2f", data, base + xy_field.offset)),
                "tangent_in_field_offset": f"0x{ti:X}",
                "tangent_in_raw": data[ti:ti + tangent_in_field.size].hex(),
                "tangent_in_float2_at_0": list(struct.unpack_from(bundle.endian + "2f", data, ti)),
                "tangent_in_float2_at_0xC": (
                    list(struct.unpack_from(bundle.endian + "2f", data, ti + 0x0C))
                    if tangent_in_field.size >= 0x14 else None
                ),
                "tangent_in_xy_offset": f"0x{tangent_in_xy_offset:X}" if tangent_in_xy_offset is not None else None,
                "tangent_in_xy_float2": (
                    list(struct.unpack_from(bundle.endian + "2f", data, tangent_in_xy_offset))
                    if tangent_in_xy_offset is not None else None
                ),
                "tangent_out_field_offset": f"0x{to:X}",
                "tangent_out_raw": data[to:to + tangent_out_field.size].hex(),
                "tangent_out_float2_at_0": list(struct.unpack_from(bundle.endian + "2f", data, to)),
                "tangent_out_float2_at_0xC": (
                    list(struct.unpack_from(bundle.endian + "2f", data, to + 0x0C))
                    if tangent_out_field.size >= 0x14 else None
                ),
                "tangent_out_xy_offset": f"0x{tangent_out_xy_offset:X}" if tangent_out_xy_offset is not None else None,
                "tangent_out_xy_float2": (
                    list(struct.unpack_from(bundle.endian + "2f", data, tangent_out_xy_offset))
                    if tangent_out_xy_offset is not None else None
                ),
            }
            point_records.append({
                **record,
                "imports_in_record": [
                    {"offset": f"0x{i.offset:X}", "resource_id": f"0x{i.resource_id:016X}"}
                    for i in imports if base <= i.offset < base + point_schema.size
                ],
            })

        aero_schema = node["aero_schema"]
        aero_design = _schema_field(type_db, aero_schema, HASH_AERO_DESIGN_SPEED, "AerodynamicBehaviour.DesignTopSpeed")
        aero_boost = _schema_field(type_db, aero_schema, HASH_AERO_BOOST_SPEED, "AerodynamicBehaviour.BoostTopSpeed")
        gearboxes = []
        for field in type_db.all_fields(node["engine_schema"]):
            child = type_db.for_resource(field.type_id) if field.type_id else None
            if not child or child.schema_id != SCHEMA_GEARBOX:
                continue
            base = _nested_base(data, node["engine_base"], field, "Engine.Gearbox")
            diff = _schema_field(type_db, child, HASH_GEARBOX_DIFFERENTIAL, "Gearbox.Differential")
            gearboxes.append({
                "base": f"0x{base:X}",
                "final_drive_offset": f"0x{base + diff.offset:X}",
                "final_drive": _read_f32(data, base + diff.offset, "Gearbox.Differential", bundle.endian),
            })

        report["variants"][variant] = {
            "handling_resource_id": f"0x{identity.handling_resource.resource_id:016X}",
            "power_curve_base": f"0x{power_base:X}",
            "torque_curve_pointer": f"0x{pointer:X}",
            "torque_curve_count": count,
            "power_curve_scalars": power_scalars,
            "torque_point_schema_size": point_schema.size,
            "torque_point_schema_fields": {
                "XY": {"offset": f"0x{xy_field.offset:X}", "size": xy_field.size, "flags": xy_field.flags},
                "TangentIn": {
                    "offset": f"0x{tangent_in_field.offset:X}", "size": tangent_in_field.size,
                    "flags": tangent_in_field.flags,
                    "nested_schema_id": f"0x{tangent_in_nested.schema_id:X}" if tangent_in_nested else None,
                    "nested_schema_size": tangent_in_nested.size if tangent_in_nested else None,
                    "nested_xy_offset": f"0x{tangent_in_xy.offset:X}" if tangent_in_xy else None,
                },
                "TangentOut": {
                    "offset": f"0x{tangent_out_field.offset:X}", "size": tangent_out_field.size,
                    "flags": tangent_out_field.flags,
                    "nested_schema_id": f"0x{tangent_out_nested.schema_id:X}" if tangent_out_nested else None,
                    "nested_schema_size": tangent_out_nested.size if tangent_out_nested else None,
                    "nested_xy_offset": f"0x{tangent_out_xy.offset:X}" if tangent_out_xy else None,
                },
            },
            "torque_points_raw": point_records,
            "aerodynamic": {
                "design_top_speed_mph": _read_f32(data, node["aero_base"] + aero_design.offset, "Aero design top speed", bundle.endian),
                "boost_top_speed_mph": _read_f32(data, node["aero_base"] + aero_boost.offset, "Aero boost top speed", bundle.endian),
                "design_field_offset": f"0x{node['aero_base'] + aero_design.offset:X}",
                "boost_field_offset": f"0x{node['aero_base'] + aero_boost.offset:X}",
            },
            "gearboxes": gearboxes,
            "physical_resource_id": f"0x{identity.physical_definition.resource_id:016X}",
            "physical_mass_layout": _inspect_physical_mass(identity.physical_definition, type_db, bundle.endian),
            "write_ready": not (
                tangent_resolution_errors
                or count < 3
                or not gearboxes
                or not math.isfinite(_read_f32(data, node["aero_base"] + aero_design.offset, "Aero design top speed", bundle.endian))
                or _read_f32(data, node["aero_base"] + aero_design.offset, "Aero design top speed", bundle.endian) <= 0
                or not all(item["mass_kg"] > 0 for item in _inspect_physical_mass(identity.physical_definition, type_db, bundle.endian)["rigid_bodies"])
            ),
            "write_blockers": [
                *tangent_resolution_errors,
                *([f"{variant}: torque curve has {count} points; at least 3 are required"] if count < 3 else []),
                *([f"{variant}: no gearbox final-drive field was found"] if not gearboxes else []),
                *([f"{variant}: design top speed must be positive"] if _read_f32(data, node["aero_base"] + aero_design.offset, "Aero design top speed", bundle.endian) <= 0 else []),
                *([f"{variant}: rigid-body masses must all be positive"] if not all(item["mass_kg"] > 0 for item in _inspect_physical_mass(identity.physical_definition, type_db, bundle.endian)["rigid_bodies"]) else []),
            ],
        }
    all_blockers = [
        blocker
        for variant in ("HI", "LO")
        for blocker in report["variants"][variant]["write_blockers"]
    ]
    if report["variants"]["HI"]["torque_curve_count"] != report["variants"]["LO"]["torque_curve_count"]:
        all_blockers.append("HI/LO torque-curve point counts differ")
    report["write_blockers"] = all_blockers
    report["write_ready"] = not all_blockers and all(report["variants"][v]["write_ready"] for v in ("HI", "LO"))
    report["interpretation"] = (
        "HI/LO schema walk resolved every required inline field; the generic writer can use these per-bundle offsets."
        if report["write_ready"]
        else "Read-only layout available, but one or more required fields are ambiguous or unsupported for writing."
    )
    return report
