"""addon.json generation compatible with NFS13Fix's dynamic registry."""
from __future__ import annotations

import json
from pathlib import Path

from .performance import VehicleConfigurationSpec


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
) -> dict[str, Any]:
    for key, value in (("vehicleId", vehicle_id), ("donorVehicleId", donor_vehicle_id), ("manufacturerId", manufacturer_id)):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0 or value > 0xFFFFFFFF:
            raise ValueError(f"{key} must be a positive uint32")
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
        # Only the identity category belongs in addon.json. Drivetrain/gearing/tyres
        # stay in the JSON report until a validated BNDL writer can apply them.
        manifest["vehicleClass"] = vehicle_configuration.vehicle_class
    return manifest


def write_addon_manifest(path: str | Path, manifest: dict[str, Any]) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return output
