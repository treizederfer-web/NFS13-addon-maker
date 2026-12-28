"""Single-source technical specification, dynamic Genesys layout inspection and writer.

The inspector resolves the writable fields independently from each HI/LO BNDL.
The writer uses only those per-file schema-derived offsets and refuses layouts
with unknown, overlapping, or inconsistent fields. It contains no vehicle-ID,
donor-hash, or per-car offset fingerprint. In-game calibration remains a
separate validation step from structural and byte-level read-back.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import struct
from types import SimpleNamespace
from typing import Any

from .bndl import Bundle, BundleError, Resource
from .genesys import (
    TYPE_OBJECT, TypeDatabase, object_schema,
    VALUE_TYPE_POINTER, VALUE_TYPE_ARRAY,
)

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
    """Fit the three-knot Hermite curve shared by preview and dynamic writer.

    The low-RPM torque point is a documented modelling assumption (70% of peak
    torque); it is not an OEM fact unless the user supplies a richer curve.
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


def _validate_torque_curve_field(field, parent_schema, point_schema, label: str) -> None:
    """Validate a pointer-backed array descriptor using its actual storage width.

    Genesys mu_type_size describes each array element (Point2DWithTangents
    here), not the four-byte pointer stored inside the parent object.
    """
    storage_ops = field.storage_ops
    if storage_ops not in (
        (VALUE_TYPE_POINTER, VALUE_TYPE_ARRAY),
        (VALUE_TYPE_POINTER, VALUE_TYPE_ARRAY, VALUE_TYPE_POINTER),
    ):
        raise BundleError(
            f"{label}: unsupported Genesys storage path {field.storage_path}; "
            f"raw_flags={field.flags:#04x}, slots={field.value_type_slots}"
        )
    if field.offset < 0 or field.offset + 4 > parent_schema.size:
        raise BundleError(
            f"{label}: 32-bit array pointer slot extends beyond parent schema "
            f"(offset={field.offset:#x}, pointer_size=0x4, schema={parent_schema.size:#x})"
        )
    if field.size != point_schema.size:
        raise BundleError(
            f"{label}: declared array element size does not match its Genesys element schema "
            f"(field_size={field.size:#x}, element_schema_size={point_schema.size:#x})"
        )


def _validate_nested_struct_field(field, parent_schema, child_schema, label: str) -> None:
    """Validate a single nested Genesys struct field against its storage descriptor.

    For inline members, mu_type_size is the inline width. For pointer members,
    the parent stores only a 32-bit pointer while mu_type_size describes the
    pointed-to struct's size.
    """
    if child_schema is None or child_schema.size <= 0:
        raise BundleError(f"{label}: nested Genesys schema is missing or has invalid size")
    if field.count != 1:
        raise BundleError(f"{label}: expected one nested struct, found schema count {field.count}")

    if field.is_inline:
        if field.offset < 0 or field.offset + field.size > parent_schema.size:
            raise BundleError(
                f"{label}: inline member extends beyond parent schema "
                f"(offset={field.offset:#x}, size={field.size:#x}, schema={parent_schema.size:#x})"
            )
        if field.size != child_schema.size:
            raise BundleError(
                f"{label}: inline member size does not match nested schema "
                f"(field_size={field.size:#x}, nested_schema_size={child_schema.size:#x})"
            )
        return

    if field.storage_ops == (VALUE_TYPE_POINTER,):
        if field.offset < 0 or field.offset + 4 > parent_schema.size:
            raise BundleError(
                f"{label}: 32-bit pointer slot extends beyond parent schema "
                f"(offset={field.offset:#x}, pointer_size=0x4, schema={parent_schema.size:#x})"
            )
        # A plain POINTER slot stores one 32-bit address. Unlike pointer->array,
        # mu_type_size is not used as the slot width or array element stride here;
        # the resolved target is bounds-checked against child_schema.size below.
        return

    raise BundleError(
        f"{label}: unsupported nested struct storage path {field.storage_path}; "
        f"raw_flags={field.flags:#04x}, slots={field.value_type_slots}"
    )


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


def _resolve_torque_curve_bases(
    data: bytes,
    parent_base: int,
    field,
    count: int,
    point_schema,
    endian: str,
    imports,
    label: str,
) -> tuple[int, list[int], list[int]]:
    """Resolve torque point records from the field's ordered Genesys storage path.

    Supported layouts are:
      pointer -> array            : inline point records, schema-sized stride
      pointer -> array -> pointer : array of chunk-local point offsets

    Import-backed point resources are reported unsupported rather than being
    mistaken for chunk-local offsets; they need a resource-aware writer adapter.
    """
    storage_ops = field.storage_ops
    if storage_ops not in (
        (VALUE_TYPE_POINTER, VALUE_TYPE_ARRAY),
        (VALUE_TYPE_POINTER, VALUE_TYPE_ARRAY, VALUE_TYPE_POINTER),
    ):
        raise BundleError(
            f"{label}: unsupported Genesys storage path {field.storage_path}; "
            f"raw_flags={field.flags:#04x}, slots={field.value_type_slots}, "
            f"field_size={field.size:#x}, field_offset={field.offset:#x}"
        )
    if field.size != point_schema.size or field.offset < 0 or parent_base + field.offset + 4 > len(data):
        raise BundleError(
            f"{label}: pointer slot or declared array element size is invalid "
            f"(element_size={field.size:#x}, expected_element_size={point_schema.size:#x}, "
            f"pointer_offset={field.offset:#x}, parent={parent_base:#x})"
        )
    array_pointer = _read_u32(data, parent_base + field.offset, label + " array pointer", endian)
    if array_pointer <= 0:
        raise BundleError(f"{label}: null Genesys array pointer")
    element_is_pointer = storage_ops[-1] == VALUE_TYPE_POINTER
    element_stride = 4 if element_is_pointer else point_schema.size
    array_end = array_pointer + count * element_stride
    if array_end > len(data):
        raise BundleError(
            f"{label}: array [{array_pointer:#x}, {array_end:#x}) "
            f"lies outside Genesys chunk 0 ({len(data):#x})"
        )

    imports_by_offset = {item.offset: item for item in imports}
    point_bases: list[int] = []
    array_entry_offsets: list[int] = []
    alignment = 1 << point_schema.alignment_log2 if point_schema.alignment_log2 < 16 else 1
    for index in range(count):
        entry_offset = array_pointer + index * element_stride
        array_entry_offsets.append(entry_offset if element_is_pointer else -1)
        if element_is_pointer:
            import_ref = imports_by_offset.get(entry_offset)
            if import_ref is not None:
                raise BundleError(
                    f"{label}[{index}]: array element at {entry_offset:#x} is an external "
                    f"resource import ({import_ref.resource_id:#018x}); resource-backed points "
                    "need a separate writer adapter"
                )
            point_base = _read_u32(data, entry_offset, f"{label}[{index}] point pointer", endian)
        else:
            point_base = entry_offset
        if point_base <= 0 or point_base + point_schema.size > len(data):
            raise BundleError(
                f"{label}[{index}]: point record at {point_base:#x} with size "
                f"{point_schema.size:#x} lies outside Genesys chunk 0"
            )
        if alignment > 1 and point_base % alignment:
            raise BundleError(
                f"{label}[{index}]: point record {point_base:#x} is not aligned to {alignment}"
            )
        if point_base in point_bases:
            raise BundleError(f"{label}[{index}]: duplicate torque-point record pointer {point_base:#x}")
        point_bases.append(point_base)
    return array_pointer, point_bases, array_entry_offsets


