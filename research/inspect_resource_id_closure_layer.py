"""Walk one exact-ResourceID dependency-closure layer from a prior payload manifest.

The seed manifest contains outgoing imports from already inspected resources. This
tool extracts their previously unseen full 64-bit target ResourceIDs, scans installed
PC BNDL ResourceTables for those IDs, and reads only the matched resource payloads.

It is read-only. It does not expand unrelated resources' chunks or build a full
all-resource import graph, and it keeps the previously visited ID set to avoid cycles.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path, PurePosixPath
import sys
import zlib
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.inspect_bndl_import_graph import _read_bundle_header_and_table, _read_imports
from research.inspect_resource_graph_target_payloads import (
    _hash_chunk,
    _import_signature,
    _normalized_relative_bndl,
    _resource_id,
)

PLATFORM_NON_PC_PREFIX = "platform "


def _load_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: JSON root must be an object")
    if value.get("read_only") is not True or value.get("write_performed") is not False:
        raise ValueError(f"{path}: manifest must explicitly declare read_only=true and write_performed=false")
    if not isinstance(value.get("resource_copies"), list):
        raise ValueError(f"{path}: resource_copies must be an array")
    return value


def _seed_targets(
    seed: dict[str, Any],
) -> tuple[set[int], set[int], dict[int, list[dict[str, Any]]], dict[str, Any]]:
    """Extract unique next-layer IDs and the provenance of each incoming seed edge."""
    visited_values = seed.get("closure_visited_resource_ids")
    if visited_values is None:
        visited: set[int] = set()
        for target in seed.get("targets", []):
            if isinstance(target, dict) and target.get("resource_id") is not None:
                visited.add(_resource_id(target["resource_id"], "seed visited target"))
        for copy in seed["resource_copies"]:
            if isinstance(copy, dict) and copy.get("resource_id") is not None:
                visited.add(_resource_id(copy["resource_id"], "seed source resource"))
    else:
        if not isinstance(visited_values, list):
            raise ValueError("closure_visited_resource_ids must be an array")
        visited = {
            _resource_id(value, "closure_visited_resource_ids")
            for value in visited_values
        }

    incoming: dict[int, list[dict[str, Any]]] = {}
    total_refs = 0
    seed_source_ids: set[int] = set()
    for copy_index, copy in enumerate(seed["resource_copies"]):
        if not isinstance(copy, dict):
            raise ValueError(f"seed resource_copies[{copy_index}] must be an object")
        source_id = _resource_id(copy.get("resource_id"), f"seed copy {copy_index} resource_id")
        seed_source_ids.add(source_id)
        source_bundle = copy.get("bundle")
        if not isinstance(source_bundle, str):
            raise ValueError(f"seed copy {copy_index} lacks bundle path")
        source_type = copy.get("resource_type_id")
        imports = copy.get("outgoing_imports")
        if not isinstance(imports, list):
            raise ValueError(f"seed copy {copy_index} outgoing_imports must be an array")

        for import_index, item in enumerate(imports):
            if not isinstance(item, dict):
                raise ValueError(f"seed copy {copy_index} import {import_index} must be an object")
            target_id = _resource_id(
                item.get("target_resource_id"),
                f"seed copy {copy_index} import {import_index} target_resource_id",
            )
            total_refs += 1
            incoming.setdefault(target_id, []).append({
                "source_resource_id": f"0x{source_id:016X}",
                "source_bundle": source_bundle,
                "source_type_id": source_type,
                "import_index": item.get("import_index"),
                "raw_offset": item.get("raw_offset"),
                "offset": item.get("offset"),
            })

    discovered = set(incoming)
    already_visited = discovered & visited
    next_targets = discovered - visited
    metadata = {
        "seed_manifest_profile": seed.get("profile"),
        "seed_source_resource_id_count": len(seed_source_ids),
        "seed_import_reference_count": total_refs,
        "seed_unique_outgoing_target_ids": len(discovered),
        "seed_targets_already_visited": len(already_visited),
        "next_layer_target_ids": len(next_targets),
    }
    return next_targets, visited, incoming, metadata


def _safe_bundle_path(root: Path, relative: str) -> Path:
    normalized = _normalized_relative_bndl(relative, "discovered BNDL path")
    resolved_root = root.resolve()
    candidate = (resolved_root / Path(*PurePosixPath(normalized).parts)).resolve()
    if not candidate.is_relative_to(resolved_root):
        raise ValueError(f"BNDL path escapes root: {relative}")
    return candidate


def inspect_next_resource_id_closure_layer(
    bndl_root: Path,
    seed_manifest: dict[str, Any],
) -> dict[str, Any]:
    """Find, hash and inspect the next level of unseen full ResourceIDs."""
    if not bndl_root.is_dir():
        raise ValueError(f"BNDL root is not a directory: {bndl_root}")

    target_ids, visited, incoming, seed_metadata = _seed_targets(seed_manifest)
    if not target_ids:
        raise ValueError("seed manifest contains no unseen outgoing ResourceIDs")

    paths = sorted(
        path for path in bndl_root.rglob("*")
        if path.is_file() and path.suffix.casefold() == ".bndl"
    )
    if not paths:
        raise ValueError(f"no .BNDL files found under {bndl_root}")

    matches_by_path: dict[str, list[dict[str, Any]]] = {}
    locations_by_id: dict[int, list[dict[str, Any]]] = {}
    scan_errors: list[dict[str, str]] = []
    skipped_non_pc = 0
    resource_total = 0
    bundles_scanned = 0
    discovered_paths: list[str] = []

    # Pass 1: scan only BND2 headers and ResourceTables, keeping target matches only.
    for path in paths:
        relative = path.relative_to(bndl_root).as_posix()
        discovered_paths.append(relative)
        try:
            _endian, _compressed, resources = _read_bundle_header_and_table(path)
        except ValueError as exc:
            if str(exc).startswith(PLATFORM_NON_PC_PREFIX) and "is not PC" in str(exc):
                skipped_non_pc += 1
                continue
            scan_errors.append({"bundle": relative, "error": str(exc)})
            continue
        bundles_scanned += 1
        resource_total += len(resources)

        for resource in resources:
            resource_id = resource["resource_id"]
            if resource_id not in target_ids:
                continue
            match = {
                "bundle": relative,
                "resource_id": f"0x{resource_id:016X}",
                "type_id": f"0x{resource['resource_type_id']:X}",
                "stream": resource["stream"],
                "resource_table_index": resource["index"],
            }
            matches_by_path.setdefault(relative, []).append(match)
            locations_by_id.setdefault(resource_id, []).append(match)

    # Pass 2: reopen only BNDLs that contain one or more requested exact IDs.
    inspected_copies: list[dict[str, Any]] = []
    copy_groups: dict[int, list[dict[str, Any]]] = {}
    chunk_records_hashed = 0
    stored_bytes_hashed = 0
    uncompressed_bytes_hashed = 0
    outgoing_reference_count = 0
    outgoing_target_ids: set[int] = set()
    inspection_errors: list[dict[str, Any]] = []

    for relative in sorted(matches_by_path):
        path = _safe_bundle_path(bndl_root, relative)
        try:
            endian, compressed, resources = _read_bundle_header_and_table(path)
        except ValueError as exc:
            scan_errors.append({"bundle": relative, "error": f"second-pass read failed: {exc}"})
            continue

        for match in sorted(matches_by_path[relative], key=lambda x: x["resource_table_index"]):
            table_index = match["resource_table_index"]
            if table_index >= len(resources):
                scan_errors.append({
                    "bundle": relative,
                    "resource_id": match["resource_id"],
                    "error": f"ResourceTable index {table_index} outside {len(resources)} rows",
                })
                continue
            resource = resources[table_index]
            actual_id = resource["resource_id"]
            if actual_id not in target_ids:
                scan_errors.append({
                    "bundle": relative,
                    "resource_id": match["resource_id"],
                    "error": f"ResourceTable index {table_index} changed between passes",
                })
                continue
            if resource["resource_type_id"] != int(match["type_id"], 16):
                scan_errors.append({
                    "bundle": relative,
                    "resource_id": match["resource_id"],
                    "error": "ResourceTable type changed between passes",
                })
                continue
            if resource["stream"] != match["stream"]:
                scan_errors.append({
                    "bundle": relative,
                    "resource_id": match["resource_id"],
                    "error": "ResourceTable stream changed between passes",
                })
                continue

            chunk_summaries = []
            chunk_inspection_complete = True
            for chunk in resource["chunks"]:
                try:
                    summary = _hash_chunk(path, chunk, compressed=compressed)
                except (OSError, ValueError, zlib.error) as exc:
                    chunk_inspection_complete = False
                    inspection_errors.append({
                        "bundle": relative,
                        "resource_id": match["resource_id"],
                        "resource_table_index": table_index,
                        "chunk_index": chunk["index"],
                        "stage": "chunk_hash",
                        "error": str(exc),
                    })
                    chunk_summaries.append({
                        "index": chunk["index"],
                        "stored_size": chunk["stored_size"],
                        "uncompressed_size": chunk["uncompressed_size"],
                        "stored_sha256": None,
                        "uncompressed_sha256": None,
                        "hash_error": str(exc),
                    })
                    continue
                chunk_summaries.append(summary)
                if summary["stored_size"]:
                    chunk_records_hashed += 1
                    stored_bytes_hashed += summary["stored_size"]
                    uncompressed_bytes_hashed += summary["uncompressed_size"]

            imports_complete = True
            try:
                imports = _read_imports(path, endian, compressed, resource)
            except (OSError, ValueError, zlib.error) as exc:
                imports = []
                imports_complete = False
                inspection_errors.append({
                    "bundle": relative,
                    "resource_id": match["resource_id"],
                    "resource_table_index": table_index,
                    "stage": "outgoing_imports",
                    "error": str(exc),
                })

            outgoing_imports = []
            for item in imports:
                outgoing_id = item["target_resource_id"]
                outgoing_target_ids.add(outgoing_id)
                outgoing_reference_count += 1
                outgoing_imports.append({
                    "import_index": item["import_index"],
                    "target_resource_id": f"0x{outgoing_id:016X}",
                    "raw_offset": f"0x{item['raw_offset']:08X}",
                    "offset": f"0x{item['offset']:08X}",
                    "raw_offset_high_bit": item["raw_offset_high_bit"],
                    "padding": f"0x{item['padding']:08X}",
                })

            copy = {
                "bundle": relative,
                "resource_table_index": table_index,
                "resource_id": f"0x{actual_id:016X}",
                "resource_type_id": f"0x{resource['resource_type_id']:X}",
                "resource_flags": resource["resource_flags"],
                "stream": resource["stream"],
                "bundle_compressed": compressed,
                "import_offset": resource["import_offset"],
                "import_count": resource["import_count"],
                "chunk_inspection_complete": chunk_inspection_complete,
                "import_inspection_complete": imports_complete,
                "chunks": chunk_summaries,
                "outgoing_imports": outgoing_imports,
            }
            inspected_copies.append(copy)
            copy_groups.setdefault(actual_id, []).append(copy)

    target_records: list[dict[str, Any]] = []
    for target_id in sorted(target_ids):
        copies = copy_groups.get(target_id, [])
        matched_locations = locations_by_id.get(target_id, [])
        all_copies_inspected = bool(matched_locations) and len(copies) == len(matched_locations)
        payload_complete = all_copies_inspected and all(
            copy["chunk_inspection_complete"] for copy in copies
        )
        imports_complete = all_copies_inspected and all(
            copy["import_inspection_complete"] for copy in copies
        )

        payload_identical: bool | None = None
        if len(copies) > 1 and payload_complete:
            signatures = {
                tuple(
                    (
                        chunk["index"],
                        chunk["uncompressed_sha256"],
                        chunk["uncompressed_size"],
                    )
                    for chunk in copy["chunks"]
                )
                for copy in copies
            }
            payload_identical = len(signatures) == 1

        import_signatures = {
            tuple(_import_signature(copy["outgoing_imports"]))
            for copy in copies
        }
        import_tables_identical: bool | None = None
        if imports_complete:
            import_tables_identical = len(import_signatures) <= 1

        destinations = sorted({
            item["target_resource_id"]
            for copy in copies
            for item in copy["outgoing_imports"]
        })
        references = incoming.get(target_id, [])

        target_records.append({
            "resource_id": f"0x{target_id:016X}",
            "copy_count": len(matched_locations),
            "inspected_copy_count": len(copies),
            "all_copies_inspected": all_copies_inspected,
            "payload_inspection_complete": payload_complete,
            "import_inspection_complete": imports_complete,
            "resource_table_matches": matched_locations,
            "payload_chunks_identical_across_copies": payload_identical,
            "outgoing_import_tables_identical_across_copies": import_tables_identical,
            "outgoing_import_reference_count_across_copies": sum(
                copy["import_count"] for copy in copies
            ),
            "outgoing_import_target_resource_ids": destinations,
            "incoming_seed_reference_count": len(references),
            "incoming_seed_references": references,
        })

    missing = [row["resource_id"] for row in target_records if row["copy_count"] == 0]
    found = len(target_ids) - len(missing)
    incomplete_payload_targets = sum(
        1 for row in target_records
        if row["copy_count"] > 0 and not row["payload_inspection_complete"]
    )
    incomplete_import_targets = sum(
        1 for row in target_records
        if row["copy_count"] > 0 and not row["import_inspection_complete"]
    )
    visited_after = sorted(visited | target_ids)

    return {
        "profile": "pc-retail-resource-id-closure-inspection-v1",
        "read_only": True,
        "write_performed": False,
        "source_vehicle_id": seed_manifest.get("source_vehicle_id", 435169),
        "bndl_root": str(bndl_root),
        "seed_manifest_profile": seed_manifest.get("profile"),
        "seed_metadata": seed_metadata,
        "closure_depth": int(seed_manifest.get("closure_depth", 0)) + 1,
        "closure_visited_resource_ids": [f"0x{x:016X}" for x in visited_after],
        "discovered_bundle_paths": discovered_paths,
        "bundle_paths_opened_for_payloads": sorted(matches_by_path),
        "scan_summary": {
            "bundle_files_found": len(paths),
            "bundle_files_scanned": bundles_scanned,
            "bundle_files_skipped_non_pc": skipped_non_pc,
            "resource_table_entries_scanned": resource_total,
            "bundle_or_resource_errors": len(scan_errors),
        },
        "summary": {
            "next_layer_target_resource_ids": len(target_ids),
            "targets_found_in_resource_tables": found,
            "targets_missing_from_resource_tables": len(missing),
            "resource_table_copy_rows_inspected": len(inspected_copies),
            "bundle_files_opened_for_payloads": len(matches_by_path),
            "targets_with_incomplete_payload_inspection": incomplete_payload_targets,
            "targets_with_incomplete_import_inspection": incomplete_import_targets,
            "resource_copy_inspection_errors": len(inspection_errors),
            "nonempty_chunks_hashed": chunk_records_hashed,
            "stored_bytes_hashed": stored_bytes_hashed,
            "uncompressed_bytes_hashed": uncompressed_bytes_hashed,
            "outgoing_import_references": outgoing_reference_count,
            "unique_outgoing_import_target_ids": len(outgoing_target_ids),
            "targets_with_multiple_copies": sum(
                1 for row in target_records if row["copy_count"] > 1
            ),
            "targets_with_identical_payloads_across_copies": sum(
                1 for row in target_records if row["payload_chunks_identical_across_copies"] is True
            ),
            "targets_with_different_payloads_across_copies": sum(
                1 for row in target_records if row["payload_chunks_identical_across_copies"] is False
            ),
        },
        "missing_resource_ids": missing,
        "targets": target_records,
        "resource_copies": inspected_copies,
        "errors": scan_errors,
        "inspection_errors": inspection_errors,
        "interpretation_warning": (
            "This is one breadth-first dependency-closure layer derived from outgoing "
            "BNDL imports. Presence in a ResourceTable does not prove runtime mounting, "
            "and equal payload hashes do not prove ResourceManager precedence."
        ),
    }


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as output:
        json.dump(value, output, indent=2, ensure_ascii=False)
        output.write("\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect the next unseen layer of exact full-64-bit ResourceIDs referenced by a prior payload manifest."
    )
    parser.add_argument("--bndl-root", required=True, type=Path)
    parser.add_argument("--seed-manifest", required=True, type=Path)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("resource-id-closure-inspection-v1.json"),
    )
    args = parser.parse_args()

    try:
        seed = _load_object(args.seed_manifest)
        result = inspect_next_resource_id_closure_layer(args.bndl_root, seed)
        _write_json(args.output, result)
    except (OSError, KeyError, TypeError, ValueError, zlib.error, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2

    scan = result["scan_summary"]
    summary = result["summary"]
    print(
        f"Seed outgoing refs / unique targets / next unseen IDs: "
        f"{result['seed_metadata']['seed_import_reference_count']} / "
        f"{result['seed_metadata']['seed_unique_outgoing_target_ids']} / "
        f"{summary['next_layer_target_resource_ids']}"
    )
    print(
        f"ResourceTable scan: {scan['bundle_files_scanned']}/{scan['bundle_files_found']} BNDLs; "
        f"{scan['resource_table_entries_scanned']} rows; errors={scan['bundle_or_resource_errors']}"
    )
    print(
        f"Next-layer targets found/missing: "
        f"{summary['targets_found_in_resource_tables']}/"
        f"{summary['targets_missing_from_resource_tables']}"
    )
    print(
        f"Matched copies: {summary['resource_table_copy_rows_inspected']}; "
        f"BNDLs opened for payloads: {summary['bundle_files_opened_for_payloads']}"
    )
    print(
        f"Next outgoing refs / unique targets: "
        f"{summary['outgoing_import_references']}/"
        f"{summary['unique_outgoing_import_target_ids']}"
    )
    print(f"Manifest: {args.output.resolve()}")
    print("Read-only inspection: no BNDL files were modified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
