from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace

from . import __version__
from .addon_project import load_existing_addon
from .bndl import Bundle, BundleError, bundle_summary
from .decompiled import inspect_decompiled_vehicle
from .manifest import build_addon_manifest, build_custom_performance_metadata, write_addon_manifest
from .retarget import apply_retarget_plan, create_retarget_plan, verify_retargeted_bundle
from .performance import (
    VehicleConfigurationSpec,
    VehiclePerformanceSpec,
    VEHICLE_CLASS_VALUES,
    TRANSMISSION_VALUES,
    TIRE_PROFILE_VALUES,
    inspect_performance_layout,
    preview_custom_performance,
    write_custom_performance,
    verify_custom_performance_inspection,
    resolve_performance_resources,
)


def _int(value: str) -> int:
    try:
        return int(value, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid integer: {value}") from exc


def _print_json(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False))


def cmd_inspect_bundle(args: argparse.Namespace) -> int:
    bundle = Bundle.open(args.bundle, require_pc=not args.allow_ps3)
    report = bundle_summary(bundle)
    report["path"] = str(Path(args.bundle))
    report["file_size"] = Path(args.bundle).stat().st_size
    if args.resources:
        report["resources"] = [
            {
                "id": f"0x{r.resource_id:016X}",
                "type": f"0x{r.type_id:03X}",
                "stream": r.stream,
                "imports": r.import_count,
                "chunk_sizes": [len(x) for x in r.chunks],
            }
            for r in bundle.resources
            if args.type_id is None or r.type_id == args.type_id
        ]
    _print_json(report)
    return 0


def cmd_inspect_decompiled(args: argparse.Namespace) -> int:
    _print_json(inspect_decompiled_vehicle(args.folder))
    return 0


def cmd_inspect_performance(args: argparse.Namespace) -> int:
    hi, lo = _load_bundles(args)
    report = inspect_performance_layout(hi, lo, source_vehicle_id=args.source_vehicle_id)
    report["input_paths"] = {"HI": str(Path(args.hi)), "LO": str(Path(args.lo))}
    _print_json(report)
    return 0


def _load_bundles(args: argparse.Namespace):
    hi = Bundle.open(args.hi)
    lo = Bundle.open(args.lo)
    return hi, lo


_PERFORMANCE_ARG_KEYS = (
    "power_hp", "peak_torque_nm", "peak_torque_rpm", "peak_power_rpm",
    "redline_rpm", "mass_kg", "top_speed_kmh",
)

def _performance_spec_from_args(args: argparse.Namespace) -> VehiclePerformanceSpec | None:
    values = {key: getattr(args, key, None) for key in _PERFORMANCE_ARG_KEYS}
    supplied = {key: value for key, value in values.items() if value is not None}
    if not supplied:
        return None
    missing = [key for key, value in values.items() if value is None]
    if missing:
        raise ValueError("custom performance requires every technical field; missing: " + ", ".join(missing))
    return VehiclePerformanceSpec.from_mapping(values)


def _vehicle_configuration_from_args(args: argparse.Namespace) -> VehicleConfigurationSpec:
    configuration = VehicleConfigurationSpec(
        vehicle_class=args.vehicle_class,
        transmission=args.transmission,
        gear_count=args.gear_count,
        tire_profile=args.tire_profile,
    )
    configuration.validate()
    return configuration


def _add_vehicle_configuration_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--vehicle-class", choices=VEHICLE_CLASS_VALUES, default="inherit",
        help="ADDON category; inherit keeps the donor category",
    )
    parser.add_argument(
        "--transmission", choices=TRANSMISSION_VALUES, default="RWD",
        help="preview-only drivetrain layout",
    )
    parser.add_argument(
        "--gear-count", type=int, choices=range(4, 9), default=6,
        help="preview-only number of forward gears (4–8)",
    )
    parser.add_argument(
        "--tire-profile", choices=TIRE_PROFILE_VALUES, default="series_sport",
        help="preview-only tyre/grip family",
    )


def _add_performance_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--power-hp", type=float, default=None, help="engine peak power (single technical specification)")
    parser.add_argument("--peak-torque-nm", type=float, default=None, help="peak engine torque in Nm")
    parser.add_argument("--peak-torque-rpm", type=int, default=None, help="RPM at peak torque")
    parser.add_argument("--peak-power-rpm", type=int, default=None, help="RPM at peak power")
    parser.add_argument("--redline-rpm", type=int, default=None, help="engine redline RPM")
    parser.add_argument("--mass-kg", type=float, default=None, help="target curb mass in kg")
    parser.add_argument("--top-speed-kmh", type=float, default=None, help="target maximum speed in km/h")


