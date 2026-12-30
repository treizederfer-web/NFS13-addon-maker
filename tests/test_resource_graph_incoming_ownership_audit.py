from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from research.audit_resource_graph_incoming_ownership import audit_incoming_ownership

NODE_A = "0x0000000000000101"
NODE_B = "0x0000000000000102"
NODE_C = "0x0000000000000103"
UNRESOLVED = "0x0100000000000202"


def _archive() -> dict:
    ids = [NODE_A, NODE_B, NODE_C, UNRESOLVED]
    locations = {
        NODE_A: [
            {"bundle": "VEHICLES/VEH_435169_HI.BNDL", "resource_id": NODE_A, "type_id": "0x2", "stream": 0, "resource_table_index": 1},
        ],
        NODE_B: [
            {"bundle": "VEHICLES/VEH_435169_LO.BNDL", "resource_id": NODE_B, "type_id": "0x2", "stream": 0, "resource_table_index": 2},
        ],
        UNRESOLVED: [
            {"bundle": "GLOBALMATERIALDICTIONARY.BNDL", "resource_id": UNRESOLVED, "type_id": "0x2", "stream": 0, "resource_table_index": 3},
        ],
    }
    node_uses = {
        NODE_A: [{"report": "resource-graph-v3.json", "source_vehicle_id": 435169, "variant": "HI", "schema": "Material", "depth_from_root": 2}],
        NODE_B: [{"report": "resource-graph-v3.json", "source_vehicle_id": 435169, "variant": "LO", "schema": "Texture", "depth_from_root": 3}],
    }

    def edge(bundle: str, source: str, target: str, source_type: str = "0x106", stream: int = 0) -> dict:
        value = int(target, 16)
        return {
            "source_bundle": bundle,
            "source_resource_id": source,
            "source_type_id": source_type,
            "source_stream": stream,
            "import_index": 0,
            "raw_offset": 0x100,
            "offset": 0x100,
            "raw_offset_high_bit": False,
            "padding": 0,
            "target_resource_id": target,
            "target_low32": f"0x{value & 0xFFFFFFFF:08X}",
            "target_match_count": len(locations[target]),
            "target_resolved_in_scan": True,
            "matched_report_uses": [],
        }

    edges = [
        edge("VEHICLES/VEH_435169_HI.BNDL", "0x0000000000000401", NODE_A),
        edge("VEHICLES/VEH_123456_HI.BNDL", "0x0000000000000402", NODE_A),
        edge("GLOBALMATERIALDICTIONARY.BNDL", "0x0000000000000403", NODE_A, "0x2"),
        edge("VEHICLES/VEH_435169_LO.BNDL", "0x0000000000000404", NODE_B),
        edge("mods/VEH_999999_Test/VEH_999999_HI.BNDL", "0x0000000000000405", NODE_B),
        edge("SOUND/VEHICLESOUND.BNDL", "0x0000000000000406", UNRESOLVED, "0x207"),
    ]
    return {
        "profile": "pc-retail-resource-graph-full-incoming-edge-projection-v1",
        "read_only": True,
        "write_performed": False,
        "projection_summary": {
            "source_filtered_edge_count": 6,
            "graph_node_incoming_edge_count": 5,
            "unresolved_import_target_incoming_edge_count": 1,
        },
        "source_catalog_metadata": {
            "filters": {
                "exact_target_resource_ids": ids,
                "resource_graph_node_resource_ids": 3,
                "resource_graph_unresolved_import_target_ids": 1,
                "resource_graph_unresolved_import_target_resource_ids": [UNRESOLVED],
                "resource_graph_resource_ids": 4,
            },
        },
        "target_matches_in_scanned_bundles_by_resource_id": locations,
        # Provenance tables are keyed by distinct targets actually present in
        # edges, including unresolved targets; NODE_C is a real graph node but
        # deliberately has no incoming edge and therefore no table entry.
        "matched_resource_graph_nodes_by_resource_id": {
            **node_uses,
            UNRESOLVED: [],
        },
        "matched_unresolved_imports_by_resource_id": {
            NODE_A: [],
            NODE_B: [],
            UNRESOLVED: [{"resource_id": UNRESOLVED}],
        },
        "edges": edges,
    }


