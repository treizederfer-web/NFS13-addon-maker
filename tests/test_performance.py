import struct
import unittest
from types import SimpleNamespace

from nfs13_addon_maker.bndl import BundleError, Resource
from nfs13_addon_maker.cli import build_parser
from nfs13_addon_maker.genesys import FieldSchema, TypeDatabase, TypeSchema, TYPE_OBJECT
from nfs13_addon_maker.manifest import build_addon_manifest
from nfs13_addon_maker.performance import (
    VehicleConfigurationSpec,
    VehiclePerformanceSpec,
    build_torque_knots,
    preview_custom_performance,
    _sample_curve,
    _inspect_physical_mass,
    HASH_PHYSICAL_DEFINITION, HASH_RIGID_BODIES, HASH_RIGID_BODIES_COUNT,
    HASH_MAIN_RIGID_BODY_INDEX, HASH_RIGID_BODY_MASS, SCHEMA_RACE_PHYSICAL,
    _locate_handling_nodes, SCHEMA_HANDLING, SCHEMA_ENGINE, SCHEMA_AERO, SCHEMA_POWER_CURVE,
    _resolve_inline_xy, _torque_sample_positions, _hermite_value_and_slope,
    write_custom_performance, HASH_POINT_XY, _resolve_torque_curve_bases,
    _validate_torque_curve_field, _validate_nested_struct_field,
    read_custom_performance_from_layout, _read_inline_float2_field,
)


