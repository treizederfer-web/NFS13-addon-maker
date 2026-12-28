"""Helpers for reopening and validating an existing generated ADDON folder."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from .bndl import Bundle, BundleError
from .performance import inspect_performance_layout, read_custom_performance_from_layout


PERFORMANCE_FIELDS = (
    "power_hp",
    "peak_torque_nm",
    "peak_torque_rpm",
    "peak_power_rpm",
    "redline_rpm",
    "mass_kg",
    "top_speed_kmh",
)


def _read_json_object(path: Path, label: str, *, optional: bool = False) -> dict[str, Any]:
    if not path.exists():
        if optional:
            return {}
        raise BundleError(f"existing ADDON is missing {label}: {path.name}")
    if path.is_symlink() or not path.is_file():
        raise BundleError(f"existing ADDON {label} is not a regular file: {path.name}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BundleError(f"cannot read existing ADDON {label}: {path}") from exc
    if not isinstance(value, dict):
        raise BundleError(f"existing ADDON {label} must contain a JSON object")
    return value


def _performance_spec_from_mapping(candidate: Any) -> dict[str, Any] | None:
    if not isinstance(candidate, dict) or not set(PERFORMANCE_FIELDS).issubset(candidate):
        return None
    values: dict[str, Any] = {}
    try:
        for key in PERFORMANCE_FIELDS:
            value = candidate[key]
            if isinstance(value, bool) or value is None:
                return None
            number = float(value)
            if not math.isfinite(number) or number <= 0:
                return None
            values[key] = int(round(number)) if key.endswith("_rpm") else number
    except (TypeError, ValueError, OverflowError):
        return None
    return values


def _performance_spec_from_report(report: dict[str, Any]) -> dict[str, Any] | None:
    candidates: list[Any] = []
    write = report.get("performance_physics_write")
    if isinstance(write, dict):
        candidates.append(write.get("specification"))
    preview = report.get("performance_preview")
    if isinstance(preview, dict):
        candidates.append(preview.get("specification"))
    history = report.get("performance_update_history")
    if isinstance(history, list):
        candidates.extend(
            item.get("specification")
            for item in reversed(history)
            if isinstance(item, dict)
        )
    for candidate in candidates:
        values = _performance_spec_from_mapping(candidate)
        if values is not None:
            return values
    return None


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _manifest_vehicle_configuration(
    manifest: dict[str, Any],
    report: dict[str, Any],
    custom_performance: dict[str, Any] | None,
) -> dict[str, Any]:
    preview = report.get("vehicle_configuration_preview")
    preview = preview if isinstance(preview, dict) else {}
    custom = custom_performance if isinstance(custom_performance, dict) else {}

    transmission = custom.get("transmission", preview.get("transmission", "RWD"))
    gear_count = custom.get("gear_count", preview.get("gearCount", 6))
    tire_profile = custom.get("tire_profile", preview.get("tireProfile", "series_sport"))

    if transmission not in ("RWD", "AWD", "FWD"):
        transmission = "RWD"
    if isinstance(gear_count, bool) or not isinstance(gear_count, int) or not 4 <= gear_count <= 8:
        gear_count = 6
    if tire_profile not in ("series_sport", "super_sport", "hypercar_track"):
        tire_profile = "series_sport"

    return {
        "vehicle_class": manifest.get("vehicleClass", "inherit"),
        "transmission": transmission,
        "gear_count": gear_count,
        "tire_profile": tire_profile,
    }


def _inspect_saved_bundle_performance(
    hi_path: Path,
    lo_path: Path,
    vehicle_id: int,
) -> tuple[dict[str, Any] | None, str | None]:
    """Read the present HI/LO physics with the same schema-driven read-only inspector."""
    try:
        hi = Bundle.open(hi_path)
        lo = Bundle.open(lo_path)
        layout = inspect_performance_layout(hi, lo, source_vehicle_id=vehicle_id)
        # Read values from HI. LO is opened and walked too, so the schema/resource
        # relationship is checked against the paired variant before displaying values.
        values = read_custom_performance_from_layout(layout, variant="HI")
        return values, None
    except Exception as exc:
        return None, str(exc)


def load_existing_addon(folder: str | Path) -> dict[str, Any]:
    """Load an ADDON and restore its technical sheet safely.

    A complete custom_performance block is authoritative only while the saved
    HI/LO SHA-256 fingerprints still match. If the manifest is old, incomplete,
    lacks fingerprints, or either BNDL changed externally, the present physical
    values are re-read with the schema-driven inspector. No BNDL is modified.
    """
    root = Path(folder).expanduser()
    if root.is_symlink() or not root.is_dir():
        raise BundleError(f"existing ADDON must be a regular directory: {root}")
    root = root.resolve()

    manifest = _read_json_object(root / "addon.json", "manifest")
    vehicle_id = manifest.get("vehicleId")
    if isinstance(vehicle_id, bool) or not isinstance(vehicle_id, int) or not 0 < vehicle_id <= 0xFFFFFFFF:
        raise BundleError("existing ADDON addon.json has an invalid vehicleId")

    bundles: dict[str, Path] = {}
    for variant in ("HI", "LO"):
        path = root / f"VEH_{vehicle_id}_{variant}.BNDL"
        if path.is_symlink() or not path.is_file():
            raise BundleError(f"existing ADDON is missing a regular {variant} bundle: {path.name}")
        bundles[variant] = path

    report = _read_json_object(root / "conversion-report.json", "conversion report", optional=True)
    custom_value = manifest.get("custom_performance")
    custom_performance = custom_value if isinstance(custom_value, dict) else None
    metadata_spec = _performance_spec_from_mapping(custom_performance)
    saved_hashes = custom_performance.get("bundle_sha256") if custom_performance else None
    current_hashes: dict[str, str] | None = None
    hashes_match = False

    if isinstance(saved_hashes, dict) and set(saved_hashes) == {"HI", "LO"}:
        current_hashes = {
            "HI": _sha256_file(bundles["HI"]),
            "LO": _sha256_file(bundles["LO"]),
        }
        hashes_match = all(
            isinstance(saved_hashes.get(variant), str)
            and saved_hashes[variant].lower() == current_hashes[variant]
            for variant in ("HI", "LO")
        )

    if metadata_spec is not None and hashes_match:
        performance_spec = metadata_spec
        performance_source = "addon.json"
        performance_error = None
    else:
        performance_spec, performance_error = _inspect_saved_bundle_performance(
            bundles["HI"], bundles["LO"], vehicle_id
        )
        performance_source = "HI/LO BNDL" if performance_spec is not None else "unavailable"

        # Legacy outputs did not store BNDL hashes or custom_performance. Keep
        # their conversion report as a last-resort compatibility fallback only
        # when the actual bundle inspector could not read a technical sheet.
        if (
            performance_spec is None
            and custom_performance is None
            and performance_error
        ):
            legacy_spec = _performance_spec_from_report(report)
            if legacy_spec is not None:
                performance_spec = legacy_spec
                performance_source = "conversion-report.json (legacy)"
    
    return {
        "directory": root,
        "vehicle_id": vehicle_id,
        "manifest": manifest,
        "report": report,
        "hi_path": bundles["HI"],
        "lo_path": bundles["LO"],
        "custom_performance": custom_performance,
        "performance_spec": performance_spec,
        "performance_source": performance_source,
        "performance_fallback_error": performance_error,
        "bundle_hashes_match": hashes_match,
        "current_bundle_sha256": current_hashes,
        "vehicle_configuration": _manifest_vehicle_configuration(
            manifest, report, custom_performance
        ),
        "has_conversion_report": bool(report),
    }
