import json
import tempfile
import unittest
from pathlib import Path

from nfs13_addon_maker.addon_project import load_existing_addon
from nfs13_addon_maker.bndl import BundleError


SPEC = {
    "power_hp": 405,
    "peak_torque_nm": 475,
    "peak_torque_rpm": 4000,
    "peak_power_rpm": 6400,
    "redline_rpm": 7000,
    "mass_kg": 1740,
    "top_speed_kmh": 270,
}


class ExistingAddonProjectTests(unittest.TestCase):
    def make_addon(self, root: Path, *, with_report: bool = True) -> Path:
        addon = root / "ADDON_TEST"
        addon.mkdir()
        (addon / "addon.json").write_text(json.dumps({
            "vehicleId": 2000000100,
            "donorVehicleId": 435169,
            "manufacturerId": 126418,
            "model": "Test vehicle",
            "vehicleClass": "Sports",
        }), encoding="utf-8")
        for variant in ("HI", "LO"):
            (addon / f"VEH_2000000100_{variant}.BNDL").write_bytes(b"synthetic BNDL")
        if with_report:
            (addon / "conversion-report.json").write_text(json.dumps({
                "performance_physics_write": {"specification": SPEC},
            }), encoding="utf-8")
        return addon

    def test_load_existing_addon_restores_manifest_bundle_paths_and_previous_spec(self):
        with tempfile.TemporaryDirectory() as temp:
            addon = self.make_addon(Path(temp))
            project = load_existing_addon(addon)

            self.assertEqual(project["vehicle_id"], 2000000100)
            self.assertEqual(project["manifest"]["model"], "Test vehicle")
            self.assertEqual(project["hi_path"].name, "VEH_2000000100_HI.BNDL")
            self.assertEqual(project["lo_path"].name, "VEH_2000000100_LO.BNDL")
            self.assertEqual(project["performance_spec"], SPEC)
            self.assertTrue(project["has_conversion_report"])

    def test_older_addon_without_report_can_be_reopened_without_inventing_a_spec(self):
        with tempfile.TemporaryDirectory() as temp:
            addon = self.make_addon(Path(temp), with_report=False)
            project = load_existing_addon(addon)

            self.assertIsNone(project["performance_spec"])
            self.assertFalse(project["has_conversion_report"])

    def test_load_rejects_missing_hi_lo_or_invalid_manifest_id(self):
        with tempfile.TemporaryDirectory() as temp:
            addon = self.make_addon(Path(temp))
            (addon / "VEH_2000000100_LO.BNDL").unlink()
            with self.assertRaisesRegex(BundleError, "missing a regular LO bundle"):
                load_existing_addon(addon)

        with tempfile.TemporaryDirectory() as temp:
            addon = self.make_addon(Path(temp))
            manifest = json.loads((addon / "addon.json").read_text(encoding="utf-8"))
            manifest["vehicleId"] = True
            (addon / "addon.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(BundleError, "invalid vehicleId"):
                load_existing_addon(addon)

    def test_load_rejects_symlinked_bundle(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            addon = self.make_addon(root)
            linked = addon / "VEH_2000000100_HI.BNDL"
            linked.unlink()
            source = root / "external.BNDL"
            source.write_bytes(b"not owned by the ADDON")
            try:
                linked.symlink_to(source)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks are not available in this test environment")
            with self.assertRaisesRegex(BundleError, "missing a regular HI bundle"):
                load_existing_addon(addon)


if __name__ == "__main__":
    unittest.main()
