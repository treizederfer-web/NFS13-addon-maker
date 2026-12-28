"""Helpers for reopening and validating an existing generated ADDON folder."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .bndl import BundleError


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
        if isinstance(candidate, dict) and {
            "power_hp", "peak_torque_nm", "peak_torque_rpm", "peak_power_rpm",
            "redline_rpm", "mass_kg", "top_speed_kmh",
        }.issubset(candidate):
            return {
                "power_hp": candidate["power_hp"],
                "peak_torque_nm": candidate["peak_torque_nm"],
                "peak_torque_rpm": candidate["peak_torque_rpm"],
                "peak_power_rpm": candidate["peak_power_rpm"],
                "redline_rpm": candidate["redline_rpm"],
                "mass_kg": candidate["mass_kg"],
                "top_speed_kmh": candidate["top_speed_kmh"],
            }
    return None


def load_existing_addon(folder: str | Path) -> dict[str, Any]:
    """Load the manifest/report and validate the expected HI/LO pair.

    The report is optional to allow reopening older Addon Maker outputs. A
    previous technical sheet is returned when one was saved by the converter.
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
    return {
        "directory": root,
        "vehicle_id": vehicle_id,
        "manifest": manifest,
        "report": report,
        "hi_path": bundles["HI"],
        "lo_path": bundles["LO"],
        "performance_spec": _performance_spec_from_report(report),
        "has_conversion_report": bool(report),
    }
