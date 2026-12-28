import json
import tempfile
import unittest
from pathlib import Path

from nfs13_addon_maker.addon_project import load_existing_addon
from nfs13_addon_maker.bndl import BundleError
from nfs13_addon_maker.cli import build_parser, _publish_existing_addon_update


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


    def test_update_addon_command_is_exposed_with_all_seven_spec_fields(self):
        args = build_parser().parse_args([
            "update-addon", "--addon-dir", "ADDON_TEST",
            "--power-hp", "405", "--peak-torque-nm", "475",
            "--peak-torque-rpm", "4000", "--peak-power-rpm", "6400",
            "--redline-rpm", "7000", "--mass-kg", "1740",
            "--top-speed-kmh", "270",
        ])
        self.assertEqual(args.command, "update-addon")
        self.assertEqual(args.func.__name__, "cmd_update_addon")
        self.assertEqual(args.peak_torque_rpm, 4000)
        self.assertEqual(args.mass_kg, 1740.0)

    def test_update_publication_preserves_manifest_and_unrelated_assets(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "ADDON_TEST"
            root.mkdir()
            (root / "addon.json").write_text('{"vehicleId":2000000100}', encoding="utf-8")
            (root / "VEH_2000000100_HI.BNDL").write_bytes(b"old HI")
            (root / "VEH_2000000100_LO.BNDL").write_bytes(b"old LO")
            assets = root / "assets"
            assets.mkdir()
            (assets / "custom_texture.bin").write_bytes(b"keep this")
            report = root / "conversion-report.json"
            report.write_text('{"old":true}', encoding="utf-8")

            stage = root / ".stage"
            stage.mkdir()
            (stage / "VEH_2000000100_HI.BNDL").write_bytes(b"new HI")
            (stage / "VEH_2000000100_LO.BNDL").write_bytes(b"new LO")
            (stage / "conversion-report.json").write_text('{"updated":true}', encoding="utf-8")

            _publish_existing_addon_update(
                stage, root,
                ("VEH_2000000100_HI.BNDL", "VEH_2000000100_LO.BNDL", "conversion-report.json"),
            )

            self.assertEqual((root / "addon.json").read_text(encoding="utf-8"), '{"vehicleId":2000000100}')
            self.assertEqual((root / "VEH_2000000100_HI.BNDL").read_bytes(), b"new HI")
            self.assertEqual((root / "VEH_2000000100_LO.BNDL").read_bytes(), b"new LO")
            self.assertEqual(report.read_text(encoding="utf-8"), '{"updated":true}')
            self.assertEqual((assets / "custom_texture.bin").read_bytes(), b"keep this")
            self.assertFalse(stage.exists())

    def test_update_publication_rolls_back_both_bundles_if_staging_is_incomplete(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "ADDON_TEST"
            root.mkdir()
            hi_name = "VEH_2000000100_HI.BNDL"
            lo_name = "VEH_2000000100_LO.BNDL"
            (root / hi_name).write_bytes(b"old HI")
            (root / lo_name).write_bytes(b"old LO")
            stage = root / ".stage"
            stage.mkdir()
            (stage / hi_name).write_bytes(b"new HI")
            # Deliberately omit the staged LO bundle to force failure after HI
            # has been moved into place.

            with self.assertRaisesRegex(BundleError, "staged ADDON update is missing"):
                _publish_existing_addon_update(stage, root, (hi_name, lo_name))

            self.assertEqual((root / hi_name).read_bytes(), b"old HI")
            self.assertEqual((root / lo_name).read_bytes(), b"old LO")
            self.assertFalse(stage.exists())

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