def cmd_plan(args: argparse.Namespace) -> int:
    hi, lo = _load_bundles(args)
    source_id = None if args.source_vehicle_id is None else args.source_vehicle_id
    performance_spec = _performance_spec_from_args(args)
    performance_layout = (
        inspect_performance_layout(hi, lo, source_vehicle_id=source_id)
        if performance_spec is not None else None
    )
    report, id_map, _ = create_retarget_plan(
        hi,
        lo,
        args.vehicle_id,
        source_vehicle_id=source_id,
    )
    report["input_paths"] = {"HI": str(Path(args.hi)), "LO": str(Path(args.lo))}
    report["retarget_map_count"] = len(id_map)
    vehicle_configuration = _vehicle_configuration_from_args(args)
    report["vehicle_configuration_preview"] = vehicle_configuration.to_preview_dict()
    if performance_spec is not None:
        report["performance_preview"] = preview_custom_performance(performance_spec)
        report["performance_layout"] = performance_layout
        report["performance_physics_write"] = {
            "status": "not_applied_during_dry_run",
            "write_ready": bool(performance_layout and performance_layout.get("write_ready")),
            "blockers": [] if performance_layout is None else performance_layout.get("write_blockers", []),
        }
    report["output_mode"] = "dry-run; no files written"
    _print_json(report)
    return 0


