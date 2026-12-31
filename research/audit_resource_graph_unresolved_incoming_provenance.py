"""Aggregate import provenance for resources unresolved inside a vehicle HI/LO pair.

This is a read-only analysis of a previously published compact archive. It does
not open BNDLs, scan the installed game, or infer ResourceManager precedence.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research.audit_resource_graph_incoming_ownership import (
    ARCHIVE_PROFILE, ARCHIVE_SHA256, GT_R_ID, _counter_dict, _source_identity,
    _sorted_vehicle_ids,
)
from research.finalize_resource_graph_unresolved_imports import _StreamingJSONReader, _rid

AUDIT_PROFILE = "pc-retail-pair-unresolved-target-incoming-provenance-v1"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _new_target(matches: list[Any], sites: list[Any], matches_available: bool,
                sites_available: bool) -> dict[str, Any]:
    return {
        "edges": 0, "source_ids": set(), "vehicles": set(),
        "base_vehicles": set(), "mod_vehicles": set(), "bundles": {},
        "categories": defaultdict(int), "foreign_vehicle_edges": 0,
        "gtr_edges": 0, "base_foreign_edges": 0, "base_gtr_edges": 0,
        "mod_foreign_edges": 0, "non_vehicle_edges": 0,
        "base_non_vehicle_edges": 0, "base_vehicle_edges": 0, "mod_edges": 0,
        "matches": matches, "sites": sites,
        "matches_available": matches_available, "sites_available": sites_available,
    }


def _finish_target(resource_id: str, item: dict[str, Any]) -> dict[str, Any]:
    other = sorted(v for v in item["vehicles"] if v != GT_R_ID)
    base_foreign = sorted(v for v in item["base_vehicles"] if v != GT_R_ID)
    mod_foreign = sorted(v for v in item["mod_vehicles"] if v != GT_R_ID)
    if other:
        incoming_class = "cross_vehicle_reference"
    elif item["non_vehicle_edges"]:
        incoming_class = "non_vehicle_bundle_reference"
    elif item["edges"]:
        incoming_class = "gt_r_vehicle_sources_only"
    else:
        incoming_class = "no_incoming_reference_in_filtered_catalogue"
    if base_foreign:
        base_class = "cross_vehicle_reference"
    elif item["base_non_vehicle_edges"]:
        base_class = "non_vehicle_bundle_reference"
    elif item["base_gtr_edges"]:
        base_class = "gt_r_vehicle_sources_only"
    else:
        base_class = "no_base_incoming_reference_in_filtered_catalogue"

    source_bundles = []
    for path, data in sorted(item["bundles"].items()):
        source_bundles.append({
            "bundle": path, "category": data["category"],
            "vehicle_id": data["vehicle_id"], "is_mod": data["is_mod"],
            "incoming_edge_count": data["edges"],
            "distinct_source_resource_count": len(data["source_ids"]),
            "source_resource_ids": [f"0x{x:016X}" for x in sorted(data["source_ids"])],
            "source_type_edge_counts": _counter_dict(data["types"]),
            "source_stream_edge_counts": _counter_dict(data["streams"]),
        })

    match_categories: dict[str, int] = defaultdict(int)
    non_mod_copies = mod_copies = 0
    match_paths = set()
    for match in item["matches"]:
        if not isinstance(match, dict) or not isinstance(match.get("bundle"), str):
            continue
        identity = _source_identity(match["bundle"])
        match_paths.add(identity["bundle"])
        match_categories[identity["category"]] += 1
        if identity["is_mod"]:
            mod_copies += 1
        else:
            non_mod_copies += 1

    return {
        "resource_id": resource_id,
        "incoming_edge_count": item["edges"],
        "distinct_source_resource_count": len(item["source_ids"]),
        "distinct_source_vehicle_ids": _sorted_vehicle_ids(item["vehicles"]),
        "foreign_source_vehicle_ids": other,
        "foreign_source_base_vehicle_ids": base_foreign,
        "foreign_source_mod_vehicle_ids": mod_foreign,
        "gt_r_vehicle_incoming_edge_count": item["gtr_edges"],
        "foreign_vehicle_incoming_edge_count": item["foreign_vehicle_edges"],
        "base_gt_r_vehicle_incoming_edge_count": item["base_gtr_edges"],
        "base_foreign_vehicle_incoming_edge_count": item["base_foreign_edges"],
        "mod_foreign_vehicle_incoming_edge_count": item["mod_foreign_edges"],
        "base_non_vehicle_bundle_incoming_edge_count": item["base_non_vehicle_edges"],
        "non_vehicle_bundle_incoming_edge_count": item["non_vehicle_edges"],
        "base_vehicle_incoming_edge_count": item["base_vehicle_edges"],
        "mod_bundle_incoming_edge_count": item["mod_edges"],
        "source_category_edge_counts": _counter_dict(item["categories"]),
        "incoming_reference_class": incoming_class,
        "base_game_reference_class": base_class,
        "source_bundles": source_bundles,
        "target_matches_in_scanned_bundles": item["matches"],
        "target_matches_available_in_projection": item["matches_available"],
        "target_match_bundle_paths": sorted(match_paths),
        "target_match_copy_count": len(item["matches"]),
        "target_match_non_mod_copy_count": non_mod_copies,
        "target_match_mod_copy_count": mod_copies,
        "target_match_copy_source_categories": _counter_dict(match_categories),
        "unresolved_import_sites": item["sites"],
        "unresolved_import_sites_available_in_projection": item["sites_available"],
        "unresolved_import_site_count": len(item["sites"]),
    }


def audit_unresolved_target_provenance(
    input_path: Path, output_path: Path, *,
    expected_sha256: str | None = ARCHIVE_SHA256, overwrite: bool = False,
) -> dict[str, Any]:
    if not input_path.is_file():
        raise ValueError(f"input archive does not exist: {input_path}")
    if input_path.resolve() == output_path.resolve():
        raise ValueError("input and output paths must be different")
    if output_path.exists() and not overwrite:
        raise FileExistsError(f"output exists (pass --overwrite): {output_path}")
    digest = _sha256(input_path)
    if expected_sha256 and digest.lower() != expected_sha256.lower():
        raise ValueError(f"input SHA-256 mismatch: expected {expected_sha256}, got {digest}")

    reader = _StreamingJSONReader(input_path)
    header: dict[str, Any] = {}
    stats: dict[str, dict[str, Any]] = {}
    unresolved_ids: set[int] = set()
    all_ids: set[int] = set()
    observed_unresolved: set[int] = set()
    source_ids: set[int] = set()
    source_bundles: set[str] = set()
    category_edges: dict[str, int] = defaultdict(int)
    edge_count = graph_edges = unresolved_edges = 0
    saw_edges = False
    try:
        reader.expect("{")
        while reader.peek() != "}":
            key = reader.read_value()
            if not isinstance(key, str):
                raise ValueError("archive has a non-string top-level key")
            reader.expect(":")
            if key in header or (key == "edges" and saw_edges):
                raise ValueError(f"archive contains duplicate key {key!r}")
            if key != "edges":
                header[key] = reader.read_value()
                separator = reader.peek()
                if separator == ",":
                    reader.expect(",")
                elif separator != "}":
                    raise ValueError("malformed top-level archive object")
                continue

            saw_edges = True
            if header.get("profile") != ARCHIVE_PROFILE:
                raise ValueError("unexpected full incoming-edge archive profile")
            source_meta = header.get("source_catalog_metadata")
            projection = header.get("projection_summary")
            if not isinstance(source_meta, dict) or not isinstance(projection, dict):
                raise ValueError("archive lacks source_catalog_metadata/projection_summary")
            filters = source_meta.get("filters")
            if not isinstance(filters, dict):
                raise ValueError("archive lacks source catalogue filters")
            all_ids = {_rid(x, "exact target ID") for x in filters["exact_target_resource_ids"]}
            unresolved_ids = {
                _rid(x, "unresolved target ID")
                for x in filters["resource_graph_unresolved_import_target_resource_ids"]
            }
            declared = filters.get("resource_graph_unresolved_import_target_ids")
            if not isinstance(declared, int) or len(unresolved_ids) != declared:
                raise ValueError("unresolved ResourceID count does not match metadata")
            if not unresolved_ids.issubset(all_ids):
                raise ValueError("unresolved target IDs are outside exact target set")
            matches = header.get("target_matches_in_scanned_bundles_by_resource_id")
            sites = header.get("matched_unresolved_imports_by_resource_id")
            if not isinstance(matches, dict) or not isinstance(sites, dict):
                raise ValueError("archive lacks ResourceTable match/import provenance tables")
            for rid in unresolved_ids:
                key_id = f"0x{rid:016X}"
                stats[key_id] = _new_target(
                    matches.get(key_id, []), sites.get(key_id, []),
                    key_id in matches, key_id in sites,
                )

            reader.expect("[")
            while reader.peek() != "]":
                edge = reader.read_value()
                if not isinstance(edge, dict):
                    raise ValueError("edges array contains a non-object")
                edge_count += 1
                target_id = _rid(edge.get("target_resource_id"), "edge.target_resource_id")
                if target_id not in all_ids:
                    raise ValueError(f"edge target 0x{target_id:016X} is outside exact target set")
                if target_id not in unresolved_ids:
                    graph_edges += 1
                else:
                    unresolved_edges += 1
                    observed_unresolved.add(target_id)
                    source_id = _rid(edge.get("source_resource_id"), "edge.source_resource_id")
                    path = edge.get("source_bundle")
                    source_type = edge.get("source_type_id")
                    stream = edge.get("source_stream")
                    if not isinstance(path, str) or not path:
                        raise ValueError(f"edge {edge_count} lacks source_bundle")
                    if not isinstance(source_type, str) or not isinstance(stream, int):
                        raise ValueError(f"edge {edge_count} lacks source_type_id/source_stream")

                    identity = _source_identity(path)
                    item = stats[f"0x{target_id:016X}"]
                    item["edges"] += 1
                    item["source_ids"].add(source_id)
                    item["categories"][identity["category"]] += 1
                    if identity["vehicle_id"] is not None:
                        vehicle_id = identity["vehicle_id"]
                        item["vehicles"].add(vehicle_id)
                        if vehicle_id == GT_R_ID:
                            item["gtr_edges"] += 1
                        else:
                            item["foreign_vehicle_edges"] += 1
                        if identity["is_mod"]:
                            item["mod_vehicles"].add(vehicle_id)
                            if vehicle_id != GT_R_ID:
                                item["mod_foreign_edges"] += 1
                        else:
                            item["base_vehicles"].add(vehicle_id)
                            item["base_vehicle_edges"] += 1
                            if vehicle_id == GT_R_ID:
                                item["base_gtr_edges"] += 1
                            else:
                                item["base_foreign_edges"] += 1
                    else:
                        item["non_vehicle_edges"] += 1
                        if not identity["is_mod"]:
                            item["base_non_vehicle_edges"] += 1
                    if identity["is_mod"]:
                        item["mod_edges"] += 1

                    bundle = item["bundles"].setdefault(identity["bundle"], {
                        "category": identity["category"], "vehicle_id": identity["vehicle_id"],
                        "is_mod": identity["is_mod"], "edges": 0, "source_ids": set(),
                        "types": defaultdict(int), "streams": defaultdict(int),
                    })
                    bundle["edges"] += 1
                    bundle["source_ids"].add(source_id)
                    bundle["types"][source_type] += 1
                    bundle["streams"][str(stream)] += 1
                    source_ids.add(source_id)
                    source_bundles.add(identity["bundle"])
                    category_edges[identity["category"]] += 1

                separator = reader.peek()
                if separator == ",":
                    reader.expect(",")
                elif separator != "]":
                    raise ValueError("malformed edges array")
            reader.expect("]")
            separator = reader.peek()
            if separator == ",":
                reader.expect(",")
            elif separator != "}":
                raise ValueError("malformed top-level archive object")
        reader.expect("}")
        reader.finish()
    finally:
        reader.close()

    if not saw_edges:
        raise ValueError("archive lacks edges array")
    projection = header["projection_summary"]
    expected_total = projection.get("source_filtered_edge_count")
    expected_graph = projection.get("graph_node_incoming_edge_count")
    expected_unresolved = projection.get("unresolved_import_target_incoming_edge_count")
    if edge_count != expected_total:
        raise ValueError(f"total edge count does not reconcile: read {edge_count}, expected {expected_total}")
    if graph_edges != expected_graph:
        raise ValueError(f"graph-node edge count does not reconcile: read {graph_edges}, expected {expected_graph}")
    if unresolved_edges != expected_unresolved:
        raise ValueError(f"unresolved edge count does not reconcile: read {unresolved_edges}, expected {expected_unresolved}")
    if unresolved_edges != sum(x["edges"] for x in stats.values()):
        raise ValueError("per-unresolved-target edge totals do not reconcile")

    finalized = [_finish_target(rid, item) for rid, item in sorted(stats.items())]
    classes: dict[str, int] = defaultdict(int)
    base_classes: dict[str, int] = defaultdict(int)
    base_vehicles: set[int] = set()
    mod_vehicles: set[int] = set()
    base_cross = mod_only_cross = 0
    match_total = targets_non_mod = targets_mod_only = 0
    for target in finalized:
        classes[target["incoming_reference_class"]] += 1
        base_classes[target["base_game_reference_class"]] += 1
        base_vehicles.update(target["foreign_source_base_vehicle_ids"])
        mod_vehicles.update(target["foreign_source_mod_vehicle_ids"])
        if target["base_game_reference_class"] == "cross_vehicle_reference":
            base_cross += 1
        elif target["foreign_source_mod_vehicle_ids"]:
            mod_only_cross += 1
        match_total += target["target_match_copy_count"]
        if target["target_match_non_mod_copy_count"]:
            targets_non_mod += 1
        elif target["target_match_mod_copy_count"]:
            targets_mod_only += 1

    summary = {
        "source_archive_sha256": digest,
        "total_source_archive_edges": edge_count,
        "graph_node_edges_not_aggregated_by_this_report": graph_edges,
        "unresolved_target_edges_aggregated": unresolved_edges,
        "unresolved_targets_audited": len(finalized),
        "unresolved_targets_with_incoming_edges": len(observed_unresolved),
        "unresolved_targets_without_incoming_edges": len(unresolved_ids) - len(observed_unresolved),
        "distinct_source_resource_ids": len(source_ids),
        "distinct_source_bundles": len(source_bundles),
        "targets_with_base_cross_vehicle_reference": base_cross,
        "targets_with_mod_only_cross_vehicle_reference": mod_only_cross,
        "distinct_base_foreign_source_vehicle_ids": len(base_vehicles),
        "distinct_mod_foreign_source_vehicle_ids": len(mod_vehicles),
        "targets_by_reference_class": _counter_dict(classes),
        "targets_by_base_game_reference_class": _counter_dict(base_classes),
        "incoming_edges_by_source_bundle_category": _counter_dict(category_edges),
        "resource_table_copies_reported": match_total,
        "targets_with_non_mod_resource_table_copy": targets_non_mod,
        "targets_with_mod_only_resource_table_copies": targets_mod_only,
    }
    result = {
        "profile": AUDIT_PROFILE, "read_only": True, "write_performed": False,
        "source_archive": {
            "file_name": input_path.name, "sha256": digest,
            "profile": header["profile"],
            "git_blob_sha": "fc892b7d8f9f7a26f69fa1a9dd9681ee940be95d",
        },
        "methodology": {
            "scope": "Incoming import-edge provenance for all ResourceIDs unresolved inside the supplied GT-R HI/LO pair.",
            "limitations": [
                "Unresolved means absent from the source HI/LO ResourceTables only, not absent from the installed game.",
                "Source-bundle classification is lexical and does not infer a runtime mount order.",
                "ResourceTable match rows establish presence in the scanned catalogue only, not payload equivalence, runtime mounting, resolver winner or permission to omit a package copy.",
                "Incoming references are provenance evidence, not proof of package ownership or globally shared semantics.",
                "ResourceManager duplicate-context precedence remains unresolved; no first-hit/last-hit policy is inferred.",
            ],
        },
        "summary": summary,
        "unresolved_target_audits": finalized,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=output_path.name + ".", suffix=".tmp", dir=output_path.parent)
    import os
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        with temp_path.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        temp_path.replace(output_path)
    finally:
        temp_path.unlink(missing_ok=True)
    return {"output_path": str(output_path.resolve()), "sha256": _sha256(output_path),
            "bytes": output_path.stat().st_size, **summary}


def main() -> int:
    parser = argparse.ArgumentParser(description="Aggregate provenance for pair-unresolved vehicle resources.")
    parser.add_argument("--input-archive", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--expected-sha256", default=ARCHIVE_SHA256)
    parser.add_argument("--no-sha256-check", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    try:
        result = audit_unresolved_target_provenance(
            args.input_archive, args.output,
            expected_sha256=None if args.no_sha256_check else args.expected_sha256,
            overwrite=args.overwrite,
        )
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2
    print(f"Pair-unresolved targets audited: {result['unresolved_targets_audited']}")
    print(f"Incoming edges aggregated: {result['unresolved_target_edges_aggregated']}")
    print(f"Targets with base cross-vehicle refs: {result['targets_with_base_cross_vehicle_reference']}")
    print(f"Targets with non-mod ResourceTable copies: {result['targets_with_non_mod_resource_table_copy']}")
    print(f"Output: {result['output_path']}")
    print(f"Bytes: {result['bytes']}")
    print(f"SHA-256: {result['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