class IncomingOwnershipAuditTests(unittest.TestCase):
    def test_groups_node_edges_by_target_and_source_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            input_path = root / "archive.json"
            output_path = root / "audit.json"
            input_path.write_text(json.dumps(_archive(), separators=(",", ":")), encoding="utf-8")

            result = audit_incoming_ownership(input_path, output_path, expected_sha256=None)
            audit = json.loads(output_path.read_text(encoding="utf-8"))

        self.assertEqual(result["total_source_archive_edges"], 6)
        self.assertEqual(result["graph_node_incoming_edges"], 5)
        self.assertEqual(result["unresolved_target_edges_preserved_but_not_aggregated"], 1)
        self.assertEqual(result["graph_node_targets_audited"], 3)
        self.assertEqual(result["distinct_source_resource_ids_to_graph_nodes"], 5)
        self.assertEqual(result["distinct_source_bundles_to_graph_nodes"], 5)

        target_a = next(item for item in audit["target_audits"] if item["resource_id"] == NODE_A)
        self.assertEqual(target_a["incoming_edge_count"], 3)
        self.assertEqual(target_a["foreign_source_vehicle_ids"], [123456])
        self.assertEqual(target_a["incoming_reference_class"], "cross_vehicle_reference")
        self.assertEqual(target_a["non_vehicle_bundle_incoming_edge_count"], 1)
        self.assertEqual(len(target_a["source_bundles"]), 3)

        target_b = next(item for item in audit["target_audits"] if item["resource_id"] == NODE_B)
        self.assertEqual(target_b["incoming_edge_count"], 2)
        self.assertEqual(target_b["incoming_reference_class"], "cross_vehicle_reference")
        self.assertEqual(target_b["foreign_source_base_vehicle_ids"], [])
        self.assertEqual(target_b["foreign_source_mod_vehicle_ids"], [999999])
        self.assertEqual(target_b["base_game_reference_class"], "gt_r_vehicle_sources_only")

        target_c = next(item for item in audit["target_audits"] if item["resource_id"] == NODE_C)
        self.assertEqual(target_c["incoming_edge_count"], 0)
        self.assertEqual(target_c["distinct_source_resource_count"], 0)
        self.assertEqual(target_c["incoming_reference_class"], "no_incoming_reference_in_filtered_catalogue")
        self.assertEqual(target_c["base_game_reference_class"], "no_base_incoming_reference_in_filtered_catalogue")
        self.assertEqual(target_c["graph_node_uses"], [])
        self.assertFalse(target_c["graph_node_uses_available_in_projection"])
        self.assertEqual(target_c["target_matches_in_scanned_bundles"], [])
        self.assertFalse(target_c["target_matches_available_in_projection"])

    def test_summary_separates_mod_only_cross_vehicle_sources_from_base_game(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            input_path = root / "archive.json"
            output_path = root / "audit.json"
            input_path.write_text(json.dumps(_archive(), separators=(",", ":")), encoding="utf-8")
            result = audit_incoming_ownership(input_path, output_path, expected_sha256=None)

        self.assertEqual(result["targets_with_base_cross_vehicle_reference"], 1)
        self.assertEqual(result["targets_with_mod_only_cross_vehicle_reference"], 1)
        self.assertEqual(result["distinct_base_foreign_source_vehicle_ids"], 1)
        self.assertEqual(result["distinct_mod_foreign_source_vehicle_ids"], 1)
        self.assertEqual(result["graph_node_targets_without_incoming_edges"], 1)

    def test_rejects_archive_when_projection_edge_counts_do_not_reconcile(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            value = _archive()
            value["projection_summary"]["graph_node_incoming_edge_count"] = 99
            input_path = root / "archive.json"
            output_path = root / "audit.json"
            input_path.write_text(json.dumps(value, separators=(",", ":")), encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "edge totals do not reconcile"):
                audit_incoming_ownership(input_path, output_path, expected_sha256=None)

            self.assertFalse(output_path.exists())


if __name__ == "__main__":
    unittest.main()
