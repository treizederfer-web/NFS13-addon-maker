"""Read-only recursive inspector for embedded Genesys UniqueId fields.

The resource-graph inspector reports the identity fields declared directly on
each TYPE_OBJECT resource schema. Some vehicles also store nested Genesys
structures inside a resource chunk. This diagnostic follows schema-typed
inline/pointer/array members inside each discovered vehicle object and reports
their UniqueId fields without modifying the BNDLs.

Unsupported storage forms and external imports are reported explicitly rather
than guessed. This is research output, not an automatic retarget approval.
"""
from __future__ import annotations

import argparse
import json
import struct
from collections import deque
from pathlib import Path
from typing import Any

from nfs13_addon_maker.bndl import Bundle, BundleError, Resource
from nfs13_addon_maker.genesys import (
    TYPE_OBJECT,
    UNIQUE_ID_TYPE,
    VALUE_TYPE_ARRAY,
    VALUE_TYPE_POINTER,
    TypeDatabase,
    TypeSchema,
    object_schema,
)
from nfs13_addon_maker.retarget import detect_source_vehicle_id

try:
    from .inspect_identity_graph import _find_roots
except ImportError:
    from inspect_identity_graph import _find_roots


MAX_OBJECTS = 20_000
MAX_STRUCT_INSTANCES = 50_000
MAX_ARRAY_ITEMS = 10_000
MAX_DEPTH = 64


def _read_uint(data: bytes, offset: int, width: int, endian: str, label: str) -> int:
    formats = {1: "B", 2: "H", 4: "I"}
    fmt = formats.get(width)
    if fmt is None:
        raise BundleError(f"{label}: unsupported integer width {width}")
    if offset < 0 or offset + width > len(data):
        raise BundleError(
            f"{label}: range [{offset:#x}, {offset + width:#x}) "
            f"is outside chunk 0 ({len(data):#x})"
        )
    return struct.unpack_from(endian + fmt, data, offset)[0]


def _schema_name(schema: TypeSchema) -> str:
    return schema.name or f"schema_{schema.schema_id:08X}"


def _build_bundle_reference_indexes(
    bundle: Bundle,
    type_db: TypeDatabase,
) -> tuple[dict[int, list[dict[str, Any]]], dict[int, list[dict[str, Any]]]]:
    """Index all local resource low32 IDs and root object GameChangerIDs.

    This is deliberately an inventory lookup, not an ownership decision.
    Resource-ID matches and GameChangerID matches are reported separately.
    """
    resource_ids: dict[int, list[dict[str, Any]]] = {}
    gamechanger_ids: dict[int, list[dict[str, Any]]] = {}

    for resource in bundle.resources:
        low = resource.resource_id & 0xFFFFFFFF
        schema_name = None
        if resource.type_id == TYPE_OBJECT:
            schema = object_schema(resource, type_db, bundle.endian)
            if schema is not None:
                schema_name = _schema_name(schema)

        entry = {
            "resource_id": f"0x{resource.resource_id:016X}",
            "resource_low32": f"0x{low:08X}",
            "type_id": f"0x{resource.type_id:X}",
            "stream": resource.stream,
            "schema": schema_name,
        }
        resource_ids.setdefault(low, []).append(entry)

        if resource.type_id != TYPE_OBJECT or schema_name is None:
            continue

        schema = object_schema(resource, type_db, bundle.endian)
        if schema is None:
            continue
        data = resource.chunks[0]
        for field in type_db.all_fields(schema):
            # 0x655D3F5F is the schema name hash for CgsCore.GameChangerID.
            if (
                field.type_id != UNIQUE_ID_TYPE
                or field.name_hash != 0x655D3F5F
                or field.storage_ops
                or field.size != 4
                or field.offset < 0
                or field.offset + 4 > schema.size
                or field.offset + 4 > len(data)
            ):
                continue
            value = _read_uint(
                data, field.offset, 4, bundle.endian,
                f"{schema_name}.GameChangerID",
            )
            if value == 0:
                continue
            gamechanger_ids.setdefault(value, []).append({
                **entry,
                "field_index": field.index,
                "field_hash": f"0x{field.name_hash:08X}",
                "field_offset": f"0x{field.offset:X}",
                "gamechanger_id": value,
            })

    return resource_ids, gamechanger_ids


