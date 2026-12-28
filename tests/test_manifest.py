import unittest

from nfs13_addon_maker.manifest import build_addon_manifest, build_custom_performance_metadata
from nfs13_addon_maker.performance import VehicleConfigurationSpec, VehiclePerformanceSpec


class ManifestTests(unittest.TestCase):
    def test_vehicle_id_accepts_signed_easy_drive_maximum(self):
        manifest = build_addon_manifest(
            vehicle_id=0x7FFFFFFF,
            donor_vehicle_id=435169,
            manufacturer_id=126418,
            model="Signed Maximum",
        )
        self.assertEqual(manifest["vehicleId"], 0x7FFFFFFF)

    def test_vehicle_id_rejects_values_above_signed_easy_drive_maximum(self):
        with self.assertRaisesRegex(ValueError, "signed 32-bit maximum"):
            build_addon_manifest(
                vehicle_id=0x80000000,
                donor_vehicle_id=435169,
                manufacturer_id=126418,
                model="Out of Range",
            )

    def test_native_manufacturer_omits_custom_name_and_manual_stats(self):
        manifest = build_addon_manifest(
            vehicle_id=2000000033,
            donor_vehicle_id=435169,
            manufacturer_id=126418,
            model="Skyline 2027",
        )
        self.assertNotIn("manufacturerName", manifest)
        self.assertNotIn("displayStats", manifest)

    def test_vehicle_configuration_is_saved_as_preview_metadata_only(self):
        configuration = VehicleConfigurationSpec(
            vehicle_class="Sports",
            transmission="RWD",
            gear_count=6,
            tire_profile="super_sport",
        )
        manifest = build_addon_manifest(
            vehicle_id=2000000035,
            donor_vehicle_id=435169,
            manufacturer_id=126418,
            model="Skyline 2027",
            vehicle_configuration=configuration,
        )
        self.assertEqual(manifest["vehicleClass"], "Sports")
        self.assertNotIn("technicalProfile", manifest)
        self.assertEqual(configuration.to_preview_dict()["tireProfile"], "super_sport")
        self.assertFalse(configuration.to_preview_dict()["bndlApplied"])


    def test_custom_performance_metadata_saves_all_fields_and_bundle_fingerprints(self):
        configuration = VehicleConfigurationSpec(
            vehicle_class="Sports",
            transmission="AWD",
            gear_count=7,
            tire_profile="hypercar_track",
        )
        spec = VehiclePerformanceSpec(
            power_hp=620.0,
            peak_torque_nm=750.0,
            peak_torque_rpm=4200,
            peak_power_rpm=6800,
            redline_rpm=7600,
            mass_kg=1680.0,
            top_speed_kmh=330.0,
        )
        metadata = build_custom_performance_metadata(
            spec,
            configuration,
            bundle_sha256={"HI": "a" * 64, "LO": "b" * 64},
        )
        manifest = build_addon_manifest(
            vehicle_id=2000000037,
            donor_vehicle_id=435169,
            manufacturer_id=126418,
            model="Metadata Test",
            vehicle_configuration=configuration,
            custom_performance=metadata,
        )

        self.assertEqual(manifest["custom_performance"]["power_hp"], 620.0)
        self.assertEqual(manifest["custom_performance"]["peak_torque_rpm"], 4200)
        self.assertEqual(manifest["custom_performance"]["gear_count"], 7)
        self.assertEqual(manifest["custom_performance"]["transmission"], "AWD")
        self.assertEqual(manifest["custom_performance"]["tire_profile"], "hypercar_track")
        self.assertEqual(manifest["custom_performance"]["bundle_sha256"]["HI"], "a" * 64)

    def test_custom_performance_metadata_persists_blank_fields_as_null(self):
        metadata = build_custom_performance_metadata(
            None,
            VehicleConfigurationSpec(),
        )
        self.assertTrue(all(metadata[key] is None for key in (
            "power_hp", "peak_torque_nm", "peak_torque_rpm", "peak_power_rpm",
            "redline_rpm", "mass_kg", "top_speed_kmh",
        )))
        self.assertEqual(metadata["transmission"], "RWD")
        self.assertEqual(metadata["gear_count"], 6)
        self.assertEqual(metadata["tire_profile"], "series_sport")


    def test_inherit_category_is_explicit_in_manifest(self):
        manifest = build_addon_manifest(
            vehicle_id=2000000036,
            donor_vehicle_id=435169,
            manufacturer_id=126418,
            model="Inherited Category",
            vehicle_configuration=VehicleConfigurationSpec(),
        )
        self.assertEqual(manifest["vehicleClass"], "inherit")
        self.assertNotIn("technicalProfile", manifest)

    def test_custom_manufacturer(self):
        manifest = build_addon_manifest(
            vehicle_id=2000000034,
            donor_vehicle_id=435169,
            manufacturer_id=0x7F000001,
            manufacturer_name="CUSTOM",
            model="Prototype",
        )
        self.assertEqual(manifest["manufacturerName"], "CUSTOM")


if __name__ == "__main__":
    unittest.main()
