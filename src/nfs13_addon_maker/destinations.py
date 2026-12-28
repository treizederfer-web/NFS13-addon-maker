"""Safe destination selection for generated ADDON folders."""
from __future__ import annotations

from pathlib import Path
import re


def suggested_addon_folder_name(model: str, vehicle_id: int | str) -> str:
    """Return a filesystem-friendly default name for an ADDON folder."""
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", model.strip()).strip("_") or "VEHICLE"
    return f"ADDON_{slug}_{vehicle_id}"


def resolve_output_directory(
    output: str | Path | None,
    *,
    install_to_mods: bool = False,
    mods_directory: str | Path | None = None,
    model: str = "VEHICLE",
    vehicle_id: int | str = "NEW_ID",
) -> Path:
    """Resolve where the converter should create the final ADDON folder.

    When ``install_to_mods`` is enabled, the existing output path is used only
    for its final folder name; the actual destination becomes
    ``mods_directory / folder_name``. This makes conversion atomic at the final
    NFS13Fix discovery path and avoids a second, partially-completed copy step.
    """
    raw_output = str(output).strip() if output is not None else ""
    if install_to_mods:
        raw_mods = str(mods_directory).strip() if mods_directory is not None else ""
        if not raw_mods:
            raise ValueError("Le dossier mods de NFS13Fix doit être indiqué.")
        mods_path = Path(raw_mods).expanduser()
        folder_name = Path(raw_output).name if raw_output else suggested_addon_folder_name(model, vehicle_id)
        if folder_name in {"", ".", ".."}:
            folder_name = suggested_addon_folder_name(model, vehicle_id)
        target = mods_path / folder_name
        if target.resolve() == mods_path.resolve():
            raise ValueError("Le dossier ADDON ne peut pas être le dossier mods lui-même.")
        return target

    if not raw_output:
        raise ValueError("Choisis un dossier de sortie.")
    return Path(raw_output).expanduser()
