import unittest

from research.compare_identity_profiles import compare_reports


def nested_report(source_id, object_id, schema, gcid, *, source_delta=0):
    field = {
        "resource_id": object_id,
        "resource_type_id": "0x015",
        "stream": 3,
        "schema": schema,
        "field_hash": "0x655D3F5F",
        "field_index": 0,
        "value": gcid,
        "is_resource_own_id": True,
    }
    empty = {
        "objects": [{
            "resource_id": object_id,
            "resource_type_id": "0x015",
            "stream": 3,
            "root_schema": schema,
            "unique_id_fields": [field],
        }],
        "summary": {"resource_own_id_matches": 1},
    }
    return {
        "profile": "pc-retail-nested-unique-id-inspection-v3",
        "source_vehicle_id": source_id,
        "read_only": True,
        "write_performed": False,
        "variants": {"HI": empty, "LO": empty},
        "hi_lo_comparison": {"same_nested_unique_id_field_layout_and_values": True},
    }


def graph_report(source_id, physical_id, targets):
    roots = [
        {
            "label": "RaceCarPhysicalDefinition",
            "resource_id": physical_id,
            "type_id": "0x015",
            "stream": 3,
        }
    ]
    edges = [
        {
            "owner_resource_id": physical_id,
            "offset": f"0x{0x100 + index * 0x10:X}",
            "resource_id": target_id,
            "edge_kind": kind,
            "local_resource_count": 1,
            "other_variant_resource_count": 1,
            "targets": [{"type_id": type_id, "stream": 0, "schema": None}],
        }
        for index, (target_id, kind, type_id) in enumerate(targets)
    ]
    variant = {"roots": roots, "edges": edges}
    return {
        "profile": "pc-retail-typed-resource-graph-inspection-v1",
        "source_vehicle_id": source_id,
        "read_only": True,
        "write_performed": False,
        "variants": {"HI": variant, "LO": variant},
        "hi_lo_comparison": {"same_data_edge_set": True},
    }


class IdentityProfileComparisonTests(unittest.TestCase):
    def test_measures_legacy_window_without_treating_it_as_universal(self):
        source = 1000
        nested = nested_report(
            source,
            "0x01000000000003E8",
            "Genesys.Gen.VehicleComponent",
            source,
        )
        # A +9 own identity is inside the old GCID rewrite window but is not
        # one of the fixed ResourceID deltas in the legacy V4 ID map.
        for variant in ("HI", "LO"):
            obj = nested["variants"][variant]["objects"][0]
            inside_unmapped = {
                **obj["unique_id_fields"][0],
                "resource_id": "0x01000000000003F1",
                "value": source + 9,
            }
            nested["variants"][variant]["objects"].append({
                **obj,
                "resource_id": "0x01000000000003F1",
                "root_schema": "Genesys.Gen.SuspensionWheel",
                "unique_id_fields": [inside_unmapped],
            })
            outside = {
                **obj["unique_id_fields"][0],
                "resource_id": "0x0100000000005000",
                "value": 0x5000,
            }
            nested["variants"][variant]["objects"].append({
                **obj,
                "resource_id": "0x0100000000005000",
                "root_schema": "Genesys.Gen.VehiclePaint",
                "unique_id_fields": [outside],
            })

        result = compare_reports([nested])
        hi = result["vehicles"][0]["variants"]["HI"]
        self.assertEqual(hi["own_identity_entries"], 3)
        self.assertEqual(hi["inside_legacy_source_plus_0x100_window"], 2)
        self.assertEqual(hi["outside_legacy_source_plus_0x100_window"], 1)
        self.assertEqual(hi["inside_window_at_legacy_resource_map_deltas"], 1)
        self.assertEqual(hi["inside_window_outside_legacy_resource_map_deltas"], 1)
        self.assertEqual(
            hi["inside_window_own_identity_not_in_fixed_delta_set"][0]["source_delta"],
            9,
        )
        self.assertIn("Genesys.Gen.VehiclePaint", hi["by_schema"])
        self.assertFalse(result["write_performed"])

    def test_reports_physical_import_targets_without_requiring_v4_ids(self):
        source = 122682
        physical_id = "0x010000020001DF3A"
        non_v4_targets = [
            ("0x010000000007F12B", "convex_hull", "0x303"),
            ("0x010000000001F47C", "convex_hull", "0x303"),
            ("0x010000000001F47D", "convex_hull", "0x303"),
        ]
        nested = nested_report(
            source, "0x010000000001DF3A",
            "Genesys.Gen.VehicleComponent", source
        )
        graph = graph_report(source, physical_id, non_v4_targets)

        result = compare_reports([nested], [graph])
        physical = result["vehicles"][0]["physical_imports"]["HI"]
        self.assertEqual(physical["direct_import_edge_count"], 3)
        self.assertEqual(physical["direct_targets_by_type"], {"0x303": 3})
        self.assertFalse(physical["all_five_legacy_v4_children_present"])
        self.assertEqual(
            {item["resource_id"] for item in physical["direct_import_targets"]},
            {item[0] for item in non_v4_targets},
        )

    def test_rejects_resource_graph_for_wrong_vehicle(self):
        nested = nested_report(
            1000, "0x01000000000003E8", "Genesys.Gen.VehicleComponent", 1000
        )
        graph = graph_report(2000, "0x01000002000007D0", [])
        with self.assertRaisesRegex(ValueError, "different source IDs"):
            compare_reports([nested], [graph])

    def test_rejects_report_that_does_not_declare_read_only(self):
        nested = nested_report(
            1000, "0x01000000000003E8", "Genesys.Gen.VehicleComponent", 1000
        )
        nested["write_performed"] = True
        with self.assertRaisesRegex(ValueError, "write_performed=false"):
            compare_reports([nested])


if __name__ == "__main__":
    unittest.main()