def _nested_base(
    data: bytes,
    parent_base: int,
    field,
    label: str,
    *,
    child_schema=None,
    imports=(),
) -> int:
    position = parent_base + field.offset
    storage_ops = field.storage_ops
    if not storage_ops:
        base = position
    elif storage_ops == (VALUE_TYPE_POINTER,):
        imported = next((item for item in imports if item.offset == position), None)
        if imported is not None:
            raise BundleError(
                f"{label}: nested object is an external resource import "
                f"({imported.resource_id:#018x}); resource-aware resolution is required"
            )
        base = _read_u32(data, position, label + " pointer")
        if base == 0:
            raise BundleError(f"{label}: null Genesys pointer")
    else:
        raise BundleError(
            f"{label}: nested object storage path {field.storage_path} is not supported "
            f"by this object resolver (raw flags={field.flags:#04x})"
        )

    required_size = child_schema.size if child_schema is not None else field.size
    if base < 0 or required_size <= 0 or base + required_size > len(data):
        raise BundleError(
            f"{label}: nested object [{base:#x}, {base + required_size:#x}) "
            f"lies outside Genesys chunk 0 ({len(data):#x})"
        )
    return base


def _inline_float2_storage_size(
    type_db: TypeDatabase,
    parent_schema,
    field,
    label: str,
) -> int:
    """Validate either a direct float2 or an inline array of exactly two float32s."""
    if field.storage_ops == ():
        if field.size != 8:
            raise BundleError(
                f"{label}: direct float2 must occupy 8 bytes, got size={field.size:#x}"
            )
        total_size = 8
    elif field.storage_ops == (VALUE_TYPE_ARRAY,):
        if field.size != 4:
            raise BundleError(
                f"{label}: inline float array elements must be 4 bytes, got {field.size:#x}"
            )
        count_field = type_db.resolve_array_count_field(parent_schema, field)
        if count_field.storage_ops or count_field.size not in (1, 2, 4):
            raise BundleError(
                f"{label}: array count field is not an inline 8/16/32-bit scalar"
            )
        if count_field.offset < 0 or count_field.offset + count_field.size > parent_schema.size:
            raise BundleError(f"{label}: array count field extends beyond its parent schema")
        total_size = 8
    else:
        raise BundleError(
            f"{label}: expected inline float2 storage, found {field.storage_path} "
            f"(raw flags {field.flags:#04x})"
        )
    if field.offset < 0 or field.offset + total_size > parent_schema.size:
        raise BundleError(f"{label}: schema field extends beyond its parent value")
    return total_size


def _read_inline_float2_field(
    type_db: TypeDatabase,
    parent_schema,
    data: bytes,
    parent_base: int,
    field,
    endian: str,
    label: str,
) -> tuple[float, float]:
    """Read the schema-declared XY pair without guessing array length or stride."""
    total_size = _inline_float2_storage_size(type_db, parent_schema, field, label)
    position = parent_base + field.offset
    if field.storage_ops == (VALUE_TYPE_ARRAY,):
        count_field = type_db.resolve_array_count_field(parent_schema, field)
        count_formats = {1: "B", 2: "H", 4: "I"}
        count_format = count_formats.get(count_field.size)
        count_offset = parent_base + count_field.offset
        if (
            count_format is None
            or count_offset < 0
            or count_offset + count_field.size > len(data)
        ):
            raise BundleError(f"{label}: array count field is outside chunk 0 or has an invalid width")
        count = struct.unpack_from(endian + count_format, data, count_offset)[0]
        if count != 2:
            raise BundleError(f"{label}: expected exactly two float32 elements, found {count}")
    if position < 0 or position + total_size > len(data):
        raise BundleError(f"{label}: float2 [{position:#x}, {position + total_size:#x}) extends beyond chunk 0")
    values = struct.unpack_from(endian + "2f", data, position)
    if not all(math.isfinite(value) for value in values):
        raise BundleError(f"{label}: float2 contains a non-finite value")
    return float(values[0]), float(values[1])


