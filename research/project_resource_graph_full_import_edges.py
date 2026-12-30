"""Project the complete GT-R ResourceGraph incoming-edge catalogue into a compact archive.

The raw scanner catalogue contains all filtered incoming edges targeting the 241
ResourceGraph node IDs and the 94 unresolved import target IDs. This script reads
that large JSON incrementally, preserves every edge's exact source/import fields,
and deduplicates target presence/provenance metadata by full 64-bit ResourceID.

It is read-only with respect to the input. It never opens or rescans BNDL files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import tempfile
from typing import Any

from research.finalize_resource_graph_unresolved_imports import (
    _StreamingJSONReader,
    _rid,
)


DEDUPLICATED_EDGE_FIELDS = {
    "target_matches_in_scanned_bundles",
    "matched_resource_graph_nodes",
    "matched_unresolved_resource_graph_imports",
}


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _remember_consistent(
    mapping: dict[str, Any],
    resource_id: str,
    value: Any,
    *,
    label: str,
) -> None:
    if resource_id not in mapping:
        mapping[resource_id] = value
        return
    if _canonical(mapping[resource_id]) != _canonical(value):
        raise ValueError(
            f"{label} changed between repeated edges for ResourceID {resource_id}"
        )


def _validate_source_metadata(metadata: dict[str, Any]) -> tuple[set[int], set[int]]:
    if metadata.get("read_only") is not True or metadata.get("write_performed") is not False:
        raise ValueError("raw catalogue must declare read_only=true and write_performed=false")

    filters = metadata.get("filters")
    summary = metadata.get("summary")
    if not isinstance(filters, dict) or not isinstance(summary, dict):
        raise ValueError("raw catalogue lacks filters/summary metadata")

    graph_ids = filters.get("exact_target_resource_ids")
    if not isinstance(graph_ids, list) or not graph_ids:
        raise ValueError("raw catalogue lacks exact_target_resource_ids")
    all_ids = {_rid(value, "filters.exact_target_resource_ids") for value in graph_ids}
    if len(all_ids) != len(graph_ids):
        raise ValueError("raw catalogue exact_target_resource_ids contains duplicates")

    node_count = filters.get("resource_graph_node_resource_ids")
    unresolved_count = filters.get("resource_graph_unresolved_import_target_ids")
    graph_count = filters.get("resource_graph_resource_ids")
    if not all(isinstance(value, int) for value in (node_count, unresolved_count, graph_count)):
        raise ValueError("raw catalogue graph target counts are missing or invalid")
    if node_count + unresolved_count != graph_count or len(all_ids) != graph_count:
        raise ValueError(
            "raw catalogue graph target counts do not reconcile "
            f"(nodes={node_count}, unresolved={unresolved_count}, all={graph_count}, ids={len(all_ids)})"
        )

    unresolved_values = filters.get("resource_graph_unresolved_import_target_resource_ids")
    if not isinstance(unresolved_values, list):
        raise ValueError("raw catalogue lacks exact unresolved import target IDs")
    unresolved_ids = {
        _rid(value, "filters.resource_graph_unresolved_import_target_resource_ids")
        for value in unresolved_values
    }
    if len(unresolved_ids) != unresolved_count:
        raise ValueError("raw catalogue unresolved target IDs do not match declared count")
    if not unresolved_ids.issubset(all_ids):
        raise ValueError("unresolved target IDs are not a subset of exact graph target IDs")

    expected_edges = summary.get("filtered_import_edges")
    if not isinstance(expected_edges, int) or expected_edges < 0:
        raise ValueError("raw catalogue filtered_import_edges is missing or invalid")
    if summary.get("bundle_or_resource_errors") != 0:
        raise ValueError("raw catalogue has scan errors; refusing to archive an incomplete scan")
    if summary.get("bundle_files_scanned") != summary.get("bundle_files_found"):
        raise ValueError("raw catalogue did not scan every discovered BNDL")

    return all_ids, unresolved_ids


def project_full_import_catalogue(input_path: Path, output_path: Path, *, overwrite: bool = False) -> dict[str, Any]:
    if not input_path.is_file():
        raise ValueError(f"raw catalogue does not exist: {input_path}")
    if input_path.resolve() == output_path.resolve():
        raise ValueError("input and output paths must be different")
    if output_path.exists() and not overwrite:
        raise FileExistsError(f"output already exists (pass --overwrite to replace): {output_path}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    edge_temp_path: Path | None = None
    final_temp_path: Path | None = None
    reader = _StreamingJSONReader(input_path)

    metadata: dict[str, Any] = {}
    target_matches: dict[str, Any] = {}
    graph_node_uses: dict[str, Any] = {}
    unresolved_target_uses: dict[str, Any] = {}
    edge_count = 0
    node_edge_count = 0
    unresolved_edge_count = 0
    distinct_edge_target_ids: set[int] = set()
    distinct_source_ids: set[int] = set()
    distinct_source_bundles: set[str] = set()
    edges_seen = False

    try:
        fd, edge_temp_name = tempfile.mkstemp(
            prefix=output_path.name + ".",
            suffix=".edges.tmp",
            dir=output_path.parent,
        )
        import os
        os.close(fd)
        edge_temp_path = Path(edge_temp_name)

        with edge_temp_path.open("w", encoding="utf-8", newline="\n") as edge_writer:
            reader.expect("{")
            while reader.peek() != "}":
                key = reader.read_value()
                if not isinstance(key, str):
                    raise ValueError("raw catalogue contains a non-string top-level key")
                reader.expect(":")
                if key in metadata or (key == "edges" and edges_seen):
                    raise ValueError(f"raw catalogue contains duplicate key {key!r}")

                if key != "edges":
                    metadata[key] = reader.read_value()
                else:
                    edges_seen = True
                    all_ids, unresolved_ids = _validate_source_metadata(metadata)
                    reader.expect("[")
                    while reader.peek() != "]":
                        edge = reader.read_value()
                        if not isinstance(edge, dict):
                            raise ValueError("raw catalogue edges array contains a non-object")

                        target_id = _rid(edge.get("target_resource_id"), "edge.target_resource_id")
                        target_key = f"0x{target_id:016X}"
                        if target_id not in all_ids:
                            raise ValueError(
                                f"edge target {target_key} is outside exact ResourceGraph target set"
                            )

                        source_bundle = edge.get("source_bundle")
                        source_id = _rid(edge.get("source_resource_id"), "edge.source_resource_id")
                        source_type_id = edge.get("source_type_id")
                        source_stream = edge.get("source_stream")
                        import_index = edge.get("import_index")
                        if not isinstance(source_bundle, str) or not source_bundle:
                            raise ValueError(f"edge targeting {target_key} lacks source_bundle")
                        if not isinstance(source_type_id, str) or not source_type_id:
                            raise ValueError(f"edge targeting {target_key} lacks source_type_id")
                        if not isinstance(source_stream, int) or not isinstance(import_index, int):
                            raise ValueError(f"edge targeting {target_key} lacks source_stream/import_index")
                        required_edge_fields = {
                            "raw_offset", "offset", "raw_offset_high_bit", "padding",
                            "target_low32", "target_match_count", "target_resolved_in_scan",
                        }
                        missing_edge_fields = required_edge_fields - set(edge)
                        if missing_edge_fields:
                            raise ValueError(
                                f"edge targeting {target_key} lacks fields {sorted(missing_edge_fields)}"
                            )

                        expected_low32 = f"0x{target_id & 0xFFFFFFFF:08X}"
                        if edge.get("target_low32") != expected_low32:
                            raise ValueError(f"edge target_low32 mismatch for {target_key}")
                        if not isinstance(edge.get("raw_offset"), int) or not isinstance(edge.get("offset"), int):
                            raise ValueError(f"edge targeting {target_key} has invalid offsets")
                        if not isinstance(edge.get("raw_offset_high_bit"), bool):
                            raise ValueError(f"edge targeting {target_key} has invalid raw_offset_high_bit")
                        if not isinstance(edge.get("padding"), int):
                            raise ValueError(f"edge targeting {target_key} has invalid padding")

                        matches = edge.get("target_matches_in_scanned_bundles")
                        graph_uses = edge.get("matched_resource_graph_nodes")
                        unresolved_uses = edge.get("matched_unresolved_resource_graph_imports")
                        report_uses = edge.get("matched_report_uses")
                        if not isinstance(matches, list):
                            raise ValueError(f"edge targeting {target_key} lacks target match list")
                        if not isinstance(graph_uses, list) or not isinstance(unresolved_uses, list):
                            raise ValueError(f"edge targeting {target_key} lacks ResourceGraph provenance arrays")
                        if not isinstance(report_uses, list):
                            raise ValueError(f"edge targeting {target_key} lacks matched_report_uses array")
                        if edge.get("target_match_count") != len(matches):
                            raise ValueError(f"edge target match count mismatch for {target_key}")
                        if edge.get("target_resolved_in_scan") is not bool(matches):
                            raise ValueError(f"edge resolved flag mismatch for {target_key}")

                        _remember_consistent(target_matches, target_key, matches, label="target matches")
                        _remember_consistent(graph_node_uses, target_key, graph_uses, label="ResourceGraph node provenance")
                        _remember_consistent(
                            unresolved_target_uses,
                            target_key,
                            unresolved_uses,
                            label="unresolved-import provenance",
                        )

                        edge_projection = {
                            field: value
                            for field, value in edge.items()
                            if field not in DEDUPLICATED_EDGE_FIELDS
                        }
                        # Normalize the full ID but preserve all other scanner fields verbatim.
                        edge_projection["target_resource_id"] = target_key
                        edge_projection["source_resource_id"] = f"0x{source_id:016X}"
                        edge_writer.write(
                            json.dumps(edge_projection, ensure_ascii=False, separators=(",", ":"))
                        )
                        edge_writer.write("\n")

                        edge_count += 1
                        distinct_edge_target_ids.add(target_id)
                        distinct_source_ids.add(source_id)
                        distinct_source_bundles.add(source_bundle)
                        if target_id in unresolved_ids:
                            unresolved_edge_count += 1
                        else:
                            node_edge_count += 1

                        separator = reader.peek()
                        if separator == ",":
                            reader.expect(",")
                        elif separator != "]":
                            raise ValueError("malformed edges array in raw catalogue")

                    reader.expect("]")

                separator = reader.peek()
                if separator == ",":
                    reader.expect(",")
                elif separator != "}":
                    raise ValueError("malformed top-level object in raw catalogue")

            reader.expect("}")
            reader.finish()
    except BaseException:
        if edge_temp_path is not None:
            edge_temp_path.unlink(missing_ok=True)
        raise
    finally:
        reader.close()

    if not edges_seen:
        raise ValueError("raw catalogue lacks edges array")

    filters = metadata.get("filters")
    summary = metadata.get("summary")
    all_ids, unresolved_ids = _validate_source_metadata(metadata)
    expected_edges = summary["filtered_import_edges"]
    if edge_count != expected_edges:
        raise ValueError(f"edge count mismatch: read {edge_count}, summary says {expected_edges}")
    if node_edge_count + unresolved_edge_count != edge_count:
        raise ValueError("node/unresolved edge totals do not reconcile")
    if distinct_edge_target_ids - all_ids:
        raise ValueError("edge target set contains out-of-graph IDs")

    projection_summary = {
        "source_catalog_profile": metadata.get("profile"),
        "source_filtered_edge_count": edge_count,
        "graph_node_incoming_edge_count": node_edge_count,
        "unresolved_import_target_incoming_edge_count": unresolved_edge_count,
        "distinct_edge_target_resource_ids": len(distinct_edge_target_ids),
        "distinct_source_resource_ids": len(distinct_source_ids),
        "distinct_source_bundles": len(distinct_source_bundles),
        "resource_graph_node_resource_ids": filters["resource_graph_node_resource_ids"],
        "unresolved_import_target_resource_ids": filters["resource_graph_unresolved_import_target_ids"],
        "all_exact_graph_target_resource_ids": filters["resource_graph_resource_ids"],
        "target_match_tables_deduplicated": len(target_matches),
        "node_provenance_tables_deduplicated": len(graph_node_uses),
        "unresolved_provenance_tables_deduplicated": len(unresolved_target_uses),
        "edge_fields_preserved": sorted([
            "source_bundle", "source_resource_id", "source_type_id", "source_stream",
            "import_index", "raw_offset", "offset", "raw_offset_high_bit", "padding",
            "target_resource_id", "target_low32", "target_match_count",
            "target_resolved_in_scan", "matched_report_uses"
        ]),
        "read_only": True,
        "write_performed": False,
    }

    header = {
        "profile": "pc-retail-resource-graph-full-incoming-edge-projection-v1",
        "read_only": True,
        "write_performed": False,
        "projection_summary": projection_summary,
        "source_catalog_metadata": metadata,
        "target_matches_in_scanned_bundles_by_resource_id": target_matches,
        "matched_resource_graph_nodes_by_resource_id": graph_node_uses,
        "matched_unresolved_imports_by_resource_id": unresolved_target_uses,
    }

    try:
        fd, final_temp_name = tempfile.mkstemp(
            prefix=output_path.name + ".",
            suffix=".tmp",
            dir=output_path.parent,
        )
        import os
        os.close(fd)
        final_temp_path = Path(final_temp_name)

        with final_temp_path.open("w", encoding="utf-8", newline="\n") as output:
            output.write("{")
            first = True
            for key, value in header.items():
                if not first:
                    output.write(",")
                first = False
                json.dump(key, output, ensure_ascii=False)
                output.write(":")
                json.dump(value, output, ensure_ascii=False, separators=(",", ":"))
            if not first:
                output.write(",")
            json.dump("edges", output)
            output.write(":[")

            with edge_temp_path.open("r", encoding="utf-8") as edge_reader:
                first_edge = True
                for line in edge_reader:
                    edge_json = line.strip()
                    if not edge_json:
                        continue
                    if not first_edge:
                        output.write(",")
                    first_edge = False
                    output.write(edge_json)

            output.write("]}\n")

        final_temp_path.replace(output_path)
        final_temp_path = None
    finally:
        if edge_temp_path is not None:
            edge_temp_path.unlink(missing_ok=True)
        if final_temp_path is not None:
            final_temp_path.unlink(missing_ok=True)

    digest = hashlib.sha256()
    output_bytes = 0
    with output_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            output_bytes += len(chunk)
            digest.update(chunk)

    return {
        "input_path": str(input_path.resolve()),
        "output_path": str(output_path.resolve()),
        "source_filtered_edge_count": edge_count,
        "graph_node_incoming_edge_count": node_edge_count,
        "unresolved_import_target_incoming_edge_count": unresolved_edge_count,
        "distinct_edge_target_resource_ids": len(distinct_edge_target_ids),
        "distinct_source_resource_ids": len(distinct_source_ids),
        "distinct_source_bundles": len(distinct_source_bundles),
        "output_bytes": output_bytes,
        "output_sha256": digest.hexdigest(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compact the complete incoming-edge provenance for a GT-R ResourceGraph without loading the raw JSON or rescanning BNDLs."
    )
    parser.add_argument("--input-catalog", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    try:
        result = project_full_import_catalogue(
            args.input_catalog,
            args.output,
            overwrite=args.overwrite,
        )
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2

    print(f"Full filtered edges preserved: {result['source_filtered_edge_count']}")
    print(f"Incoming edges to 241 graph nodes: {result['graph_node_incoming_edge_count']}")
    print(f"Incoming edges to 94 unresolved targets: {result['unresolved_import_target_incoming_edge_count']}")
    print(f"Distinct source ResourceIDs: {result['distinct_source_resource_ids']}")
    print(f"Distinct source BNDLs: {result['distinct_source_bundles']}")
    print(f"Output bytes: {result['output_bytes']}")
    print(f"SHA-256: {result['output_sha256']}")
    print(f"Manifest: {result['output_path']}")
    print("Read-only projection: raw catalogue unchanged; no BNDLs were opened.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
