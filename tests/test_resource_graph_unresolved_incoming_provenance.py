from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from research.audit_resource_graph_unresolved_incoming_provenance import (
    audit_unresolved_target_provenance,
)

NODE = "0x0000000000000101"
UNRESOLVED = "0x0100000000000202"
UNRESOLVED_NO_EDGE = "0x0100000000000203"


def _edge(bundle: str, source: str, target: str, source_type: str = "0x106") -> dict:
    value = int(target, 16)
    return {
        "source_bundle": bundle, "source_resource_id": source,
        "source_type_id": source_type, "source_stream": 0,
        "import_index": 0, "raw_offset": 0x100, "offset": 0x100,
        "raw_offset_high_bit": False, "padding": 0,
        "target_resource_id": target, "target_low32": f"0x{value & 0xFFFFFFFF:08X}",
        "target_match_count": 1, "target_resolved_in_scan": True,
        "matched_report_uses": [],
    }


def _archive() -> dict:
    return {
        "profile": "pc-retail-resource-graph-full-incoming-edge-projection-v1",
        "read_only": True, "write_performed": False,
        "projection_summary": {
            "source_filtered_edge_count": 5,
            "graph_node_incoming_edge_count": 1,
            "unresolved_import_target_incoming_edge_count": 4,
        },
        "source_catalog_metadata": {"filters": {
            "exact_target_resource_ids": [NODE, UNRESOLVED, UNRESOLVED_NO_EDGE],
            "resource_graph_node_resource_ids": 1,
            "resource_graph_unresolved_import_target_ids": 2,
            "resource_graph_unresolved_import_target_resource_ids": [
                UNRESOLVED, UNRESOLVED_NO_EDGE
            ],
            "resource_graph_resource_ids": 3,
        }},
        "target_matches_in_scanned_bundles_by_resource_id": {
            NODE: [],
            UNRESOLVED: [
                {"bundle": "VEHICLES/VEH_123456_HI.BNDL", "resource_id": UNRESOLVED},
                {"bundle": "mods/SharedAssets/GLOBALMATERIALDICTIONARY.BNDL", "resource_id": UNRESOLVED},
            ],
        },
        "matched_resource_graph_nodes_by_resource_id": {
            NODE: [{"source_vehicle_id": 435169, "variant": "HI"}],
            UNRESOLVED: [],
        },
        "matched_unresolved_imports_by_resource_id": {
            NODE: [],
            UNRESOLVED: [
                {"source_bundle": "VEHICLES/VEH_435169_HI.BNDL", "variant": "HI"},
                {"source_bundle": "VEHICLES/VEH_435169_LO.BNDL", "variant": "LO"},
            ],
        },
        "edges": [
            _edge("VEHICLES/VEH_435169_HI.BNDL", "0x0000000000000401", NODE),
            _edge("VEHICLES/VEH_435169_HI.BNDL", "0x0000000000000402", UNRESOLVED),
            _edge("VEHICLES/VEH_123456_HI.BNDL", "0x0000000000000403", UNRESOLVED),
            _edge("mods/VEH_999999_Test/VEH_999999_HI.BNDL", "0x0000000000000404", UNRESOLVED),
            _edge("GLOBALMATERIALDICTIONARY.BNDL", "0x0000000000000405", UNRESOLVED, "0x2"),
        ],
    }


class UnresolvedIncomingProvenanceTests(unittest.TestCase):
    def test_aggregates_provenance_and_resource_table_matches(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output = root / "archive.json", root / "audit.json"
            source.write_text(json.dumps(_archive(), separators=(",", ":")), encoding="utf-8")
            result = audit_unresolved_target_provenance(source, output, expected_sha256=None)
            report = json.loads(output.read_text(encoding="utf-8"))

        self.assertEqual(result["unresolved_targets_audited"], 2)
        self.assertEqual(result["unresolved_target_edges_aggregated"], 4)
        self.assertEqual(result["unresolved_targets_with_incoming_edges"], 1)
        self.assertEqual(result["unresolved_targets_without_incoming_edges"], 1)
        self.assertEqual(result["distinct_source_resource_ids"], 4)
        self.assertEqual(result["distinct_source_bundles"], 4)
        self.assertEqual(result["targets_with_base_cross_vehicle_reference"], 1)
        self.assertEqual(result["targets_with_mod_only_cross_vehicle_reference"], 0)
        self.assertEqual(result["resource_table_copies_reported"], 2)
        self.assertEqual(result["targets_with_non_mod_resource_table_copy"], 1)
        self.assertEqual(result["targets_with_mod_only_resource_table_copies"], 0)

        target = next(x for x in report["unresolved_target_audits"] if x["resource_id"] == UNRESOLVED)
        self.assertEqual(target["incoming_edge_count"], 4)
        self.assertEqual(target["foreign_source_base_vehicle_ids"], [123456])
        self.assertEqual(target["foreign_source_mod_vehicle_ids"], [999999])
        self.assertEqual(target["incoming_reference_class"], "cross_vehicle_reference")
        self.assertEqual(target["base_game_reference_class"], "cross_vehicle_reference")
        self.assertEqual(target["target_match_copy_count"], 2)
        self.assertEqual(target["target_match_non_mod_copy_count"], 1)
        self.assertEqual(target["target_match_mod_copy_count"], 1)
        self.assertEqual(target["unresolved_import_site_count"], 2)
        self.assertTrue(target["unresolved_import_sites_available_in_projection"])

        no_edge = next(x for x in report["unresolved_target_audits"] if x["resource_id"] == UNRESOLVED_NO_EDGE)
        self.assertEqual(no_edge["incoming_edge_count"], 0)
        self.assertEqual(no_edge["base_game_reference_class"], "no_base_incoming_reference_in_filtered_catalogue")
        self.assertFalse(no_edge["target_matches_available_in_projection"])
        self.assertEqual(no_edge["target_match_copy_count"], 0)

    def test_rejects_projection_edge_count_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = _archive()
            archive["projection_summary"]["unresolved_import_target_incoming_edge_count"] = 99
            source, output = root / "archive.json", root / "audit.json"
            source.write_text(json.dumps(archive, separators=(",", ":")), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unresolved edge count does not reconcile"):
                audit_unresolved_target_provenance(source, output, expected_sha256=None)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
