"""Read-only cross-BNDL resolver for UniqueId values found in identity reports.

This tool inventories resource table entries only. It does not inflate chunks,
follow imports, infer ownership, or modify any source bundle. A low32 match is
a candidate lookup; all full 64-bit resource IDs, types, streams and bundle
paths are preserved so ambiguous matches remain visible.
"""
from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path
from typing import Any

MAGIC = b"bnd2"
VERSION = 5
PLATFORM_PC = 1
ENTRY_SIZE = 0x48
HEADER_SIZE = 0x70
MAX_RESOURCES = 100_000


def _load_report_references(report_paths: list[Path]) -> tuple[dict[int, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Collect nonzero, non-own UniqueId values and their schema provenance."""
    uses: dict[int, list[dict[str, Any]]] = {}
    report_info: list[dict[str, Any]] = []

    for report_path in report_paths:
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"cannot read identity report {report_path}: {exc}") from exc

        report_info.append({
            "path": str(report_path),
            "source_vehicle_id": report.get("source_vehicle_id"),
            "profile": report.get("profile"),
        })
        variants = report.get("variants")
        if not isinstance(variants, dict):
            raise ValueError(f"{report_path}: missing variants object")

        for variant_name, variant in variants.items():
            for obj in variant.get("objects", []):
                owner_id = obj.get("resource_id")
                owner_schema = obj.get("root_schema")
                for field in obj.get("unique_id_fields", []):
                    if field.get("is_resource_own_id"):
                        continue
                    value = field.get("value")
                    if not isinstance(value, int) or value <= 0 or value > 0xFFFFFFFF:
                        continue
                    uses.setdefault(value, []).append({
                        "report": report_path.name,
                        "source_vehicle_id": report.get("source_vehicle_id"),
                        "variant": variant_name,
                        "owner_resource_id": owner_id,
                        "owner_schema": owner_schema,
                        "schema": field.get("schema"),
                        "schema_path": field.get("schema_path", []),
                        "field_hash": field.get("field_hash"),
                        "field_index": field.get("field_index"),
                        "array_index": field.get("array_index"),
                        "array_count": field.get("array_count"),
                        "storage_path": field.get("storage_path"),
                        "absolute_chunk_offset": field.get("absolute_chunk_offset"),
                    })

    return uses, report_info


def _read_bundle_resource_table(
    path: Path,
    relative_path: str,
    wanted_low32: set[int],
) -> tuple[dict[int, list[dict[str, Any]]], int, str]:
    """Read only the BND2 header and resource table; no resource chunks are read."""
    file_size = path.stat().st_size
    with path.open("rb") as handle:
        header = handle.read(HEADER_SIZE)
        if len(header) < HEADER_SIZE or header[:4] != MAGIC:
            raise ValueError("missing or truncated BND2 header")

        candidates: list[tuple[str, int, int]] = []
        for endian in ("<", ">"):
            version, platform = struct.unpack_from(endian + "HH", header, 4)
            if version == VERSION and platform in (PLATFORM_PC, 2):
                candidates.append((endian, version, platform))
        if len(candidates) != 1:
            raise ValueError("unsupported or ambiguous BND2 version/platform")
        endian, _version, platform = candidates[0]
        if platform != PLATFORM_PC:
            raise ValueError(f"platform {platform} is not PC")

        _debug_offset, resource_count, entry_offset = struct.unpack_from(
            endian + "III", header, 8
        )
        if resource_count > MAX_RESOURCES:
            raise ValueError(f"resource count {resource_count} exceeds safety limit")
        if entry_offset < HEADER_SIZE:
            raise ValueError(f"resource table offset {entry_offset:#x} is invalid")
        table_size = resource_count * ENTRY_SIZE
        table_end = entry_offset + table_size
        if table_end > file_size:
            raise ValueError(
                f"resource table [{entry_offset:#x}, {table_end:#x}) "
                f"extends beyond file size {file_size:#x}"
            )

        handle.seek(entry_offset)
        table = handle.read(table_size)
        if len(table) != table_size:
            raise ValueError("truncated resource table")

    matches: dict[int, list[dict[str, Any]]] = {}
    for index in range(resource_count):
        offset = index * ENTRY_SIZE
        resource_id = struct.unpack_from(endian + "Q", table, offset)[0]
        low32 = resource_id & 0xFFFFFFFF
        if low32 not in wanted_low32:
            continue
        type_id = struct.unpack_from(endian + "I", table, offset + 0x3C)[0]
        stream = table[offset + 0x43]
        matches.setdefault(low32, []).append({
            "bundle": relative_path,
            "resource_id": f"0x{resource_id:016X}",
            "resource_low32": f"0x{low32:08X}",
            "type_id": f"0x{type_id:X}",
            "stream": stream,
            "resource_table_index": index,
        })

    return matches, resource_count, endian


def scan_resource_tables(
    bndl_root: Path,
    wanted_low32: set[int],
) -> tuple[dict[int, list[dict[str, Any]]], dict[str, Any]]:
    """Scan all .BNDL resource tables under root, retaining only requested keys."""
    if not bndl_root.is_dir():
        raise ValueError(f"BNDL root is not a directory: {bndl_root}")

    paths = sorted(
        path for path in bndl_root.rglob("*")
        if path.is_file() and path.suffix.upper() == ".BNDL"
    )
    if not paths:
        raise ValueError(f"no .BNDL files found under {bndl_root}")

    all_matches: dict[int, list[dict[str, Any]]] = {}
    total_resources = 0
    scanned = 0
    skipped_non_pc = 0
    errors: list[dict[str, str]] = []

    for path in paths:
        relative = path.relative_to(bndl_root).as_posix()
        try:
            matches, resource_count, _endian = _read_bundle_resource_table(
                path, relative, wanted_low32
            )
        except ValueError as exc:
            if str(exc).startswith("platform ") and "is not PC" in str(exc):
                skipped_non_pc += 1
                continue
            errors.append({"bundle": relative, "error": str(exc)})
            continue
        except OSError as exc:
            errors.append({"bundle": relative, "error": str(exc)})
            continue

        scanned += 1
        total_resources += resource_count
        for low32, entries in matches.items():
            all_matches.setdefault(low32, []).extend(entries)

    return all_matches, {
        "bundle_files_found": len(paths),
        "bundle_files_scanned": scanned,
        "bundle_files_skipped_non_pc": skipped_non_pc,
        "bundle_files_with_errors": len(errors),
        "resource_entries_scanned": total_resources,
        "scan_errors": errors,
    }


def build_catalog(report_paths: list[Path], bndl_root: Path) -> dict[str, Any]:
    uses, report_info = _load_report_references(report_paths)
    candidates, scan_summary = scan_resource_tables(bndl_root, set(uses))

    references: list[dict[str, Any]] = []
    values_with_candidates = 0
    values_with_unique_full_ids = 0
    ambiguous_full_ids = 0

    for value in sorted(uses):
        entries = candidates.get(value, [])
        full_ids = sorted({entry["resource_id"] for entry in entries})
        if entries:
            values_with_candidates += 1
        if len(full_ids) == 1:
            values_with_unique_full_ids += 1
        elif len(full_ids) > 1:
            ambiguous_full_ids += 1
        references.append({
            "value": f"0x{value:08X}",
            "uses": uses[value],
            "candidate_resource_entries": entries,
            "distinct_full_resource_ids": full_ids,
            "candidate_type_ids": sorted({entry["type_id"] for entry in entries}),
        })

    return {
        "profile": "pc-retail-cross-bndl-unique-id-reference-catalog-v1",
        "read_only": True,
        "scan_method": (
            "BND2 header and resource table only; compressed/uncompressed resource "
            "chunks are not read or inflated"
        ),
        "warning": (
            "A low32 match is a candidate reference only. Preserve and inspect "
            "the full 64-bit ResourceID, type, stream and every matching bundle. "
            "This tool does not infer field semantics, ownership or rewrite authority."
        ),
        "bndl_root": str(bndl_root),
        "source_reports": report_info,
        "summary": {
            **{key: value for key, value in scan_summary.items() if key != "scan_errors"},
            "unique_nonzero_referenced_values": len(uses),
            "values_with_resource_candidates": values_with_candidates,
            "values_without_resource_candidates": len(uses) - values_with_candidates,
            "values_with_one_distinct_full_resource_id": values_with_unique_full_ids,
            "values_with_ambiguous_full_resource_ids": ambiguous_full_ids,
        },
        "scan_errors": scan_summary["scan_errors"],
        "references": references,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Resolve reported UniqueId values against PC Chameleon BNDL resource tables."
    )
    parser.add_argument(
        "--report",
        action="append",
        required=True,
        type=Path,
        help="Identity report JSON; repeat to compare multiple vehicles.",
    )
    parser.add_argument(
        "--bndl-root",
        required=True,
        type=Path,
        help="Game or extracted folder recursively containing PC .BNDL files.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("identity-reference-catalog-v1.json"),
        help="Output JSON path (default: identity-reference-catalog-v1.json).",
    )
    args = parser.parse_args()

    try:
        result = build_catalog(args.report, args.bndl_root)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    summary = result["summary"]
    print(f"Cross-BNDL reference catalog written: {args.output.resolve()}")
    print(f"Bundles scanned: {summary['bundle_files_scanned']}/{summary['bundle_files_found']}")
    print(f"Resource table entries scanned: {summary['resource_entries_scanned']}")
    print(
        "Referenced values with resource candidates: "
        f"{summary['values_with_resource_candidates']}/"
        f"{summary['unique_nonzero_referenced_values']}"
    )
    print(
        "Ambiguous values (multiple full ResourceIDs): "
        f"{summary['values_with_ambiguous_full_resource_ids']}"
    )
    if summary["bundle_files_with_errors"]:
        print(f"Bundle tables skipped due to errors: {summary['bundle_files_with_errors']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
