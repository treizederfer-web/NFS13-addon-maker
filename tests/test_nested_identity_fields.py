import struct
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from nfs13_addon_maker.genesys import (
    TYPE_OBJECT,
    UNIQUE_ID_TYPE,
    FieldSchema,
    TypeDatabase,
    TypeSchema,
)
from research.inspect_nested_identity_fields import (
    _build_bundle_reference_indexes,
    _read_unique_id_values,
)


def make_schema(size: int = 0x40) -> TypeSchema:
    return TypeSchema(
        resource_id=0x0100000000009100,
        schema_id=0x9100,
        name="UniqueIdArrayFixture",
        kind=7,
        size=size,
        alignment_log2=2,
        base_type_id=0,
        fields=[],
        field_table_offset=0,
    )


def make_field(*, offset: int = 4, count: int = 3, flags: int = 0x09) -> FieldSchema:
    return FieldSchema(
        type_id=UNIQUE_ID_TYPE,
        type_hash=0,
        count_pointer=0,
        name_hash=0x655D3F5F,
        size=4,
        offset=offset,
        count=count,
        alignment=4,
        flags=flags,
        index=0,
    )


class BundleReferenceIndexTests(unittest.TestCase):
    def test_indexes_all_resource_types_by_low32(self):
        object_resource = SimpleNamespace(
            resource_id=0x0100000000012345,
            type_id=TYPE_OBJECT,
            stream=3,
            chunks=[b"\\0" * 0x20],
        )
        hull_resource = SimpleNamespace(
            resource_id=0x0100000000ABCDEF,
            type_id=0x303,
            stream=4,
            chunks=[b""],
        )
        bundle = SimpleNamespace(
            resources=[object_resource, hull_resource],
            endian="<",
        )
        schema = SimpleNamespace(name="FixtureObject", size=0x20)
        type_db = SimpleNamespace(all_fields=lambda _schema: [])

        with patch(
            "research.inspect_nested_identity_fields.object_schema",
            return_value=schema,
        ):
            resource_ids, gamechanger_ids = _build_bundle_reference_indexes(
                bundle, type_db
            )

        self.assertIn(0xABCDEF, resource_ids)
        self.assertEqual(resource_ids[0xABCDEF][0]["type_id"], "0x303")
        self.assertEqual(resource_ids[0xABCDEF][0]["resource_id"], "0x0100000000ABCDEF")
        self.assertEqual(gamechanger_ids, {})

    def test_indexes_root_gamechanger_id_separately_from_resource_id(self):
        gcid = 0x00123456
        data = bytearray(0x20)
        struct.pack_into("<I", data, 0x0C, gcid)
        object_resource = SimpleNamespace(
            resource_id=0x0100000000009100,
            type_id=TYPE_OBJECT,
            stream=3,
            chunks=[bytes(data)],
        )
        bundle = SimpleNamespace(resources=[object_resource], endian="<")
        schema = SimpleNamespace(name="FixtureObject", size=0x20)
        field = SimpleNamespace(
            type_id=UNIQUE_ID_TYPE,
            name_hash=0x655D3F5F,
            storage_ops=(),
            size=4,
            offset=0x0C,
            index=0,
        )
        type_db = SimpleNamespace(all_fields=lambda _schema: [field])

        with patch(
            "research.inspect_nested_identity_fields.object_schema",
            return_value=schema,
        ):
            resource_ids, gamechanger_ids = _build_bundle_reference_indexes(
                bundle, type_db
            )

        self.assertNotIn(gcid, resource_ids)
        self.assertEqual(len(gamechanger_ids[gcid]), 1)
        self.assertEqual(
            gamechanger_ids[gcid][0]["resource_id"],
            "0x0100000000009100",
        )
        self.assertEqual(gamechanger_ids[gcid][0]["field_offset"], "0xC")

    def test_does_not_index_zero_gamechanger_ids(self):
        data = bytearray(0x20)
        object_resource = SimpleNamespace(
            resource_id=0x0100000000009100,
            type_id=TYPE_OBJECT,
            stream=3,
            chunks=[bytes(data)],
        )
        bundle = SimpleNamespace(resources=[object_resource], endian="<")
        schema = SimpleNamespace(name="FixtureObject", size=0x20)
        field = SimpleNamespace(
            type_id=UNIQUE_ID_TYPE,
            name_hash=0x655D3F5F,
            storage_ops=(),
            size=4,
            offset=0x0C,
            index=0,
        )
        type_db = SimpleNamespace(all_fields=lambda _schema: [field])

        with patch(
            "research.inspect_nested_identity_fields.object_schema",
            return_value=schema,
        ):
            _resource_ids, gamechanger_ids = _build_bundle_reference_indexes(
                bundle, type_db
            )

        self.assertEqual(gamechanger_ids, {})


