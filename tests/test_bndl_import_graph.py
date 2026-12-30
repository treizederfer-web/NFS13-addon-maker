import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from research.inspect_bndl_import_graph import (
    _read_bundle_header_and_table,
    _read_imports,
    build_import_catalog,
)


def make_bndl(resources, *, compressed=False, entry_offset=0x70):
    table_end = entry_offset + len(resources) * 0x48
    stored_chunks = []
    relative_offset = 0
    rows = []

    for resource in resources:
        chunk0 = bytes(resource.get("chunk0", b""))
        stored = zlib.compress(chunk0) if compressed and chunk0 else chunk0
        data_offset = relative_offset if stored else 0
        if stored:
            stored_chunks.append(stored)
            relative_offset += len(stored)
        rows.append({
            **resource,
            "chunk0": chunk0,
            "stored": stored,
            "data_offset": data_offset,
        })

    chunk0_blob = b"".join(stored_chunks)
    total_size = table_end + len(chunk0_blob)
    header = bytearray(entry_offset)
    header[:4] = b"bnd2"
    struct.pack_into(
        "<HHIII", header, 4, 5, 1, total_size, len(resources), entry_offset
    )
    struct.pack_into("<4I", header, 0x14, table_end, 0, 0, 0)
    struct.pack_into("<IQ", header, 0x24, 1 if compressed else 0, 0)

    table = bytearray(len(resources) * 0x48)
    for index, row in enumerate(rows):
        off = index * 0x48
        struct.pack_into("<Q", table, off, row["resource_id"])
        us_words = [len(row["chunk0"]), 0, 0, 0]
        cs_words = [len(row["stored"]), 0, 0, 0]
        data_offsets = [row["data_offset"], 0, 0, 0]
        struct.pack_into("<4I", table, off + 0x08, *us_words)
        struct.pack_into("<4I", table, off + 0x18, *cs_words)
        struct.pack_into("<4I", table, off + 0x28, *data_offsets)
        struct.pack_into(
            "<2I", table, off + 0x38,
            row.get("import_offset", 0), row["type_id"],
        )
        struct.pack_into(
            "<HBBI", table, off + 0x40,
            row.get("import_count", 0), 0, row.get("stream", 0), 0,
        )
    return bytes(header) + bytes(table) + chunk0_blob


def owner_resource(resource_id, type_id, imports, *, stream=1, import_offset=0x10):
    data = bytearray(import_offset + len(imports) * 16)
    for index, target in enumerate(imports):
        struct.pack_into(
            "<QII", data, import_offset + index * 16,
            target, 0x80000010 + index * 8, 0,
        )
    return {
        "resource_id": resource_id,
        "type_id": type_id,
        "stream": stream,
        "import_offset": import_offset,
        "import_count": len(imports),
        "chunk0": bytes(data),
    }


def plain_resource(resource_id, type_id, *, stream=0):
    return {
        "resource_id": resource_id,
        "type_id": type_id,
        "stream": stream,
        "import_offset": 0,
        "import_count": 0,
        "chunk0": b"",
    }


