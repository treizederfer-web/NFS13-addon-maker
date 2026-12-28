import json
import struct
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from nfs13_addon_maker.bndl import Bundle, BundleError, Resource, PLATFORM_PC
from nfs13_addon_maker.genesys import TYPE_GENESYS, TYPE_OBJECT, TYPE_CONVEX_HULL, TYPE_GRAPHICS_SPEC, UNIQUE_ID_TYPE
from nfs13_addon_maker.cli import main as cli_main
from nfs13_addon_maker.retarget import (
    create_retarget_plan,
    apply_retarget_plan,
    verify_retargeted_bundle,
)
from nfs13_addon_maker.performance import resolve_performance_resources
from nfs13_addon_maker.resource_types import RESOURCE_TYPE_NAMES, resource_type_name
from research.inspect_resource_graph import inspect_pair

SOURCE_ID = 435169
TARGET_ID = 2000000100
NS_OBJECT = 0x0100000000000000
NS_PHYSICAL = 0x0100000200000000
NS_GRAPHICS_HI = 0x0101000100000000
NS_GRAPHICS_LO = 0x0102000100000000
TYPE_IDS = {
    0x2AA1: 0x0100000000002AA1,
    0x279D: 0x010000000000279D,
    0x2834: 0x0100000000002834,
    0x27D6: 0x01000000000027D6,
    0x2BAD: 0x0100000000002BAD,
}


def make_schema(schema_id: int, name: str, object_size: int, fields: list[tuple[int, int]]) -> Resource:
    fields_offset = 0x30
    name_ptr_ptr = 0x28
    name_ptr = fields_offset + len(fields) * 0x1C + 4
    import_offset = (name_ptr + len(name.encode("ascii")) + 1 + 15) & ~15
    data = bytearray(import_offset + len(fields) * 16)
    data[0] = 2
    data[1] = 7
    struct.pack_into("<H", data, 2, len(fields))
    struct.pack_into("<I", data, 0x0C, fields_offset)
    struct.pack_into("<II", data, 0x10, 0x12340000 + schema_id, schema_id)
    struct.pack_into("<I", data, 0x18, object_size)
    data[0x1F] = 2
    struct.pack_into("<I", data, 0x20, name_ptr_ptr)
    struct.pack_into("<I", data, name_ptr_ptr, name_ptr)
    data[name_ptr:name_ptr + len(name.encode("ascii"))] = name.encode("ascii")
    data[name_ptr + len(name.encode("ascii"))] = 0

    for index, (field_offset, field_type_id) in enumerate(fields):
        entry_offset = fields_offset + index * 0x1C
        struct.pack_into("<I", data, entry_offset, 0)
        struct.pack_into("<5I", data, entry_offset + 4, 0x1000 + index, 0, 0x2000 + index, 4, field_offset)
        struct.pack_into("<HBB", data, entry_offset + 0x18, 1, 4, 0)
        struct.pack_into("<QII", data, import_offset + index * 16, field_type_id, entry_offset, 0)

    return Resource(
        resource_id=TYPE_IDS[schema_id], type_id=TYPE_GENESYS, stream=0, flags=0, padding=0,
        import_offset=import_offset, import_count=len(fields),
        uncompressed_alignment=[0, 0, 0, 0], stored_alignment=[0, 0, 0, 0],
        chunks=[bytes(data), b"", b"", b""], stored_chunks=[None, None, None, None],
    )


def make_object(resource_id: int, schema_id: int, object_size: int, gcid_offset: int | None,
                gcid: int, imports: list[tuple[int, int]] = ()) -> Resource:
    body_size = (object_size + 15) & ~15
    import_offset = body_size
    data = bytearray(import_offset + (1 + len(imports)) * 16)
    struct.pack_into("<III", data, 0, 0, 0, 0xAABBCCDD)
    if gcid_offset is not None:
        struct.pack_into("<I", data, gcid_offset, gcid)
    struct.pack_into("<QII", data, import_offset, TYPE_IDS[schema_id], 0, 0)
    for index, (offset, imported_id) in enumerate(imports, start=1):
        struct.pack_into("<QII", data, import_offset + index * 16, imported_id, offset, 0)
    return Resource(
        resource_id=resource_id, type_id=TYPE_OBJECT, stream=0, flags=0, padding=0,
        import_offset=import_offset, import_count=1 + len(imports),
        uncompressed_alignment=[0, 0, 0, 0], stored_alignment=[0, 0, 0, 0],
        chunks=[bytes(data), b"", b"", b""], stored_chunks=[None, None, None, None],
    )


