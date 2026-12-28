import json
import struct
import tempfile
import unittest
from pathlib import Path

from research.index_external_identity_references import (
    _load_report_references,
    _read_bundle_resource_table,
    build_catalog,
    scan_resource_tables,
)


def make_bndl(entries, *, entry_offset=0x70):
    data = bytearray(entry_offset + len(entries) * 0x48)
    data[:4] = b"bnd2"
    struct.pack_into("<HHIII", data, 4, 5, 1, len(data), len(entries), entry_offset)
    struct.pack_into("<4I", data, 0x14, 0, 0, 0, 0)
    struct.pack_into("<IQ", data, 0x24, 0, 0)
    for index, (resource_id, type_id, stream) in enumerate(entries):
        offset = entry_offset + index * 0x48
        struct.pack_into("<Q", data, offset, resource_id)
        struct.pack_into("<I", data, offset + 0x3C, type_id)
        struct.pack_into("<B", data, offset + 0x43, stream)
    return bytes(data)


class CrossBundleResourceTableTests(unittest.TestCase):
    def test_reads_all_matching_types_and_preserves_full_resource_ids(self):
        low = 0x001D1C61
        entries = [
            (0x01000000001D1C61, 0x81, 1),
            (0x01000002001D1C61, 0x15, 3),
            (0x0100000000009999, 0x303, 0),
        ]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "VEH_TEST_HI.BNDL"
            path.write_bytes(make_bndl(entries))
            matches, count, endian = _read_bundle_resource_table(
                path, "VEH_TEST_HI.BNDL", {low}
            )

        self.assertEqual(count, 3)
        self.assertEqual(endian, "<")
        self.assertEqual(len(matches[low]), 2)
        self.assertEqual(
            {item["resource_id"] for item in matches[low]},
            {"0x01000000001D1C61", "0x01000002001D1C61"},
        )
        self.assertEqual(
            {item["type_id"] for item in matches[low]},
            {"0x81", "0x15"},
        )
        self.assertEqual(
            {item["stream"] for item in matches[low]},
            {1, 3},
        )


    def test_accepts_minimum_valid_bnd2_header_with_table_at_0x30(self):
        low = 0x00005678
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "SHORT_HEADER.BNDL"
            path.write_bytes(make_bndl(
                [(0x0100000000005678, 0x81, 1)],
                entry_offset=0x30,
            ))
            matches, count, endian = _read_bundle_resource_table(
                path, "SHORT_HEADER.BNDL", {low}
            )

        self.assertEqual(count, 1)
        self.assertEqual(endian, "<")
        self.assertEqual(matches[low][0]["type_id"], "0x81")


    def test_rejects_truncated_resource_table(self):
        data = bytearray(make_bndl([(0x0100000000001234, 0x15, 0)]))
        data[0x0C:0x10] = struct.pack("<I", 2)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "BROKEN.BNDL"
            path.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "extends beyond file size"):
                _read_bundle_resource_table(path, "BROKEN.BNDL", {0x1234})

    def test_scans_nested_bundle_files_and_keeps_multiple_candidates(self):
        low = 0x00001234
        entries_a = [(0x0100000000001234, 0x15, 3)]
        entries_b = [(0x0100008100001234, 0x81, 1)]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "A.BNDL").write_bytes(make_bndl(entries_a))
            nested = root / "VEHICLES"
            nested.mkdir()
            (nested / "B.BNDL").write_bytes(make_bndl(entries_b))
            (root / "NOT_A_BUNDLE.txt").write_text("ignored", encoding="utf-8")

            matches, summary = scan_resource_tables(root, {low})

        self.assertEqual(summary["bundle_files_found"], 2)
        self.assertEqual(summary["bundle_files_scanned"], 2)
        self.assertEqual(summary["resource_entries_scanned"], 2)
        self.assertEqual(len(matches[low]), 2)
        self.assertEqual(
            {item["bundle"] for item in matches[low]},
            {"A.BNDL", "VEHICLES/B.BNDL"},
        )

    def test_report_extraction_keeps_reference_provenance_and_skips_own_ids(self):
        report = {
            "profile": "fixture",
            "source_vehicle_id": 123,
            "variants": {
                "HI": {
                    "objects": [{
                        "resource_id": "0x0100000000000100",
                        "root_schema": "Fixture.Root",
                        "unique_id_fields": [
                            {"value": 0x100, "is_resource_own_id": True},
                            {
                                "value": 0x200,
                                "is_resource_own_id": False,
                                "schema": "Fixture.Child",
                                "schema_path": ["Fixture.Root", "Fixture.Child"],
                                "field_hash": "0x655D3F5F",
                                "field_index": 2,
                                "array_index": None,
                                "array_count": None,
                                "storage_path": "inline",
                                "absolute_chunk_offset": "0x20",
                            },
                            {
                                "value": 0,
                                "is_resource_own_id": False,
                                "schema": "Fixture.Child",
                                "schema_path": ["Fixture.Root", "Fixture.Child"],
                                "field_hash": "0x655D3F5F",
                            },
                        ],
                    }]
                }
            },
        }
        with tempfile.TemporaryDirectory() as temp:
            report_path = Path(temp) / "identity.json"
            report_path.write_text(json.dumps(report), encoding="utf-8")
            uses, info = _load_report_references([report_path])

        self.assertEqual(set(uses), {0x200})
        self.assertEqual(info[0]["source_vehicle_id"], 123)
        self.assertEqual(uses[0x200][0]["variant"], "HI")
        self.assertEqual(uses[0x200][0]["schema_path"], [
            "Fixture.Root", "Fixture.Child"
        ])

    def test_end_to_end_catalog_reports_candidates_and_unresolved_values(self):
        report = {
            "profile": "fixture",
            "source_vehicle_id": 123,
            "variants": {
                "HI": {
                    "objects": [{
                        "resource_id": "0x0100000000000100",
                        "root_schema": "Fixture.Root",
                        "unique_id_fields": [
                            {"value": 0x1234, "is_resource_own_id": False,
                             "schema": "Fixture.Child", "schema_path": ["Fixture.Root", "Fixture.Child"],
                             "field_hash": "0xABCD", "field_index": 0,
                             "array_index": 0, "array_count": 1,
                             "storage_path": "pointer -> array",
                             "absolute_chunk_offset": "0x30"},
                            {"value": 0x5678, "is_resource_own_id": False,
                             "schema": "Fixture.Child", "schema_path": ["Fixture.Root", "Fixture.Child"],
                             "field_hash": "0xEEEE", "field_index": 1,
                             "array_index": None, "array_count": None,
                             "storage_path": "inline",
                             "absolute_chunk_offset": "0x34"},
                        ],
                    }]
                }
            },
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bundle = root / "SOUND.BNDL"
            bundle.write_bytes(make_bndl([(0x0100000000001234, 0x81, 1)]))
            report_path = root / "report.json"
            report_path.write_text(json.dumps(report), encoding="utf-8")

            result = build_catalog([report_path], root)
            
        refs = {item["value"]: item for item in result["references"]}
        self.assertEqual(result["summary"]["unique_nonzero_referenced_values"], 2)
        self.assertEqual(result["summary"]["values_with_resource_candidates"], 1)
        self.assertEqual(refs["0x00001234"]["candidate_type_ids"], ["0x81"])
        self.assertEqual(refs["0x00005678"]["candidate_resource_entries"], [])
        self.assertTrue(result["read_only"])
        self.assertIn("chunks are not read", result["scan_method"])


if __name__ == "__main__":
    unittest.main()
