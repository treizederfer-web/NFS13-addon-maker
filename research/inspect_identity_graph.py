"""Read-only HI/LO identity import inspector for REPLACE -> ADDON research.

Run from an existing NFS13 Addon Maker checkout. This tool deliberately does
not call create_retarget_plan(), because that function currently enforces the
GT-R V4 +4..+8 physical-child pattern that this inspector is meant to examine.
It never mutates or writes either input BNDL.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from nfs13_addon_maker.bndl import Bundle, BundleError, Resource
from nfs13_addon_maker.genesys import (
    TYPE_OBJECT,
    TYPE_CONVEX_HULL,
    TYPE_GRAPHICS_SPEC,
    SCHEMA_VEHICLE_COMPONENT,
    SCHEMA_RACE_CAR_PHYSICAL_DEFINITION,
    TypeDatabase,
    object_schema,
    scalar_unique_id_fields,
)
from nfs13_addon_maker.retarget import detect_source_vehicle_id


def _gcid_fields(resource: Resource, type_db: TypeDatabase, endian: str) -> list[dict[str, Any]]:
    schema = object_schema(resource, type_db, endian)
    if schema is None:
        return []
    return [
        {
            "field_hash": f"0x{field.name_hash:08X}",
            "field_index": field.index,
            "offset": f"0x{field.offset:X}",
            "value": value,
        }
        for field, value in scalar_unique_id_fields(resource, schema, type_db, endian)
    ]


def _schema_info(resource: Resource, type_db: TypeDatabase, endian: str) -> dict[str, Any] | None:
    if resource.type_id != TYPE_OBJECT:
        return None
    schema = object_schema(resource, type_db, endian)
    if schema is None:
        return None
    return {
        "schema_id": f"0x{schema.schema_id:08X}",
        "schema_name": schema.name,
        "schema_size": f"0x{schema.size:X}",
    }


def _schema_fields(
    resource: Resource,
    type_db: TypeDatabase,
    endian: str,
) -> list[dict[str, Any]]:
    schema = object_schema(resource, type_db, endian)
    if schema is None:
        return []
    return [
        {
            "field_index": field.index,
            "field_hash": f"0x{field.name_hash:08X}",
            "type_id": f"0x{field.type_id:016X}",
            "offset": f"0x{field.offset:X}",
            "element_size": f"0x{field.size:X}",
            "flags": f"0x{field.flags:02X}",
            "storage_path": field.storage_path,
            "count": field.count,
            "count_property_pointer": f"0x{field.count_pointer:X}",
        }
        for field in type_db.all_fields(schema)
    ]


def _incoming_reference_index(
    bundles: dict[str, Bundle],
) -> dict[str, dict[int, list[dict[str, Any]]]]:
    result: dict[str, dict[int, list[dict[str, Any]]]] = {
        variant: {} for variant in bundles
    }
    for variant, bundle in bundles.items():
        for owner in bundle.resources:
            for imported in owner.imports(bundle.endian):
                result[variant].setdefault(imported.resource_id, []).append({
                    "owner_resource_id": f"0x{owner.resource_id:016X}",
                    "owner_type_id": f"0x{owner.type_id:03X}",
                    "owner_stream": owner.stream,
                    "import_offset": f"0x{imported.offset:X}",
                })
    return result


def _resource_info(
    resource: Resource,
    type_db: TypeDatabase,
    owner_variant: str,
    owner_bundle: Bundle,
) -> dict[str, Any]:
    return {
        "resource_id": f"0x{resource.resource_id:016X}",
        "type_id": f"0x{resource.type_id:03X}",
        "stream": resource.stream,
        "chunk0_size": len(resource.chunks[0]),
        "import_count": resource.import_count,
        "schema": _schema_info(resource, type_db, owner_bundle.endian),
        "schema_fields": _schema_fields(resource, type_db, owner_bundle.endian),
        "game_changer_ids": _gcid_fields(resource, type_db, owner_bundle.endian),
        "bundle_variant": owner_variant,
    }


def _resource_detail_info(
    resource: Resource,
    type_db: TypeDatabase,
    owner_variant: str,
    owner_bundle: Bundle,
    bundles: dict[str, Bundle],
    incoming_references: dict[str, dict[int, list[dict[str, Any]]]],
) -> dict[str, Any]:
    info = _resource_info(resource, type_db, owner_variant, owner_bundle)
    info["incoming_references"] = {
        variant: incoming_references[variant].get(resource.resource_id, [])
        for variant in bundles
    }
    if resource.type_id in (TYPE_OBJECT, TYPE_CONVEX_HULL, TYPE_GRAPHICS_SPEC):
        direct_imports: list[dict[str, Any]] = []
        for imported in resource.imports(owner_bundle.endian):
            targets: list[dict[str, Any]] = []
            for matched_variant, matched_bundle in bundles.items():
                for target in matched_bundle.by_id(imported.resource_id):
                    targets.append(_resource_info(
                        target, type_db, matched_variant, matched_bundle
                    ))
            direct_imports.append({
                "offset": f"0x{imported.offset:X}",
                "resource_id": f"0x{imported.resource_id:016X}",
                "matches_in_hi_lo": targets,
            })
        info["direct_imports"] = direct_imports
    return info


def _select_unique(
    candidates: list[Resource],
    label: str,
    variant: str,
) -> Resource:
    resource_ids = {item.resource_id for item in candidates}
    if not resource_ids:
        raise BundleError(f"{variant}: no {label} found")
    if len(resource_ids) != 1:
        raise BundleError(
            f"{variant}: ambiguous {label} resource IDs: "
            + ", ".join(f"0x{x:016X}" for x in sorted(resource_ids))
        )
    return min(candidates, key=lambda item: (item.stream != 0, item.stream))


def _find_roots(
    bundle: Bundle,
    type_db: TypeDatabase,
    source_id: int,
    variant: str,
) -> tuple[Resource, Resource]:
    components: list[Resource] = []
    physicals: list[Resource] = []
    for resource in bundle.resources:
        if resource.type_id != TYPE_OBJECT:
            continue
        schema = object_schema(resource, type_db, bundle.endian)
        if schema is None:
            continue
        gcids = [value for _, value in scalar_unique_id_fields(
            resource, schema, type_db, bundle.endian
        )]
        if source_id not in gcids:
            continue
        if schema.schema_id == SCHEMA_VEHICLE_COMPONENT:
            components.append(resource)
        elif schema.schema_id == SCHEMA_RACE_CAR_PHYSICAL_DEFINITION:
            physicals.append(resource)
    return (
        _select_unique(components, "VehicleComponent", variant),
        _select_unique(physicals, "RaceCarPhysicalDefinition", variant),
    )


def inspect_pair(hi: Bundle, lo: Bundle, source_id: int | None) -> dict[str, Any]:
    bundles = {"HI": hi, "LO": lo}
    bundle_list = [hi, lo]
    if source_id is None:
        source_id = detect_source_vehicle_id(bundle_list)
    if not 0 < source_id <= 0xFFFFFFFF:
        raise BundleError("source vehicle ID must be a positive uint32")

    type_db = TypeDatabase(bundle_list)
    incoming_references = _incoming_reference_index(bundles)
    result: dict[str, Any] = {
        "profile": "pc-retail-identity-import-inspection-v1",
        "source_vehicle_id": source_id,
        "write_performed": False,
        "write_ready": False,
        "warning": (
            "Read-only diagnostics only. Imported resources are evidence, not an "
            "automatic approval to retarget them."
        ),
        "variants": {},
        "hi_lo_import_comparison": [],
    }

    physical_imports_by_variant: dict[str, dict[int, dict[str, Any]]] = {}
    for variant, bundle in bundles.items():
        component, physical = _find_roots(bundle, type_db, source_id, variant)
        physical_imports = physical.imports(bundle.endian)
        imports_by_offset = {
            item.offset: item.resource_id for item in physical_imports
        }
        physical_imports_by_variant[variant] = imports_by_offset

        imports_report: list[dict[str, Any]] = []
        for index, imported in enumerate(physical_imports):
            matches: list[dict[str, Any]] = []
            for matched_variant, matched_bundle in bundles.items():
                resources = matched_bundle.by_id(imported.resource_id)
                for resource in resources:
                    matches.append(_resource_detail_info(
                        resource, type_db, matched_variant, matched_bundle,
                        bundles, incoming_references
                    ))
            imports_report.append({
                "import_index": index,
                "offset": f"0x{imported.offset:X}",
                "raw_offset": f"0x{imported.raw_offset:08X}",
                "resource_id": f"0x{imported.resource_id:016X}",
                "namespace": f"0x{imported.resource_id & 0xFFFFFFFF00000000:08X}",
                "low_id": f"0x{imported.resource_id & 0xFFFFFFFF:08X}",
                "source_delta": (imported.resource_id & 0xFFFFFFFF) - source_id,
                "matches_in_hi_lo": matches,
                "local_resource_count_hi": len(hi.by_id(imported.resource_id)),
                "local_resource_count_lo": len(lo.by_id(imported.resource_id)),
                "candidate_vehicle_child_type": any(
                    int(match["type_id"], 16) in (TYPE_OBJECT, TYPE_CONVEX_HULL)
                    for match in matches
                ),
            })

        expected_v4_ids = [
            0x0100000000000000 | (source_id + delta)
            for delta in range(4, 9)
        ]
        expected = []
        for resource_id in expected_v4_ids:
            expected.append({
                "resource_id": f"0x{resource_id:016X}",
                "imported_by_physical_root": resource_id in {
                    item.resource_id for item in physical_imports
                },
                "local_count_hi": len(hi.by_id(resource_id)),
                "local_count_lo": len(lo.by_id(resource_id)),
            })

        nearby_resources = []
        for candidate_bundle in bundle_list:
            for resource in candidate_bundle.resources:
                low_id = resource.resource_id & 0xFFFFFFFF
                delta = low_id - source_id
                namespace = resource.resource_id & 0xFFFFFFFF00000000
                if namespace == 0x0100000000000000 and 0 <= delta <= 0x100:
                    nearby_resources.append({
                        "bundle_variant": "HI" if candidate_bundle is hi else "LO",
                        "resource_id": f"0x{resource.resource_id:016X}",
                        "source_delta": delta,
                        "type_id": f"0x{resource.type_id:03X}",
                        "stream": resource.stream,
                    })

        component_imports: list[dict[str, Any]] = []
        for index, item in enumerate(component.imports(bundle.endian)):
            targets: list[dict[str, Any]] = []
            for matched_variant, matched_bundle in bundles.items():
                for resource in matched_bundle.by_id(item.resource_id):
                    targets.append(_resource_detail_info(
                        resource, type_db, matched_variant, matched_bundle,
                        bundles, incoming_references
                    ))
            component_imports.append({
                "index": index,
                "offset": f"0x{item.offset:X}",
                "resource_id": f"0x{item.resource_id:016X}",
                "matches_hi": len(hi.by_id(item.resource_id)),
                "matches_lo": len(lo.by_id(item.resource_id)),
                "matches_in_hi_lo": targets,
            })

        result["variants"][variant] = {
            "bundle_resource_count": len(bundle.resources),
            "vehicle_component": _resource_info(component, type_db, variant, bundle),
            "physical_definition": {
                **_resource_info(physical, type_db, variant, bundle),
                "import_table_offset": f"0x{physical.import_offset:X}",
                "imports": imports_report,
            },
            "vehicle_component_imports": component_imports,
            "expected_v4_children": expected,
            "nearby_namespace_0x01000000_resources": nearby_resources,
        }

    all_offsets = sorted(
        set(physical_imports_by_variant["HI"])
        | set(physical_imports_by_variant["LO"])
    )
    for offset in all_offsets:
        hi_id = physical_imports_by_variant["HI"].get(offset)
        lo_id = physical_imports_by_variant["LO"].get(offset)
        result["hi_lo_import_comparison"].append({
            "offset": f"0x{offset:X}",
            "hi_resource_id": f"0x{hi_id:016X}" if hi_id is not None else None,
            "lo_resource_id": f"0x{lo_id:016X}" if lo_id is not None else None,
            "same_id": hi_id == lo_id if hi_id is not None and lo_id is not None else None,
        })

    result["interpretation"] = (
        "Compare HI and LO physical-root imports by offset, resource type, schema, "
        "GameChangerID values and local resource presence. Do not infer ownership "
        "from numeric proximity alone."
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read-only HI/LO identity import diagnostic for NFS13 Addon Maker"
    )
    parser.add_argument("--hi", required=True, help="Source PC HI BNDL")
    parser.add_argument("--lo", required=True, help="Source PC LO BNDL")
    parser.add_argument("--source-vehicle-id", type=lambda x: int(x, 0), default=None)
    parser.add_argument("--output", default="identity-import-report.json")
    args = parser.parse_args()

    try:
        hi = Bundle.open(args.hi)
        lo = Bundle.open(args.lo)
        report = inspect_pair(hi, lo, args.source_vehicle_id)
        output = Path(args.output)
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Identity import report written: {output.resolve()}")
        print(f"Source vehicle ID: {report['source_vehicle_id']}")
        for variant in ("HI", "LO"):
            item = report["variants"][variant]
            imports = item["physical_definition"]["imports"]
            print(
                f"{variant}: physical={item['physical_definition']['resource_id']} "
                f"imports={len(imports)} "
                f"V4 +4..+8 imported="
                f"{sum(1 for child in item['expected_v4_children'] if child['imported_by_physical_root'])}/5"
            )
        return 0
    except (OSError, BundleError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
