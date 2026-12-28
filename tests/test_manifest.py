import unittest

from nfs13_addon_maker.manifest import build_addon_manifest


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
