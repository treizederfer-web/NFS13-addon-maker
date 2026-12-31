"""Classify the 55 base-game cross-referenced nodes in the GT-R HI/LO graph.

Consumes the compact, already-published incoming-ownership audit. It does not
read BNDLs, scan an installation, or treat incoming-reference counts as proof
of runtime ownership or ResourceManager precedence.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import tempfile
from typing import Any

AUDIT_INPUT_PROFILE = "pc-retail-resource-graph-incoming-ownership-audit-v1"
REPORT_PROFILE = "pc-retail-gtr-435169-base-cross-vehicle-graph-node-audit-v1"
GT_R_ID = 435169
SAMPLER_STATE_TYPE = "0x07"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _type_id(value: Any) -> str:
    if isinstance(value, bool):
        raise ValueError("boolean is not a BNDL type_id")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str):
        try:
            number = int(value, 16) if value.lower().startswith("0x") else int(value, 10)
        except ValueError as exc:
            raise ValueError(f"invalid BNDL type_id: {value!r}") from exc
    else:
        raise ValueError(f"invalid BNDL type_id value: {value!r}")
    if number < 0 or number > 0xFFFFFFFF:
        raise ValueError(f"BNDL type_id out of range: {value!r}")
    return f"0x{number:02X}"


def _is_mod_path(path: str) -> bool:
    return path.replace("\\", "/").lower().startswith("mods/")


def _sum_map(targets: list[dict[str, Any]], field: str) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for target in targets:
        value = target.get(field, {})
        if not isinstance(value, dict):
            raise ValueError(f"target {target.get('resource_id')} has invalid {field}")
        for key, count in value.items():
            if not isinstance(count, int) or count < 0:
                raise ValueError(f"target {target.get('resource_id')} has invalid count in {field}")
            counts[str(key)] += count
    return dict(sorted(counts.items()))


def _compact_target(target: dict[str, Any]) -> dict[str, Any]:
    rid = target.get("resource_id")
    if not isinstance(rid, str) or not rid.startswith("0x"):
        raise ValueError("graph target lacks a full ResourceID")
    matches = target.get("target_matches_in_scanned_bundles")
    if not isinstance(matches, list):
        raise ValueError(f"{rid} lacks target_matches_in_scanned_bundles")
    target_types = sorted({_type_id(item.get("type_id")) for item in matches
                           if isinstance(item, dict) and "type_id" in item})
    if len(target_types) != 1:
        raise ValueError(f"{rid} has {len(target_types)} distinct/known target BNDL types")
    schema_rows = target.get("graph_node_uses")
    if not isinstance(schema_rows, list) or not schema_rows:
        raise ValueError(f"{rid} lacks graph_node_uses")
    schemas = sorted({str(row["schema"]) for row in schema_rows
                      if isinstance(row, dict) and row.get("schema")})
    if len(schemas) > 1:
        raise ValueError(f"{rid} has conflicting graph source schema labels: {schemas}")
    variants = []
    for row in schema_rows:
        if not isinstance(row, dict):
            raise ValueError(f"{rid} has a malformed graph_node_uses entry")
        variants.append({
            "variant": row.get("variant"),
            "stream": row.get("stream"),
            "schema": row.get("schema"),
            "graph_resource_type_id": _type_id(row.get("resource_type_id")),
            "depth_from_root": row.get("depth_from_root"),
        })

    source_bundles = target.get("source_bundles")
    if not isinstance(source_bundles, list):
        raise ValueError(f"{rid} lacks source_bundles")
    source_bundle_categories: dict[str, int] = defaultdict(int)
    source_type_edges: dict[str, int] = defaultdict(int)
    for bundle in source_bundles:
        if not isinstance(bundle, dict):
            raise ValueError(f"{rid} has a malformed source bundle entry")
        category = bundle.get("category")
        edge_count = bundle.get("incoming_edge_count")
        if not isinstance(category, str) or not isinstance(edge_count, int) or edge_count < 0:
            raise ValueError(f"{rid} has invalid source bundle category/count")
        source_bundle_categories[category] += 1
        for type_id, count in bundle.get("source_type_edge_counts", {}).items():
            normalized = _type_id(type_id)
            if not isinstance(count, int) or count < 0:
                raise ValueError(f"{rid} has invalid source type edge count")
            source_type_edges[normalized] += count

    match_paths = [str(item.get("bundle", "")) for item in matches if isinstance(item, dict)]
    mod_copies = sum(_is_mod_path(path) for path in match_paths)
    base_copies = len(match_paths) - mod_copies
    if len(match_paths) != len(matches):
        raise ValueError(f"{rid} has a ResourceTable match without a bundle path")

    source_categories = target.get("source_category_edge_counts", {})
    if not isinstance(source_categories, dict):
        raise ValueError(f"{rid} has invalid source_category_edge_counts")
    category_edges = {str(k): int(v) for k, v in source_categories.items()}
    if any(v < 0 for v in category_edges.values()):
        raise ValueError(f"{rid} has a negative source-category edge count")
    if sum(category_edges.values()) != target.get("incoming_edge_count"):
        raise ValueError(f"{rid} source-category counts do not reconcile to incoming edges")
    for field in (
        "incoming_edge_count",
        "base_foreign_vehicle_incoming_edge_count",
        "base_gt_r_vehicle_incoming_edge_count",
        "mod_foreign_vehicle_incoming_edge_count",
    ):
        if not isinstance(target.get(field), int) or target[field] < 0:
            raise ValueError(f"{rid} has invalid {field}")

    return {
        "resource_id": rid,
        "target_type_id": target_types[0],
        "source_schemas": schemas,
        "graph_node_uses_by_variant": variants,
        "incoming_edge_count": target["incoming_edge_count"],
        "base_cross_vehicle_incoming_edge_count": target["base_foreign_vehicle_incoming_edge_count"],
        "gt_r_vehicle_incoming_edge_count": target["base_gt_r_vehicle_incoming_edge_count"],
        "mod_foreign_vehicle_incoming_edge_count": target["mod_foreign_vehicle_incoming_edge_count"],
        "distinct_base_foreign_vehicle_ids": len(target.get("foreign_source_base_vehicle_ids", [])),
        "distinct_mod_foreign_vehicle_ids": len(target.get("foreign_source_mod_vehicle_ids", [])),
        "source_category_edge_counts": dict(sorted(category_edges.items())),
        "source_bundle_count_by_category": dict(sorted(source_bundle_categories.items())),
        "source_type_edge_counts": dict(sorted(source_type_edges.items())),
        "target_resource_table_copy_count": len(match_paths),
        "target_non_mod_resource_table_copy_count": base_copies,
        "target_mod_resource_table_copy_count": mod_copies,
        "target_resource_table_bundle_path_count": len(set(match_paths)),
        "target_resource_table_bundle_paths": sorted(set(match_paths)),
    }


def _aggregate(targets: list[dict[str, Any]], *, type_id: str) -> dict[str, Any]:
    edges = lambda key: sum(item[key] for item in targets)
    copy_total = lambda key: sum(item[key] for item in targets)
    return {
        "target_type_id": type_id,
        "target_count": len(targets),
        "resource_ids": sorted(item["resource_id"] for item in targets),
        "incoming_edge_count": edges("incoming_edge_count"),
        "base_cross_vehicle_incoming_edge_count": edges("base_cross_vehicle_incoming_edge_count"),
        "gt_r_vehicle_incoming_edge_count": edges("gt_r_vehicle_incoming_edge_count"),
        "mod_foreign_vehicle_incoming_edge_count": edges("mod_foreign_vehicle_incoming_edge_count"),
        "incoming_edges_by_source_bundle_category": _sum_map(targets, "source_category_edge_counts"),
        "incoming_edges_by_source_resource_type_id": _sum_map(targets, "source_type_edge_counts"),
        "source_bundle_count_by_category": _sum_map(targets, "source_bundle_count_by_category"),
        "target_resource_table_copy_count": copy_total("target_resource_table_copy_count"),
        "target_non_mod_resource_table_copy_count": copy_total("target_non_mod_resource_table_copy_count"),
        "target_mod_resource_table_copy_count": copy_total("target_mod_resource_table_copy_count"),
    }


def audit_cross_vehicle_graph_nodes(
    input_path: Path,
    output_path: Path,
    *,
    expected_sha256: str | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    if not input_path.is_file():
        raise ValueError(f"input audit does not exist: {input_path}")
    if input_path.resolve() == output_path.resolve():
        raise ValueError("input and output paths must be different")
    if output_path.exists() and not overwrite:
        raise FileExistsError(f"output exists (pass --overwrite): {output_path}")

    source_sha = _sha256(input_path)
    if expected_sha256 and source_sha.lower() != expected_sha256.lower():
        raise ValueError(f"input SHA-256 mismatch: expected {expected_sha256}, got {source_sha}")
    with input_path.open("r", encoding="utf-8") as handle:
        source = json.load(handle)

    if source.get("profile") != AUDIT_INPUT_PROFILE:
        raise ValueError(f"unexpected source audit profile: {source.get('profile')!r}")
    if source.get("source_archive", {}).get("source_vehicle_id") not in (None, GT_R_ID):
        raise ValueError("source audit is not the expected GT-R 435169 profile")
    summary = source.get("summary")
    targets = source.get("target_audits")
    if not isinstance(summary, dict) or not isinstance(targets, list):
        raise ValueError("source audit lacks summary/target_audits")
    expected_count = summary.get("graph_node_targets_audited")
    if len(targets) != expected_count:
        raise ValueError("target_audits length does not match graph_node_targets_audited")
    if len(targets) != 241:
        raise ValueError(f"expected 241 GT-R graph targets, got {len(targets)}")

    cross_source = [
        item for item in targets
        if item.get("base_game_reference_class") == "cross_vehicle_reference"
    ]
    if len(cross_source) != summary.get("targets_with_base_cross_vehicle_reference"):
        raise ValueError("cross-vehicle target count does not reconcile to source summary")
    if len(cross_source) != 55:
        raise ValueError(f"expected 55 base cross-vehicle graph targets, got {len(cross_source)}")
    compact = [_compact_target(item) for item in cross_source]
    compact.sort(key=lambda item: (item["target_type_id"], item["resource_id"]))

    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_schema: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in compact:
        by_type[item["target_type_id"]].append(item)
        if item["source_schemas"]:
            if item["target_type_id"] != "0x15":
                raise ValueError(
                    f"schema label unexpectedly attached to non-Genesys target {item['resource_id']}"
                )
            by_schema[item["source_schemas"][0]].append(item)

    type_summaries = {
        type_id: _aggregate(items, type_id=type_id)
        for type_id, items in sorted(by_type.items())
    }
    schema_summaries = {
        schema: {
            "target_count": len(items),
            "resource_ids": sorted(item["resource_id"] for item in items),
            "incoming_edge_count": sum(item["incoming_edge_count"] for item in items),
            "base_cross_vehicle_incoming_edge_count": sum(item["base_cross_vehicle_incoming_edge_count"] for item in items),
            "target_resource_table_copy_count": sum(item["target_resource_table_copy_count"] for item in items),
        }
        for schema, items in sorted(by_schema.items())
    }

    total_edges = sum(item["incoming_edge_count"] for item in compact)
    sampler = by_type.get(SAMPLER_STATE_TYPE, [])
    sampler_edges = sum(item["incoming_edge_count"] for item in sampler)
    sampler_hawaii = sum(item["source_category_edge_counts"].get("other:HAWAII", 0) for item in sampler)
    sampler_vehicle = sum(item["source_category_edge_counts"].get("vehicle", 0) for item in sampler)
    source_type_by_sampler = {
        item["resource_id"]: item["source_type_edge_counts"] for item in sampler
    }

    output = {
        "profile": REPORT_PROFILE,
        "read_only": True,
        "write_performed": False,
        "source_audit": {
            "file_name": input_path.name,
            "sha256": source_sha,
            "profile": source["profile"],
            "source_archive_sha256": source.get("source_archive", {}).get("sha256"),
            "source_archive_blob_sha": source.get("source_archive", {}).get("git_blob_sha"),
        },
        "methodology": {
            "selection": "The 55 of 241 ResourceGraph nodes whose source audit base_game_reference_class is cross_vehicle_reference.",
            "type_identity": "BNDL type_id is taken from direct ResourceTable match rows for the exact full ResourceID. Multiple distinct type IDs for one target are rejected.",
            "schema_identity": "Source schema labels are copied only from graph_node_uses in the source ResourceGraph report. Missing schemas remain null/unknown; no semantics are inferred from a type ID alone.",
            "edge_counts": "Incoming edge counts and source-bundle categories are copied from the full incoming-edge ownership audit. They count serialized import edges, not unique runtime use sites.",
            "copy_counts": "ResourceTable match rows prove a location in the scanned installed catalogue, not that the BNDL is mounted, the payloads are identical, or a duplicate context wins at runtime.",
            "limitations": [
                "This classification is specific to the installed MW2012 PC catalogue and GT-R VehicleId 435169.",
                "Cross-vehicle incoming references are evidence of shared use, not proof of global lifetime, payload interchangeability or runtime ownership.",
                "SamplerState edge totals are heavily influenced by Hawaii/track-unit bundles and must not be described as vehicle-only references.",
                "No archive mount order or ResourceManager duplicate-resolution precedence is inferred.",
                "The 182 remaining graph nodes with no base-game cross-vehicle source are not automatically proven package-owned; the four nodes without incoming edges also require separate interpretation.",
            ],
        },
        "summary": {
            "graph_node_targets_in_source_audit": len(targets),
            "base_cross_vehicle_targets_audited": len(compact),
            "targets_by_bndl_type_id": {
                type_id: value["target_count"] for type_id, value in type_summaries.items()
            },
            "incoming_edges_to_cross_vehicle_targets": total_edges,
            "base_cross_vehicle_incoming_edges": sum(item["base_cross_vehicle_incoming_edge_count"] for item in compact),
            "gt_r_vehicle_incoming_edges": sum(item["gt_r_vehicle_incoming_edge_count"] for item in compact),
            "mod_foreign_vehicle_incoming_edges": sum(item["mod_foreign_vehicle_incoming_edge_count"] for item in compact),
            "incoming_edges_by_source_bundle_category": _sum_map(compact, "source_category_edge_counts"),
            "incoming_edges_by_source_resource_type_id": _sum_map(compact, "source_type_edge_counts"),
            "target_resource_table_copy_count": sum(item["target_resource_table_copy_count"] for item in compact),
            "target_non_mod_resource_table_copy_count": sum(item["target_non_mod_resource_table_copy_count"] for item in compact),
            "target_mod_resource_table_copy_count": sum(item["target_mod_resource_table_copy_count"] for item in compact),
            "sampler_state_target_count": len(sampler),
            "sampler_state_incoming_edge_count": sampler_edges,
            "sampler_state_share_of_cross_vehicle_target_edges": round(sampler_edges / total_edges, 6) if total_edges else 0.0,
            "sampler_state_hawaii_track_incoming_edges": sampler_hawaii,
            "sampler_state_vehicle_bundle_incoming_edges": sampler_vehicle,
        },
        "type_summaries": type_summaries,
        "genesys_source_schema_summaries": schema_summaries,
        "sampler_state_source_type_edges_by_resource_id": source_type_by_sampler,
        "cross_vehicle_target_audits": compact,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=output_path.name + ".", suffix=".tmp", dir=output_path.parent
    )
    import os
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        with temp_path.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(output, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        temp_path.replace(output_path)
    finally:
        temp_path.unlink(missing_ok=True)

    return {
        "output_path": str(output_path.resolve()),
        "sha256": _sha256(output_path),
        "bytes": output_path.stat().st_size,
        **output["summary"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Classify GT-R graph nodes with base-game cross-vehicle incoming references."
    )
    parser.add_argument("--input-audit", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--expected-sha256")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    try:
        result = audit_cross_vehicle_graph_nodes(
            args.input_audit, args.output,
            expected_sha256=args.expected_sha256, overwrite=args.overwrite,
        )
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2
    print(f"Base cross-vehicle graph nodes audited: {result['base_cross_vehicle_targets_audited']}")
    print(f"Incoming edges to cross-vehicle nodes: {result['incoming_edges_to_cross_vehicle_targets']}")
    print(f"Targets by type_id: {json.dumps(result['targets_by_bndl_type_id'], sort_keys=True)}")
    print(f"SamplerState incoming edges: {result['sampler_state_incoming_edge_count']}")
    print(f"SamplerState HAWAII/track edges: {result['sampler_state_hawaii_track_incoming_edges']}")
    print(f"Output: {result['output_path']}")
    print(f"Bytes: {result['bytes']}")
    print(f"SHA-256: {result['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
