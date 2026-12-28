"""Read-only recursive resource-graph inspector for PC vehicle HI/LO BNDLs.

The walker follows every locally resolved BNDL import from the vehicle identity
roots, regardless of data resource type. GenesysType (0x014) schema metadata is
reported separately and is not traversed as vehicle payload. Missing imports
are recorded, not treated as proven missing assets: they may resolve in other
game bundles. Incoming-reference evidence is scoped to the supplied HI/LO pair
and does not prove global ownership.
"""
from __future__ import annotations

import argparse
import json
from collections import deque
from pathlib import Path
from typing import Any

from nfs13_addon_maker.bndl import Bundle, BundleError, Resource
from nfs13_addon_maker.genesys import (
    TYPE_OBJECT,
    TYPE_GENESYS,
    TYPE_CONVEX_HULL,
    TYPE_GRAPHICS_SPEC,
    TypeDatabase,
    object_schema,
    scalar_unique_id_fields,
)
from nfs13_addon_maker.retarget import detect_source_vehicle_id
from nfs13_addon_maker.resource_types import resource_type_name

try:
    from .inspect_identity_graph import _find_roots, _gcid_fields, _schema_info
except ImportError:
    from inspect_identity_graph import _find_roots, _gcid_fields, _schema_info


def _key(resource: Resource) -> tuple[int, int, int]:
    return resource.resource_id, resource.stream, id(resource)


def _root_resources(
    bundle: Bundle,
    type_db: TypeDatabase,
    source_id: int,
    variant: str,
) -> tuple[list[tuple[str, Resource]], list[dict[str, Any]]]:
    component, physical = _find_roots(bundle, type_db, source_id, variant)
    roots: list[tuple[str, Resource]] = [
        ("VehicleComponent", component),
        ("RaceCarPhysicalDefinition", physical),
    ]
    graphics = [
        resource
        for resource in bundle.resources
        if resource.type_id == TYPE_GRAPHICS_SPEC
        and (resource.resource_id & 0xFFFFFFFF) == source_id
    ]
    for resource in graphics:
        roots.append(("VehicleGraphicsSpec", resource))
    info = [
        {
            "label": label,
            "resource_id": f"0x{resource.resource_id:016X}",
            "type_id": f"0x{resource.type_id:03X}",
            "type_name": resource_type_name(resource.type_id),
            "stream": resource.stream,
        }
        for label, resource in roots
    ]
    return roots, info


def _node_info(
    resource: Resource,
    type_db: TypeDatabase,
    bundle: Bundle,
    variant: str,
    incoming_index: dict[str, dict[int, list[dict[str, Any]]]],
) -> dict[str, Any]:
    gcids = _gcid_fields(resource, type_db, bundle.endian)
    low_id = resource.resource_id & 0xFFFFFFFF
    own_identity_fields = [item for item in gcids if item["value"] == low_id]
    schema = _schema_info(resource, type_db, bundle.endian)
    return {
        "resource_id": f"0x{resource.resource_id:016X}",
        "type_id": f"0x{resource.type_id:03X}",
        "type_name": resource_type_name(resource.type_id),
        "stream": resource.stream,
        "chunk0_size": len(resource.chunks[0]) if resource.chunks else 0,
        "import_count": resource.import_count,
        "schema": schema,
        "game_changer_ids": gcids,
        "resource_id_low32": low_id,
        "own_identity_gcid_matches": own_identity_fields,
        "incoming_references": incoming_index[variant].get(resource.resource_id, []),
    }


def _edge_kind(type_ids: set[int], local_count: int) -> str:
    if not local_count:
        return "missing_local"
    if len(type_ids) > 1:
        return "ambiguous_target_types"
    if type_ids == {TYPE_OBJECT}:
        return "genesys_object"
    if type_ids == {TYPE_CONVEX_HULL}:
        return "convex_hull"
    if type_ids == {TYPE_GRAPHICS_SPEC}:
        return "graphics_spec"
    return "other"