def cmd_convert(args: argparse.Namespace) -> int:
    hi_path = Path(args.hi)
    lo_path = Path(args.lo)
    if not hi_path.is_file() or not lo_path.is_file():
        raise BundleError("both --hi and --lo source bundles must exist")
    hi, lo = _load_bundles(args)
    source_id = args.source_vehicle_id
    performance_spec = _performance_spec_from_args(args)
    performance_layout = (
        inspect_performance_layout(hi, lo, source_vehicle_id=source_id)
        if performance_spec is not None else None
    )
    report, id_map, identities = create_retarget_plan(
        hi,
        lo,
        args.vehicle_id,
        source_vehicle_id=source_id,
    )
    source_id = report["source_vehicle_id"]
    donor_id = args.donor_vehicle_id if args.donor_vehicle_id is not None else source_id
    vehicle_configuration = _vehicle_configuration_from_args(args)

    report["input_paths"] = {"HI": str(hi_path), "LO": str(lo_path)}
    report["retarget_map_count"] = len(id_map)
    report["vehicle_configuration_preview"] = vehicle_configuration.to_preview_dict()
    if performance_spec is not None:
        report["performance_preview"] = preview_custom_performance(performance_spec)
        report["performance_layout"] = performance_layout
        report["performance_physics_write"] = {
            "status": "not_applied_during_dry_run",
            "write_ready": bool(performance_layout and performance_layout.get("write_ready")),
            "blockers": [] if performance_layout is None else performance_layout.get("write_blockers", []),
        }

    if args.dry_run:
        report["addon_json_preview"] = build_addon_manifest(
            vehicle_id=args.vehicle_id,
            donor_vehicle_id=donor_id,
            manufacturer_id=args.manufacturer_id,
            model=args.model,
            manufacturer_name=args.manufacturer_name,
            description=args.description,
            year=args.year,
            vehicle_configuration=vehicle_configuration,
            custom_performance=build_custom_performance_metadata(
                performance_spec, vehicle_configuration
            ),
        )
        report["output_mode"] = "dry-run; no files written"
        _print_json(report)
        return 0

    output_dir = Path(args.output)
    output_exists = output_dir.exists() or output_dir.is_symlink()
    if output_exists:
        if not args.overwrite:
            raise BundleError(
                f"output directory already exists; pass --overwrite to replace this ADDON: {output_dir}"
            )
        _validate_existing_output_directory(output_dir, args.vehicle_id)

    resolved_output = output_dir.resolve()
    for source_path in (hi_path, lo_path):
        resolved_source = source_path.resolve()
        if resolved_source == resolved_output or resolved_output in resolved_source.parents:
            raise BundleError("output directory must not contain either source HI/LO BNDL")

    output_dir.parent.mkdir(parents=True, exist_ok=True)

    if performance_spec is not None:
        if performance_layout is None or not performance_layout.get("write_ready"):
            blockers = [] if performance_layout is None else performance_layout.get("write_blockers", [])
            raise BundleError(
                "Custom physics write refused: the dynamic HI/LO inspector did not validate every required field. "
                + ("; ".join(blockers) if blockers else "No write-ready physical layout was produced.")
                + " No files were written."
            )
        report["performance_physics_write"] = write_custom_performance(
            hi, lo, performance_spec, performance_layout, identities
        )

    write_stats = apply_retarget_plan(hi, lo, id_map, identities)

    manifest = build_addon_manifest(
        vehicle_id=args.vehicle_id,
        donor_vehicle_id=donor_id,
        manufacturer_id=args.manufacturer_id,
        model=args.model,
        manufacturer_name=args.manufacturer_name,
        description=args.description,
        year=args.year,
        vehicle_configuration=vehicle_configuration,
        custom_performance=build_custom_performance_metadata(
            performance_spec, vehicle_configuration
        ),
    )
    report["addon_json"] = manifest
    report["resource_write"] = write_stats
    report["overwrite"] = {
        "requested": bool(args.overwrite),
        "existing_output_replaced": output_exists,
        "strategy": "validated_complete_folder_replacement" if output_exists else "new_folder",
        "same_vehicle_id_required": True,
    }

    temp_dir = Path(tempfile.mkdtemp(prefix=output_dir.name + ".tmp_", dir=output_dir.parent))
    try:
        hi_out = temp_dir / f"VEH_{args.vehicle_id}_HI.BNDL"
        lo_out = temp_dir / f"VEH_{args.vehicle_id}_LO.BNDL"
        hi.save(hi_out, verify=True)
        lo.save(lo_out, verify=True)
        manifest["custom_performance"]["bundle_sha256"] = {
            "HI": _sha256(hi_out),
            "LO": _sha256(lo_out),
        }
        report["addon_json"] = manifest
        addon_path = write_addon_manifest(temp_dir / "addon.json", manifest)

        hi_readback = Bundle.open(hi_out)
        lo_readback = Bundle.open(lo_out)
        semantic_validation = {
            "HI": verify_retargeted_bundle(hi_readback, "HI", report, id_map),
            "LO": verify_retargeted_bundle(lo_readback, "LO", report, id_map),
        }
        if len(hi_readback.resources) != report["bundles"]["HI"]["resource_count"]:
            raise BundleError("HI resource count changed during conversion")
        if len(lo_readback.resources) != report["bundles"]["LO"]["resource_count"]:
            raise BundleError("LO resource count changed during conversion")

        if performance_spec is not None:
            saved_layout = inspect_performance_layout(
                hi_readback, lo_readback, source_vehicle_id=args.vehicle_id
            )
            report["performance_physics_readback"] = verify_custom_performance_inspection(
                saved_layout, report["performance_physics_write"]
            )

        report["output_directory"] = str(output_dir.resolve())
        report["outputs"] = {
            "HI": {"path": hi_out.name, "bytes": hi_out.stat().st_size, "sha256": _sha256(hi_out)},
            "LO": {"path": lo_out.name, "bytes": lo_out.stat().st_size, "sha256": _sha256(lo_out)},
            "addon_json": {"path": addon_path.name},
        }
        report["written"] = True
        report["validation"] = {
            "bndl_readback": "PASS",
            "semantic_retarget": "PASS",
            "resource_count_preserved": {"HI": True, "LO": True},
            "details": semantic_validation,
        }
        report_path = temp_dir / "conversion-report.json"
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        # Publish only after BNDL read-back and semantic retarget checks pass.
        _publish_output_directory(
            temp_dir, output_dir, overwrite=bool(args.overwrite), vehicle_id=args.vehicle_id
        )
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise

    _print_json(report)
    return 0




