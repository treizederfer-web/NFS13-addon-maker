"""Classify exact external import targets from typed ResourceGraph reports.

This report is read-only. It distinguishes evidence that a target is present in
a native global bundle, in another vehicle-specific bundle, only in mods, or
nowhere in the complete scanned BNDL root. A location is evidence, not an
automatic ownership oracle.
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
VEHICLE_BUNDLE_NAME = re.compile(r"VEH_\d+_(?:HI|LO)\.BNDL", re.IGNORECASE)


def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: report root must be a JSON object")
    return value


def _resource_id(value: Any, label: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{label}: boolean is not a ResourceID")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = int(value, 16)
        except ValueError as exc:
            raise ValueError(f"{label}: invalid full ResourceID {value!r}") from exc
    else:
        raise ValueError(f"{label}: expected full uint64 ResourceID")
    if not 0 < parsed <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError(f"{label}: ResourceID outside nonzero uint64 range")
    return parsed


def _source_pair_basenames(
    source_vehicle_id: int,
    overrides: list[str] | None,
) -> set[str]:
    names = overrides or [
        f"VEH_{source_vehicle_id}_HI.BNDL",
        f"VEH_{source_vehicle_id}_LO.BNDL",
    ]
    normalized = {
        PurePosixPath(name.replace("\\", "/")).name.casefold()
        for name in names
    }
    if not normalized or any(not name.endswith(".bndl") for name in normalized):
        raise ValueError("source bundle names must be BNDL filenames")
    return normalized


def _source_pair_paths(overrides: list[str] | None) -> set[str]:
    if not overrides:
        return set()
    normalized: set[str] = set()
    for value in overrides:
        raw = value.replace("\\", "/")
        candidate = raw
        path = PurePosixPath(candidate)
        if (
            not candidate
            or path.is_absolute()
            or re.match(r"^[A-Za-z]:", candidate)
            or any(part in {"", ".", ".."} for part in candidate.split("/"))
            or not candidate.casefold().endswith(".bndl")
        ):
            raise ValueError(
                "source bundle paths must be normalized relative BNDL paths "
                "without '.' or '..' components"
            )
        normalized.add(path.as_posix().casefold())
    return normalized


def _location_category(
    bundle: str,
    source_names: set[str],
    source_paths: set[str] | None = None,
) -> str:
    normalized = bundle.replace("\\", "/").strip("/")
    parts = [part.casefold() for part in normalized.split("/") if part]
    basename = parts[-1] if parts else ""
    normalized_path = "/".join(parts)
    exact_source_path = source_paths or set()

    # A same-named source BNDL staged under mods is still a mod copy.
    if "mods" in parts:
        return "mods"
    # Exact relative paths take precedence over names. When path mode is used,
    # other copies sharing the source basename are not the source pair.
    if exact_source_path:
        if normalized_path in exact_source_path:
            return "source_pair"
    elif basename in source_names:
        # Legacy basename mode is retained for existing callers. New full-root
        # scans should pass --source-bundle-path to avoid false source matches
        # from archived copies staged outside their original directory.
        return "source_pair"
    if VEHICLE_BUNDLE_NAME.fullmatch(basename):
        return "other_vehicle"
    # This includes explicit shared bundles such as VEHICLES/WAVES.BNDL,
    # SOUND/GLOBAL.BNDL, SOUND/METALCAR.BNDL, UI and other global domains.
    return "global_game_bundle"


def _graph_unresolved_targets(
    graph: dict[str, Any],
) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    if graph.get("profile") not in GRAPH_PROFILES:
        raise ValueError(
            f"unsupported ResourceGraph profile {graph.get('profile')!r}"
        )
    if graph.get("read_only") is not True or graph.get("write_performed") is not False:
        raise ValueError(
            "ResourceGraph must explicitly declare read_only=true and write_performed=false"
        )

    source_id = graph.get("source_vehicle_id")
    if isinstance(source_id, bool) or not isinstance(source_id, int) or source_id <= 0:
        raise ValueError("ResourceGraph source_vehicle_id must be a positive integer")

    targets: dict[int, dict[str, Any]] = {}
    counts_by_variant: dict[str, int] = {}
    owner_type_counts: dict[str, dict[str, int]] = {}
    variant_target_sets: dict[str, set[int]] = {}

    for variant_name in ("HI", "LO"):
        variant = graph.get("variants", {}).get(variant_name)
        if not isinstance(variant, dict):
            raise ValueError(f"ResourceGraph is missing {variant_name} variant")
        unresolved = variant.get("unresolved_imports")
        if not isinstance(unresolved, list):
            raise ValueError(
                f"ResourceGraph {variant_name}.unresolved_imports must be an array"
            )

        counts_by_variant[variant_name] = len(unresolved)
        owner_type_counts[variant_name] = {}
        variant_target_sets[variant_name] = set()

        for index, item in enumerate(unresolved):
            if not isinstance(item, dict):
                raise ValueError(
                    f"{variant_name}.unresolved_imports[{index}] must be an object"
                )
            rid = _resource_id(
                item.get("resource_id"),
                f"{variant_name}.unresolved_imports[{index}]",
            )
            owner_type = str(item.get("owner_type_id") or "<unknown>")
            owner_type_counts[variant_name][owner_type] = (
                owner_type_counts[variant_name].get(owner_type, 0) + 1
            )
            variant_target_sets[variant_name].add(rid)

            entry = targets.setdefault(rid, {
                "resource_id": f"0x{rid:016X}",
                "uses_by_variant": {"HI": [], "LO": []},
                "owner_type_ids_by_variant": {"HI": {}, "LO": {}},
            })
            use = {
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
            if use not in entry["uses_by_variant"][variant_name]:
                entry["uses_by_variant"][variant_name].append(use)
            per_variant_type_counts = entry["owner_type_ids_by_variant"][variant_name]
            per_variant_type_counts[owner_type] = per_variant_type_counts.get(owner_type, 0) + 1

    metadata = {
        "source_vehicle_id": source_id,
        "profile": graph["profile"],
        "unresolved_import_references_by_variant": counts_by_variant,
        "owner_type_id_reference_counts_by_variant": owner_type_counts,
        "unique_target_ids_by_variant": {
            variant: len(ids) for variant, ids in variant_target_sets.items()
        },
        "hi_only_target_ids": [
            f"0x{rid:016X}"
            for rid in sorted(variant_target_sets["HI"] - variant_target_sets["LO"])
        ],
        "lo_only_target_ids": [
            f"0x{rid:016X}"
            for rid in sorted(variant_target_sets["LO"] - variant_target_sets["HI"])
        ],
    }
    return targets, metadata



def _discovered_bundle_paths(import_catalog: dict[str, Any], summary: dict[str, Any]) -> set[str]:
    raw_paths = import_catalog.get("discovered_bundle_paths")
    if not isinstance(raw_paths, list):
        raise ValueError(
            "global import catalogue lacks discovered_bundle_paths; rescan with the updated "
            "inspect_bndl_import_graph.py before classifying ownership"
        )
    expected_count = summary.get("bundle_files_found")
    if not isinstance(expected_count, int) or len(raw_paths) != expected_count:
        raise ValueError(
            "global import catalogue discovered_bundle_paths is incomplete or inconsistent "
            "with bundle_files_found"
        )

    normalized: list[str] = []
    for index, value in enumerate(raw_paths):
        if not isinstance(value, str):
            raise ValueError(
                f"discovered_bundle_paths[{index}] must be a relative BNDL path string"
            )
        normalized.extend(_source_pair_paths([value]))
    if len(set(normalized)) != len(normalized):
        raise ValueError(
            "global import catalogue contains duplicate BNDL paths after case normalization"
        )
    return set(normalized)


def _classify_locations(
    target: dict[str, Any],
    target_matches: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    source_names: set[str],
    source_paths: set[str],
) -> dict[str, Any]:
    rid = target["resource_id"]
    locations: dict[tuple[str, str, int], dict[str, Any]] = {}

    # Resource-table locations are authoritative for existence classification.
    # Do not infer existence only from reverse import edges: a global resource
    # can exist without any other bundle importing it.
    for match in target_matches:
        bundle = str(match.get("bundle", ""))
        type_id = str(match.get("type_id", "<unknown>"))
        stream = int(match.get("stream", 0))
        category = _location_category(bundle, source_names, source_paths)
        key = (bundle, type_id, stream)
        locations[key] = {
            "bundle": bundle,
            "type_id": type_id,
            "stream": stream,
            "category": category,
        }

    values = list(locations.values())
    grouped: dict[str, list[dict[str, Any]]] = {
        "source_pair": [],
        "other_vehicle": [],
        "global_game_bundle": [],
        "mods": [],
    }
    for location in values:
        grouped[location["category"]].append(location)

    if grouped["source_pair"]:
        ownership = "source_pair_presence_conflict"
        explanation = (
            "The exact target is listed in the source HI/LO pair even though the "
            "ResourceGraph report marks the import unresolved; inspect report/root "
            "pair identity before using this result."
        )
    elif grouped["global_game_bundle"]:
        ownership = "game_shared_candidate"
        explanation = (
            "The exact full ResourceID occurs in at least one non-mod, non-vehicle-pair "
            "bundle in the scanned game root. This is strong global/shared evidence; "
            "confirm the bundle's role and runtime load lifetime before preserving it."
        )
    elif grouped["other_vehicle"]:
        ownership = "package_owned_candidate"
        explanation = (
            "The exact ResourceID occurs only in other vehicle-specific BNDLs in this "
            "scan. Treat it as a vehicle-scoped dependency candidate for the GT-R "
            "package, not as game_shared; duplicate use by other vehicles does not "
            "prove a global lifetime."
        )
    elif grouped["mods"]:
        ownership = "mods_only_dependency"
        explanation = (
            "The exact ResourceID occurs only in mod BNDLs in this scanned root. "
            "It is not a base-game shared dependency on this evidence."
        )
    else:
        ownership = "missing_from_scanned_bndl_catalog"
        explanation = (
            "No resource-table entry with this exact full ResourceID was found in the "
            "scanned root. This means absent from that BNDL catalogue, not necessarily "
            "absent from every non-BNDL resource domain."
        )

    edge_owner_bundles = sorted({
        str(edge.get("source_bundle", ""))
        for edge in edges
        if _resource_id(edge.get("target_resource_id"), "import edge target") == int(rid, 16)
    })
    edge_counts_by_source_type: dict[str, int] = {}
    for edge in edges:
        if _resource_id(edge.get("target_resource_id"), "import edge target") != int(rid, 16):
            continue
        source_type = str(edge.get("source_type_id", "<unknown>"))
        edge_counts_by_source_type[source_type] = edge_counts_by_source_type.get(source_type, 0) + 1

    return {
        **target,
        "ownership_classification": ownership,
        "classification_explanation": explanation,
        "incoming_import_edge_count": sum(
            1 for edge in edges
            if _resource_id(edge.get("target_resource_id"), "import edge target") == int(rid, 16)
        ),
        "incoming_edge_source_type_id_counts": dict(sorted(edge_counts_by_source_type.items())),
        "incoming_edge_source_bundles": edge_owner_bundles,
        "target_locations": sorted(
            values,
            key=lambda item: (item["category"], item["bundle"], item["type_id"], item["stream"]),
        ),
        "target_location_counts_by_category": {
            category: len(items) for category, items in grouped.items()
        },
        "target_type_ids": sorted({item["type_id"] for item in values}),
    }


def classify_resource_graph_unresolved_imports(
    graph: dict[str, Any],
    import_catalog: dict[str, Any],
    *,
    source_bundle_names: list[str] | None = None,
    source_bundle_paths: list[str] | None = None,
) -> dict[str, Any]:
    if import_catalog.get("profile") != IMPORT_PROFILE:
        raise ValueError(f"unsupported import catalogue profile {import_catalog.get('profile')!r}")
    if import_catalog.get("read_only") is not True or import_catalog.get("write_performed") is not False:
        raise ValueError("global import catalogue must explicitly declare read_only=true and write_performed=false")

    summary = import_catalog.get("summary", {})
    if summary.get("bundle_or_resource_errors", 0):
        raise ValueError("global BNDL scan contains bundle/resource scan errors")
    if summary.get("bundle_files_scanned") != summary.get("bundle_files_found"):
        raise ValueError("global BNDL scan did not scan every discovered bundle")
    if summary.get("bundle_files_skipped_non_pc", 0):
        raise ValueError("global BNDL scan skipped non-PC bundles; scan a PC-only BNDL root")

    targets, graph_metadata = _graph_unresolved_targets(graph)
    expected_ids = [f"0x{rid:016X}" for rid in sorted(targets)]
    filters = import_catalog.get("filters", {})
    reported_ids = filters.get("resource_graph_unresolved_import_target_resource_ids")
    if not isinstance(reported_ids, list):
        raise ValueError(
            "global import catalogue lacks the exact unresolved ResourceGraph target ID list"
        )
    parsed_reported_ids = sorted({
        f"0x{_resource_id(value, 'catalogue unresolved target'):016X}"
        for value in reported_ids
    })
    if parsed_reported_ids != expected_ids:
        raise ValueError(
            "global import catalogue did not include exact full-ID coverage for every "
            "ResourceGraph unresolved import target"
        )
    if filters.get("resource_graph_unresolved_import_target_ids") != len(expected_ids):
        raise ValueError("global import catalogue unresolved target count is inconsistent")

    edges = import_catalog.get("edges")
    if not isinstance(edges, list):
        raise ValueError("global import catalogue edges must be an array")

    # Require direct resource-table match coverage for all target IDs, including
    # targets with no reverse import edges anywhere in the scanned BNDL root.
    match_records = import_catalog.get("resource_graph_unresolved_import_target_matches")
    if not isinstance(match_records, list):
        raise ValueError(
            "global import catalogue lacks direct resource-table matches for unresolved targets"
        )
    match_map: dict[str, list[dict[str, Any]]] = {}
    for record in match_records:
        if not isinstance(record, dict):
            raise ValueError("unresolved target match record must be an object")
        rid = f"0x{_resource_id(record.get('resource_id'), 'catalogue target match'):016X}"
        matches = record.get("matches")
        if not isinstance(matches, list):
            raise ValueError(f"{rid}: direct target matches must be an array")
        if rid in match_map:
            raise ValueError(f"{rid}: duplicate direct target match record")
        match_map[rid] = matches
    if set(match_map) != set(expected_ids):
        missing = sorted(set(expected_ids) - set(match_map))
        extra = sorted(set(match_map) - set(expected_ids))
        raise ValueError(
            "global import catalogue direct target-match coverage is incomplete "
            f"(missing={missing[:8]}, extra={extra[:8]})"
        )

    if source_bundle_names and source_bundle_paths:
        raise ValueError(
            "choose either source_bundle_names or source_bundle_paths, not both"
        )
    discovered_paths = _discovered_bundle_paths(import_catalog, summary)
    source_paths = _source_pair_paths(source_bundle_paths)
    if source_paths:
        missing_paths = sorted(source_paths - discovered_paths)
        if missing_paths:
            raise ValueError(
                "explicit source bundle paths were not found in the scanned BNDL root: "
                f"{missing_paths}"
            )
        source_names: set[str] = set()
        source_pair_match_mode = "exact_relative_paths"
    else:
        source_names = _source_pair_basenames(
            graph_metadata["source_vehicle_id"], source_bundle_names
        )
        for source_name in sorted(source_names):
            candidates = sorted(
                path for path in discovered_paths
                if PurePosixPath(path).name.casefold() == source_name
            )
            if len(candidates) != 1:
                raise ValueError(
                    f"source BNDL basename {source_name!r} matches {len(candidates)} "
                    f"scanned paths: {candidates[:8]}; pass --source-bundle-path for "
                    "the exact HI and LO paths relative to --bndl-root"
                )
            if "mods" in PurePosixPath(candidates[0]).parts:
                raise ValueError(
                    f"source BNDL basename {source_name!r} resolves only under a mods path; "
                    "pass the exact native source paths with --source-bundle-path"
                )
        source_pair_match_mode = "unique_basename_compatibility"
    resources = [
        _classify_locations(
            target,
            match_map[target["resource_id"]],
            edges,
            source_names,
            source_paths,
        )
        for _, target in sorted(targets.items())
    ]

    counts: dict[str, int] = {}
    for item in resources:
        label = item["ownership_classification"]
        counts[label] = counts.get(label, 0) + 1

    return {
        "profile": "pc-retail-resource-graph-unresolved-import-classification-v1",
        "read_only": True,
        "write_performed": False,
        "source_vehicle_id": graph_metadata["source_vehicle_id"],
        "resource_graph_profile": graph_metadata["profile"],
        "global_import_profile": import_catalog["profile"],
        "source_bundle_basenames": sorted(source_names),
        "source_bundle_paths": sorted(source_paths),
        "source_pair_match_mode": source_pair_match_mode,
        "discovered_bundle_path_count": len(discovered_paths),
        "resource_graph_summary": graph_metadata,
        "global_scan_summary": summary,
        "summary": {
            "unique_unresolved_target_resource_ids": len(resources),
            "classification_counts": dict(sorted(counts.items())),
            "targets_with_global_game_bundle_locations": counts.get("game_shared_candidate", 0),
            "targets_with_other_vehicle_only_locations": counts.get("package_owned_candidate", 0),
            "targets_missing_from_scanned_bndl_catalog": counts.get("missing_from_scanned_bndl_catalog", 0),
        },
        "resources": resources,
        "interpretation_warning": (
            "This is a GT-R-only ResourceGraph import-target report. A target located in a "
            "non-vehicle global bundle is a game_shared candidate; a target found only in "
            "another vehicle's BNDL is a package_owned candidate for this conversion, not "
            "a universal rule for other vehicles. No target absent from this scanned BNDL "
            "root is automatically safe to synthesize or rewrite."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Classify exact external import targets from a typed HI/LO ResourceGraph report."
    )
    parser.add_argument("--resource-graph-report", required=True, type=Path)
    parser.add_argument("--global-import-report", required=True, type=Path)
    parser.add_argument(
        "--source-bundle-name",
        action="append",
        default=[],
        help=(
            "Legacy source HI/LO BNDL basename; accepted only when each basename "
            "occurs at exactly one path in the complete scan. Prefer --source-bundle-path."
        ),
    )
    parser.add_argument(
        "--source-bundle-path",
        action="append",
        default=[],
        help=(
            "Exact source HI/LO BNDL path relative to the scanned --bndl-root; "
            "repeat once for HI and LO. Preferred when duplicate basenames exist."
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("resource-graph-unresolved-import-classification-v1.json"),
    )
    args = parser.parse_args()

    try:
        graph = _load_json(args.resource_graph_report)
        imports = _load_json(args.global_import_report)
        result = classify_resource_graph_unresolved_imports(
            graph,
            imports,
            source_bundle_names=args.source_bundle_name or None,
            source_bundle_paths=args.source_bundle_path or None,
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
    print(f"Unresolved ResourceGraph import classification written: {args.output.resolve()}")
    print(
        f"targets={summary['unique_unresolved_target_resource_ids']} "
        f"classifications={summary['classification_counts']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
