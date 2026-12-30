"""Inspect the complete installed-PC BNDL ResourceID import closure in one pass.

The tool builds one compact ResourceTable index for the installed root, then walks
outgoing imports breadth-first. It never rescans all 2,068+ BNDL tables for each
closure layer; only bundles containing newly discovered targets are reopened to
hash those target chunks and inspect their import tables.

Read-only: no BNDL is modified. Exact full 64-bit ResourceIDs are used throughout.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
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
from research.inspect_resource_id_closure_layer import _safe_bundle_path, _seed_targets

PLATFORM_NON_PC_PREFIX = "platform "


def _load_seed(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read seed manifest {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("seed manifest root must be an object")
    if value.get("read_only") is not True or value.get("write_performed") is not False:
        raise ValueError("seed manifest must declare read_only=true and write_performed=false")
    if not isinstance(value.get("resource_copies"), list):
        raise ValueError("seed manifest resource_copies must be an array")
    return value


def _build_resource_table_index(
    bndl_root: Path,
) -> tuple[dict[int, list[dict[str, Any]]], list[str], dict[str, Any], list[dict[str, str]]]:
    """Read each PC BNDL ResourceTable exactly once; retain compact target locators."""
    paths = sorted(
        path for path in bndl_root.rglob("*")
        if path.is_file() and path.suffix.casefold() == ".bndl"
    )
    if not paths:
        raise ValueError(f"no .BNDL files found under {bndl_root}")

    index: dict[int, list[dict[str, Any]]] = defaultdict(list)
    discovered_paths: list[str] = []
    errors: list[dict[str, str]] = []
    skipped_non_pc = 0
    bundles_scanned = 0
    resource_total = 0

    for path in paths:
        relative = path.relative_to(bndl_root).as_posix()
        discovered_paths.append(relative)
        try:
            _endian, _compressed, resources = _read_bundle_header_and_table(path)
        except (OSError, ValueError) as exc:
            if isinstance(exc, ValueError) and str(exc).startswith(PLATFORM_NON_PC_PREFIX) and "is not PC" in str(exc):
                skipped_non_pc += 1
                continue
            errors.append({"bundle": relative, "error": str(exc)})
            continue

        bundles_scanned += 1
        resource_total += len(resources)
        for resource in resources:
            resource_id = resource["resource_id"]
            if not isinstance(resource_id, int) or resource_id <= 0:
                continue
            index[resource_id].append({
                "bundle": relative,
                "resource_table_index": resource["index"],
                "type_id": resource["resource_type_id"],
                "stream": resource["stream"],
            })

    summary = {
        "bundle_files_found": len(paths),
        "bundle_files_scanned": bundles_scanned,
        "bundle_files_skipped_non_pc": skipped_non_pc,
        "resource_table_entries_scanned": resource_total,
        "indexed_distinct_resource_ids": len(index),
        "bundle_or_resource_errors": len(errors),
        "resource_table_passes": 1,
    }
    return index, discovered_paths, summary, errors


def _inspect_frontier(
    bndl_root: Path,
    frontier: set[int],
    incoming: dict[int, list[dict[str, Any]]],
    resource_index: dict[int, list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any], list[str], list[dict[str, Any]]]:
    """Inspect all copies of the frontier using the prebuilt one-pass ResourceTable index."""
    matches_by_path: dict[str, list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    locations_by_id: dict[int, list[dict[str, Any]]] = {}
    missing: list[str] = []

    for target_id in sorted(frontier):
        locations = resource_index.get(target_id, [])
        if not locations:
            missing.append(f"0x{target_id:016X}")
            locations_by_id[target_id] = []
            continue
        locations_by_id[target_id] = locations
        for location in locations:
            matches_by_path[location["bundle"]].append((target_id, location))

    copies: list[dict[str, Any]] = []
    copies_by_id: dict[int, list[dict[str, Any]]] = defaultdict(list)
    inspection_errors: list[dict[str, Any]] = []
    chunks_hashed = 0
    stored_bytes = 0
    uncompressed_bytes = 0
    outgoing_refs = 0
    outgoing_ids: set[int] = set()

    for relative in sorted(matches_by_path):
        bundle_path = _safe_bundle_path(bndl_root, relative)
        try:
            endian, compressed, resources = _read_bundle_header_and_table(bundle_path)
        except (OSError, ValueError) as exc:
            inspection_errors.append({
                "bundle": relative,
                "stage": "open_bundle_for_payloads",
                "error": str(exc),
            })
            continue

        rows = sorted(
            matches_by_path[relative],
            key=lambda row: row[1]["resource_table_index"],
        )
        for target_id, location in rows:
            table_index = location["resource_table_index"]
            context = {
                "bundle": relative,
                "resource_id": f"0x{target_id:016X}",
                "resource_table_index": table_index,
            }
            if table_index >= len(resources):
                inspection_errors.append({
                    **context,
                    "stage": "resource_table_validation",
                    "error": f"ResourceTable index outside {len(resources)} rows",
                })
                continue

            resource = resources[table_index]
            if (
                resource["resource_id"] != target_id
                or resource["resource_type_id"] != location["type_id"]
                or resource["stream"] != location["stream"]
            ):
                inspection_errors.append({
                    **context,
                    "stage": "resource_table_validation",
                    "error": "ResourceTable identity/type/stream changed since index pass",
                })
                continue

            chunk_summaries: list[dict[str, Any]] = []
            chunk_complete = True
            for chunk in resource["chunks"]:
                try:
                    chunk_summary = _hash_chunk(bundle_path, chunk, compressed=compressed)
                except (OSError, ValueError, zlib.error) as exc:
                    chunk_complete = False
                    inspection_errors.append({
                        **context,
                        "stage": "chunk_hash",
                        "chunk_index": chunk["index"],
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
                chunk_summaries.append(chunk_summary)
                if chunk_summary["stored_size"]:
                    chunks_hashed += 1
                    stored_bytes += chunk_summary["stored_size"]
                    uncompressed_bytes += chunk_summary["uncompressed_size"]

            imports_complete = True
            outgoing_imports: list[dict[str, Any]] = []
            try:
                imports = _read_imports(bundle_path, endian, compressed, resource)
            except (OSError, ValueError, zlib.error) as exc:
                imports = []
                imports_complete = False
                inspection_errors.append({
                    **context,
                    "stage": "outgoing_imports",
                    "error": str(exc),
                })

            for item in imports:
                outgoing_id = item["target_resource_id"]
                if not isinstance(outgoing_id, int) or not (0 < outgoing_id <= 0xFFFFFFFFFFFFFFFF):
                    imports_complete = False
                    inspection_errors.append({
                        **context,
                        "stage": "outgoing_imports",
                        "error": f"invalid imported ResourceID: {outgoing_id!r}",
                    })
                    continue
                outgoing_ids.add(outgoing_id)
                outgoing_refs += 1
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
                "resource_id": f"0x{target_id:016X}",
                "resource_type_id": f"0x{resource['resource_type_id']:X}",
                "resource_flags": resource["resource_flags"],
                "stream": resource["stream"],
                "bundle_compressed": compressed,
                "import_offset": resource["import_offset"],
                "import_count": resource["import_count"],
                "chunk_inspection_complete": chunk_complete,
                "import_inspection_complete": imports_complete,
                "chunks": chunk_summaries,
                "outgoing_imports": outgoing_imports,
            }
            copies.append(copy)
            copies_by_id[target_id].append(copy)

    targets: list[dict[str, Any]] = []
    for target_id in sorted(frontier):
        target_copies = copies_by_id.get(target_id, [])
        locations = locations_by_id.get(target_id, [])
        all_copies_inspected = bool(locations) and len(target_copies) == len(locations)
        payload_complete = all_copies_inspected and all(
            copy["chunk_inspection_complete"] for copy in target_copies
        )
        imports_complete = all_copies_inspected and all(
            copy["import_inspection_complete"] for copy in target_copies
        )

        payload_identical: bool | None = None
        if len(target_copies) > 1 and payload_complete:
            signatures = {
                tuple(
                    (chunk["index"], chunk["uncompressed_sha256"], chunk["uncompressed_size"])
                    for chunk in copy["chunks"]
                )
                for copy in target_copies
            }
            payload_identical = len(signatures) == 1

        import_identical: bool | None = None
        if imports_complete:
            import_identical = len({
                tuple(_import_signature(copy["outgoing_imports"]))
                for copy in target_copies
            }) <= 1

        destination_ids = sorted({
            item["target_resource_id"]
            for copy in target_copies
            for item in copy["outgoing_imports"]
        })
        match_rows = [
            {
                "bundle": row["bundle"],
                "resource_id": f"0x{target_id:016X}",
                "type_id": f"0x{row['type_id']:X}",
                "stream": row["stream"],
                "resource_table_index": row["resource_table_index"],
            }
            for row in locations
        ]
        targets.append({
            "resource_id": f"0x{target_id:016X}",
            "resource_type_ids": sorted({row["type_id"] for row in locations}),
            "copy_count": len(locations),
            "inspected_copy_count": len(target_copies),
            "all_copies_inspected": all_copies_inspected,
            "payload_inspection_complete": payload_complete,
            "import_inspection_complete": imports_complete,
            "resource_table_matches": match_rows,
            "payload_chunks_identical_across_copies": payload_identical,
            "outgoing_import_tables_identical_across_copies": import_identical,
            "outgoing_import_reference_count_across_copies": sum(
                copy["import_count"] for copy in target_copies
            ),
            "outgoing_import_target_resource_ids": destination_ids,
            "incoming_reference_count": len(incoming.get(target_id, [])),
            "incoming_references": incoming.get(target_id, []),
        })

    layer_summary = {
        "target_resource_id_count": len(frontier),
        "targets_found_in_resource_tables": len(frontier) - len(missing),
        "targets_missing_from_resource_tables": len(missing),
        "resource_table_copy_rows": sum(len(locations_by_id.get(x, [])) for x in frontier),
        "resource_copies_inspected": len(copies),
        "bundle_files_opened_for_payloads": len(matches_by_path),
        "targets_with_incomplete_payload_inspection": sum(
            1 for row in targets if row["copy_count"] and not row["payload_inspection_complete"]
        ),
        "targets_with_incomplete_import_inspection": sum(
            1 for row in targets if row["copy_count"] and not row["import_inspection_complete"]
        ),
        "nonempty_chunks_hashed": chunks_hashed,
        "stored_bytes_hashed": stored_bytes,
        "uncompressed_bytes_hashed": uncompressed_bytes,
        "outgoing_import_references": outgoing_refs,
        "unique_outgoing_import_target_ids": len(outgoing_ids),
        "targets_with_multiple_copies": sum(1 for row in targets if row["copy_count"] > 1),
        "targets_with_identical_payloads_across_copies": sum(
            1 for row in targets if row["payload_chunks_identical_across_copies"] is True
        ),
        "targets_with_different_payloads_across_copies": sum(
            1 for row in targets if row["payload_chunks_identical_across_copies"] is False
        ),
    }
    return targets, copies, layer_summary, missing, inspection_errors


def inspect_recursive_resource_id_closure(
    bndl_root: Path,
    seed_manifest: dict[str, Any],
    *,
    max_depth: int = 32,
    max_targets: int = 50000,
) -> dict[str, Any]:
    if not bndl_root.is_dir():
        raise ValueError(f"BNDL root is not a directory: {bndl_root}")
    if max_depth < 1 or max_depth > 128:
        raise ValueError("max_depth must be between 1 and 128")
    if max_targets < 1:
        raise ValueError("max_targets must be positive")

    frontier, visited, incoming, seed_metadata = _seed_targets(seed_manifest)
    if not frontier:
        raise ValueError("seed manifest contains no unseen outgoing ResourceIDs")

    resource_index, discovered_paths, scan_summary, scan_errors = _build_resource_table_index(bndl_root)

    all_targets: list[dict[str, Any]] = []
    all_copies: list[dict[str, Any]] = []
    all_missing: list[str] = []
    all_inspection_errors: list[dict[str, Any]] = []
    layer_summaries: list[dict[str, Any]] = []
    expanded_ids: set[int] = set()
    termination_reason = "frontier_empty"
    pending_ids: set[int] = set()

    for depth in range(1, max_depth + 1):
        if not frontier:
            break
        if len(frontier) > max_targets:
            pending_ids = set(frontier)
            termination_reason = "max_targets_reached"
            break

        targets, copies, layer_summary, missing, inspection_errors = _inspect_frontier(
            bndl_root, frontier, incoming, resource_index
        )
        for target in targets:
            target["closure_depth"] = depth
        all_targets.extend(targets)
        all_copies.extend(copies)
        all_missing.extend(missing)
        all_inspection_errors.extend(inspection_errors)
        expanded_ids.update(frontier)

        layer_outgoing: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for copy in copies:
            source_id = _resource_id(copy["resource_id"], "inspected copy resource_id")
            source_type = copy["resource_type_id"]
            for item in copy["outgoing_imports"]:
                target_id = _resource_id(item["target_resource_id"], "outgoing import target")
                layer_outgoing[target_id].append({
                    "source_resource_id": f"0x{source_id:016X}",
                    "source_bundle": copy["bundle"],
                    "source_type_id": source_type,
                    "import_index": item["import_index"],
                    "raw_offset": item["raw_offset"],
                    "offset": item["offset"],
                })

        visited.update(frontier)
        next_frontier = set(layer_outgoing) - visited
        incoming = layer_outgoing
        layer_summary["closure_depth"] = depth
        layer_summary["next_layer_unique_target_ids"] = len(next_frontier)
        layer_summary["next_layer_missing_from_current_index"] = sum(
            1 for target_id in next_frontier if target_id not in resource_index
        )
        layer_summaries.append(layer_summary)
        frontier = next_frontier

    if frontier and termination_reason == "frontier_empty":
        pending_ids = set(frontier)
        termination_reason = "max_depth_reached"

    incomplete_payload_ids = [
        row["resource_id"] for row in all_targets
        if row["copy_count"] and not row["payload_inspection_complete"]
    ]
    incomplete_import_ids = [
        row["resource_id"] for row in all_targets
        if row["copy_count"] and not row["import_inspection_complete"]
    ]
    missing_ids = sorted(set(all_missing))
    closure_complete = (
        termination_reason == "frontier_empty"
        and not missing_ids
        and not incomplete_payload_ids
        and not incomplete_import_ids
        and not scan_errors
        and not all_inspection_errors
    )

    return {
        "profile": "pc-retail-resource-id-recursive-closure-v1",
        "read_only": True,
        "write_performed": False,
        "source_vehicle_id": seed_manifest.get("source_vehicle_id", 435169),
        "bndl_root": str(bndl_root),
        "seed_manifest_profile": seed_manifest.get("profile"),
        "seed_metadata": seed_metadata,
        "resource_table_index_summary": scan_summary,
        "closure_summary": {
            "closure_complete": closure_complete,
            "termination_reason": termination_reason,
            "closure_depths_inspected": len(layer_summaries),
            "seed_visited_resource_id_count": len(visited) - len(expanded_ids),
            "new_resource_id_count_inspected": len(expanded_ids),
            "total_visited_resource_id_count": len(visited),
            "missing_resource_id_count": len(missing_ids),
            "incomplete_payload_resource_id_count": len(incomplete_payload_ids),
            "incomplete_import_resource_id_count": len(incomplete_import_ids),
            "resource_table_copy_rows_inspected": sum(
                row["resource_table_copy_rows"] for row in layer_summaries
            ),
            "resource_copies_inspected": len(all_copies),
            "unique_bundles_opened_for_payloads": len({
                copy["bundle"] for copy in all_copies
            }),
            "outgoing_import_reference_count": sum(
                row["outgoing_import_references"] for row in layer_summaries
            ),
            "unique_outgoing_target_ids_by_layer": [
                row["next_layer_unique_target_ids"] for row in layer_summaries
            ],
            "pending_unexpanded_resource_id_count": len(pending_ids),
        },
        "layers": layer_summaries,
        "closure_visited_resource_ids": [
            f"0x{value:016X}" for value in sorted(visited)
        ],
        "pending_unexpanded_resource_ids": [
            f"0x{value:016X}" for value in sorted(pending_ids)
        ],
        "missing_resource_ids": missing_ids,
        "incomplete_payload_resource_ids": incomplete_payload_ids,
        "incomplete_import_resource_ids": incomplete_import_ids,
        "targets": all_targets,
        "resource_copies": all_copies,
        "discovered_bundle_paths": discovered_paths,
        "bundle_scan_errors": scan_errors,
        "inspection_errors": all_inspection_errors,
        "interpretation_warning": (
            "This is a static breadth-first closure of BNDL import tables. ResourceTable "
            "presence does not prove runtime mounting or availability. Different payload "
            "or import-table hashes across copies are retained as variants, not collapsed."
        ),
    }


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as output:
        json.dump(value, output, indent=2, ensure_ascii=False)
        output.write("\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build the complete installed-PC ResourceID import closure with one ResourceTable scan."
    )
    parser.add_argument("--bndl-root", required=True, type=Path)
    parser.add_argument("--seed-manifest", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--max-depth", type=int, default=32)
    parser.add_argument("--max-targets", type=int, default=50000)
    args = parser.parse_args()

    try:
        seed = _load_seed(args.seed_manifest)
        result = inspect_recursive_resource_id_closure(
            args.bndl_root,
            seed,
            max_depth=args.max_depth,
            max_targets=args.max_targets,
        )
        _write_json(args.output, result)
    except (OSError, KeyError, TypeError, ValueError, zlib.error, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2

    scan = result["resource_table_index_summary"]
    summary = result["closure_summary"]
    print(
        f"ResourceTable index: {scan['bundle_files_scanned']}/{scan['bundle_files_found']} BNDLs; "
        f"{scan['resource_table_entries_scanned']} rows; "
        f"distinct ResourceIDs={scan['indexed_distinct_resource_ids']}; "
        f"errors={scan['bundle_or_resource_errors']}"
    )
    print(
        f"Closure: complete={summary['closure_complete']}; "
        f"depths={summary['closure_depths_inspected']}; "
        f"new IDs={summary['new_resource_id_count_inspected']}; "
        f"visited including seed={summary['total_visited_resource_id_count']}"
    )
    print(
        f"Copies={summary['resource_copies_inspected']}; "
        f"outgoing import refs={summary['outgoing_import_reference_count']}; "
        f"missing={summary['missing_resource_id_count']}; "
        f"incomplete imports={summary['incomplete_import_resource_id_count']}"
    )
    print(f"Manifest: {args.output.resolve()}")
    print("Read-only inspection: no BNDL files were modified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
