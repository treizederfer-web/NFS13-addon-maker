import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
    def make_addon(
        self,
        root: Path,
        *,
        with_report: bool = True,
        custom_performance: dict | None = None,
    ) -> Path:
        addon = root / "ADDON_TEST"
        addon.mkdir()
        manifest = {
            "vehicleId": 2000000100,
            "donorVehicleId": 435169,
            "manufacturerId": 126418,
            "model": "Test vehicle",
            "vehicleClass": "Sports",
        }
        if custom_performance is not None:
            manifest["custom_performance"] = custom_performance
        (addon / "addon.json").write_text(json.dumps(manifest), encoding="utf-8")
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


    def test_manifest_values_are_used_when_both_bundle_fingerprints_match(self):
        with tempfile.TemporaryDirectory() as temp:
            addon = self.make_addon(Path(temp), with_report=False)
            hi = addon / "VEH_2000000100_HI.BNDL"
            lo = addon / "VEH_2000000100_LO.BNDL"
            custom = {
                **SPEC,
                "transmission": "AWD",
                "gear_count": 7,
                "tire_profile": "hypercar_track",
                "bundle_sha256": {
                    "HI": hashlib.sha256(hi.read_bytes()).hexdigest(),
                    "LO": hashlib.sha256(lo.read_bytes()).hexdigest(),
                },
            }
            manifest = json.loads((addon / "addon.json").read_text(encoding="utf-8"))
            manifest["custom_performance"] = custom
            (addon / "addon.json").write_text(json.dumps(manifest), encoding="utf-8")

            with patch("nfs13_addon_maker.addon_project.Bundle.open") as open_bundle:
                project = load_existing_addon(addon)

            open_bundle.assert_not_called()
            self.assertEqual(project["performance_spec"], SPEC)
            self.assertEqual(project["performance_source"], "addon.json")
            self.assertTrue(project["bundle_hashes_match"])
            self.assertEqual(project["vehicle_configuration"]["transmission"], "AWD")
            self.assertEqual(project["vehicle_configuration"]["gear_count"], 7)
            self.assertEqual(project["vehicle_configuration"]["tire_profile"], "hypercar_track")

    def test_missing_manifest_block_falls_back_to_read_only_bundle_inspection(self):
        fallback = {
            **SPEC,
            "power_hp": 512.5,
            "peak_torque_nm": 640.0,
            "peak_torque_rpm": 3500,
            "peak_power_rpm": 6200,
            "redline_rpm": 7200,
            "mass_kg": 1550.0,
            "top_speed_kmh": 305.0,
        }
        with tempfile.TemporaryDirectory() as temp:
            addon = self.make_addon(Path(temp), with_report=False)
            with (
                patch("nfs13_addon_maker.addon_project.Bundle.open", side_effect=[object(), object()]),
                patch("nfs13_addon_maker.addon_project.inspect_performance_layout", return_value={"variants": {}}) as inspect,
                patch("nfs13_addon_maker.addon_project.read_custom_performance_from_layout", return_value=fallback) as read_values,
            ):
                project = load_existing_addon(addon)

            inspect.assert_called_once()
            read_values.assert_called_once_with({"variants": {}}, variant="HI")
            self.assertEqual(project["performance_spec"], fallback)
            self.assertEqual(project["performance_source"], "HI/LO BNDL")
            self.assertIsNone(project["performance_fallback_error"])

    def test_external_bundle_change_invalidates_manifest_sheet_and_triggers_fallback(self):
        fallback = {**SPEC, "power_hp": 530.0, "top_speed_kmh": 310.0}
        with tempfile.TemporaryDirectory() as temp:
            addon = self.make_addon(Path(temp), with_report=False)
            hi = addon / "VEH_2000000100_HI.BNDL"
            lo = addon / "VEH_2000000100_LO.BNDL"
            stale = {
                **SPEC,
                "transmission": "RWD",
                "gear_count": 6,
                "tire_profile": "series_sport",
                "bundle_sha256": {
                    "HI": hashlib.sha256(hi.read_bytes()).hexdigest(),
                    "LO": hashlib.sha256(lo.read_bytes()).hexdigest(),
                },
            }
            manifest = json.loads((addon / "addon.json").read_text(encoding="utf-8"))
            manifest["custom_performance"] = stale
            (addon / "addon.json").write_text(json.dumps(manifest), encoding="utf-8")
            hi.write_bytes(b"externally modified HI")

            with (
                patch("nfs13_addon_maker.addon_project.Bundle.open", side_effect=[object(), object()]),
                patch("nfs13_addon_maker.addon_project.inspect_performance_layout", return_value={"variants": {}}),
                patch("nfs13_addon_maker.addon_project.read_custom_performance_from_layout", return_value=fallback),
            ):
                project = load_existing_addon(addon)

            self.assertFalse(project["bundle_hashes_match"])
            self.assertEqual(project["performance_spec"], fallback)
            self.assertEqual(project["performance_source"], "HI/LO BNDL")
            # Preview-only drivetrain metadata is retained from addon.json.
            self.assertEqual(project["vehicle_configuration"]["transmission"], "RWD")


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
            "--transmission", "AWD", "--gear-count", "7",
            "--tire-profile", "hypercar_track",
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


    def test_update_publication_replaces_manifest_with_bundles_and_report(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "ADDON_TEST"
            root.mkdir()
            hi_name = "VEH_2000000100_HI.BNDL"
            lo_name = "VEH_2000000100_LO.BNDL"
            (root / hi_name).write_bytes(b"old HI")
            (root / lo_name).write_bytes(b"old LO")
            (root / "addon.json").write_text('{"custom_performance":{"old":true}}', encoding="utf-8")
            (root / "conversion-report.json").write_text('{"old":true}', encoding="utf-8")
            stage = root / ".stage"
            stage.mkdir()
            (stage / hi_name).write_bytes(b"new HI")
            (stage / lo_name).write_bytes(b"new LO")
            (stage / "addon.json").write_text('{"custom_performance":{"new":true}}', encoding="utf-8")
            (stage / "conversion-report.json").write_text('{"new":true}', encoding="utf-8")

            _publish_existing_addon_update(
                stage, root,
                (hi_name, lo_name, "addon.json", "conversion-report.json"),
            )

            self.assertEqual((root / hi_name).read_bytes(), b"new HI")
            self.assertEqual((root / lo_name).read_bytes(), b"new LO")
            self.assertEqual(
                json.loads((root / "addon.json").read_text(encoding="utf-8")),
                {"custom_performance": {"new": True}},
            )
            self.assertEqual((root / "conversion-report.json").read_text(encoding="utf-8"), '{"new":true}')
            self.assertFalse(stage.exists())

    def test_update_publication_restores_manifest_when_staged_manifest_is_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "ADDON_TEST"
            root.mkdir()
            hi_name = "VEH_2000000100_HI.BNDL"
            lo_name = "VEH_2000000100_LO.BNDL"
            old_manifest = '{"vehicleId":2000000100,"custom_performance":{"old":true}}'
            (root / hi_name).write_bytes(b"old HI")
            (root / lo_name).write_bytes(b"old LO")
            (root / "addon.json").write_text(old_manifest, encoding="utf-8")
            stage = root / ".stage"
            stage.mkdir()
            (stage / hi_name).write_bytes(b"new HI")
            (stage / lo_name).write_bytes(b"new LO")

            with self.assertRaisesRegex(BundleError, "staged ADDON update is missing addon.json"):
                _publish_existing_addon_update(
                    stage, root,
                    (hi_name, lo_name, "addon.json"),
                )

            self.assertEqual((root / hi_name).read_bytes(), b"old HI")
            self.assertEqual((root / lo_name).read_bytes(), b"old LO")
            self.assertEqual((root / "addon.json").read_text(encoding="utf-8"), old_manifest)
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