def make_physical_child(resource_id: int, index: int) -> Resource:
    return Resource(
        resource_id=resource_id, type_id=TYPE_OBJECT if index == 0 else TYPE_CONVEX_HULL,
        stream=0, flags=0, padding=0, import_offset=0, import_count=0,
        uncompressed_alignment=[0, 0, 0, 0], stored_alignment=[0, 0, 0, 0],
        chunks=[b"child" + bytes([index]), b"", b"", b""],
        stored_chunks=[None, None, None, None],
    )


def make_variant(
    variant: str,
    *,
    include_v4_children: bool = True,
    include_unmapped_own_camera: bool = False,
) -> Bundle:
    handling_id = NS_OBJECT | (SOURCE_ID + 23)
    child_ids = [NS_OBJECT | (SOURCE_ID + delta) for delta in range(4, 9)]
    component_id = NS_OBJECT | SOURCE_ID
    physical_id = NS_PHYSICAL | SOURCE_ID
    graphics_id = (NS_GRAPHICS_HI if variant == "HI" else NS_GRAPHICS_LO) | SOURCE_ID

    component_imports = [(0x44, handling_id)]
    resources = [
        make_schema(0x2AA1, "Genesys.Gen.VehicleComponent", 0x80, [(0x5C, UNIQUE_ID_TYPE)]),
        make_schema(0x279D, "Genesys.Gen.RaceCarPhysicalDefinition", 0x50, [(0x0C, UNIQUE_ID_TYPE)]),
        make_schema(0x2834, "Genesys.Gen.HandlingBehaviour", 0x40, [(0x0C, UNIQUE_ID_TYPE)]),
        make_schema(0x27D6, "Genesys.Gen.Engine", 0xF0, [(0xEC, UNIQUE_ID_TYPE)]),
    ]
    if include_unmapped_own_camera:
        camera_id = NS_OBJECT | (SOURCE_ID + 213)
        component_imports.insert(0, (0x0C, camera_id))
        resources.extend([
            make_schema(0x2BAD, "Genesys.Gen.VehicleCameraContainer", 0x40, [(0x0C, UNIQUE_ID_TYPE)]),
            make_object(camera_id, 0x2BAD, 0x40, 0x0C, SOURCE_ID + 213),
        ])
    resources.extend([
        make_object(component_id, 0x2AA1, 0x80, 0x5C, SOURCE_ID, component_imports),
        make_object(
            physical_id, 0x279D, 0x50, 0x0C, SOURCE_ID,
            [(0x20 + index * 4, child_id) for index, child_id in enumerate(child_ids)]
            if include_v4_children else [],
        ),
        *([make_physical_child(child_id, index) for index, child_id in enumerate(child_ids)] if include_v4_children else []),
        Resource(
            resource_id=graphics_id, type_id=TYPE_GRAPHICS_SPEC, stream=0, flags=0, padding=0,
            import_offset=0, import_count=0,
            uncompressed_alignment=[0, 0, 0, 0], stored_alignment=[0, 0, 0, 0],
            chunks=[b"graphics-spec", b"", b"", b""], stored_chunks=[None, None, None, None],
        ),
    ])
    if variant == "LO":
        engine_id = 0x010000000000BEEF
        resources.extend([
            make_object(handling_id, 0x2834, 0x40, 0x0C, SOURCE_ID + 23, [(0x28, engine_id)]),
            make_object(engine_id, 0x27D6, 0xF0, 0xEC, SOURCE_ID + 28),
        ])

    bundle = Bundle(
        version=5, platform=PLATFORM_PC, debug_offset=0,
        entry_offset=0x70, chunk_offsets=[0, 0, 0, 0], flags=1,
        root_id=0, header_extra=b"\0" * 0x40, resources=resources,
        chunk_alignments=[16, 0, 0, 0], chunk_gaps=[None, None, None, None],
    )
    return Bundle.from_bytes(bundle.to_bytes())


