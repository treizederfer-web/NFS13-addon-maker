import unittest

from research.classify_identity_imports import classify_identity_imports


SOURCE_ID = 122682
COMPONENT = "0x010000000001DF3A"
PHYSICAL = "0x010000020001DF3A"
HULL = "0x010000000007F12B"


def make_graph():
    nodes = [
        {
            "resource_id": COMPONENT,
            "type_id": "0x015",
            "stream": 3,
            "depth_from_root": 0,
            "schema": {"schema_name": "Genesys.Gen.VehicleComponent"},
            "own_identity_gcid_matches": [{
                "value": SOURCE_ID,
                "field_hash": "0x655D3F5F",
                "field_index": 10,
                "field_offset": "0x5C",
            }],
        },
        {
            "resource_id": PHYSICAL,
            "type_id": "0x015",
            "stream": 3,
            "depth_from_root": 0,
            "schema": {"schema_name": "Genesys.Gen.RaceCarPhysicalDefinition"},
            "own_identity_gcid_matches": [{
                "value": SOURCE_ID,
                "field_hash": "0x655D3F5F",
                "field_index": 0,
                "field_offset": "0xC",
            }],
        },
        {
            "resource_id": HULL,
            "type_id": "0x303",
            "stream": 0,
            "depth_from_root": 1,
            "schema": None,
            "own_identity_gcid_matches": [],
        },
    ]
    variant = {"nodes": nodes}
    return {
        "profile": "pc-retail-typed-resource-graph-inspection-v1",
        "source_vehicle_id": SOURCE_ID,
        "read_only": True,
        "write_performed": False,
        "variants": {"HI": variant, "LO": variant},
    }


def make_edge(target, bundle, source_resource="0x010000000000AAAA", offset="0x10"):
    return {
        "source_bundle": bundle,
        "source_resource_id": source_resource,
        "source_type_id": "0x015",
        "source_stream": 3,
        "import_index": 0,
        "offset": int(offset, 16),
        "raw_offset": int(offset, 16),
        "raw_offset_high_bit": True,
        "target_resource_id": target,
        "target_matches_in_scanned_bundles": [
            {"bundle": "VEHICLES/VEH_122682_HI.BNDL", "type_id": "0x15", "stream": 3}
        ],
    }


def make_import_catalog(edges):
    return {
        "profile": "pc-retail-bndl-import-reference-catalog-v1",
        "read_only": True,
        "filters": {
            "exact_target_resource_ids": [COMPONENT, PHYSICAL, HULL],
            "unique_id_low32_values": 0,
            "source_type_ids": [],
        },
        "summary": {"bundle_or_resource_errors": 0},
        "edges": edges,
    }