def _resolve_inline_xy(type_db: TypeDatabase, field, label: str):
    """Resolve the XY pair inside an inline nested Genesys value by schema."""
    if not field.is_inline:
        raise BundleError(f"{label}: expected inline storage, found {field.storage_path} (raw flags {field.flags:#04x})")
    nested_schema = type_db.for_resource(field.type_id) if field.type_id else None
    if nested_schema is None:
        raise BundleError(f"{label}: nested Genesys schema is missing")
    if "point2d" not in nested_schema.name.casefold():
        raise BundleError(f"{label}: nested type {nested_schema.name!r} is not a Point2D schema")
    if nested_schema.size <= 0 or field.size < nested_schema.size:
        raise BundleError(
            f"{label}: inline field size {field.size:#x} is smaller than nested schema "
            f"size {nested_schema.size:#x}"
        )
    xy_field = _schema_field(type_db, nested_schema, HASH_POINT_XY, label + ".XY")
    _inline_float2_storage_size(type_db, nested_schema, xy_field, label + ".XY")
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
    engine_schema = type_db.for_resource(engine_field.type_id)
    aero_schema = type_db.for_resource(aero_field.type_id)
    assert engine_schema is not None and aero_schema is not None
    _validate_nested_struct_field(engine_field, root_schema, engine_schema, "HandlingBehaviour.Engine")
    _validate_nested_struct_field(aero_field, root_schema, aero_schema, "HandlingBehaviour.AerodynamicBehaviour")
    imports = resource.imports("<")
    engine_base = _nested_base(
        data, 0, engine_field, "Engine", child_schema=engine_schema, imports=imports
    )
    aero_base = _nested_base(
        data, 0, aero_field, "AerodynamicBehaviour", child_schema=aero_schema, imports=imports
    )
    power_field = _field_of_schema(type_db, engine_schema, SCHEMA_POWER_CURVE, "Engine.Power_curve")
    power_schema = type_db.for_resource(power_field.type_id)
    assert power_schema is not None
    _validate_nested_struct_field(power_field, engine_schema, power_schema, "Engine.Power_curve")
    power_base = _nested_base(
        data, engine_base, power_field, "Engine.Power_curve", child_schema=power_schema, imports=imports
    )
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
    physical_schema = type_db.for_resource(physical_field.type_id) if physical_field.type_id else None
    _validate_nested_struct_field(
        physical_field, root_schema, physical_schema,
        "RaceCarPhysicalDefinition.PhysicalDefinition",
    )
    imports = resource.imports(endian)
    physical_base = _nested_base(
        data, 0, physical_field, "PhysicalDefinition",
        child_schema=physical_schema, imports=imports,
    )
    bodies_field = _schema_field(type_db, physical_schema, HASH_RIGID_BODIES, "PhysicalDefinition.RigidBodies")
    count_field = _schema_field(type_db, physical_schema, HASH_RIGID_BODIES_COUNT, "PhysicalDefinition.RigidBodiesCount")
    main_field = _schema_field(type_db, physical_schema, HASH_MAIN_RIGID_BODY_INDEX, "PhysicalDefinition.MainRigidBodyIndex")
    body_schema = type_db.for_resource(bodies_field.type_id) if bodies_field.type_id else None
    if body_schema is None or body_schema.size <= 0:
        raise BundleError("RigidBody element schema is missing or has invalid size")
    if (
        bodies_field.storage_ops != (VALUE_TYPE_POINTER, VALUE_TYPE_ARRAY)
        or bodies_field.offset < 0
        or bodies_field.offset + 4 > physical_schema.size
    ):
        raise BundleError(
            "PhysicalDefinition.RigidBodies requires a 32-bit pointer -> inline array slot; "
            f"found {bodies_field.storage_path} (flags={bodies_field.flags:#04x})"
        )
    if bodies_field.size != body_schema.size:
        raise BundleError(
            "PhysicalDefinition.RigidBodies element size does not match its Genesys schema "
            f"(field_size={bodies_field.size:#x}, element_schema_size={body_schema.size:#x})"
        )
    linked_count = type_db.resolve_array_count_field(physical_schema, bodies_field)
    if linked_count.name_hash != HASH_RIGID_BODIES_COUNT or linked_count.offset != count_field.offset:
        raise BundleError(
            "PhysicalDefinition.RigidBodies array-count link does not resolve to "
            "the declared RigidBodiesCount field "
            f"(linked_hash={linked_count.name_hash:#010x}, linked_offset={linked_count.offset:#x}, "
            f"expected_offset={count_field.offset:#x})"
        )
    if not count_field.is_inline or count_field.size != 2 or count_field.offset < 0 or count_field.offset + 2 > physical_schema.size:
        raise BundleError("PhysicalDefinition.RigidBodiesCount is not an in-schema inline uint16")
    if not main_field.is_inline or main_field.size != 4 or main_field.offset < 0 or main_field.offset + 4 > physical_schema.size:
        raise BundleError("PhysicalDefinition.MainRigidBodyIndex is not an in-schema inline int32")
    bodies_pointer_offset = physical_base + bodies_field.offset
    if any(item.offset == bodies_pointer_offset for item in imports):
        imported = next(item for item in imports if item.offset == bodies_pointer_offset)
        raise BundleError(
            "PhysicalDefinition.RigidBodies array is an external resource import "
            f"({imported.resource_id:#018x}); resource-aware resolution is required"
        )
    bodies_pointer = _read_u32(data, bodies_pointer_offset, "RigidBodies pointer", endian)
    count = _read_u16(data, physical_base + count_field.offset, "RigidBodiesCount", endian)
    if physical_base + main_field.offset < 0 or physical_base + main_field.offset + 4 > len(data):
        raise BundleError("MainRigidBodyIndex lies outside Genesys chunk 0")
    main_index = struct.unpack_from(endian + "i", data, physical_base + main_field.offset)[0]
    if not 1 <= count <= 64 or not 0 <= main_index < count:
        raise BundleError(f"invalid physical rigid-body array (count={count}, main_index={main_index})")
    mass_field = _schema_field(type_db, body_schema, HASH_RIGID_BODY_MASS, "RigidBody.Mass")
    if not mass_field.is_inline or mass_field.size != 4 or mass_field.offset < 0 or mass_field.offset + 4 > body_schema.size:
        raise BundleError("RigidBody.Mass is not an in-schema inline float32 field")
    if bodies_pointer <= 0 or bodies_pointer + count * body_schema.size > len(data):
        raise BundleError("RigidBodies array lies outside Genesys chunk 0")
    bodies = []
    imports = resource.imports(endian)
    for index in range(count):
        base = bodies_pointer + index * body_schema.size
        mass_offset = base + mass_field.offset
        if any(mass_offset <= item.offset < mass_offset + 4 for item in imports):
            raise BundleError(f"RigidBody[{index}].Mass overlaps a Genesys import entry")
        mass = _read_f32(data, mass_offset, f"RigidBody[{index}].Mass", endian)
        bodies.append({
            "index": index,
            "base": f"0x{base:X}",
            "mass_offset": f"0x{mass_offset:X}",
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


def _unique_resource(resources: list[Resource], label: str, variant: str) -> Resource:
    unique_ids = {resource.resource_id for resource in resources}
    if not unique_ids:
        raise BundleError(f"{variant}: could not locate {label} from Genesys data")
    if len(unique_ids) > 1:
        choices = ", ".join(f"{resource_id:#018x}" for resource_id in sorted(unique_ids))
        raise BundleError(f"{variant}: ambiguous {label} resources ({choices}); refusing to guess")
    return min(resources, key=lambda resource: resource.stream)


def resolve_performance_resources(
    hi: Bundle,
    lo: Bundle,
    source_vehicle_id: int | None = None,
) -> tuple[int, dict[str, Any]]:
    """Locate only the physical writer roots; do not invoke the identity retarget profile.

    This deliberately does not require VehicleGraphicsSpec or the V4-specific
    five-child PhysicalDefinition import pattern. Those belong to identity
    retargeting, not to read-only physical inspection or the generic writer.
    """
    from .retarget import _get_gcid, detect_source_vehicle_id

    bundles = [hi, lo]
    source_id = source_vehicle_id if source_vehicle_id is not None else detect_source_vehicle_id(bundles)
    type_db = TypeDatabase(bundles)
    roots: dict[str, Any] = {}

    for variant, bundle in (("HI", hi), ("LO", lo)):
        components: list[Resource] = []
        physicals: list[Resource] = []
        for resource in bundle.resources:
            if resource.type_id != TYPE_OBJECT:
                continue
            schema = object_schema(resource, type_db, bundle.endian)
            if schema is None:
                continue
            gcid = _get_gcid(resource, type_db, bundle.endian)
            if gcid != source_id:
                continue
            if schema.schema_id == 0x2AA1:  # VehicleComponent
                components.append(resource)
            elif schema.schema_id == SCHEMA_RACE_PHYSICAL:
                physicals.append(resource)

        component = _unique_resource(components, "VehicleComponent", variant)
        physical = _unique_resource(physicals, "RaceCarPhysicalDefinition", variant)

        # Prefer actual import edges from VehicleComponent. Resolve any imported
        # resource whose Genesys schema says HandlingBehaviour; no child-ID window
        # or +4..+8 physical-resource pattern is assumed here.
        imported_ids = {
            imported.resource_id
            for imported in component.imports(bundle.endian)
        }
        handling_candidates: list[Resource] = []
        for candidate_bundle in bundles:
            for resource in candidate_bundle.resources:
                if resource.resource_id not in imported_ids or resource.type_id != TYPE_OBJECT:
                    continue
                schema = object_schema(resource, type_db, candidate_bundle.endian)
                if schema is not None and schema.schema_id == SCHEMA_HANDLING:
                    handling_candidates.append(resource)

        # Some retail variants expose HandlingBehaviour by the VehicleComponent
        # import table differently. Fall back only to a schema-typed object whose
        # own GameChangerID or resource key resolves to this vehicle's +23 sibling.
        if not handling_candidates:
            expected_handling_key = source_id + 23
            for candidate_bundle in bundles:
                for resource in candidate_bundle.resources:
                    if resource.type_id != TYPE_OBJECT:
                        continue
                    schema = object_schema(resource, type_db, candidate_bundle.endian)
                    if schema is None or schema.schema_id != SCHEMA_HANDLING:
                        continue
                    gcid = _get_gcid(resource, type_db, candidate_bundle.endian)
                    low_id = resource.resource_id & 0xFFFFFFFF
                    if gcid == expected_handling_key or low_id == expected_handling_key:
                        handling_candidates.append(resource)

        handling = _unique_resource(handling_candidates, "HandlingBehaviour", variant)
        roots[variant] = SimpleNamespace(
            bundle=bundle,
            variant=variant,
            vehicle_component=component,
            physical_definition=physical,
            handling_resource=handling,
        )

    return source_id, roots


def inspect_performance_layout(hi: Bundle, lo: Bundle, source_vehicle_id: int | None = None) -> dict[str, Any]:
    """Read-only Genesys schema walk that returns independent HI/LO write offsets."""
    bundles = [hi, lo]
    source_id, identities = resolve_performance_resources(hi, lo, source_vehicle_id)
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
        identity = identities[variant]
        node = _locate_handling_nodes(identity.handling_resource, type_db)
        data = node["data"]
        power_schema, power_base = node["power_schema"], node["power_base"]
        pointer_field = _schema_field(type_db, power_schema, HASH_TORQUE_CURVE, "Power_curve.TorqueCurve")
        count_field = _schema_field(type_db, power_schema, HASH_TORQUE_CURVE_COUNT, "Power_curve.TorqueCurveCount")
        point_schema = type_db.for_resource(pointer_field.type_id)
        if point_schema is None or point_schema.schema_id != SCHEMA_TORQUE_POINT:
            raise BundleError(f"{variant}: TorqueCurve element schema is not Point2DWithTangents")
        _validate_torque_curve_field(
            pointer_field, power_schema, point_schema, f"{variant}: TorqueCurve"
        )
        count_pos = power_base + count_field.offset
        linked_count = type_db.resolve_array_count_field(power_schema, pointer_field)
        if linked_count.name_hash != HASH_TORQUE_CURVE_COUNT or linked_count.offset != count_field.offset:
            raise BundleError(
                f"{variant}: TorqueCurve array-count link does not resolve to TorqueCurveCount "
                f"(linked_hash={linked_count.name_hash:#010x}, linked_offset={linked_count.offset:#x}, "
                f"expected_offset={count_field.offset:#x})"
            )
        if not count_field.is_inline or count_field.size != 1 or count_field.offset < 0 or count_field.offset + 1 > power_schema.size or count_pos >= len(data):
            raise BundleError(
                f"{variant}: TorqueCurveCount is not an in-schema inline uint8 "
                f"(storage={count_field.storage_path}, flags={count_field.flags:#04x})"
            )
        count = data[count_pos]
        if not 1 <= count <= 32:
            raise BundleError(f"{variant}: unreasonable TorqueCurveCount {count}")
        imports = identity.handling_resource.imports(bundle.endian)
        array_pointer, point_bases, array_entry_offsets = _resolve_torque_curve_bases(
            data, power_base, pointer_field, count, point_schema, bundle.endian,
            imports, f"{variant}: TorqueCurve"
        )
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
            if not field.is_inline or field.size != 4 or field.offset < 0 or field.offset + 4 > power_schema.size:
                raise BundleError(f"{variant}: Power_curve.{key} is not an in-schema inline float32")
            power_scalars[key] = {
                "value": _read_f32(data, power_base + field.offset, "Power_curve." + key, bundle.endian),
                "offset": f"0x{power_base + field.offset:X}",
            }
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
        try:
            _inline_float2_storage_size(
                type_db, point_schema, xy_field, "Point2DWithTangents.XY"
            )
        except BundleError as exc:
            tangent_resolution_errors.append(str(exc))
        point_records = []
        for index, base in enumerate(point_bases):
            if base < 0 or base + point_schema.size > len(data):
                raise BundleError(f"{variant}: torque point {index} lies outside chunk 0")
            ti = base + tangent_in_field.offset
            to = base + tangent_out_field.offset
            if xy_field.offset < 0 or xy_field.offset + 8 > point_schema.size:
                raise BundleError(f"{variant}: parent XY field extends beyond torque point {index}")
            if ti < base or ti + tangent_in_field.size > base + point_schema.size:
                raise BundleError(f"{variant}: TangentIn field extends beyond torque point {index}")
            if to < base or to + tangent_out_field.size > base + point_schema.size:
                raise BundleError(f"{variant}: TangentOut field extends beyond torque point {index}")
            tangent_in_xy_offset = ti + tangent_in_xy.offset if tangent_in_xy is not None else None
            tangent_out_xy_offset = to + tangent_out_xy.offset if tangent_out_xy is not None else None
            parent_xy_pair = None
            tangent_in_pair = None
            tangent_out_pair = None
            try:
                parent_xy_pair = _read_inline_float2_field(
                    type_db, point_schema, data, base, xy_field,
                    bundle.endian, f"{variant}: torque point {index} XY",
                )
            except BundleError as exc:
                tangent_resolution_errors.append(str(exc))
            if tangent_in_nested is not None and tangent_in_xy is not None:
                try:
                    tangent_in_pair = _read_inline_float2_field(
                        type_db, tangent_in_nested, data, ti, tangent_in_xy,
                        bundle.endian, f"{variant}: torque point {index} TangentIn.XY",
                    )
                except BundleError as exc:
                    tangent_resolution_errors.append(str(exc))
            if tangent_out_nested is not None and tangent_out_xy is not None:
                try:
                    tangent_out_pair = _read_inline_float2_field(
                        type_db, tangent_out_nested, data, to, tangent_out_xy,
                        bundle.endian, f"{variant}: torque point {index} TangentOut.XY",
                    )
                except BundleError as exc:
                    tangent_resolution_errors.append(str(exc))
            record = {
                "index": index,
                "base": f"0x{base:X}",
                "array_entry_offset": f"0x{array_entry_offsets[index]:X}" if array_entry_offsets[index] >= 0 else None,
                "stride": point_schema.size,
                "parent_xy_offset": f"0x{base + xy_field.offset:X}",
                "parent_xy_float2": list(parent_xy_pair) if parent_xy_pair is not None else None,
                "tangent_in_field_offset": f"0x{ti:X}",
                "tangent_in_raw": data[ti:ti + tangent_in_field.size].hex(),
                "tangent_in_float2_at_0": (
                    list(struct.unpack_from(bundle.endian + "2f", data, ti))
                    if tangent_in_field.size >= 8 else None
                ),
                "tangent_in_float2_at_0xC": (
                    list(struct.unpack_from(bundle.endian + "2f", data, ti + 0x0C))
                    if tangent_in_field.size >= 0x14 else None
                ),
                "tangent_in_xy_offset": f"0x{tangent_in_xy_offset:X}" if tangent_in_xy_offset is not None else None,
                "tangent_in_xy_float2": list(tangent_in_pair) if tangent_in_pair is not None else None,
                "tangent_out_field_offset": f"0x{to:X}",
                "tangent_out_raw": data[to:to + tangent_out_field.size].hex(),
                "tangent_out_float2_at_0": (
                    list(struct.unpack_from(bundle.endian + "2f", data, to))
                    if tangent_out_field.size >= 8 else None
                ),
                "tangent_out_float2_at_0xC": (
                    list(struct.unpack_from(bundle.endian + "2f", data, to + 0x0C))
                    if tangent_out_field.size >= 0x14 else None
                ),
                "tangent_out_xy_offset": f"0x{tangent_out_xy_offset:X}" if tangent_out_xy_offset is not None else None,
                "tangent_out_xy_float2": list(tangent_out_pair) if tangent_out_pair is not None else None,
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
        if any(
            not field.is_inline or field.size != 4 or field.offset < 0 or field.offset + 4 > aero_schema.size
            for field in (aero_design, aero_boost)
        ):
            raise BundleError(f"{variant}: aerodynamic speed fields are not in-schema inline float32 values")
        physical_mass_layout = _inspect_physical_mass(identity.physical_definition, type_db, bundle.endian)
        gearboxes = []
        for field in type_db.all_fields(node["engine_schema"]):
            child = type_db.for_resource(field.type_id) if field.type_id else None
            if not child or child.schema_id != SCHEMA_GEARBOX:
                continue
            _validate_nested_struct_field(
                field, node["engine_schema"], child, f"{variant}: Engine.Gearbox"
            )
            base = _nested_base(
                data, node["engine_base"], field, "Engine.Gearbox",
                child_schema=child, imports=identity.handling_resource.imports(bundle.endian),
            )
            diff = _schema_field(type_db, child, HASH_GEARBOX_DIFFERENTIAL, "Gearbox.Differential")
            if not diff.is_inline or diff.size != 4 or diff.offset < 0 or diff.offset + 4 > child.size:
                raise BundleError(f"{variant}: Gearbox.Differential is not an in-schema inline float32 field")
            gearboxes.append({
                "base": f"0x{base:X}",
                "final_drive_offset": f"0x{base + diff.offset:X}",
                "final_drive": _read_f32(data, base + diff.offset, "Gearbox.Differential", bundle.endian),
            })

        design_top_speed_mph = _read_f32(data, node["aero_base"] + aero_design.offset, "Aero design top speed", bundle.endian)
        boost_top_speed_mph = _read_f32(data, node["aero_base"] + aero_boost.offset, "Aero boost top speed", bundle.endian)
        variant_blockers = list(tangent_resolution_errors)
        if count < 3:
            variant_blockers.append(f"{variant}: torque curve has {count} points; at least 3 are required")
        if not gearboxes:
            variant_blockers.append(f"{variant}: no gearbox final-drive field was found")
        if design_top_speed_mph <= 0:
            variant_blockers.append(f"{variant}: design top speed must be positive")
        if boost_top_speed_mph <= 0:
            variant_blockers.append(f"{variant}: boost top speed must be positive")
        if any(item["final_drive"] <= 0 for item in gearboxes):
            variant_blockers.append(f"{variant}: every gearbox final drive must be positive")
        if any(item["mass_kg"] <= 0 for item in physical_mass_layout["rigid_bodies"]):
            variant_blockers.append(f"{variant}: rigid-body masses must all be positive")
        # A writer may only touch scalar float locations, never embedded imports.
        all_import_offsets = [f"0x{item.offset:X}" for item in imports]
        handling_write_ranges: list[tuple[int, int, str]] = []
        for key, field_info in power_scalars.items():
            start = _offset_value(field_info["offset"], f"{variant} Power_curve.{key}")
            handling_write_ranges.append((start, start + 4, f"Power_curve.{key}"))
        for point in point_records:
            for field_name in ("parent_xy_offset", "tangent_in_xy_offset", "tangent_out_xy_offset"):
                value = point.get(field_name)
                if value is None:
                    continue
                start = _offset_value(value, f"{variant} {field_name}")
                handling_write_ranges.append((start, start + 8, f"torque point {point['index']} {field_name}"))
        handling_write_ranges.extend((
            (node["aero_base"] + aero_design.offset, node["aero_base"] + aero_design.offset + 4, "DesignTopSpeed"),
            (node["aero_base"] + aero_boost.offset, node["aero_base"] + aero_boost.offset + 4, "BoostTopSpeed"),
        ))
        for index, gearbox in enumerate(gearboxes):
            start = _offset_value(gearbox["final_drive_offset"], f"{variant} gearbox {index}")
            handling_write_ranges.append((start, start + 4, f"Gearbox[{index}].Differential"))
        handling_write_ranges.sort(key=lambda item: (item[0], item[1]))
        for left, right in zip(handling_write_ranges, handling_write_ranges[1:]):
            if right[0] < left[1]:
                variant_blockers.append(
                    f"{variant}: writable handling fields overlap ({left[2]} and {right[2]})"
                )
        for start, end, label in handling_write_ranges:
            if any(
                start <= _offset_value(import_offset, "Genesys import") < end
                for import_offset in all_import_offsets
            ):
                variant_blockers.append(f"{variant}: writable field {label} overlaps a Genesys import entry")
        mass_ranges = sorted(
            (
                _offset_value(body["mass_offset"], f"{variant} mass field"),
                _offset_value(body["mass_offset"], f"{variant} mass field") + 4,
                f"RigidBody[{body['index']}].Mass",
            )
            for body in physical_mass_layout["rigid_bodies"]
        )
        for left, right in zip(mass_ranges, mass_ranges[1:]):
            if right[0] < left[1]:
                variant_blockers.append(
                    f"{variant}: writable mass fields overlap ({left[2]} and {right[2]})"
                )
        report["variants"][variant] = {
            "handling_resource_id": f"0x{identity.handling_resource.resource_id:016X}",
            "power_curve_base": f"0x{power_base:X}",
            "torque_curve_pointer": f"0x{array_pointer:X}",
            "torque_curve_count": count,
            "torque_curve_storage": {
                "raw_flags": f"0x{pointer_field.flags:02X}",
                "value_type_slots": list(pointer_field.value_type_slots),
                "storage_path": pointer_field.storage_path,
                "element_mode": "pointer_array" if array_entry_offsets and array_entry_offsets[0] >= 0 else "inline_array",
                "array_entry_offsets": [f"0x{x:X}" for x in array_entry_offsets if x >= 0],
                "count_property_offset": f"0x{count_field.offset:X}",
                "count_pointer": f"0x{pointer_field.count_pointer:X}",
            },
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
                "design_top_speed_mph": design_top_speed_mph,
                "boost_top_speed_mph": boost_top_speed_mph,
                "design_field_offset": f"0x{node['aero_base'] + aero_design.offset:X}",
                "boost_field_offset": f"0x{node['aero_base'] + aero_boost.offset:X}",
            },
            "gearboxes": gearboxes,
            "physical_resource_id": f"0x{identity.physical_definition.resource_id:016X}",
            "physical_mass_layout": physical_mass_layout,
            "write_ready": not variant_blockers,
            "write_blockers": variant_blockers,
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



def _golden_section_maximum(function, left: float, right: float) -> tuple[float, float]:
    """Return (x, f(x)) for a bounded local maximum."""
    ratio = (math.sqrt(5.0) - 1.0) / 2.0
    x1 = right - ratio * (right - left)
    x2 = left + ratio * (right - left)
    y1, y2 = function(x1), function(x2)
    for _ in range(64):
        if y1 < y2:
            left, x1, y1 = x1, x2, y2
            x2 = left + ratio * (right - left)
            y2 = function(x2)
        else:
            right, x2, y2 = x2, x1, y1
            x1 = right - ratio * (right - left)
            y1 = function(x1)
    x = (left + right) * 0.5
    return x, function(x)


def read_custom_performance_from_layout(
    layout_report: dict[str, Any],
    *,
    variant: str = "HI",
) -> dict[str, float | int]:
    """Derive the seven UI technical-sheet values from a read-only layout report.

    The current PC Genesys layout already stores torque-curve X coordinates and
    RPM scalars in RPM, torque in Nm, rigid-body masses in kg, and aerodynamic
    DesignTopSpeed in mph. Power is derived from the actual Hermite torque curve
    using HP = Nm * RPM / 7127.0. DesignTopSpeed is converted to km/h. Boost
    speed is intentionally excluded because it is the nitrous/boost ceiling.
    """
    variants = layout_report.get("variants")
    if not isinstance(variants, dict) or variant not in variants:
        raise BundleError(f"physical layout has no {variant} variant")
    data = variants[variant]
    scalars = data.get("power_curve_scalars")
    if not isinstance(scalars, dict):
        raise BundleError(f"{variant}: physical layout is missing power-curve scalars")

    def scalar_value(key: str) -> float:
        item = scalars.get(key)
        if not isinstance(item, dict) or "value" not in item:
            raise BundleError(f"{variant}: physical layout is missing Power_curve.{key}")
        value = float(item["value"])
        if not math.isfinite(value):
            raise BundleError(f"{variant}: Power_curve.{key} is not finite")
        return value

    redline_rpm = scalar_value("redline_rpm")
    peak_torque_rpm = scalar_value("peak_torque_rpm")
    peak_torque_nm = scalar_value("peak_torque_nm")

    raw_points = data.get("torque_points_raw")
    if not isinstance(raw_points, list) or len(raw_points) < 2:
        raise BundleError(f"{variant}: torque curve needs at least two readable points")

    knots: list[TorqueKnot] = []
    linear_points: list[tuple[float, float]] = []
    tangents_available = True
    for index, point in enumerate(raw_points):
        if not isinstance(point, dict):
            raise BundleError(f"{variant}: torque point {index} is malformed")
        xy = point.get("parent_xy_float2")
        if not isinstance(xy, list) or len(xy) != 2:
            raise BundleError(f"{variant}: torque point {index} has no readable XY float2")
        rpm, torque_nm = float(xy[0]), float(xy[1])
        if not math.isfinite(rpm) or not math.isfinite(torque_nm):
            raise BundleError(f"{variant}: torque point {index} contains a non-finite value")
        linear_points.append((rpm, torque_nm))

        tangent_in = point.get("tangent_in_xy_float2")
        tangent_out = point.get("tangent_out_xy_float2")
        if (
            not isinstance(tangent_in, list) or len(tangent_in) != 2
            or not isinstance(tangent_out, list) or len(tangent_out) != 2
        ):
            tangents_available = False
        else:
            ti = (float(tangent_in[0]), float(tangent_in[1]))
            to = (float(tangent_out[0]), float(tangent_out[1]))
            if (
                not all(math.isfinite(value) for value in (*ti, *to))
                or ti[0] == 0.0 or to[0] == 0.0
            ):
                tangents_available = False
            knots.append(TorqueKnot(rpm, torque_nm, ti, to))

    if any(right[0] <= left[0] for left, right in zip(linear_points, linear_points[1:])):
        raise BundleError(f"{variant}: torque-curve RPM coordinates are not strictly increasing")

    use_hermite = tangents_available and len(knots) == len(linear_points)

    def torque_at(rpm: float) -> float:
        if use_hermite:
            return _hermite_value_and_slope(tuple(knots), rpm)[0]
        if rpm <= linear_points[0][0]:
            return linear_points[0][1]
        if rpm >= linear_points[-1][0]:
            return linear_points[-1][1]
        for (x0, y0), (x1, y1) in zip(linear_points, linear_points[1:]):
            if x0 <= rpm <= x1:
                amount = (rpm - x0) / (x1 - x0)
                return y0 + (y1 - y0) * amount
        raise BundleError(f"{variant}: cannot interpolate torque at {rpm:g} RPM")

    def power_at(rpm: float) -> float:
        return torque_at(rpm) * rpm / HP_RPM_PER_NM

    best_rpm = linear_points[0][0]
    best_hp = power_at(best_rpm)
    for (left_rpm, _), (right_rpm, _) in zip(linear_points, linear_points[1:]):
        sample_count = 256
        xs = [
            left_rpm + (right_rpm - left_rpm) * index / sample_count
            for index in range(sample_count + 1)
        ]
        ys = [power_at(value) for value in xs]
        candidates = [(xs[0], ys[0]), (xs[-1], ys[-1])]
        for index in range(1, sample_count):
            if ys[index] >= ys[index - 1] and ys[index] >= ys[index + 1]:
                candidates.append(
                    _golden_section_maximum(power_at, xs[index - 1], xs[index + 1])
                )
        candidate_rpm, candidate_hp = max(candidates, key=lambda item: item[1])
        if candidate_hp > best_hp:
            best_rpm, best_hp = candidate_rpm, candidate_hp

    physical = data.get("physical_mass_layout")
    if not isinstance(physical, dict) or "total_mass_kg" not in physical:
        raise BundleError(f"{variant}: physical layout is missing total rigid-body mass")
    mass_kg = float(physical["total_mass_kg"])

    aerodynamic = data.get("aerodynamic")
    if not isinstance(aerodynamic, dict) or "design_top_speed_mph" not in aerodynamic:
        raise BundleError(f"{variant}: physical layout is missing AerodynamicBehaviour.DesignTopSpeed")
    design_speed_mph = float(aerodynamic["design_top_speed_mph"])
    top_speed_kmh = design_speed_mph * 1.609344

    result: dict[str, float | int] = {
        "power_hp": round(best_hp, 1),
        "peak_torque_nm": round(peak_torque_nm, 1),
        "peak_torque_rpm": int(round(peak_torque_rpm)),
        "peak_power_rpm": int(round(best_rpm)),
        "redline_rpm": int(round(redline_rpm)),
        "mass_kg": round(mass_kg, 1),
        "top_speed_kmh": round(top_speed_kmh, 1),
    }
    if any(
        not math.isfinite(float(value)) or float(value) <= 0
        for value in result.values()
    ):
        raise BundleError(f"{variant}: derived technical-sheet values are not all positive finite numbers")
    return result


def _offset_value(value: str, label: str) -> int:
    try:
        return int(value, 16)
    except (TypeError, ValueError) as exc:
        raise BundleError(f"{label}: missing or invalid schema-resolved offset {value!r}") from exc


def _write_f32(data: bytearray, offset: int, value: float, label: str, endian: str = "<") -> None:
    if offset < 0 or offset + 4 > len(data):
        raise BundleError(f"{label}: write offset {offset:#x} is outside Genesys chunk 0")
    if not math.isfinite(value):
        raise BundleError(f"{label}: refusing to write a non-finite float")
    struct.pack_into(endian + "f", data, offset, value)


def _write_float2(data: bytearray, offset: int, value: tuple[float, float], label: str, endian: str = "<") -> None:
    if offset < 0 or offset + 8 > len(data):
        raise BundleError(f"{label}: float2 write offset {offset:#x} is outside Genesys chunk 0")
    if not all(math.isfinite(component) for component in value):
        raise BundleError(f"{label}: refusing to write a non-finite float2")
    struct.pack_into(endian + "2f", data, offset, *value)


def _hermite_value_and_slope(
    knots: tuple[TorqueKnot, TorqueKnot, TorqueKnot],
    x: float,
) -> tuple[float, float]:
    """Evaluate the same piecewise cubic-Hermite curve used by the preview."""
    if x <= knots[0].rpm:
        knot = knots[0]
        dx = knot.tangent_out[0]
        return knot.torque_nm, knot.tangent_out[1] / dx
    if x >= knots[-1].rpm:
        knot = knots[-1]
        dx = knot.tangent_in[0]
        return knot.torque_nm, knot.tangent_in[1] / dx

    for left, right in zip(knots, knots[1:]):
        if left.rpm <= x <= right.rpm:
            h = right.rpm - left.rpm
            t = (x - left.rpm) / h
            m0 = left.tangent_out[1] / left.tangent_out[0]
            m1 = right.tangent_in[1] / right.tangent_in[0]
            h00 = 2 * t**3 - 3 * t**2 + 1
            h10 = t**3 - 2 * t**2 + t
            h01 = -2 * t**3 + 3 * t**2
            h11 = t**3 - t**2
            value = (
                h00 * left.torque_nm
                + h10 * h * m0
                + h01 * right.torque_nm
                + h11 * h * m1
            )
            dh00 = 6 * t**2 - 6 * t
            dh10 = 3 * t**2 - 4 * t + 1
            dh01 = -dh00
            dh11 = 3 * t**2 - 2 * t
            slope = (
                dh00 * left.torque_nm
                + dh10 * h * m0
                + dh01 * right.torque_nm
                + dh11 * h * m1
            ) / h
            return value, slope
    raise BundleError(f"could not evaluate Hermite curve at {x:g} RPM")


def _torque_sample_positions(
    knots: tuple[TorqueKnot, TorqueKnot, TorqueKnot],
    count: int,
) -> list[float]:
    """Preserve the donor's point count while retaining both target peak anchors."""
    if count < 3:
        raise BundleError(f"cannot serialize a torque curve with only {count} points")
    x0, x1, x2 = knots[0].rpm, knots[1].rpm, knots[2].rpm
    left_segments = round((count - 1) * (x1 - x0) / (x2 - x0))
    left_segments = max(1, min(count - 2, left_segments))
    right_segments = count - 1 - left_segments
    left = [x0 + (x1 - x0) * i / left_segments for i in range(left_segments + 1)]
    right = [x1 + (x2 - x1) * i / right_segments for i in range(1, right_segments + 1)]
    return [*left, *right]


def _close_float(actual: float, expected: float, *, abs_tol: float = 1e-3, rel_tol: float = 1e-5) -> bool:
    return abs(actual - expected) <= max(abs_tol, rel_tol * max(abs(actual), abs(expected)))


def write_custom_performance(
    hi: Bundle,
    lo: Bundle,
    spec: VehiclePerformanceSpec,
    layout_report: dict[str, Any],
    identities: dict[str, Any],
) -> dict[str, Any]:
    """Write a custom physics spec through per-vehicle HI/LO schema-resolved offsets.

    No vehicle ID, donor hash, resource offset, or rigid-body count is hard-coded.
    Layout eligibility comes from inspect_performance_layout() on the original
    source pair. The caller must pass the matching BundleIdentity objects returned
    by create_retarget_plan() before resource IDs are remapped.
    """
    spec.validate()
    if not layout_report.get("write_ready"):
        blockers = layout_report.get("write_blockers") or ["HI/LO physical layout is not write-ready"]
        raise BundleError("custom physics write refused: " + "; ".join(str(item) for item in blockers))
    if set(identities) != {"HI", "LO"}:
        raise BundleError("custom physics writer requires both HI and LO bundle identities")

    knots = build_torque_knots(spec)
    target_mph = spec.top_speed_kmh / 1.609344
    patches: dict[int, tuple[Resource, bytearray]] = {}
    originals: dict[int, tuple[Resource, bytes]] = {}
    expected_variants: dict[str, dict[str, Any]] = {}

    def buffer_for(resource: Resource) -> bytearray:
        key = id(resource)
        if key not in patches:
            original = resource.chunks[0]
            if not original:
                raise BundleError(f"resource {resource.resource_id:#018x} has no Genesys chunk 0")
            originals[key] = (resource, original)
            patches[key] = (resource, bytearray(original))
        return patches[key][1]

    for variant, bundle in (("HI", hi), ("LO", lo)):
        inspected = layout_report["variants"][variant]
        if not inspected.get("write_ready"):
            raise BundleError(
                f"{variant} physical layout is not write-ready: "
                + "; ".join(inspected.get("write_blockers", []))
            )
        identity = identities[variant]
        handling = identity.handling_resource
        physical = identity.physical_definition
        if inspected.get("handling_resource_id") != f"0x{handling.resource_id:016X}":
            raise BundleError(f"{variant}: inspected HandlingBehaviour resource does not match the selected source identity")
        if inspected.get("physical_resource_id") != f"0x{physical.resource_id:016X}":
            raise BundleError(f"{variant}: inspected RaceCarPhysicalDefinition does not match the selected source identity")
        handling_data = buffer_for(handling)
        physical_data = buffer_for(physical)

        power_fields = inspected["power_curve_scalars"]
        scalar_targets = {
            "redline_rpm": float(spec.redline_rpm),
            "peak_torque_rpm": float(spec.peak_torque_rpm),
            "start_torque_nm": float(knots[0].torque_nm),
            "redline_torque_nm": float(knots[-1].torque_nm),
            "peak_torque_nm": float(spec.peak_torque_nm),
        }
        for key, target in scalar_targets.items():
            field_info = power_fields.get(key)
            if field_info is None:
                raise BundleError(f"{variant}: missing dynamic Power_curve.{key} field")
            _write_f32(
                handling_data,
                _offset_value(field_info.get("offset"), f"{variant} Power_curve.{key}"),
                target,
                f"{variant} Power_curve.{key}",
                bundle.endian,
            )

        point_records = inspected["torque_points_raw"]
        count = inspected["torque_curve_count"]
        if len(point_records) != count:
            raise BundleError(f"{variant}: inspector point table length does not match TorqueCurveCount")
        positions = _torque_sample_positions(knots, count)
        points_expected: list[dict[str, list[float]]] = []
        for index, (point, rpm) in enumerate(zip(point_records, positions)):
            torque, slope = _hermite_value_and_slope(knots, rpm)
            if torque <= 0 or not math.isfinite(torque) or not math.isfinite(slope):
                raise BundleError(f"{variant}: generated torque point {index} is not physically valid")
            parent_xy_offset = _offset_value(point.get("parent_xy_offset"), f"{variant} point {index} XY")
            tangent_in_offset = _offset_value(point.get("tangent_in_xy_offset"), f"{variant} point {index} TangentIn.XY")
            tangent_out_offset = _offset_value(point.get("tangent_out_xy_offset"), f"{variant} point {index} TangentOut.XY")
            previous_dx = (rpm - positions[index - 1]) / 3.0 if index > 0 else None
            next_dx = (positions[index + 1] - rpm) / 3.0 if index + 1 < count else None
            dx_in = previous_dx if previous_dx is not None else next_dx
            dx_out = next_dx if next_dx is not None else previous_dx
            if dx_in is None or dx_out is None or dx_in <= 0 or dx_out <= 0:
                raise BundleError(f"{variant}: invalid tangent spacing at torque point {index}")
            tangent_in = (dx_in, slope * dx_in)
            tangent_out = (dx_out, slope * dx_out)
            _write_float2(handling_data, parent_xy_offset, (rpm, torque), f"{variant} point {index} XY", bundle.endian)
            _write_float2(handling_data, tangent_in_offset, tangent_in, f"{variant} point {index} TangentIn.XY", bundle.endian)
            _write_float2(handling_data, tangent_out_offset, tangent_out, f"{variant} point {index} TangentOut.XY", bundle.endian)
            points_expected.append({
                "xy": [rpm, torque],
                "tangent_in": list(tangent_in),
                "tangent_out": list(tangent_out),
            })

        aero = inspected["aerodynamic"]
        old_design_mph = float(aero["design_top_speed_mph"])
        old_boost_mph = float(aero["boost_top_speed_mph"])
        if old_design_mph <= 0 or old_boost_mph <= 0:
            raise BundleError(f"{variant}: donor aero speed anchors must both be positive")
        speed_scale = target_mph / old_design_mph
        new_boost_mph = old_boost_mph * speed_scale
        _write_f32(
            handling_data,
            _offset_value(aero.get("design_field_offset"), f"{variant} aerodynamic design speed"),
            target_mph,
            f"{variant} AerodynamicBehaviour.DesignTopSpeed",
            bundle.endian,
        )
        _write_f32(
            handling_data,
            _offset_value(aero.get("boost_field_offset"), f"{variant} aerodynamic boost speed"),
            new_boost_mph,
            f"{variant} AerodynamicBehaviour.BoostTopSpeed",
            bundle.endian,
        )

        gearbox_expected: list[float] = []
        for index, gearbox in enumerate(inspected["gearboxes"]):
            old_final_drive = float(gearbox["final_drive"])
            if old_final_drive <= 0:
                raise BundleError(f"{variant}: gearbox {index} final drive must be positive")
            new_final_drive = old_final_drive / speed_scale
            if not math.isfinite(new_final_drive) or not 0.05 <= new_final_drive <= 30.0:
                raise BundleError(f"{variant}: target speed produces an invalid gearbox {index} final drive")
            _write_f32(
                handling_data,
                _offset_value(gearbox.get("final_drive_offset"), f"{variant} gearbox {index} final drive"),
                new_final_drive,
                f"{variant} Gearbox[{index}].Differential",
                bundle.endian,
            )
            gearbox_expected.append(new_final_drive)

        mass_layout = inspected["physical_mass_layout"]
        original_total_mass = float(mass_layout["total_mass_kg"])
        if original_total_mass <= 0:
            raise BundleError(f"{variant}: donor rigid-body mass total must be positive")
        mass_scale = spec.mass_kg / original_total_mass
        body_expected: list[float] = []
        for body in mass_layout["rigid_bodies"]:
            old_mass = float(body["mass_kg"])
            new_mass = old_mass * mass_scale
            if old_mass <= 0 or not math.isfinite(new_mass) or new_mass <= 0:
                raise BundleError(f"{variant}: rigid body {body['index']} has an invalid mass")
            _write_f32(
                physical_data,
                _offset_value(body.get("mass_offset"), f"{variant} rigid body {body['index']} mass"),
                new_mass,
                f"{variant} RigidBody[{body['index']}].Mass",
                bundle.endian,
            )
            body_expected.append(new_mass)

        expected_variants[variant] = {
            "handling_resource_id": f"0x{handling.resource_id:016X}",
            "physical_resource_id": f"0x{physical.resource_id:016X}",
            "power_curve_scalars": scalar_targets,
            "torque_points": points_expected,
            "mass_kg": spec.mass_kg,
            "rigid_body_masses_kg": body_expected,
            "aerodynamic": {
                "design_top_speed_mph": target_mph,
                "boost_top_speed_mph": new_boost_mph,
                "speed_scale": speed_scale,
            },
            "gearbox_final_drives": gearbox_expected,
        }

    # Publish all modified chunks to the in-memory bundles together, then verify
    # every field against the exact offsets used by the writer.
    try:
        for resource, data in patches.values():
            resource.set_chunk(0, bytes(data))
        for variant, bundle in (("HI", hi), ("LO", lo)):
            identity = identities[variant]
            handling_data = identity.handling_resource.chunks[0]
            physical_data = identity.physical_definition.chunks[0]
            expected = expected_variants[variant]
            for key, target in expected["power_curve_scalars"].items():
                actual = _read_f32(
                    handling_data,
                    _offset_value(layout_report["variants"][variant]["power_curve_scalars"][key]["offset"], key),
                    f"{variant} read-back {key}",
                    bundle.endian,
                )
                if not _close_float(actual, target):
                    raise BundleError(f"{variant}: in-memory read-back mismatch for {key}: {actual} != {target}")
            for point, want in zip(layout_report["variants"][variant]["torque_points_raw"], expected["torque_points"]):
                for key, pair in (
                    ("parent_xy_offset", want["xy"]),
                    ("tangent_in_xy_offset", want["tangent_in"]),
                    ("tangent_out_xy_offset", want["tangent_out"]),
                ):
                    actual = struct.unpack_from(
                        bundle.endian + "2f",
                        handling_data,
                        _offset_value(point[key], f"{variant} read-back {key}"),
                    )
                    if not all(_close_float(a, b) for a, b in zip(actual, pair)):
                        raise BundleError(f"{variant}: in-memory read-back mismatch for torque point {point['index']} {key}")
            mass_offsets = [
                _offset_value(body["mass_offset"], f"{variant} read-back mass")
                for body in layout_report["variants"][variant]["physical_mass_layout"]["rigid_bodies"]
            ]
            actual_total_mass = sum(
                _read_f32(physical_data, offset, f"{variant} read-back rigid-body mass", bundle.endian)
                for offset in mass_offsets
            )
            if not _close_float(actual_total_mass, spec.mass_kg, abs_tol=0.02, rel_tol=1e-5):
                raise BundleError(f"{variant}: in-memory mass read-back mismatch: {actual_total_mass} != {spec.mass_kg}")
            actual_body_masses = [
                _read_f32(physical_data, offset, f"{variant} read-back body mass", bundle.endian)
                for offset in mass_offsets
            ]
            if len(actual_body_masses) != len(expected["rigid_body_masses_kg"]) or any(
                not _close_float(got, wanted, abs_tol=0.02, rel_tol=1e-5)
                for got, wanted in zip(actual_body_masses, expected["rigid_body_masses_kg"])
            ):
                raise BundleError(f"{variant}: in-memory read-back mismatch for individual rigid-body masses")
            aero_layout = layout_report["variants"][variant]["aerodynamic"]
            for key, offset_key in (
                ("design_top_speed_mph", "design_field_offset"),
                ("boost_top_speed_mph", "boost_field_offset"),
            ):
                actual = _read_f32(
                    handling_data,
                    _offset_value(aero_layout[offset_key], f"{variant} read-back {key}"),
                    f"{variant} read-back {key}",
                    bundle.endian,
                )
                if not _close_float(actual, expected["aerodynamic"][key]):
                    raise BundleError(f"{variant}: in-memory read-back mismatch for {key}")
            gearbox_layout = layout_report["variants"][variant]["gearboxes"]
            if len(gearbox_layout) != len(expected["gearbox_final_drives"]):
                raise BundleError(f"{variant}: gearbox read-back count mismatch")
            for index, (gearbox, target) in enumerate(zip(gearbox_layout, expected["gearbox_final_drives"])):
                actual = _read_f32(
                    handling_data,
                    _offset_value(gearbox["final_drive_offset"], f"{variant} read-back gearbox {index}"),
                    f"{variant} read-back gearbox {index}",
                    bundle.endian,
                )
                if not _close_float(actual, target):
                    raise BundleError(f"{variant}: in-memory read-back mismatch for gearbox {index} final drive")
    except Exception:
        for resource, original in originals.values():
            resource.set_chunk(0, original)
        raise

    return {
        "status": "written_in_memory_readback_verified",
        "algorithm": "genesys-schema-driven-inline-hermite-v1",
        "donor_fingerprint_required": False,
        "mode_independent": True,
        "specification": spec.to_dict(),
        "target_top_speed_mph": target_mph,
        "assumptions": [
            "The engine map uses the shared three-knot Hermite model; low-RPM torque is provisionally 70% of peak torque.",
            "The donor torque-point count is preserved; additional points are sampled from the same generated Hermite curve.",
            "Each existing rigid-body mass is scaled proportionally so the total equals the requested curb mass; donor mass distribution is preserved.",
            "Both detected aerodynamic speed scalars are scaled by the ratio of target speed to donor DesignTopSpeed.",
            "Every detected Gearbox.Differential scalar is scaled inversely by the same speed ratio; this is a donor-ratio-preserving estimate, not a full drivetrain simulation.",
            "Gear count, shift thresholds, transmission topology, tyre grip, downforce, 0-100 and Rollout are not changed by this writer.",
            "Only Genesys schema-resolved fields are modified; no per-vehicle fingerprint or fixed donor offset is required.",
        ],
        "variants": expected_variants,
        "write_performed": True,
    }


def verify_custom_performance_inspection(
    inspected_report: dict[str, Any],
    write_report: dict[str, Any],
) -> dict[str, Any]:
    """Verify a reopened HI/LO inspection against a prior dynamic writer report."""
    if not inspected_report.get("write_ready"):
        raise BundleError(
            "saved BNDL physics layout could not be revalidated: "
            + "; ".join(inspected_report.get("write_blockers", []))
        )
    checks: list[dict[str, Any]] = []
    for variant in ("HI", "LO"):
        actual = inspected_report["variants"][variant]
        expected = write_report["variants"][variant]
        for key, target in expected["power_curve_scalars"].items():
            value = float(actual["power_curve_scalars"][key]["value"])
            if not _close_float(value, float(target)):
                raise BundleError(f"{variant} saved BNDL read-back mismatch for {key}: {value} != {target}")
        points = actual["torque_points_raw"]
        if len(points) != len(expected["torque_points"]):
            raise BundleError(f"{variant} saved BNDL torque-curve point count changed")
        for index, (point, want) in enumerate(zip(points, expected["torque_points"])):
            pairs = (
                (point["parent_xy_float2"], want["xy"], "XY"),
                (point["tangent_in_xy_float2"], want["tangent_in"], "TangentIn"),
                (point["tangent_out_xy_float2"], want["tangent_out"], "TangentOut"),
            )
            for got, target, label in pairs:
                if got is None or len(got) != 2 or not all(_close_float(float(a), float(b)) for a, b in zip(got, target)):
                    raise BundleError(f"{variant} saved BNDL read-back mismatch at point {index} {label}")
        mass_layout = actual["physical_mass_layout"]
        mass = float(mass_layout["total_mass_kg"])
        if not _close_float(mass, float(expected["mass_kg"]), abs_tol=0.02, rel_tol=1e-5):
            raise BundleError(f"{variant} saved BNDL mass read-back mismatch: {mass} != {expected['mass_kg']}")
        actual_body_masses = [float(body["mass_kg"]) for body in mass_layout["rigid_bodies"]]
        expected_body_masses = [float(value) for value in expected["rigid_body_masses_kg"]]
        if len(actual_body_masses) != len(expected_body_masses) or any(
            not _close_float(got, wanted, abs_tol=0.02, rel_tol=1e-5)
            for got, wanted in zip(actual_body_masses, expected_body_masses)
        ):
            raise BundleError(f"{variant} saved BNDL read-back mismatch for individual rigid-body masses")
        aero = actual["aerodynamic"]
        for key in ("design_top_speed_mph", "boost_top_speed_mph"):
            if not _close_float(float(aero[key]), float(expected["aerodynamic"][key])):
                raise BundleError(f"{variant} saved BNDL read-back mismatch for aerodynamic {key}")
        gearboxes = actual["gearboxes"]
        if len(gearboxes) != len(expected["gearbox_final_drives"]):
            raise BundleError(f"{variant} saved BNDL gearbox count changed")
        for index, (gearbox, target) in enumerate(zip(gearboxes, expected["gearbox_final_drives"])):
            if not _close_float(float(gearbox["final_drive"]), float(target)):
                raise BundleError(f"{variant} saved BNDL read-back mismatch for gearbox {index} final drive")
        checks.append({
            "variant": variant,
            "status": "passed",
            "torque_points": len(points),
            "rigid_bodies": len(actual["physical_mass_layout"]["rigid_bodies"]),
            "gearboxes": len(gearboxes),
        })
    return {"status": "passed", "variants": checks}
