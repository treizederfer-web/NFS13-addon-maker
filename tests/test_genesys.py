import struct
import unittest

from nfs13_addon_maker.bndl import Bundle, BundleError, Resource, PLATFORM_PC
from nfs13_addon_maker.genesys import (
    TYPE_GENESYS,
    TYPE_OBJECT,
    UNIQUE_ID_TYPE,
    FieldSchema,
    TypeSchema,
    TypeDatabase,
    object_schema,
    scalar_unique_id_fields,
    update_unique_id_fields,
)
from nfs13_addon_maker.retarget import verify_retargeted_bundle


def make_type_resource(type_resource_id: int) -> Resource:
    data = bytearray(0x60 + 16)
    data[0] = 2
    data[1] = 7  # struct schema
    struct.pack_into("<H", data, 2, 1)  # one field
    struct.pack_into("<I", data, 0x0C, 0x24)  # fields offset
    struct.pack_into("<II", data, 0x10, 0x12345678, 0x2AA1)  # hash, schema ID
    struct.pack_into("<I", data, 0x18, 0x10)  # object size
    data[0x1F] = 2
    struct.pack_into("<I", data, 0x20, 0x40)  # points to name pointer
    struct.pack_into("<I", data, 0x40, 0x44)
    data[0x44:0x55] = b"VehicleComponent\0"

    field_offset = 0x24
    struct.pack_into("<I", data, field_offset, 0)  # patched by import at 0x24
    struct.pack_into("<5I", data, field_offset + 4, 0x11111111, 0, 0x655D3F5F, 4, 0x0C)
    struct.pack_into("<HBB", data, field_offset + 0x18, 1, 4, 0)
    struct.pack_into("<QII", data, 0x60, UNIQUE_ID_TYPE, 0x24, 0)

    return Resource(
        resource_id=type_resource_id,
        type_id=TYPE_GENESYS,
        stream=0,
        flags=0,
        padding=0,
        import_offset=0x60,
        import_count=1,
        uncompressed_alignment=[0, 0, 0, 0],
        stored_alignment=[0, 0, 0, 0],
        chunks=[bytes(data), b"", b"", b""],
        stored_chunks=[None, None, None, None],
    )


def make_object_resource(object_resource_id: int, type_resource_id: int, gcid: int) -> Resource:
    data = bytearray(0x20)
    struct.pack_into("<III", data, 0, 0, 0, 0x12345678)
    struct.pack_into("<I", data, 0x0C, gcid)
    struct.pack_into("<QII", data, 0x10, type_resource_id, 0, 0)
    return Resource(
        resource_id=object_resource_id,
        type_id=TYPE_OBJECT,
        stream=0,
        flags=0,
        padding=0,
        import_offset=0x10,
        import_count=1,
        uncompressed_alignment=[0, 0, 0, 0],
        stored_alignment=[0, 0, 0, 0],
        chunks=[bytes(data), b"", b"", b""],
        stored_chunks=[None, None, None, None],
    )


def make_bundle(object_resource_id: int, gcid: int) -> Bundle:
    type_id = 0x0100000000002AA1
    return Bundle(
        version=5,
        platform=PLATFORM_PC,
        debug_offset=0,
        entry_offset=0x70,
        chunk_offsets=[0, 0, 0, 0],
        flags=1,
        root_id=0,
        header_extra=b"\0" * 0x40,
        resources=[make_type_resource(type_id), make_object_resource(object_resource_id, type_id, gcid)],
        chunk_alignments=[1, 0, 0, 0],
        chunk_gaps=[None, None, None, None],
    )


