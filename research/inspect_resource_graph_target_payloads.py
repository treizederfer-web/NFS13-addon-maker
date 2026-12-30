"""Inspect exact ResourceGraph target payloads and outgoing imports in selected BNDLs.

This is a read-only, targeted follow-up to the full-root unresolved-import
classification. It opens only BNDLs that directly contain one of the selected
ResourceGraph target IDs, hashes all four stored/uncompressed chunks, and records
the resource's own outgoing import table. It never writes to a BNDL.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
import zlib
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.classify_resource_graph_unresolved_imports import _graph_unresolved_targets
from research.inspect_bndl_import_graph import _read_bundle_header_and_table, _read_imports


CHUNK_READ_SIZE = 1024 * 1024
DECOMPRESS_OUTPUT_LIMIT = 1024 * 1024


def _resource_id(value: Any, label: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{label}: boolean is not a ResourceID")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = int(value, 16)
        except ValueError as exc:
            raise ValueError(f"{label}: invalid ResourceID {value!r}") from exc
    else:
        raise ValueError(f"{label}: expected full uint64 ResourceID")
    if not 0 < parsed <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError(f"{label}: ResourceID outside nonzero uint64 range")
    return parsed


def _normalized_relative_bndl(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{label}: expected non-empty relative BNDL path")
    raw = value.replace("\\", "/")
    path = PurePosixPath(raw)
    if (
        path.is_absolute()
        or raw.startswith("/")
        or (len(raw) >= 2 and raw[1] == ":")
        or any(part in {"", ".", ".."} for part in raw.split("/"))
        or path.suffix.casefold() != ".bndl"
    ):
        raise ValueError(f"{label}: invalid normalized relative BNDL path {value!r}")
    return path.as_posix()


def _hash_chunk(
    bundle_path: Path,
    chunk: dict[str, Any],
    *,
    compressed: bool,
) -> dict[str, Any]:
    index = int(chunk["index"])
    stored_size = int(chunk["stored_size"])
    uncompressed_size = int(chunk["uncompressed_size"])
    file_offset = chunk.get("file_offset")

    if stored_size == 0:
        if uncompressed_size != 0:
            raise ValueError(
                f"{bundle_path}: chunk {index} has uncompressed size without stored bytes"
            )
        return {
            "index": index,
            "stored_size": 0,
            "uncompressed_size": 0,
            "file_offset": None,
            "stored_sha256": None,
            "uncompressed_sha256": None,
            "compression": "empty",
            "trailing_stored_bytes_after_zlib_eof": 0,
        }

    if not isinstance(file_offset, int) or file_offset < 0:
        raise ValueError(f"{bundle_path}: chunk {index} has invalid file offset")

    stored_hash = hashlib.sha256()
    uncompressed_hash = hashlib.sha256()
    uncompressed_total = 0
    decompressor = zlib.decompressobj() if compressed else None
    remaining = stored_size
    trailing_bytes = 0

    with bundle_path.open("rb") as handle:
        handle.seek(file_offset)
        while remaining:
            block = handle.read(min(CHUNK_READ_SIZE, remaining))
            if not block:
                raise ValueError(
                    f"{bundle_path}: truncated chunk {index}; "
                    f"{remaining} stored bytes remain"
                )
            remaining -= len(block)
            stored_hash.update(block)

            if decompressor is None:
                uncompressed_hash.update(block)
                uncompressed_total += len(block)
                continue

            pending = block
            while pending:
                output = decompressor.decompress(
                    pending,
                    DECOMPRESS_OUTPUT_LIMIT,
                )
                if output:
                    uncompressed_hash.update(output)
                    uncompressed_total += len(output)
                pending = decompressor.unconsumed_tail
                    if decompressor.eof:
                    trailing_bytes += len(decompressor.unused_data)
                    pending = b""
                    if remaining:
                        # Remaining stored bytes are trailing data after the zlib stream.
                        while remaining:
                            tail = handle.read(min(CHUNK_READ_SIZE, remaining))
                            if not tail:
                                raise ValueError(
                                    f"{bundle_path}: truncated trailing bytes in chunk {index}"
                                )
                            stored_hash.update(tail)
                            trailing_bytes += len(tail)
                            remaining -= len(tail)
                    break

    if decompressor is not None:
        flushed = decompressor.flush()
        if flushed:
            uncompressed_hash.update(flushed)
            uncompressed_total += len(flushed)
        if not decompressor.eof:
            raise ValueError(f"{bundle_path}: chunk {index} zlib stream did not reach EOF")

    if uncompressed_total != uncompressed_size:
        raise ValueError(
            f"{bundle_path}: chunk {index} uncompressed size mismatch "
            f"{uncompressed_total} != {uncompressed_size}"
        )

    return {
        "index": index,
        "stored_size": stored_size,
        "uncompressed_size": uncompressed_size,
        "file_offset": file_offset,
        "stored_sha256": stored_hash.hexdigest(),
        "uncompressed_sha256": uncompressed_hash.hexdigest(),
        "compression": "zlib" if compressed else "none",
        "trailing_stored_bytes_after_zlib_eof": trailing_bytes,
    }


def _import_signature(imports: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [
        (
            item["target_resource_id"],
            item["raw_offset"],
            item["offset"],
            item["raw_offset_high_bit"],
            item["padding"],
        )
        for item in imports
    ]


def inspect_resource_graph_target_payloads(
    bndl_root: Path,
    graph: dict[str, Any],
    compact_catalog: dict[str, Any],
) -> dict[str, Any]:
    """Hash and inspect the payloads and outgoing imports of all exact graph targets."""
    if not bndl_root.is_dir():
        raise ValueError(f"BNDL root is not a directory: {bndl_root}")
    if compact_catalog.get("profile") != "pc-retail-bndl-import-reference-catalog-v1":
        raise ValueError("unsupported compact import catalogue profile")
    if compact_catalog.get("read_only") is not True or compact_catalog.get("write_performed") is not False:
        raise ValueError("compact catalogue must explicitly declare read_only=true and write_performed=false")

    targets, graph_metadata = _graph_unresolved_targets(graph)
    target_ids = set(targets)
    expected_ids = {f"0x{value:016X}" for value in target_ids}

    filters = compact_catalog.get("filters")
    if not isinstance(filters, dict):
        raise ValueError("compact catalogue lacks filters")
    reported_ids = filters.get("resource_graph_unresolved_import_target_resource_ids")
    if not isinstance(reported_ids, list):
        raise ValueError("compact catalogue lacks exact unresolved ResourceGraph target IDs")
    normalized_reported = {
        f"0x{_resource_id(value, 'compact catalogue target'):016X}"
        for value in reported_ids
    }
    if normalized_reported != expected_ids:
        raise ValueError("compact catalogue target IDs do not exactly match the ResourceGraph")
    if filters.get("resource_graph_unresolved_import_target_ids") != len(expected_ids):
        raise ValueError("compact catalogue target count is inconsistent")

    discovered = compact_catalog.get("discovered_bundle_paths")
    if not isinstance(discovered, list):
        raise ValueError("compact catalogue lacks discovered_bundle_paths")
    scan_summary = compact_catalog.get("summary", {})
    if scan_summary.get("bundle_files_found") != len(discovered):
        raise ValueError("compact catalogue discovered path inventory is incomplete")
    if scan_summary.get("bundle_files_scanned") != scan_summary.get("bundle_files_found"):
        raise ValueError("full-root BNDL scan was incomplete")
    if scan_summary.get("bundle_files_skipped_non_pc", 0) != 0:
        raise ValueError("full-root BNDL scan skipped non-PC bundles")
    if scan_summary.get("bundle_or_resource_errors", 0) != 0:
        raise ValueError("full-root BNDL scan contains parse errors")

    discovered_paths = {
        _normalized_relative_bndl(path, "discovered_bundle_paths")
        for path in discovered
    }

    match_records = compact_catalog.get("resource_graph_unresolved_import_target_matches")
    if not isinstance(match_records, list):
        raise ValueError("compact catalogue lacks direct ResourceTable target matches")

    matches_by_path: dict[str, list[dict[str, Any]]] = {}
    seen_target_ids: set[str] = set()
    seen_rows: set[tuple[str, int, str]] = set()
    expected_match_row_count = 0

    for record_index, record in enumerate(match_records):
        if not isinstance(record, dict):
            raise ValueError(f"target match record {record_index} must be an object")
        rid_value = f"0x{_resource_id(record.get('resource_id'), 'target match record'):016X}"
        if rid_value not in expected_ids:
            raise ValueError(f"unexpected direct target match record {rid_value}")
        if rid_value in seen_target_ids:
            raise ValueError(f"duplicate direct target match record {rid_value}")
        seen_target_ids.add(rid_value)

        matches = record.get("matches")
        if not isinstance(matches, list):
            raise ValueError(f"{rid_value}: matches must be an array")
        for match_index, match in enumerate(matches):
            if not isinstance(match, dict):
                raise ValueError(f"{rid_value}: match {match_index} must be an object")
            relative = _normalized_relative_bndl(
                match.get("bundle"),
                f"{rid_value} match {match_index} bundle",
            )
            if relative not in discovered_paths:
                raise ValueError(f"{rid_value}: match path is absent from discovered bundle inventory: {relative}")
            match_rid = f"0x{_resource_id(match.get('resource_id'), 'target match resource_id'):016X}"
            if match_rid != rid_value:
                raise ValueError(f"{relative}: match ResourceID does not agree with its record")
            row_index = match.get("resource_table_index")
            if isinstance(row_index, bool) or not isinstance(row_index, int) or row_index < 0:
                raise ValueError(f"{relative}: invalid resource_table_index for {rid_value}")
            key = (relative, row_index, rid_value)
            if key in seen_rows:
                raise ValueError(f"duplicate direct match row {relative}[{row_index}] {rid_value}")
            seen_rows.add(key)
            expected_match_row_count += 1
            matches_by_path.setdefault(relative, []).append({
                "resource_id": rid_value,
                "resource_type_id": _resource_id(match.get("type_id"), "target match type_id")
                if isinstance(match.get("type_id"), int)
                else int(str(match.get("type_id")), 16),
                "stream": match.get("stream"),
                "resource_table_index": row_index,
            })

    if seen_target_ids != expected_ids:
        missing = sorted(expected_ids - seen_target_ids)
        extra = sorted(seen_target_ids - expected_ids)
        raise ValueError(f"direct target-match coverage mismatch (missing={missing[:8]}, extra={extra[:8]})")

    root_resolved = bndl_root.resolve()
    inspected: list[dict[str, Any]] = []
    outgoing_target_ids: set[str] = set()
    outgoing_references = 0
    chunk_records_hashed = 0
    stored_bytes_hashed = 0
    uncompressed_bytes_hashed = 0
    target_copy_groups: dict[str, list[dict[str, Any]]] = {}

    for relative in sorted(matches_by_path):
        bundle_path = (root_resolved / Path(*PurePosixPath(relative).parts)).resolve()
        if not bundle_path.is_relative_to(root_resolved):
            raise ValueError(f"bundle path escapes BNDL root: {relative}")
        if not bundle_path.is_file():
            raise ValueError(f"matched BNDL file does not exist: {bundle_path}")

        endian, compressed, resources = _read_bundle_header_and_table(bundle_path)
        for expected in sorted(matches_by_path[relative], key=lambda x: x["resource_table_index"]):
            index = expected["resource_table_index"]
            if index >= len(resources):
                raise ValueError(
                    f"{relative}: resource table index {index} is outside table ({len(resources)} rows)"
                )
            resource = resources[index]
            actual_rid = f"0x{resource['resource_id']:016X}"
            if actual_rid != expected["resource_id"]:
                raise ValueError(
                    f"{relative}[{index}]: ResourceID mismatch {actual_rid} != {expected['resource_id']}"
                )
            if resource["resource_type_id"] != expected["resource_type_id"]:
                raise ValueError(
                    f"{relative}[{index}] {actual_rid}: type mismatch "
                    f"0x{resource['resource_type_id']:X} != 0x{expected['resource_type_id']:X}"
                )
            if resource["stream"] != expected["stream"]:
                raise ValueError(
                    f"{relative}[{index}] {actual_rid}: stream mismatch "
                    f"{resource['stream']} != {expected['stream']}"
                )

            chunk_summaries = []
            for chunk in resource["chunks"]:
                summary = _hash_chunk(bundle_path, chunk, compressed=compressed)
                chunk_summaries.append(summary)
                if summary["stored_size"]:
                    chunk_records_hashed += 1
                    stored_bytes_hashed += summary["stored_size"]
                    uncompressed_bytes_hashed += summary["uncompressed_size"]

            imports = _read_imports(bundle_path, endian, compressed, resource)
            import_records = []
            for item in imports:
                target_rid = f"0x{item['target_resource_id']:016X}"
                outgoing_target_ids.add(target_rid)
                outgoing_references += 1
                import_records.append({
                    "import_index": item["import_index"],
                    "target_resource_id": target_rid,
                    "raw_offset": f"0x{item['raw_offset']:08X}",
                    "offset": f"0x{item['offset']:08X}",
                    "raw_offset_high_bit": item["raw_offset_high_bit"],
                    "padding": f"0x{item['padding']:08X}",
                })

            payload_record = {
                "bundle": relative,
                "resource_table_index": index,
                "resource_id": actual_rid,
                "resource_type_id": f"0x{resource['resource_type_id']:X}",
                "resource_flags": resource["resource_flags"],
                "stream": resource["stream"],
                "bundle_compressed": compressed,
                "import_offset": resource["import_offset"],
                "import_count": resource["import_count"],
                "chunks": chunk_summaries,
                "outgoing_imports": import_records,
            }
            inspected.append(payload_record)
            target_copy_groups.setdefault(actual_rid, []).append(payload_record)

    targets_summary = []
    identical_copy_count = 0
    differing_copy_count = 0
    targets_with_outgoing_imports = 0
    for rid in sorted(target_copy_groups):
        copies = target_copy_groups[rid]
        if len(copies) > 1:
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
            if payload_identical:
                identical_copy_count += 1
            else:
                differing_copy_count += 1
        else:
            payload_identical = None

        import_signatures = {
            tuple(_import_signature(copy["outgoing_imports"]))
            for copy in copies
        }
        imports_identical = len(import_signatures) == 1
        combined_import_targets = sorted({
            item["target_resource_id"]
            for copy in copies
            for item in copy["outgoing_imports"]
        })
        if any(copy["import_count"] for copy in copies):
            targets_with_outgoing_imports += 1

        targets_summary.append({
            "resource_id": rid,
            "copy_count": len(copies),
            "payload_chunks_identical_across_copies": payload_identical,
            "outgoing_import_tables_identical_across_copies": imports_identical,
            "outgoing_import_reference_count_across_copies": sum(
                copy["import_count"] for copy in copies
            ),
            "outgoing_import_target_resource_ids": combined_import_targets,
            "locations": [
                {
                    "bundle": copy["bundle"],
                    "resource_table_index": copy["resource_table_index"],
                    "resource_type_id": copy["resource_type_id"],
                    "stream": copy["stream"],
                }
                for copy in copies
            ],
        })

    if len(inspected) != expected_match_row_count:
        raise ValueError(
            f"inspected {len(inspected)} ResourceTable rows, expected {expected_match_row_count}"
        )

    return {
        "profile": "pc-retail-resource-graph-target-payload-inspection-v1",
        "read_only": True,
        "write_performed": False,
        "source_vehicle_id": graph_metadata["source_vehicle_id"],
        "resource_graph_profile": graph["profile"],
        "compact_import_profile": compact_catalog["profile"],
        "bndl_root": str(bndl_root),
        "bundle_paths_inspected": sorted(matches_by_path),
        "summary": {
            "unique_target_resource_ids": len(expected_ids),
            "resource_table_copy_rows_inspected": len(inspected),
            "bundle_files_inspected": len(matches_by_path),
            "nonempty_chunks_hashed": chunk_records_hashed,
            "stored_bytes_hashed": stored_bytes_hashed,
            "uncompressed_bytes_hashed": uncompressed_bytes_hashed,
            "outgoing_import_references": outgoing_references,
            "unique_outgoing_import_target_ids": len(outgoing_target_ids),
            "targets_with_outgoing_imports": targets_with_outgoing_imports,
            "targets_with_multiple_copies": sum(1 for copies in target_copy_groups.values() if len(copies) > 1),
            "targets_with_identical_payloads_across_copies": identical_copy_count,
            "targets_with_different_payloads_across_copies": differing_copy_count,
        },
        "targets": targets_summary,
        "resource_copies": inspected,
        "interpretation_warning": (
            "This manifest reports exact PC BNDL chunk hashes and outgoing import tables. "
            "Type-name labels are not inferred here. Equal payload hashes are byte-level "
            "evidence only; they do not prove runtime load lifetime or global ResourceManager precedence."
        ),
    }


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\\n") as output:
        json.dump(value, output, indent=2, ensure_ascii=False)
        output.write("\\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Hash target resource chunks and inspect their outgoing imports from only the BNDLs that contain exact GT-R ResourceGraph target IDs."
    )
    parser.add_argument("--bndl-root", required=True, type=Path)
    parser.add_argument("--resource-graph-report", required=True, type=Path)
    parser.add_argument("--compact-import-report", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path("resource-graph-target-payload-inspection-v1.json"))
    args = parser.parse_args()

    try:
        graph = json.loads(args.resource_graph_report.read_text(encoding="utf-8"))
        compact = json.loads(args.compact_import_report.read_text(encoding="utf-8"))
        result = inspect_resource_graph_target_payloads(args.bndl_root, graph, compact)
        _write_json(args.output, result)
    except (OSError, KeyError, TypeError, ValueError, zlib.error, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2

    summary = result["summary"]
    print(f"Targets: {summary['unique_target_resource_ids']}")
    print(
        f"ResourceTable copy rows: {summary['resource_table_copy_rows_inspected']}; "
        f"BNDLs opened: {summary['bundle_files_inspected']}"
    )
    print(
        f"Non-empty chunks hashed: {summary['nonempty_chunks_hashed']}; "
        f"outgoing import refs: {summary['outgoing_import_references']}"
    )
    print(
        "Targets with multiple copies / identical payloads / differing payloads: "
        f"{summary['targets_with_multiple_copies']} / "
        f"{summary['targets_with_identical_payloads_across_copies']} / "
        f"{summary['targets_with_different_payloads_across_copies']}"
    )
    print(f"Manifest: {args.output.resolve()}")
    print("Read-only inspection: no BNDL files were modified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
