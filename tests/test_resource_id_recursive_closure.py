from __future__ import annotations

from collections import Counter
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from research.inspect_resource_id_recursive_closure import (
    inspect_recursive_resource_id_closure,
)


def resource(resource_id: int, index: int, type_id: int) -> dict:
    return {
        "resource_id": resource_id,
        "resource_type_id": type_id,
        "stream": 0,
        "index": index,
        "chunks": [],
        "resource_flags": 0,
        "import_offset": 0,
        "import_count": 0,
    }


def imported(resource_id: int, index: int) -> dict:
    return {
        "import_index": index,
        "target_resource_id": resource_id,
        "raw_offset": 0x100 + index * 16,
        "offset": 0x100 + index * 16,
        "raw_offset_high_bit": False,
        "padding": 0,
    }


class RecursiveResourceClosureTests(unittest.TestCase):
    def _seed(self) -> dict:
        return {
            "profile": "pc-retail-resource-graph-target-payload-inspection-v1",
            "read_only": True,
            "write_performed": False,
            "source_vehicle_id": 435169,
            "targets": [{"resource_id": "0x0000000000000064"}],
            "resource_copies": [{
                "resource_id": "0x0000000000000064",
                "bundle": "seed.bndl",
                "resource_type_id": "0x2",
                "outgoing_imports": [{
                    "import_index": 0,
                    "target_resource_id": "0x00000000000000C8",
                    "raw_offset": "0x00000100",
                    "offset": "0x00000100",
                }],
            }],
        }

    def test_walks_all_layers_with_one_resource_table_pass_and_cycle_guard(self) -> None:
        bundle_rows = {
            "a.bndl": [resource(200, 0, 0x002)],
            "b.bndl": [resource(201, 0, 0x003)],
            "c.bndl": [resource(202, 0, 0x004)],
        }
        outgoing = {
            200: [imported(201, 0), imported(100, 1)],
            201: [imported(202, 0), imported(200, 1)],
            202: [],
        }
        read_counts: Counter[str] = Counter()

        def read_table(path: Path):
            read_counts[path.name] += 1
            return "<", False, [dict(row) for row in bundle_rows[path.name]]

        def read_imports(path, endian, compressed, row):
            return list(outgoing[row["resource_id"]])

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in bundle_rows:
                (root / name).write_bytes(b"fixture")
            with (
                patch(
                    "research.inspect_resource_id_recursive_closure._read_bundle_header_and_table",
                    side_effect=read_table,
                ),
                patch(
                    "research.inspect_resource_id_recursive_closure._read_imports",
                    side_effect=read_imports,
                ),
                patch(
                    "research.inspect_resource_id_recursive_closure._hash_chunk",
                    side_effect=AssertionError("empty fixture resources must not hash chunks"),
                ),
            ):
                result = inspect_recursive_resource_id_closure(root, self._seed())

        summary = result["closure_summary"]
        self.assertTrue(summary["closure_complete"])
        self.assertEqual(summary["closure_depths_inspected"], 3)
        self.assertEqual(summary["new_resource_id_count_inspected"], 3)
        self.assertEqual(summary["total_visited_resource_id_count"], 4)
        self.assertEqual(summary["missing_resource_id_count"], 0)
        self.assertEqual(summary["outgoing_import_reference_count"], 4)
        self.assertEqual([row["next_layer_unique_target_ids"] for row in result["layers"]], [1, 1, 0])
        self.assertEqual(len(result["targets"]), 3)
        self.assertEqual(read_counts, Counter({"a.bndl": 2, "b.bndl": 2, "c.bndl": 2}))
        self.assertEqual(result["resource_table_index_summary"]["resource_table_passes"], 1)

    def test_max_depth_reports_pending_frontier_without_claiming_completion(self) -> None:
        bundle_rows = {
            "a.bndl": [resource(200, 0, 0x002)],
            "b.bndl": [resource(201, 0, 0x003)],
        }
        outgoing = {
            200: [imported(201, 0)],
            201: [],
        }

        def read_table(path: Path):
            return "<", False, [dict(row) for row in bundle_rows[path.name]]

        def read_imports(path, endian, compressed, row):
            return list(outgoing[row["resource_id"]])

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in bundle_rows:
                (root / name).write_bytes(b"fixture")
            with (
                patch(
                    "research.inspect_resource_id_recursive_closure._read_bundle_header_and_table",
                    side_effect=read_table,
                ),
                patch(
                    "research.inspect_resource_id_recursive_closure._read_imports",
                    side_effect=read_imports,
                ),
            ):
                result = inspect_recursive_resource_id_closure(
                    root, self._seed(), max_depth=1
                )

        summary = result["closure_summary"]
        self.assertFalse(summary["closure_complete"])
        self.assertEqual(summary["termination_reason"], "max_depth_reached")
        self.assertEqual(summary["pending_unexpanded_resource_id_count"], 1)
        self.assertEqual(result["pending_unexpanded_resource_ids"], ["0x00000000000000C9"])


    def test_unreadable_bundle_is_recorded_and_does_not_abort_closure(self) -> None:
        bundle_rows = {
            "a.bndl": [resource(200, 0, 0x002)],
            "z_bad.bndl": [],
        }
        outgoing = {200: []}

        def read_table(path: Path):
            if path.name == "z_bad.bndl":
                raise OSError("permission denied")
            return "<", False, [dict(row) for row in bundle_rows[path.name]]

        def read_imports(path, endian, compressed, row):
            return list(outgoing[row["resource_id"]])

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in bundle_rows:
                (root / name).write_bytes(b"fixture")
            with (
                patch(
                    "research.inspect_resource_id_recursive_closure._read_bundle_header_and_table",
                    side_effect=read_table,
                ),
                patch(
                    "research.inspect_resource_id_recursive_closure._read_imports",
                    side_effect=read_imports,
                ),
            ):
                result = inspect_recursive_resource_id_closure(root, self._seed())

        self.assertFalse(result["closure_summary"]["closure_complete"])
        self.assertEqual(result["resource_table_index_summary"]["bundle_or_resource_errors"], 1)
        self.assertEqual(result["bundle_scan_errors"][0]["bundle"], "z_bad.bndl")
        self.assertEqual(result["closure_summary"]["missing_resource_id_count"], 0)


if __name__ == "__main__":
    unittest.main()