def cmd_update_addon(args: argparse.Namespace) -> int:
    """Update only the physics in an already-generated ADDON; never retarget IDs again."""
    project = load_existing_addon(args.addon_dir)
    spec = _performance_spec_from_args(args)
    if spec is None:
        raise ValueError("update-addon requires all seven custom performance fields")

    manifest = project["manifest"]
    saved_custom = project.get("custom_performance") or {}
    preview = project["report"].get("vehicle_configuration_preview", {})
    if not isinstance(preview, dict):
        preview = {}
    configuration = VehicleConfigurationSpec(
        vehicle_class=manifest.get("vehicleClass", "inherit"),
        transmission=(
            args.transmission
            if args.transmission is not None
            else saved_custom.get("transmission", preview.get("transmission", "RWD"))
        ),
        gear_count=(
            args.gear_count
            if args.gear_count is not None
            else saved_custom.get("gear_count", preview.get("gearCount", 6))
        ),
        tire_profile=(
            args.tire_profile
            if args.tire_profile is not None
            else saved_custom.get("tire_profile", preview.get("tireProfile", "series_sport"))
        ),
    )
    configuration.validate()

    root = project["directory"]
    vehicle_id = project["vehicle_id"]
    hi_path = project["hi_path"]
    lo_path = project["lo_path"]
    hi, lo = Bundle.open(hi_path), Bundle.open(lo_path)

    layout = inspect_performance_layout(hi, lo, source_vehicle_id=vehicle_id)
    if not layout.get("write_ready"):
        blockers = layout.get("write_blockers", [])
        raise BundleError(
            "Existing ADDON physics layout is not write-ready: "
            + ("; ".join(blockers) if blockers else "no valid HI/LO writer layout")
        )
    resolved_id, identities = resolve_performance_resources(hi, lo, source_vehicle_id=vehicle_id)
    if resolved_id != vehicle_id:
        raise BundleError(
            f"existing ADDON identity mismatch: addon.json vehicleId={vehicle_id}, "
            f"physical resources resolved as {resolved_id}"
        )

    write_report = write_custom_performance(hi, lo, spec, layout, identities)
    preview = preview_custom_performance(spec)

    report = dict(project["report"])
    history = list(report.get("performance_update_history", []))
    previous_spec = project.get("performance_spec")
    if previous_spec and (
        not history
        or not isinstance(history[-1], dict)
        or history[-1].get("specification") != previous_spec
    ):
        history.append({
            "source": "previous_conversion_report",
            "specification": previous_spec,
        })
    history.append({
        "source": "update_addon",
        "specification": spec.to_dict(),
    })
    report["performance_update_history"] = history
    report["vehicle_configuration_preview"] = configuration.to_preview_dict()
    report["performance_preview"] = preview
    report["performance_layout"] = layout
    report["performance_physics_write"] = write_report
    report["performance_update"] = {
        "updated_existing_addon": True,
        "vehicle_id": vehicle_id,
        "updated_custom_performance_manifest": True,
        "preserved_addon_identity": True,
        "preserved_other_files": True,
        "identity_retarget_performed": False,
    }
    report["written"] = True

    stage = Path(tempfile.mkdtemp(prefix=".nfs13-addon-update-", dir=root))
    try:
        staged_hi = stage / hi_path.name
        staged_lo = stage / lo_path.name
        staged_report = stage / "conversion-report.json"
        staged_manifest = stage / "addon.json"
        hi.save(staged_hi, verify=True)
        lo.save(staged_lo, verify=True)

        updated_manifest = dict(project["manifest"])
        updated_manifest["custom_performance"] = build_custom_performance_metadata(
            spec,
            configuration,
            bundle_sha256={
                "HI": _sha256(staged_hi),
                "LO": _sha256(staged_lo),
            },
        )
        write_addon_manifest(staged_manifest, updated_manifest)
        report["addon_json"] = updated_manifest

        hi_readback, lo_readback = Bundle.open(staged_hi), Bundle.open(staged_lo)
        saved_layout = inspect_performance_layout(
            hi_readback, lo_readback, source_vehicle_id=vehicle_id
        )
        physics_readback = verify_custom_performance_inspection(saved_layout, write_report)
        if len(hi_readback.resources) != len(hi.resources) or len(lo_readback.resources) != len(lo.resources):
            raise BundleError("resource counts changed while updating the existing ADDON")

        report["performance_physics_readback"] = physics_readback
        outputs = dict(report.get("outputs") or {})
        outputs["HI"] = {
            "path": hi_path.name,
            "bytes": staged_hi.stat().st_size,
            "sha256": _sha256(staged_hi),
        }
        outputs["LO"] = {
            "path": lo_path.name,
            "bytes": staged_lo.stat().st_size,
            "sha256": _sha256(staged_lo),
        }
        outputs["addon_json"] = {
            "path": staged_manifest.name,
            "bytes": staged_manifest.stat().st_size,
            "sha256": _sha256(staged_manifest),
        }
        report["outputs"] = outputs
        validation = dict(report.get("validation") or {})
        validation["bndl_readback"] = "PASS"
        validation["performance_physics_readback"] = "PASS"
        validation["resource_count_preserved"] = {"HI": True, "LO": True}
        report["validation"] = validation
        report["output_directory"] = str(root)
        staged_report.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        _publish_existing_addon_update(
            stage,
            root,
            (hi_path.name, lo_path.name, staged_manifest.name, staged_report.name),
        )
    except Exception:
        backup = stage / "backup"
        # Preserve rollback files if restoration itself failed.
        if not backup.is_dir() or not any(backup.iterdir()):
            shutil.rmtree(stage, ignore_errors=True)
        raise

    _print_json(report)
    return 0


