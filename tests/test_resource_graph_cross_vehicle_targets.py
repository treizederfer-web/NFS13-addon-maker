from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from research.audit_resource_graph_cross_vehicle_targets import (
    audit_cross_vehicle_graph_nodes,
)


def _target(
    rid: str,
    type_id: str,
    *,
    reference_class: str = "cross_vehicle_reference",
    edges: int = 0,
    base_cross: int = 0,
    own: int = 0,
    mods: int = 0,
    categories: dict | None = None,
    bundles: list | None = None,
    schemas: list | None = None,
) -> dict:
    match_path = f"VEHICLES/VEH_{435169 if type_id == '0x15' else 123456}_HI.BNDL"
    matches = [{"bundle": match_path, "type_id": type_id}]
    if type_id == "0x07":
        matches.append({"bundle": "mods/Shared/SHARED.BNDL", "type_id": type_id})
    uses = [{
        "variant": "HI", "stream": 0, "schema": None,
        "resource_type_id": type_id, "depth_from_root": 1,
    }]
    if schemas:
        uses[0]["schema"] = schemas[0]
    return {
        "resource_id": rid,
        "base_game_reference_class": reference_class,
        "incoming_edge_count": edges,
        "base_foreign_vehicle_incoming_edge_count": base_cross,
        "base_gt_r_vehicle_incoming_edge_count": own,
        "mod_foreign_vehicle_incoming_edge_count": mods,
        "foreign_source_base_vehicle_ids": [123456] if base_cross else [],
        "foreign_source_mod_vehicle_ids": [999999] if mods else [],
        "source_category_edge_counts": categories if categories is not None else {"vehicle": edges},
        "graph_node_uses": uses,
        "target_matches_in_scanned_bundles": matches,
        "source_bundles": bundles if bundles is not None else [{
            "bundle": "VEHICLES/VEH_123456_HI.BNDL",
            "category": "vehicle",
            "incoming_edge_count": edges,
            "source_type_edge_counts": {"0x2": edges},
        }],
    }


def _source() -> dict:
    return {
        "profile": "pc-retail-resource-graph-incoming-ownership-audit-v1",
        "source_archive": {
            "sha256": "source-sha", "git_blob_sha": "source-archive-blob",
        },
        "summary": {
            "graph_node_targets_audited": 241,
            "targets_with_base_cross_vehicle_reference": 3,
        },
        "target_audits": [
            _target(
                "0x0000000000000007", "0x07", edges=8, base_cross=4, own=1, mods=1,
                categories={"other:HAWAII": 5, "vehicle": 2, "mod": 1},
                bundles=[
                    {"bundle": "HAWAII/TRK_UNIT1.BNDL", "category": "other:HAWAII",
                     "incoming_edge_count": 5, "source_type_edge_counts": {"0x2": 5}},
                    {"bundle": "VEHICLES/VEH_123456_HI.BNDL", "category": "vehicle",
                     "incoming_edge_count": 2, "source_type_edge_counts": {"0x2": 2}},
                    {"bundle": "mods/VEH_999999_HI.BNDL", "category": "mod",
                     "incoming_edge_count": 1, "source_type_edge_counts": {"0x2": 1}},
                ],
            ),
            _target(
                "0x0100000000000015", "0x15", edges=3, base_cross=2, own=1,
                schemas=["Genesys.Gen.NitrousParameters"],
                bundles=[{
                    "bundle": "VEHICLES/VEH_123456_HI.BNDL", "category": "vehicle",
                    "incoming_edge_count": 3, "source_type_edge_counts": {"0x15": 3},
                }],
            ),
            _target(
                "0x0100000000000002", "0x02", edges=2, base_cross=2,
                bundles=[{
                    "bundle": "VEHICLES/VEH_123456_LO.BNDL", "category": "vehicle",
                    "incoming_edge_count": 2, "source_type_edge_counts": {"0x5": 2},
                }],
            ),
            _target(
                "0x0100000000000003", "0x03", reference_class="gt_r_vehicle_sources_only",
                edges=1,
            ),
        ] + [
            {"base_game_reference_class": "gt_r_vehicle_sources_only"}
            for _ in range(237)
        ],
    }


class CrossVehicleGraphAuditTests(unittest.TestCase):
    def test_summarizes_cross_vehicle_type_schema_and_sampler_edges(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output = root / "input.json", root / "output.json"
            source.write_text(json.dumps(_source()), encoding="utf-8")
            result = audit_cross_vehicle_graph_nodes(source, output)
            report = json.loads(output.read_text(encoding="utf-8"))
            output_size = output.stat().st_size

        summary = report["summary"]
        self.assertEqual(summary["base_cross_vehicle_targets_audited"], 3)
        self.assertEqual(summary["targets_by_bndl_type_id"], {
            "0x02": 1, "0x07": 1, "0x15": 1
        })
        self.assertEqual(summary["incoming_edges_to_cross_vehicle_targets"], 13)
        self.assertEqual(summary["sampler_state_incoming_edge_count"], 8)
        self.assertEqual(summary["sampler_state_hawaii_track_incoming_edges"], 5)
        self.assertAlmostEqual(summary["sampler_state_share_of_cross_vehicle_target_edges"], 8 / 13, places=5)
        self.assertEqual(summary["incoming_edges_by_source_resource_type_id"], {
            "0x02": 8, "0x05": 2, "0x15": 3
        })
        self.assertEqual(
            report["genesys_resource_graph_schema_summaries"]["Genesys.Gen.NitrousParameters"]["target_count"],
            1,
        )
        sampler = report["cross_vehicle_target_audits"][1]
        self.assertEqual(sampler["target_type_id"], "0x07")
        self.assertEqual(sampler["target_resource_table_copy_count"], 2)
        self.assertEqual(sampler["target_non_mod_resource_table_copy_count"], 1)
        self.assertEqual(sampler["target_mod_resource_table_copy_count"], 1)
        self.assertEqual(result["bytes"], output_size)

    def test_rejects_non_reconciling_source_categories(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output = root / "input.json", root / "output.json"
            data = _source()
            data["target_audits"][0]["source_category_edge_counts"]["other:HAWAII"] = 4
            source.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "source-category counts do not reconcile"):
                audit_cross_vehicle_graph_nodes(source, output)
            self.assertFalse(output.exists())

    def test_rejects_more_than_one_target_type(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output = root / "input.json", root / "output.json"
            data = _source()
            data["target_audits"][0]["target_matches_in_scanned_bundles"].append({
                "bundle": "SHARED.BNDL", "type_id": "0x05"
            })
            source.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "distinct/known target BNDL types"):
                audit_cross_vehicle_graph_nodes(source, output)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
