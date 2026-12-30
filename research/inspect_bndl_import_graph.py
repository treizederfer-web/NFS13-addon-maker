"""Read-only inventory of BND2 import-table edges across PC bundle folders.

The scanner reads each resource table and inflates only chunk 0 for resources
that have imports. It does not read or inflate geometry, textures, audio payload
chunks, or any other resource chunk. It never writes a BNDL.
"""
from __future__ import annotations

import argparse
import json
import struct
import zlib
from pathlib import Path
from typing import Any

MAGIC = b"bnd2"
VERSION = 5
PLATFORM_PC = 1
ENTRY_SIZE = 0x48
HEADER_MIN = 0x30
SIZE_MASK = 0x0FFFFFFF
F_COMPRESSED = 0x01
MAX_RESOURCES = 100_000
RESOURCE_GRAPH_PROFILES = {
    "pc-retail-typed-resource-graph-inspection-v1",
    "pc-retail-typed-resource-graph-inspection-v2",
    "pc-retail-typed-resource-graph-inspection-v3",
}


def _parse_int(value: str) -> int:
    try:
        return int(value, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid integer: {value!r}") from exc


def _read_report_values(report_paths: list[Path]) -> tuple[set[int], dict[int, list[dict[str, Any]]]]:
    values: set[int] = set()
    provenance: dict[int, list[dict[str, Any]]] = {}
    for path in report_paths:
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"cannot read identity report {path}: {exc}") from exc
        variants = report.get("variants")
        if not isinstance(variants, dict):
            raise ValueError(f"{path}: missing variants object")
        for variant_name, variant in variants.items():
            for obj in variant.get("objects", []):
                for field in obj.get("unique_id_fields", []):
                    if field.get("is_resource_own_id"):
                        continue
                    value = field.get("value")
                    if not isinstance(value, int) or value <= 0 or value > 0xFFFFFFFF:
                        continue
                    values.add(value)
                    provenance.setdefault(value, []).append({
                        "report": path.name,
                        "source_vehicle_id": report.get("source_vehicle_id"),
                        "variant": variant_name,
                        "owner_resource_id": obj.get("resource_id"),
                        "owner_schema": obj.get("root_schema"),
                        "schema": field.get("schema"),
                        "schema_path": field.get("schema_path", []),
                        "field_hash": field.get("field_hash"),
                        "field_index": field.get("field_index"),
                        "array_index": field.get("array_index"),
                        "absolute_chunk_offset": field.get("absolute_chunk_offset"),
                    })
    return values, provenance



def _parse_full_resource_id(raw_id: Any, label: str, path: Path) -> int:
    try:
        value = int(raw_id, 16) if isinstance(raw_id, str) else raw_id
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{path}: invalid {label} ResourceID {raw_id!r}") from exc
    if isinstance(value, bool) or not isinstance(value, int) or not (
        0 < value <= 0xFFFFFFFFFFFFFFFF
    ):
        raise ValueError(f"{path}: {label} has invalid full uint64 ResourceID")
    return value


