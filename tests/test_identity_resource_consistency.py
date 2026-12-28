import unittest

from research.inspect_identity_consistency import inspect_identity_consistency


def make_nested():
    obj_component = {
        "resource_id": "0x01000000000003E8",
        "resource_type_id": "0x015",
        "stream": 3,
        "root_schema": "Genesys.Gen.VehicleComponent",
        "unique_id_fields": [
            {
                "resource_id": "0x01000000000003E8",
                "resource_type_id": "0x015",
                "stream": 3,
                "schema": "Genesys.Gen.VehicleComponent",
                "schema_path": ["Genesys.Gen.VehicleComponent"],
                "field_hash": "0x655D3F5F",
                "field_index": 0,
                "absolute_chunk_offset": "0x5C",
                "value": 1000,
                "is_resource_own_id": True,
            },
            {
                "schema": "Genesys.Gen.VehicleComponent",
                "schema_path": ["Genesys.Gen.VehicleComponent"],
                "field_hash": "0xABCD1234",
                "field_index": 1,
                "absolute_chunk_offset": "0x60",
                "storage_path": "inline",
                "array_index": None,
                "value": 0x2000,
                "is_resource_own_id": False,
            },
        ],
    }
    obj_physical = {
        "resource_id": "0x01000002000003E8",
        "resource_type_id": "0x015",
        "stream": 3,
        "root_schema": "Genesys.Gen.RaceCarPhysicalDefinition",
        "unique_id_fields": [
            {
                "resource_id": "0x01000002000003E8",
                "resource_type_id": "0x015",
                "stream": 3,
                "schema": "Genesys.Gen.RaceCarPhysicalDefinition",
                "schema_path": ["Genesys.Gen.RaceCarPhysicalDefinition"],
                "field_hash": "0x655D3F5F",
                "field_index": 0,
                "absolute_chunk_offset": "0x0C",
                "value": 1000,
                "is_resource_own_id": True,
            }
        ],
    }
    variant = {"objects": [obj_component, obj_physical]}
    return {
        "profile": "pc-retail-nested-unique-id-inspection-v3",
        "source_vehicle_id": 1000,
        "read_only": True,
        "write_performed": False,
        "variants": {"HI": variant, "LO": variant},
    }


def make_graph():
    nodes = [
        {
            "resource_id": "0x01000000000003E8",
            "type_id": "0x015",
            "stream": 3,
            "depth_from_root": 0,
            "schema": {"schema_name": "Genesys.Gen.VehicleComponent"},
            "own_identity_gcid_matches": [{"value": 1000}],
        },
        {
            "resource_id": "0x01000002000003E8",
            "type_id": "0x015",
            "stream": 3,
            "depth_from_root": 0,
            "schema": {"schema_name": "Genesys.Gen.RaceCarPhysicalDefinition"},
            "own_identity_gcid_matches": [{"value": 1000}],
        },
        {
            "resource_id": "0x0100000000002000",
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
        "source_vehicle_id": 1000,
        "read_only": True,
        "write_performed": False,
        "variants": {"HI": variant, "LO": variant},
    }


class IdentityResourceConsistencyTests(unittest.TestCase):
    def test_links_own_gcid_to_full_resource_ids_and_reports_non_object_nodes(self):
        result = inspect_identity_consistency(make_nested(), make_graph())
        hi = result["variants"]["HI"]
        self.assertEqual(hi["summary"]["own_identity_fields"], 2)
        self.assertEqual(hi["summary"]["own_identity_fields_matching_graph"], 2)
        self.assertEqual(hi["summary"]["graph_nodes_without_own_identity"], 1)
        self.assertTrue(result["hi_lo_consistency"]["same_own_identity_resource_ids"])

    def test_reports_embedded_uid_that_matches_graph_low32_without_authorizing_write(self):
        result = inspect_identity_consistency(make_nested(), make_graph())
        embedded = result["variants"]["HI"]["non_own_uniqueid_fields_matching_graph"]
        self.assertEqual(len(embedded), 1)
        self.assertEqual(
            embedded[0]["candidate_graph_targets"][0]["resource_id"],
            "0x0100000000002000",
        )
        self.assertEqual(result["rewrite_authority"], "none; read-only evidence inventory only")

    def test_rejects_mismatched_source_ids(self):
        nested = make_nested()
        graph = make_graph()
        graph["source_vehicle_id"] = 1001
        with self.assertRaisesRegex(ValueError, "different source IDs"):
            inspect_identity_consistency(nested, graph)

    def test_rejects_reports_not_explicitly_read_only(self):
        graph = make_graph()
        graph["write_performed"] = True
        with self.assertRaisesRegex(ValueError, "write_performed=false"):
            inspect_identity_consistency(make_nested(), graph)


if __name__ == "__main__":
    unittest.main()