def _inspect_variant(
    variant: str,
    bundle: Bundle,
    other_bundle: Bundle,
    type_db: TypeDatabase,
    source_id: int,
    incoming_index: dict[str, dict[int, list[dict[str, Any]]]],
    max_nodes: int,
) -> dict[str, Any]:
    roots, root_info = _root_resources(bundle, type_db, source_id, variant)
    queue = deque((resource, 0) for _, resource in roots)
    seen: set[tuple[int, int, int]] = set()
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    schema_metadata_edges: list[dict[str, str]] = []
    unresolved: list[dict[str, Any]] = []
    cutoffs: list[dict[str, Any]] = []

    while queue:
        resource, depth = queue.popleft()
        identity = _key(resource)
        if identity in seen:
            continue
        seen.add(identity)
        if len(seen) > max_nodes:
            raise BundleError(
                f"{variant}: resource graph exceeded safety limit ({max_nodes} nodes)"
            )

        info = _node_info(resource, type_db, bundle, variant, incoming_index)
        info["depth_from_root"] = depth
        nodes.append(info)

        # All non-GenesysType resources can own import edges. Do not restrict
        # traversal to a hand-maintained list of model/physics resource types:
        # graphics, textures, animation, audio and future types can all form
        # nested resource dependencies. GenesysType is schema metadata, handled
        # as a special edge above.

        for imported in resource.imports(bundle.endian):
            local_matches = bundle.by_id(imported.resource_id)
            other_matches = other_bundle.by_id(imported.resource_id)
            matched_types = {item.type_id for item in local_matches}

            if local_matches and matched_types == {TYPE_GENESYS}:
                schema_metadata_edges.append({
                    "owner_resource_id": f"0x{resource.resource_id:016X}",
                    "offset": f"0x{imported.offset:X}",
                    "resource_id": f"0x{imported.resource_id:016X}",
                })
                continue

            if not local_matches:
                unresolved.append({
                    "owner_resource_id": f"0x{resource.resource_id:016X}",
                    "owner_type_id": f"0x{resource.type_id:03X}",
                    "owner_stream": resource.stream,
                    "owner_schema": info["schema"]["schema_name"] if info["schema"] else None,
                    "offset": f"0x{imported.offset:X}",
                    "resource_id": f"0x{imported.resource_id:016X}",
                    "present_in_other_variant": bool(other_matches),
                    "other_variant_types": sorted(
                        f"0x{item.type_id:03X}" for item in other_matches
                    ),
                    "other_variant_type_names": sorted(
                        resource_type_name(item.type_id) for item in other_matches
                    ),
                })

            edge = {
                "owner_resource_id": f"0x{resource.resource_id:016X}",
                "owner_stream": resource.stream,
                "owner_type_id": f"0x{resource.type_id:03X}",
                "owner_schema": info["schema"]["schema_name"] if info["schema"] else None,
                "offset": f"0x{imported.offset:X}",
                "resource_id": f"0x{imported.resource_id:016X}",
                "edge_kind": _edge_kind(matched_types, len(local_matches)),
                "local_resource_count": len(local_matches),
                "target_type_ids": sorted(f"0x{value:03X}" for value in matched_types),
                "target_type_names": sorted(resource_type_name(value) for value in matched_types),
                "target_streams": sorted({target.stream for target in local_matches}),
                "ambiguous_target_type": len(matched_types) > 1,
                "other_variant_resource_count": len(other_matches),
                "targets": [
                    {
                        "type_id": f"0x{target.type_id:03X}",
                        "type_name": resource_type_name(target.type_id),
                        "stream": target.stream,
                        "import_count": target.import_count,
                        "chunk0_size": len(target.chunks[0]) if target.chunks else 0,
                        "schema": _schema_info(target, type_db, bundle.endian),
                    }
                    for target in local_matches
                ],
            }
            edges.append(edge)

            for target in local_matches:
                if target.type_id != TYPE_GENESYS:
                    if depth >= 64:
                        cutoffs.append({
                            "resource_id": edge["resource_id"],
                            "owner_resource_id": edge["owner_resource_id"],
                            "reason": "maximum graph depth 64 reached",
                        })
                    else:
                        queue.append((target, depth + 1))

    graph_ids = {node["resource_id"] for node in nodes}
    for node in nodes:
        incoming = node["incoming_references"]
        owners = {item["owner_resource_id"] for item in incoming}
        owners_in_graph = sorted(owners & graph_ids)
        owners_outside_graph = sorted(owners - graph_ids)
        node["incoming_unique_owner_count"] = len(owners)
        node["incoming_owners_in_graph"] = owners_in_graph
        node["incoming_owners_outside_graph"] = owners_outside_graph
        node["only_referenced_by_discovered_graph_within_this_bundle"] = (
            bool(owners) and not owners_outside_graph
        )

    by_type: dict[str, int] = {}
    for node in nodes:
        by_type[node["type_id"]] = by_type.get(node["type_id"], 0) + 1

    return {
        "bundle_resource_count": len(bundle.resources),
        "roots": root_info,
        "nodes": sorted(
            nodes,
            key=lambda item: (
                int(item["type_id"], 16),
                int(item["resource_id"], 16),
                item["stream"],
            ),
        ),
        "edges": sorted(
            edges,
            key=lambda item: (
                int(item["owner_resource_id"], 16),
                int(item["offset"], 16),
                int(item["resource_id"], 16),
            ),
        ),
        "schema_metadata_edge_count": len(schema_metadata_edges),
        "distinct_schema_metadata_ids": sorted({
            item["resource_id"] for item in schema_metadata_edges
        }),
        "unresolved_imports": unresolved,
        "traversal_cutoffs": cutoffs,
        "summary": {
            "node_entries": len(nodes),
            "unique_resource_ids": len(graph_ids),
            "nodes_by_type": by_type,
            "data_edges": len(edges),
            "unresolved_imports": len(unresolved),
            "schema_metadata_edges": len(schema_metadata_edges),
            "nodes_with_own_identity_gcid": sum(
                1 for node in nodes if node["own_identity_gcid_matches"]
            ),
            "nodes_with_incoming_owners_outside_discovered_graph": sum(
                1 for node in nodes if node["incoming_owners_outside_graph"]
            ),
            "nodes_without_incoming_references": sum(
                1 for node in nodes if not node["incoming_references"]
            ),
        },
    }


