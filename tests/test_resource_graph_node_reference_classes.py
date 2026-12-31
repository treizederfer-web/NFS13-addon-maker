from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from research.audit_resource_graph_node_reference_classes import audit_all_graph_node_reference_classes


def node(rid, type_id="0x005", all_class="gt_r_vehicle_sources_only",
         base_class="gt_r_vehicle_sources_only", edges=1, base_edges=0, own_edges=1,
         mod_edges=0, categories=None, uses=None, matches=None):
    if matches is None:
        matches = [] if type_id is None else [{"bundle":"VEHICLES/VEH_435169_HI.BNDL","type_id":type_id}]
    if uses is None:
        uses = [] if type_id is None else [{"variant":"HI","stream":0,"resource_type_id":type_id,"schema":None,"depth_from_root":1}]
    return {
        "resource_id":rid,"incoming_reference_class":all_class,"base_game_reference_class":base_class,
        "incoming_edge_count":edges,"base_foreign_vehicle_incoming_edge_count":base_edges,
        "base_gt_r_vehicle_incoming_edge_count":own_edges,"mod_foreign_vehicle_incoming_edge_count":mod_edges,
        "foreign_source_base_vehicle_ids":[123456] if base_edges else [],
        "foreign_source_mod_vehicle_ids":[999999] if mod_edges else [],
        "source_category_edge_counts":categories if categories is not None else ({"vehicle":edges} if edges else {}),
        "graph_node_uses":uses,"target_matches_in_scanned_bundles":matches,
    }


def source():
    return {
        "profile":"pc-retail-resource-graph-incoming-ownership-audit-v1",
        "source_archive":{"sha256":"source-sha","git_blob_sha":"source-blob"},
        "summary":{"graph_node_targets_audited":4,"targets_with_base_cross_vehicle_reference":1},
        "target_audits":[
            node("0x0000000000000007","0x007","cross_vehicle_reference","cross_vehicle_reference",
                 8,4,1,1,{"other:HAWAII":5,"vehicle":2,"mod":1},
                 [{"variant":"HI","stream":0,"resource_type_id":"0x007","schema":None,"depth_from_root":1},
                  {"variant":"LO","stream":0,"resource_type_id":"0x007","schema":None,"depth_from_root":1}],
                 [{"bundle":"VEHICLES/VEH_435169_HI.BNDL","type_id":"0x007"},
                  {"bundle":"mods/Shared/S.BNDL","type_id":"0x007"}]),
            node("0x0000000000000005","0x005","cross_vehicle_reference","gt_r_vehicle_sources_only",
                 2,0,1,1,{"vehicle":1,"mod":1},
                 matches=[{"bundle":"VEHICLES/VEH_435169_HI.BNDL","type_id":"0x005"},
                          {"bundle":"mods/VehicleA/VEH_2000000001_HI.BNDL","type_id":"0x005"}]),
            node("0x0100000000000015","0x015","gt_r_vehicle_sources_only","gt_r_vehicle_sources_only",
                 3,0,3,0,{"vehicle":3},
                 [{"variant":"HI","stream":3,"resource_type_id":"0x015","schema":"Genesys.Gen.NitrousParameters","depth_from_root":2},
                  {"variant":"LO","stream":2,"resource_type_id":"0x015","schema":"Genesys.Gen.NitrousParameters","depth_from_root":2}]),
            node("0x0100000000000000",None,"no_incoming_reference_in_filtered_catalogue",
                 "no_base_incoming_reference_in_filtered_catalogue",0,0,0,0,{},[],[]),
        ],
    }


class GraphNodeReferenceClassesTests(unittest.TestCase):
    def test_classifies_all_reference_buckets_and_asset_candidates(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); src=root/"input.json"; out=root/"output.json"
            src.write_text(json.dumps(source()),encoding="utf-8")
            result=audit_all_graph_node_reference_classes(src,out)
            report=json.loads(out.read_text(encoding="utf-8")); size=out.stat().st_size
        summary=report["summary"]
        self.assertEqual(summary["graph_node_count"],4)
        self.assertEqual(summary["ownership_evidence_buckets"],{
            "base_game_cross_vehicle":1,"mod_only_cross_vehicle":1,
            "gt_r_vehicle_sources_only":1,"root_or_no_incoming_reference":1})
        self.assertEqual(summary["vehicle_asset_type_candidate_count"],1)
        self.assertEqual(summary["hi_lo_stream_pairs"],{
            "HI:0|LO:0":1,"HI:0|LO:?":1,"HI:?|LO:?":1,"HI:3|LO:2":1})
        nodes={x["resource_id"]:x for x in report["graph_node_audits"]}
        self.assertEqual(nodes["0x0000000000000005"]["ownership_evidence_bucket"],"mod_only_cross_vehicle")
        self.assertEqual(nodes["0x0000000000000005"]["target_mod_resource_table_copy_count"],1)
        self.assertEqual(nodes["0x0100000000000015"]["hi_lo_stream_relation"],"different")
        self.assertEqual(summary["types"]["0x005"]["ownership_evidence_buckets"],{"mod_only_cross_vehicle":1})
        self.assertEqual(result["bytes"],size)

    def test_rejects_duplicate_resource_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); src=root/"input.json"; out=root/"output.json"; data=source()
            data["target_audits"].append(data["target_audits"][0])
            data["summary"]["graph_node_targets_audited"]=5
            src.write_text(json.dumps(data),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"duplicate full ResourceIDs"):
                audit_all_graph_node_reference_classes(src,out)
            self.assertFalse(out.exists())

    def test_rejects_cross_vehicle_count_mismatch(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); src=root/"input.json"; out=root/"output.json"; data=source()
            data["summary"]["targets_with_base_cross_vehicle_reference"]=99
            src.write_text(json.dumps(data),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"base cross-vehicle class count"):
                audit_all_graph_node_reference_classes(src,out)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
