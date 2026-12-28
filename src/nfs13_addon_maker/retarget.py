"""REPLACE -> ADDON retargeting profile based on the verified GT-R V4 conversion.

The profile only changes vehicle-owned identity resources and schema-declared
GameChangerID values. It intentionally does not rewrite Renderable/Model/Texture
content keys: those are separate resource namespaces and are not part of the proven
V4 identity mapping.
"""
from __future__ import annotations

from dataclasses import dataclass
import struct
from typing import Iterable

from .bndl import Bundle, BundleError, Resource
from .genesys import (
    TYPE_OBJECT,
    TYPE_GRAPHICS_SPEC,
    TYPE_CONVEX_HULL,
    SCHEMA_VEHICLE_COMPONENT,
    SCHEMA_RACE_CAR_PHYSICAL_DEFINITION,
    SCHEMA_HANDLING_BEHAVIOUR,
    TypeDatabase,
    object_schema,
    scalar_unique_id_fields,
    reachable_objects,
    update_unique_id_fields,
)


@dataclass
class BundleIdentity:
    bundle: Bundle
    variant: str
    vehicle_component: Resource
    physical_definition: Resource
    handling_resource: Resource
    graphics_spec: Resource
    physical_children: list[Resource]
    reachable_objects: list[Resource]


def _get_gcid(resource: Resource, type_db: TypeDatabase, endian: str = "<") -> int | None:
    schema = object_schema(resource, type_db, endian)
    if schema is None:
        return None
    for field, value in scalar_unique_id_fields(resource, schema, type_db, endian):
        if field.type_id == 0x00000000B92285F2:
            return value
    return None


def _resource_for_import(bundles: Iterable[Bundle], resource_id: int, expected_schema: int | None = None) -> Resource | None:
    matches: list[Resource] = []
    for bundle in bundles:
        for resource in bundle.by_id(resource_id):
            if resource.type_id == TYPE_OBJECT:
                matches.append(resource)
    if expected_schema is not None:
        db = TypeDatabase(bundles)
        matches = [r for r in matches if (object_schema(r, db, "<") and object_schema(r, db, "<").schema_id == expected_schema)]
    if not matches:
        return None
    matches.sort(key=lambda r: (r.stream != 0, r.stream))
    return matches[0]