class GenesysSchemaTests(unittest.TestCase):
    def test_field_schema_decodes_ordered_value_type_slots(self):
        pointer_array = FieldSchema(0, 0, 0, 1, 4, 0, 1, 4, 0x09, 0)
        pointer_array_of_pointers = FieldSchema(0, 0, 0, 2, 4, 0, 1, 4, 0x19, 0)
        offset_value = FieldSchema(0, 0, 0, 3, 4, 0, 1, 4, 0x03, 0)
        inline_value = FieldSchema(0, 0, 0, 4, 8, 0, 1, 4, 0x00, 0)

        self.assertEqual(pointer_array.value_type_slots, (1, 2, 0, 0))
        self.assertEqual(pointer_array.storage_ops, (1, 2))
        self.assertEqual(pointer_array.storage_path, "pointer -> array")
        self.assertTrue(pointer_array.starts_with_pointer)
        self.assertFalse(pointer_array.is_inline)

        self.assertEqual(pointer_array_of_pointers.value_type_slots, (1, 2, 1, 0))
        self.assertEqual(pointer_array_of_pointers.storage_ops, (1, 2, 1))
        self.assertEqual(pointer_array_of_pointers.storage_path, "pointer -> array -> pointer")

        self.assertEqual(offset_value.storage_ops, (3,))
        self.assertEqual(offset_value.storage_path, "offset")
        self.assertEqual(inline_value.storage_ops, ())
        self.assertTrue(inline_value.is_inline)

    def test_array_count_property_pointer_resolves_the_declared_field(self):
        owner_id = 0x0100000000009100
        array_field = FieldSchema(
            0, 0, 0x11C, 0x11111111, 4, 0x20, 1, 4, 0x09, 0,
            owner_resource_id=owner_id, table_entry_offset=0x100,
        )
        count_field = FieldSchema(
            0, 0, 0, 0x22222222, 1, 0x24, 1, 1, 0, 1,
            owner_resource_id=owner_id, table_entry_offset=0x11C,
        )
        schema = TypeSchema(owner_id, 0x9100, "CountedArray", 7, 0x28, 2, 0, [array_field, count_field], 0x100)
        db = TypeDatabase([])
        db.schemas[owner_id] = schema

        resolved = db.resolve_array_count_field(schema, array_field)
        self.assertIs(resolved, count_field)

        array_field.count_pointer = 0x120  # points between field-table entries
        with self.assertRaisesRegex(BundleError, "does not identify"):
            db.resolve_array_count_field(schema, array_field)

    def test_extract_and_update_schema_declared_unique_id(self):
        bundle = make_bundle(0x010000000006A3E1, 435169)
        # Round-trip through the actual BND2 encoder/decoder before schema parsing.
        bundle = Bundle.from_bytes(bundle.to_bytes())
        db = TypeDatabase([bundle])
        obj = next(r for r in bundle.resources if r.type_id == TYPE_OBJECT)
        schema = object_schema(obj, db)
        self.assertIsNotNone(schema)
        self.assertEqual(schema.schema_id, 0x2AA1)
        fields = scalar_unique_id_fields(obj, schema, db)
        self.assertEqual(len(fields), 1)
        self.assertEqual(fields[0][1], 435169)

        updates = update_unique_id_fields(obj, schema, db, 435169, 2000000100)
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0]["new_value"], 2000000100)
        self.assertEqual(struct.unpack_from("<I", obj.chunks[0], 0x0C)[0], 2000000100)


    def test_derived_schema_redeclaration_shadows_inherited_member(self):
        # Point2DWithTangents derives from Point2D but repeats the inherited
        # XY/XYCount members. The effective schema must expose each member once.
        xy_hash = 0x44F09125
        xy_count_hash = 0x7209427C
        base_id = 0x010000000018826C
        derived_id = 0x010000000018826D

        base_xy = FieldSchema(0x530A6D87, 0, 0, xy_hash, 8, 0x0C, 2, 4, 0, 0)
        base_count = FieldSchema(0x8EABC011, 0, 0, xy_count_hash, 1, 0x14, 1, 1, 0, 1)
        derived_xy = FieldSchema(0x530A6D87, 0, 0, xy_hash, 8, 0x0C, 2, 4, 0, 0)
        derived_count = FieldSchema(0x8EABC011, 0, 0, xy_count_hash, 1, 0x14, 1, 1, 0, 1)
        tangent_in = FieldSchema(0x010000000018826C, 0, 0, 0x3E827829, 24, 0x18, 1, 4, 0, 2)
        tangent_out = FieldSchema(0x010000000018826C, 0, 0, 0xDB35BFA5, 24, 0x30, 1, 4, 0, 3)

        base = TypeSchema(base_id, 0x18826C, "Point2D", 7, 0x18, 2, 0, [base_xy, base_count])
        derived = TypeSchema(
            derived_id, 0x18826D, "Point2DWithTangents", 7, 0x48, 2, base_id,
            [derived_xy, derived_count, tangent_in, tangent_out],
        )
        db = TypeDatabase([])
        db.schemas[base_id] = base
        db.schemas[derived_id] = derived

        fields = db.all_fields(derived)
        self.assertEqual(sum(f.name_hash == xy_hash for f in fields), 1)
        self.assertEqual(sum(f.name_hash == xy_count_hash for f in fields), 1)
        self.assertEqual(sum(f.name_hash == tangent_in.name_hash for f in fields), 1)
        self.assertEqual(sum(f.name_hash == tangent_out.name_hash for f in fields), 1)
        self.assertIs(next(f for f in fields if f.name_hash == xy_hash), derived_xy)
        self.assertIs(next(f for f in fields if f.name_hash == xy_count_hash), derived_count)

    def test_semantic_readback_verifies_identity_and_gamechanger(self):
        old_id = 0x010000000006A3E1
        new_id = 0x0100000077359402
        type_id = 0x0100000000002AA1
        bundle = make_bundle(new_id, 2000000100)
        bundle = Bundle.from_bytes(bundle.to_bytes())
        report = {
            "resource_ids_to_retarget": [
                {
                    "old": f"0x{old_id:016X}",
                    "new": f"0x{new_id:016X}",
                    "entry_counts_by_bundle": {"HI": 1, "LO": 0},
                }
            ],
            "gamechanger_fields": {
                "HI": [
                    {
                        "resource_id": f"0x{old_id:016X}",
                        "stream": 0,
                        "field_offset": "0xC",
                        "new_value": 2000000100,
                    }
                ],
                "LO": [],
            },
        }
        result = verify_retargeted_bundle(bundle, "HI", report, {old_id: new_id})
        self.assertEqual(result["identity_resource_ids_checked"], 1)
        self.assertEqual(result["old_import_references_remaining"], 0)
        self.assertEqual(result["gamechanger_fields_checked"], 1)


if __name__ == "__main__":
    unittest.main()