class RetargetProfileTests(unittest.TestCase):
    def test_physical_root_discovery_does_not_require_v4_five_child_pattern(self):
        hi = make_variant("HI", include_v4_children=False)
        lo = make_variant("LO", include_v4_children=False)

        source_id, roots = resolve_performance_resources(hi, lo)

        self.assertEqual(source_id, SOURCE_ID)
        self.assertEqual(set(roots), {"HI", "LO"})
        for variant in ("HI", "LO"):
            self.assertEqual(roots[variant].physical_definition.resource_id & 0xFFFFFFFF, SOURCE_ID)
            self.assertEqual(roots[variant].handling_resource.resource_id & 0xFFFFFFFF, SOURCE_ID + 23)
        with self.assertRaisesRegex(BundleError, "does not import all five validated child IDs"):
            create_retarget_plan(hi, lo, TARGET_ID)

    def test_synthetic_pc_replace_bundle_pair_plan_and_roundtrip(self):
        hi = make_variant("HI")
        lo = make_variant("LO")
        report, id_map, identities = create_retarget_plan(hi, lo, TARGET_ID)
        self.assertEqual(report["source_vehicle_id"], SOURCE_ID)
        self.assertEqual(report["target_vehicle_id"], TARGET_ID)
        self.assertEqual(report["bundles"]["HI"]["resource_count"], len(hi.resources))
        self.assertGreaterEqual(len(id_map), 9)
        self.assertEqual(len(report["identity_roots"]), 2)

        write_stats = apply_retarget_plan(hi, lo, id_map, identities)
        self.assertGreater(write_stats["HI"]["resource_entries_rewritten"], 0)
        self.assertGreater(write_stats["LO"]["resource_entries_rewritten"], 0)

        hi_readback = Bundle.from_bytes(hi.to_bytes())
        lo_readback = Bundle.from_bytes(lo.to_bytes())
        hi_check = verify_retargeted_bundle(hi_readback, "HI", report, id_map)
        lo_check = verify_retargeted_bundle(lo_readback, "LO", report, id_map)
        self.assertEqual(hi_check["old_import_references_remaining"], 0)
        self.assertEqual(lo_check["old_import_references_remaining"], 0)
        self.assertGreater(hi_check["gamechanger_fields_checked"], 0)
        self.assertGreater(lo_check["gamechanger_fields_checked"], hi_check["gamechanger_fields_checked"])


    def test_audits_own_gcid_updates_without_resource_row_retarget(self):
        hi = make_variant("HI", include_unmapped_own_camera=True)
        lo = make_variant("LO", include_unmapped_own_camera=True)

        report, id_map, _identities = create_retarget_plan(hi, lo, TARGET_ID)

        camera_id = NS_OBJECT | (SOURCE_ID + 213)
        self.assertNotIn(camera_id, id_map)
        audit = report["gcid_resource_linkage_audit"]
        self.assertTrue(audit["review_required_before_generic_retarget"])
        for variant in ("HI", "LO"):
            counts = audit["counts_by_variant"][variant]
            self.assertEqual(counts["own_gcid_updates_without_resource_id_retarget"], 1)
            self.assertEqual(
                counts["updates_on_resource_ids_outside_retarget_map"],
                1 if variant == "HI" else 2,
            )

        entry = audit["own_gcid_updates_without_resource_id_retarget"][0]
        self.assertEqual(entry["resource_id"], f"0x{camera_id:016X}")
        self.assertEqual(entry["old_value"], SOURCE_ID + 213)
        self.assertEqual(entry["new_value"], TARGET_ID + 213)

    def test_cli_convert_writes_complete_addon_folder_atomically(self):
        hi = make_variant("HI")
        lo = make_variant("LO")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            hi_path = root / "VEH_435169_HI.BNDL"
            lo_path = root / "VEH_435169_LO.BNDL"
            output = root / "ADDON_TEST_SKYLINE"
            hi.save(hi_path)
            lo.save(lo_path)
            stdout = StringIO()
            with redirect_stdout(stdout):
                exit_code = cli_main([
                    "convert",
                    "--hi", str(hi_path),
                    "--lo", str(lo_path),
                    "--vehicle-id", str(TARGET_ID),
                    "--manufacturer-id", "126418",
                    "--model", "Skyline 2027",
                    "--year", "2027",
                    "--output", str(output),
                ])
            self.assertEqual(exit_code, 0, stdout.getvalue())
            self.assertTrue((output / f"VEH_{TARGET_ID}_HI.BNDL").is_file())
            self.assertTrue((output / f"VEH_{TARGET_ID}_LO.BNDL").is_file())
            self.assertTrue((output / "addon.json").is_file())
            report = json.loads((output / "conversion-report.json").read_text(encoding="utf-8"))
            manifest = json.loads((output / "addon.json").read_text(encoding="utf-8"))
            self.assertTrue(report["written"])
            self.assertEqual(report["validation"]["semantic_retarget"], "PASS")
            self.assertEqual(manifest["vehicleId"], TARGET_ID)
            self.assertNotIn("manufacturerName", manifest)
            self.assertNotIn("displayStats", manifest)

            stale_file = output / "user-added-extra.txt"
            stale_file.write_text("stale", encoding="utf-8")
            stderr = StringIO()
            with redirect_stderr(stderr):
                refused = cli_main([
                    "convert",
                    "--hi", str(hi_path),
                    "--lo", str(lo_path),
                    "--vehicle-id", str(TARGET_ID),
                    "--manufacturer-id", "126418",
                    "--model", "Should Not Replace",
                    "--output", str(output),
                ])
            self.assertEqual(refused, 2)
            self.assertIn("pass --overwrite", stderr.getvalue())
            self.assertTrue(stale_file.is_file())

            updated_args = [
                "convert",
                "--hi", str(hi_path),
                "--lo", str(lo_path),
                "--vehicle-id", str(TARGET_ID),
                "--manufacturer-id", "126418",
                "--model", "Skyline 2027 Updated",
                "--year", "2027",
                "--vehicle-class", "Sports",
                "--transmission", "AWD",
                "--gear-count", "7",
                "--tire-profile", "hypercar_track",
                "--output", str(output),
                "--overwrite",
            ]
            stdout = StringIO()
            with redirect_stdout(stdout):
                replaced = cli_main(updated_args)
            self.assertEqual(replaced, 0, stdout.getvalue())
            self.assertFalse(stale_file.exists())
            updated_manifest = json.loads((output / "addon.json").read_text(encoding="utf-8"))
            updated_report = json.loads((output / "conversion-report.json").read_text(encoding="utf-8"))
            self.assertEqual(updated_manifest["model"], "Skyline 2027 Updated")
            self.assertEqual(updated_manifest["vehicleClass"], "Sports")
            self.assertEqual(updated_report["vehicle_configuration_preview"]["transmission"], "AWD")
            self.assertEqual(updated_report["vehicle_configuration_preview"]["gearCount"], 7)
            self.assertEqual(updated_report["vehicle_configuration_preview"]["tireProfile"], "hypercar_track")
            self.assertTrue(updated_report["overwrite"]["requested"])
            self.assertTrue(updated_report["overwrite"]["existing_output_replaced"])
            self.assertEqual(
                updated_report["outputs"]["HI"]["sha256"],
                report["outputs"]["HI"]["sha256"],
            )

    def test_overwrite_refuses_unmanaged_destination(self):
        hi = make_variant("HI")
        lo = make_variant("LO")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            hi_path = root / "VEH_435169_HI.BNDL"
            lo_path = root / "VEH_435169_LO.BNDL"
            output = root / "UNRELATED_FOLDER"
            hi.save(hi_path)
            lo.save(lo_path)
            output.mkdir()
            marker = output / "do-not-delete.txt"
            marker.write_text("keep", encoding="utf-8")
            stderr = StringIO()
            with redirect_stderr(stderr):
                exit_code = cli_main([
                    "convert",
                    "--hi", str(hi_path),
                    "--lo", str(lo_path),
                    "--vehicle-id", str(TARGET_ID),
                    "--manufacturer-id", "126418",
                    "--model", "Skyline 2027",
                    "--output", str(output),
                    "--overwrite",
                ])
            self.assertEqual(exit_code, 2)
            self.assertIn("Addon Maker folder containing addon.json", stderr.getvalue())
            self.assertEqual(marker.read_text(encoding="utf-8"), "keep")

    def test_rejects_overlapping_identity_windows(self):
        # The source interval is protected from accidental self-aliasing with the target.
        hi = make_variant("HI")
        lo = make_variant("LO")
        with self.assertRaises(Exception):
            create_retarget_plan(hi, lo, SOURCE_ID + 10)