def _identify_bundle(bundle: Bundle, type_db: TypeDatabase, bundles: list[Bundle], source_vehicle_id: int, variant: str) -> BundleIdentity:
    components: list[Resource] = []
    physicals: list[Resource] = []
    graphics: list[Resource] = []

    for resource in bundle.resources:
        if resource.type_id == TYPE_OBJECT:
            schema = object_schema(resource, type_db, bundle.endian)
            if schema is None:
                continue
            gcid = _get_gcid(resource, type_db, bundle.endian)
            if gcid == source_vehicle_id and schema.schema_id == SCHEMA_VEHICLE_COMPONENT:
                components.append(resource)
            elif gcid == source_vehicle_id and schema.schema_id == SCHEMA_RACE_CAR_PHYSICAL_DEFINITION:
                physicals.append(resource)
        elif resource.type_id == TYPE_GRAPHICS_SPEC and (resource.resource_id & 0xFFFFFFFF) == source_vehicle_id:
            graphics.append(resource)

    def one(items: list[Resource], label: str) -> Resource:
        # Multiple streams may carry the same resource ID. Prefer stream 0,
        # matching the game-facing bundle identity lookup used by the V4 tool.
        unique_ids = {r.resource_id for r in items}
        if not unique_ids:
            raise BundleError(f"{variant}: could not identify {label} for source vehicle {source_vehicle_id}")
        if len(unique_ids) > 1:
            choices = ", ".join(f"{rid:#018x}" for rid in sorted(unique_ids))
            raise BundleError(f"{variant}: ambiguous {label} resources ({choices}); refusing to guess")
        return min(items, key=lambda resource: resource.stream)

    component = one(components, "VehicleComponent")
    physical = one(physicals, "RaceCarPhysicalDefinition")
    graphics_spec = one(graphics, "VehicleGraphicsSpec")

    component_imports = component.imports_by_offset(bundle.endian)
    handling_ref = component_imports.get(0x44)
    handling = None
    if handling_ref is not None:
        handling = _resource_for_import(bundles, handling_ref.resource_id, SCHEMA_HANDLING_BEHAVIOUR)
    if handling is None:
        # The V4 runtime identifies this sibling by vehicle GCID + 23. Keep the
        # schema check as well; do not treat an arbitrary key as HandlingBehaviour.
        candidate_key = source_vehicle_id + 23
        for candidate_bundle in bundles:
            for resource in candidate_bundle.by_id((component.resource_id & 0xFFFFFFFF00000000) | candidate_key):
                schema = object_schema(resource, type_db, candidate_bundle.endian) if resource.type_id == TYPE_OBJECT else None
                if schema and schema.schema_id == SCHEMA_HANDLING_BEHAVIOUR:
                    handling = resource
                    break
            if handling:
                break
    if handling is None:
        raise BundleError(f"{variant}: VehicleComponent +0x44 did not resolve to a HandlingBehaviour resource")

    # The verified V4 profile retargeted exactly five child resources referenced
    # by RaceCarPhysicalDefinition: source vehicle ID +4..+8 in namespace
    # 0x01000000. Keep this explicit and fail closed if a REPLACE mod differs.
    if source_vehicle_id > 0xFFFFFFFF - 23:
        raise BundleError("source vehicle ID is too close to uint32 max for the validated +23 HandlingBehaviour key")
    expected_child_ids = {
        0x0100000000000000 | (source_vehicle_id + delta)
        for delta in range(4, 9)
    }
    imported_child_ids = {
        imp.resource_id for imp in physical.imports(bundle.endian)
        if imp.resource_id in expected_child_ids
    }
    missing_child_ids = sorted(expected_child_ids - imported_child_ids)
    if missing_child_ids:
        raise BundleError(
            f"{variant}: physical definition does not import all five validated child IDs; "
            f"missing={[f'{rid:#018x}' for rid in missing_child_ids]}. "
            "This input does not match the currently validated V4 profile."
        )

    physical_children: list[Resource] = []
    for child_id in sorted(expected_child_ids):
        matches = [
            resource
            for candidate_bundle in bundles
            for resource in candidate_bundle.by_id(child_id)
            if resource.type_id in (TYPE_OBJECT, TYPE_CONVEX_HULL)
        ]
        if not matches:
            raise BundleError(
                f"{variant}: physical child {child_id:#018x} is referenced but absent from HI/LO"
            )
        physical_children.append(min(matches, key=lambda resource: resource.stream))

    graph = reachable_objects([component, physical, handling], bundles)
    return BundleIdentity(
        bundle=bundle,
        variant=variant,
        vehicle_component=component,
        physical_definition=physical,
        handling_resource=handling,
        graphics_spec=graphics_spec,
        physical_children=physical_children,
        reachable_objects=graph,
    )


def detect_source_vehicle_id(bundles: Iterable[Bundle]) -> int:
    bundles = list(bundles)
    type_db = TypeDatabase(bundles)
    candidates: set[int] = set()
    for bundle in bundles:
        for resource in bundle.resources:
            if resource.type_id != TYPE_OBJECT:
                continue
            schema = object_schema(resource, type_db, bundle.endian)
            if schema and schema.schema_id == SCHEMA_VEHICLE_COMPONENT:
                gcid = _get_gcid(resource, type_db, bundle.endian)
                if gcid is not None:
                    candidates.add(gcid)
    if len(candidates) != 1:
        raise BundleError(
            "could not auto-detect a single source vehicle ID from VehicleComponent "
            f"GameChangerID fields; candidates={sorted(candidates)}. Supply --source-vehicle-id."
        )
    return next(iter(candidates))


