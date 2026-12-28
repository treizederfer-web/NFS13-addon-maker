"""Read-only comparison of nested identity profiles across vehicle HI/LO pairs.

This research tool measures how well observed vehicles fit the legacy GT-R V4
identity window and compares direct physical-resource imports. It never writes
or retargets BNDLs, and its findings are not authorization to rewrite resources.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


NESTED_PROFILE = "pc-retail-nested-unique-id-inspection-v3"
GRAPH_PROFILE = "pc-retail-typed-resource-graph-inspection-v1"
LEGACY_NAMESPACE = 0x0100000000000000
LEGACY_CHILD_DELTAS = range(4, 9)
LEGACY_ID_MAP_DELTAS = {0, 4, 5, 6, 7, 8, 23}


def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: report root must be a JSON object")
    return value


def _parse_hex(value: Any, label: str) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value, 16)
        except ValueError as exc:
            raise ValueError(f"{label}: invalid hexadecimal value {value!r}") from exc
    raise ValueError(f"{label}: expected hexadecimal string or integer")


def _own_identity_entries(report: dict[str, Any], variant: str) -> list[dict[str, Any]]:
    source_id = int(report["source_vehicle_id"])
    objects = report["variants"][variant].get("objects", [])
    entries: list[dict[str, Any]] = []
    seen: set[tuple[str, int, str]] = set()

    for obj in objects:
        object_id = str(obj.get("resource_id", ""))
        schema = obj.get("root_schema")
        stream = int(obj.get("stream", 0))
        own_fields = [
            field for field in obj.get("unique_id_fields", [])
            if field.get("is_resource_own_id") is True
        ]
        for field in own_fields:
            value = int(field["value"])
            field_resource_id = str(field.get("resource_id") or object_id)
            key = (field_resource_id, stream, str(schema))
            if key in seen:
                continue
            seen.add(key)
            entries.append({
                "resource_id": field_resource_id,
                "resource_type_id": field.get("resource_type_id", obj.get("resource_type_id")),
                "stream": stream,
                "schema": schema,
                "gcid": value,
                "source_delta": value - source_id,
                "field_hash": field.get("field_hash"),
                "field_index": field.get("field_index"),
            })

    return sorted(entries, key=lambda item: (
        item["source_delta"], item["resource_id"], item["stream"]
    ))


def _summarize_nested_variant(
    report: dict[str, Any],
    variant: str,
) -> dict[str, Any]:
    source_id = int(report["source_vehicle_id"])
    variant_data = report["variants"][variant]
    entries = _own_identity_entries(report, variant)
    by_schema: dict[str, dict[str, Any]] = {}

    for entry in entries:
        name = str(entry["schema"] or "<unknown>")
        item = by_schema.setdefault(name, {
            "identity_entries": 0,
            "inside_legacy_window": 0,
            "outside_legacy_window": 0,
            "deltas": [],
        })
        item["identity_entries"] += 1
        delta = entry["source_delta"]
        item["deltas"].append(delta)
        if 0 <= delta <= 0x100:
            item["inside_legacy_window"] += 1
        else:
            item["outside_legacy_window"] += 1

    for item in by_schema.values():
        values = item.pop("deltas")
        item["minimum_source_delta"] = min(values) if values else None
        item["maximum_source_delta"] = max(values) if values else None

    inside = [item for item in entries if 0 <= item["source_delta"] <= 0x100]
    legacy_id_map_candidates = [
        item for item in inside
        if item["source_delta"] in LEGACY_ID_MAP_DELTAS
    ]
    inside_not_in_fixed_delta_set = [
        item for item in inside
        if item["source_delta"] not in LEGACY_ID_MAP_DELTAS
    ]
    delta_counts: dict[str, int] = {}
    for item in inside:
        delta = str(item["source_delta"])
        delta_counts[delta] = delta_counts.get(delta, 0) + 1

    return {
        "object_resources_inspected": len(variant_data.get("objects", [])),
        "own_identity_entries": len(entries),
        "own_identity_resource_ids": len({item["resource_id"] for item in entries}),
        "inside_legacy_source_plus_0x100_window": len(inside),
        "outside_legacy_source_plus_0x100_window": len(entries) - len(inside),
        "legacy_window_coverage": (
            round(len(inside) / len(entries), 6) if entries else 0.0
        ),
        "inside_window_at_legacy_resource_map_deltas": len(legacy_id_map_candidates),
        "inside_window_outside_legacy_resource_map_deltas": len(inside_not_in_fixed_delta_set),
        "legacy_resource_map_candidate_deltas": sorted(LEGACY_ID_MAP_DELTAS),
        "inside_window_own_identity_delta_counts": {
            key: delta_counts[key] for key in sorted(delta_counts, key=int)
        },
        "inside_window_own_identity_not_in_fixed_delta_set": inside_not_in_fixed_delta_set,
        "by_schema": dict(sorted(by_schema.items())),
        "own_identity_entries_detail": entries,
        "nested_summary": variant_data.get("summary", {}),
    }


def _summarize_physical_imports(
    graph_report: dict[str, Any],
    variant: str,
) -> dict[str, Any]:
    source_id = int(graph_report["source_vehicle_id"])
    data = graph_report["variants"][variant]
    physical_roots = [
        root for root in data.get("roots", [])
        if root.get("label") == "RaceCarPhysicalDefinition"
    ]
    if len(physical_roots) != 1:
        return {
            "available": False,
            "reason": (
                "expected exactly one RaceCarPhysicalDefinition root; "
                f"found {len(physical_roots)}"
            ),
        }

    physical_id = physical_roots[0]["resource_id"]
    edges = [
        edge for edge in data.get("edges", [])
        if edge.get("owner_resource_id") == physical_id
    ]
    targets: list[dict[str, Any]] = []
    type_counts: dict[str, int] = {}
    for edge in edges:
        target_types = sorted({
            target.get("type_id", "unknown")
            for target in edge.get("targets", [])
        })
        target_id = edge.get("resource_id")
        for type_id in target_types or [edge.get("edge_kind", "unknown")]:
            type_counts[type_id] = type_counts.get(type_id, 0) + 1
        targets.append({
            "resource_id": target_id,
            "offset": edge.get("offset"),
            "edge_kind": edge.get("edge_kind"),
            "target_type_ids": target_types,
            "local_resource_count": edge.get("local_resource_count", 0),
            "other_variant_resource_count": edge.get("other_variant_resource_count", 0),
        })

    expected = {
        f"0x{LEGACY_NAMESPACE | (source_id + delta):016X}"
        for delta in LEGACY_CHILD_DELTAS
    }
    actual = {item["resource_id"] for item in targets}
    return {
        "available": True,
        "physical_definition_resource_id": physical_id,
        "direct_import_edge_count": len(edges),
        "direct_import_targets": sorted(
            targets,
            key=lambda item: (
                int(item["offset"], 16) if item["offset"] else -1,
                item["resource_id"] or "",
            ),
        ),
        "direct_targets_by_type": dict(sorted(type_counts.items())),
        "legacy_v4_expected_child_resource_ids": sorted(expected),
        "legacy_v4_expected_children_found": sorted(actual & expected),
        "legacy_v4_expected_children_missing": sorted(expected - actual),
        "all_five_legacy_v4_children_present": expected.issubset(actual),
        "warning": (
            "Direct imports are structural evidence only. This report does not "
            "establish exclusive ownership; incoming references are scoped to "
            "the supplied HI/LO pair."
        ),
    }


def _vehicle_profile(
    nested_report: dict[str, Any],
    graph_report: dict[str, Any] | None,
) -> dict[str, Any]:
    if nested_report.get("profile") != NESTED_PROFILE:
        raise ValueError(
            "nested report must use profile "
            f"{NESTED_PROFILE!r}; got {nested_report.get('profile')!r}"
        )
    if nested_report.get("write_performed") is not False:
        raise ValueError("nested report must explicitly declare write_performed=false")

    source_id = int(nested_report["source_vehicle_id"])
    variants = {
        name: _summarize_nested_variant(nested_report, name)
        for name in ("HI", "LO")
    }

    graph_variants = None
    if graph_report is not None:
        if graph_report.get("profile") != GRAPH_PROFILE:
            raise ValueError(
                "resource graph report must use profile "
                f"{GRAPH_PROFILE!r}; got {graph_report.get('profile')!r}"
            )
        if int(graph_report["source_vehicle_id"]) != source_id:
            raise ValueError("nested and resource graph reports have different source IDs")
        if graph_report.get("write_performed") is not False:
            raise ValueError("resource graph report must explicitly declare write_performed=false")
        graph_variants = {
            name: _summarize_physical_imports(graph_report, name)
            for name in ("HI", "LO")
        }

    return {
        "source_vehicle_id": source_id,
        "nested_profile": nested_report["profile"],
        "nested_hi_lo_comparison": nested_report.get("hi_lo_comparison", {}),
        "variants": variants,
        "resource_graph_profile": graph_report.get("profile") if graph_report else None,
        "resource_graph_hi_lo_comparison": (
            graph_report.get("hi_lo_comparison") if graph_report else None
        ),
        "physical_imports": graph_variants,
    }


def compare_reports(
    nested_reports: list[dict[str, Any]],
    graph_reports: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if not nested_reports:
        raise ValueError("at least one nested identity report is required")

    graph_by_source: dict[int, dict[str, Any]] = {}
    for report in graph_reports or []:
        source_id = int(report.get("source_vehicle_id", -1))
        if source_id in graph_by_source:
            raise ValueError(f"duplicate resource graph report for source ID {source_id}")
        graph_by_source[source_id] = report

    vehicles: list[dict[str, Any]] = []
    seen_source_ids: set[int] = set()
    for nested in nested_reports:
        source_id = int(nested.get("source_vehicle_id", -1))
        if source_id in seen_source_ids:
            raise ValueError(f"duplicate nested identity report for source ID {source_id}")
        seen_source_ids.add(source_id)

    unmatched_graph_sources = sorted(set(graph_by_source) - seen_source_ids)
    if unmatched_graph_sources:
        raise ValueError(
            "resource graph report has different source IDs from the supplied nested reports: "
            f"{unmatched_graph_sources}"
        )

    for nested in nested_reports:
        source_id = int(nested["source_vehicle_id"])
        vehicles.append(_vehicle_profile(nested, graph_by_source.get(source_id)))

    vehicles.sort(key=lambda item: item["source_vehicle_id"])
    all_schemas = sorted({
        schema
        for vehicle in vehicles
        for variant in vehicle["variants"].values()
        for schema in variant["by_schema"]
    })

    schema_comparison: dict[str, dict[str, Any]] = {}
    for schema in all_schemas:
        counts = {}
        for vehicle in vehicles:
            per_variant = {
                variant: data["by_schema"].get(schema, {}).get("identity_entries", 0)
                for variant, data in vehicle["variants"].items()
            }
            counts[str(vehicle["source_vehicle_id"])] = per_variant
        schema_comparison[schema] = counts

    return {
        "profile": "pc-retail-cross-vehicle-identity-profile-comparison-v1",
        "read_only": True,
        "write_performed": False,
        "vehicles_compared": len(vehicles),
        "vehicles": vehicles,
        "schema_identity_entry_comparison": schema_comparison,
        "interpretation_warning": (
            "A UniqueId equal to a resource's low32 value is identity evidence, "
            "not proof that the resource is exclusively vehicle-owned or safe to "
            "retarget. The sourceID+0x100 window is included only to measure the "
            "legacy GT-R V4 profile; it is not assumed to be a universal allocation rule. "
            "Physical imports and HI/LO-local incoming references are not proof of "
            "global ownership. Use the exact full-ResourceID global incoming scan "
            "before any production ID remap."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read-only comparison of nested identity profiles across vehicles."
    )
    parser.add_argument(
        "--nested-report",
        action="append",
        required=True,
        type=Path,
        help="Nested UniqueId inspection v3 report; repeat for each vehicle.",
    )
    parser.add_argument(
        "--resource-graph-report",
        action="append",
        default=[],
        type=Path,
        help="Typed resource graph v1 report; repeat for vehicles with one available.",
    )
    parser.add_argument("--output", type=Path, default=Path("identity-profile-comparison-v1.json"))
    args = parser.parse_args()

    try:
        nested = [_load_json(path) for path in args.nested_report]
        graphs = [_load_json(path) for path in args.resource_graph_report]
        result = compare_reports(nested, graphs)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2

    print(f"Identity profile comparison written: {args.output.resolve()}")
    print(f"Vehicles compared: {result['vehicles_compared']}")
    for vehicle in result["vehicles"]:
        source_id = vehicle["source_vehicle_id"]
        hi = vehicle["variants"]["HI"]
        lo = vehicle["variants"]["LO"]
        print(
            f"{source_id}: HI own IDs={hi['own_identity_entries']} "
            f"legacy-window={hi['inside_legacy_source_plus_0x100_window']}; "
            f"LO own IDs={lo['own_identity_entries']} "
            f"legacy-window={lo['inside_legacy_source_plus_0x100_window']}"
        )
        physical = vehicle["physical_imports"]
        if physical:
            print(
                f"  physical direct imports: HI={physical['HI'].get('direct_import_edge_count', 0)}, "
                f"LO={physical['LO'].get('direct_import_edge_count', 0)}, "
                "legacy +4..+8 profile="
                f"{physical['HI'].get('all_five_legacy_v4_children_present', False)}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
