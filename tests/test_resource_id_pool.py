import struct
import tempfile
import unittest
from pathlib import Path

from research.check_resource_id_pool import (
    namespace_prefixes_from_graph,
    scan_resource_id_pool,
)


def make_bndl(resources):
    entry_offset = 0x70
    table_end = entry_offset + len(resources) * 0x48
    header = bytearray(entry_offset)
    header[:4] = b"bnd2"
    struct.pack_into("<HHIII", header, 4, 5, 1, table_end, len(resources), entry_offset)
    struct.pack_into("<4I", header, 0x14, table_end, 0, 0, 0)
    struct.pack_into("<IQ", header, 0x24, 0, 0)
    table = bytearray(len(resources) * 0x48)
    for index, (rid, type_id, stream) in enumerate(resources):
        off = index * 0x48
        struct.pack_into("<Q", table, off, rid)
        struct.pack_into("<I", table, off + 0x3C, type_id)
        struct.pack_into("<B", table, off + 0x43, stream)
    return bytes(header) + bytes(table)


class ResourceIdPoolTests(unittest.TestCase):
    def test_derives_all_source_namespaces_from_typed_graph(self):
        graph = {
            "profile": "pc-retail-typed-resource-graph-inspection-v1",
            "read_only": True,
            "write_performed": False,
            "variants": {
                "HI": {"nodes": [
                    {"resource_id": "0x01000000000003E8"},
                    {"resource_id": "0x01010001000003E8"},
                ]},
                "LO": {"nodes": [
                    {"resource_id": "0x01000002000003E8"},
                    {"resource_id": "0x01020001000003E8"},
                ]},
            },
        }
        self.assertEqual(
            namespace_prefixes_from_graph(graph),
            {0x01000000, 0x01010001, 0x01000002, 0x01020001},
        )

    def test_rejects_graph_that_is_not_read_only_for_namespace_derivation(self):
        graph = {
            "profile": "pc-retail-typed-resource-graph-inspection-v1",
            "read_only": True,
            "write_performed": True,
            "variants": {"HI": {"nodes": []}, "LO": {"nodes": []}},
        }
        with self.assertRaisesRegex(ValueError, "write_performed=false"):
            namespace_prefixes_from_graph(graph)

    def test_scans_full_ids_across_multiple_namespaces_and_bundles(self):
        prefix_a = 0x01000000
        prefix_b = 0x01000002
        start = 2_000_000_100
        wanted_a = (prefix_a << 32) | (start + 1)
        wanted_b = (prefix_b << 32) | (start + 2)
        same_low_other_namespace = (0x01010001 << 32) | (start + 1)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "A.BNDL").write_bytes(make_bndl([
                (wanted_a, 0x15, 3),
                (same_low_other_namespace, 0x106, 0),
            ]))
            nested = root / "VEHICLES"
            nested.mkdir()
            (nested / "B.BNDL").write_bytes(make_bndl([
                (wanted_b, 0x303, 1),
            ]))

            result = scan_resource_id_pool(
                root,
                start_id=start,
                count=3,
                namespace_prefixes={prefix_a, prefix_b},
            )

        self.assertEqual(result["summary"]["bundle_files_scanned"], 2)
        self.assertEqual(result["summary"]["colliding_resource_entries"], 2)
        self.assertEqual(
            {item["resource_id"] for item in result["collisions"]},
            {f"0x{wanted_a:016X}", f"0x{wanted_b:016X}"},
        )
        self.assertTrue(result["summary"]["scan_complete_without_errors"])

    def test_clear_pool_is_reported_only_after_complete_clean_scan(self):
        prefix = 0x01000000
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "EMPTY.BNDL").write_bytes(make_bndl([]))
            result = scan_resource_id_pool(
                root,
                start_id=2_000_000_100,
                count=10,
                namespace_prefixes={prefix},
            )
        self.assertTrue(result["summary"]["candidate_pool_clear_within_scanned_bndls"])

    def test_rejects_empty_or_overflowing_range(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "EMPTY.BNDL").write_bytes(make_bndl([]))
            with self.assertRaisesRegex(ValueError, "must be positive"):
                scan_resource_id_pool(root, start_id=10, count=0, namespace_prefixes={1})
            with self.assertRaisesRegex(ValueError, "overflow"):
                scan_resource_id_pool(root, start_id=0xFFFFFFFE, count=4, namespace_prefixes={1})

    def test_rejects_missing_namespace_prefix(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "EMPTY.BNDL").write_bytes(make_bndl([]))
            with self.assertRaisesRegex(ValueError, "at least one"):
                scan_resource_id_pool(root, start_id=10, count=1, namespace_prefixes=set())


if __name__ == "__main__":
    unittest.main()