class BndlImportGraphTests(unittest.TestCase):
    def test_reads_import_table_from_compressed_chunk0_only(self):
        target_id = 0x0100000000001234
        owner = owner_resource(0x010000000000AAAA, 0x207, [target_id])
        target = plain_resource(target_id, 0x81)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "COMPRESSED.BNDL"
            path.write_bytes(make_bndl([owner, target], compressed=True))
            endian, compressed, resources = _read_bundle_header_and_table(path)
            imports = _read_imports(path, endian, compressed, resources[0])

        self.assertEqual(endian, "<")
        self.assertTrue(compressed)
        self.assertEqual(len(imports), 1)
        self.assertEqual(len(resources[0]["chunks"]), 4)
        self.assertEqual(resources[0]["chunks"][0]["stored_size"], resources[0]["chunk0_stored_size"])
        self.assertEqual(resources[0]["chunks"][1]["stored_size"], 0)
        self.assertEqual(imports[0]["target_resource_id"], target_id)
        self.assertEqual(imports[0]["raw_offset"], 0x80000010)
        self.assertEqual(imports[0]["offset"], 0x10)
        self.assertTrue(imports[0]["raw_offset_high_bit"])

    def test_builds_exact_64_bit_target_matches_across_multiple_bundles(self):
        target_id = 0x0100000000001234
        other_id = 0x0100000000005678
        owner = owner_resource(
            0x010000000000AAAA, 0x207, [target_id, other_id, 0x0100000000009999]
        )
        report = {
            "source_vehicle_id": 435169,
            "variants": {
                "HI": {
                    "objects": [{
                        "resource_id": "0x010000000000AAAA",
                        "root_schema": "Fixture.VehicleSound",
                        "unique_id_fields": [{
                            "value": 0x1234,
                            "is_resource_own_id": False,
                            "schema": "Fixture.SoundRefs",
                            "schema_path": ["Fixture.VehicleSound", "Fixture.SoundRefs"],
                            "field_hash": "0x5B91DF69",
                            "field_index": 5,
                            "array_index": 0,
                        }],
                    }]
                }
            },
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "A.BNDL").write_bytes(make_bndl([
                owner,
                plain_resource(target_id, 0x81, stream=1),
            ]))
            nested = root / "OTHER"
            nested.mkdir()
            (nested / "B.BNDL").write_bytes(make_bndl([
                plain_resource(target_id, 0x81, stream=2),
                plain_resource(other_id, 0x15, stream=3),
            ]))
            report_path = root / "identity.json"
            report_path.write_text(json.dumps(report), encoding="utf-8")

            result = build_import_catalog(
                root,
                report_paths=[report_path],
                source_types={0x207},
            )

        self.assertEqual(result["summary"]["bundle_files_scanned"], 2)
        self.assertEqual(
            result["discovered_bundle_paths"],
            ["A.BNDL", "OTHER/B.BNDL"],
        )
        self.assertEqual(result["summary"]["filtered_import_edges"], 3)
        edge = next(
            item for item in result["edges"]
            if item["target_resource_id"] == f"0x{target_id:016X}"
        )
        self.assertEqual(edge["target_match_count"], 2)
        self.assertEqual(
            {item["bundle"] for item in edge["target_matches_in_scanned_bundles"]},
            {"A.BNDL", "OTHER/B.BNDL"},
        )
        self.assertEqual(edge["matched_report_uses"][0]["field_hash"], "0x5B91DF69")
        unresolved = next(
            item for item in result["edges"]
            if item["target_resource_id"] == "0x0100000000009999"
        )
        self.assertFalse(unresolved["target_resolved_in_scan"])

    def test_filters_edges_by_report_reference_values(self):
        wanted = 0x0100000000001111
        ignored = 0x0100000000002222
        owner = owner_resource(0x010000000000AAAA, 0x15, [wanted, ignored])
        report = {
            "variants": {
                "HI": {
                    "objects": [{
                        "resource_id": "0x010000000000AAAA",
                        "root_schema": "Fixture.Owner",
                        "unique_id_fields": [{
                            "value": 0x1111, "is_resource_own_id": False,
                        }],
                    }]
                }
            }
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "OWNER.BNDL").write_bytes(make_bndl([
                owner,
                plain_resource(wanted, 0x81),
                plain_resource(ignored, 0x81),
            ]))
            report_path = root / "report.json"
            report_path.write_text(json.dumps(report), encoding="utf-8")
            result = build_import_catalog(root, report_paths=[report_path])

        self.assertEqual(result["summary"]["filtered_import_edges"], 1)
        self.assertEqual(
            result["edges"][0]["target_resource_id"],
            f"0x{wanted:016X}",
        )

    def test_source_type_filter_can_select_vehicle_sound_imports(self):
        target_id = 0x0100000000001234
        vehicle_sound = owner_resource(0x010000000000AAAA, 0x207, [target_id])
        unrelated = owner_resource(
            0x010000000000BBBB, 0x15, [0x0100000000009999]
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "VEHICLE.BNDL").write_bytes(make_bndl([
                vehicle_sound,
                unrelated,
                plain_resource(target_id, 0x81),
            ]))
            result = build_import_catalog(root, source_types={0x207})

        self.assertEqual(result["summary"]["filtered_import_edges"], 1)
        self.assertEqual(result["edges"][0]["source_type_id"], "0x207")
        self.assertEqual(result["edges"][0]["target_resolved_in_scan"], True)


    def test_filters_by_exact_full_target_resource_id_not_low32_alias(self):
        target_id = 0x0100000000001234
        same_low32_other_namespace = 0x0101000000001234
        ignored_id = 0x0100000000005678
        owner = owner_resource(
            0x010000000000AAAA,
            0x15,
            [target_id, same_low32_other_namespace, ignored_id],
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "OWNER.BNDL").write_bytes(make_bndl([
                owner,
                plain_resource(target_id, 0x15),
                plain_resource(same_low32_other_namespace, 0x15),
                plain_resource(ignored_id, 0x15),
            ]))
            result = build_import_catalog(
                root,
                target_resource_ids={target_id},
            )

        self.assertEqual(result["summary"]["filtered_import_edges"], 1)
        self.assertEqual(
            result["edges"][0]["target_resource_id"],
            f"0x{target_id:016X}",
        )
        self.assertEqual(
            result["filters"]["exact_target_resource_ids"],
            [f"0x{target_id:016X}"],
        )

    def test_reads_exact_target_ids_from_comment_aware_file(self):
        target_id = 0x0100000000001234
        owner = owner_resource(0x010000000000AAAA, 0x15, [target_id])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "OWNER.BNDL").write_bytes(make_bndl([
                owner,
                plain_resource(target_id, 0x15),
            ]))
            target_file = root / "targets.txt"
            target_file.write_text(
                "# exact 64-bit ResourceIDs\n"
                "0x0100000000001234 # target\n",
                encoding="utf-8",
            )
            from research.inspect_bndl_import_graph import _read_target_id_file
            result = build_import_catalog(
                root,
                target_resource_ids=_read_target_id_file(target_file),
            )

        self.assertEqual(result["summary"]["filtered_import_edges"], 1)
        self.assertEqual(
            result["edges"][0]["target_resource_id"],
            f"0x{target_id:016X}",
        )

    def test_resource_graph_v3_filters_exact_hi_lo_resource_ids(self):
        hi_id = 0x010000020000A001
        lo_id = 0x010100010000B002
        low32_alias = 0x020000020000A001
        owner = owner_resource(
            0x010000000000AAAA, 0x015, [hi_id, lo_id, low32_alias]
        )
        graph = {
            "profile": "pc-retail-typed-resource-graph-inspection-v3",
            "source_vehicle_id": 435169,
            "read_only": True,
            "write_performed": False,
            "variants": {
                "HI": {"nodes": [{
                    "resource_id": f"0x{hi_id:016X}",
                    "type_id": "0x303",
                    "stream": 2,
                    "schema": None,
                    "depth_from_root": 1,
                }]},
                "LO": {"nodes": [{
                    "resource_id": f"0x{lo_id:016X}",
                    "type_id": "0x106",
                    "stream": 0,
                    "schema": {"schema_name": "Genesys.Gen.VehicleGraphicsSpec"},
                    "depth_from_root": 2,
                }]},
            },
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "OWNER.BNDL").write_bytes(make_bndl([owner]))
            (root / "TARGETS.BNDL").write_bytes(make_bndl([
                plain_resource(hi_id, 0x303, stream=2),
                plain_resource(lo_id, 0x106, stream=0),
                plain_resource(low32_alias, 0x303, stream=1),
            ]))
            graph_path = root / "resource-graph-v3.json"
            graph_path.write_text(json.dumps(graph), encoding="utf-8")
            result = build_import_catalog(
                root,
                resource_graph_report_paths=[graph_path],
            )

        self.assertEqual(result["summary"]["filtered_import_edges"], 2)
        self.assertEqual(
            result["filters"]["exact_target_resource_ids"],
            [f"0x{hi_id:016X}", f"0x{lo_id:016X}"],
        )
        self.assertEqual(result["filters"]["resource_graph_resource_ids"], 2)
        by_id = {edge["target_resource_id"]: edge for edge in result["edges"]}
        self.assertNotIn(f"0x{low32_alias:016X}", by_id)
        self.assertEqual(
            by_id[f"0x{hi_id:016X}"]["matched_resource_graph_nodes"][0]["variant"],
            "HI",
        )
        self.assertEqual(
            by_id[f"0x{lo_id:016X}"]["matched_resource_graph_nodes"][0]["variant"],
            "LO",
        )
        self.assertTrue(by_id[f"0x{hi_id:016X}"]["target_resolved_in_scan"])
        self.assertEqual(
            by_id[f"0x{hi_id:016X}"]["target_matches_in_scanned_bundles"][0]["bundle"],
            "TARGETS.BNDL",
        )
        self.assertEqual(
            result["summary"]["resource_table_entries_scanned"],
            4,
        )

    def test_resource_graph_requires_read_only_v3_metadata(self):
        graph = {
            "profile": "pc-retail-typed-resource-graph-inspection-v3",
            "source_vehicle_id": 435169,
            "read_only": True,
            "write_performed": True,
            "variants": {"HI": {"nodes": []}, "LO": {"nodes": []}},
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "EMPTY.BNDL").write_bytes(make_bndl([]))
            graph_path = root / "invalid-graph.json"
            graph_path.write_text(json.dumps(graph), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "read_only=true"):
                build_import_catalog(
                    root,
                    resource_graph_report_paths=[graph_path],
                )

    def test_requires_at_least_one_filter(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "EMPTY.BNDL").write_bytes(make_bndl([]))
            with self.assertRaisesRegex(ValueError, "at least one"):
                build_import_catalog(root)


if __name__ == "__main__":
    unittest.main()
