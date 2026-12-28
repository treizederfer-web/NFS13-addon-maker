"""Read-only inventory of vehicle identity and typed-graph consistency.

Combines nested UniqueId v3 inspection with typed HI/LO resource-graph v1
reports. It links own-identity evidence to full ResourceIDs, lists graph nodes
without own UniqueIds (e.g. physical hull/spec resources), and reports nested
UniqueId values that happen to match graph resource low32 keys. It does not
allocate IDs, alter BNDLs, or authorize rewriting a field.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


NESTED_PROFILE = "pc-retail-nested-unique-id-inspection-v3"
GRAPH_PROFILE = "pc-retail-typed-resource-graph-inspection-v1"


def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: report root must be a JSON object")
    return value


def _hex_id(value: Any, label: str) -> int:
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = int(value, 16)
        except ValueError as exc:
            raise ValueError(f"{label}: invalid hexadecimal value {value!r}") from exc
    else:
        raise ValueError(f"{label}: expected hexadecimal string or integer")
    if not 0 <= parsed <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError(f"{label}: value outside uint64 range")
    return parsed


def _graph_variant_nodes(graph: dict[str, Any], variant: str) -> list[dict[str, Any]]:
    nodes = graph.get("variants", {}).get(variant, {}).get("nodes")
    if not isinstance(nodes, list):
        raise ValueError(f"resource graph is missing {variant}.nodes")
    result = []
    seen: set[tuple[int, int]] = set()
    for node in nodes:
        rid = _hex_id(node.get("resource_id"), f"{variant} graph node")
        stream = int(node.get("stream", 0))
        key = (rid, stream)
        if key in seen:
            continue
        seen.add(key)
        schema = node.get("schema") or {}
        result.append({
            "resource_id": f"0x{rid:016X}",
            "resource_id_int": rid,
            "resource_low32": rid & 0xFFFFFFFF,
            "type_id": node.get("type_id"),
            "stream": stream,
            "schema": schema.get("schema_name") or schema.get("name"),
            "depth_from_root": node.get("depth_from_root"),
            "own_identity_gcid_matches": node.get("own_identity_gcid_matches", []),
            "incoming_unique_owner_count": node.get("incoming_unique_owner_count"),
            "incoming_owners_outside_graph": node.get("incoming_owners_outside_graph", []),
        })
    return result


def _own_identity_fields(nested: dict[str, Any], variant: str) -> list[dict[str, Any]]:
    objects = nested.get("variants", {}).get(variant, {}).get("objects")
    if not isinstance(objects, list):
        raise ValueError(f"nested identity report is missing {variant}.objects")
    result: list[dict[str, Any]] = []
    for obj in objects:
        object_rid = _hex_id(obj.get("resource_id"), f"{variant} nested object")
        for field in obj.get("unique_id_fields", []):
            if field.get("is_resource_own_id") is not True:
                continue
            field_rid = _hex_id(
                field.get("resource_id") or obj.get("resource_id"),
                f"{variant} own identity field resource",
            )
            result.append({
                "resource_id": f"0x{field_rid:016X}",
                "resource_id_int": field_rid,
                "object_resource_id": f"0x{object_rid:016X}",
                "resource_type_id": field.get("resource_type_id") or obj.get("resource_type_id"),
                "stream": int(field.get("stream", obj.get("stream", 0))),
                "schema": field.get("schema") or obj.get("root_schema"),
                "schema_id": field.get("schema_id"),
                "schema_path": field.get("schema_path", []),
                "field_hash": field.get("field_hash"),
                "field_index": field.get("field_index"),
                "field_offset": field.get("absolute_chunk_offset"),
                "gcid": int(field["value"]),
                "resource_low32": field_rid & 0xFFFFFFFF,
                "gcid_matches_resource_low32": int(field["value"]) == (field_rid & 0xFFFFFFFF),
            })
    return result


def _nested_fields_matching_graph(
    nested: dict[str, Any],
    variant: str,
    graph_low32_index: dict[int, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for obj in nested.get("variants", {}).get(variant, {}).get("objects", []):
        object_rid = _hex_id(obj.get("resource_id"), f"{variant} nested object")
        for field in obj.get("unique_id_fields", []):
            if field.get("is_resource_own_id") is True:
                continue
            value = int(field.get("value", 0))
            if value == 0:
                continue
            targets = graph_low32_index.get(value, [])
            if not targets:
                continue
            result.append({
                "owner_resource_id": f"0x{object_rid:016X}",
                "owner_schema": obj.get("root_schema"),
                "schema_path": field.get("schema_path", []),
                "schema": field.get("schema"),
                "field_hash": field.get("field_hash"),
                "field_index": field.get("field_index"),
                "field_offset": field.get("absolute_chunk_offset"),
                "storage_path": field.get("storage_path"),
                "array_index": field.get("array_index"),
                "value": f"0x{value:08X}",
                "candidate_graph_targets": [
                    {
                        "resource_id": item["resource_id"],
                        "type_id": item["type_id"],
                        "schema": item["schema"],
                        "stream": item["stream"],
                    }
                    for item in targets
                ],
            })
    return result


def _analyze_variant(
    nested: dict[str, Any],
    graph: dict[str, Any],
    variant: str,
) -> dict[str, Any]:
    source_id = int(nested["source_vehicle_id"])
    nodes = _graph_variant_nodes(graph, variant)
    own_fields = _own_identity_fields(nested, variant)

    graph_by_id: dict[tuple[int, int], dict[str, Any]] = {
        (node["resource_id_int"], node["stream"]): node for node in nodes
    }
    graph_by_low32: dict[int, list[dict[str, Any]]] = {}
    for node in nodes:
        graph_by_low32.setdefault(node["resource_low32"], []).append(node)

    own_by_resource: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for field in own_fields:
        own_by_resource.setdefault(
            (field["resource_id_int"], field["stream"]), []
        ).append(field)

    matched: list[dict[str, Any]] = []
    own_not_in_graph: list[dict[str, Any]] = []
    gcid_mismatch: list[dict[str, Any]] = []
    for field in own_fields:
        key = (field["resource_id_int"], field["stream"])
        graph_node = graph_by_id.get(key)
        if graph_node is None:
            own_not_in_graph.append({
                **{k: v for k, v in field.items() if k != "resource_id_int"},
                "reason": "own identity resource/stream absent from typed graph",
            })
            continue
        row = {
            **{k: v for k, v in field.items() if k != "resource_id_int"},
            "graph_type_id": graph_node["type_id"],
            "graph_schema": graph_node["schema"],
            "gcid_matches_resource_low32": field["gcid_matches_resource_low32"],
        }
        if not field["gcid_matches_resource_low32"]:
            gcid_mismatch.append(row)
        else:
            matched.append(row)

    graph_without_identity: list[dict[str, Any]] = []
    for node in nodes:
        key = (node["resource_id_int"], node["stream"])
        if key not in own_by_resource:
            graph_without_identity.append({
                **{k: v for k, v in node.items() if k != "resource_id_int"},
                "reason": (
                    "non-Genesys typed dependency has no own GameChangerID"
                    if node["type_id"] != "0x015"
                    else "GenesysObject has no own-identity field in nested report"
                ),
            })

    identity_groups: dict[int, list[dict[str, Any]]] = {}
    for field in matched:
        identity_groups.setdefault(int(field["gcid"]), []).append({
            "resource_id": field["resource_id"],
            "schema": field["schema"],
            "type_id": field["resource_type_id"],
            "stream": field["stream"],
            "field_hash": field["field_hash"],
        })
    repeated_identity_values = [
        {
            "gcid": f"0x{gcid:08X}",
            "resources": sorted(
                resources,
                key=lambda item: (item["resource_id"], item["stream"], item["schema"] or ""),
            ),
            "interpretation": (
                "one GameChangerID appears on multiple full ResourceIDs; "
                "inspect namespace/schema relationship before allocating"
            ),
        }
        for gcid, resources in sorted(identity_groups.items())
        if len({item["resource_id"] for item in resources}) > 1
    ]

    embedded_matches = _nested_fields_matching_graph(
        nested, variant, graph_by_low32
    )
    inside_legacy = [
        item for item in matched
        if source_id <= int(item["gcid"]) <= source_id + 0x100
    ]

    return {
        "graph_node_count": len(nodes),
        "nested_own_identity_field_count": len(own_fields),
        "own_identity_graph_matches": matched,
        "own_identity_resources_missing_from_graph": own_not_in_graph,
        "own_identity_low32_mismatches": gcid_mismatch,
        "graph_nodes_without_own_identity_field": graph_without_identity,
        "repeated_own_gcid_across_resource_ids": repeated_identity_values,
        "non_own_uniqueid_fields_matching_graph_low32": embedded_matches,
        "summary": {
            "graph_nodes": len(nodes),
            "own_identity_fields": len(own_fields),
            "own_identity_fields_matching_graph": len(matched),
            "own_identity_resources_missing_from_graph": len(own_not_in_graph),
            "own_identity_low32_mismatches": len(gcid_mismatch),
            "graph_nodes_without_own_identity": len(graph_without_identity),
            "repeated_own_gcid_values_across_full_resource_ids": len(repeated_identity_values),
            "non_own_uniqueid_fields_matching_graph": len(embedded_matches),
            "own_identity_fields_inside_legacy_plus_0x100": len(inside_legacy),
            "own_identity_fields_outside_legacy_plus_0x100": len(matched) - len(inside_legacy),
        },
    }


def inspect_identity_consistency(
    nested: dict[str, Any],
    graph: dict[str, Any],
) -> dict[str, Any]:
    if nested.get("profile") != NESTED_PROFILE:
        raise ValueError(f"nested report must use profile {NESTED_PROFILE!r}")
    if graph.get("profile") != GRAPH_PROFILE:
        raise ValueError(f"resource graph must use profile {GRAPH_PROFILE!r}")
    if nested.get("read_only") is not True or nested.get("write_performed") is not False:
        raise ValueError("nested report must declare read_only=true and write_performed=false")
    if graph.get("read_only") is not True or graph.get("write_performed") is not False:
        raise ValueError("resource graph must declare read_only=true and write_performed=false")
    if int(nested.get("source_vehicle_id", -1)) != int(graph.get("source_vehicle_id", -2)):
        raise ValueError("nested and resource graph reports have different source IDs")

    variants = {
        name: _analyze_variant(nested, graph, name)
        for name in ("HI", "LO")
    }
    hi_ids = {x["resource_id"] for x in variants["HI"]["own_identity_graph_matches"]}
    lo_ids = {x["resource_id"] for x in variants["LO"]["own_identity_graph_matches"]}
    hi_graph_ids = {x["resource_id"] for x in _graph_variant_nodes(graph, "HI")}
    lo_graph_ids = {x["resource_id"] for x in _graph_variant_nodes(graph, "LO")}

    hi_fields = {
        (x["resource_id"], x["schema"], x["field_hash"], x["gcid"])
        for x in variants["HI"]["own_identity_graph_matches"]
    }
    lo_fields = {
        (x["resource_id"], x["schema"], x["field_hash"], x["gcid"])
        for x in variants["LO"]["own_identity_graph_matches"]
    }

    return {
        "profile": "pc-retail-identity-resource-consistency-v1",
        "read_only": True,
        "write_performed": False,
        "source_vehicle_id": int(nested["source_vehicle_id"]),
        "variants": variants,
        "hi_lo_consistency": {
            "same_own_identity_resource_ids": hi_ids == lo_ids,
            "hi_only_own_identity_resource_ids": sorted(hi_ids - lo_ids),
            "lo_only_own_identity_resource_ids": sorted(lo_ids - hi_ids),
            "same_own_identity_field_values": hi_fields == lo_fields,
            "hi_only_own_identity_fields": sorted(hi_fields - lo_fields),
            "lo_only_own_identity_fields": sorted(lo_fields - hi_fields),
            "same_typed_graph_resource_id_set": hi_graph_ids == lo_graph_ids,
            "hi_only_typed_graph_resource_ids": sorted(hi_graph_ids - lo_graph_ids),
            "lo_only_typed_graph_resource_ids": sorted(lo_graph_ids - hi_graph_ids),
        },
        "rewrite_authority": "none; read-only evidence inventory only",
        "warning": (
            "Matching a schema-declared own GameChangerID to ResourceID low32 is "
            "identity evidence, not proof of exclusive ownership. A non-own UniqueId "
            "matching graph low32 is a candidate reference, not automatic rewrite "
            "authority. This report does not allocate or rewrite any IDs."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect HI/LO own GameChangerID and ResourceID consistency."
    )
    parser.add_argument("--nested-report", required=True, type=Path)
    parser.add_argument("--resource-graph-report", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path("identity-resource-consistency-v1.json"))
    args = parser.parse_args()
    try:
        result = inspect_identity_consistency(
            _load_json(args.nested_report),
            _load_json(args.resource_graph_report),
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2

    print(f"Identity consistency report written: {args.output.resolve()}")
    print(f"Source vehicle ID: {result['source_vehicle_id']}")
    for variant in ("HI", "LO"):
        summary = result["variants"][variant]["summary"]
        print(
            f"{variant}: graph={summary['graph_nodes']} "
            f"own IDs={summary['own_identity_fields']} "
            f"matched={summary['own_identity_fields_matching_graph']} "
            f"missing={summary['own_identity_resources_missing_from_graph']} "
            f"low32 mismatch={summary['own_identity_low32_mismatches']} "
            f"no own ID={summary['graph_nodes_without_own_identity']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
