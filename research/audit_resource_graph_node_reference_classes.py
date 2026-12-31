"""Classify every node in the GT-R 435169 HI/LO ResourceGraph from the published audit."""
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from nfs13_addon_maker.resource_types import resource_type_name

INPUT_PROFILE = "pc-retail-resource-graph-incoming-ownership-audit-v1"
REPORT_PROFILE = "pc-retail-gtr-435169-resource-graph-node-reference-classes-v1"
ASSET_TYPES = {0x005, 0x051, 0x303, 0x0B2, 0x0B0, 0x060}
VEHICLE_PATH = re.compile(r"(?:^|/)VEH_(\d+)(?:_[^/]+)?\.BNDL$", re.I)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def type_id(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("boolean is not a type_id")
    if isinstance(value, int):
        n = value
    elif isinstance(value, str):
        try:
            n = int(value, 16) if value.lower().startswith("0x") else int(value)
        except ValueError as exc:
            raise ValueError(f"invalid type_id: {value!r}") from exc
    else:
        raise ValueError(f"invalid type_id: {value!r}")
    if not 0 <= n <= 0xFFFFFFFF:
        raise ValueError(f"type_id out of range: {value!r}")
    return n


def nonnegative(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label} must be a non-negative integer")
    return value


def bucket(all_class: str, base_class: str) -> str:
    if base_class == "cross_vehicle_reference":
        return "base_game_cross_vehicle"
    if all_class == "cross_vehicle_reference":
        return "mod_only_cross_vehicle"
    if all_class == "gt_r_vehicle_sources_only":
        return "gt_r_vehicle_sources_only"
    if all_class == "no_incoming_reference_in_filtered_catalogue":
        return "root_or_no_incoming_reference"
    return f"other:{all_class}|base:{base_class}"


def compact(target: dict[str, Any]) -> dict[str, Any]:
    rid = target.get("resource_id")
    if not isinstance(rid, str) or not re.fullmatch(r"0x[0-9A-Fa-f]{16}", rid):
        raise ValueError(f"invalid full ResourceID: {rid!r}")
    rid = "0x" + rid[2:].upper()
    matches, uses = target.get("target_matches_in_scanned_bundles"), target.get("graph_node_uses")
    if not isinstance(matches, list) or not isinstance(uses, list):
        raise ValueError(f"{rid} lacks ResourceTable matches or graph uses")

    type_ids, paths = set(), []
    base_copies = mod_copies = 0
    base_vehicle_ids, mod_vehicle_ids = set(), set()
    for match in matches:
        if not isinstance(match, dict) or not isinstance(match.get("bundle"), str):
            raise ValueError(f"{rid} has malformed ResourceTable match")
        type_ids.add(type_id(match.get("type_id")))
        path = match["bundle"].replace("\\", "/")
        paths.append(path)
        is_mod = path.lower().startswith("mods/")
        if is_mod:
            mod_copies += 1
        else:
            base_copies += 1
        found = VEHICLE_PATH.search(path)
        if found:
            (mod_vehicle_ids if is_mod else base_vehicle_ids).add(int(found.group(1)))
    if len(type_ids) > 1:
        raise ValueError(f"{rid} has multiple target type_ids: {sorted(type_ids)}")
    tid = next(iter(type_ids)) if type_ids else None

    schemas, streams, graph_uses = set(), {"HI": set(), "LO": set()}, []
    for use in uses:
        if not isinstance(use, dict) or use.get("variant") not in streams:
            raise ValueError(f"{rid} has malformed graph use")
        stream = use.get("stream")
        if isinstance(stream, bool) or not isinstance(stream, int):
            raise ValueError(f"{rid} has invalid stream")
        streams[use["variant"]].add(stream)
        schema = use.get("schema")
        if schema:
            schemas.add(schema)
        graph_uses.append({
            "variant": use["variant"], "stream": stream,
            "graph_resource_type_id": f"0x{type_id(use.get('resource_type_id')):03X}",
            "schema": schema, "depth_from_root": use.get("depth_from_root"),
        })
    if len(schemas) > 1 or any(len(v) > 1 for v in streams.values()):
        raise ValueError(f"{rid} has conflicting schema or stream data")
    hi = next(iter(streams["HI"])) if streams["HI"] else None
    lo = next(iter(streams["LO"])) if streams["LO"] else None
    relation = "same" if hi is not None and hi == lo else (
        "different" if hi is not None and lo is not None else
        "HI_only" if hi is not None else "LO_only" if lo is not None else "no_graph_use"
    )

    all_class, base_class = target.get("incoming_reference_class"), target.get("base_game_reference_class")
    allowed = {"cross_vehicle_reference", "gt_r_vehicle_sources_only",
               "no_incoming_reference_in_filtered_catalogue", "no_base_incoming_reference_in_filtered_catalogue", "non_vehicle_bundle_reference"}
    if all_class not in allowed or base_class not in allowed:
        raise ValueError(f"{rid} has unknown source classes {all_class!r}/{base_class!r}")
    edges = nonnegative(target.get("incoming_edge_count"), f"{rid}.incoming_edge_count")
    categories = target.get("source_category_edge_counts")
    if not isinstance(categories, dict):
        raise ValueError(f"{rid} has invalid source category counts")
    categories = {str(k): nonnegative(v, f"{rid}.source_category_edge_counts[{k}]")
                  for k, v in categories.items()}
    if sum(categories.values()) != edges:
        raise ValueError(f"{rid} source category counts do not reconcile")

    return {
        "resource_id": rid,
        "bndl_type_id": f"0x{tid:03X}" if tid is not None else None,
        "bndl_type_reference_name": resource_type_name(tid) if tid is not None else "Graph root / no ResourceTable match",
        "vehicle_asset_type_candidate": tid in ASSET_TYPES,
        "resource_graph_schema": next(iter(schemas)) if schemas else None,
        "graph_node_uses_by_variant": graph_uses,
        "hi_stream": hi, "lo_stream": lo, "hi_lo_stream_relation": relation,
        "all_catalogue_reference_class": all_class,
        "base_game_reference_class": base_class,
        "ownership_evidence_bucket": bucket(all_class, base_class),
        "incoming_edge_count": edges,
        "base_cross_vehicle_incoming_edge_count": nonnegative(
            target.get("base_foreign_vehicle_incoming_edge_count"), f"{rid}.base_foreign_vehicle_incoming_edge_count"),
        "gt_r_vehicle_incoming_edge_count": nonnegative(
            target.get("base_gt_r_vehicle_incoming_edge_count"), f"{rid}.base_gt_r_vehicle_incoming_edge_count"),
        "mod_foreign_vehicle_incoming_edge_count": nonnegative(
            target.get("mod_foreign_vehicle_incoming_edge_count"), f"{rid}.mod_foreign_vehicle_incoming_edge_count"),
        "distinct_base_foreign_vehicle_ids": len(target.get("foreign_source_base_vehicle_ids", [])),
        "distinct_mod_foreign_vehicle_ids": len(target.get("foreign_source_mod_vehicle_ids", [])),
        "incoming_edges_by_source_bundle_category": dict(sorted(categories.items())),
        "target_resource_table_copy_count": len(paths),
        "target_non_mod_resource_table_copy_count": base_copies,
        "target_mod_resource_table_copy_count": mod_copies,
        "target_resource_table_bundle_path_count": len(set(paths)),
        "target_resource_table_non_mod_vehicle_id_count": len(base_vehicle_ids),
        "target_resource_table_mod_vehicle_id_count": len(mod_vehicle_ids),
        "target_resource_table_bundle_paths": sorted(set(paths)),
    }


def audit_all_graph_node_reference_classes(input_path: Path, output_path: Path,
        *, expected_sha256: str | None = None, overwrite: bool = False) -> dict[str, Any]:
    if not input_path.is_file():
        raise ValueError(f"input audit does not exist: {input_path}")
    if input_path.resolve() == output_path.resolve():
        raise ValueError("input and output paths must differ")
    if output_path.exists() and not overwrite:
        raise FileExistsError(f"output exists (pass --overwrite): {output_path}")
    source_sha = sha256(input_path)
    if expected_sha256 and source_sha.lower() != expected_sha256.lower():
        raise ValueError(f"input SHA-256 mismatch: expected {expected_sha256}, got {source_sha}")
    with input_path.open("r", encoding="utf-8") as handle:
        source = json.load(handle)
    if source.get("profile") != INPUT_PROFILE:
        raise ValueError(f"unexpected source audit profile: {source.get('profile')!r}")
    summary, source_nodes = source.get("summary"), source.get("target_audits")
    if not isinstance(summary, dict) or not isinstance(source_nodes, list):
        raise ValueError("source audit lacks summary or target_audits")
    declared = summary.get("graph_node_targets_audited")
    if isinstance(declared, bool) or not isinstance(declared, int) or declared != len(source_nodes):
        raise ValueError("source target_audits count does not reconcile to summary")
    nodes = [compact(item) for item in source_nodes]
    if len({node["resource_id"] for node in nodes}) != len(nodes):
        raise ValueError("duplicate full ResourceIDs in source graph")
    class_counts = defaultdict(int)
    for node in nodes:
        class_counts[node["ownership_evidence_bucket"]] += 1
    if class_counts["base_game_cross_vehicle"] != summary.get("targets_with_base_cross_vehicle_reference"):
        raise ValueError("base cross-vehicle class count does not reconcile to source summary")

    type_summary, schema_summary = {}, {}
    streams, source_categories = defaultdict(int), defaultdict(int)
    for node in nodes:
        tid = node["bndl_type_id"] or "root/no-table-match"
        entry = type_summary.setdefault(tid, {
            "reference_name": node["bndl_type_reference_name"], "target_count": 0, "target_ids": [],
            "target_resource_table_copy_count": 0, "target_non_mod_resource_table_copy_count": 0,
            "target_mod_resource_table_copy_count": 0, "incoming_edge_count": 0,
            "base_cross_vehicle_incoming_edge_count": 0, "ownership_evidence_buckets": defaultdict(int),
            "resource_graph_schemas": defaultdict(int), "vehicle_asset_type_candidate": node["vehicle_asset_type_candidate"],
        })
        entry["target_count"] += 1
        entry["target_ids"].append(node["resource_id"])
        for field in ("target_resource_table_copy_count", "target_non_mod_resource_table_copy_count",
                      "target_mod_resource_table_copy_count", "incoming_edge_count",
                      "base_cross_vehicle_incoming_edge_count"):
            entry[field] += node[field]
        entry["ownership_evidence_buckets"][node["ownership_evidence_bucket"]] += 1
        if node["resource_graph_schema"]:
            entry["resource_graph_schemas"][node["resource_graph_schema"]] += 1
            se = schema_summary.setdefault(node["resource_graph_schema"], {
                "target_count": 0, "target_ids": [], "ownership_evidence_buckets": defaultdict(int),
            })
            se["target_count"] += 1
            se["target_ids"].append(node["resource_id"])
            se["ownership_evidence_buckets"][node["ownership_evidence_bucket"]] += 1
        streams[f"HI:{node['hi_stream'] if node['hi_stream'] is not None else '?'}|LO:{node['lo_stream'] if node['lo_stream'] is not None else '?'}"] += 1
        for key, count in node["incoming_edges_by_source_bundle_category"].items():
            source_categories[key] += count

    def plain(mapping):
        result = {}
        for key, value in sorted(mapping.items()):
            result[key] = {}
            for field, item in value.items():
                if isinstance(item, dict):
                    result[key][field] = dict(sorted(item.items()))
                elif isinstance(item, list):
                    result[key][field] = sorted(item)
                else:
                    result[key][field] = item
        return result

    type_summary, schema_summary = plain(type_summary), plain(schema_summary)
    assets = {tid: value for tid, value in type_summary.items()
              if value.get("vehicle_asset_type_candidate")}
    report_summary = {
        "graph_node_count": len(nodes),
        "ownership_evidence_buckets": dict(sorted(class_counts.items())),
        "target_count_by_bndl_type_id": {k: v["target_count"] for k, v in type_summary.items()},
        "hi_lo_stream_pairs": dict(sorted(streams.items())),
        "source_bundle_category_incoming_edges": dict(sorted(source_categories.items())),
        "vehicle_asset_type_candidate_count": sum(v["target_count"] for v in assets.values()),
        "vehicle_asset_type_candidate_buckets": {k: v["ownership_evidence_buckets"] for k, v in assets.items()},
        "vehicle_asset_type_candidates": assets,
        "types": type_summary,
        "resource_graph_schemas": schema_summary,
        "target_resource_table_copy_count": sum(x["target_resource_table_copy_count"] for x in nodes),
        "target_non_mod_resource_table_copy_count": sum(x["target_non_mod_resource_table_copy_count"] for x in nodes),
        "target_mod_resource_table_copy_count": sum(x["target_mod_resource_table_copy_count"] for x in nodes),
        "incoming_edge_count": sum(x["incoming_edge_count"] for x in nodes),
        "base_cross_vehicle_incoming_edge_count": sum(x["base_cross_vehicle_incoming_edge_count"] for x in nodes),
    }
    result = {
        "profile": REPORT_PROFILE, "read_only": True, "write_performed": False,
        "source_audit": {
            "file_name": input_path.name, "sha256": source_sha,
            "profile": source["profile"],
            "source_archive_sha256": source.get("source_archive", {}).get("sha256"),
            "source_archive_blob_sha": source.get("source_archive", {}).get("git_blob_sha"),
        },
        "methodology": {
            "scope": "Every full ResourceID in the 435169 HI/LO ResourceGraph union.",
            "ownership_evidence_buckets": {
                "base_game_cross_vehicle": "At least one incoming source is a different non-mod vehicle bundle.",
                "mod_only_cross_vehicle": "Foreign vehicle references exist, but only from mod paths; no base-game cross-vehicle source exists.",
                "gt_r_vehicle_sources_only": "The filtered projection has incoming edges from GT-R vehicle bundles only.",
                "root_or_no_incoming_reference": "No incoming edge is present in the filtered projection; includes the four explicit graph roots and is not an orphan classification.",
            },
            "type_identity": "BNDL type names are reference labels from a PS3 prototype-derived research map; they do not prove PC payload layout.",
            "stream_identity": "HI/LO stream placement comes from the source ResourceGraph node-use records; differing streams do not imply differing full ResourceIDs.",
            "copy_identity": "ResourceTable match rows are catalogue locations, not proof of payload equivalence or runtime selection.",
            "vehicle_asset_type_candidate_types": [
                "Renderable (0x005)", "Model (0x051)", "ConvexHull (0x303)",
                "Skeleton (0x0B2)", "AnimationList (0x0B0)", "PolygonSoupList (0x060)",
            ],
            "limitations": [
                "Specific to the scanned MW2012 PC installation and GT-R 435169.",
                "No node is promoted to definitive package_owned or game_shared solely from incoming-reference counts.",
                "Mod-only references are not base-game sharing evidence.",
                "The four no-incoming entries are VehicleComponent, RaceCarPhysicalDefinition, HI VehicleGraphicsSpec and LO VehicleGraphicsSpec roots.",
                "Payload hashes, structural equivalence, bundle/context mount timing and ResourceManager duplicate precedence remain separate proof tasks.",
                "Do not generalize this one vehicle's node inventory to other donor vehicles or FROM SCRATCH construction.",
            ],
        },
        "summary": report_summary,
        "graph_node_audits": sorted(nodes, key=lambda x: x["resource_id"]),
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
    return {"output_path": str(output_path.resolve()), "sha256": sha256(output_path),
            "bytes": output_path.stat().st_size, **report_summary}


def main() -> int:
    parser = argparse.ArgumentParser(description="Classify all graph-node reference classes for GT-R 435169.")
    parser.add_argument("--input-audit", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--expected-sha256")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    try:
        result = audit_all_graph_node_reference_classes(
            args.input_audit, args.output, expected_sha256=args.expected_sha256, overwrite=args.overwrite
        )
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2
    print(f"Graph nodes classified: {result['graph_node_count']}")
    print(f"Evidence buckets: {json.dumps(result['ownership_evidence_buckets'], sort_keys=True)}")
    print(f"Vehicle asset type candidates: {result['vehicle_asset_type_candidate_count']}")
    print(f"Type counts: {json.dumps(result['target_count_by_bndl_type_id'], sort_keys=True)}")
    print(f"Output: {result['output_path']}")
    print(f"Bytes: {result['bytes']}")
    print(f"SHA-256: {result['sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
