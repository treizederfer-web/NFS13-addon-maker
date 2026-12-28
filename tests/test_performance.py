import struct
import unittest

from nfs13_addon_maker.bndl import Resource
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
)


class PerformanceModelTests(unittest.TestCase):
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


    def test_schema_driven_physical_mass_inspection_is_read_only(self):
        float_type = 0x530A6D87
        root_resource_id = 0x010000000000279D
        physical_resource_id = 0x010000000000279E
        body_resource_id = 0x01000000000027A0

        def field(type_id, name_hash, size, offset, flags=0):
            return FieldSchema(type_id, 0, 0, name_hash, size, offset, 1, 4, flags, 0)

        db = TypeDatabase([])
        root_schema = TypeSchema(root_resource_id, SCHEMA_RACE_PHYSICAL, "RaceCarPhysicalDefinition", 7, 0x54, 2, 0, [
            field(physical_resource_id, HASH_PHYSICAL_DEFINITION, 4, 0x14, 0x01),
        ])
        physical_schema = TypeSchema(physical_resource_id, 0x279E, "PhysicalDefinition", 7, 0x54, 2, 0, [
            field(body_resource_id, HASH_RIGID_BODIES, 4, 0x40, 0x01),
            field(float_type, HASH_MAIN_RIGID_BODY_INDEX, 4, 0x48),
            field(float_type, HASH_RIGID_BODIES_COUNT, 2, 0x4C),
        ])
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


if __name__ == "__main__":
    unittest.main()