def _publish_existing_addon_update(
    stage: Path,
    addon_root: Path,
    filenames: tuple[str, ...],
) -> None:
    """Replace HI/LO, manifest and report with rollback; keep unrelated assets intact."""
    backup = stage / "backup"
    backup.mkdir()
    backed_up: list[str] = []
    published: list[str] = []

    try:
        for name in filenames:
            destination = addon_root / name
            if destination.exists() or destination.is_symlink():
                if destination.is_symlink() or not destination.is_file():
                    raise BundleError(f"refusing to update non-regular ADDON file: {destination}")
                os.replace(destination, backup / name)
                backed_up.append(name)

        for name in filenames:
            source = stage / name
            if not source.is_file():
                raise BundleError(f"staged ADDON update is missing {name}")
            os.replace(source, addon_root / name)
            published.append(name)
    except Exception as exc:
        rollback_errors: list[str] = []
        for name in reversed(published):
            try:
                (addon_root / name).unlink(missing_ok=True)
            except OSError as rollback_error:
                rollback_errors.append(f"remove {name}: {rollback_error}")
        for name in reversed(backed_up):
            try:
                os.replace(backup / name, addon_root / name)
            except OSError as rollback_error:
                rollback_errors.append(f"restore {name}: {rollback_error}")
        if rollback_errors:
            raise BundleError(
                "ADDON update failed and rollback was incomplete; original files/backups are preserved at "
                f"{backup}. Details: " + "; ".join(rollback_errors)
            ) from exc
        shutil.rmtree(stage, ignore_errors=True)
        raise BundleError(f"ADDON update failed; original files were restored: {exc}") from exc

    shutil.rmtree(stage, ignore_errors=True)

def _validate_existing_output_directory(output_dir: Path, vehicle_id: int) -> None:
    """Fail closed unless the target is an Addon Maker folder for this same vehicle ID."""
    if output_dir.is_symlink():
        raise BundleError(f"refusing to replace a symlink destination: {output_dir}")
    if not output_dir.is_dir():
        raise BundleError(f"overwrite target is not a directory: {output_dir}")

    manifest_path = output_dir / "addon.json"
    if not manifest_path.is_file():
        raise BundleError(
            "overwrite is allowed only for an existing Addon Maker folder containing addon.json"
        )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BundleError(f"cannot validate existing ADDON manifest: {manifest_path}") from exc
    if not isinstance(manifest, dict) or manifest.get("vehicleId") != vehicle_id:
        raise BundleError(
            "existing ADDON vehicleId does not match the requested vehicleId; "
            "choose its original ID or a new output folder"
        )

    for variant in ("HI", "LO"):
        expected = output_dir / f"VEH_{vehicle_id}_{variant}.BNDL"
        if not expected.is_file():
            raise BundleError(
                f"overwrite target is missing the expected {variant} bundle: {expected.name}"
            )


