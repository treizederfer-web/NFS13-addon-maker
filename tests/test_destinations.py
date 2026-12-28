import tempfile
import unittest
from pathlib import Path

from nfs13_addon_maker.destinations import resolve_output_directory, suggested_addon_folder_name


class DestinationTests(unittest.TestCase):
    def test_suggested_name_is_filesystem_friendly(self):
        self.assertEqual(suggested_addon_folder_name("Skyline 2027 / Nismo", 2000000100), "ADDON_Skyline_2027_Nismo_2000000100")

    def test_manual_destination_is_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "regular" / "ADDON_Skyline_2000000100"
            self.assertEqual(resolve_output_directory(output), output)

    def test_auto_install_targets_mods_and_keeps_folder_name(self):
        with tempfile.TemporaryDirectory() as temp:
            mods = Path(temp) / "game" / "mods"
            chosen = Path(temp) / "staging" / "ADDON_Skyline_2000000100"
            result = resolve_output_directory(chosen, install_to_mods=True, mods_directory=mods)
            self.assertEqual(result, mods / chosen.name)

    def test_auto_install_generates_default_name_when_output_empty(self):
        with tempfile.TemporaryDirectory() as temp:
            mods = Path(temp) / "mods"
            result = resolve_output_directory(
                "", install_to_mods=True, mods_directory=mods, model="Skyline 2027", vehicle_id=2000000100
            )
            self.assertEqual(result, mods / "ADDON_Skyline_2027_2000000100")

    def test_auto_install_requires_mods_directory(self):
        with self.assertRaisesRegex(ValueError, "dossier mods"):
            resolve_output_directory("", install_to_mods=True)

    def test_auto_install_never_targets_mods_root_itself(self):
        with tempfile.TemporaryDirectory() as temp:
            mods = Path(temp) / "mods"
            result = resolve_output_directory(mods, install_to_mods=True, mods_directory=mods)
            self.assertNotEqual(result.resolve(), mods.resolve())


if __name__ == "__main__":
    unittest.main()
