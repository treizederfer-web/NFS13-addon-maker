"""Small schema reader for the PC GenesysType / GenesysObject data used by cars.

Only the scalar CgsCore.UniqueId field is interpreted for identity retargeting.
Unknown field kinds are preserved as opaque bytes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import struct
from typing import Iterable

from .bndl import Bundle, BundleError, Resource

TYPE_GENESYS = 0x14
TYPE_OBJECT = 0x15
TYPE_CONVEX_HULL = 0x303
TYPE_GRAPHICS_SPEC = 0x106
UNIQUE_ID_TYPE = 0x00000000B92285F2

# Stable retail-PC schema IDs seen in the verified GT-R V4 retarget report.
SCHEMA_VEHICLE_COMPONENT = 0x2AA1
SCHEMA_RACE_CAR_PHYSICAL_DEFINITION = 0x279D
SCHEMA_HANDLING_BEHAVIOUR = 0x2834

VALUE_TYPE_VALUE = 0
VALUE_TYPE_POINTER = 1
VALUE_TYPE_ARRAY = 2
VALUE_TYPE_OFFSET = 3



@dataclass(slots=True)
class FieldSchema:
    type_id: int
    type_hash: int
    count_pointer: int
    name_hash: int
    size: int  # Genesys mu_type_size: size of each element, not pointer-slot storage width
    offset: int
    count: int
    alignment: int
    flags: int
    index: int
    owner_resource_id: int = 0
    table_entry_offset: int = 0

    @property
    def value_type_slots(self) -> tuple[int, int, int, int]:
        """Return the four ordered 2-bit Genesys value-type slots."""
        return tuple((self.flags >> shift) & 0x03 for shift in (0, 2, 4, 6))

    @property
    def storage_ops(self) -> tuple[int, ...]:
        """Return active storage operators, stopping at the first VALUE slot."""
        slots = self.value_type_slots
        terminator = slots.index(VALUE_TYPE_VALUE) if VALUE_TYPE_VALUE in slots else len(slots)
        return slots[:terminator]

    @property
    def storage_path(self) -> str:
        labels = {
            VALUE_TYPE_POINTER: "pointer",
            VALUE_TYPE_ARRAY: "array",
            VALUE_TYPE_OFFSET: "offset",
        }
        return "inline" if not self.storage_ops else " -> ".join(
            labels.get(op, f"unknown({op})") for op in self.storage_ops
        )

    @property
    def starts_with_pointer(self) -> bool:
        return bool(self.storage_ops) and self.storage_ops[0] == VALUE_TYPE_POINTER

    @property
    def is_inline(self) -> bool:
        return not self.storage_ops


@dataclass(slots=True)
class TypeSchema:
    resource_id: int
    schema_id: int
    name: str
    kind: int
    size: int
    alignment_log2: int
    base_type_id: int
    fields: list[FieldSchema] = field(default_factory=list)
    field_table_offset: int = 0


class TypeDatabase:
    def __init__(self, bundles: Iterable[Bundle]):
        self.schemas: dict[int, TypeSchema] = {}
        self.schemas_by_schema_id: dict[int, TypeSchema] = {}
        for bundle in bundles:
            for resource in bundle.resources:
                if resource.type_id != TYPE_GENESYS:
                    continue
                schema = self._parse_schema(resource, bundle.endian)
                if schema is None:
                    continue
                # The same type can be duplicated across the four bundle streams.
                self.schemas.setdefault(schema.resource_id, schema)
                self.schemas_by_schema_id.setdefault(schema.schema_id, schema)

    @staticmethod
    def _parse_schema(resource: Resource, endian: str) -> TypeSchema | None:
        data = resource.chunks[0]
        if len(data) < 0x24:
            return None
        kind = data[1]
        field_count = struct.unpack_from(endian + "H", data, 2)[0]
        fields_offset = struct.unpack_from(endian + "I", data, 0x0C)[0]
        schema_id = struct.unpack_from(endian + "I", data, 0x14)[0]
        size = struct.unpack_from(endian + "I", data, 0x18)[0]
        alignment_log2 = data[0x1F] if len(data) > 0x1F else 0
        imports = resource.imports_by_offset(endian)
        base_type_id = imports.get(4).resource_id if 4 in imports else 0

        name = ""
        name_pointer_pointer = struct.unpack_from(endian + "I", data, 0x20)[0]
        if 0 <= name_pointer_pointer <= len(data) - 4:
            name_pointer = struct.unpack_from(endian + "I", data, name_pointer_pointer)[0]
            if 0 <= name_pointer < len(data):
                raw_name = data[name_pointer:].split(b"\0", 1)[0]
                try:
                    name = raw_name.decode("utf-8", errors="replace")
                except Exception:
                    name = ""

        fields: list[FieldSchema] = []
        if kind == 7 and field_count:
            if fields_offset > len(data) or fields_offset + field_count * 0x1C > len(data):
                raise BundleError(
                    f"GenesysType {resource.resource_id:#018x}: field table is outside chunk 0"
                )
            for index in range(field_count):
                offset = fields_offset + index * 0x1C
                type_ref = imports.get(offset)
                type_id = type_ref.resource_id if type_ref else 0
                type_hash, count_pointer, name_hash, field_size, field_offset = struct.unpack_from(
                    endian + "5I", data, offset + 4
                )
                count = struct.unpack_from(endian + "H", data, offset + 0x18)[0]
                alignment = data[offset + 0x1A]
                flags = data[offset + 0x1B]
                fields.append(FieldSchema(
                    type_id=type_id,
                    type_hash=type_hash,
                    count_pointer=count_pointer,
                    name_hash=name_hash,
                    size=field_size,
                    offset=field_offset,
                    count=count,
                    alignment=alignment,
                    flags=flags,
                    index=index,
                    owner_resource_id=resource.resource_id,
                    table_entry_offset=offset,
                ))
        return TypeSchema(
            resource_id=resource.resource_id,
            schema_id=schema_id,
            name=name,
            kind=kind,
            size=size,
            alignment_log2=alignment_log2,
            base_type_id=base_type_id,
            fields=fields,
            field_table_offset=fields_offset,
        )

    def for_resource(self, resource_id: int) -> TypeSchema | None:
        return self.schemas.get(resource_id)

    def by_schema_id(self, schema_id: int) -> TypeSchema | None:
        return self.schemas_by_schema_id.get(schema_id)

    def resolve_array_count_field(self, schema: TypeSchema, array_field: FieldSchema) -> FieldSchema:
        """Resolve the Genesys array-count property pointer to its actual field.

        mpArrayCountPropertyPtr points at a property record in the owning
        GenesysType field table. Resolve it by table entry address, not by
        guessing an adjacent field or by matching a display name.
        """
        owner = self.for_resource(array_field.owner_resource_id) if array_field.owner_resource_id else schema
        if owner is None:
            raise BundleError(
                f"array field {array_field.name_hash:#010x}: owning GenesysType "
                f"{array_field.owner_resource_id:#018x} is missing"
            )
        pointer = array_field.count_pointer
        if pointer == 0:
            raise BundleError(
                f"array field {array_field.name_hash:#010x}: Genesys count-property pointer is null"
            )
        delta = pointer - owner.field_table_offset
        if delta < 0 or delta % 0x1C:
            raise BundleError(
                f"array field {array_field.name_hash:#010x}: count-property pointer "
                f"{pointer:#x} does not identify a 0x1C-byte field-table entry "
                f"(table starts {owner.field_table_offset:#x})"
            )
        index = delta // 0x1C
        if index >= len(owner.fields):
            raise BundleError(
                f"array field {array_field.name_hash:#010x}: count-property index "
                f"{index} is outside owning schema field count {len(owner.fields)}"
            )
        linked = owner.fields[index]
        if linked.table_entry_offset != pointer:
            raise BundleError(
                f"array field {array_field.name_hash:#010x}: count-property pointer "
                f"resolved inconsistently (expected {pointer:#x}, found {linked.table_entry_offset:#x})"
            )
        return linked

    def all_fields(self, schema: TypeSchema) -> list[FieldSchema]:
        """Return inherited fields with derived declarations shadowing base members.

        Genesys schemas can repeat a base member in a derived schema (for example,
        Point2DWithTangents declares XY and XYCount even though it derives from
        Point2D). Concatenating the inheritance chain therefore produces two
        entries for the same member hash and makes schema lookups ambiguous.
        Keep the base ordering, but let the most-derived declaration replace an
        inherited declaration with the same member hash. Duplicate declarations
        within one schema are retained so callers can still reject malformed or
        ambiguous type data instead of silently hiding it.
        """
        result: list[FieldSchema] = []
        owners: list[int] = []
        visited: set[int] = set()
        current: TypeSchema | None = schema
        chain: list[TypeSchema] = []
        while current is not None and current.resource_id not in visited:
            visited.add(current.resource_id)
            chain.append(current)
            current = self.for_resource(current.base_type_id) if current.base_type_id else None

        for item in reversed(chain):
            seen_in_item: set[int] = set()
            for field_schema in item.fields:
                member_hash = field_schema.name_hash
                if member_hash in seen_in_item:
                    # Preserve duplicate declarations in the same schema; the
                    # consuming lookup should report them as an ambiguity.
                    result.append(field_schema)
                    owners.append(item.resource_id)
                    continue
                seen_in_item.add(member_hash)

                inherited_index = next(
                    (index for index, owner in enumerate(owners)
                     if result[index].name_hash == member_hash and owner != item.resource_id),
                    None,
                )
                if inherited_index is not None:
                    result[inherited_index] = field_schema
                    owners[inherited_index] = item.resource_id
                else:
                    result.append(field_schema)
                    owners.append(item.resource_id)
        return result


def object_schema(resource: Resource, type_db: TypeDatabase, endian: str = "<") -> TypeSchema | None:
    if resource.type_id != TYPE_OBJECT:
        return None
    imports = resource.imports(endian)
    type_ref = next((imp for imp in imports if imp.offset == 0), None)
    if type_ref is None:
        return None
    return type_db.for_resource(type_ref.resource_id)


def scalar_unique_id_fields(resource: Resource, schema: TypeSchema, type_db: TypeDatabase, endian: str = "<") -> list[tuple[FieldSchema, int]]:
    """Return inline scalar UniqueId fields (field schema, current value)."""
    data = resource.chunks[0]
    result: list[tuple[FieldSchema, int]] = []
    for item in type_db.all_fields(schema):
        if item.type_id != UNIQUE_ID_TYPE or item.size != 4 or item.flags != 0:
            continue
        if item.offset < 0 or item.offset + 4 > len(data):
            continue
        value = struct.unpack_from(endian + "I", data, item.offset)[0]
        result.append((item, value))
    return result


def update_unique_id_fields(
    resource: Resource,
    schema: TypeSchema,
    type_db: TypeDatabase,
    source_vehicle_id: int,
    target_vehicle_id: int,
    *,
    max_delta: int = 0x100,
    endian: str = "<",
) -> list[dict]:
    """Update only schema-declared UniqueId scalars in the vehicle ID window."""
    data = bytearray(resource.chunks[0])
    updates: list[dict] = []
    for item in type_db.all_fields(schema):
        if item.type_id != UNIQUE_ID_TYPE or item.size != 4 or item.flags != 0:
            continue
        if item.offset < 0 or item.offset + 4 > len(data):
            continue
        old_value = struct.unpack_from(endian + "I", data, item.offset)[0]
        delta = old_value - source_vehicle_id
        if 0 <= delta <= max_delta:
            new_value = target_vehicle_id + delta
            if new_value > 0xFFFFFFFF:
                raise BundleError("target vehicle ID plus a GameChangerID delta exceeds uint32")
            if new_value != old_value:
                struct.pack_into(endian + "I", data, item.offset, new_value)
                updates.append({
                    "schema": schema.name or f"schema_{schema.schema_id:08X}",
                    "schema_id": f"0x{schema.schema_id:08X}",
                    "resource_id": f"0x{resource.resource_id:016X}",
                    "stream": resource.stream,
                    "field_offset": f"0x{item.offset:X}",
                    "field_index": item.index,
                    "old_value": old_value,
                    "new_value": new_value,
                    "vehicle_delta": delta,
                })
    if updates:
        resource.set_chunk(0, bytes(data))
    return updates


def reachable_objects(
    root_resources: Iterable[Resource],
    bundles: Iterable[Bundle],
    *,
    max_objects: int = 20_000,
) -> list[Resource]:
    """Walk import edges from vehicle roots, following only GenesysObject resources."""
    resources_by_id: dict[int, list[Resource]] = {}
    for bundle in bundles:
        for resource in bundle.resources:
            resources_by_id.setdefault(resource.resource_id, []).append(resource)

    queue = list(root_resources)
    seen: set[tuple[int, int, int]] = set()
    result: list[Resource] = []
    while queue:
        current = queue.pop(0)
        identity = (current.resource_id, current.stream, id(current))
        if identity in seen:
            continue
        seen.add(identity)
        if len(seen) > max_objects:
            raise BundleError("Genesys object dependency graph exceeded safety limit")
        if current.type_id != TYPE_OBJECT:
            continue
        result.append(current)
        for imp in current.imports("<"):
            for candidate in resources_by_id.get(imp.resource_id, []):
                if candidate.type_id == TYPE_OBJECT:
                    candidate_identity = (candidate.resource_id, candidate.stream, id(candidate))
                    if candidate_identity not in seen:
                        queue.append(candidate)
    return result