def _read_resource_graph_targets(
    report_paths: list[Path],
) -> tuple[
    set[int],
    dict[int, list[dict[str, Any]]],
    dict[int, list[dict[str, Any]]],
]:
    """
    Read exact HI/LO node IDs and exact targets listed by unresolved_imports.

    The latter are deliberately retained as a separate provenance set: a node
    is a resource reachable inside the vehicle graph, while an unresolved
    import target is the external dependency this scan must try to locate.
    """
    node_ids: set[int] = set()
    node_provenance: dict[int, list[dict[str, Any]]] = {}
    unresolved_target_provenance: dict[int, list[dict[str, Any]]] = {}
    for path in report_paths:
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"cannot read resource graph report {path}: {exc}") from exc

        profile = report.get("profile")
        if profile not in RESOURCE_GRAPH_PROFILES:
            raise ValueError(
                f"{path}: unsupported resource graph profile {profile!r}"
            )
        if report.get("read_only") is not True or report.get("write_performed") is not False:
            raise ValueError(
                f"{path}: resource graph must declare read_only=true and write_performed=false"
            )

        variants = report.get("variants")
        if not isinstance(variants, dict):
            raise ValueError(f"{path}: missing variants object")

        for variant_name in ("HI", "LO"):
            variant = variants.get(variant_name)
            if not isinstance(variant, dict):
                raise ValueError(f"{path}: missing {variant_name} variant")
            nodes = variant.get("nodes")
            if not isinstance(nodes, list):
                raise ValueError(f"{path}: {variant_name}.nodes must be an array")

            for index, node in enumerate(nodes):
                if not isinstance(node, dict):
                    raise ValueError(f"{path}: {variant_name}.nodes[{index}] must be an object")
                value = _parse_full_resource_id(
                    node.get("resource_id"), f"{variant_name}.nodes[{index}]", path
                )
                node_ids.add(value)
                schema = node.get("schema")
                schema_name = None
                if isinstance(schema, dict):
                    schema_name = schema.get("schema_name") or schema.get("name")
                item = {
                    "report": path.name,
                    "source_vehicle_id": report.get("source_vehicle_id"),
                    "variant": variant_name,
                    "resource_type_id": node.get("type_id"),
                    "stream": node.get("stream"),
                    "schema": schema_name,
                    "depth_from_root": node.get("depth_from_root"),
                }
                records = node_provenance.setdefault(value, [])
                if item not in records:
                    records.append(item)

            unresolved = variant.get("unresolved_imports", [])
            if not isinstance(unresolved, list):
                raise ValueError(
                    f"{path}: {variant_name}.unresolved_imports must be an array"
                )
            for index, item in enumerate(unresolved):
                if not isinstance(item, dict):
                    raise ValueError(
                        f"{path}: {variant_name}.unresolved_imports[{index}] must be an object"
                    )
                value = _parse_full_resource_id(
                    item.get("resource_id"),
                    f"{variant_name}.unresolved_imports[{index}]",
                    path,
                )
                provenance = {
                    "report": path.name,
                    "source_vehicle_id": report.get("source_vehicle_id"),
                    "variant": variant_name,
                    "owner_resource_id": item.get("owner_resource_id"),
                    "owner_type_id": item.get("owner_type_id"),
                    "owner_stream": item.get("owner_stream"),
                    "owner_schema": item.get("owner_schema"),
                    "offset": item.get("offset"),
                    "present_in_other_variant": item.get("present_in_other_variant"),
                    "other_variant_types": item.get("other_variant_types", []),
                    "other_variant_type_names": item.get("other_variant_type_names", []),
                }
                records = unresolved_target_provenance.setdefault(value, [])
                if provenance not in records:
                    records.append(provenance)

    return node_ids | set(unresolved_target_provenance), node_provenance, unresolved_target_provenance

