from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from research.project_resource_graph_full_import_edges import (
    project_full_import_catalogue,
)


NODE_ID = "0x0000000000000101"
UNRESOLVED_ID = "0x0100000000000202"


def _location(bundle: str, resource_id: str, index: int, type_id: str) -> dict:
    return {
        "bundle": bundle,
        "resource_id": resource_id,
        "type_id": type_id,
        "stream": 0,
        "resource_table_index": index,
    }


def _edge(
    source_bundle: str,
    source_resource_id: str,
    target_resource_id: str,
    matches: list[dict],
    *,
    graph_uses: list[dict] | None = None,
    unresolved_uses: list[dict] | None = None,
    import_index: int = 0,
) -> dict:
    target_low32 = int(target_resource_id, 16) & 0xFFFFFFFF
    return {
        "source_bundle": source_bundle,
        "source_resource_id": source_resource_id,
        "source_type_id": "0x2",
        "source_stream": 0,
        "import_index": import_index,
        "raw_offset": 0x100 + import_index * 16,
        "offset": 0x100 + import_index * 16,
        "raw_offset_high_bit": False,
        "padding": 0,
        "target_resource_id": target_resource_id,
        "target_low32": f"0x{target_low32:08X}",
        "target_matches_in_scanned_bundles": matches,
        "target_match_count": len(matches),
        "target_resolved_in_scan": bool(matches),
        "matched_report_uses": [],
        "matched_resource_graph_nodes": graph_uses or [],
        "matched_unresolved_resource_graph_imports": unresolved_uses or [],
    }


def _raw_catalogue() -> dict:
    node_match = [_location("VEHICLES/VEH_435169_HI.BNDL", NODE_ID, 4, "0x2")]
    unresolved_match = [_location("GLOBALMATERIALDICTIONARY.BNDL", UNRESOLVED_ID, 8, "0x2")]
    graph_use = [{
        "report": "resource-graph-v3.json",
        "source_vehicle_id": 435169,
        "variant": "HI",
        "resource_type_id": "0x2",
        "stream": 0,
        "schema": "Material",
        "depth_from_root": 2,
    }]
    unresolved_use = [{
        "report": "resource-graph-v3.json",
        "source_vehicle_id": 435169,
        "variant": "HI",
        "owner_resource_id": "0x0100000000000303",
        "owner_type_id": "0x106",
        "owner_stream": 0,
        "owner_schema": "VehicleGraphicsSpec",
        "offset": "0x44",
        "present_in_other_variant": False,
        "other_variant_types": [],
        "other_variant_type_names": [],
    }]
    return {
        "profile": "pc-retail-bndl-import-reference-catalog-v1",
        "read_only": True,
        "write_performed": False,
        "scan_method": "synthetic fixture",
        "warning": "synthetic fixture only",
        "bndl_root": "C:/game",
        "discovered_bundle_paths": ["VEHICLES/VEH_435169_HI.BNDL", "GLOBALMATERIALDICTIONARY.BNDL"],
        "source_reports": [],
        "source_resource_graph_reports": ["resource-graph-v3.json"],
        "resource_graph_unresolved_import_target_provenance": [{
            "resource_id": UNRESOLVED_ID,
            "uses": unresolved_use,
        }],
        "resource_graph_unresolved_import_target_matches": [{
            "resource_id": UNRESOLVED_ID,
            "matches": unresolved_match,
        }],
        "filters": {
            "unique_id_low32_values": 0,
            "resource_graph_resource_ids": 2,
            "resource_graph_node_resource_ids": 1,
            "resource_graph_unresolved_import_target_ids": 1,
            "resource_graph_unresolved_import_target_resource_ids": [UNRESOLVED_ID],
            "source_type_ids": [],
            "exact_target_resource_ids": [NODE_ID, UNRESOLVED_ID],
        },
        "summary": {
            "bundle_files_found": 2,
            "bundle_files_scanned": 2,
            "bundle_files_skipped_non_pc": 0,
            "resource_table_entries_scanned": 12,
            "resources_with_imports_scanned": 3,
            "resources_with_nonempty_import_tables": 3,
            "filtered_import_edges": 3,
            "edges_resolved_in_scanned_root": 3,
            "edges_unresolved_in_scanned_root": 0,
            "edges_with_multiple_target_candidates": 0,
            "resource_graph_unresolved_import_target_ids": 1,
            "resource_graph_unresolved_targets_with_import_edges": 1,
            "resource_graph_unresolved_targets_found_in_resource_tables": 1,
            "resource_graph_unresolved_targets_missing_from_resource_tables": 0,
            "bundle_or_resource_errors": 0,
        },
        "errors": [],
        "edges": [
            _edge(
                "VEHICLES/VEH_100_HI.BNDL",
                "0x0000000000000401",
                NODE_ID,
                node_match,
                graph_uses=graph_use,
                import_index=0,
            ),
            _edge(
                "VEHICLES/VEH_200_HI.BNDL",
                "0x0000000000000402",
                NODE_ID,
                node_match,
                graph_uses=graph_use,
                import_index=1,
            ),
            _edge(
                "GLOBALMATERIALDICTIONARY.BNDL",
                "0x0000000000000403",
                UNRESOLVED_ID,
                unresolved_match,
                unresolved_uses=unresolved_use,
                import_index=2,
            ),
        ],
    }