def _compare_variants(hi: dict[str, Any], lo: dict[str, Any]) -> dict[str, Any]:
    hi_ids = {node["resource_id"] for node in hi["nodes"]}
    lo_ids = {node["resource_id"] for node in lo["nodes"]}

    hi_roots = {root["label"]: root["resource_id"] for root in hi["roots"]}
    lo_roots = {root["label"]: root["resource_id"] for root in lo["roots"]}
    hi_to_lo_root_ids: dict[str, str] = {}
    paired_root_identities = []
    for label in sorted(set(hi_roots) & set(lo_roots)):
        hi_root_id = hi_roots[label]
        lo_root_id = lo_roots[label]
        if hi_root_id != lo_root_id:
            hi_to_lo_root_ids[hi_root_id] = lo_root_id
            paired_root_identities.append({
                "label": label,
                "HI_resource_id": hi_root_id,
                "LO_resource_id": lo_root_id,
            })

    def normalize_resource_id(resource_id: str, mapping: dict[str, str]) -> str:
        return mapping.get(resource_id, resource_id)

    def edge_key(edge: dict[str, Any], resource_id_map: dict[str, str] | None = None) -> tuple:
        resource_id_map = resource_id_map or {}
        target_signature = tuple(sorted(
            (target["type_id"], target["stream"])
            for target in edge["targets"]
        ))
        return (
            normalize_resource_id(edge["owner_resource_id"], resource_id_map),
            edge["owner_stream"],
            edge["offset"],
            normalize_resource_id(edge["resource_id"], resource_id_map),
            edge["edge_kind"],
            target_signature,
        )

    def logical_edge_key(
        edge: dict[str, Any],
        resource_id_map: dict[str, str] | None = None,
    ) -> tuple:
        resource_id_map = resource_id_map or {}
        return (
            normalize_resource_id(edge["owner_resource_id"], resource_id_map),
            edge["offset"],
            normalize_resource_id(edge["resource_id"], resource_id_map),
            edge["edge_kind"],
            tuple(sorted(edge.get("target_type_ids", []))),
        )

    def edge_rows(edge_keys: set[tuple]) -> list[dict[str, Any]]:
        return [
            {
                "owner_resource_id": owner,
                "owner_stream": owner_stream,
                "offset": offset,
                "resource_id": target,
                "edge_kind": kind,
                "target_signature": target_signature,
            }
            for owner, owner_stream, offset, target, kind, target_signature
            in sorted(edge_keys)
        ]

    def logical_edge_rows(edge_keys: set[tuple]) -> list[dict[str, Any]]:
        return [
            {
                "owner_resource_id": owner,
                "offset": offset,
                "resource_id": target,
                "edge_kind": kind,
                "target_type_ids": target_type_ids,
            }
            for owner, offset, target, kind, target_type_ids in sorted(edge_keys)
        ]

    def node_stream_map(
        report: dict[str, Any],
        resource_id_map: dict[str, str] | None = None,
    ) -> dict[tuple[str, str], tuple[int, ...]]:
        resource_id_map = resource_id_map or {}
        streams_by_node: dict[tuple[str, str], list[int]] = {}
        for node in report["nodes"]:
            key = (
                normalize_resource_id(node["resource_id"], resource_id_map),
                node["type_id"],
            )
            streams_by_node.setdefault(key, []).append(node["stream"])
        return {
            key: tuple(sorted(streams))
            for key, streams in streams_by_node.items()
        }

    hi_edges = {edge_key(edge) for edge in hi["edges"]}
    lo_edges = {edge_key(edge) for edge in lo["edges"]}
    hi_ids_normalized = {
        normalize_resource_id(resource_id, hi_to_lo_root_ids)
        for resource_id in hi_ids
    }
    hi_edges_normalized = {
        edge_key(edge, hi_to_lo_root_ids)
        for edge in hi["edges"]
    }
    hi_logical_edges_normalized = {
        logical_edge_key(edge, hi_to_lo_root_ids)
        for edge in hi["edges"]
    }
    lo_logical_edges = {logical_edge_key(edge) for edge in lo["edges"]}

    hi_stream_map = node_stream_map(hi, hi_to_lo_root_ids)
    lo_stream_map = node_stream_map(lo)
    stream_placement_differences = []
    for resource_id, type_id in sorted(set(hi_stream_map) | set(lo_stream_map)):
        hi_streams = hi_stream_map.get((resource_id, type_id))
        lo_streams = lo_stream_map.get((resource_id, type_id))
        if hi_streams != lo_streams:
            stream_placement_differences.append({
                "resource_id": resource_id,
                "type_id": type_id,
                "HI_streams": list(hi_streams) if hi_streams is not None else None,
                "LO_streams": list(lo_streams) if lo_streams is not None else None,
            })

    return {
        "paired_root_identities": paired_root_identities,
        "same_resource_id_set": hi_ids == lo_ids,
        "hi_only_resource_ids": sorted(hi_ids - lo_ids),
        "lo_only_resource_ids": sorted(lo_ids - hi_ids),
        "same_data_edge_set": hi_edges == lo_edges,
        "hi_only_edges": edge_rows(hi_edges - lo_edges),
        "lo_only_edges": edge_rows(lo_edges - hi_edges),
        "same_resource_id_set_after_root_normalization": hi_ids_normalized == lo_ids,
        "hi_only_resource_ids_after_root_normalization": sorted(hi_ids_normalized - lo_ids),
        "lo_only_resource_ids_after_root_normalization": sorted(lo_ids - hi_ids_normalized),
        "same_data_edge_set_after_root_normalization": hi_edges_normalized == lo_edges,
        "same_stream_aware_data_edge_set_after_root_normalization": hi_edges_normalized == lo_edges,
        "hi_only_edges_after_root_normalization": edge_rows(hi_edges_normalized - lo_edges),
        "lo_only_edges_after_root_normalization": edge_rows(lo_edges - hi_edges_normalized),
        "same_logical_data_edge_set_after_root_normalization": (
            hi_logical_edges_normalized == lo_logical_edges
        ),
        "hi_only_logical_edges_after_root_normalization": logical_edge_rows(
            hi_logical_edges_normalized - lo_logical_edges
        ),
        "lo_only_logical_edges_after_root_normalization": logical_edge_rows(
            lo_logical_edges - hi_logical_edges_normalized
        ),
        "same_node_stream_placement_after_root_normalization": (
            hi_stream_map == lo_stream_map
        ),
        "stream_placement_differences_after_root_normalization": (
            stream_placement_differences
        ),
    }