def build_id_map(identities: list[BundleIdentity], source_vehicle_id: int, target_vehicle_id: int) -> dict[int, int]:
    if not (0 < source_vehicle_id <= 0xFFFFFFFF and 0 < target_vehicle_id <= 0xFFFFFFFF):
        raise BundleError("source and target vehicle IDs must be positive uint32 values")
    if source_vehicle_id == target_vehicle_id:
        raise BundleError("target vehicle ID is identical to source ID; no REPLACE -> ADDON conversion would occur")
    if target_vehicle_id > 0xFFFFFFFF - 0x100:
        raise BundleError("target vehicle ID must leave room for the validated +0x100 GameChangerID range")
    source_range = (source_vehicle_id, source_vehicle_id + 0x100)
    target_range = (target_vehicle_id, target_vehicle_id + 0x100)
    if max(source_range[0], target_range[0]) <= min(source_range[1], target_range[1]):
        raise BundleError("source and target vehicle identity windows overlap; choose a more distant ADDON ID")

    mapping: dict[int, int] = {}
    for identity in identities:
        candidates = [
            identity.vehicle_component,
            identity.physical_definition,
            identity.handling_resource,
            identity.graphics_spec,
            *identity.physical_children,
        ]
        for resource in candidates:
            old = resource.resource_id
            low = old & 0xFFFFFFFF
            delta = low - source_vehicle_id
            if delta < 0 or delta > 0x100:
                raise BundleError(f"resource {old:#018x} is outside the source vehicle identity window")
            new_low = target_vehicle_id + delta
            if new_low > 0xFFFFFFFF:
                raise BundleError(f"retargeted resource ID for {old:#018x} would overflow uint32")
            new = (old & 0xFFFFFFFF00000000) | new_low
            prior = mapping.get(old)
            if prior is not None and prior != new:
                raise BundleError(f"conflicting retarget mapping for {old:#018x}")
            mapping[old] = new

    # Ensure no destination IDs already exist in either input unless they are the
    # corresponding source IDs being moved. This prevents accidental resource aliasing.
    old_ids = set(mapping)
    destination_ids = set(mapping.values())
    for identity in identities:
        for resource in identity.bundle.resources:
            if resource.resource_id in destination_ids and resource.resource_id not in old_ids:
                raise BundleError(
                    f"target resource ID collision: {resource.resource_id:#018x} already exists in "
                    f"{identity.variant} input bundle"
                )
    return mapping


def _audit_gcid_resource_linkage(
    gcid_reports: dict[str, list[dict]],
    id_map: dict[int, int],
) -> dict:
    """Expose GCID updates whose owning ResourceID is not in the remap table.

    A GameChangerID can have semantics independent from the resource-table key,
    so these cases are diagnostic rather than automatic errors. They must be
    reviewed explicitly before a generic identity rewrite is authorized.
    """
    counts: dict[str, dict[str, int]] = {}
    own_updates_without_resource_retarget: list[dict] = []

    for variant, updates in gcid_reports.items():
        variant_counts = {
            "gcid_fields_updated": len(updates),
            "updates_on_resource_ids_in_retarget_map": 0,
            "updates_on_resource_ids_outside_retarget_map": 0,
            "own_gcid_updates_without_resource_id_retarget": 0,
            "non_own_gcid_updates_without_resource_id_retarget": 0,
        }
        for update in updates:
            resource_id = int(update["resource_id"], 16)
            old_value = int(update["old_value"])
            resource_id_mapped = resource_id in id_map
            old_value_matches_low32 = old_value == (resource_id & 0xFFFFFFFF)
            update["resource_id_in_retarget_map"] = resource_id_mapped
            update["old_value_matches_resource_low32"] = old_value_matches_low32

            if resource_id_mapped:
                variant_counts["updates_on_resource_ids_in_retarget_map"] += 1
            else:
                variant_counts["updates_on_resource_ids_outside_retarget_map"] += 1
                if old_value_matches_low32:
                    variant_counts["own_gcid_updates_without_resource_id_retarget"] += 1
                    own_updates_without_resource_retarget.append({
                        "variant": variant,
                        "resource_id": update["resource_id"],
                        "schema": update["schema"],
                        "schema_id": update["schema_id"],
                        "field_offset": update["field_offset"],
                        "old_value": old_value,
                        "new_value": int(update["new_value"]),
                        "vehicle_delta": int(update["vehicle_delta"]),
                    })
                else:
                    variant_counts["non_own_gcid_updates_without_resource_id_retarget"] += 1
        counts[variant] = variant_counts

    return {
        "counts_by_variant": counts,
        "own_gcid_updates_without_resource_id_retarget": own_updates_without_resource_retarget,
        "review_required_before_generic_retarget": bool(own_updates_without_resource_retarget),
        "interpretation_warning": (
            "A GameChangerID may be a semantic vehicle identity while the full ResourceID "
            "remains a stable content key. These records are not automatically errors and "
            "the current V4 profile deliberately does not change write behavior. A generic "
            "retargeter must classify each field/resource relationship explicitly rather "
            "than assuming every UniqueId must follow the ResourceID map."
        ),
    }


