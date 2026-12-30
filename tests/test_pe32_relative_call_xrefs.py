from __future__ import annotations

import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from research.inspect_pe32_relative_call_xrefs import inspect_relative_transfer_xrefs


def _synthetic_pe32(call_va: int, target_va: int) -> bytes:
    data = bytearray(0x600)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 0x80)
    data[0x80:0x84] = b"PE\0\0"

    coff = 0x84
    struct.pack_into("<HHIIIHH", data, coff, 0x014C, 1, 0, 0, 0, 0xE0, 0x010F)
    optional = coff + 20
    struct.pack_into("<H", data, optional, 0x010B)
    struct.pack_into("<I", data, optional + 28, 0x00400000)

    section_table = optional + 0xE0
    data[section_table:section_table + 8] = b".text\0\0\0"
    struct.pack_into("<IIII", data, section_table + 8, 0x200, 0x1000, 0x200, 0x200)
    struct.pack_into("<I", data, section_table + 36, 0x60000020)

    image_base = 0x00400000
    section_va = image_base + 0x1000
    file_offset = 0x200 + (call_va - section_va)
    displacement = target_va - (call_va + 5)
    struct.pack_into("<Bi", data, file_offset, 0xE8, displacement)
    return bytes(data)


class PE32RelativeCallXrefTests(unittest.TestCase):
    def test_cli_runs_from_working_directory_outside_repository(self) -> None:
        call_va = 0x00401020
        target_va = 0x00401200
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            input_path = root / "synthetic.exe"
            output_path = root / "xrefs.json"
            input_path.write_bytes(_synthetic_pe32(call_va, target_va))
            script = (
                Path(__file__).resolve().parents[1]
                / "research"
                / "inspect_pe32_relative_call_xrefs.py"
            )
            completed = subprocess.run(
                [
                    sys.executable,
                    str(script),
                    "--input",
                    str(input_path),
                    "--output",
                    str(output_path),
                    "--target",
                    "0x00401200",
                ],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                completed.returncode,
                0,
                msg=f"CLI failed: {completed.stdout}\\n{completed.stderr}",
            )
            report = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(
                report["targets"]["0x00401200"]["relative_transfer_count"],
                1,
            )

    def test_finds_direct_call_to_target_va(self) -> None:
        call_va = 0x00401020
        target_va = 0x00401200
        data = _synthetic_pe32(call_va, target_va)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            input_path = root / "synthetic.exe"
            output_path = root / "xrefs.json"
            input_path.write_bytes(data)
            result = inspect_relative_transfer_xrefs(
                input_path, [target_va], output_path
            )
            report = json.loads(output_path.read_text(encoding="utf-8"))

        self.assertEqual(result["targets"]["0x00401200"], 1)
        refs = report["targets"]["0x00401200"]["references"]
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0]["kind"], "CALL rel32")
        self.assertEqual(refs[0]["site_va"], "0x00401020")
        self.assertEqual(refs[0]["instruction_bytes"], "e8 db 01 00 00")
        self.assertTrue(report["read_only"])
        self.assertFalse(report["input_modified"])


if __name__ == "__main__":
    unittest.main()
