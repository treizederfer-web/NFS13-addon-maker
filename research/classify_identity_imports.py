"""Classify exact full-ResourceID incoming BNDL imports for a vehicle graph.

This is a read-only research report. It groups incoming serialized import edges
by source HI/LO pair, other vehicle BNDLs, mod BNDLs and other game BNDLs.
It does not prove ownership and never rewrites BNDLs.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path, PurePosixPath
import re
from typing import Any


GRAPH_PROFILES = {
    "pc-retail-typed-resource-graph-inspection-v1",
    "pc-retail-typed-resource-graph-inspection-v2",
    "pc-retail-typed-resource-graph-inspection-v3",
}
IMPORT_PROFILE = "pc-retail-bndl-import-reference-catalog-v1"


def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: report root must be a JSON object")
    return value


def _resource_id(value: Any, label: str) -> int:
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = int(value, 16)
        except ValueError as exc:
            raise ValueError(f"{label}: invalid full ResourceID {value!r}") from exc
    else:
        raise ValueError(f"{label}: expected full ResourceID string")
    if not 0 <= parsed <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError(f"{label}: ResourceID outside uint64 range")
    return parsed


def _source_pair_names(source_id: int, overrides: list[str] | None) -> set[str]:
    names = overrides or [
        f"VEH_{source_id}_HI.BNDL",
        f"VEH_{source_id}_LO.BNDL",
    ]
    normalized = {PurePosixPath(name.replace("\\", "/")).name.casefold() for name in names}
    if not normalized or any(not name.endswith(".bndl") for name in normalized):
        raise ValueError("source bundle names must be BNDL filenames")
    return normalized


def _bundle_category(path: str, source_names: set[str]) -> str:
    normalized = path.replace("\\", "/").strip("/")
    parts = [part.casefold() for part in normalized.split("/") if part]
    basename = parts[-1] if parts else ""

    # A same-named BNDL staged under mods is still a mod owner, not the
    # original source-pair file.
    if "mods" in parts:
        return "mods"
    if basename in source_names:
        return "source_pair"
    if re.fullmatch(r"veh_\d+_(?:hi|lo)\.bndl", basename):
        return "other_vehicle"
    return "other_game_bndl"


def _graph_nodes(graph: dict[str, Any]) -> dict[int, dict[str, Any]]:
    if graph.get("profile") not in GRAPH_PROFILES:
        raise ValueError(
            "resource graph must use one of "
            f"{sorted(GRAPH_PROFILES)!r}; got {graph.get('profile')!r}"
        )
    if graph.get("read_only") is not True or graph.get("write_performed") is not False:
        raise ValueError("resource graph must explicitly declare read_only=true and write_performed=false")

    nodes: dict[int, dict[str, Any]] = {}
    for variant in ("HI", "LO"):
        data = graph.get("variants", {}).get(variant)
        if not isinstance(data, dict):
            raise ValueError(f"resource graph is missing {variant} variant")
        for node in data.get("nodes", []):
            rid = _resource_id(node.get("resource_id"), f"{variant} graph node")
            entry = nodes.setdefault(rid, {
                "resource_id": f"0x{rid:016X}",
                "type_ids": set(),
                "schemas": set(),
                "streams_by_variant": {},
                "variants": set(),
                "own_identity_gcid_matches": [],
                "depths_by_variant": {},
            })
            entry["type_ids"].add(node.get("type_id"))
            schema = node.get("schema")
            if schema:
                entry["schemas"].add(schema.get("schema_name") or schema.get("name") or "<unknown>")
            entry["variants"].add(variant)
            variant_streams = entry["streams_by_variant"].setdefault(variant, set())
            if node.get("stream") is not None:
                variant_streams.add(node.get("stream"))
            variant_depths = entry["depths_by_variant"].setdefault(variant, set())
            if node.get("depth_from_root") is not None:
                variant_depths.add(node.get("depth_from_root"))
            for identity in node.get("own_identity_gcid_matches", []):
                item = {
                    "variant": variant,
                    "value": identity.get("value"),
                    "field_hash": identity.get("field_hash"),
                    "field_index": identity.get("field_index"),
                    "field_offset": identity.get("field_offset"),
                }
                if item not in entry["own_identity_gcid_matches"]:
                    entry["own_identity_gcid_matches"].append(item)

    for entry in nodes.values():
        entry["type_ids"] = sorted(x for x in entry["type_ids"] if x is not None)
        entry["schemas"] = sorted(entry["schemas"])
        entry["variants"] = sorted(entry["variants"])
        entry["streams_by_variant"] = {
            variant: sorted(values)
            for variant, values in sorted(entry["streams_by_variant"].items())
        }
        entry["depths_by_variant"] = {
            variant: sorted(values)
            for variant, values in sorted(entry["depths_by_variant"].items())
        }
    return nodes


def _classify_target(
    rid: int,
    node: dict[str, Any],
    edges: list[dict[str, Any]],
    source_names: set[str],
) -> dict[str, Any]:
    incoming: list[dict[str, Any]] = []
    counts = {
        "source_pair": 0,
        "other_vehicle": 0,
        "mods": 0,
        "other_game_bndl": 0,
    }
    bundles_by_category: dict[str, set[str]] = {key: set() for key in counts}
    owner_ids_by_category: dict[str, set[str]] = {key: set() for key in counts}
    for edge in edges:
        if _resource_id(edge.get("target_resource_id"), "import edge target") != rid:
            continue
        path = str(edge.get("source_bundle", ""))
        category = _bundle_category(path, source_names)
        counts[category] += 1
        bundles_by_category[category].add(path)
        owner_ids_by_category[category].add(str(edge.get("source_resource_id", "")))
        incoming.append({
            "source_bundle": path,
            "source_category": category,
            "source_resource_id": edge.get("source_resource_id"),
            "source_type_id": edge.get("source_type_id"),
            "source_stream": edge.get("source_stream"),
            "import_index": edge.get("import_index"),
            "offset": edge.get("offset"),
            "raw_offset": edge.get("raw_offset"),
            "raw_offset_high_bit": edge.get("raw_offset_high_bit"),
        })

    external_game_edges = counts["other_vehicle"] + counts["other_game_bndl"]
    if not incoming:
        classification = "no_incoming_bndl_import_observed"
    elif counts["source_pair"] and not external_game_edges and not counts["mods"]:
        classification = "source_pair_imports_only_in_scanned_root"
    elif external_game_edges:
        classification = "incoming_reference_from_other_game_bndl_observed"
    elif counts["mods"]:
        classification = "incoming_reference_from_mod_bndl_observed"
    else:
        classification = "incoming_bndl_reference_observed"

    locations = node.get("target_locations", [])
    return {
        **node,
        "classification": classification,
        "incoming_import_edge_count": len(incoming),
        "incoming_edges_by_source_category": counts,
        "source_bundles_by_category": {
            key: sorted(value) for key, value in bundles_by_category.items()
        },
        "distinct_owner_resource_ids_by_category": {
            key: sorted(value) for key, value in owner_ids_by_category.items()
        },
        "incoming_imports": sorted(
            incoming,
            key=lambda item: (
                item["source_category"],
                item["source_bundle"],
                item["source_resource_id"] or "",
                item["offset"] or "",
            ),
        ),
        "target_locations": locations,
        "external_game_incoming_edge_count": external_game_edges,
        "ownership_caveat": (
            "Import edges demonstrate serialized dependencies only. No incoming edge "
            "in this scan does not prove exclusive ownership: non-import references, "
            "unscanned files/domains, runtime lookups and other external dependencies "
            "may exist."
        ),
    }


def classify_identity_imports(
    graph: dict[str, Any],
    import_catalog: dict[str, Any],
    *,
    source_bundle_names: list[str] | None = None,
) -> dict[str, Any]:
    source_id = int(graph.get("source_vehicle_id", -1))
    if not 0 < source_id <= 0xFFFFFFFF:
        raise ValueError("resource graph source_vehicle_id must be a positive uint32")
    nodes = _graph_nodes(graph)

    if import_catalog.get("profile") != IMPORT_PROFILE:
        raise ValueError(
            f"global import report must use profile {IMPORT_PROFILE!r}; "
            f"got {import_catalog.get('profile')!r}"
        )
    if import_catalog.get("read_only") is not True:
        raise ValueError("global import report must explicitly declare read_only=true")

    exact_filters = {
        _resource_id(value, "exact target filter")
        for value in import_catalog.get("filters", {}).get("exact_target_resource_ids", [])
    }
    missing_filters = sorted(set(nodes) - exact_filters)
    if missing_filters:
        raise ValueError(
            "global import scan did not include every exact graph ResourceID; "
            f"missing={[f'0x{x:016X}' for x in missing_filters[:12]]}"
        )

    if int(import_catalog.get("summary", {}).get("bundle_or_resource_errors", 0)) != 0:
        raise ValueError("global import report contains bundle/resource scan errors")
    if import_catalog.get("filters", {}).get("unique_id_low32_values", 0):
        # The report may contain additional report-based OR filters. That is okay,
        # but exact matching below remains full-64-bit.
        pass

    source_names = _source_pair_names(source_id, source_bundle_names)
    target_index: dict[int, list[dict[str, Any]]] = {}
    for edge in import_catalog.get("edges", []):
        target = _resource_id(edge.get("target_resource_id"), "global import edge")
        target_index.setdefault(target, []).append(edge)

    results = []
    for rid, node in sorted(nodes.items()):
        locations: list[dict[str, Any]] = []
        seen_locations: set[tuple[str, str, int]] = set()
        # The import scanner's target locations identify copies of this exact
        # ResourceID in bundle tables; duplicate copies do not mean distinct IDs.
        for edge in target_index.get(rid, []):
            for target in edge.get("target_matches_in_scanned_bundles", []):
                location = (
                    str(target.get("bundle", "")),
                    str(target.get("type_id", "")),
                    int(target.get("stream", 0)),
                )
                if location not in seen_locations:
                    seen_locations.add(location)
                    locations.append({
                        "bundle": location[0],
                        "type_id": location[1],
                        "stream": location[2],
                    })
        node = {**node, "target_locations": sorted(
            locations,
            key=lambda item: (item["bundle"], item["type_id"], item["stream"]),
        )}
        results.append(_classify_target(rid, node, target_index.get(rid, []), source_names))

    summary = {
        "graph_resource_ids": len(nodes),
        "targets_with_incoming_imports": sum(
            1 for item in results if item["incoming_import_edge_count"]
        ),
        "targets_with_no_incoming_imports_observed": sum(
            1 for item in results if not item["incoming_import_edge_count"]
        ),
        "targets_with_other_game_incoming_edges": sum(
            1 for item in results if item["external_game_incoming_edge_count"]
        ),
        "targets_with_mod_incoming_edges": sum(
            1 for item in results
            if item["incoming_edges_by_source_category"]["mods"]
        ),
        "source_pair_basenames": sorted(source_names),
        "global_scan_summary": import_catalog.get("summary", {}),
    }
    return {
        "profile": "pc-retail-global-identity-import-ownership-classification-v1",
        "read_only": True,
        "write_performed": False,
        "source_vehicle_id": source_id,
        "source_bundle_names": sorted(source_names),
        "resource_graph_profile": graph["profile"],
        "global_import_profile": import_catalog["profile"],
        "summary": summary,
        "resources": results,
        "interpretation_warning": (
            "This is an incoming BNDL import distribution report, not a definitive "
            "ownership oracle. 'source_pair_imports_only_in_scanned_root' means only "
            "that the scanned import tables showed no incoming edge from another "
            "vehicle/game bundle or mod. Do not retarget based on this label alone."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Classify incoming full-64-bit BNDL imports for a vehicle identity graph."
    )
    parser.add_argument("--resource-graph-report", required=True, type=Path)
    parser.add_argument("--global-import-report", required=True, type=Path)
    parser.add_argument(
        "--source-bundle-name",
        action="append",
        default=[],
        help="Exact source HI/LO BNDL basename; repeat to override VEH_<id>_HI/LO defaults.",
    )
    parser.add_argument("--output", type=Path, default=Path("identity-import-ownership-v1.json"))
    args = parser.parse_args()

    try:
        graph = _load_json(args.resource_graph_report)
        imports = _load_json(args.global_import_report)
        result = classify_identity_imports(
            graph, imports, source_bundle_names=args.source_bundle_name or None
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2

    summary = result["summary"]
    print(f"Identity import classification written: {args.output.resolve()}")
    print(
        f"Resources={summary['graph_resource_ids']} "
        f"with_incoming={summary['targets_with_incoming_imports']} "
        f"other_game_refs={summary['targets_with_other_game_incoming_edges']} "
        f"mod_refs={summary['targets_with_mod_incoming_edges']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
