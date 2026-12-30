"""Audit incoming references to the 241 GT-R ResourceGraph nodes.

Reads only the published compact incoming-edge archive. It does not open BNDLs,
does not scan the game install, and never modifies the input archive.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.finalize_resource_graph_unresolved_imports import _StreamingJSONReader, _rid

ARCHIVE_SHA256 = "42c00db9457ef03e3bfb35fbf4d0ca5adc0ccb68f802099cd33ecda084fffbd6"
ARCHIVE_PROFILE = "pc-retail-resource-graph-full-incoming-edge-projection-v1"
AUDIT_PROFILE = "pc-retail-resource-graph-incoming-ownership-audit-v1"
GT_R_ID = 435169
VEHICLE_RE = re.compile(r"(?:^|[/\\])VEH[_-]?(\d{3,10})(?=[_./\\-]|$)", re.IGNORECASE)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source_identity(bundle: str) -> dict[str, Any]:
    normalized = bundle.replace("\\", "/").lstrip("./")
    parts = [part for part in normalized.split("/") if part]
    lowered = [part.lower() for part in parts]
    match = VEHICLE_RE.search("/" + normalized)
    vehicle_id = int(match.group(1)) if match else None
    is_mod = "mods" in lowered

    if is_mod:
        category = "mod"
    elif vehicle_id is not None:
        category = "vehicle"
    elif not parts:
        category = "unknown"
    else:
        first = parts[0].upper()
        base = parts[-1].upper()
        if first == "SOUND" or base.startswith("SOUND"):
            category = "sound"
        elif base.startswith("SHADERS"):
            category = "shaders"
        elif base.startswith("GLOBAL"):
            category = "global"
        elif first in {"VEHICLES", "VEHICLE"}:
            category = "vehicle-unidentified"
        else:
            category = "other:" + first
    return {
        "bundle": normalized,
        "category": category,
        "vehicle_id": vehicle_id,
        "is_mod": is_mod,
    }


def _counter_dict(values: dict[str, int]) -> dict[str, int]:
    return {key: values[key] for key in sorted(values)}


def _sorted_vehicle_ids(values: set[int]) -> list[int]:
    return sorted(values)


def audit_incoming_ownership(
    input_path: Path,
    output_path: Path,
    *,
    expected_sha256: str | None = ARCHIVE_SHA256,
    overwrite: bool = False,
) -> dict[str, Any]:
    if not input_path.is_file():
        raise ValueError(f"input archive does not exist: {input_path}")
    if input_path.resolve() == output_path.resolve():
        raise ValueError("input and output paths must be different")
    if output_path.exists() and not overwrite:
        raise FileExistsError(f"output exists (pass --overwrite): {output_path}")

    actual_sha256 = _sha256(input_path)
    if expected_sha256 and actual_sha256.lower() != expected_sha256.lower():
        raise ValueError(
            f"input SHA-256 mismatch: expected {expected_sha256}, got {actual_sha256}"
        )

    reader = _StreamingJSONReader(input_path)
    header: dict[str, Any] = {}
    edge_count = node_edge_count = unresolved_edge_count = 0
    target_stats: dict[str, dict[str, Any]] = {}
    bundle_stats: dict[str, dict[str, Any]] = {}
    source_id_set: set[int] = set()
    target_id_set: set[int] = set()
    observed_edge_target_ids: set[int] = set()
    all_ids: set[int] = set()
    unresolved_ids: set[int] = set()
    graph_ids: set[int] = set()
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
            else:
                saw_edges = True
                if header.get("profile") != ARCHIVE_PROFILE:
                    raise ValueError("unexpected full incoming-edge archive profile")
                source_meta = header.get("source_catalog_metadata")
                if not isinstance(source_meta, dict):
                    raise ValueError("archive lacks source_catalog_metadata")
                filters = source_meta.get("filters")
                projection = header.get("projection_summary")
                if not isinstance(filters, dict) or not isinstance(projection, dict):
                    raise ValueError("archive lacks filters/projection_summary")
                all_ids = {_rid(value, "exact target ID") for value in filters["exact_target_resource_ids"]}
                unresolved_ids = {
                    _rid(value, "unresolved target ID")
                    for value in filters["resource_graph_unresolved_import_target_resource_ids"]
                }
                node_map = header.get("matched_resource_graph_nodes_by_resource_id")
                match_map = header.get("target_matches_in_scanned_bundles_by_resource_id")
                if not isinstance(node_map, dict) or not isinstance(match_map, dict):
                    raise ValueError("archive lacks deduplicated node/match provenance tables")
                declared_node_count = filters.get("resource_graph_node_resource_ids")
                declared_unresolved_count = filters.get("resource_graph_unresolved_import_target_ids")
                declared_total_count = filters.get("resource_graph_resource_ids")
                if not all(isinstance(value, int) for value in (
                    declared_node_count, declared_unresolved_count, declared_total_count
                )):
                    raise ValueError("archive has invalid ResourceGraph target counts")

                # These are the actual graph-node IDs. The provenance maps are
                # populated only for targets that occur in the incoming-edge
                # array, and therefore are NOT the authoritative graph inventory.
                graph_ids = all_ids - unresolved_ids
                if len(graph_ids) != declared_node_count:
                    raise ValueError("ResourceGraph node ID count does not match metadata")
                if len(unresolved_ids) != declared_unresolved_count:
                    raise ValueError("unresolved target ID count does not match metadata")
                if len(all_ids) != declared_total_count:
                    raise ValueError("total ResourceGraph target ID count does not match metadata")
                if graph_ids | unresolved_ids != all_ids or graph_ids & unresolved_ids:
                    raise ValueError("graph/unresolved target IDs do not partition exact target IDs")

                unresolved_map = header.get("matched_unresolved_imports_by_resource_id")
                if not isinstance(unresolved_map, dict):
                    raise ValueError("archive lacks deduplicated unresolved provenance table")
                provenance_maps = {
                    "target-match": match_map,
                    "graph-node": node_map,
                    "unresolved": unresolved_map,
                }
                for label, mapping in provenance_maps.items():
                    for key_id in mapping:
                        value = _rid(key_id, f"{label} provenance key")
                        if value not in all_ids or key_id != f"0x{value:016X}":
                            raise ValueError(f"{label} provenance table has an invalid target key")
                map_key_sets = {label: set(mapping) for label, mapping in provenance_maps.items()}
                if not (
                    map_key_sets["target-match"]
                    == map_key_sets["graph-node"]
                    == map_key_sets["unresolved"]
                ):
                    raise ValueError("deduplicated provenance tables do not cover the same observed edge targets")

                # Report every one of the 241 graph nodes, even when it has no
                # incoming edge in this filtered catalogue. Such a node has
                # empty incoming provenance; it is not missing from the graph.
                for value in graph_ids:
                    key_id = f"0x{value:016X}"
                    target_stats[key_id] = {
                        "incoming_edge_count": 0,
                        "source_resource_ids": set(),
                        "source_vehicle_ids": set(),
                        "base_source_vehicle_ids": set(),
                        "mod_source_vehicle_ids": set(),
                        "source_bundles": {},
                        "source_category_edge_counts": defaultdict(int),
                        "foreign_vehicle_edge_count": 0,
                        "gt_r_vehicle_edge_count": 0,
                        "base_foreign_vehicle_edge_count": 0,
                        "base_gt_r_vehicle_edge_count": 0,
                        "mod_foreign_vehicle_edge_count": 0,
                        "non_vehicle_edge_count": 0,
                        "base_non_vehicle_edge_count": 0,
                        "base_vehicle_edge_count": 0,
                        "mod_edge_count": 0,
                        "graph_node_uses": node_map.get(key_id, []),
                        "target_matches": match_map.get(key_id, []),
                        "graph_node_uses_available": key_id in node_map,
                        "target_matches_available": key_id in match_map,
                    }

                reader.expect("[")
                while reader.peek() != "]":
                    edge = reader.read_value()
                    if not isinstance(edge, dict):
                        raise ValueError("edges array contains a non-object")
                    edge_count += 1
                    target_id = _rid(edge.get("target_resource_id"), "edge.target_resource_id")
                    target_key = f"0x{target_id:016X}"
                    if target_id not in all_ids:
                        raise ValueError(f"edge target {target_key} is outside exact target set")
                    observed_edge_target_ids.add(target_id)
                    source_id = _rid(edge.get("source_resource_id"), "edge.source_resource_id")
                    bundle = edge.get("source_bundle")
                    source_type = edge.get("source_type_id")
                    stream = edge.get("source_stream")
                    if not isinstance(bundle, str) or not bundle:
                        raise ValueError(f"edge {edge_count} lacks source_bundle")
                    if not isinstance(source_type, str) or not isinstance(stream, int):
                        raise ValueError(f"edge {edge_count} lacks source_type_id/source_stream")

                    if target_id in unresolved_ids:
                        unresolved_edge_count += 1
                    else:
                        node_edge_count += 1
                        identity = _source_identity(bundle)
                        target = target_stats[target_key]
                        target["incoming_edge_count"] += 1
                        target["source_resource_ids"].add(source_id)
                        if identity["vehicle_id"] is not None:
                            source_vehicle_id = identity["vehicle_id"]
                            target["source_vehicle_ids"].add(source_vehicle_id)
                            if source_vehicle_id == GT_R_ID:
                                target["gt_r_vehicle_edge_count"] += 1
                            else:
                                target["foreign_vehicle_edge_count"] += 1

                            if identity["is_mod"]:
                                target["mod_source_vehicle_ids"].add(source_vehicle_id)
                                if source_vehicle_id != GT_R_ID:
                                    target["mod_foreign_vehicle_edge_count"] += 1
                            else:
                                target["base_source_vehicle_ids"].add(source_vehicle_id)
                                target["base_vehicle_edge_count"] += 1
                                if source_vehicle_id == GT_R_ID:
                                    target["base_gt_r_vehicle_edge_count"] += 1
                                else:
                                    target["base_foreign_vehicle_edge_count"] += 1
                        else:
                            target["non_vehicle_edge_count"] += 1
                            if not identity["is_mod"]:
                                target["base_non_vehicle_edge_count"] += 1
                        if identity["is_mod"]:
                            target["mod_edge_count"] += 1
                        target["source_category_edge_counts"][identity["category"]] += 1

                        per_bundle = target["source_bundles"].setdefault(
                            identity["bundle"],
                            {
                                "category": identity["category"],
                                "vehicle_id": identity["vehicle_id"],
                                "is_mod": identity["is_mod"],
                                "edge_count": 0,
                                "source_resource_ids": set(),
                                "source_type_edge_counts": defaultdict(int),
                                "source_stream_edge_counts": defaultdict(int),
                            },
                        )
                        per_bundle["edge_count"] += 1
                        per_bundle["source_resource_ids"].add(source_id)
                        per_bundle["source_type_edge_counts"][source_type] += 1
                        per_bundle["source_stream_edge_counts"][str(stream)] += 1

                        global_bundle = bundle_stats.setdefault(
                            identity["bundle"],
                            {
                                "category": identity["category"],
                                "vehicle_id": identity["vehicle_id"],
                                "is_mod": identity["is_mod"],
                                "edge_count": 0,
                                "target_resource_ids": set(),
                                "source_resource_ids": set(),
                                "source_type_edge_counts": defaultdict(int),
                            },
                        )
                        global_bundle["edge_count"] += 1
                        global_bundle["target_resource_ids"].add(target_id)
                        global_bundle["source_resource_ids"].add(source_id)
                        global_bundle["source_type_edge_counts"][source_type] += 1
                        source_id_set.add(source_id)
                        target_id_set.add(target_id)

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
    expected_nodes = projection.get("graph_node_incoming_edge_count")
    expected_unresolved = projection.get("unresolved_import_target_incoming_edge_count")
    if (edge_count, node_edge_count, unresolved_edge_count) != (
        expected_total, expected_nodes, expected_unresolved
    ):
        raise ValueError(
            "edge totals do not reconcile with projection_summary: "
            f"read {(edge_count, node_edge_count, unresolved_edge_count)}, "
            f"expected {(expected_total, expected_nodes, expected_unresolved)}"
        )
    if node_edge_count != sum(item["incoming_edge_count"] for item in target_stats.values()):
        raise ValueError("per-target edge totals do not reconcile")

    observed_target_keys = {f"0x{value:016X}" for value in observed_edge_target_ids}
    for label in (
        "target_matches_in_scanned_bundles_by_resource_id",
        "matched_resource_graph_nodes_by_resource_id",
        "matched_unresolved_imports_by_resource_id",
    ):
        mapping = header[label]
        if set(mapping) != observed_target_keys:
            raise ValueError(
                f"{label} keys do not match the targets actually present in the edge array"
            )
    expected_distinct_targets = projection.get("distinct_edge_target_resource_ids")
    if expected_distinct_targets is not None and len(observed_edge_target_ids) != expected_distinct_targets:
        raise ValueError("distinct edge-target count does not reconcile with projection_summary")
    if not target_id_set.issubset(graph_ids):
        raise ValueError("a graph-node edge was aggregated outside the graph-node set")

    finalized_targets = []
    for target_key, item in sorted(target_stats.items()):
        source_bundles = []
        for bundle, details in sorted(item["source_bundles"].items()):
            source_bundles.append({
                "bundle": bundle,
                "category": details["category"],
                "vehicle_id": details["vehicle_id"],
                "is_mod": details["is_mod"],
                "incoming_edge_count": details["edge_count"],
                "distinct_source_resource_count": len(details["source_resource_ids"]),
                "source_resource_ids": [f"0x{value:016X}" for value in sorted(details["source_resource_ids"])],
                "source_type_edge_counts": _counter_dict(details["source_type_edge_counts"]),
                "source_stream_edge_counts": _counter_dict(details["source_stream_edge_counts"]),
            })
        other_vehicle_ids = sorted(
            vehicle_id for vehicle_id in item["source_vehicle_ids"] if vehicle_id != GT_R_ID
        )
        base_foreign_vehicle_ids = sorted(
            vehicle_id for vehicle_id in item["base_source_vehicle_ids"] if vehicle_id != GT_R_ID
        )
        mod_foreign_vehicle_ids = sorted(
            vehicle_id for vehicle_id in item["mod_source_vehicle_ids"] if vehicle_id != GT_R_ID
        )
        if other_vehicle_ids:
            reference_class = "cross_vehicle_reference"
        elif item["non_vehicle_edge_count"]:
            reference_class = "non_vehicle_bundle_reference"
        elif item["incoming_edge_count"]:
            reference_class = "gt_r_vehicle_sources_only"
        else:
            reference_class = "no_incoming_reference_in_filtered_catalogue"

        # Recompute the same classification using only non-mod sources. This
        # prevents installed mod packages from being mistaken for base-game
        # sharing evidence.
        if base_foreign_vehicle_ids:
            base_reference_class = "cross_vehicle_reference"
        elif item["base_non_vehicle_edge_count"]:
            base_reference_class = "non_vehicle_bundle_reference"
        elif item["base_gt_r_vehicle_edge_count"]:
            base_reference_class = "gt_r_vehicle_sources_only"
        else:
            base_reference_class = "no_base_incoming_reference_in_filtered_catalogue"

        match_bundles = sorted({
            match.get("bundle", "")
            for match in item["target_matches"]
            if isinstance(match, dict) and isinstance(match.get("bundle"), str)
        })
        match_vehicle_ids = sorted({
            int(m.group(1))
            for path in match_bundles
            for m in [VEHICLE_RE.search("/" + path.replace("\\", "/"))]
            if m
        })
        finalized_targets.append({
            "resource_id": target_key,
            "graph_node_uses": item["graph_node_uses"],
            "graph_node_uses_available_in_projection": item["graph_node_uses_available"],
            "target_matches_in_scanned_bundles": item["target_matches"],
            "target_matches_available_in_projection": item["target_matches_available"],
            "target_match_bundle_paths": match_bundles,
            "target_match_vehicle_ids": match_vehicle_ids,
            "incoming_edge_count": item["incoming_edge_count"],
            "distinct_source_resource_count": len(item["source_resource_ids"]),
            "distinct_source_vehicle_ids": _sorted_vehicle_ids(item["source_vehicle_ids"]),
            "foreign_source_vehicle_ids": other_vehicle_ids,
            "foreign_source_base_vehicle_ids": base_foreign_vehicle_ids,
            "foreign_source_mod_vehicle_ids": mod_foreign_vehicle_ids,
            "gt_r_vehicle_incoming_edge_count": item["gt_r_vehicle_edge_count"],
            "foreign_vehicle_incoming_edge_count": item["foreign_vehicle_edge_count"],
            "base_gt_r_vehicle_incoming_edge_count": item["base_gt_r_vehicle_edge_count"],
            "base_foreign_vehicle_incoming_edge_count": item["base_foreign_vehicle_edge_count"],
            "mod_foreign_vehicle_incoming_edge_count": item["mod_foreign_vehicle_edge_count"],
            "base_non_vehicle_bundle_incoming_edge_count": item["base_non_vehicle_edge_count"],
            "non_vehicle_bundle_incoming_edge_count": item["non_vehicle_edge_count"],
            "base_vehicle_incoming_edge_count": item["base_vehicle_edge_count"],
            "mod_bundle_incoming_edge_count": item["mod_edge_count"],
            "source_category_edge_counts": _counter_dict(item["source_category_edge_counts"]),
            "incoming_reference_class": reference_class,
            "base_game_reference_class": base_reference_class,
            "source_bundles": source_bundles,
        })

    finalized_bundles = []
    for bundle, item in sorted(bundle_stats.items()):
        finalized_bundles.append({
            "bundle": bundle,
            "category": item["category"],
            "vehicle_id": item["vehicle_id"],
            "is_mod": item["is_mod"],
            "incoming_edge_count_to_graph_nodes": item["edge_count"],
            "distinct_graph_target_count": len(item["target_resource_ids"]),
            "graph_target_resource_ids": [f"0x{value:016X}" for value in sorted(item["target_resource_ids"])],
            "distinct_source_resource_count": len(item["source_resource_ids"]),
            "source_type_edge_counts": _counter_dict(item["source_type_edge_counts"]),
        })

    class_counts = defaultdict(int)
    base_class_counts = defaultdict(int)
    target_category_edge_counts = defaultdict(int)
    base_foreign_vehicle_ids_all: set[int] = set()
    mod_foreign_vehicle_ids_all: set[int] = set()
    targets_with_base_cross_vehicle_reference = 0
    targets_with_mod_only_cross_vehicle_reference = 0
    for item in finalized_targets:
        class_counts[item["incoming_reference_class"]] += 1
        base_class_counts[item["base_game_reference_class"]] += 1
        base_foreign_vehicle_ids_all.update(item["foreign_source_base_vehicle_ids"])
        mod_foreign_vehicle_ids_all.update(item["foreign_source_mod_vehicle_ids"])
        if item["base_game_reference_class"] == "cross_vehicle_reference":
            targets_with_base_cross_vehicle_reference += 1
        elif item["foreign_source_mod_vehicle_ids"]:
            targets_with_mod_only_cross_vehicle_reference += 1
        for category, count in item["source_category_edge_counts"].items():
            target_category_edge_counts[category] += count

    result = {
        "profile": AUDIT_PROFILE,
        "read_only": True,
        "write_performed": False,
        "source_archive": {
            "file_name": input_path.name,
            "sha256": actual_sha256,
            "profile": header["profile"],
            "git_blob_sha": "fc892b7d8f9f7a26f69fa1a9dd9681ee940be95d",
        },
        "methodology": {
            "scope": "Incoming import edges targeting the 241 ResourceGraph node IDs only.",
            "vehicle_identity": "A source vehicle ID is extracted from a VEH_<id> bundle path; no ID is inferred from ResourceIDs.",
            "reference_classes": {
                "cross_vehicle_reference": "At least one incoming source bundle path identifies a vehicle other than 435169.",
                "non_vehicle_bundle_reference": "No foreign vehicle source was found, but at least one incoming source bundle is not a vehicle bundle.",
                "gt_r_vehicle_sources_only": "All incoming source bundles identify vehicle 435169.",
                "no_incoming_reference_in_filtered_catalogue": "No incoming edge to this graph node exists in this filtered archive.",
            },
            "limitations": [
                "Incoming references and ResourceTable presence do not prove which ResourceManager context wins at runtime.",
                "A cross-vehicle reference is strong evidence of shared-ID use, not proof that the GT-R package owns or may safely rewrite that resource.",
                "Bundle-path classification is lexical and does not infer a runtime mount order.",
                "Only the 241 graph-node targets are aggregated below; 47,890 unresolved-target edges remain preserved in the source archive.",
            ],
        },
        "summary": {
            "source_archive_sha256": actual_sha256,
            "total_source_archive_edges": edge_count,
            "graph_node_incoming_edges": node_edge_count,
            "unresolved_target_edges_preserved_but_not_aggregated": unresolved_edge_count,
            "graph_node_targets_audited": len(finalized_targets),
            "distinct_graph_target_ids_with_incoming_edges": len(target_id_set),
            "graph_node_targets_without_incoming_edges": len(graph_ids - target_id_set),
            "distinct_source_resource_ids_to_graph_nodes": len(source_id_set),
            "distinct_source_bundles_to_graph_nodes": len(finalized_bundles),
            "targets_with_base_cross_vehicle_reference": targets_with_base_cross_vehicle_reference,
            "targets_with_mod_only_cross_vehicle_reference": targets_with_mod_only_cross_vehicle_reference,
            "distinct_base_foreign_source_vehicle_ids": len(base_foreign_vehicle_ids_all),
            "distinct_mod_foreign_source_vehicle_ids": len(mod_foreign_vehicle_ids_all),
            "targets_by_reference_class": _counter_dict(class_counts),
            "targets_by_base_game_reference_class": _counter_dict(base_class_counts),
            "incoming_edges_by_source_bundle_category": _counter_dict(target_category_edge_counts),
        },
        "source_bundle_summaries": finalized_bundles,
        "target_audits": finalized_targets,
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

    return {
        "output_path": str(output_path.resolve()),
        "sha256": _sha256(output_path),
        "bytes": output_path.stat().st_size,
        **result["summary"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Audit incoming ownership/reference evidence from the compact GT-R archive; no BNDLs are opened."
    )
    parser.add_argument("--input-archive", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--expected-sha256", default=ARCHIVE_SHA256)
    parser.add_argument("--no-sha256-check", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    try:
        result = audit_incoming_ownership(
            args.input_archive,
            args.output,
            expected_sha256=None if args.no_sha256_check else args.expected_sha256,
            overwrite=args.overwrite,
        )
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2

    print(f"Archive edges read: {result['total_source_archive_edges']}")
    print(f"Incoming edges to 241 graph nodes: {result['graph_node_incoming_edges']}")
    print(f"Unresolved-target edges preserved, not aggregated: {result['unresolved_target_edges_preserved_but_not_aggregated']}")
    print(f"Graph targets audited: {result['graph_node_targets_audited']}")
    print(f"Distinct source ResourceIDs: {result['distinct_source_resource_ids_to_graph_nodes']}")
    print(f"Distinct source BNDLs: {result['distinct_source_bundles_to_graph_nodes']}")
    print(f"Targets by reference class: {json.dumps(result['targets_by_reference_class'], sort_keys=True)}")
    print(f"Output: {result['output_path']}")
    print(f"Bytes: {result['bytes']}")
    print(f"SHA-256: {result['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