def _read_bundle_header_and_table(path: Path) -> tuple[str, bool, list[dict[str, Any]]]:
    file_size = path.stat().st_size
    with path.open("rb") as handle:
        header = handle.read(HEADER_MIN)
        if len(header) < HEADER_MIN or header[:4] != MAGIC:
            raise ValueError("missing or truncated BND2 header")
        candidates = []
        for endian in ("<", ">"):
            version, platform = struct.unpack_from(endian + "HH", header, 4)
            if version == VERSION and platform in (PLATFORM_PC, 2):
                candidates.append((endian, platform))
        if len(candidates) != 1:
            raise ValueError("unsupported or ambiguous BND2 version/platform")
        endian, platform = candidates[0]
        if platform != PLATFORM_PC:
            raise ValueError(f"platform {platform} is not PC")
        _debug_offset, count, entry_offset = struct.unpack_from(endian + "III", header, 8)
        chunk_offsets = struct.unpack_from(endian + "4I", header, 0x14)
        flags = struct.unpack_from(endian + "I", header, 0x24)[0]
        if count > MAX_RESOURCES:
            raise ValueError(f"resource count {count} exceeds safety limit")
        if entry_offset < HEADER_MIN:
            raise ValueError(f"resource table offset {entry_offset:#x} is invalid")
        table_size = count * ENTRY_SIZE
        if entry_offset + table_size > file_size:
            raise ValueError("resource table extends beyond file size")
        handle.seek(entry_offset)
        table = handle.read(table_size)
        if len(table) != table_size:
            raise ValueError("truncated resource table")

    resources: list[dict[str, Any]] = []
    for index in range(count):
        off = index * ENTRY_SIZE
        resource_id = struct.unpack_from(endian + "Q", table, off)[0]
        us_words = struct.unpack_from(endian + "4I", table, off + 0x08)
        cs_words = struct.unpack_from(endian + "4I", table, off + 0x18)
        data_offsets = struct.unpack_from(endian + "4I", table, off + 0x28)
        import_offset, type_id = struct.unpack_from(endian + "2I", table, off + 0x38)
        import_count, resource_flags, stream = struct.unpack_from(endian + "HBB", table, off + 0x40)
        chunks = []
        for chunk_index in range(4):
            uncompressed_size = us_words[chunk_index] & SIZE_MASK
            stored_size = cs_words[chunk_index] & SIZE_MASK
            data_offset = data_offsets[chunk_index]
            file_offset = chunk_offsets[chunk_index] + data_offset if stored_size else None
            if stored_size and (file_offset is None or file_offset + stored_size > file_size):
                raise ValueError(
                    f"resource {resource_id:#018x}: chunk {chunk_index} extends beyond file size"
                )
            if stored_size == 0 and uncompressed_size != 0:
                raise ValueError(
                    f"resource {resource_id:#018x}: chunk {chunk_index} has "
                    f"uncompressed size {uncompressed_size} but no stored bytes"
                )
            chunks.append({
                "index": chunk_index,
                "uncompressed_size": uncompressed_size,
                "stored_size": stored_size,
                "data_offset": data_offset,
                "file_offset": file_offset,
            })
        resources.append({
            "index": index,
            "resource_id": resource_id,
            "resource_type_id": type_id,
            "resource_flags": resource_flags,
            "stream": stream,
            "import_offset": import_offset,
            "import_count": import_count,
            "chunk0_uncompressed_size": us_words[0] & SIZE_MASK,
            "chunk0_stored_size": cs_words[0] & SIZE_MASK,
            "chunk0_data_offset": data_offsets[0],
            "chunk0_file_offset": chunk_offsets[0] + data_offsets[0],
            "chunks": chunks,
        })
    return endian, bool(flags & F_COMPRESSED), resources


def _read_imports(
    path: Path,
    endian: str,
    compressed: bool,
    resource: dict[str, Any],
) -> list[dict[str, Any]]:
    import_count = resource["import_count"]
    if not import_count:
        return []
    stored_size = resource["chunk0_stored_size"]
    uncompressed_size = resource["chunk0_uncompressed_size"]
    file_offset = resource["chunk0_file_offset"]
    if stored_size <= 0 or uncompressed_size <= 0:
        raise ValueError(
            f"resource {resource['resource_id']:#018x}: import table exists but chunk 0 is empty"
        )
    with path.open("rb") as handle:
        handle.seek(file_offset)
        stored = handle.read(stored_size)
    if len(stored) != stored_size:
        raise ValueError(f"resource {resource['resource_id']:#018x}: truncated chunk 0")
    try:
        chunk0 = zlib.decompress(stored) if compressed else stored
    except zlib.error as exc:
        raise ValueError(
            f"resource {resource['resource_id']:#018x}: chunk 0 decompression failed: {exc}"
        ) from exc
    if len(chunk0) != uncompressed_size:
        raise ValueError(
            f"resource {resource['resource_id']:#018x}: chunk 0 size mismatch "
            f"{len(chunk0)} != {uncompressed_size}"
        )
    start = resource["import_offset"]
    table_size = import_count * 16
    if start < 0 or start + table_size > len(chunk0):
        raise ValueError(
            f"resource {resource['resource_id']:#018x}: import table "
            f"[{start:#x}, {start + table_size:#x}) is outside chunk 0 ({len(chunk0):#x})"
        )

    imports = []
    for index in range(import_count):
        offset = start + index * 16
        target_id, raw_offset, padding = struct.unpack_from(endian + "QII", chunk0, offset)
        imports.append({
            "import_index": index,
            "target_resource_id": target_id,
            "raw_offset": raw_offset,
            "offset": raw_offset & 0x7FFFFFFF,
            "raw_offset_high_bit": bool(raw_offset & 0x80000000),
            "padding": padding,
        })
    return imports