def create_retarget_plan(
    hi: Bundle,
    lo: Bundle,
    target_vehicle_id: int,
    *,
    source_vehicle_id: int | None = None,
    max_gamechanger_delta: int = 0x100,
) -> tuple[dict, dict[int, int], dict[str, BundleIdentity]]:
    bundles = [hi, lo]
    if any(b.platform != 1 for b in bundles):
        raise BundleError("only retail PC BND2 bundles are supported")
    if not hi.compressed or not lo.compressed:
        raise BundleError("this profile currently expects compressed retail PC vehicle bundles")

    if source_vehicle_id is None:
        source_vehicle_id = detect_source_vehicle_id(bundles)
    type_db = TypeDatabase(bundles)
    hi_identity = _identify_bundle(hi, type_db, bundles, source_vehicle_id, "HI")
    lo_identity = _identify_bundle(lo, type_db, bundles, source_vehicle_id, "LO")
    identities = {"HI": hi_identity, "LO": lo_identity}

    id_map = build_id_map([hi_identity, lo_identity], source_vehicle_id, target_vehicle_id)

    # Walk both variants together. Some identity dependencies cross HI/LO (the
    # HandlingBehaviour resource is a known example), so assign each concrete
    # resource object to its actual owning bundle before editing/reporting it.
    gcid_reports: dict[str, list[dict]] = {"HI": [], "LO": []}
    gcid_preserved: dict[str, int] = {"HI": 0, "LO": 0}
    owner_by_object: dict[int, tuple[str, Bundle]] = {}
    for variant, bundle in (("HI", hi), ("LO", lo)):
        for resource in bundle.resources:
            owner_by_object[id(resource)] = (variant, bundle)
    all_roots = [
        identity.vehicle_component for identity in identities.values()
    ] + [
        identity.physical_definition for identity in identities.values()
    ] + [
        identity.handling_resource for identity in identities.values()
    ]
    all_reachable = reachable_objects(all_roots, bundles)
    seen_resources: set[int] = set()
    for resource in all_reachable:
        if id(resource) in seen_resources:
            continue
        seen_resources.add(id(resource))
        owner = owner_by_object.get(id(resource))
        if owner is None:
            continue
        variant, owner_bundle = owner
        schema = object_schema(resource, type_db, owner_bundle.endian)
        if schema is None:
            continue
        fields = scalar_unique_id_fields(resource, schema, type_db, owner_bundle.endian)
        gcid_preserved[variant] += sum(
            1 for field_schema, value in fields
            if not (source_vehicle_id <= value <= source_vehicle_id + max_gamechanger_delta)
        )
        gcid_reports[variant].extend(update_unique_id_fields(
            resource,
            schema,
            type_db,
            source_vehicle_id,
            target_vehicle_id,
            max_delta=max_gamechanger_delta,
            endian=owner_bundle.endian,
        ))

    gcid_resource_linkage_audit = _audit_gcid_resource_linkage(gcid_reports, id_map)

    id_report: list[dict] = []
    for old, new in sorted(id_map.items()):
        # Find type evidence in either bundle. A resource can be duplicated across streams.
        entries = [r for b in bundles for r in b.by_id(old)]
        type_ids = sorted({r.type_id for r in entries})
        id_report.append({
            "old": f"0x{old:016X}",
            "new": f"0x{new:016X}",
            "type_ids": [f"0x{x:03X}" for x in type_ids],
            "source_delta": (old & 0xFFFFFFFF) - source_vehicle_id,
            "entry_counts_by_bundle": {
                "HI": len(hi.by_id(old)),
                "LO": len(lo.by_id(old)),
            },
        })

    graph_counts = {
        variant: {
            "reachable_genesys_objects": len(identity.reachable_objects),
            "gcid_fields_updated": len(gcid_reports[variant]),
            "gcid_fields_preserved": gcid_preserved[variant],
        }
        for variant, identity in identities.items()
    }

    report = {
        "profile": "pc-retail-replace-to-addon-v1",
        "source_vehicle_id": source_vehicle_id,
        "target_vehicle_id": target_vehicle_id,
        "bundles": {
            "HI": {"resource_count": len(hi.resources), "size_bytes": len(hi.original_bytes or b"")},
            "LO": {"resource_count": len(lo.resources), "size_bytes": len(lo.original_bytes or b"")},
        },
        "resource_ids_to_retarget": id_report,
        "resource_id_count": len(id_map),
        "gamechanger_fields": gcid_reports,
        "gamechanger_summary": graph_counts,
        "gcid_resource_linkage_audit": gcid_resource_linkage_audit,
        "identity_roots": {
            variant: {
                "vehicle_component": f"0x{identity.vehicle_component.resource_id:016X}",
                "physical_definition": f"0x{identity.physical_definition.resource_id:016X}",
                "handling_behaviour": f"0x{identity.handling_resource.resource_id:016X}",
                "vehicle_graphics_spec": f"0x{identity.graphics_spec.resource_id:016X}",
                "physical_child_resources": [f"0x{x.resource_id:016X}" for x in identity.physical_children],
            }
            for variant, identity in identities.items()
        },
        "preservation_policy": {
            "mesh_model_material_texture_ids": "preserved; not part of the verified V4 identity map",
            "bundle_resource_count": "unchanged",
            "resource_types_and_streams": "preserved",
            "unrecognized_resources": "preserved verbatim",
        },
        "written": False,
    }
    return report, id_map, identities