if __name__ == "__main__":
    unittest.main()


class TypedResourceGraphWalkTests(unittest.TestCase):
    @staticmethod
    def _append_import(resource: Resource, target_resource_id: int, offset: int) -> None:
        chunk0 = bytearray(resource.chunks[0])
        resource.import_offset = len(chunk0)
        resource.import_count = 1
        chunk0.extend(struct.pack("<QII", target_resource_id, offset, 0))
        resource.set_chunk(0, bytes(chunk0))

    def test_graph_walk_follows_graphics_and_convex_hull_imports(self):
        hi = make_variant("HI")
        lo = make_variant("LO")
        nested_hull_id = 0x0100000200000000 | (SOURCE_ID + 5442)
        nested_graphics_id = 0x0103000100000000 | (SOURCE_ID + 7000)

        for bundle in (hi, lo):
            graphics_root = next(
                resource for resource in bundle.resources
                if resource.type_id == TYPE_GRAPHICS_SPEC
                and (resource.resource_id & 0xFFFFFFFF) == SOURCE_ID
            )
            hull = make_physical_child(nested_hull_id, 9)
            hull.type_id = TYPE_CONVEX_HULL
            nested_graphics = Resource(
                resource_id=nested_graphics_id,
                type_id=TYPE_GRAPHICS_SPEC,
                stream=0,
                flags=0,
                padding=0,
                import_offset=0,
                import_count=0,
                uncompressed_alignment=[0, 0, 0, 0],
                stored_alignment=[0, 0, 0, 0],
                chunks=[b"nested-graphics", b"", b"", b""],
                stored_chunks=[None, None, None, None],
            )
            self._append_import(graphics_root, nested_hull_id, 0x18)
            self._append_import(hull, nested_graphics_id, 0x20)
            bundle.resources.extend((hull, nested_graphics))

        report = inspect_pair(hi, lo, SOURCE_ID)
        self.assertEqual(report["profile"], "pc-retail-typed-resource-graph-inspection-v3")
        hi_nodes = {
            int(node["resource_id"], 16)
            for node in report["variants"]["HI"]["nodes"]
        }
        self.assertIn(nested_hull_id, hi_nodes)
        self.assertIn(nested_graphics_id, hi_nodes)

        hi_edges = report["variants"]["HI"]["edges"]
        self.assertTrue(any(
            edge["resource_id"] == f"0x{nested_hull_id:016X}"
            for edge in hi_edges
        ))
        self.assertTrue(any(
            edge["resource_id"] == f"0x{nested_graphics_id:016X}"
            for edge in hi_edges
        ))


    def test_graph_walk_reports_duplicate_resource_ids_across_streams(self):
        hi = make_variant("HI")
        lo = make_variant("LO")
        graphics_root = next(
            resource for resource in hi.resources
            if resource.type_id == TYPE_GRAPHICS_SPEC
            and (resource.resource_id & 0xFFFFFFFF) == SOURCE_ID
        )
        duplicate_id = 0x0100000200000000 | (SOURCE_ID + 9000)

        hull = make_physical_child(duplicate_id, 10)
        hull.type_id = TYPE_CONVEX_HULL
        hull.stream = 0
        graphics = Resource(
            resource_id=duplicate_id,
            type_id=TYPE_GRAPHICS_SPEC,
            stream=2,
            flags=0,
            padding=0,
            import_offset=0,
            import_count=0,
            uncompressed_alignment=[0, 0, 0, 0],
            stored_alignment=[0, 0, 0, 0],
            chunks=[b"same-id-other-stream", b"", b"", b""],
            stored_chunks=[None, None, None, None],
        )
        self._append_import(graphics_root, duplicate_id, 0x28)
        hi.resources.extend((hull, graphics))

        report = inspect_pair(hi, lo, SOURCE_ID)
        hi_report = report["variants"]["HI"]
        duplicate_nodes = [
            node for node in hi_report["nodes"]
            if node["resource_id"] == f"0x{duplicate_id:016X}"
        ]
        self.assertEqual({node["stream"] for node in duplicate_nodes}, {0, 2})
        self.assertEqual(hi_report["summary"]["unique_resource_ids"],
                         hi_report["summary"]["node_entries"] - 1)

        duplicate_edge = next(
            edge for edge in hi_report["edges"]
            if edge["resource_id"] == f"0x{duplicate_id:016X}"
        )
        self.assertEqual(duplicate_edge["local_resource_count"], 2)
        self.assertEqual(duplicate_edge["target_streams"], [0, 2])
        self.assertEqual(duplicate_edge["target_type_ids"], ["0x106", "0x303"])
        self.assertEqual(duplicate_edge["edge_kind"], "ambiguous_target_types")
        self.assertTrue(duplicate_edge["ambiguous_target_type"])


    def test_hi_lo_comparison_normalizes_paired_graphics_root_identity(self):
        hi = make_variant("HI")
        lo = make_variant("LO")

        # Keep the actual data-node inventory equivalent across both fixtures.
        handling_id = NS_OBJECT | (SOURCE_ID + 23)
        engine_id = 0x010000000000BEEF
        if not any(resource.resource_id == handling_id for resource in hi.resources):
            hi.resources.extend([
                make_object(handling_id, 0x2834, 0x40, 0x0C, SOURCE_ID + 23, [(0x28, engine_id)]),
                make_object(engine_id, 0x27D6, 0xF0, 0xEC, SOURCE_ID + 28),
            ])

        graphics_roots = {}
        for variant, bundle in (("HI", hi), ("LO", lo)):
            graphics_roots[variant] = next(
                resource for resource in bundle.resources
                if resource.type_id == TYPE_GRAPHICS_SPEC
                and (resource.resource_id & 0xFFFFFFFF) == SOURCE_ID
            )
            TypedResourceGraphWalkTests._append_import(
                graphics_roots[variant], 0x010000000000FFFF, 0x28
            )

        report = inspect_pair(hi, lo, SOURCE_ID)
        comparison = report["hi_lo_comparison"]
        self.assertFalse(comparison["same_resource_id_set"])
        self.assertFalse(comparison["same_data_edge_set"])
        self.assertEqual(
            comparison["paired_root_identities"],
            [{
                "label": "VehicleGraphicsSpec",
                "HI_resource_id": f"0x{(NS_GRAPHICS_HI | SOURCE_ID):016X}",
                "LO_resource_id": f"0x{(NS_GRAPHICS_LO | SOURCE_ID):016X}",
            }],
        )
        self.assertTrue(comparison["same_resource_id_set_after_root_normalization"])
        self.assertTrue(comparison["same_data_edge_set_after_root_normalization"])


    def test_hi_lo_comparison_separates_logical_edges_from_stream_placement(self):
        hi = make_variant("HI")
        lo = make_variant("LO")

        handling_id = NS_OBJECT | (SOURCE_ID + 23)
        engine_id = 0x010000000000BEEF
        if not any(resource.resource_id == handling_id for resource in hi.resources):
            hi.resources.extend([
                make_object(handling_id, 0x2834, 0x40, 0x0C, SOURCE_ID + 23, [(0x28, engine_id)]),
                make_object(engine_id, 0x27D6, 0xF0, 0xEC, SOURCE_ID + 28),
            ])

        lo_engine = next(resource for resource in lo.resources if resource.resource_id == engine_id)
        hi_engine = next(resource for resource in hi.resources if resource.resource_id == engine_id)
        hi_engine.stream = 0
        lo_engine.stream = 2

        for bundle in (hi, lo):
            graphics_root = next(
                resource for resource in bundle.resources
                if resource.type_id == TYPE_GRAPHICS_SPEC
                and (resource.resource_id & 0xFFFFFFFF) == SOURCE_ID
            )
            TypedResourceGraphWalkTests._append_import(
                graphics_root, 0x010000000000FFFF, 0x28
            )

        report = inspect_pair(hi, lo, SOURCE_ID)
        comparison = report["hi_lo_comparison"]
        self.assertTrue(comparison["same_logical_data_edge_set_after_root_normalization"])
        self.assertFalse(comparison["same_stream_aware_data_edge_set_after_root_normalization"])
        self.assertFalse(comparison["same_node_stream_placement_after_root_normalization"])
        self.assertIn(
            {
                "resource_id": f"0x{engine_id:016X}",
                "type_id": "0x015",
                "HI_streams": [0],
                "LO_streams": [2],
            },
            comparison["stream_placement_differences_after_root_normalization"],
        )


    def test_graph_walk_follows_imports_from_unlisted_data_resource_types(self):
        hi = make_variant("HI")
        lo = make_variant("LO")
        graphics_root = next(
            resource for resource in hi.resources
            if resource.type_id == TYPE_GRAPHICS_SPEC
            and (resource.resource_id & 0xFFFFFFFF) == SOURCE_ID
        )

        first_id = 0x000000000000A051
        second_id = 0x000000000000A0B0
        third_id = 0x000000000000A060

        first = make_physical_child(first_id, 11)
        first.type_id = 0x051
        second = make_physical_child(second_id, 12)
        second.type_id = 0x0B0
        third = make_physical_child(third_id, 13)
        third.type_id = 0x060

        self._append_import(first, second_id, 0x10)
        self._append_import(second, third_id, 0x20)
        self._append_import(graphics_root, first_id, 0x30)
        hi.resources.extend((first, second, third))

        report = inspect_pair(hi, lo, SOURCE_ID)
        self.assertEqual(report["profile"], "pc-retail-typed-resource-graph-inspection-v3")
        hi_report = report["variants"]["HI"]
        node_keys = {
            (node["resource_id"], node["type_id"])
            for node in hi_report["nodes"]
        }
        self.assertIn((f"0x{first_id:016X}", "0x051"), node_keys)
        self.assertIn((f"0x{second_id:016X}", "0x0B0"), node_keys)
        self.assertIn((f"0x{third_id:016X}", "0x060"), node_keys)
        type_name_by_id = {node["type_id"]: node["type_name"] for node in hi_report["nodes"]}
        self.assertEqual(type_name_by_id["0x051"], "Model")
        self.assertEqual(type_name_by_id["0x0B0"], "AnimationList")
        self.assertEqual(type_name_by_id["0x060"], "PolygonSoupList")
        self.assertFalse(any(node["type_id"] == "0x014" for node in hi_report["nodes"]))

        edges = hi_report["edges"]
        self.assertTrue(any(
            edge["owner_resource_id"] == f"0x{first_id:016X}"
            and edge["resource_id"] == f"0x{second_id:016X}"
            for edge in edges
        ))
        self.assertTrue(any(
            edge["owner_resource_id"] == f"0x{second_id:016X}"
            and edge["resource_id"] == f"0x{third_id:016X}"
            for edge in edges
        ))