class PerformanceModelTests(unittest.TestCase):

    def test_schema_declared_inline_float2_array_is_read_as_two_float32_values(self):
        parent_schema = SimpleNamespace(size=0x40)
        count_field = FieldSchema(
            type_id=0, type_hash=0, count_pointer=0, name_hash=0x1111,
            size=1, offset=0x20, count=0, alignment=1, flags=0, index=1,
        )
        array_field = FieldSchema(
            type_id=0, type_hash=0, count_pointer=0x1C, name_hash=HASH_POINT_XY,
            size=4, offset=0x10, count=0, alignment=4, flags=0x02, index=0,
        )
        type_db = SimpleNamespace(
            resolve_array_count_field=lambda _schema, _field: count_field
        )
        data = bytearray(0x40)
        data[0x20] = 2
        struct.pack_into("<2f", data, 0x10, 1234.5, 456.25)

        pair = _read_inline_float2_field(
            type_db, parent_schema, bytes(data), 0, array_field, "<", "fixture.XY"
        )
        self.assertEqual(pair, (1234.5, 456.25))

    def test_schema_declared_inline_float2_array_refuses_wrong_count(self):
        parent_schema = SimpleNamespace(size=0x40)
        count_field = FieldSchema(
            type_id=0, type_hash=0, count_pointer=0, name_hash=0x1111,
            size=1, offset=0x20, count=0, alignment=1, flags=0, index=1,
        )
        array_field = FieldSchema(
            type_id=0, type_hash=0, count_pointer=0x1C, name_hash=HASH_POINT_XY,
            size=4, offset=0x10, count=0, alignment=4, flags=0x02, index=0,
        )
        type_db = SimpleNamespace(
            resolve_array_count_field=lambda _schema, _field: count_field
        )
        data = bytearray(0x40)
        data[0x20] = 3

        with self.assertRaisesRegex(BundleError, "expected exactly two"):
            _read_inline_float2_field(
                type_db, parent_schema, bytes(data), 0, array_field, "<", "fixture.XY"
            )


    def test_read_only_performance_fallback_derives_all_seven_ui_fields(self):
        layout = {
            "variants": {
                "HI": {
                    "power_curve_scalars": {
                        "redline_rpm": {"value": 7000.0},
                        "peak_torque_rpm": {"value": 3000.0},
                        "peak_torque_nm": {"value": 300.0},
                    },
                    "torque_points_raw": [
                        {
                            "parent_xy_float2": [1000.0, 200.0],
                            "tangent_in_xy_float2": [1000.0, 0.0],
                            "tangent_out_xy_float2": [1000.0, 0.0],
                        },
                        {
                            "parent_xy_float2": [3000.0, 300.0],
                            "tangent_in_xy_float2": [2000.0, 0.0],
                            "tangent_out_xy_float2": [2000.0, 0.0],
                        },
                        {
                            "parent_xy_float2": [7000.0, 200.0],
                            "tangent_in_xy_float2": [4000.0, 0.0],
                            "tangent_out_xy_float2": [4000.0, 0.0],
                        },
                    ],
                    "physical_mass_layout": {"total_mass_kg": 1650.0},
                    "aerodynamic": {
                        "design_top_speed_mph": 200.0,
                        "boost_top_speed_mph": 230.0,
                    },
                }
            }
        }

        values = read_custom_performance_from_layout(layout, variant="HI")

        self.assertEqual(values["peak_torque_nm"], 300.0)
        self.assertEqual(values["peak_torque_rpm"], 3000)
        self.assertEqual(values["redline_rpm"], 7000)
        self.assertEqual(values["mass_kg"], 1650.0)
        self.assertEqual(values["top_speed_kmh"], 321.9)
        self.assertGreater(values["power_hp"], 0)
        self.assertGreaterEqual(values["peak_power_rpm"], 3000)
        self.assertLessEqual(values["peak_power_rpm"], 7000)

    def test_read_only_performance_fallback_rejects_missing_hi_values(self):
        with self.assertRaisesRegex(BundleError, "has no LO variant"):
            read_custom_performance_from_layout({"variants": {}}, variant="LO")

    def test_torque_point_resolver_follows_pointer_array_of_pointers(self):
        data = bytearray(0x200)
        field = FieldSchema(0, 0, 0, 1, 0x20, 0, 1, 4, 0x19, 0)
        point_schema = SimpleNamespace(size=0x20, alignment_log2=2)
        struct.pack_into("<I", data, 0x10, 0x40)
        struct.pack_into("<III", data, 0x40, 0xA0, 0xC0, 0xE0)

        array_pointer, point_bases, entry_offsets = _resolve_torque_curve_bases(
            bytes(data), 0x10, field, 3, point_schema, "<", [], "test TorqueCurve"
        )
        self.assertEqual(array_pointer, 0x40)
        self.assertEqual(point_bases, [0xA0, 0xC0, 0xE0])
        self.assertEqual(entry_offsets, [0x40, 0x44, 0x48])

    def test_torque_curve_schema_bounds_use_pointer_width_not_element_size(self):
        # Fudgepop's MW2012 type extraction documents TorqueCurve at 0x4C,
        # with a 0x48-byte Point2DWithTangents element type in a 0x54-byte
        # Power_curve schema. Only the pointer slot (4 bytes) is inline.
        field = FieldSchema(0, 0, 0, 1, 0x48, 0x4C, 1, 4, 0x09, 0)
        parent_schema = SimpleNamespace(size=0x54)
        point_schema = SimpleNamespace(size=0x48)
        _validate_torque_curve_field(field, parent_schema, point_schema, "test TorqueCurve")

        out_of_bounds = FieldSchema(0, 0, 0, 1, 0x48, 0x52, 1, 4, 0x09, 0)
        with self.assertRaisesRegex(BundleError, "pointer slot extends beyond parent schema"):
            _validate_torque_curve_field(
                out_of_bounds, parent_schema, point_schema, "test TorqueCurve"
            )

        wrong_element_size = FieldSchema(0, 0, 0, 1, 0x40, 0x4C, 1, 4, 0x09, 0)
        with self.assertRaisesRegex(BundleError, "element size does not match"):
            _validate_torque_curve_field(
                wrong_element_size, parent_schema, point_schema, "test TorqueCurve"
            )

    def test_torque_point_resolver_keeps_inline_struct_array_supported(self):
        data = bytearray(0x200)
        field = FieldSchema(0, 0, 0, 1, 0x20, 0, 1, 4, 0x09, 0)
        point_schema = SimpleNamespace(size=0x20, alignment_log2=2)
        struct.pack_into("<I", data, 0x10, 0x40)

        array_pointer, point_bases, entry_offsets = _resolve_torque_curve_bases(
            bytes(data), 0x10, field, 3, point_schema, "<", [], "test TorqueCurve"
        )
        self.assertEqual(array_pointer, 0x40)
        self.assertEqual(point_bases, [0x40, 0x60, 0x80])
        self.assertEqual(entry_offsets, [-1, -1, -1])

    def test_torque_point_resolver_rejects_external_imports_and_duplicate_pointers(self):
        data = bytearray(0x200)
        field = FieldSchema(0, 0, 0, 1, 0x20, 0, 1, 4, 0x19, 0)
        point_schema = SimpleNamespace(size=0x20, alignment_log2=2)
        struct.pack_into("<I", data, 0x10, 0x40)
        struct.pack_into("<III", data, 0x40, 0xA0, 0xC0, 0xE0)

        with self.assertRaisesRegex(BundleError, "external resource import"):
            _resolve_torque_curve_bases(
                bytes(data), 0x10, field, 3, point_schema, "<",
                [SimpleNamespace(offset=0x44, resource_id=0x0100000000001234)],
                "test TorqueCurve",
            )

        struct.pack_into("<III", data, 0x40, 0xA0, 0xA0, 0xE0)
        with self.assertRaisesRegex(BundleError, "duplicate torque-point"):
            _resolve_torque_curve_bases(
                bytes(data), 0x10, field, 3, point_schema, "<", [], "test TorqueCurve"
            )

    def setUp(self):
        self.spec = VehiclePerformanceSpec(405, 475, 4000, 6400, 7000, 1740, 270)

    def test_cli_vehicle_configuration_defaults_are_exposed_to_plan(self):
        args = build_parser().parse_args([
            "plan", "--hi", "source_HI.BNDL", "--lo", "source_LO.BNDL",
            "--vehicle-id", "2000000100",
        ])
        self.assertEqual(args.vehicle_class, "inherit")
        self.assertEqual(args.transmission, "RWD")
        self.assertEqual(args.gear_count, 6)
        self.assertEqual(args.tire_profile, "series_sport")

    def test_cli_vehicle_configuration_accepts_and_previews_non_default_choices(self):
        args = build_parser().parse_args([
            "plan", "--hi", "source_HI.BNDL", "--lo", "source_LO.BNDL",
            "--vehicle-id", "2000000100", "--vehicle-class", "Sports",
            "--transmission", "AWD", "--gear-count", "7",
            "--tire-profile", "hypercar_track",
        ])
        configuration = VehicleConfigurationSpec(
            vehicle_class=args.vehicle_class,
            transmission=args.transmission,
            gear_count=args.gear_count,
            tire_profile=args.tire_profile,
        )
        preview = configuration.to_preview_dict()
        self.assertEqual(preview["vehicleClass"], "Sports")
        self.assertEqual(preview["transmission"], "AWD")
        self.assertEqual(preview["gearCount"], 7)
        self.assertEqual(preview["tireProfile"], "hypercar_track")
        self.assertEqual(preview["application"], "preview_only")
        self.assertFalse(preview["bndlApplied"])

    def test_vehicle_configuration_defaults_and_is_preview_only(self):
        configuration = VehicleConfigurationSpec()
        configuration.validate()
        self.assertEqual(configuration.vehicle_class, "inherit")
        self.assertEqual(configuration.transmission, "RWD")
        self.assertEqual(configuration.gear_count, 6)
        self.assertEqual(configuration.tire_profile, "series_sport")
        preview = configuration.to_preview_dict()
        self.assertTrue(preview["categoryInheritsDonor"])
        self.assertEqual(preview["status"], "PREVIEW_ONLY_NOT_WRITTEN_TO_BNDL")
        self.assertFalse(preview["bndlApplied"])
        self.assertEqual(configuration.to_preview_profile()["application"], "preview_only")

    def test_vehicle_configuration_rejects_unknown_values_and_gear_counts(self):
        with self.assertRaisesRegex(ValueError, "vehicle_class"):
            VehicleConfigurationSpec(vehicle_class="Luxury").validate()
        with self.assertRaisesRegex(ValueError, "transmission"):
            VehicleConfigurationSpec(transmission="4WD").validate()
        with self.assertRaisesRegex(ValueError, "gear_count"):
            VehicleConfigurationSpec(gear_count=9).validate()
        with self.assertRaisesRegex(ValueError, "tire_profile"):
            VehicleConfigurationSpec(tire_profile="slicks").validate()

    def test_torque_curve_preview_obeys_requested_peak_points(self):
        knots = build_torque_knots(self.spec)
        sampled = _sample_curve(knots)
        self.assertEqual(len(knots), 3)
        self.assertAlmostEqual(knots[1].rpm, 4000, places=5)
        self.assertAlmostEqual(knots[1].torque_nm, 475, places=5)
        self.assertAlmostEqual(sampled["peak_power_hp"], 405, places=1)
        self.assertAlmostEqual(sampled["peak_power_rpm"], 6400, delta=15)

    def test_inconsistent_peak_power_and_peak_torque_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "inconsistent"):
            VehiclePerformanceSpec(500, 300, 3000, 5000, 6500, 1600, 300).validate()

    def test_preview_is_explicitly_non_writing(self):
        preview = preview_custom_performance(self.spec)
        self.assertEqual(preview["status"], "PREVIEW_ONLY_NOT_WRITTEN_TO_BNDL_OR_ADDON_JSON")
        self.assertEqual(preview["display_stats_candidate"]["powerHp"], 405)
        self.assertEqual(preview["display_stats_candidate"]["topSpeedKmh"], 270)
        self.assertEqual(len(preview["knots_preview"]), 3)
        self.assertIn("assumptions", preview)

    def test_mapping_requires_the_complete_single_source_spec(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            VehiclePerformanceSpec.from_mapping({"power_hp": 405})

    def test_invalid_rpm_order_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "RPM order"):
            VehiclePerformanceSpec(405, 475, 6400, 4000, 7000, 1740, 270).validate()


    def test_nested_struct_pointer_uses_pointer_slot_width_and_nested_schema_size(self):
        parent = SimpleNamespace(size=0x2C)
        child = SimpleNamespace(size=0x54)
        # Plain pointer descriptors use a 4-byte parent slot; mu_type_size
        # can describe that pointer rather than the target object's full size.
        pointer = FieldSchema(0, 0, 0, 1, 4, 0x14, 1, 4, 0x01, 0)
        _validate_nested_struct_field(pointer, parent, child, "PhysicalDefinition")
        # Also accept a producer that reports the pointed-to type size; it must
        # never be used as the parent-slot width for this simple pointer path.
        pointer_with_target_size = FieldSchema(0, 0, 0, 1, 0x54, 0x14, 1, 4, 0x01, 0)
        _validate_nested_struct_field(pointer_with_target_size, parent, child, "PhysicalDefinition")

        out_of_bounds = FieldSchema(0, 0, 0, 1, 4, 0x29, 1, 4, 0x01, 0)
        with self.assertRaisesRegex(BundleError, "pointer slot extends beyond parent schema"):
            _validate_nested_struct_field(out_of_bounds, parent, child, "PhysicalDefinition")

    def test_rigid_body_array_uses_element_schema_size_not_pointer_width(self):
        parent = SimpleNamespace(size=0x54)
        body_schema = SimpleNamespace(size=0xD4)
        field = FieldSchema(0, 0, 0, 1, 0xD4, 0x40, 1, 4, 0x09, 0)
        self.assertEqual(field.storage_ops, (1, 2))
        self.assertLess(field.offset + 4, parent.size)
        self.assertEqual(field.size, body_schema.size)

    def test_schema_driven_physical_mass_inspection_is_read_only(self):
        float_type = 0x530A6D87
        root_resource_id = 0x010000000000279D
        physical_resource_id = 0x010000000000279E
        body_resource_id = 0x01000000000027A0

        def field(type_id, name_hash, size, offset, flags=0):
            return FieldSchema(type_id, 0, 0, name_hash, size, offset, 1, 4, flags, 0)

        db = TypeDatabase([])
        root_schema = TypeSchema(root_resource_id, SCHEMA_RACE_PHYSICAL, "RaceCarPhysicalDefinition", 7, 0x2C, 2, 0, [
            field(physical_resource_id, HASH_PHYSICAL_DEFINITION, 4, 0x14, 0x01),
        ])
        bodies_field = field(body_resource_id, HASH_RIGID_BODIES, 0xD4, 0x40, 0x09)
        bodies_field.count_pointer = 0x138
        bodies_field.owner_resource_id = physical_resource_id
        bodies_field.table_entry_offset = 0x100
        main_field = field(float_type, HASH_MAIN_RIGID_BODY_INDEX, 4, 0x48)
        count_field = field(float_type, HASH_RIGID_BODIES_COUNT, 2, 0x4C)
        count_field.owner_resource_id = physical_resource_id
        count_field.table_entry_offset = 0x138
        physical_schema = TypeSchema(
            physical_resource_id, 0x279E, "PhysicalDefinition", 7, 0x54, 2, 0,
            [bodies_field, main_field, count_field], 0x100,
        )
        body_schema = TypeSchema(body_resource_id, 0x27A0, "RigidBody", 7, 0xD4, 2, 0, [
            field(float_type, HASH_RIGID_BODY_MASS, 4, 0xA8),
        ])
        for schema in (root_schema, physical_schema, body_schema):
            db.schemas[schema.resource_id] = schema
            db.schemas_by_schema_id[schema.schema_id] = schema

        data = bytearray(0x1000)
        struct.pack_into("<I", data, 0x14, 0x30)
        struct.pack_into("<I", data, 0x30 + 0x40, 0x90)
        struct.pack_into("<i", data, 0x30 + 0x48, 0)
        struct.pack_into("<H", data, 0x30 + 0x4C, 5)
        masses = [1632.0, 26.0, 26.0, 28.0, 28.0]
        for index, mass in enumerate(masses):
            struct.pack_into("<f", data, 0x90 + index * 0xD4 + 0xA8, mass)
        struct.pack_into("<QII", data, 0xF00, root_resource_id, 0, 0)
        resource = Resource(
            0x010000000006A3E5, TYPE_OBJECT, 0, 0, 0, 0xF00, 1,
            [1, 1, 1, 1], [1, 1, 1, 1], [bytes(data), b"", b"", b""],
            [None, None, None, None],
        )
        original = resource.chunks[0]
        report = _inspect_physical_mass(resource, db, "<")
        self.assertAlmostEqual(report["total_mass_kg"], 1740.0, places=4)
        self.assertEqual(report["main_rigid_body_index"], 0)
        self.assertEqual(report["rigid_body_count"], 5)
        self.assertTrue(report["rigid_bodies"][0]["is_main_body"])
        self.assertEqual(resource.chunks[0], original)
        self.assertFalse(resource.modified)


    def test_locate_handling_nodes_uses_genesys_object_type_constant(self):
        # Regression: inspect-performance previously raised NameError because
        # performance.py referenced TYPE_OBJECT without importing it.
        root_id, engine_id, aero_id, power_id = 0x1001, 0x1002, 0x1003, 0x1004

        def field(type_id, name_hash, size, offset, flags=0):
            return FieldSchema(type_id, 0, 0, name_hash, size, offset, 1, 4, flags, 0)

        root_schema = TypeSchema(root_id, SCHEMA_HANDLING, "HandlingBehaviour", 7, 0x44, 2, 0, [
            field(aero_id, 0x0D7EB3C6, 4, 0x10, 0x01),
            field(engine_id, 0xA1B2C3D4, 4, 0x28, 0x01),
        ])
        engine_schema = TypeSchema(engine_id, SCHEMA_ENGINE, "Engine", 7, 0xEC, 2, 0, [
            field(power_id, 0xA1A3B0A2, 0x54, 0x0C),
        ])
        aero_schema = TypeSchema(aero_id, SCHEMA_AERO, "AerodynamicBehaviour", 7, 0x6C, 2, 0, [])
        power_schema = TypeSchema(power_id, SCHEMA_POWER_CURVE, "Power_curve", 7, 0x54, 2, 0, [])
        db = TypeDatabase([])
        for schema in (root_schema, engine_schema, aero_schema, power_schema):
            db.schemas[schema.resource_id] = schema
            db.schemas_by_schema_id[schema.schema_id] = schema

        data = bytearray(0x1000)
        struct.pack_into("<I", data, 0x10, 0x100)
        struct.pack_into("<I", data, 0x28, 0x200)
        struct.pack_into("<QII", data, 0xF00, root_id, 0, 0)
        resource = Resource(
            0x010000000006A3F8, TYPE_OBJECT, 0, 0, 0, 0xF00, 1,
            [1, 1, 1, 1], [1, 1, 1, 1],
            [bytes(data), b"", b"", b""], [None, None, None, None],
        )

        nodes = _locate_handling_nodes(resource, db)
        self.assertEqual(nodes["engine_base"], 0x200)
        self.assertEqual(nodes["aero_base"], 0x100)
        self.assertEqual(nodes["power_base"], 0x20C)
        self.assertIs(nodes["data"], resource.chunks[0])

    def test_manifest_has_no_independent_display_stats_input(self):
        manifest = build_addon_manifest(
            vehicle_id=2000000100, donor_vehicle_id=435169,
            manufacturer_id=126418, model="Skyline 2027", year=2027,
        )
        self.assertNotIn("displayStats", manifest)
        with self.assertRaises(TypeError):
            build_addon_manifest(
                vehicle_id=2000000100, donor_vehicle_id=435169,
                manufacturer_id=126418, model="Skyline 2027",
                display_stats={"powerHp": 405},
            )


    def test_inline_tangent_xy_is_resolved_from_nested_genesys_schema(self):
        nested_id = 0x0100000000009100
        xy = FieldSchema(0x530A6D87, 0, 0, HASH_POINT_XY, 8, 0x0C, 1, 4, 0, 0)
        nested = TypeSchema(nested_id, 0x9100, "Point2D", 7, 0x18, 2, 0, [xy])
        db = TypeDatabase([])
        db.schemas[nested_id] = nested
        db.schemas_by_schema_id[nested.schema_id] = nested

        parent_field = FieldSchema(nested_id, 0, 0, 0x12345678, 0x18, 0x20, 1, 4, 0, 0)
        resolved_schema, resolved_xy = _resolve_inline_xy(db, parent_field, "TangentIn")

        self.assertIs(resolved_schema, nested)
        self.assertEqual(resolved_xy.offset, 0x0C)
        self.assertEqual(resolved_xy.size, 8)

    def test_inline_tangent_xy_rejects_pointer_and_unresolved_layouts(self):
        nested_id = 0x0100000000009101
        nested = TypeSchema(nested_id, 0x9101, "Point2D", 7, 0x18, 2, 0, [
            FieldSchema(0x530A6D87, 0, 0, HASH_POINT_XY, 8, 0x0C, 1, 4, 0, 0),
        ])
        db = TypeDatabase([])
        db.schemas[nested_id] = nested
        pointer_field = FieldSchema(nested_id, 0, 0, 0x12345678, 4, 0x20, 1, 4, 0x01, 0)
        with self.assertRaisesRegex(BundleError, "expected inline storage"):
            _resolve_inline_xy(db, pointer_field, "TangentIn")

        wrong_type_id = 0x0100000000009102
        wrong_type = TypeSchema(wrong_type_id, 0x9102, "Vector2", 7, 0x18, 2, 0, [
            FieldSchema(0x530A6D87, 0, 0, HASH_POINT_XY, 8, 0x0C, 1, 4, 0, 0),
        ])
        db.schemas[wrong_type_id] = wrong_type
        wrong_type_field = FieldSchema(wrong_type_id, 0, 0, 0x12345678, 0x18, 0x20, 1, 4, 0, 0)
        with self.assertRaisesRegex(BundleError, "not a Point2D schema"):
            _resolve_inline_xy(db, wrong_type_field, "TangentOut")

        unresolved = FieldSchema(0xDEADBEEF, 0, 0, 0x12345678, 0x18, 0x20, 1, 4, 0, 0)
        with self.assertRaisesRegex(BundleError, "schema is missing"):
            _resolve_inline_xy(db, unresolved, "TangentOut")

    def test_torque_resampling_preserves_count_and_peak_anchors(self):
        knots = build_torque_knots(self.spec)
        for count in (3, 4, 5, 8):
            positions = _torque_sample_positions(knots, count)
            self.assertEqual(len(positions), count)
            self.assertAlmostEqual(positions[0], knots[0].rpm)
            self.assertAlmostEqual(positions[-1], knots[-1].rpm)
            self.assertIn(knots[1].rpm, positions)

    def test_hermite_evaluator_matches_requested_torque_and_power_anchors(self):
        knots = build_torque_knots(self.spec)
        peak_torque, peak_slope = _hermite_value_and_slope(knots, self.spec.peak_torque_rpm)
        at_peak_power, _ = _hermite_value_and_slope(knots, self.spec.peak_power_rpm)
        self.assertAlmostEqual(peak_torque, self.spec.peak_torque_nm, places=5)
        self.assertAlmostEqual(peak_slope, 0.0, places=6)
        expected_torque = self.spec.power_hp * 7127.0 / self.spec.peak_power_rpm
        self.assertAlmostEqual(at_peak_power, expected_torque, places=4)

    def test_dynamic_writer_uses_inspected_offsets_without_donor_fingerprint(self):
        spec = self.spec
        knots = build_torque_knots(spec)
        handle_resources = {}
        physical_resources = {}
        identities = {}
        variants = {}

        for variant_index, variant in enumerate(("HI", "LO")):
            handle = Resource(
                resource_id=0x010000000006A3F8 + variant_index,
                type_id=TYPE_OBJECT,
                stream=0, flags=0, padding=0, import_offset=0, import_count=0,
                uncompressed_alignment=[0, 0, 0, 0], stored_alignment=[0, 0, 0, 0],
                chunks=[bytes(0x300), b"", b"", b""],
                stored_chunks=[None, None, None, None],
            )
            physical = Resource(
                resource_id=0x010000000006A3E5 + variant_index,
                type_id=TYPE_OBJECT,
                stream=0, flags=0, padding=0, import_offset=0, import_count=0,
                uncompressed_alignment=[0, 0, 0, 0], stored_alignment=[0, 0, 0, 0],
                chunks=[bytes(0x100), b"", b"", b""],
                stored_chunks=[None, None, None, None],
            )
            handle_data = bytearray(handle.chunks[0])
            scalar_offsets = {
                "redline_rpm": 0x10,
                "peak_torque_rpm": 0x14,
                "start_torque_nm": 0x18,
                "redline_torque_nm": 0x1C,
                "peak_torque_nm": 0x20,
            }
            for offset, value in zip(scalar_offsets.values(), (7000, 3200, 350, 550, 612)):
                struct.pack_into("<f", handle_data, offset, float(value))

            point_records = []
            for index, (xy, tangent_in, tangent_out) in enumerate(((0x40, 0x80, 0x90), (0x50, 0xA0, 0xB0), (0x60, 0xC0, 0xD0))):
                point_records.append({
                    "index": index,
                    "parent_xy_offset": f"0x{xy:X}",
                    "tangent_in_xy_offset": f"0x{tangent_in:X}",
                    "tangent_out_xy_offset": f"0x{tangent_out:X}",
                })
            struct.pack_into("<f", handle_data, 0xE0, 150.0)
            struct.pack_into("<f", handle_data, 0xE4, 165.0)
            struct.pack_into("<f", handle_data, 0xF0, 3.0)
            struct.pack_into("<f", handle_data, 0xF4, 3.2)
            handle.set_chunk(0, bytes(handle_data))

            physical_data = bytearray(physical.chunks[0])
            struct.pack_into("<f", physical_data, 0x20, 1500.0)
            struct.pack_into("<f", physical_data, 0x24, 100.0)
            physical.set_chunk(0, bytes(physical_data))

            identities[variant] = SimpleNamespace(
                handling_resource=handle,
                physical_definition=physical,
            )
            handle_resources[variant] = handle
            physical_resources[variant] = physical
            variants[variant] = {
                "write_ready": True,
                "write_blockers": [],
                "handling_resource_id": f"0x{handle.resource_id:016X}",
                "physical_resource_id": f"0x{physical.resource_id:016X}",
                "power_curve_scalars": {
                    key: {"offset": f"0x{offset:X}"}
                    for key, offset in scalar_offsets.items()
                },
                "torque_curve_count": 3,
                "torque_points_raw": point_records,
                "aerodynamic": {
                    "design_top_speed_mph": 150.0,
                    "boost_top_speed_mph": 165.0,
                    "design_field_offset": "0xE0",
                    "boost_field_offset": "0xE4",
                },
                "gearboxes": [
                    {"final_drive": 3.0, "final_drive_offset": "0xF0"},
                    {"final_drive": 3.2, "final_drive_offset": "0xF4"},
                ],
                "physical_mass_layout": {
                    "total_mass_kg": 1600.0,
                    "rigid_bodies": [
                        {"index": 0, "base": "0x0", "mass_offset": "0x20", "mass_kg": 1500.0},
                        {"index": 1, "base": "0x0", "mass_offset": "0x24", "mass_kg": 100.0},
                    ],
                },
            }

        layout = {
            "profile": "synthetic-layout-without-donor-fingerprint",
            "source_vehicle_id": 435169,
            "write_ready": True,
            "write_blockers": [],
            "variants": variants,
        }
        report = write_custom_performance(
            SimpleNamespace(endian="<"),
            SimpleNamespace(endian="<"),
            spec,
            layout,
            identities,
        )

        self.assertEqual(report["status"], "written_in_memory_readback_verified")
        self.assertFalse(report["donor_fingerprint_required"])
        self.assertTrue(report["mode_independent"])
        for variant in ("HI", "LO"):
            handle_data = handle_resources[variant].chunks[0]
            physical_data = physical_resources[variant].chunks[0]
            self.assertAlmostEqual(
                struct.unpack_from("<f", handle_data, 0x14)[0],
                float(spec.peak_torque_rpm),
            )
            peak_xy = struct.unpack_from("<2f", handle_data, 0x50)
            self.assertAlmostEqual(peak_xy[0], float(spec.peak_torque_rpm), places=3)
            self.assertAlmostEqual(peak_xy[1], float(spec.peak_torque_nm), places=3)
            self.assertAlmostEqual(
                struct.unpack_from("<f", physical_data, 0x20)[0]
                + struct.unpack_from("<f", physical_data, 0x24)[0],
                spec.mass_kg,
                delta=0.02,
            )

    def test_dynamic_writer_rejects_ambiguous_layout_without_mutating_sources(self):
        spec = self.spec
        handle = Resource(
            0x010000000006A3F8, TYPE_OBJECT, 0, 0, 0, 0, 0,
            [0, 0, 0, 0], [0, 0, 0, 0],
            [bytes(0x100), b"", b"", b""], [None, None, None, None],
        )
        physical = Resource(
            0x010000000006A3E5, TYPE_OBJECT, 0, 0, 0, 0, 0,
            [0, 0, 0, 0], [0, 0, 0, 0],
            [bytes(0x100), b"", b"", b""], [None, None, None, None],
        )
        before_handle = handle.chunks[0]
        before_physical = physical.chunks[0]
        identity = SimpleNamespace(handling_resource=handle, physical_definition=physical)
        variants = {}
        for variant in ("HI", "LO"):
            variants[variant] = {
                "write_ready": True,
                "write_blockers": [],
                "handling_resource_id": f"0x{handle.resource_id:016X}",
                "physical_resource_id": f"0x{physical.resource_id:016X}",
                "power_curve_scalars": {
                    "redline_rpm": {"offset": "0x10"},
                    "peak_torque_rpm": {"offset": "0x14"},
                    "start_torque_nm": {"offset": "0x18"},
                    "redline_torque_nm": {"offset": "0x1C"},
                    "peak_torque_nm": {"offset": "0x20"},
                },
                "torque_curve_count": 3,
                "torque_points_raw": [
                    {"index": i, "parent_xy_offset": "0x30", "tangent_in_xy_offset": "0x40", "tangent_out_xy_offset": "0x50"}
                    for i in range(3)
                ],
                "aerodynamic": {
                    "design_top_speed_mph": 150.0, "boost_top_speed_mph": 160.0,
                    "design_field_offset": "0x60", "boost_field_offset": "0x64",
                },
                "gearboxes": [{"final_drive": 3.0, "final_drive_offset": "0x68"}],
                "physical_mass_layout": {
                    "total_mass_kg": 1600.0,
                    "rigid_bodies": [{"index": 0, "mass_kg": 1600.0, "mass_offset": "0x20"}],
                },
            }
        variants["LO"]["torque_points_raw"][0]["tangent_in_xy_offset"] = "0xFFFFFF"

        with self.assertRaisesRegex(BundleError, "outside Genesys chunk"):
            write_custom_performance(
                SimpleNamespace(endian="<"),
                SimpleNamespace(endian="<"),
                spec,
                {"write_ready": True, "write_blockers": [], "variants": variants},
                {"HI": identity, "LO": identity},
            )
        self.assertEqual(handle.chunks[0], before_handle)
        self.assertEqual(physical.chunks[0], before_physical)


if __name__ == "__main__":
    unittest.main()