class IdentityImportClassificationTests(unittest.TestCase):
    def test_classifies_source_other_vehicle_and_mod_importers_by_exact_id(self):
        edges = [
            make_edge(COMPONENT, "VEHICLES/VEH_122682_HI.BNDL"),
            make_edge(COMPONENT, "VEHICLES/VEH_435169_LO.BNDL"),
            # Even a same-basename HI file under mods is still a mod owner.
            make_edge(COMPONENT, "mods/TestAddon/VEH_122682_HI.BNDL"),
            make_edge(HULL, "HAWAII/SURFACELIST.BNDL"),
        ]
        result = classify_identity_imports(make_graph(), make_import_catalog(edges))
        resources = {item["resource_id"]: item for item in result["resources"]}

        component = resources[COMPONENT]
        self.assertEqual(
            component["incoming_edges_by_source_category"],
            {"source_pair": 1, "other_vehicle": 1, "mods": 1, "other_game_bndl": 0},
        )
        self.assertEqual(
            component["classification"],
            "incoming_reference_from_other_game_bndl_observed",
        )

        hull = resources[HULL]
        self.assertEqual(
            hull["incoming_edges_by_source_category"]["other_game_bndl"], 1
        )
        self.assertEqual(
            hull["classification"],
            "incoming_reference_from_other_game_bndl_observed",
        )

        self.assertEqual(
            resources[PHYSICAL]["classification"],
            "no_incoming_bndl_import_observed",
        )
        self.assertFalse(result["write_performed"])

    def test_exact_full_resource_id_does_not_merge_other_namespace_same_low32(self):
        same_low32_other_namespace = "0x010100000001DF3A"
        catalog = make_import_catalog([
            make_edge(same_low32_other_namespace, "VEHICLES/VEH_435169_HI.BNDL")
        ])
        result = classify_identity_imports(make_graph(), catalog)
        component = next(x for x in result["resources"] if x["resource_id"] == COMPONENT)
        self.assertEqual(component["incoming_import_edge_count"], 0)

    def test_rejects_incomplete_exact_target_coverage(self):
        catalog = make_import_catalog([])
        catalog["filters"]["exact_target_resource_ids"] = [COMPONENT]
        with self.assertRaisesRegex(ValueError, "did not include every exact graph ResourceID"):
            classify_identity_imports(make_graph(), catalog)

    def test_rejects_global_scan_with_errors(self):
        catalog = make_import_catalog([])
        catalog["summary"]["bundle_or_resource_errors"] = 1
        with self.assertRaisesRegex(ValueError, "scan errors"):
            classify_identity_imports(make_graph(), catalog)

    def test_accepts_v3_graph_with_distinct_hi_lo_node_sets(self):
        hi_only = "0x010000020006A3E1"
        lo_only = "0x010200010006A3E1"
        graph = {
            "profile": "pc-retail-typed-resource-graph-inspection-v3",
            "source_vehicle_id": 435169,
            "read_only": True,
            "write_performed": False,
            "variants": {
                "HI": {"nodes": [{
                    "resource_id": hi_only,
                    "type_id": "0x015",
                    "stream": 3,
                    "depth_from_root": 0,
                    "schema": {"schema_name": "Genesys.Gen.RaceCarPhysicalDefinition"},
                    "own_identity_gcid_matches": [{
                        "value": 435169,
                        "field_hash": "0x655D3F5F",
                        "field_index": 0,
                        "field_offset": "0x0C",
                    }],
                }]},
                "LO": {"nodes": [{
                    "resource_id": lo_only,
                    "type_id": "0x106",
                    "stream": 0,
                    "depth_from_root": 0,
                    "schema": None,
                    "own_identity_gcid_matches": [],
                }]},
            },
        }
        catalog = {
            "profile": "pc-retail-bndl-import-reference-catalog-v1",
            "read_only": True,
            "filters": {
                "exact_target_resource_ids": [hi_only, lo_only],
                "unique_id_low32_values": 0,
                "source_type_ids": [],
            },
            "summary": {"bundle_or_resource_errors": 0},
            "edges": [
                make_edge(hi_only, "VEHICLES/VEH_435169_HI.BNDL"),
                make_edge(lo_only, "VEHICLES/VEH_122682_LO.BNDL"),
            ],
        }
        result = classify_identity_imports(graph, catalog)
        resources = {item["resource_id"]: item for item in result["resources"]}
        self.assertEqual(set(resources), {hi_only, lo_only})
        self.assertEqual(resources[hi_only]["variants"], ["HI"])
        self.assertEqual(resources[lo_only]["variants"], ["LO"])
        self.assertEqual(resources[hi_only]["streams_by_variant"], {"HI": [3]})
        self.assertEqual(resources[lo_only]["streams_by_variant"], {"LO": [0]})
        self.assertEqual(
            resources[hi_only]["classification"],
            "source_pair_imports_only_in_scanned_root",
        )
        self.assertEqual(
            resources[lo_only]["classification"],
            "incoming_reference_from_other_game_bndl_observed",
        )

    def test_rejects_graph_that_is_not_read_only(self):
        graph = make_graph()
        graph["write_performed"] = True
        with self.assertRaisesRegex(ValueError, "write_performed=false"):
            classify_identity_imports(graph, make_import_catalog([]))


if __name__ == "__main__":
    unittest.main()
