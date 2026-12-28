import struct
import unittest

from nfs13_addon_maker.genesys import (
    UNIQUE_ID_TYPE,
    FieldSchema,
    TypeDatabase,
    TypeSchema,
)
from research.inspect_nested_identity_fields import _read_unique_id_values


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