def _resolve_count(
    type_db: TypeDatabase,
    parent_schema: TypeSchema,
    field,
    data: bytes,
    parent_base: int,
    endian: str,
    label: str,
) -> int:
    if field.count_pointer == 0:
        count = field.count
    else:
        count_field = type_db.resolve_array_count_field(parent_schema, field)
        if count_field.storage_ops:
            raise BundleError(
                f"{label}: count field uses unsupported storage {count_field.storage_path}"
            )
        if count_field.size not in (1, 2, 4):
            raise BundleError(
                f"{label}: count field width {count_field.size:#x} is unsupported"
            )
        count = _read_uint(
            data,
            parent_base + count_field.offset,
            count_field.size,
            endian,
            label + " array count",
        )
    if count < 0 or count > MAX_ARRAY_ITEMS:
        raise BundleError(f"{label}: implausible array count {count}")
    return count


def _read_unique_id_values(
    *,
    data: bytes,
    imports_by_offset: dict[int, int],
    parent_schema: TypeSchema,
    parent_base: int,
    field,
    type_db: TypeDatabase,
    endian: str,
    label: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Read scalar or schema-counted arrays of 32-bit UniqueId values.

    Only inline scalars, inline arrays, and pointer-to-inline-arrays are
    supported. Pointer-to-pointer and OFFSET forms remain fail-closed.
    """
    position = parent_base + field.offset
    ops = field.storage_ops
    external: list[dict[str, Any]] = []
    issues: list[str] = []

    if field.size != 4:
        return [], external, [
            f"{label}: UniqueId element size {field.size:#x} is not 4 bytes"
        ]

    if field.offset < 0 or field.offset + 4 > parent_schema.size:
        return [], external, [
            f"{label}: UniqueId storage slot [{field.offset:#x}, "
            f"{field.offset + 4:#x}) is outside parent schema "
            f"({parent_schema.size:#x})"
        ]

    if ops == ():
        try:
            value = _read_uint(data, position, 4, endian, label)
        except BundleError as exc:
            return [], external, [str(exc)]
        return [{
            "value": value,
            "absolute_offset": position,
            "array_index": None,
            "array_count": None,
            "storage_path": field.storage_path,
        }], external, issues

    if ops not in (
        (VALUE_TYPE_ARRAY,),
        (VALUE_TYPE_POINTER, VALUE_TYPE_ARRAY),
    ):
        return [], external, [
            f"{label}: unsupported UniqueId storage path {field.storage_path}"
        ]

    count = _resolve_count(
        type_db, parent_schema, field, data, parent_base, endian, label
    )
    if count == 0:
        return [], external, issues

    if ops == (VALUE_TYPE_POINTER, VALUE_TYPE_ARRAY):
        imported_id = imports_by_offset.get(position)
        if imported_id is not None:
            external.append({
                "offset": f"0x{position:X}",
                "resource_id": f"0x{imported_id:016X}",
                "storage_path": field.storage_path,
                "array_count": count,
            })
            return [], external, issues
        try:
            array_base = _read_uint(
                data, position, 4, endian, label + " array pointer"
            )
        except BundleError as exc:
            return [], external, [str(exc)]
        if array_base == 0:
            return [], external, [
                f"{label}: array count is {count}, but pointer is null"
            ]
    else:
        array_base = position
        if field.offset + count * 4 > parent_schema.size:
            return [], external, [
                f"{label}: inline UniqueId array "
                f"[{field.offset:#x}, {field.offset + count * 4:#x}) "
                f"extends beyond parent schema ({parent_schema.size:#x})"
            ]

    array_end = array_base + count * 4
    if array_base < 0 or array_end > len(data):
        return [], external, [
            f"{label}: UniqueId array [{array_base:#x}, {array_end:#x}) "
            f"extends beyond chunk 0 ({len(data):#x})"
        ]

    values: list[dict[str, Any]] = []
    for index in range(count):
        element_offset = array_base + index * 4
        try:
            value = _read_uint(
                data, element_offset, 4, endian, f"{label}[{index}]"
            )
        except BundleError as exc:
            issues.append(str(exc))
            continue
        values.append({
            "value": value,
            "absolute_offset": element_offset,
            "array_index": index,
            "array_count": count,
            "storage_path": field.storage_path,
        })
    return values, external, issues


def _nested_bases(
    *,
    data: bytes,
    imports_by_offset: dict[int, int],
    parent_schema: TypeSchema,
    parent_base: int,
    field,
    child_schema: TypeSchema,
    type_db: TypeDatabase,
    endian: str,
    label: str,
) -> tuple[list[tuple[int, int | None]], list[dict[str, Any]], list[str]]:
    """Resolve embedded child-struct bases, refusing external/unknown layouts."""
    position = parent_base + field.offset
    ops = field.storage_ops
    external: list[dict[str, Any]] = []
    issues: list[str] = []

    if child_schema.kind != 7 or child_schema.size <= 0:
        return [], external, [f"{label}: target schema is not a valid Genesys struct"]

    if ops == ():
        if field.size != child_schema.size:
            return [], external, [
                f"{label}: inline size {field.size:#x} != schema size {child_schema.size:#x}"
            ]
        if position < 0 or position + child_schema.size > len(data):
            return [], external, [f"{label}: inline child extends beyond chunk 0"]
        return [(position, None)], external, issues

    if ops == (VALUE_TYPE_POINTER,):
        imported_id = imports_by_offset.get(position)
        if imported_id is not None:
            external.append({
                "offset": f"0x{position:X}",
                "resource_id": f"0x{imported_id:016X}",
                "storage_path": field.storage_path,
            })
            return [], external, issues
        try:
            child_base = _read_uint(data, position, 4, endian, label + " pointer")
        except BundleError as exc:
            return [], external, [str(exc)]
        if child_base == 0:
            return [], external, issues
        if child_base + child_schema.size > len(data):
            return [], external, [
                f"{label}: child [{child_base:#x}, {child_base + child_schema.size:#x}) "
                "extends beyond chunk 0"
            ]
        return [(child_base, None)], external, issues

    if ops in (
        (VALUE_TYPE_ARRAY,),
        (VALUE_TYPE_POINTER, VALUE_TYPE_ARRAY),
        (VALUE_TYPE_POINTER, VALUE_TYPE_ARRAY, VALUE_TYPE_POINTER),
    ):
        count = _resolve_count(
            type_db, parent_schema, field, data, parent_base, endian, label
        )
        if count == 0:
            return [], external, issues

        pointer_backed = ops[0] == VALUE_TYPE_POINTER
        if pointer_backed:
            imported_id = imports_by_offset.get(position)
            if imported_id is not None:
                external.append({
                    "offset": f"0x{position:X}",
                    "resource_id": f"0x{imported_id:016X}",
                    "storage_path": field.storage_path,
                })
                return [], external, issues
            array_base = _read_uint(data, position, 4, endian, label + " array pointer")
            if array_base == 0:
                return [], external, issues
        else:
            array_base = position

        pointer_elements = ops[-1] == VALUE_TYPE_POINTER
        stride = 4 if pointer_elements else field.size
        if field.size != child_schema.size:
            return [], external, [
                f"{label}: declared array element size {field.size:#x} != schema size "
                f"{child_schema.size:#x}"
            ]
        array_end = array_base + count * stride
        if array_base < 0 or array_end > len(data):
            return [], external, [
                f"{label}: array [{array_base:#x}, {array_end:#x}) extends beyond chunk 0"
            ]

        bases: list[tuple[int, int | None]] = []
        for index in range(count):
            entry = array_base + index * stride
            if pointer_elements:
                imported_id = imports_by_offset.get(entry)
                if imported_id is not None:
                    external.append({
                        "offset": f"0x{entry:X}",
                        "resource_id": f"0x{imported_id:016X}",
                        "storage_path": field.storage_path,
                        "index": index,
                    })
                    continue
                child_base = _read_uint(
                    data, entry, 4, endian, f"{label}[{index}] pointer"
                )
            else:
                child_base = entry
            if child_base == 0:
                continue
            if child_base < 0 or child_base + child_schema.size > len(data):
                issues.append(
                    f"{label}[{index}]: child range [{child_base:#x}, "
                    f"{child_base + child_schema.size:#x}) extends beyond chunk 0"
                )
                continue
            bases.append((child_base, index))
        return bases, external, issues

    return [], external, [
        f"{label}: unsupported nested storage path {field.storage_path} "
        f"(flags={field.flags:#04x})"
    ]


def _walk_embedded_schema(
    *,
    resource: Resource,
    type_db: TypeDatabase,
    schema: TypeSchema,
    base: int,
    path: list[str],
    depth: int,
    data: bytes,
    imports_by_offset: dict[int, int],
    endian: str,
    visited: set[tuple[int, int]],
    unique_ids: list[dict[str, Any]],
    external_members: list[dict[str, Any]],
    unsupported_members: list[dict[str, Any]],
    counters: dict[str, int],
) -> None:
    if depth > MAX_DEPTH:
        unsupported_members.append({
            "path": " -> ".join(path),
            "reason": f"maximum nested schema depth {MAX_DEPTH} reached",
        })
        return

    key = (schema.resource_id, base)
    if key in visited:
        return
    visited.add(key)
    counters["struct_instances"] += 1
    if counters["struct_instances"] > MAX_STRUCT_INSTANCES:
        raise BundleError(
            f"resource {resource.resource_id:#018x}: nested schema traversal "
            f"exceeded {MAX_STRUCT_INSTANCES} instances"
        )

    for field in type_db.all_fields(schema):
        absolute = base + field.offset
        field_label = (
            f"{' -> '.join(path)}.field_{field.name_hash:08X}"
            f"[{field.index}]"
        )

        if field.type_id == UNIQUE_ID_TYPE:
            values, external, issues = _read_unique_id_values(
                data=data,
                imports_by_offset=imports_by_offset,
                parent_schema=schema,
                parent_base=base,
                field=field,
                type_db=type_db,
                endian=endian,
                label=field_label,
            )
            for item in external:
                external_members.append({
                    "owner_schema_path": path,
                    "field_path": field_label,
                    **item,
                })
            for issue in issues:
                unsupported_members.append({
                    "path": field_label,
                    "schema": _schema_name(schema),
                    "absolute_offset": f"0x{absolute:X}",
                    "reason": issue,
                })
            for item in values:
                value = item["value"]
                array_index = item["array_index"]
                unique_ids.append({
                    "schema_path": path,
                    "schema": _schema_name(schema),
                    "schema_id": f"0x{schema.schema_id:08X}",
                    "field_index": field.index,
                    "field_hash": f"0x{field.name_hash:08X}",
                    "schema_field_offset": f"0x{field.offset:X}",
                    "absolute_chunk_offset": f"0x{item['absolute_offset']:X}",
                    "storage_path": item["storage_path"],
                    "array_index": array_index,
                    "array_count": item["array_count"],
                    "value": value,
                    "resource_low32": resource.resource_id & 0xFFFFFFFF,
                    "is_resource_own_id": (
                        value == (resource.resource_id & 0xFFFFFFFF)
                        and depth == 0
                        and array_index is None
                    ),
                })
            continue

        child_schema = type_db.for_resource(field.type_id) if field.type_id else None
        if child_schema is None or child_schema.kind != 7:
            continue

        child_path_name = _schema_name(child_schema)
        child_bases, external, issues = _nested_bases(
            data=data,
            imports_by_offset=imports_by_offset,
            parent_schema=schema,
            parent_base=base,
            field=field,
            child_schema=child_schema,
            type_db=type_db,
            endian=endian,
            label=field_label + " -> " + child_path_name,
        )
        for item in external:
            external_members.append({
                "owner_schema_path": path,
                "field_path": field_label,
                "target_schema": child_path_name,
                **item,
            })
        for issue in issues:
            unsupported_members.append({
                "path": field_label,
                "target_schema": child_path_name,
                "reason": issue,
            })
        for child_base, array_index in child_bases:
            indexed_path = f"field_{field.name_hash:08X}:{child_path_name}"
            if array_index is not None:
                indexed_path += f"[{array_index}]"
            _walk_embedded_schema(
                resource=resource,
                type_db=type_db,
                schema=child_schema,
                base=child_base,
                path=[*path, indexed_path],
                depth=depth + 1,
                data=data,
                imports_by_offset=imports_by_offset,
                endian=endian,
                visited=visited,
                unique_ids=unique_ids,
                external_members=external_members,
                unsupported_members=unsupported_members,
                counters=counters,
            )


def _discover_objects(
    bundle: Bundle,
    type_db: TypeDatabase,
    source_id: int,
    variant: str,
) -> list[Resource]:
    component, physical = _find_roots(bundle, type_db, source_id, variant)
    resources_by_id: dict[int, list[Resource]] = {}
    for resource in bundle.resources:
        resources_by_id.setdefault(resource.resource_id, []).append(resource)

    queue = deque([component, physical])
    seen: set[tuple[int, int, int]] = set()
    objects: list[Resource] = []
    while queue:
        resource = queue.popleft()
        key = (resource.resource_id, resource.stream, id(resource))
        if key in seen:
            continue
        seen.add(key)
        if len(seen) > MAX_OBJECTS:
            raise BundleError(f"{variant}: object dependency graph exceeded {MAX_OBJECTS} nodes")
        if resource.type_id != TYPE_OBJECT:
            continue
        objects.append(resource)
        for imported in resource.imports(bundle.endian):
            for target in resources_by_id.get(imported.resource_id, []):
                if target.type_id == TYPE_OBJECT:
                    queue.append(target)
    return objects


def _inspect_variant(
    variant: str,
    bundle: Bundle,
    type_db: TypeDatabase,
    source_id: int,
) -> dict[str, Any]:
    objects = _discover_objects(bundle, type_db, source_id, variant)
    rows: list[dict[str, Any]] = []
    all_unique_ids: list[dict[str, Any]] = []
    total_nested_structs = 0
    total_unsupported = 0
    total_external = 0

    for resource in objects:
        schema = object_schema(resource, type_db, bundle.endian)
        if schema is None:
            rows.append({
                "resource_id": f"0x{resource.resource_id:016X}",
                "stream": resource.stream,
                "schema": None,
                "error": "object has no resolvable root schema",
            })
            continue
        data = resource.chunks[0]
        imports_by_offset = {
            imported.offset: imported.resource_id
            for imported in resource.imports(bundle.endian)
        }
        unique_ids: list[dict[str, Any]] = []
        external_members: list[dict[str, Any]] = []
        unsupported_members: list[dict[str, Any]] = []
        counters = {"struct_instances": 0}
        _walk_embedded_schema(
            resource=resource,
            type_db=type_db,
            schema=schema,
            base=0,
            path=[_schema_name(schema)],
            depth=0,
            data=data,
            imports_by_offset=imports_by_offset,
            endian=bundle.endian,
            visited=set(),
            unique_ids=unique_ids,
            external_members=external_members,
            unsupported_members=unsupported_members,
            counters=counters,
        )
        total_nested_structs += counters["struct_instances"]
        total_unsupported += len(unsupported_members)
        total_external += len(external_members)
        for item in unique_ids:
            item["resource_id"] = f"0x{resource.resource_id:016X}"
            item["resource_type_id"] = f"0x{resource.type_id:03X}"
            item["stream"] = resource.stream
            item["root_schema"] = _schema_name(schema)
            all_unique_ids.append(item)
        rows.append({
            "resource_id": f"0x{resource.resource_id:016X}",
            "resource_type_id": f"0x{resource.type_id:03X}",
            "stream": resource.stream,
            "chunk0_size": len(data),
            "root_schema": _schema_name(schema),
            "root_schema_id": f"0x{schema.schema_id:08X}",
            "nested_struct_instances": counters["struct_instances"],
            "unique_id_fields": unique_ids,
            "external_nested_members": external_members,
            "unsupported_nested_members": unsupported_members,
        })

    bundle_resource_lows, bundle_gamechanger_ids = _build_bundle_reference_indexes(
        bundle, type_db
    )

    graph_lows: dict[int, list[str]] = {}
    for resource in objects:
        schema = object_schema(resource, type_db, bundle.endian)
        if schema is None:
            continue
        low = resource.resource_id & 0xFFFFFFFF
        graph_lows.setdefault(low, []).append(f"0x{resource.resource_id:016X}")

    for item in all_unique_ids:
        value = item["value"]
        targets = graph_lows.get(value, [])
        item["matches_graph_resource_low32"] = targets
        item["matches_bundle_resource_low32"] = (
            bundle_resource_lows.get(value, []) if value else []
        )
        item["matches_bundle_object_gamechanger_id"] = (
            bundle_gamechanger_ids.get(value, []) if value else []
        )
        item["matches_own_resource_id"] = (
            value == item["resource_low32"]
        )

    return {
        "bundle_resource_count": len(bundle.resources),
        "object_count": len(objects),
        "objects": sorted(
            rows,
            key=lambda row: (int(row["resource_id"], 16), row["stream"]),
        ),
        "unique_id_fields": all_unique_ids,
        "summary": {
            "object_resources": len(objects),
            "nested_struct_instances": total_nested_structs,
            "unique_id_field_instances": len(all_unique_ids),
            "resource_own_id_matches": sum(
                1 for item in all_unique_ids if item["is_resource_own_id"]
            ),
            "embedded_unique_id_fields": sum(
                1 for item in all_unique_ids if len(item["schema_path"]) > 1
            ),
            "embedded_ids_matching_graph_resources": sum(
                1 for item in all_unique_ids
                if len(item["schema_path"]) > 1 and item["matches_graph_resource_low32"]
            ),
            "embedded_ids_not_matching_graph_resources": sum(
                1 for item in all_unique_ids
                if len(item["schema_path"]) > 1 and not item["matches_graph_resource_low32"]
            ),
            "unique_id_instances_matching_bundle_resource_ids": sum(
                1 for item in all_unique_ids
                if item["matches_bundle_resource_low32"]
            ),
            "unique_id_instances_matching_bundle_object_gamechanger_ids": sum(
                1 for item in all_unique_ids
                if item["matches_bundle_object_gamechanger_id"]
            ),
            "embedded_ids_matching_bundle_resource_ids": sum(
                1 for item in all_unique_ids
                if len(item["schema_path"]) > 1 and item["matches_bundle_resource_low32"]
            ),
            "embedded_ids_matching_bundle_object_gamechanger_ids": sum(
                1 for item in all_unique_ids
                if len(item["schema_path"]) > 1 and item["matches_bundle_object_gamechanger_id"]
            ),
            "array_elements_matching_bundle_resource_ids": sum(
                1 for item in all_unique_ids
                if item["array_index"] is not None and item["matches_bundle_resource_low32"]
            ),
            "array_elements_matching_bundle_object_gamechanger_ids": sum(
                1 for item in all_unique_ids
                if item["array_index"] is not None and item["matches_bundle_object_gamechanger_id"]
            ),
            "bundle_resource_low32_keys": len(bundle_resource_lows),
            "bundle_object_gamechanger_id_keys": len(bundle_gamechanger_ids),
            "unique_id_array_element_instances": sum(
                1 for item in all_unique_ids if item["array_index"] is not None
            ),
            "embedded_unique_id_array_element_instances": sum(
                1 for item in all_unique_ids
                if len(item["schema_path"]) > 1 and item["array_index"] is not None
            ),
            "unique_id_scalar_field_instances": sum(
                1 for item in all_unique_ids if item["array_index"] is None
            ),
            "external_nested_members": total_external,
            "unsupported_nested_members": total_unsupported,
            "objects_with_unsupported_nested_members": sum(
                1 for row in rows if row.get("unsupported_nested_members")
            ),
        },
    }


def _compare(hi: dict[str, Any], lo: dict[str, Any]) -> dict[str, Any]:
    hi_ids = {row["resource_id"] for row in hi["objects"]}
    lo_ids = {row["resource_id"] for row in lo["objects"]}

    def field_map(report: dict[str, Any]) -> dict[tuple, dict[str, Any]]:
        result = {}
        for item in report["unique_id_fields"]:
            key = (
                item["resource_id"],
                item["stream"],
                tuple(item["schema_path"]),
                item["field_index"],
                item["field_hash"],
                item.get("array_index"),
            )
            result[key] = {
                "value": item["value"],
                "absolute_chunk_offset": item["absolute_chunk_offset"],
                "storage_path": item.get("storage_path"),
                "array_count": item.get("array_count"),
            }
        return result

    hi_fields = field_map(hi)
    lo_fields = field_map(lo)
    keys = set(hi_fields) | set(lo_fields)
    differences = [
        {
            "resource_id": key[0],
            "stream": key[1],
            "schema_path": list(key[2]),
            "field_index": key[3],
            "field_hash": key[4],
            "array_index": key[5],
            "hi_value": hi_fields.get(key, {}).get("value"),
            "lo_value": lo_fields.get(key, {}).get("value"),
            "hi_offset": hi_fields.get(key, {}).get("absolute_chunk_offset"),
            "lo_offset": lo_fields.get(key, {}).get("absolute_chunk_offset"),
        }
        for key in sorted(keys)
        if hi_fields.get(key, {}).get("value") != lo_fields.get(key, {}).get("value")
    ]
    return {
        "same_object_resource_id_set": hi_ids == lo_ids,
        "hi_only_resource_ids": sorted(hi_ids - lo_ids),
        "lo_only_resource_ids": sorted(lo_ids - hi_ids),
        "same_nested_unique_id_field_layout_and_values": not differences,
        "nested_unique_id_differences": differences,
    }


def inspect_pair(
    hi: Bundle,
    lo: Bundle,
    source_id: int | None,
) -> dict[str, Any]:
    bundles = [hi, lo]
    if source_id is None:
        source_id = detect_source_vehicle_id(bundles)
    if not 0 < source_id <= 0xFFFFFFFF:
        raise BundleError("source vehicle ID must be a positive uint32")
    type_db = TypeDatabase(bundles)
    hi_report = _inspect_variant("HI", hi, type_db, source_id)
    lo_report = _inspect_variant("LO", lo, type_db, source_id)
    return {
        "profile": "pc-retail-nested-unique-id-inspection-v3",
        "source_vehicle_id": source_id,
        "read_only": True,
        "write_performed": False,
        "warning": (
            "This tool only reads schema-typed inline/pointer/array nested structs "
            "and 32-bit UniqueId scalar/array values. UniqueId arrays are read only "
            "when the schema count, pointer slot, and chunk bounds validate. Other "
            "storage paths and import-backed arrays are reported rather than guessed. "
            "Matching values are evidence, not automatic authorization to rewrite them. "
            "The report additionally compares every value against all resource low32 "
            "IDs and root GameChangerID fields in each supplied BNDL; this does not "
            "resolve references located only in other bundles."
        ),
        "variants": {"HI": hi_report, "LO": lo_report},
        "hi_lo_comparison": _compare(hi_report, lo_report),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read-only nested Genesys UniqueId inspector for PC vehicle HI/LO BNDLs"
    )
    parser.add_argument("--hi", required=True, help="Source PC HI BNDL")
    parser.add_argument("--lo", required=True, help="Source PC LO BNDL")
    parser.add_argument("--source-vehicle-id", type=lambda value: int(value, 0), default=None)
    parser.add_argument("--output", default="nested-identity-report.json")
    args = parser.parse_args()

    try:
        hi = Bundle.open(args.hi)
        lo = Bundle.open(args.lo)
        report = inspect_pair(hi, lo, args.source_vehicle_id)
        output = Path(args.output)
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Nested identity report written: {output.resolve()}")
        print(f"Source vehicle ID: {report['source_vehicle_id']}")
        for variant in ("HI", "LO"):
            summary = report["variants"][variant]["summary"]
            print(
                f"{variant}: objects={summary['object_resources']} "
                f"nested_structs={summary['nested_struct_instances']} "
                f"UniqueId_fields={summary['unique_id_field_instances']} "
                f"resource_own_IDs={summary['resource_own_id_matches']} "
                f"embedded_IDs={summary['embedded_unique_id_fields']} "
                f"bundleResourceMatches={summary['unique_id_instances_matching_bundle_resource_ids']} "
                f"bundleGameChangerMatches={summary['unique_id_instances_matching_bundle_object_gamechanger_ids']} "
                f"unsupported={summary['unsupported_nested_members']}"
            )
        comparison = report["hi_lo_comparison"]
        print(
            "HI/LO nested identity agreement: "
            f"object_ids={comparison['same_object_resource_id_set']} "
            f"fields={comparison['same_nested_unique_id_field_layout_and_values']}"
        )
        return 0
    except (OSError, BundleError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
