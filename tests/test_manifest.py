import unittest

from nfs13_addon_maker.manifest import build_addon_manifest
from nfs13_addon_maker.performance import VehicleConfigurationSpec


class ManifestTests(unittest.TestCase):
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
        self.assertEqual(
            manifest["technicalProfile"],
            {
                "transmission": "RWD",
                "gearCount": 6,
                "tireProfile": "super_sport",
                "application": "preview_only",
                "bndlApplied": False,
            },
        )

    def test_inherit_category_is_explicit_in_manifest(self):
        manifest = build_addon_manifest(
            vehicle_id=2000000036,
            donor_vehicle_id=435169,
            manufacturer_id=126418,
            model="Inherited Category",
            vehicle_configuration=VehicleConfigurationSpec(),
        )
        self.assertEqual(manifest["vehicleClass"], "inherit")
        self.assertFalse(manifest["technicalProfile"]["bndlApplied"])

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