class ResourceTypeNameTests(unittest.TestCase):
    def test_reference_names_cover_graphic_and_nested_asset_types(self):
        expected = {
            0x014: "GenesysType",
            0x015: "GenesysObject",
            0x051: "Model",
            0x060: "PolygonSoupList",
            0x0B0: "AnimationList",
            0x0B2: "Skeleton",
            0x0B3: "Animation",
            0x106: "VehicleGraphicsSpec",
            0x303: "ConvexHull",
        }
        for type_id, name in expected.items():
            with self.subTest(type_id=hex(type_id)):
                self.assertEqual(resource_type_name(type_id), name)
                self.assertEqual(RESOURCE_TYPE_NAMES[type_id], name)

    def test_unknown_type_uses_stable_hexadecimal_fallback(self):
        self.assertEqual(resource_type_name(0x0ABC), "Type 0xABC")

    def test_resource_graph_nodes_and_edges_include_reference_type_names(self):
        hi = make_variant("HI")
        lo = make_variant("LO")
        graphics_root = next(
            resource for resource in hi.resources
            if resource.type_id == TYPE_GRAPHICS_SPEC
            and (resource.resource_id & 0xFFFFFFFF) == SOURCE_ID
        )
        model_id = 0x000000000000A051
        unknown_id = 0x000000000000A0FE
        model = make_physical_child(model_id, 14)
        model.type_id = 0x051
        unknown = make_physical_child(unknown_id, 15)
        unknown.type_id = 0x0FE
        TypedResourceGraphWalkTests._append_import(model, unknown_id, 0x10)
        TypedResourceGraphWalkTests._append_import(graphics_root, model_id, 0x30)
        hi.resources.extend((model, unknown))

        report = inspect_pair(hi, lo, SOURCE_ID)
        hi_report = report["variants"]["HI"]
        model_node = next(
            node for node in hi_report["nodes"]
            if node["resource_id"] == f"0x{model_id:016X}"
        )
        unknown_node = next(
            node for node in hi_report["nodes"]
            if node["resource_id"] == f"0x{unknown_id:016X}"
        )
        self.assertEqual(model_node["type_name"], "Model")
        self.assertEqual(unknown_node["type_name"], "Type 0x0FE")

        edge = next(
            edge for edge in hi_report["edges"]
            if edge["owner_resource_id"] == f"0x{graphics_root.resource_id:016X}"
            and edge["resource_id"] == f"0x{model_id:016X}"
        )
        self.assertEqual(edge["target_type_names"], ["Model"])
        self.assertEqual(edge["targets"][0]["type_name"], "Model")
