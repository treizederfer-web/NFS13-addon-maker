"""addon.json generation compatible with NFS13Fix's dynamic registry."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .performance import VehicleConfigurationSpec, VehiclePerformanceSpec


def build_addon_manifest(
    *,
    vehicle_id: int,
    donor_vehicle_id: int,
    manufacturer_id: int,
    model: str,
    manufacturer_name: str | None = None,
    description: str | None = None,
    year: int | None = None,
    vehicle_configuration: VehicleConfigurationSpec | None = None,
    custom_performance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    for key, value in (("vehicleId", vehicle_id), ("donorVehicleId", donor_vehicle_id), ("manufacturerId", manufacturer_id)):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0 or value > 0xFFFFFFFF:
            raise ValueError(f"{key} must be a positive uint32")
    # NFS13Fix's EasyDrive child selector parses the decimal VehicleId as a
    # signed 32-bit integer. The inclusive INT32_MAX boundary is valid;
    # donorVehicleId and manufacturerId remain ordinary positive uint32 values.
    if vehicle_id > 0x7FFFFFFF:
        raise ValueError("vehicleId must not exceed EasyDrive's signed 32-bit maximum (2147483647)")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("model must be a non-empty string")
    if manufacturer_name is not None and (not isinstance(manufacturer_name, str) or not manufacturer_name.strip()):
        raise ValueError("manufacturerName must be omitted or a non-empty string")
    if description is not None and not isinstance(description, str):
        raise ValueError("description must be a string")
    manifest: dict[str, Any] = {
        "vehicleId": vehicle_id,
        "donorVehicleId": donor_vehicle_id,
        "manufacturerId": manufacturer_id,
        "model": model.strip(),
    }
    if manufacturer_name is not None:
        manifest["manufacturerName"] = manufacturer_name.strip()
    if description and description.strip():
        manifest["description"] = description.strip()
    if year is not None:
        if isinstance(year, bool) or not isinstance(year, int) or year < 1885 or year > 2200:
            raise ValueError("year must be an integer between 1885 and 2200")
        manifest["year"] = year
    if vehicle_configuration is not None:
        vehicle_configuration.validate()
        # Only the identity category belongs in vehicleClass. The additional
        # configuration values are persisted as user-entered metadata below;
        # they remain preview-only and are not written to the BNDL.
        manifest["vehicleClass"] = vehicle_configuration.vehicle_class
    if custom_performance is not None:
        manifest["custom_performance"] = dict(custom_performance)
    return manifest



CUSTOM_PERFORMANCE_FIELDS = (
    "power_hp",
    "peak_torque_nm",
    "peak_torque_rpm",
    "peak_power_rpm",
    "redline_rpm",
    "mass_kg",
    "top_speed_kmh",
)


def build_custom_performance_metadata(
    performance_spec: VehiclePerformanceSpec | None,
    vehicle_configuration: VehicleConfigurationSpec,
    *,
    bundle_sha256: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build the complete, reopenable technical-sheet/configuration manifest block."""
    vehicle_configuration.validate()
    values = (
        {key: getattr(performance_spec, key) for key in CUSTOM_PERFORMANCE_FIELDS}
        if performance_spec is not None
        else {key: None for key in CUSTOM_PERFORMANCE_FIELDS}
    )
    metadata: dict[str, Any] = {
        **values,
        "transmission": vehicle_configuration.transmission,
        "gear_count": vehicle_configuration.gear_count,
        "tire_profile": vehicle_configuration.tire_profile,
        "metadata_version": 1,
    }
    if bundle_sha256 is not None:
        if set(bundle_sha256) != {"HI", "LO"} or any(
            not isinstance(value, str) or len(value) != 64
            or any(character not in "0123456789abcdef" for character in value.lower())
            for value in bundle_sha256.values()
        ):
            raise ValueError("bundle_sha256 must contain 64-character HI and LO SHA-256 values")
        metadata["bundle_sha256"] = {
            "HI": bundle_sha256["HI"].lower(),
            "LO": bundle_sha256["LO"].lower(),
        }
    return metadata


def write_addon_manifest(path: str | Path, manifest: dict[str, Any]) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return output