class NestedUniqueIdArrayTests(unittest.TestCase):
    def setUp(self):
        self.schema = make_schema()
        self.type_db = TypeDatabase([])

    def read_values(self, data, field, imports=None):
        return _read_unique_id_values(
            data=bytes(data),
            imports_by_offset=imports or {},
            parent_schema=self.schema,
            parent_base=0,
            field=field,
            type_db=self.type_db,
            endian="<",
            label="fixture.UniqueId",
        )

    def test_reads_pointer_to_counted_inline_unique_id_array(self):
        data = bytearray(0x40)
        struct.pack_into("<I", data, 4, 0x20)
        struct.pack_into("<III", data, 0x20, 0x11111111, 0, 0x33333333)

        values, external, issues = self.read_values(data, make_field())

        self.assertEqual(external, [])
        self.assertEqual(issues, [])
        self.assertEqual([x["value"] for x in values], [0x11111111, 0, 0x33333333])
        self.assertEqual([x["array_index"] for x in values], [0, 1, 2])
        self.assertEqual([x["absolute_offset"] for x in values], [0x20, 0x24, 0x28])
        self.assertTrue(all(x["array_count"] == 3 for x in values))
        self.assertTrue(all(x["storage_path"] == "pointer -> array" for x in values))

    def test_reads_inline_unique_id_array(self):
        data = bytearray(0x40)
        struct.pack_into("<III", data, 4, 11, 22, 33)

        values, external, issues = self.read_values(
            data,
            make_field(flags=0x02),
        )

        self.assertEqual(external, [])
        self.assertEqual(issues, [])
        self.assertEqual([x["value"] for x in values], [11, 22, 33])
        self.assertEqual([x["absolute_offset"] for x in values], [4, 8, 12])

    def test_reports_import_backed_array_without_reading_import_bytes(self):
        data = bytearray(0x40)
        struct.pack_into("<I", data, 4, 0x20)

        values, external, issues = self.read_values(
            data,
            make_field(),
            imports={4: 0x010000000000ABCD},
        )

        self.assertEqual(values, [])
        self.assertEqual(issues, [])
        self.assertEqual(external, [{
            "offset": "0x4",
            "resource_id": "0x010000000000ABCD",
            "storage_path": "pointer -> array",
            "array_count": 3,
        }])

    def test_rejects_array_that_extends_beyond_chunk(self):
        data = bytearray(0x40)
        struct.pack_into("<I", data, 4, 0x3C)

        values, external, issues = self.read_values(data, make_field())

        self.assertEqual(values, [])
        self.assertEqual(external, [])
        self.assertEqual(len(issues), 1)
        self.assertIn("extends beyond chunk 0", issues[0])

    def test_rejects_null_pointer_with_nonzero_count(self):
        data = bytearray(0x40)

        values, external, issues = self.read_values(data, make_field())

        self.assertEqual(values, [])
        self.assertEqual(external, [])
        self.assertIn("pointer is null", issues[0])

    def test_rejects_pointer_to_pointer_storage(self):
        data = bytearray(0x40)

        values, external, issues = self.read_values(
            data,
            make_field(flags=0x19),
        )

        self.assertEqual(values, [])
        self.assertEqual(external, [])
        self.assertIn("unsupported UniqueId storage path", issues[0])

    def test_reads_inline_unique_id_scalar(self):
        data = bytearray(0x40)
        struct.pack_into("<I", data, 4, 0x12345678)

        values, external, issues = self.read_values(
            data,
            make_field(count=1, flags=0x00),
        )

        self.assertEqual(external, [])
        self.assertEqual(issues, [])
        self.assertEqual(len(values), 1)
        self.assertEqual(values[0]["value"], 0x12345678)
        self.assertIsNone(values[0]["array_index"])


if __name__ == "__main__":
    unittest.main()