class FullIncomingEdgeProjectionTests(unittest.TestCase):
    def _write_input(self, root: Path, value: dict) -> Path:
        path = root / "raw-catalogue.json"
        path.write_text(json.dumps(value, separators=(",", ":")), encoding="utf-8")
        return path

    def test_cli_runs_from_working_directory_outside_repository(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            working_dir = Path(temp)
            input_path = self._write_input(working_dir, _raw_catalogue())
            output_path = working_dir / "projection.json"
            script_path = (
                Path(__file__).resolve().parents[1]
                / "research"
                / "project_resource_graph_full_import_edges.py"
            )

            completed = subprocess.run(
                [
                    sys.executable,
                    str(script_path),
                    "--input-catalog",
                    str(input_path),
                    "--output",
                    str(output_path),
                ],
                cwd=working_dir,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(
                completed.returncode,
                0,
                msg=f"CLI failed from an external cwd:\\n{completed.stdout}\\n{completed.stderr}",
            )
            self.assertIn("Full filtered edges preserved: 3", completed.stdout)
            self.assertTrue(output_path.is_file())

    def test_preserves_every_edge_and_deduplicates_target_provenance(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            value = _raw_catalogue()
            input_path = self._write_input(root, value)
            before = hashlib.sha256(input_path.read_bytes()).hexdigest()
            output_path = root / "projection.json"

            result = project_full_import_catalogue(input_path, output_path)
            after = hashlib.sha256(input_path.read_bytes()).hexdigest()
            projection = json.loads(output_path.read_text(encoding="utf-8"))

        self.assertEqual(before, after, "input catalogue must remain unchanged")
        self.assertEqual(result["source_filtered_edge_count"], 3)
        self.assertEqual(result["graph_node_incoming_edge_count"], 2)
        self.assertEqual(result["unresolved_import_target_incoming_edge_count"], 1)
        self.assertEqual(result["distinct_edge_target_resource_ids"], 2)
        self.assertEqual(projection["profile"], "pc-retail-resource-graph-full-incoming-edge-projection-v1")
        self.assertTrue(projection["read_only"])
        self.assertFalse(projection["write_performed"])
        self.assertEqual(len(projection["edges"]), 3)

        node_edges = [edge for edge in projection["edges"] if edge["target_resource_id"] == NODE_ID]
        self.assertEqual(len(node_edges), 2)
        self.assertEqual(node_edges[0]["source_resource_id"], "0x0000000000000401")
        self.assertEqual(node_edges[0]["raw_offset"], 0x100)
        self.assertEqual(node_edges[1]["offset"], 0x110)
        self.assertNotIn("target_matches_in_scanned_bundles", node_edges[0])

        self.assertEqual(
            len(projection["target_matches_in_scanned_bundles_by_resource_id"][NODE_ID]),
            1,
        )
        self.assertEqual(
            len(projection["matched_resource_graph_nodes_by_resource_id"][NODE_ID]),
            1,
        )
        self.assertEqual(
            len(projection["matched_unresolved_imports_by_resource_id"][UNRESOLVED_ID]),
            1,
        )
        self.assertEqual(
            projection["source_catalog_metadata"]["summary"]["filtered_import_edges"],
            3,
        )

    def test_rejects_inconsistent_repeated_target_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            value = _raw_catalogue()
            value["edges"][1]["target_matches_in_scanned_bundles"] = []
            value["edges"][1]["target_match_count"] = 0
            value["edges"][1]["target_resolved_in_scan"] = False
            input_path = self._write_input(root, value)
            output_path = root / "projection.json"

            with self.assertRaisesRegex(ValueError, "target matches changed"):
                project_full_import_catalogue(input_path, output_path)

            self.assertFalse(output_path.exists())

    def test_rejects_out_of_graph_edge_target(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            value = _raw_catalogue()
            value["edges"][0]["target_resource_id"] = "0x0000000000000999"
            value["edges"][0]["target_low32"] = "0x00000999"
            input_path = self._write_input(root, value)
            output_path = root / "projection.json"

            with self.assertRaisesRegex(ValueError, "outside exact ResourceGraph"):
                project_full_import_catalogue(input_path, output_path)

            self.assertFalse(output_path.exists())

    def test_rejects_scanned_bundle_count_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            value = _raw_catalogue()
            value["summary"]["bundle_files_scanned"] = 1
            input_path = self._write_input(root, value)
            output_path = root / "projection.json"

            with self.assertRaisesRegex(ValueError, "did not scan every"):
                project_full_import_catalogue(input_path, output_path)

            self.assertFalse(output_path.exists())


if __name__ == "__main__":
    unittest.main()