def _publish_output_directory(
    temp_dir: Path, output_dir: Path, *, overwrite: bool, vehicle_id: int
) -> bool:
    """Publish a verified folder, optionally swapping out a validated previous ADDON."""
    output_exists = output_dir.exists() or output_dir.is_symlink()
    if not output_exists:
        os.replace(temp_dir, output_dir)
        return False

    if not overwrite:
        raise BundleError(f"output directory appeared during conversion; refusing to overwrite: {output_dir}")
    _validate_existing_output_directory(output_dir, vehicle_id)

    backup_dir = Path(tempfile.mkdtemp(prefix=output_dir.name + ".backup_", dir=output_dir.parent))
    backup_dir.rmdir()
    os.replace(output_dir, backup_dir)
    try:
        os.replace(temp_dir, output_dir)
    except Exception:
        try:
            os.replace(backup_dir, output_dir)
        except OSError as restore_error:
            raise BundleError(
                f"new ADDON publish failed and rollback could not restore the previous folder; "
                f"the previous folder is preserved at: {backup_dir}"
            ) from restore_error
        raise

    try:
        shutil.rmtree(backup_dir)
    except OSError as cleanup_error:
        print(
            f"WARNING: new ADDON is installed, but the previous backup could not be removed: "
            f"{backup_dir} ({cleanup_error})",
            file=sys.stderr,
        )
    return True


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nfs13-addon-maker",
        description="Inspect and convert retail PC MW2012 REPLACE vehicle bundles into NFS13Fix ADDON folders.",
    )
    parser.add_argument("--version", action="version", version=f"NFS13 Addon Maker {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    inspect = sub.add_parser("inspect-bundle", help="inspect a PC BND2 bundle without changing it")
    inspect.add_argument("bundle")
    inspect.add_argument("--allow-ps3", action="store_true", help="inspect PS3 metadata (conversion remains PC-only)")
    inspect.add_argument("--resources", action="store_true", help="include every resource entry")
    inspect.add_argument("--type-id", type=_int, help="filter --resources by resource type, e.g. 0x15")
    inspect.set_defaults(func=cmd_inspect_bundle)

    inventory = sub.add_parser("inspect-decompiled", help="inventory a decompiled VEH_*_HI/LO folder")
    inventory.add_argument("folder")
    inventory.set_defaults(func=cmd_inspect_decompiled)

    performance_inspect = sub.add_parser(
        "inspect-performance",
        help="read-only probe of engine, torque-curve, gearbox, aero and rigid-body mass layouts",
    )
    performance_inspect.add_argument("--hi", required=True, help="source REPLACE VEH_*_HI.BNDL")
    performance_inspect.add_argument("--lo", required=True, help="source REPLACE VEH_*_LO.BNDL")
    performance_inspect.add_argument("--source-vehicle-id", type=_int, default=None, help="source ID; auto-detected if omitted")
    performance_inspect.set_defaults(func=cmd_inspect_performance)

    plan = sub.add_parser("plan", help="dry-run the verified V4 identity retarget profile")
    plan.add_argument("--hi", required=True)
    plan.add_argument("--lo", required=True)
    plan.add_argument("--source-vehicle-id", type=_int, default=None, help="original/replaced vehicle ID; auto-detected if omitted")
    plan.add_argument("--vehicle-id", type=_int, required=True, help="new ADDON uint32 vehicle ID")
    _add_performance_arguments(plan)
    _add_vehicle_configuration_arguments(plan)
    plan.set_defaults(func=cmd_plan)

    convert = sub.add_parser("convert", help="write new HI/LO BNDLs, addon.json and conversion report")
    convert.add_argument("--hi", required=True, help="source REPLACE VEH_*_HI.BNDL")
    convert.add_argument("--lo", required=True, help="source REPLACE VEH_*_LO.BNDL")
    convert.add_argument("--source-vehicle-id", type=_int, default=None, help="original/replaced vehicle ID; auto-detected if omitted")
    convert.add_argument("--vehicle-id", type=_int, required=True, help="new ADDON vehicle ID")
    convert.add_argument("--donor-vehicle-id", type=_int, default=None, help="NFS13Fix fallback donor ID; defaults to source ID")
    convert.add_argument("--manufacturer-id", type=_int, required=True)
    convert.add_argument("--manufacturer-name", default=None, help="omit for a native manufacturer ID")
    convert.add_argument("--model", required=True)
    convert.add_argument("--description", default=None)
    convert.add_argument("--year", type=int, default=None)
    _add_performance_arguments(convert)
    _add_vehicle_configuration_arguments(convert)
    convert.add_argument("--output", required=True, help="ADDON output folder")
    convert.add_argument(
        "--overwrite",
        action="store_true",
        help="replace a validated existing Addon Maker folder for the same vehicle ID",
    )
    convert.add_argument("--dry-run", action="store_true", help="analyse only; do not write files")
    convert.set_defaults(func=cmd_convert)

    update_addon = sub.add_parser(
        "update-addon",
        help="update the technical-sheet physics in an existing Addon Maker folder without retargeting its identity",
    )
    update_addon.add_argument("--addon-dir", required=True, help="existing ADDON folder containing addon.json and HI/LO BNDLs")
    _add_performance_arguments(update_addon)
    update_addon.add_argument("--transmission", choices=TRANSMISSION_VALUES, default=None)
    update_addon.add_argument("--gear-count", type=int, choices=range(4, 9), default=None)
    update_addon.add_argument("--tire-profile", choices=TIRE_PROFILE_VALUES, default=None)
    update_addon.set_defaults(func=cmd_update_addon)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (BundleError, ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