def verify_retargeted_bundle(
    bundle: Bundle,
    variant: str,
    report: dict,
    id_map: dict[int, int],
) -> dict[str, int]:
    """Verify identity row counts, imports, and every changed GameChangerID on read-back."""
    checked_resource_ids = 0
    for entry in report.get("resource_ids_to_retarget", []):
        old_id = int(entry["old"], 16)
        new_id = int(entry["new"], 16)
        expected = int(entry.get("entry_counts_by_bundle", {}).get(variant, 0))
        actual = len(bundle.by_id(new_id))
        remaining_old = len(bundle.by_id(old_id))
        if actual != expected or remaining_old != 0:
            raise BundleError(
                f"{variant}: identity resource verification failed for {old_id:#018x} -> {new_id:#018x}; "
                f"expected new entries={expected}, found={actual}, old entries remaining={remaining_old}"
            )
        checked_resource_ids += 1

    stale_imports = 0
    for resource in bundle.resources:
        for imported in resource.imports(bundle.endian):
            if imported.resource_id in id_map:
                stale_imports += 1
    if stale_imports:
        raise BundleError(f"{variant}: {stale_imports} old identity import reference(s) remain after retargeting")

    checked_gamechanger_fields = 0
    for update in report.get("gamechanger_fields", {}).get(variant, []):
        old_resource_id = int(update["resource_id"], 16)
        output_resource_id = id_map.get(old_resource_id, old_resource_id)
        stream = int(update.get("stream", 0))
        field_offset = int(update["field_offset"], 16)
        expected_value = int(update["new_value"])
        matches = [
            resource for resource in bundle.by_id(output_resource_id)
            if resource.type_id == TYPE_OBJECT and resource.stream == stream
        ]
        if not matches:
            raise BundleError(
                f"{variant}: updated GameChangerID object {output_resource_id:#018x} stream {stream} is missing"
            )
        verified = False
        for resource in matches:
            data = resource.chunks[0]
            if 0 <= field_offset <= len(data) - 4:
                actual_value = struct.unpack_from(bundle.endian + "I", data, field_offset)[0]
                if actual_value == expected_value:
                    verified = True
                    break
        if not verified:
            raise BundleError(
                f"{variant}: GameChangerID read-back mismatch at resource {output_resource_id:#018x} "
                f"offset {field_offset:#x}; expected {expected_value}"
            )
        checked_gamechanger_fields += 1

    return {
        "identity_resource_ids_checked": checked_resource_ids,
        "old_import_references_remaining": stale_imports,
        "gamechanger_fields_checked": checked_gamechanger_fields,
    }


def apply_retarget_plan(
    hi: Bundle,
    lo: Bundle,
    id_map: dict[int, int],
    identities: dict[str, BundleIdentity],
) -> dict[str, dict[str, int]]:
    results: dict[str, dict[str, int]] = {}
    for variant, bundle in (("HI", hi), ("LO", lo)):
        changed_entries, imports_rewritten = bundle.remap_resource_ids(id_map)
        results[variant] = {
            "resource_entries_rewritten": changed_entries,
            "import_entries_rewritten": imports_rewritten,
        }
    return results