def inspect_pair(
    hi: Bundle,
    lo: Bundle,
    source_id: int | None,
    max_nodes: int = 2000,
) -> dict[str, Any]:
    bundles = {"HI": hi, "LO": lo}
    bundle_list = [hi, lo]
    if source_id is None:
        source_id = detect_source_vehicle_id(bundle_list)
    if not 0 < source_id <= 0xFFFFFFFF:
        raise BundleError("source vehicle ID must be a positive uint32")

    type_db = TypeDatabase(bundle_list)
    incoming_index = {
        variant: {}
        for variant in bundles
    }
    for variant, bundle in bundles.items():
        for owner in bundle.resources:
            for imported in owner.imports(bundle.endian):
                incoming_index[variant].setdefault(imported.resource_id, []).append({
                    "owner_resource_id": f"0x{owner.resource_id:016X}",
                    "owner_type_id": f"0x{owner.type_id:03X}",
                    "owner_stream": owner.stream,
                    "import_offset": f"0x{imported.offset:X}",
                })

    hi_report = _inspect_variant(
        "HI", hi, lo, type_db, source_id, incoming_index, max_nodes
    )
    lo_report = _inspect_variant(
        "LO", lo, hi, type_db, source_id, incoming_index, max_nodes
    )

    return {
        "profile": "pc-retail-typed-resource-graph-inspection-v3",
        "source_vehicle_id": source_id,
        "read_only": True,
        "write_performed": False,
        "warning": (
            "Incoming references are scanned only inside the supplied HI/LO pair. "
            "They do not prove global ownership across other vehicle bundles. "
            "A matching UniqueId and resource low ID is identity evidence, not "
            "automatic authorization to retarget that resource."
        ),
        "variants": {"HI": hi_report, "LO": lo_report},
        "hi_lo_comparison": _compare_variants(hi_report, lo_report),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read-only typed resource graph diagnostic for NFS13 vehicle HI/LO BNDLs"
    )
    parser.add_argument("--hi", required=True, help="Source PC HI BNDL")
    parser.add_argument("--lo", required=True, help="Source PC LO BNDL")
    parser.add_argument("--source-vehicle-id", type=lambda value: int(value, 0), default=None)
    parser.add_argument("--max-nodes", type=int, default=2000)
    parser.add_argument("--output", default="resource-graph-report-v3.json")
    args = parser.parse_args()

    try:
        hi = Bundle.open(args.hi)
        lo = Bundle.open(args.lo)
        report = inspect_pair(hi, lo, args.source_vehicle_id, args.max_nodes)
        output = Path(args.output)
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Typed resource graph report written: {output.resolve()}")
        print(f"Source vehicle ID: {report['source_vehicle_id']}")
        for variant in ("HI", "LO"):
            summary = report["variants"][variant]["summary"]
            print(
                f"{variant}: nodes={summary['unique_resource_ids']} "
                f"data_edges={summary['data_edges']} "
                f"own_GCID_matches={summary['nodes_with_own_identity_gcid']} "
                f"unresolved={summary['unresolved_imports']}"
            )
        comparison = report["hi_lo_comparison"]
        print(
            "HI/LO graph agreement: "
            f"resource_ids={comparison['same_resource_id_set']} "
            f"data_edges={comparison['same_data_edge_set']}"
        )
        return 0
    except (OSError, BundleError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