def _read_target_id_file(path: Path) -> set[int]:
    """Read exact 64-bit ResourceIDs, one integer per line; '#' starts comments."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ValueError(f"cannot read target ID file {path}: {exc}") from exc

    values: set[int] = set()
    for line_number, raw_line in enumerate(lines, start=1):
        token = raw_line.split("#", 1)[0].strip()
        if not token:
            continue
        try:
            value = int(token, 0)
        except ValueError as exc:
            raise ValueError(
                f"{path}:{line_number}: invalid ResourceID {token!r}"
            ) from exc
        if not (0 < value <= 0xFFFFFFFFFFFFFFFF):
            raise ValueError(
                f"{path}:{line_number}: ResourceID must fit a nonzero uint64"
            )
        values.add(value)
    return values


def build_import_catalog(
    bndl_root: Path,
    *,
    report_paths: list[Path] | None = None,
    source_types: set[int] | None = None,
    target_resource_ids: set[int] | None = None,
    resource_graph_report_paths: list[Path] | None = None,
) -> dict[str, Any]:
    if not bndl_root.is_dir():
        raise ValueError(f"BNDL root is not a directory: {bndl_root}")
    paths = sorted(
        path for path in bndl_root.rglob("*")
        if path.is_file() and path.suffix.upper() == ".BNDL"
    )
    if not paths:
        raise ValueError(f"no .BNDL files found under {bndl_root}")

    wanted_values, provenance = _read_report_values(report_paths or [])
    graph_target_ids, graph_provenance, unresolved_graph_provenance = _read_resource_graph_targets(
        resource_graph_report_paths or []
    )
    source_types = source_types or set()
    target_resource_ids = set(target_resource_ids or set()) | graph_target_ids
    if not wanted_values and not source_types and not target_resource_ids:
        raise ValueError(
            "supply at least one --report, --resource-graph-report, --source-type, "
            "or exact target ResourceID filter"
        )

    bundle_records: list[dict[str, Any]] = []
    target_index: dict[int, list[dict[str, Any]]] = {}
    errors: list[dict[str, str]] = []
    skipped_non_pc = 0
    resource_total = 0

    # In the exact-target-only mode used by ResourceGraph scans, retaining every
    # ResourceTable row in target_index is wasteful: only the graph's exact target
    # IDs can be referenced by a selected edge or queried for direct presence.
    # Preserve the historical full index for low32 report/source-type scans.
    exact_target_index_only = bool(target_resource_ids) and not wanted_values and not source_types
    target_index_filter = target_resource_ids if exact_target_index_only else None

    # Pass 1: inventory paths and build a compact exact-target presence index.
    # Keep only per-bundle metadata, not each bundle's full resource-table list.
    for path in paths:
        relative = path.relative_to(bndl_root).as_posix()
        try:
            endian, compressed, resources = _read_bundle_header_and_table(path)
        except ValueError as exc:
            if str(exc).startswith("platform ") and "is not PC" in str(exc):
                skipped_non_pc += 1
                continue
            errors.append({"bundle": relative, "error": str(exc)})
            continue
        bundle_records.append({
            "path": path,
            "relative": relative,
            "endian": endian,
            "compressed": compressed,
        })
        resource_total += len(resources)
        for resource in resources:
            resource_id = resource["resource_id"]
            if target_index_filter is not None and resource_id not in target_index_filter:
                continue
            target_index.setdefault(resource_id, []).append({
                "bundle": relative,
                "resource_id": f"0x{resource_id:016X}",
                "type_id": f"0x{resource['resource_type_id']:X}",
                "stream": resource["stream"],
                "resource_table_index": resource["index"],
            })

    edges: list[dict[str, Any]] = []
    resources_with_imports = 0
    imported_resources_scanned = 0

    # Pass 2: reopen one BNDL at a time to inspect imports. This bounds retained
    # ResourceTable memory to one bundle instead of the entire installed game.
    for bundle in bundle_records:
        try:
            _endian, _compressed, resources = _read_bundle_header_and_table(bundle["path"])
        except ValueError as exc:
            errors.append({"bundle": bundle["relative"], "error": str(exc)})
            continue
        for resource in resources:
            if not resource["import_count"]:
                continue
            source_type = resource["resource_type_id"]
            source_selected = bool(source_types) and source_type in source_types
            try:
                imports = _read_imports(
                    bundle["path"],
                    bundle["endian"],
                    bundle["compressed"],
                    resource,
                )
            except ValueError as exc:
                errors.append({
                    "bundle": bundle["relative"],
                    "resource_id": f"0x{resource['resource_id']:016X}",
                    "error": str(exc),
                })
                continue
            imported_resources_scanned += 1
            if imports:
                resources_with_imports += 1
            for item in imports:
                target_id = item["target_resource_id"]
                target_low32 = target_id & 0xFFFFFFFF
                reference_selected = target_low32 in wanted_values
                exact_target_selected = target_id in target_resource_ids
                if wanted_values or source_types or target_resource_ids:
                    if not (
                        reference_selected or source_selected or exact_target_selected
                    ):
                        continue
                targets = target_index.get(target_id, [])
                edges.append({
                    "source_bundle": bundle["relative"],
                    "source_resource_id": f"0x{resource['resource_id']:016X}",
                    "source_type_id": f"0x{source_type:X}",
                    "source_stream": resource["stream"],
                    **{
                        key: value for key, value in item.items()
                        if key != "target_resource_id"
                    },
                    "target_resource_id": f"0x{target_id:016X}",
                    "target_low32": f"0x{target_low32:08X}",
                    "target_matches_in_scanned_bundles": targets,
                    "target_match_count": len(targets),
                    "target_resolved_in_scan": bool(targets),
                    "matched_report_uses": provenance.get(target_low32, []),
                    "matched_resource_graph_nodes": graph_provenance.get(target_id, []),
                    "matched_unresolved_resource_graph_imports": unresolved_graph_provenance.get(target_id, []),
                })

    resolved_edges = sum(1 for edge in edges if edge["target_resolved_in_scan"])
    return {
        "profile": "pc-retail-bndl-import-reference-catalog-v1",
        "read_only": True,
        "write_performed": False,
        "scan_method": (
            "BND2 resource tables plus chunk 0 only for resources with imports; "
            "no chunk 1-3 payloads are read or inflated"
        ),
        "warning": (
            "An import edge is evidence of a serialized resource dependency, not ownership. "
            "Unresolved targets may live in game/global bundles outside the scanned root. "
            "All 64-bit IDs and every duplicate target candidate are preserved."
        ),
        "bndl_root": str(bndl_root),
        "discovered_bundle_paths": [path.relative_to(bndl_root).as_posix() for path in paths],
        "source_reports": [str(path) for path in (report_paths or [])],
        "source_resource_graph_reports": [
            str(path) for path in (resource_graph_report_paths or [])
        ],
        "resource_graph_unresolved_import_target_provenance": [
            {
                "resource_id": f"0x{resource_id:016X}",
                "uses": uses,
            }
            for resource_id, uses in sorted(unresolved_graph_provenance.items())
        ],
        "resource_graph_unresolved_import_target_matches": [
            {
                "resource_id": f"0x{resource_id:016X}",
                "matches": target_index.get(resource_id, []),
            }
            for resource_id in sorted(unresolved_graph_provenance)
        ],
        "filters": {
            "unique_id_low32_values": len(wanted_values),
            "resource_graph_resource_ids": len(graph_target_ids),
            "resource_graph_node_resource_ids": len(graph_provenance),
            "resource_graph_unresolved_import_target_ids": len(unresolved_graph_provenance),
            "resource_graph_unresolved_import_target_resource_ids": [
                f"0x{value:016X}" for value in sorted(unresolved_graph_provenance)
            ],
            "source_type_ids": [f"0x{value:X}" for value in sorted(source_types)],
            "exact_target_resource_ids": [
                f"0x{value:016X}" for value in sorted(target_resource_ids)
            ],
        },
        "summary": {
            "bundle_files_found": len(paths),
            "bundle_files_scanned": len(bundle_records),
            "bundle_files_skipped_non_pc": skipped_non_pc,
            "resource_table_entries_scanned": resource_total,
            "resources_with_imports_scanned": imported_resources_scanned,
            "resources_with_nonempty_import_tables": resources_with_imports,
            "filtered_import_edges": len(edges),
            "edges_resolved_in_scanned_root": resolved_edges,
            "edges_unresolved_in_scanned_root": len(edges) - resolved_edges,
            "edges_with_multiple_target_candidates": sum(
                1 for edge in edges if edge["target_match_count"] > 1
            ),
            "resource_graph_unresolved_import_target_ids": len(unresolved_graph_provenance),
            "resource_graph_unresolved_targets_with_import_edges": len({
                edge["target_resource_id"] for edge in edges
                if edge["target_resource_id"] in {
                    f"0x{value:016X}" for value in unresolved_graph_provenance
                }
            }),
            "resource_graph_unresolved_targets_found_in_resource_tables": sum(
                1 for value in unresolved_graph_provenance if target_index.get(value)
            ),
            "resource_graph_unresolved_targets_missing_from_resource_tables": sum(
                1 for value in unresolved_graph_provenance if not target_index.get(value)
            ),
            "bundle_or_resource_errors": len(errors),
        },
        "errors": errors,
        "edges": edges,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inventory serialized PC BND2 import references without inflating payload chunks."
    )
    parser.add_argument(
        "--bndl-root",
        required=True,
        type=Path,
        help="Game or extracted folder recursively containing PC .BNDL files.",
    )
    parser.add_argument(
        "--report",
        action="append",
        default=[],
        type=Path,
        help="Identity report JSON; repeat to filter target low32 values and preserve field provenance.",
    )
    parser.add_argument(
        "--resource-graph-report",
        action="append",
        default=[],
        type=Path,
        help="Read exact full 64-bit target ResourceIDs from a ResourceGraph HI/LO report; repeatable.",
    )
    parser.add_argument(
        "--source-type",
        action="append",
        default=[],
        type=_parse_int,
        help="Include every import edge emitted by this source resource type; e.g. 0x207 for VehicleSound.",
    )
    parser.add_argument(
        "--target-resource-id",
        action="append",
        default=[],
        type=_parse_int,
        help="Include imports targeting this exact full 64-bit ResourceID; repeatable.",
    )
    parser.add_argument(
        "--target-id-file",
        type=Path,
        help="Text file containing exact full 64-bit ResourceIDs, one per line; '#' starts comments.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("bndl-import-reference-catalog-v1.json"),
        help="Output JSON path.",
    )
    args = parser.parse_args()

    try:
        target_ids = set(args.target_resource_id)
        if args.target_id_file is not None:
            target_ids.update(_read_target_id_file(args.target_id_file))
        catalog = build_import_catalog(
            args.bndl_root,
            report_paths=args.report,
            source_types=set(args.source_type),
            resource_graph_report_paths=args.resource_graph_report,
            target_resource_ids=target_ids,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # json.dump streams encoder chunks to the file. Avoid building a second
        # full-size JSON string in memory for large installed-game catalogues.
        with args.output.open("w", encoding="utf-8", newline="\n") as output:
            json.dump(catalog, output, indent=2, ensure_ascii=False)
            output.write("\n")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    summary = catalog["summary"]
    print(f"BND2 import catalog written: {args.output.resolve()}")
    print(
        f"Bundles scanned: {summary['bundle_files_scanned']}/"
        f"{summary['bundle_files_found']}; resource entries: "
        f"{summary['resource_table_entries_scanned']}"
    )
    print(
        f"Import-bearing resources inspected: {summary['resources_with_imports_scanned']}; "
        f"filtered edges: {summary['filtered_import_edges']}"
    )
    print(
        f"Edges resolved in scanned root: {summary['edges_resolved_in_scanned_root']}; "
        f"unresolved: {summary['edges_unresolved_in_scanned_root']}"
    )
    if summary["bundle_or_resource_errors"]:
        print(f"Bundle/resource errors: {summary['bundle_or_resource_errors']}")
    if catalog["filters"]["resource_graph_resource_ids"]:
        print(
            "Exact ResourceGraph ResourceIDs: "
            f"{catalog['filters']['resource_graph_resource_ids']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
